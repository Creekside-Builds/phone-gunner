#!/usr/bin/env python3
# PhoneGun server: turns a phone into a light gun on Batocera (camera aim + gyro fill-in).
# MIT licence, see LICENSE.
#
# Standard library only (Batocera's python3 is enough).
# - Serves index.html over HTTPS (default 8443); plain HTTP only if asked (--http-port).
#   Android Chrome only gives motion sensors and the camera to HTTPS pages.
# - Only answers phones on the local network (private / link-local addresses), and the WebSocket
#   only from its own page (the Origin must match the Host), so other web pages cannot drive a gun.
# - Takes WebSocket messages on /ws from the phone page.
# - Drives one uinput device per player, named "PhoneGun P1" / "PhoneGun P2":
#   absolute X/Y (like the RS3 and Sinden) and Batocera's gun buttons; up to 4 players ("PhoneGun P1".."P4").
#   The pedal goes out on a separate keyboard device, "PhoneGun Keys" (C for P1, V for P2, Batocera's defaults).
#
# Runs only while started by hand (phonegun.sh start). Not a service.
#
# Phone -> server messages (text, comma separated):
#   m,<x>,<y>       aim, 0..1 each (0,0 = top-left of the TV)
#   b,<name>,<0|1>  button up/down; names = GUN_BUTTONS keys + "pedal"
#   r               off-screen reload: jump off-screen, pull the trigger, jump back
#   p,<stamp>       ping; echoed back so the phone can show the round trip
# Server -> phone: hi,<player>,<frames 0|1> | full | p,<stamp>
import argparse
import asyncio
import base64
import fcntl
import hashlib
import ipaddress
import os
import signal
import socket
import ssl
import struct
import time
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

EV_SYN, EV_KEY, EV_ABS = 0x00, 0x01, 0x03
SYN_REPORT = 0
ABS_X, ABS_Y = 0x00, 0x01
ABS_MAX = 32767
BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
BTN_1, BTN_2, BTN_3 = 0x101, 0x102, 0x103
KEY_C, KEY_V = 46, 47

# Phone button -> gun code. Matches Batocera's gun layout
# (configgen gun.py + /usr/bin/retroshooter-guns-add): trigger = left, reload/action = right,
# start = middle, select = BTN_1, extra = BTN_2.
# A is BTN_3 so A and RELOAD are separate buttons (Wii: A = Wii A, RELOAD = off-screen shot).
GUN_BUTTONS = {"fire": BTN_LEFT, "reload": BTN_RIGHT, "a": BTN_3, "b": BTN_2,
               "start": BTN_MIDDLE, "select": BTN_1}
# The pedal is a KEYBOARD key in Batocera (configgen: pedalsKeys {1: c, 2: v}), and gun devices are
# marked "not a keyboard", so the pedal goes out on a separate keyboard device, "PhoneGun Keys".
PEDAL_KEYS = {1: KEY_C, 2: KEY_V}

# Time Crisis games on PS2 (PCSX2 GunCon2) only register the "Calibration Shot" (BTN_2 in
# Batocera's 005-lightguns.patch): the game flashes a black frame and waits for a (0, 0) report,
# which only the calibration path sends. Plain trigger (BTN_LEFT) does nothing there.
# While one of these games runs in PCSX2, FIRE sends BTN_2 instead. Checked every 2 s from /proc.
TC_GAME_WORDS = ("time crisis", "crisis zone")
_tc_cache = [0.0, False]


def tc_mode():
    now = time.monotonic()
    if now - _tc_cache[0] < 2.0:
        return _tc_cache[1]
    found = False
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").lower()
        except OSError:
            continue
        if "pcsx2" in cmd and any(w in cmd for w in TC_GAME_WORDS):
            found = True
            break
    if found != _tc_cache[1]:
        print(time.strftime("%H:%M:%S"), "Time Crisis mode", "ON (FIRE = calibration shot)" if found else "OFF", flush=True)
    _tc_cache[0], _tc_cache[1] = now, found
    return found

UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
BUS_VIRTUAL = 0x06

