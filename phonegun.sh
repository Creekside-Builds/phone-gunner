#!/bin/bash
# Phone Gunner (PhoneGun for short): start / stop the phone light gun on Batocera. MIT licence, see LICENSE.
# Runs only when you start it: not a service, nothing at boot.
#   bash /userdata/system/phonegun/phonegun.sh start [players 1-4] | stop | status | uninstall
DIR=/userdata/system/phonegun
PID_FILE=/var/run/phonegun.pid
LOG=/userdata/system/logs/phonegun.log
RULE=/run/udev/rules.d/99-phonegun.rules
CONF="${PHONEGUN_CONF:-/userdata/system/batocera.conf}"
SAVED="$DIR/settings_before_start"
MARK="# PhoneGun patch"
CONFIGGEN_GLOB=/usr/lib/python3*/site-packages/configgen

running() {
    [ -f "$PID_FILE" ] || return 1
    local pid
    pid="$(cat "$PID_FILE" 2>/dev/null)"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 1
    # only our own server, never whatever process got that number later
    grep -q phonegun_server "/proc/$pid/cmdline" 2>/dev/null
}

batocera_version() { cat /usr/share/batocera/batocera.version 2>/dev/null || echo unknown; }

# newest configgen file by relative path, e.g. utils/bezels.py
configgen_file() { ls $CONFIGGEN_GLOB/"$1" 2>/dev/null | tail -n 1; }

key_pat() { printf '^%s=' "${1//./\\.}"; }

# set_conf KEY VALUE: replace the line(s) if the key exists, else append on a new line.
set_conf() {
    local key="$1" val="$2" pat esc
    pat="$(key_pat "$key")"
    esc="$(printf '%s' "$val" | sed 's/[\\|&]/\\&/g')"
    if grep -q "$pat" "$CONF"; then
        sed -i "s|$pat.*|$key=$esc|" "$CONF"
    else
        # a file without a final newline would glue our key onto its last line
        [ -s "$CONF" ] && [ -n "$(tail -c1 "$CONF")" ] && echo >> "$CONF"
        echo "$key=$val" >> "$CONF"
    fi
}

del_conf() { sed -i "/$(key_pat "$1")/d" "$CONF"; }

# The settings PhoneGun changes while it runs: crosshairs on (a phone has no sights), and the
# four-colour gun border the camera aims by, only when the border patch is really in place.
ALL_KEYS="wii.dolphin_crosshair ps2.pcsx2_crosshairs controllers.guns.borderscolor"
wanted_keys() {
    echo "wii.dolphin_crosshair=1 ps2.pcsx2_crosshairs=1"
    local bz
    bz="$(configgen_file utils/bezels.py)"
    [ -n "$bz" ] && grep -q "$MARK" "$bz" && echo "controllers.guns.borderscolor=multi"
}

# Remember the user's values once (a crashed run keeps the first copy), then set ours.
apply_settings() {
    local keys kv k
    keys="$(wanted_keys)"
    if [ ! -f "$SAVED" ]; then
        # first start since the last stop: back up batocera.conf and remember ALL three keys,
        # whichever get set now (a crashed run keeps both, so stop always returns the user's values)
        cp -p "$CONF" "$CONF.bak_phonegun"
        : > "$SAVED.tmp"
        for k in $ALL_KEYS; do
            # "key=value" = it was set (the last line wins, as for Batocera); a bare "key" = it was not set
            if grep -q "$(key_pat "$k")" "$CONF"; then grep "$(key_pat "$k")" "$CONF" | tail -n 1 >> "$SAVED.tmp"; else echo "$k" >> "$SAVED.tmp"; fi
        done
        mv "$SAVED.tmp" "$SAVED"
    fi
    for kv in $keys; do set_conf "${kv%%=*}" "${kv#*=}"; done
}

restore_settings() {
    [ -f "$SAVED" ] || return 0
    local line
    while IFS= read -r line; do
        case "$line" in
            *=*) set_conf "${line%%=*}" "${line#*=}" ;;
            ?*) del_conf "$line" ;;
        esac
    done < "$SAVED"
    rm -f -- "$SAVED"
}

