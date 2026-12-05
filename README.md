# Phone Gunner

**Play light-gun games with your phone, after about a 5-minute setup.** Or hand [`AGENTS.md`](AGENTS.md) to your AI agent and let it do the setup.

Phone Gunner ("PhoneGun" in the files and commands) turns your phone into a light gun on Batocera. No app, no extra hardware. The phone opens a web page served by your Batocera box and aims with its camera (gyro fills in between frames). Batocera sees it as a real light gun. 1–2 players tested; 3–4 players are experimental.

![The Phone Gunner page on a phone: camera view of the TV with its four-colour border found, FIRE on the right, RELOAD and PEDAL on the left](docs/screenshot.jpg)

Made by Creekside Builds. Free and open source (MIT). If it brings you some fun, you can buy us a coffee: *(link coming)*.

## What you need
- A Batocera PC (x86_64). Made on Batocera v42; other versions are untested, and the patches skip themselves if Batocera's code differs.
- A phone with Chrome (Android tested), on the same network as the box.
- SSH access to the box (Batocera's default: user `root`, password `linux`), or its network share.

## Install
1. Copy the `phonegun` folder to the box as `/userdata/system/phonegun`. The network share works: `\\BATOCERA\share\system\phonegun`.
2. Start it over SSH: `bash /userdata/system/phonegun/phonegun.sh start 2`. The number is the players, 1–4.
   - The first start makes an HTTPS certificate just for your box, with Batocera's `openssl`.
3. The log prints an address like `https://192.168.1.50:8443`. Open it in Chrome on the phone.
   - You'll get a certificate warning once: tap **Advanced → Proceed**. The certificate was made on your own box, so the warning is expected.
   - Tap **TAP TO START** and allow the camera and motion sensors.
4. Point the phone at the TV and launch a light-gun game.

Stop it with `bash /userdata/system/phonegun/phonegun.sh stop`. PhoneGun only runs when you start it; nothing runs at boot.

## Controls (on the phone)
- **FIRE** (right thumb) shoots.
- **RELOAD** is the gun's reload button. In settings you can switch it to "shoot off-screen" instead.
- **A, B, START, COIN** (= select): the gun's other buttons.
- **PEDAL** works for players 1–2 (Batocera's pedal keys C and V).
- **AIM FIX** (camera aim): if the aim is off, point at the middle of the TV and press it.
- **RE-CENTER** (gyro aim): hold it while pointing at the middle of the TV when the aim drifts.
- **Settings:** aim mode (camera, gyro, touchpad), turn-for-full-width, steadiness, flip switches.

## How it aims
- **Camera aim needs the gun border.** Batocera draws a border around light-gun games. While PhoneGun runs, the border gets four colours (top red, right blue, bottom green, left magenta), so the camera can find the screen and tell its sides apart.
- **Where the border shows:** RetroArch, MAME and PCSX2 gun games. Dolphin and RPCS3 may not draw it; use gyro or touchpad aim there.
- **Your camera pictures stay on the phone.** Only the aim point and button presses go to the box, unless you switch on the debug mode yourself (it saves frames on your own box).

## Works so far
- **PS1 (SwanStation):** Time Crisis.
- **Wii (Dolphin):** House of the Dead 2 & 3 Return, 2 players.
- **In progress:**
  - PS2 Time Crisis games (PCSX2 needs a "calibration shot"; PhoneGun sends one while those games run);
  - PS2 2-player;
  - 3–4 players.
- **Real light guns plugged in?** In our Wii test, Batocera gave them the first player slots, and the phones became the next players. That's handy for adding players 3–4. To play with phones as players 1–2, unplug or switch off the real guns first.
- **iPhone:** untested and may not work (Safari can refuse the self-signed certificate).
- This is a hobby project, shared as-is. Bug reports are welcome (include `/userdata/system/logs/phonegun.log`); fixes come when we have time.

## Roadmap
- **Multi-camera aim (next).** Use the phone's ultrawide camera to keep the whole border in view up close or at the screen edges, the main camera for precision, and switch between them automatically.
- PS2 Time Crisis games and PS2 2-player, out of "in progress".
- 3–4 players, out of "experimental".
- iPhone (Safari and the self-signed certificate).
- Testing on newer Batocera versions.

## What PhoneGun changes, and how to undo it
- **On start:**
  - a udev rule in `/run`, gone at reboot;
  - three settings in `batocera.conf`: crosshairs on (a phone has no sights), and the four-colour border (only if the border patch went in);
  - two small patches to Batocera's configgen (the four-colour border, and Wii buttons for phone guns). If your Batocera's code is different, a patch skips itself and says so.
- **On stop:** your own values for those three settings come back. Your `batocera.conf` from the last start is kept as `batocera.conf.bak_phonegun`.
- **The two patches stay until you reboot (or uninstall).** Don't run `batocera-save-overlay` while they're in: that would make them permanent.
- **Uninstall:** `bash /userdata/system/phonegun/phonegun.sh uninstall`. It stops PhoneGun and puts Batocera's own files back (or tells you to reboot). Then `rm -r /userdata/system/phonegun`.

## Security
- **A gun acts like a mouse on the box's screen.** Absolute pointer plus left, middle and right clicks reach whatever is on screen: games, the file manager, Kodi.
- **Only devices on your local network can connect,** and the gun socket only accepts the PhoneGun page itself (other web pages can't open it). Phones reaching the box over a VPN address (Tailscale's 100.64.x.x) are refused too.
- While PhoneGun runs, anyone on your network who opens the page can take a free gun slot. Stop it when you're done.
- The box's HTTPS key (`key.pem`) sits in the PhoneGun folder, which Batocera's network share can read. It only protects the gun page.
- Plain HTTP is off. To turn it on: `PHONEGUN_ARGS="--http-port 8080" bash /userdata/system/phonegun/phonegun.sh start` (touchpad aim only; phones give the camera and gyro to HTTPS pages only).

## Files
- `phonegun.sh`: start / stop / status / uninstall.
- `phonegun_server.py`: the server (Python standard library only): the web page, the WebSocket input, and virtual guns via uinput.
- `index.html`: the phone page (camera and gyro aim, buttons, settings).
- `apply_multicolor.py`, `apply_dolphin.py`: the two configgen patches.
- `99-phonegun.rules`: marks the phone guns as light guns for Batocera.
- `AGENTS.md`: setup steps and rules for an AI agent doing the install for you.

## Licence
MIT, see `LICENSE`.