# Off-screen spot for the reload shot: a little past the top-left corner.
# Raw evdev readers (RetroArch udev) see it as outside the screen; the desktop clamps it to the corner.
OFFSCREEN = -(ABS_MAX // 10)

# Release held buttons if the phone goes quiet this long (it pings every 1 s).
QUIET_RELEASE_S = 2.5
# Largest messages accepted: text (aim, buttons, pings) is tiny; camera frames only with --save-snaps.
MAX_TEXT = 512
MAX_SNAP = 2_000_000
# A slot holder silent this long counts as dead and can be taken over by a new phone.
STALE_S = 6.0


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Gun:
    def __init__(self, player, dry, keys):
        self.player = player
        self.dry = dry
        self.keys = keys
        self.map = GUN_BUTTONS
        self.held = {}   # phone button name -> the code it is holding down
        self.x = self.y = ABS_MAX // 2
        self.in_reload = False
        self.last_msg = time.monotonic()
        self.moves = 0
        self.fd = None
        if dry:
            log(f"[dry] would create uinput device PhoneGun P{player}")
            return
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_ABS)
        for code in sorted(set(self.map.values())):
            fcntl.ioctl(fd, UI_SET_KEYBIT, code)
        fcntl.ioctl(fd, UI_SET_ABSBIT, ABS_X)
        fcntl.ioctl(fd, UI_SET_ABSBIT, ABS_Y)
        absmax = [0] * 64
        absmax[ABS_X] = absmax[ABS_Y] = ABS_MAX
        zeros = [0] * 64
        name = f"PhoneGun P{player}".encode()
        # struct uinput_user_dev: name[80], input_id, ff_effects_max, absmax/absmin/absfuzz/absflat[64]
        dev = struct.pack("=80sHHHHi", name, BUS_VIRTUAL, 0x1209, 0xB000 + player, 1, 0)
        dev += struct.pack("=64i", *absmax) + struct.pack("=64i", *zeros) * 3
        os.write(fd, dev)
        fcntl.ioctl(fd, UI_DEV_CREATE)
        self.fd = fd
        log(f"created uinput device PhoneGun P{player}")

    def _emit(self, events, quiet=False):
        if self.dry:
            if not quiet:
                log(f"[dry] P{self.player}", events)
            return
        data = b"".join(struct.pack("llHHi", 0, 0, t, c, v) for t, c, v in events)
        data += struct.pack("llHHi", 0, 0, EV_SYN, SYN_REPORT, 0)
        os.write(self.fd, data)

    def _abs(self, x, y, quiet=True):
        self._emit([(EV_ABS, ABS_X, x), (EV_ABS, ABS_Y, y)], quiet=quiet)

    def move(self, fx, fy):
        if not (-0.03 <= fx <= 1.03 and -0.03 <= fy <= 1.03):
            # Camera aim says the phone points past the picture: report a real off-screen spot
            # so games that reload by shooting off-screen see it.
            self.x = self.y = OFFSCREEN
        else:
            self.x = int(round(min(max(fx, 0.0), 1.0) * ABS_MAX))
            self.y = int(round(min(max(fy, 0.0), 1.0) * ABS_MAX))
        self.moves += 1
        if self.in_reload:
            # The reload shot owns the pointer for ~0.1 s; the new aim is applied when it ends.
            return
        # In a dry run, log one move in 30 so the log stays readable.
        self._abs(self.x, self.y, quiet=(self.moves % 30 != 1))

    def button(self, name, down):
        if name == "pedal":
            if self.player in PEDAL_KEYS:   # Batocera has pedal keys for players 1-2 only
                self.keys.key(PEDAL_KEYS[self.player], down)
            return
        code = self.map.get(name)
        if code is None:
            return
        if down:
            if name in self.held:
                return
            if name == "fire" and tc_mode():
                # Time Crisis on PS2: FIRE = calibration shot (see tc_mode)
                code = BTN_2
            others = set(self.held.values())
            self.held[name] = code
            if code not in others:
                self._emit([(EV_KEY, code, 1)])
        else:
            code = self.held.pop(name, None)
            # release the code this button pressed, unless another held button still uses it
            if code is not None and code not in self.held.values():
                self._emit([(EV_KEY, code, 0)])

    def release_all(self):
        for code in set(self.held.values()):
            self._emit([(EV_KEY, code, 0)])
        self.held.clear()
        if self.player in PEDAL_KEYS:
            self.keys.release(PEDAL_KEYS[self.player])

    async def offscreen_reload(self):
        if self.in_reload:
            return
        self.in_reload = True
        try:
            self._abs(OFFSCREEN, OFFSCREEN, quiet=False)
            await asyncio.sleep(0.03)
            self._emit([(EV_KEY, BTN_LEFT, 1)])
            await asyncio.sleep(0.06)
            self._emit([(EV_KEY, BTN_LEFT, 0)])
            await asyncio.sleep(0.03)
        finally:
            self.in_reload = False
            self._abs(self.x, self.y, quiet=False)

    def close(self):
        self.release_all()
        if self.fd is not None:
            try:
                fcntl.ioctl(self.fd, UI_DEV_DESTROY)
            finally:
                os.close(self.fd)
            self.fd = None


