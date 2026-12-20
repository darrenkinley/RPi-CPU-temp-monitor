#!/usr/bin/env python3
"""CPU temperature monitor daemon.

Periodically reads the CPU temperature.

* Above threshold_c_high: writes a line to the alert log, runs the optional
  trigger_command_high, and sleeps for the (usually longer) cooldown
  interval. This repeats on every check while it stays that hot.
* After that, once it falls to threshold_c_low or below: writes a "cleared"
  line to the alert log and runs the optional trigger_command_low, once.

Between the two thresholds nothing happens, so the reading cannot flap
between alert and clear around a single value.

An open alert is recorded in a state file next to the config file (same
name, .state in place of .conf), which exists only while the alert is
open. So an alert raised before a restart, or by --once, is still cleared.

Usage:
    RPi-cpu-temp-monitor.py [-c CONFIG] [--once] [--quiet]
"""

import argparse
import configparser
import logging
import logging.handlers
import os
import signal
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).resolve().parent / "RPi-cpu-temp-monitor.conf"
RENAMED = {"threshold_c": "threshold_c_high",
           "trigger_command": "trigger_command_high"}

log = logging.getLogger("RPi-cpu-temp-monitor")
stop_event = threading.Event()


def load_config(path):
    # No interpolation, so '%' can be used freely in the trigger commands.
    cp = configparser.ConfigParser(interpolation=None)
    if not cp.read(path, encoding="utf-8"):
        sys.exit(f"Cannot read config file: {path}")
    s = cp["monitor"]
    for old, new in RENAMED.items():
        if old in s:
            sys.exit(f"Config setting '{old}' was renamed to '{new}'")
    cfg = {
        "sensor_path": s.get("sensor_path", "/sys/class/thermal/thermal_zone0/temp"),
        "threshold_c_high": s.getfloat("threshold_c_high"),
        "threshold_c_low": s.getfloat("threshold_c_low"),
        "check_interval": s.getfloat("check_interval", 60),
        "cooldown_interval": s.getfloat("cooldown_interval", 300),
        "alert_file": s.get("alert_file"),
        "alert_mode": s.get("alert_mode", "append").lower(),
        "log_level": s.get("log_level", "INFO").upper(),
        "trigger_command_high": s.get("trigger_command_high", "").strip(),
        "trigger_command_low": s.get("trigger_command_low", "").strip(),
        "trigger_timeout": s.getfloat("trigger_timeout", 30),
        # Exists while an alert is open; survives restarts and reboots.
        "state_file": Path(path).resolve().with_suffix(".state"),
    }
    if cfg["threshold_c_high"] is None or not cfg["alert_file"]:
        sys.exit("Config must set threshold_c_high and alert_file in [monitor]")
    if cfg["threshold_c_low"] is None:
        cfg["threshold_c_low"] = cfg["threshold_c_high"]
    if cfg["threshold_c_low"] > cfg["threshold_c_high"]:
        sys.exit("threshold_c_low must not be above threshold_c_high")
    if cfg["alert_mode"] not in ("append", "overwrite"):
        sys.exit("alert_mode must be 'append' or 'overwrite'")
    return cfg


def read_temp_c(sensor_path):
    """Return CPU temperature in degrees Celsius.

    The kernel thermal interface reports millidegrees C.
    """
    raw = Path(sensor_path).read_text().strip()
    return int(raw) / 1000.0


def run_trigger(cfg, key, temp_c):
    """Run the trigger command cfg[key], if set.

    Returns (short status, output); (None, "") if no command is set.

    {temp}, {threshold_high} and {threshold_low} in the command become the
    readings (one decimal); the same values are in the environment as
    CPU_TEMP_C, CPU_THRESHOLD_HIGH_C and CPU_THRESHOLD_LOW_C.
    The command runs through /bin/sh, so pipes and redirection work.
    """
    template = cfg[key]
    if not template:
        return None, ""
    values = {"temp": f"{temp_c:.1f}",
              "threshold_high": f"{cfg['threshold_c_high']:.1f}",
              "threshold_low": f"{cfg['threshold_c_low']:.1f}"}
    cmd = template
    for name, value in values.items():
        cmd = cmd.replace("{" + name + "}", value)
    env = dict(os.environ, CPU_TEMP_C=values["temp"],
               CPU_THRESHOLD_HIGH_C=values["threshold_high"],
               CPU_THRESHOLD_LOW_C=values["threshold_low"])
    try:
        res = subprocess.run(cmd, shell=True, env=env, capture_output=True,
                             text=True, timeout=cfg["trigger_timeout"])
    except subprocess.TimeoutExpired:
        log.error("%s timed out after %ss: %s", key, cfg["trigger_timeout"], cmd)
        return f"{key} timed out after {cfg['trigger_timeout']:g}s", ""
    except OSError as e:
        log.error("%s could not start: %s (%s)", key, cmd, e)
        return f"{key} failed to start: {e}", ""
    out = (res.stdout + res.stderr).strip()
    if res.returncode == 0:
        log.info("%s ran OK: %s", key, cmd)
    else:
        log.error("%s exited %d: %s%s", key, res.returncode, cmd,
                  f"\n{out}" if out else "")
    return f"{key} exit {res.returncode}", out


def write_log_entry(cfg, message, level=logging.WARNING):
    """Write a timestamped line to the alert log and the journal."""
    path = Path(cfg["alert_file"]).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now().isoformat(timespec='seconds')} {message}\n"
    mode = "a" if cfg["alert_mode"] == "append" else "w"
    with open(path, mode) as f:
        f.write(line)
    log.log(level, line.strip() + f" -> wrote {path}")
    return path


