#!/bin/sh
# HARDWARE TEST: temporarily terminates/restarts AVA. Authorized use only.
# No firmware/config changes. Stays idle until explicit finish; restores only when stationary.
# A stuck kernel cannot be repaired by this guard. Do not run on another model.
set -u
I=/data/xiaomi_1c_camera
R=/tmp/xiaomi_1c_camera_runtime
PATH=/data/bin:/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin
export PATH
cd / || exit 1
# Require a freshly observed PID; never reuse a historical run's PID.
old=${1:?pass the freshly verified original AVA PID}
case "$old" in ''|*[!0-9]*) exit 2;; esac
test "$(pidof ava)" = "$old" || exit 2
test "$(readlink /proc/$old/exe)" = /usr/bin/ava || exit 3
test -f "$I/probe.so" || exit 4
mkdir -p "$R" || exit 4
chmod 700 "$R" || exit 4
rm -f "$R/disable" "$R/finish" "$R/lease" "$R/viewer.lock"
# Owner explicitly authorized first loading away from the dock.
# Restart may interrupt an active task; original PID/executable checks still apply.
# Optional guard used only by the HA automatic recovery path.
if test "${2:-}" = stationary; then
    robot_state=$("$I/control" status) || exit 12
    case "$robot_state" in docked|idle) ;; *) exit 12;; esac
fi
kill -TERM "$old" || exit 7
n=0
while kill -0 "$old" 2>/dev/null; do
    n=$((n+1))
    if test "$n" -ge 10; then echo 'original did not exit; no replacement started'; exit 8; fi
    sleep 1
done
unset LD_PRELOAD
restore() {
    trap - HUP INT TERM
    if ! kill -0 "$wrapped" 2>/dev/null; then
        test -z "$(pidof ava)" || { echo 'another AVA exists'; exit 11; }
        "$I/launch" </dev/null >/dev/null 2>&1 &
        echo "$!" > "$R/restored.pid"
        echo 'original environment restored after process exit'
        return
    fi
    # Never stop navigation while moving; defer cleanup without pausing the task.
    while :; do
        robot_state=$("$I/control" status) || robot_state=unknown
        case "$robot_state" in docked|paused|idle) break;; esac
        kill -0 "$wrapped" 2>/dev/null || break
        sleep 5
    done
    if kill -0 "$wrapped" 2>/dev/null; then
        test "$(readlink /proc/$wrapped/exe)" = /usr/bin/ava || exit 9
        kill -TERM "$wrapped"
        n=0
        while kill -0 "$wrapped" 2>/dev/null; do
            n=$((n+1))
            if test "$n" -ge 10; then echo 'wrapped AVA did not exit; manual recovery required'; exit 10; fi
            sleep 1
        done
    fi
    if test -n "$(pidof ava)"; then echo 'another AVA exists; avoid duplicate'; exit 11; fi
    "$I/launch" </dev/null >/dev/null 2>&1 &
    echo "$!" > "$R/restored.pid"
    echo 'original environment restored'
}
"$I/launch" probe </dev/null >/dev/null 2>&1 &
wrapped=$!
echo "$wrapped" > "$R/wrapped.pid"
trap 'restore; exit' HUP INT TERM
tick=0
while :; do
    kill -0 "$wrapped" 2>/dev/null || break
    test ! -f "$R/finish" || break
    sleep 1
    tick=$((tick+1))
done
restore