class Keys:
    """One small keyboard device for the pedals. Keys 1-31 are declared too so udev calls it a keyboard."""

    def __init__(self, dry):
        self.dry = dry
        self.down = set()
        self.fd = None
        if dry:
            log("[dry] would create uinput device PhoneGun Keys")
            return
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
        for code in list(range(1, 32)) + list(PEDAL_KEYS.values()):
            fcntl.ioctl(fd, UI_SET_KEYBIT, code)
        dev = struct.pack("=80sHHHHi", b"PhoneGun Keys", BUS_VIRTUAL, 0x1209, 0xB0FF, 1, 0)
        dev += struct.pack("=64i", *([0] * 64)) * 4
        os.write(fd, dev)
        fcntl.ioctl(fd, UI_DEV_CREATE)
        self.fd = fd
        log("created uinput device PhoneGun Keys")

    def key(self, code, down):
        if down:
            self.down.add(code)
        else:
            self.down.discard(code)
        if self.dry:
            log("[dry] Keys", [(EV_KEY, code, 1 if down else 0)])
            return
        os.write(self.fd, struct.pack("llHHi", 0, 0, EV_KEY, code, 1 if down else 0)
                 + struct.pack("llHHi", 0, 0, EV_SYN, SYN_REPORT, 0))

    def release(self, code):
        if code in self.down:
            self.key(code, False)

    def close(self):
        for code in list(self.down):
            self.key(code, False)
        if self.fd is not None:
            try:
                fcntl.ioctl(self.fd, UI_DEV_DESTROY)
            finally:
                os.close(self.fd)
            self.fd = None


def ws_send(writer, data, op=0x1):
    if isinstance(data, str):
        data = data.encode()
    n = len(data)
    if n < 126:
        hdr = bytes([0x80 | op, n])
    elif n < 65536:
        hdr = bytes([0x80 | op, 126]) + struct.pack("!H", n)
    else:
        hdr = bytes([0x80 | op, 127]) + struct.pack("!Q", n)
    writer.write(hdr + data)


async def ws_read(reader, max_binary):
    """One whole message: (opcode, payload). Browsers split big messages into pieces; join them."""
    op, data, fin = await ws_read_frame(reader, max_binary)
    limit = MAX_TEXT if op == 0x1 else max_binary
    while not fin and op in (0x1, 0x2):
        nop, more, fin = await ws_read_frame(reader, max_binary)
        if nop != 0x0:
            raise ConnectionError("bad continuation")
        data += more
        if len(data) > limit:
            raise ConnectionError("message too big")
    return op, data


