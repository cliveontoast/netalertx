#!/usr/bin/env python3
"""NetAlertX plugin UPDCHK: show pending updates reported by home devices.

Reads the JSON reports that devices push to the update receiver (one file per
device in UPDCHK_REPORTS_DIR) and writes one plugin object per device:

  objectPrimaryId    report name (hostname)
  objectSecondaryId  device type (windows, raspberrypi, ...)
  watchedValue1      status: up-to-date, updates, security-updates, reboot-needed, stale, error
  watchedValue2      number of pending updates
  watchedValue3      number of pending security updates
  watchedValue4      OS name and version
  extra              short list of what is pending
  foreignKey         device MAC address, so the row links to the NetAlertX device
"""

import os
import sys

INSTALL_PATH = os.getenv("NETALERTX_APP", "/app")
sys.path.extend([f"{INSTALL_PATH}/server/plugins", f"{INSTALL_PATH}/server"])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from plugin_helper import Plugin_Objects  # noqa: E402
from const import logPath  # noqa: E402
from helper import get_setting_value  # noqa: E402
from logger import mylog, Logger  # noqa: E402
import conf  # noqa: E402
from pytz import timezone  # noqa: E402

from summary import load_statuses  # noqa: E402

pluginName = "UPDCHK"
RESULT_FILE = os.path.join(logPath, "plugins", f"last_result.{pluginName}.log")


def build_objects(statuses, plugin_objects):
    for s in statuses:
        plugin_objects.add_object(
            primaryId=s.name,
            secondaryId=s.device_type,
            watched1=s.status,
            watched2=str(s.pending),
            watched3=str(s.security),
            watched4=s.os_version or "null",
            extra=s.summary,
            foreignKey=s.mac or "null",
        )
    return plugin_objects


def main():
    conf.tz = timezone(get_setting_value("TIMEZONE"))
    Logger(get_setting_value("LOG_LEVEL"))

    reports_dir = get_setting_value("UPDCHK_REPORTS_DIR") or "/update-reports"
    stale_hours = float(get_setting_value("UPDCHK_STALE_HOURS") or 48)
    mylog("verbose", [f"[{pluginName}] Reading reports from {reports_dir}"])

    if not os.path.isdir(reports_dir):
        mylog("none", [f"[{pluginName}] Reports folder {reports_dir} not found. Mount it into the container."])
        return 1

    statuses = load_statuses(reports_dir, stale_hours=stale_hours)
    build_objects(statuses, Plugin_Objects(RESULT_FILE)).write_result_file()
    mylog("verbose", [f"[{pluginName}] Wrote {len(statuses)} device(s)"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
