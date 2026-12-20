# RPi CPU temperature monitor

A small daemon for a Raspberry Pi that watches the CPU temperature, logs what
it finds, and runs commands of your choice when the CPU gets too hot and
again when it cools down.

Three notify scripts come with it, for use in those commands or on their own:

| Script | Sends the warning to |
|---|---|
| [`notify-frame.py`](#notify-framepy) | the screen of a picframe3 digital picture frame |
| [`notify-desktop.sh`](#notify-desktopsh) | the Raspberry Pi desktop, as a pop-up notification |
| [`notify-email.py`](#notify-emailpy) | an email address, through Gmail |

As shipped, the config shows a warning on the picture frame and clears it
when the CPU cools down.

## Contents

- [How it works](#how-it-works)
- [Files](#files)
- [Installation](#installation)
- [Configuration](#configuration)
- [Notify scripts](#notify-scripts)
- [Monitor command-line options](#monitor-command-line-options)
- [Limitations](#limitations)

## How it works

Every `check_interval` seconds the monitor reads the kernel's thermal sensor
(`/sys/class/thermal/thermal_zone0/temp`; no root needed).

| Temperature | What happens |
|---|---|
| Above `threshold_c_high` | A line is written to the log file, `trigger_command_high` runs, then the monitor waits `cooldown_interval` seconds. This repeats while it stays that hot. |
| At or below `threshold_c_low`, after an alert | A "cleared" line is written and `trigger_command_low` runs, once. |
| In between | Nothing. The gap stops it flapping between alert and clear. |

While an alert is open, the file `RPi-cpu-temp-monitor.state` exists next to
the config file (same name, `.state` in place of `.conf`). It survives
restarts and reboots, so an alert raised before the service restarted is
still cleared. Deleting it by hand forgets the open alert.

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
| `RPi-cpu-temp-monitor.conf` | Settings for the monitor (`[monitor]`) and for `notify-email.py` (`[email]`). |
| `RPi-cpu-temp-monitor.service` | systemd unit that runs the monitor at boot. |
| `RPi-cpu-temp-monitor.logrotate` | Rotates the log daily and deletes rotated logs after 31 days. |
| `notify-frame.py` | Shows or clears a message on the picture frame. |
| `notify-desktop.sh` | Shows a desktop notification. |
| `notify-email.py` | Sends an email through Gmail. |
| `RPi-cpu-temp-monitor.log` | The log file (created when first written; not in git). |

## Installation

Requirements: Raspberry Pi OS (or any Linux with `/sys/class/thermal`),
Python 3, systemd and logrotate, all present on Raspberry Pi OS. The monitor
uses only the Python standard library. Each notify script has its own
requirements, listed in [Notify scripts](#notify-scripts).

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
   To test the trigger, set `threshold_c_high` below the current temperature,
   run it, then set it back.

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
| The `.conf` file, or renamed or moved a script | `sudo systemctl restart RPi-cpu-temp-monitor` (the config is read only at startup) |
| The contents of a notify script | Nothing; it is run fresh on every trigger |
| The `.service` file | Copy it again, `sudo systemctl daemon-reload`, then restart |
| The `.logrotate` file | Copy it again; no restart needed |

To stop the monitor and remove it from startup:
`sudo systemctl disable --now RPi-cpu-temp-monitor`.

## Configuration

The monitor's settings are in the `[monitor]` section of
`RPi-cpu-temp-monitor.conf`. The defaults below apply when a setting is left
out; the shipped file sets some of them differently (for example
`cooldown_interval = 60`).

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
redirection work. `%` needs no escaping. In the command text these
placeholders are replaced, with one decimal place:

| Placeholder | Environment variable | Value |
|---|---|---|
| `{temp}` | `$CPU_TEMP_C` | Current temperature |
| `{threshold_high}` | `$CPU_THRESHOLD_HIGH_C` | `threshold_c_high` |
| `{threshold_low}` | `$CPU_THRESHOLD_LOW_C` | `threshold_c_low` |

Each command's exit status is written under its event in the log file;
failures and timeouts also go to the journal. Anything a command prints is
logged to `alert_file` when `log_level = DEBUG`.

To use more than one notify script, join them with `;`. Every part runs, but
only the **last** one's exit status is logged, so put the one you most want
to hear about last. For example, all three:

```ini
trigger_command_high = /home/darrenk/bin/RPi-CPU-temp-monitor/notify-desktop.sh -u critical "CPU temperature high" "CPU at {temp}°C (limit {threshold_high}°C)"; /home/darrenk/bin/RPi-CPU-temp-monitor/notify-email.py -s "CPU temperature high" "CPU at {temp}°C (limit {threshold_high}°C)"; /home/darrenk/bin/RPi-CPU-temp-monitor/notify-frame.py "CPU at {temp}°C"
trigger_command_low  = /home/darrenk/bin/RPi-CPU-temp-monitor/notify-frame.py --clear
```

Keep `trigger_timeout` longer than all the parts together can take
(`notify-desktop.sh` gives up after 10 seconds, `notify-email.py` after its
`timeout`, 15 by default).

## Notify scripts

Each script works from the command line as well as in a trigger, so you can
test it by hand before wiring it in. Run any of them with `-h` (or, for
`notify-desktop.sh`, with no arguments) for a usage summary.

| | `notify-frame.py` | `notify-desktop.sh` | `notify-email.py` |
|---|---|---|---|
| Shows | Text over the frame's photo or video | A pop-up notification | An email |
| Stays until | Cleared with `--clear` | The notification daemon hides it | Read |
| Needs | picframe3, Pillow | A logged-in desktop, `notify-send` | A Gmail account with an app password |
| When it can't deliver | Fails (exit 1) | Skips (exit 0) | Skips (exit 0) if not set up; fails (exit 1) if sending fails |

"Skips" means it prints the reason to stderr and exits 0, so a missing
desktop or unfinished email setup never shows up as a failed trigger.

### notify-frame.py

Draws a message in a band across the picture frame's screen, over whatever
photo or video is showing. The message stays up until it is cleared or
replaced: there is one message slot, so a new message replaces the old one.

```
notify-frame.py [OPTIONS] MESSAGE
notify-frame.py --clear
```

| Option | Values | Default |
|---|---|---|
| `--position` | `top`, `center`, `bottom` | `center` |
| `--font-size` | text height in pixels on a 1920×1080 screen, 8–400 | `80` |
| `--font-color` | `red`, `green`, `black` | `red` |
| `--backdrop` | band behind the text: `dark` and `light` are see-through, `solid` (black) and `white` are opaque, `none` has no band | `dark` |
| `--clear` | remove the message | |

Examples:

```bash
./notify-frame.py "CPU at 85°C"                       # red on a dark band, mid-screen
./notify-frame.py --position bottom --font-size 60 "Backup finished"
./notify-frame.py --font-color black --backdrop light "Hello"
./notify-frame.py --clear
```

As triggers (the shipped setting):

```ini
trigger_command_high = /home/darrenk/bin/RPi-CPU-temp-monitor/notify-frame.py "CPU at {temp}°C"
trigger_command_low  = /home/darrenk/bin/RPi-CPU-temp-monitor/notify-frame.py --clear
```

**Requirements.** picframe3 running, with this line in
`~/.config/picframe3/config.yaml`:

```yaml
viewer:
  overlay_image: /dev/shm/picframe-overlay.png
```

The script runs with picframe3's own Python
(`~/.local/share/picframe3/venv`, which has Pillow) and uses the DejaVu Sans
Bold font.

**How it works.** It writes a transparent 1920×1080 PNG to
`/dev/shm/picframe-overlay.png`, which picframe3 draws over the picture within
about a second, scaled to the screen; `--clear` deletes the file. It exits
non-zero if it cannot draw the message (for example, Pillow or the font is
missing), and 2 for a usage error.

### notify-desktop.sh

Shows a pop-up notification on the Raspberry Pi desktop.

```
notify-desktop.sh [-u low|normal|critical] SUMMARY [BODY]
```

| Argument | Meaning |
|---|---|
| `-u` | Urgency. `critical` notifications usually stay on screen until dismissed. Default `normal`. |
| `SUMMARY` | The notification's title. |
| `BODY` | Optional longer text below the title. |

Examples:

```bash
./notify-desktop.sh "Hello"
./notify-desktop.sh -u critical "CPU temperature high" "CPU at 85°C (limit 70°C)"
./notify-desktop.sh -u low "Backup finished" "42 files copied"
```

As a trigger:

```ini
trigger_command_high = /home/darrenk/bin/RPi-CPU-temp-monitor/notify-desktop.sh -u critical "CPU temperature high" "CPU at {temp}°C (limit {threshold_high}°C)"
```

**Requirements.** A notification appears only when all of these hold;
otherwise the script skips and says which one failed:

- `notify-send` is installed: `sudo apt install libnotify-bin`
- a graphical desktop is logged in as the same user the service runs as
  (`User=` in the `.service` file). You can't notify another user's desktop
  this way.
- that desktop runs a notification daemon (full desktops do; a bare window
  manager or kiosk setup may not)

**How it works.** A systemd service is not part of the desktop login, so the
script reaches the desktop through the user's session bus,
`/run/user/<uid>/bus`; no `DISPLAY` is needed. `notify-send` is given 10
seconds before the script gives up. It always exits 0.

### notify-email.py

Sends a plain-text email through Gmail. It uses only the Python standard
library.

```
notify-email.py [-c CONFIG] [-s SUBJECT] BODY
```

| Option | Meaning |
|---|---|
| `-s`, `--subject` | Subject line, after `subject_prefix`. Default `Notification`. |
| `-c`, `--config` | Config file with an `[email]` section. Default: `RPi-cpu-temp-monitor.conf` next to the script. |
| `BODY` | The message text. A line naming the sending computer is added at the end. |

Examples:

```bash
./notify-email.py -s "Test" "Hello from the Pi"
./notify-email.py -s "Backup finished" "42 files copied"
```

As triggers, one email when it gets hot and one when it has cooled down:

```ini
trigger_command_high = /home/darrenk/bin/RPi-CPU-temp-monitor/notify-email.py -s "CPU temperature high" "CPU at {temp}°C (limit {threshold_high}°C)"
trigger_command_low  = /home/darrenk/bin/RPi-CPU-temp-monitor/notify-email.py -s "CPU temperature normal" "CPU back down to {temp}°C"
```

`trigger_command_high` runs again every `cooldown_interval` while the CPU
stays hot, so with `cooldown_interval = 60` a long hot spell sends an email
a minute. Raise `cooldown_interval`, or email only from
`trigger_command_low`, if that is too many.

**Setup.**

1. Turn on 2-Step Verification for the Gmail account that will send, then
   create an app password at <https://myaccount.google.com/apppasswords>.
   A normal Google password does not work. (A spare Gmail account just for
   sending keeps your main password off the Pi.)
2. Store the app password where only you can read it. It stays out of the
   config file because that file is in git.

   ```bash
   mkdir -p ~/.config/notify-email
   install -m 600 /dev/null ~/.config/notify-email/gmail-app-password
   nano ~/.config/notify-email/gmail-app-password    # paste it; spaces are ignored
   ```

3. In the `[email]` section of `RPi-cpu-temp-monitor.conf`, set `to` and
   `username`.
4. Send a test: `./notify-email.py -s "Test" "Hello from the Pi"`

Settings in `[email]`:

| Setting | Default | Meaning |
|---|---|---|
| `to` | empty | Recipient; separate several with commas. Until set, the script skips. |
| `username` | empty | The sending Gmail address. Until set, the script skips. |
| `password_file` | empty (shipped: `~/.config/notify-email/gmail-app-password`) | File holding the app password. Until it exists, the script skips. It warns if other users can read the file. |
| `from` | `username` | Sender shown in the email. Gmail allows only the account's own address or one of its "Send mail as" aliases. |
| `subject_prefix` | empty (shipped: `[RPi]`) | Put in front of every subject. |
| `smtp_host`, `smtp_port` | `smtp.gmail.com`, `587` | Gmail's server; 587 uses STARTTLS. |
| `timeout` | `15` | Seconds to wait for Gmail before giving up. |

**Exit status.** 0 when sent or skipped, 1 when sending failed. The error
names the step that failed (connecting, starting TLS, logging in or sending),
for example a wrong app password or no network.

## Monitor command-line options

```
RPi-cpu-temp-monitor.py [-c CONFIG] [--once] [--quiet]
```

| Option | Meaning |
|---|---|
| `-c`, `--config` | Config file (default: `RPi-cpu-temp-monitor.conf` next to the script). |
| `--once` | Check once, log the finding (also when OK), and exit with 0 (OK), 1 (over `threshold_c_high`) or 2 (check failed). Never runs `trigger_command_low`, but an alert it raises is cleared later by the running service. |
| `-q`, `--quiet` | Print nothing; findings still go to the log file. A config that cannot be read is still reported. Not recommended for the service, whose messages belong in the journal. |

Example cron job, which stays silent:

```
*/5 * * * * /home/darrenk/bin/RPi-CPU-temp-monitor/RPi-cpu-temp-monitor.py --once --quiet
```

## Limitations

- `--once` never clears an alert. An alert it raises is still recorded in
  the `.state` file, so the running service clears it later.
- Only one sensor is read (`thermal_zone0` is the CPU on a Raspberry Pi).