async def ws_read_frame(reader, max_binary):
    b0, b1 = await reader.readexactly(2)
    fin = bool(b0 & 0x80)
    op = b0 & 0x0F
    n = b1 & 0x7F
    if n == 126:
        n = struct.unpack("!H", await reader.readexactly(2))[0]
    elif n == 127:
        n = struct.unpack("!Q", await reader.readexactly(8))[0]
    if op == 0x2 and max_binary == 0:
        raise ConnectionError("camera frames are off (start the server with --save-snaps)")
    if op == 0x1:
        limit = MAX_TEXT
    elif op == 0x2:
        limit = max_binary
    elif op == 0x0:
        limit = max(MAX_TEXT, max_binary)   # continuation: ws_read checks the whole message
    else:
        limit = 125                         # control frames (close, ping, pong)
    if n > limit:
        raise ConnectionError("frame too big")
    mask = await reader.readexactly(4) if b1 & 0x80 else b"\0\0\0\0"
    data = bytearray(await reader.readexactly(n))
    if n > 4096:
        # fast unmask for big frames (camera snapshots)
        m = int.from_bytes(mask * (n // 4 + 1), "little") & ((1 << (8 * n)) - 1)
        data = bytearray((int.from_bytes(data, "little") ^ m).to_bytes(n, "little"))
    else:
        for i in range(n):
            data[i] ^= mask[i & 3]
    return op, bytes(data), fin


class Server:
    def __init__(self, players, dry, save_snaps=False):
        self.save_snaps = save_snaps
        self.tasks = set()   # running off-screen reloads (kept so they are not garbage-collected)
        self.keys = Keys(dry)
        self.guns = {p: Gun(p, dry, self.keys) for p in range(1, players + 1)}
        self.owner = {p: None for p in self.guns}

    async def handle(self, reader, writer):
        peer = writer.get_extra_info("peername") or ("?", 0)
        if not local_peer(peer[0]):
            log(f"refused {peer[0]}: not on the local network")
            writer.close()
            return
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
            lines = head.decode("latin-1").split("\r\n")
            parts = lines[0].split(" ")
            path = parts[1].split("?")[0] if len(parts) >= 2 else ""
            hdr = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    hdr[k.strip().lower()] = v.strip()
            if path == "/ws" and hdr.get("upgrade", "").lower() == "websocket":
                # Only our own page may open the gun socket: its Origin is this same host:port.
                origin = urlsplit(hdr.get("origin", "")).netloc.lower()
                if not origin or origin != hdr.get("host", "").lower() or not local_host(hdr.get("host", "")):
                    log(f"refused {peer[0]}: WebSocket from another page (Origin {hdr.get('origin', 'none')!r})")
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                    await writer.drain()
                    return
                await self.websocket(reader, writer, hdr, peer)
            elif path in ("/", "/index.html"):
                with open(os.path.join(HERE, "index.html"), "rb") as f:
                    body = f.read()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                             b"Cache-Control: no-store\r\nConnection: close\r\n"
                             b"Content-Length: %d\r\n\r\n" % len(body) + body)
            else:
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                ConnectionError, ssl.SSLError, OSError):
            pass
        except Exception as e:   # a real bug: keep it in the log for bug reports
            log(f"error with {peer[0]}: {e!r}")
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def websocket(self, reader, writer, hdr, peer):
        key = hdr.get("sec-websocket-key", "")
        accept = base64.b64encode(hashlib.sha1(key.encode() + WS_GUID).digest())
        writer.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                     b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        # A phone that slept or reloaded can leave its old connection open, holding its slot. So:
        # 1) the slot this same phone (address) already holds, 2) a free slot, 3) a slot whose holder has
        # been silent > STALE_S (the page pings about once a second, so silence means it is dead).
        now = time.monotonic()
        slot = next((p for p, o in self.owner.items() if o is not None and o[0][0] == peer[0]), None)
        if slot is None:
            slot = next((p for p, o in self.owner.items() if o is None), None)
        if slot is None:
            slot = next((p for p, o in self.owner.items() if now - self.guns[p].last_msg > STALE_S), None)
        if slot is None:
            ws_send(writer, "full")
            await writer.drain()
            log(f"refused {peer[0]}: all gun slots taken")
            return
        if self.owner[slot] is not None:
            old_peer, old_writer = self.owner[slot]
            log(f"P{slot}: replacing the stale connection from {old_peer[0]}")
            self.guns[slot].release_all()
            try:
                old_writer.transport.abort()
            except Exception:
                pass
        me = (peer, writer)
        self.owner[slot] = me
        gun = self.guns[slot]
        gun.last_msg = time.monotonic()
        log(f"P{slot} connected from {peer[0]}")
        ws_send(writer, f"hi,{slot},{1 if self.save_snaps else 0}")   # 1 = the box keeps debug camera frames
        await writer.drain()
        try:
            while True:
                op, payload = await ws_read(reader, MAX_SNAP if self.save_snaps else 0)
                gun.last_msg = time.monotonic()
                if op == 0x8:
                    break
                if op == 0x9:
                    ws_send(writer, payload, 0xA)
                elif op == 0x1:
                    self.on_msg(gun, writer, payload.decode("utf-8", "replace"))
                elif op == 0x2 and self.save_snaps:
                    self.save_snap(payload)
                await writer.drain()
        except ConnectionError as e:
            if str(e):
                log(f"P{slot}: connection closed ({e})")
        except (asyncio.IncompleteReadError, ssl.SSLError, OSError):
            pass
        finally:
            # Only free the slot if it is still ours (a takeover may already have handed it to a new connection).
            if self.owner[slot] is me:
                gun.release_all()
                self.owner[slot] = None
                log(f"P{slot} disconnected")

    def save_snap(self, payload):
        # Debug only (--save-snaps; the page sends frames only when opened with ?debug): a camera frame the phone sent (128-byte text header + grey pixels), kept for replay.
        d = os.path.join(HERE, "snaps")
        os.makedirs(d, exist_ok=True)
        if len(os.listdir(d)) >= 400:
            return
        head = payload[:128].split(b"\0")[0].decode("ascii", "replace")
        name = time.strftime("%H%M%S") + f"_{len(os.listdir(d)):03d}"
        with open(os.path.join(d, name + ".raw"), "wb") as f:
            f.write(payload[128:])
        with open(os.path.join(d, name + ".txt"), "w") as f:
            f.write(head + "\n")

    def on_msg(self, gun, writer, msg):
        p = msg.split(",")
        try:
            if p[0] == "m" and len(p) == 3:
                gun.move(float(p[1]), float(p[2]))
            elif p[0] == "b" and len(p) == 3:
                gun.button(p[1], p[2] == "1")
            elif p[0] == "r":
                t = asyncio.get_running_loop().create_task(gun.offscreen_reload())
                self.tasks.add(t)
                t.add_done_callback(self.tasks.discard)
            elif p[0] == "p":
                ws_send(writer, msg)
        except ValueError:
            pass

    async def watchdog(self):
        while True:
            await asyncio.sleep(0.5)
            now = time.monotonic()
            for p, gun in self.guns.items():
                if gun.held and now - gun.last_msg > QUIET_RELEASE_S:
                    log(f"P{p} quiet {QUIET_RELEASE_S} s with buttons held: releasing them")
                    gun.release_all()

    def close(self):
        for gun in self.guns.values():
            gun.close()
        self.keys.close()


