#!/bin/sh
# Show a desktop notification, or skip quietly when that is not possible.
#
# Usage: notify-desktop.sh [-u low|normal|critical] SUMMARY [BODY]
#
# Meant for the CPU temperature monitor's trigger commands. It always exits 0,
# so a missing desktop never counts as a failed trigger; the reason it skipped
# goes to stderr, which the monitor writes to alert_file when
# log_level = DEBUG.
#
# Requirements for a notification to actually appear:
#   * notify-send installed:  sudo apt install libnotify-bin
#   * A graphical desktop session (e.g. Raspberry Pi OS desktop) that is
#     logged in as the SAME user the service runs as (User= in
#     RPi-cpu-temp-monitor.service, darrenk). Notifications to another user's
#     desktop are not possible this way.
#   * A notification daemon running in that desktop. Full desktops include
#     one; a bare window manager or kiosk setup may not.
# A systemd service is not part of the desktop login, so this script points
# notify-send at the user's session bus, /run/user/<uid>/bus. No DISPLAY or
# WAYLAND_DISPLAY is needed; notifications go over D-Bus.

urgency=normal
if [ "$1" = "-u" ]; then
    urgency=$2
    shift 2
fi
[ -n "$1" ] || { echo "usage: $0 [-u urgency] SUMMARY [BODY]" >&2; exit 0; }

if ! command -v notify-send >/dev/null 2>&1; then
    echo "desktop notification skipped: notify-send not installed" \
         "(sudo apt install libnotify-bin)" >&2
    exit 0
fi

if [ -z "$DBUS_SESSION_BUS_ADDRESS" ]; then
    bus=/run/user/$(id -u)/bus
    if [ ! -S "$bus" ]; then
        echo "desktop notification skipped: no session bus at $bus" \
             "(user not logged in)" >&2
        exit 0
    fi
    export DBUS_SESSION_BUS_ADDRESS=unix:path=$bus
fi

# timeout: never let a stuck D-Bus call hold up the monitor.
if ! timeout 10 notify-send -u "$urgency" -a "CPU temperature monitor" \
        "$1" "${2:-}"; then
    echo "desktop notification skipped: notify-send failed" \
         "(no desktop or notification daemon running?)" >&2
fi
exit 0