def record_event(cfg, message, trigger_key, temp_c):
    """Write message to the alert log and journal, then run the trigger."""
    path = write_log_entry(cfg, message)
    status, out = run_trigger(cfg, trigger_key, temp_c)
    if status:
        with open(path, "a") as f:
            f.write(f"    {status}\n")
    if out:
        log.debug("%s output: %s", trigger_key, out)


def set_alert_state(cfg, temp_c):
    """Record that an alert is open, so a restart can still clear it."""
    path = cfg["state_file"]
    if path.exists():
        return
    try:
        path.write_text(f"{datetime.now().isoformat(timespec='seconds')} "
                        f"alert open at {temp_c:.1f}C\n")
    except OSError as e:
        log.error("Cannot write state file %s: %s", path, e)


def clear_alert_state(cfg):
    try:
        cfg["state_file"].unlink(missing_ok=True)
    except OSError as e:
        log.error("Cannot remove state file %s: %s", cfg["state_file"], e)


def check_once(cfg, may_clear=True, log_normal=False):
    """Check temperature once and act on it.

    Whether an alert is open comes from the state file, so an alert from
    before a restart, or from a --once run, is cleared too.
    may_clear=False never clears an alert (used by --once).
    log_normal writes an entry to the alert log even when not over the
    high threshold (used by --once).
    Returns True if over threshold_c_high.
    """
    temp_c = read_temp_c(cfg["sensor_path"])
    high, low = cfg["threshold_c_high"], cfg["threshold_c_low"]
    log.debug("CPU temperature %.1fC (high %.1fC, low %.1fC)", temp_c, high, low)
    if temp_c > high:
        # Recorded before the trigger runs, so its message is never left
        # up without a record.
        set_alert_state(cfg, temp_c)
        record_event(cfg, f"CPU temperature {temp_c:.1f}C exceeds threshold "
                          f"{high:.1f}C", "trigger_command_high", temp_c)
        return True
    if may_clear and temp_c <= low and cfg["state_file"].exists():
        record_event(cfg, f"CPU temperature {temp_c:.1f}C back down to "
                          f"threshold {low:.1f}C or below; cleared",
                     "trigger_command_low", temp_c)
        clear_alert_state(cfg)
        return False
    if log_normal:
        write_log_entry(cfg, f"CPU temperature {temp_c:.1f}C OK, not above "
                             f"threshold {high:.1f}C (--once check)",
                        level=logging.INFO)
    return False


def run(cfg):
    log.info("Starting: high=%.1fC low=%.1fC check=%ss cooldown=%ss "
             "alert_file=%s state_file=%s high_cmd=%s low_cmd=%s",
             cfg["threshold_c_high"], cfg["threshold_c_low"],
             cfg["check_interval"], cfg["cooldown_interval"], cfg["alert_file"],
             cfg["state_file"], cfg["trigger_command_high"] or "(none)",
             cfg["trigger_command_low"] or "(none)")
    if cfg["state_file"].exists():
        log.info("Alert still open from before (%s); it is cleared at or "
                 "below %.1fC", cfg["state_file"], cfg["threshold_c_low"])
    while not stop_event.is_set():
        try:
            exceeded = check_once(cfg)
        except Exception:
            log.exception("Temperature check failed")
            exceeded = False
        delay = cfg["cooldown_interval"] if exceeded else cfg["check_interval"]
        stop_event.wait(delay)  # returns early on SIGTERM/SIGINT
    log.info("Stopped")


def setup_logging(cfg, quiet):
    """Send DEBUG messages to alert_file and everything else to the screen
    (the journal, when run by systemd), unless quiet."""
    console = logging.NullHandler() if quiet else logging.StreamHandler()
    console.addFilter(lambda rec: rec.levelno > logging.DEBUG)
    logging.basicConfig(level=cfg["log_level"],
                        format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[console])
    if cfg["log_level"] == "DEBUG":
        path = Path(cfg["alert_file"]).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Watched: reopens the file if it is rotated or deleted.
        fh = logging.handlers.WatchedFileHandler(path, encoding="utf-8")
        fh.addFilter(lambda rec: rec.levelno == logging.DEBUG)
        fh.setFormatter(logging.Formatter("%(asctime)s DEBUG %(message)s",
                                          datefmt="%Y-%m-%dT%H:%M:%S"))
        logging.getLogger().addHandler(fh)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-c", "--config", default=str(DEFAULT_CONFIG),
                    help=f"config file (default: {DEFAULT_CONFIG})")
    ap.add_argument("--once", action="store_true",
                    help="check one time, write the finding to alert_file "
                         "and exit (exit code 1 if over threshold_c_high, 2 if "
                         "the check failed); "
                         "never runs trigger_command_low, but an alert it "
                         "raises is cleared later by the running service")
    ap.add_argument("-q", "--quiet", action="store_true",
                    help="print nothing to the screen; findings still go to "
                         "alert_file (a config file that cannot be read is "
                         "still reported, since there is no log file yet)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    setup_logging(cfg, args.quiet)

    if args.once:
        try:
            exceeded = check_once(cfg, may_clear=False, log_normal=True)
        except Exception as e:
            # Record the failure in the log file too, so --quiet runs leave
            # a trace; exit 2 so callers can tell it from "too hot".
            log.exception("Temperature check failed")
            try:
                write_log_entry(cfg, f"Temperature check failed: {e}",
                                level=logging.ERROR)
            except OSError:
                pass
            sys.exit(2)
        sys.exit(1 if exceeded else 0)

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop_event.set())
    run(cfg)


if __name__ == "__main__":
    main()
