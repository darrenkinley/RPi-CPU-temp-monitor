# RPi CPU temperature monitor

A small daemon for a Raspberry Pi that watches the CPU temperature, keeps a
log of what it finds, and runs commands of your choice when the CPU gets too
hot and again when it cools down. Out of the box those commands show a
warning on a picframe3 digital picture frame and clear it afterwards.

## How it works

Every `check_interval` seconds the monitor reads the kernel's thermal sensor
(`/sys/class/thermal/thermal_zone0/temp`; no root needed).

| Temperature | What happens |
|---|---|
| Above `threshold_c_high` | A line is written to the log file, `trigger_command_high` runs, then the monitor waits `cooldown_interval` seconds. This repeats while it stays that hot. |
| At or below `threshold_c_low`, after an alert | A "cleared" line is written and `trigger_command_low` runs, once. |
| In between | Nothing. The gap stops it flapping between alert and clear. |

Example log:

```
2026-12-15T19:48:04 CPU temperature 75.0C exceeds threshold 70.0C
    trigger_command_high exit 0
2026-12-15T19:54:10 CPU temperature 64.0C back down to threshold 65.0C or below; cleared
    trigger_command_low exit 0
```

## Files

| File | Purpose |
|---|---|
| `RPi-cpu-temp-monitor.py` | The monitor. |
| `RPi-cpu-temp-monitor.conf` | Its settings (see [Configuration](#configuration)). |
| `RPi-cpu-temp-monitor.service` | systemd unit that runs it at boot. |
| `RPi-cpu-temp-monitor.logrotate` | Rotates the log daily and deletes rotated logs after 31 days. |
| `frame_display_message.py` | Shows or clears a message on the picframe3 picture frame. |
| `desktop_notify.sh` | Sends a desktop notification, or skips quietly when there is no desktop. |
| `RPi-cpu-temp-monitor.log` | The log file (created when first written; not in git). |

## Requirements

- Raspberry Pi OS (or any Linux with `/sys/class/thermal`), Python 3, systemd.
  The monitor uses only the Python standard library.
- `logrotate` (installed on Raspberry Pi OS by default).
- For the picture-frame warning: picframe3, with
  `viewer.overlay_image: /dev/shm/picframe-overlay.png` in
  `~/.config/picframe3/config.yaml`. `frame_display_message.py` runs with
  picframe3's own Python (`~/.local/share/picframe3/venv`), which has Pillow,
  and uses the DejaVu Sans Bold font.
- For desktop notifications (optional): see
  [Desktop notifications](#desktop-notifications).

## Installation

The files contain absolute paths for `/home/darrenk/bin/RPi-CPU-temp-monitor`
and run as user `darrenk`. If you install somewhere else or as someone else,
change the paths in `RPi-cpu-temp-monitor.conf`,
`RPi-cpu-temp-monitor.service` (`ExecStart=`, `User=`) and
`RPi-cpu-temp-monitor.logrotate` (the log path and the `su` and `create` lines).

1. Put the files in place and check the settings:

   ```bash
   git clone <this repo> ~/bin/RPi-CPU-temp-monitor   # or copy the folder
   cd ~/bin/RPi-CPU-temp-monitor
   nano RPi-cpu-temp-monitor.conf
   ```

2. Test one check by hand:

   ```bash
   ./RPi-cpu-temp-monitor.py --once; echo $?
   ```

   It prints and logs the reading. Exit code 0 means OK, 1 means over
   `threshold_c_high` (the high trigger ran), and 2 means the check failed.
   Set `threshold_c_high` below the current temperature to test the trigger,
   then set it back.

3. Install and start the service:

   ```bash
   sudo cp RPi-cpu-temp-monitor.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now RPi-cpu-temp-monitor
   ```

4. Install the log rotation rule:

   ```bash
   sudo cp RPi-cpu-temp-monitor.logrotate /etc/logrotate.d/RPi-cpu-temp-monitor
   sudo logrotate -d /etc/logrotate.d/RPi-cpu-temp-monitor   # dry run, changes nothing
   ```

5. Check it is running:

   ```bash
   systemctl status RPi-cpu-temp-monitor
   journalctl -u RPi-cpu-temp-monitor -n 20
   tail -f RPi-cpu-temp-monitor.log
   ```

### After changes

| You changed | Do |
|---|---|
| The `.conf` file or a script | `sudo systemctl restart RPi-cpu-temp-monitor` (the config is read only at startup) |
| The `.service` file | Copy it again, `sudo systemctl daemon-reload`, then restart |
| The `.logrotate` file | Copy it again; no restart needed |

To stop and remove from startup: `sudo systemctl disable --now RPi-cpu-temp-monitor`.

## Configuration

All settings are in the `[monitor]` section of `RPi-cpu-temp-monitor.conf`.

| Setting | Default | Meaning |
|---|---|---|
| `sensor_path` | `/sys/class/thermal/thermal_zone0/temp` | Sensor file, in millidegrees C. |
| `threshold_c_high` | required | Alert when the temperature is above this (°C). |
| `threshold_c_low` | same as high | After an alert, clear when at or below this (°C). Must not be above `threshold_c_high`. |
| `check_interval` | `60` | Seconds between normal checks. |
| `cooldown_interval` | `300` | Seconds to wait after an alert before checking again. |
| `alert_file` | required | The log file. |
| `alert_mode` | `append` | `append` adds a line per event; `overwrite` keeps only the latest event (DEBUG lines still accumulate after it). |
| `log_level` | `INFO` | `INFO`: start/stop, alerts and trigger results. `DEBUG`: also every reading and trigger output, written to `alert_file` rather than the journal. |
| `trigger_command_high` | empty | Command run on every alert. |
| `trigger_command_low` | empty | Command run once when an alert clears. |
| `trigger_timeout` | `30` | Seconds a trigger command may run before it is killed. |

At DEBUG the log grows by about 1,440 lines (around 100 KB) a day with a
60-second interval; the logrotate rule keeps that in check.

### Trigger commands

Trigger commands run through `/bin/sh` as the service user, so `;`, pipes and
redirection work. In the command text these placeholders are replaced, with
one decimal place:

| Placeholder | Environment variable | Value |
|---|---|---|
| `{temp}` | `$CPU_TEMP_C` | Current temperature |
| `{threshold_high}` | `$CPU_THRESHOLD_HIGH_C` | `threshold_c_high` |
| `{threshold_low}` | `$CPU_THRESHOLD_LOW_C` | `threshold_c_low` |

Each command's exit status is written under its event in the log file.
Failures and timeouts also go to the journal. `%` needs no escaping.

Examples:

```ini
# Warning on the picture frame, cleared when it cools down
trigger_command_high = /home/darrenk/bin/RPi-CPU-temp-monitor/frame_display_message.py "CPU at {temp}°C"
trigger_command_low  = /home/darrenk/bin/RPi-CPU-temp-monitor/frame_display_message.py --clear

# Desktop notification plus the frame warning
trigger_command_high = /home/darrenk/bin/RPi-CPU-temp-monitor/desktop_notify.sh -u critical "CPU temperature high" "CPU at {temp}°C (limit {threshold_high}°C)"; /home/darrenk/bin/RPi-CPU-temp-monitor/frame_display_message.py "CPU at {temp}°C"
```

When several commands are joined with `;`, the logged exit status is the last
one's.

### Picture frame messages

`frame_display_message.py` writes `/dev/shm/picframe-overlay.png`, which
picframe3 draws over the current photo or video within about a second;
`--clear` deletes it. The message stays up until cleared.

```bash
./frame_display_message.py "CPU at 85°C"
./frame_display_message.py --position top --font-size 120 --font-color black --backdrop light "Hello"
./frame_display_message.py --clear
```

Options: `--position top|center|bottom` (default center),
`--font-size 8-400` (default 80), `--font-color red|green|black` (default
red), `--backdrop dark|light|solid|white|none` (default dark).

### Desktop notifications

`desktop_notify.sh [-u low|normal|critical] SUMMARY [BODY]` shows a
notification only when all of these hold:

- `notify-send` is installed: `sudo apt install libnotify-bin`
- a graphical desktop is logged in as the same user the service runs as
  (`User=` in the `.service` file)
- that desktop runs a notification daemon (full desktops do; a bare window
  manager or kiosk setup may not)

Otherwise it skips, says why on stderr (logged at DEBUG), and still exits 0,
so it never fails the trigger. It finds the desktop through the user's session
bus, `/run/user/<uid>/bus`; no `DISPLAY` is needed.

## Command-line options

```
RPi-cpu-temp-monitor.py [-c CONFIG] [--once] [--quiet]
```

| Option | Meaning |
|---|---|
| `-c`, `--config` | Config file (default: `RPi-cpu-temp-monitor.conf` next to the script). |
| `--once` | Check once, log the finding (also when OK), and exit with 0 (OK), 1 (over `threshold_c_high`) or 2 (check failed). Never runs `trigger_command_low`. |
| `-q`, `--quiet` | Print nothing; findings still go to the log file. A config that cannot be read is still reported. Not recommended for the service, whose messages belong in the journal. |

Example cron job, which stays silent:

```
*/5 * * * * /home/darrenk/bin/RPi-CPU-temp-monitor/RPi-cpu-temp-monitor.py --once --quiet
```

## Limitations

- An alert is forgotten when the service restarts: a frame message left up
  then is not cleared until the next alert has come and gone.
- `--once` cannot clear an alert, because a single check has no earlier alert.
- Only one sensor is read (`thermal_zone0` is the CPU on a Raspberry Pi).
