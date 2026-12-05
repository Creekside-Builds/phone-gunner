#!/usr/bin/env python3
"""PhoneGun: Wii (Dolphin) button patch for Batocera's configgen. MIT licence, see LICENSE.

Batocera writes WiimoteNew.ini from the gun on every Wii launch. For PhoneGun guns only, this patch changes it so that:
  - the phone's A button (BTN_3) = Wii A, on its own;
  - the phone's RELOAD (BTN_RIGHT) = hide the Wii pointer + pull the trigger = an off-screen shot
    (HOTD 2&3 Return reloads by shooting off-screen; Dolphin can't move the pointer past the screen edge).
Real guns (RS3 etc.) are untouched: the patch checks the device name, and if that name is not
available in this Batocera version the patch does nothing for any gun.

Batocera's system files reset at reboot, so phonegun.sh re-applies this on every start. Idempotent.
"""
import glob
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARK = "# PhoneGun patch"
# configgen lives under the system python, whose version changes between Batocera releases.
_hits = sorted(glob.glob("/usr/lib/python3*/site-packages/configgen/generators/dolphin/dolphinControllers.py"))
TARGET = Path(_hits[-1]) if _hits else None
BACKUP = HERE / "dolphinControllers.py.orig"

A1 = """                buttons = guns[nplayer-1].buttons
"""
# locals()/globals().get: a Batocera version without the gundevname variable gets {} (no change) instead
# of a NameError on every Wii launch with a gun.
B1 = """                buttons = guns[nplayer-1].buttons
                # PhoneGun patch: phone A = BTN_3 -> Wii A; RELOAD (BTN_RIGHT) = hide pointer + trigger (off-screen shot)
                pg_name = str(locals().get("gundevname") or globals().get("gundevname") or "")
                pg_over = {"a": "BTN_3", "b": "BTN_LEFT` | `BTN_RIGHT", "2": ""} if pg_name.strip().startswith("PhoneGun") else {}
"""
A2 = """                    f.write(f"{dolphinMappingNames[btn]} = `{val}`\\n")
"""
B2 = """                    if btn in pg_over:
                        val = pg_over[btn]
                    f.write(f"{dolphinMappingNames[btn]} = `{val}`\\n")
"""
A3 = """                if "gun_ir_right" not in metadata:
                    f.write("IR/Right = `Axis 0+`\\n")
"""
B3 = A3 + """                if pg_over:
                    f.write("IR/Hide = `BTN_RIGHT`\\n")
"""


def batocera_version() -> str:
    try:
        return Path("/usr/share/batocera/batocera.version").read_text().strip()
    except OSError:
        return "unknown"


def main() -> int:
    if TARGET is None:
        print("dolphin PhoneGun patch: dolphinControllers.py not found, skipped")
        return 0
    src = TARGET.read_text()
    if MARK in src:
        print("dolphin PhoneGun patch already in place")
        return 0
    # Not patched = the clean file of the Batocera running now: refresh the backup from it, with its version.
    BACKUP.write_text(src)
    Path(str(BACKUP) + ".version").write_text(batocera_version() + "\n")
    for a in (A1, A2, A3):
        if src.count(a) != 1:
            print("dolphin PhoneGun patch: this Batocera's Dolphin code is different, NOT patched (Wii A/RELOAD keep the defaults)")
            return 0
    new = src.replace(A1, B1, 1).replace(A2, B2, 1).replace(A3, B3, 1)
    compile(new, str(TARGET), "exec")   # never leave Batocera with a file that does not parse
    tmp = Path(str(TARGET) + ".phonegun_tmp")
    tmp.write_text(new)
    os.chmod(tmp, TARGET.stat().st_mode)
    os.replace(tmp, TARGET)
    print("dolphin PhoneGun patch applied")
    return 0


if __name__ == "__main__":
    sys.exit(main())
