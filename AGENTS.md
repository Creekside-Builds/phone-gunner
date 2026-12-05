# Setting up Phone Gunner: instructions for an AI agent

You are an AI coding agent (Claude Code, Codex, or similar) asked to set up Phone Gunner on the user's Batocera box. Phone Gunner turns a phone into a light gun. Follow these steps in order. Check each step's result before you go on. Stop and ask the user whenever this file says so or something doesn't match.

## What you need from the user (ask once, up front)
1. **The box's IP address:** Batocera menu → Network Settings, or the router's device list.
2. **SSH access:**
   - Most agents can't answer an interactive password or host-key prompt. Ask the user to set up an SSH key for the box first, or to run the ssh/scp lines below themselves.
   - Never use `sshpass`, never type the default password, and never pass `StrictHostKeyChecking=no`.
3. **How many players:** 1–4. 1–2 are tested; 3–4 are experimental.
4. **This folder** (the `phonegun` folder from the download) on the machine you run on.

## Steps
1. **Check the box.**
   - Run `ssh root@<ip> 'uname -m; cat /usr/share/batocera/batocera.version; command -v openssl python3'`.
   - You want `x86_64`, a version line, and both paths printed. If any is missing, stop and tell the user. Phone Gunner is made on Batocera v42 (x86_64).
2. **Check for an existing install.**
   - Run `ssh root@<ip> 'ls /userdata/system/phonegun 2>/dev/null && bash /userdata/system/phonegun/phonegun.sh status'`.
   - If it's running: ask the user, then stop it (`bash /userdata/system/phonegun/phonegun.sh stop`) BEFORE copying. A copy over a running server leaves the old code running.
3. **Copy the folder.**
   - Run `scp -r phonegun root@<ip>:/userdata/system/`.
   - This only adds `/userdata/system/phonegun`. Copy nothing anywhere else.
4. **Start it.**
   - Run `ssh root@<ip> 'bash /userdata/system/phonegun/phonegun.sh start <players>'`.
   - Expect "made a new HTTPS certificate" on the first run, a line from each patch ("applied", "already in place" or "skipped"), and `PhoneGun ready ... https://<ip>:<port>`.
   - Use the address that log line prints from here on (port 8443 by default).
   - If it says "did not start", read the log lines it prints. Port 8443 busy → `PHONEGUN_ARGS="--https-port 9443"` before `bash`. Anything else → stop and show the user.
5. **Hand over to the user's phone.** Tell the user:
   - open the address from the `PhoneGun ready` line in Chrome on the phone;
   - accept the certificate warning (Advanced → Proceed; the certificate was made on their own box);
   - tap TAP TO START;
   - allow the camera and motion sensors.
6. **Confirm the phone is connected.**
   - Run `ssh root@<ip> 'grep "connected from" /userdata/system/logs/phonegun.log | tail -n 2; grep -c "PhoneGun P" /proc/bus/input/devices'`.
   - You want `P1 connected from ...` and a device count of at least the player count.
7. **Tell the user how to play and stop.**
   - Launch any light-gun game; camera aim needs the gun border, which shows in RetroArch, MAME and PCSX2 games.
   - Stop: `bash /userdata/system/phonegun/phonegun.sh stop`. It puts their settings back.
   - Tell the user a phone gun acts like a mouse on the box's screen while it runs, so they should stop it when they're done playing.

## Rules while you work
- **Never run `batocera-save-overlay`.** It would make Phone Gunner's two small system patches permanent.
- **Don't edit `batocera.conf` yourself.** The script saves the user's values on start and restores them on stop. A hand edit breaks that.
- **Don't reboot, update Batocera, install packages, or change network or password settings** unless the user asks.
- **Don't open, print or copy `key.pem`.** It is the box's own HTTPS key, made on first start.
- **If a patch prints "NOT patched", report it. Don't force it.** It means this Batocera's code is different; Phone Gunner still works with one-colour borders or default Wii buttons.
- **Don't pass `--http-port`, `--save-snaps` or `--host`, and don't forward the port on the router,** unless the user asks.
- **Only touch `/userdata/system/phonegun`.** The script itself manages its rule in `/run`, two configgen files, and the `batocera.conf` keys.

## Uninstall (only if the user asks)
1. Run `ssh root@<ip> 'bash /userdata/system/phonegun/phonegun.sh uninstall'`, then report what it printed.
2. Delete the folder only after the user says yes: `ssh root@<ip> 'rm -r /userdata/system/phonegun'`.

## If something goes wrong
- **The phone shows a certificate warning every time:** normal for a self-signed certificate. Proceed once per browser.
- **No camera or gyro on the phone:** the page must be opened with `https://`, not `http://`.
- **The aim is off or drifting:** in camera aim, point at the middle of the TV and press AIM FIX. In gyro aim, hold RE-CENTER.
- **No border in a game:** that emulator may not draw Batocera's gun border (Dolphin, RPCS3). Switch the phone to gyro or touchpad aim in its settings.
- **Logs for a bug report:** `/userdata/system/logs/phonegun.log`.