# A certificate made on this box on first start (the phone browser only gives motion sensors and the
# camera to HTTPS pages). Never shipped with the download.
make_cert() {
    [ -f "$DIR/cert.pem" ] && [ -f "$DIR/key.pem" ] && return 0
    if ! command -v openssl >/dev/null 2>&1; then
        echo "openssl not found: cannot make the HTTPS certificate PhoneGun needs"
        return 1
    fi
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=PhoneGun" \
        -keyout "$DIR/key.pem" -out "$DIR/cert.pem" >/dev/null 2>&1 || { echo "certificate creation failed"; return 1; }
    chmod 600 "$DIR/key.pem"
    echo "made a new HTTPS certificate for this box"
}

stop_server() {
    if running; then
        local pid i
        pid="$(cat "$PID_FILE")"
        kill "$pid"
        for i in 1 2 3 4 5 6; do
            kill -0 "$pid" 2>/dev/null || break
            sleep 0.5
        done
        kill -0 "$pid" 2>/dev/null && kill -9 "$pid"
    fi
    rm -f /var/run/phonegun.pid /run/udev/rules.d/99-phonegun.rules
    udevadm control --reload
}

case "$1" in
    start)
        if running; then
            echo "PhoneGun already running (pid $(cat "$PID_FILE"))"
            exit 0
        fi
        PLAYERS="${2:-1}"
        case "$PLAYERS" in 1|2|3|4) ;; *) echo "players must be 1-4"; exit 1 ;; esac
        cd "$DIR" || exit 1
        make_cert || exit 1
        # The udev rule must be in place before the virtual guns appear.
        # /run is wiped at reboot, so nothing is left behind.
        mkdir -p /run/udev/rules.d
        cp "$DIR/99-phonegun.rules" "$RULE"
        udevadm control --reload
        # Batocera's system files reset at reboot, so the two small patches are re-applied every start.
        # They stay until reboot (or uninstall); never run batocera-save-overlay while they are in.
        python3 "$DIR/apply_multicolor.py"
        python3 "$DIR/apply_dolphin.py"
        apply_settings
        mkdir -p "$(dirname "$LOG")"
        # PHONEGUN_ARGS: extra server options, e.g. PHONEGUN_ARGS="--https-port 9443" if 8443 is taken
        # (intentionally unquoted so it splits into separate options)
        nohup nice -n 5 python3 -u "$DIR/phonegun_server.py" --players "$PLAYERS" $PHONEGUN_ARGS > "$LOG" 2>&1 &
        echo $! > "$PID_FILE"
        sleep 1.5
        if ! running; then
            echo "PhoneGun did not start:"
            tail -n 8 "$LOG"
            stop_server
            restore_settings
            exit 1
        fi
        tail -n 5 "$LOG"
        ;;
    stop)
        stop_server
        restore_settings
        echo "PhoneGun stopped (your settings are back)"
        ;;
    status)
        if running; then
            echo "running (pid $(cat "$PID_FILE"))"
            tail -n 5 "$LOG"
        else
            echo "stopped"
        fi
        ;;
    uninstall)
        stop_server
        restore_settings
        # Put Batocera's own files back now, but only a backup taken from this same Batocera version
        # and only over a file that really carries our patch. Otherwise a reboot restores them.
        now="$(batocera_version)"
        for rel in utils/bezels.py generators/dolphin/dolphinControllers.py; do
            f="$(basename "$rel")"
            dest="$(configgen_file "$rel")"
            [ -n "$dest" ] && grep -q "$MARK" "$dest" || continue
            if [ "$now" != unknown ] && [ -f "$DIR/$f.orig" ] && [ "$(cat "$DIR/$f.orig.version" 2>/dev/null)" = "$now" ]; then
                cp -p "$DIR/$f.orig" "$dest.phonegun_tmp" && mv "$dest.phonegun_tmp" "$dest" && echo "restored $dest"
            else
                echo "$dest is still patched: reboot Batocera to restore it"
            fi
        done
        echo "PhoneGun is off. Left behind: $CONF.bak_phonegun (your batocera.conf from the last start) and $LOG."
        echo "To delete PhoneGun completely: rm -r /userdata/system/phonegun"
        ;;
    *)
        echo "usage: bash $0 start [1-4] | stop | status | uninstall"
        exit 1
        ;;
esac