def local_peer(addr):
    """Phones on the home network only: private, link-local or loopback addresses."""
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_link_local or ip.is_loopback


def local_host(host):
    """The Host the page was loaded from must be the box itself: a local address or a bare / .local name.
    (Stops a web page that re-points its own domain name at the box.)"""
    name = urlsplit("//" + host).hostname or ""
    try:
        ipaddress.ip_address(name)
        return local_peer(name)
    except ValueError:
        return "." not in name or name.endswith(".local")


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # UDP connect sends no packet; it only picks the outgoing interface.
        s.connect(("192.0.2.1", 9))   # TEST-NET address: picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "<box-ip>"
    finally:
        s.close()


async def run(a):
    srv = Server(a.players, a.dry_run, a.save_snaps)
    loop = asyncio.get_running_loop()
    # A phone that hasn't accepted the self-signed certificate yet makes noisy TLS errors; drop them.
    loop.set_exception_handler(lambda _loop, _ctx: None)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(a.cert, a.key)
    servers = [await asyncio.start_server(srv.handle, a.host, a.https_port, ssl=ctx)]
    if a.http_port:
        try:
            servers.append(await asyncio.start_server(srv.handle, a.host, a.http_port))
        except OSError as e:
            log(f"plain http port {a.http_port} not available ({e.strerror}); carrying on with HTTPS only")
            a.http_port = 0
    ip = a.host if a.host not in ("0.0.0.0", "::", "") else lan_ip()
    log(f"PhoneGun ready, players={a.players}. On the phone open: https://{ip}:{a.https_port}"
        + (f"  (plain http fallback: http://{ip}:{a.http_port})" if a.http_port else ""))
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    dog = loop.create_task(srv.watchdog())
    await stop.wait()
    dog.cancel()
    for s in servers:
        s.close()
    srv.close()
    log("PhoneGun stopped")


def main():
    ap = argparse.ArgumentParser(description="PhoneGun: phone light gun server for Batocera")
    ap.add_argument("--players", type=int, default=1, choices=[1, 2, 3, 4])
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--https-port", type=int, default=8443)
    ap.add_argument("--http-port", type=int, default=0, help="plain http port, 0 = off (no camera or gyro over http, touchpad only)")
    ap.add_argument("--cert", default=os.path.join(HERE, "cert.pem"))
    ap.add_argument("--key", default=os.path.join(HERE, "key.pem"))
    ap.add_argument("--dry-run", action="store_true", help="log events instead of creating devices")
    ap.add_argument("--save-snaps", action="store_true", help="debug: keep camera frames the page sends (?debug) in ./snaps")
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
