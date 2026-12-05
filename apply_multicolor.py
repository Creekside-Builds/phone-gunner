#!/usr/bin/env python3
# PhoneGun: add a "multi" gun-border colour to Batocera's configgen: top red, right blue, bottom (dark) green,
# left magenta, so the phone camera can tell the four sides apart. MIT licence, see LICENSE.
# (Yellow and bright green blow out to white on a phone camera, so they are not used.)
# Batocera's system files reset at reboot, so phonegun.sh start runs this every time. Idempotent.
# phonegun.sh turns the colours on with controllers.guns.borderscolor=multi, only when this patch is in.
import glob
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MARK = "# PhoneGun patch"
COLOURS = '["#ff0000", "#0000ff", "#00a000", "#c000c0"]'

# configgen lives under the system python, whose version changes between Batocera releases.
hits = sorted(glob.glob("/usr/lib/python3*/site-packages/configgen/utils/bezels.py"))
if not hits:
    print("multicolour border patch: configgen bezels.py not found, skipped")
    raise SystemExit(0)
F = hits[-1]
BACKUP = os.path.join(HERE, "bezels.py.orig")


def batocera_version():
    try:
        with open("/usr/share/batocera/batocera.version") as v:
            return v.read().strip()
    except OSError:
        return "unknown"


def write_checked(path, text):
    compile(text, path, "exec")   # never leave Batocera with a file that does not parse
    tmp = path + ".phonegun_tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, os.stat(path).st_mode)
    os.replace(tmp, path)


src = open(F).read()
if MARK in src:
    new_src = re.sub(r'multi = \[[^\]]*\]', 'multi = ' + COLOURS, src)
    if new_src != src:
        write_checked(F, new_src)
        print("multicolour border patch: colours updated")
    else:
        print("multicolour border patch already in place")
    raise SystemExit(0)

# Not patched = the clean file of the Batocera running now: refresh the backup from it, every time,
# with its version, so an uninstall after a Batocera upgrade never puts an old file back.
with open(BACKUP, "w") as b:
    b.write(src)
with open(BACKUP + ".version", "w") as v:
    v.write(batocera_version() + "\n")

old_draw = '''    for shape in innerShapes:
        imgnewdraw.rectangle(shape, fill=innerBorderColor)'''
# Four colours only when the border is exactly four strips; anything else draws plain white.
new_draw = '''    # PhoneGun patch: "multi" = top red, right blue, bottom green, left magenta (the camera tells the sides apart)
    multi = ''' + COLOURS + '''
    for i, shape in enumerate(innerShapes):
        if innerBorderColor == "multi":
            fill = multi[i] if len(innerShapes) == 4 else "#ffffff"
        else:
            fill = innerBorderColor
        imgnewdraw.rectangle(shape, fill=fill)'''
old_cfg = '''    if "controllers.guns.borderscolor" in config:
'''
new_cfg = '''    if "controllers.guns.borderscolor" in config:
        if config["controllers.guns.borderscolor"] == "multi":  # PhoneGun patch
            return "multi"
'''
if src.count(old_draw) != 1 or src.count(old_cfg) != 1:
    print("multicolour border patch: this Batocera's bezels.py is different, NOT patched (borders stay one colour)")
    raise SystemExit(0)
write_checked(F, src.replace(old_draw, new_draw).replace(old_cfg, new_cfg))
print("multicolour border patch applied")
