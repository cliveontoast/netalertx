#!/usr/bin/env python3
"""Collect pending updates on a Raspberry Pi (or any Debian-based Linux box).

Checks:
  * apt packages that can be upgraded (security updates flagged)
  * Raspberry Pi bootloader / USB controller firmware (rpi-eeprom-update)
  * whether a reboot is pending (/var/run/reboot-required)

The report is a JSON document (see docs/report-format.md). It can be printed,
written to a file, or pushed to the update receiver. Standard library only, so
it runs on a stock Raspberry Pi OS with nothing extra installed.

Examples:
  sudo python3 collect.py --refresh --output /var/lib/update-checker/reports/pi.json
  python3 collect.py --push http://192.168.1.2:8765 --token-file /etc/update-checker/token
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

COLLECTOR_VERSION = "0.1.0"
SCHEMA_VERSION = 1

# "libssl3/stable-security 3.0.15-1~deb12u1 arm64 [upgradable from: 3.0.14-1~deb12u2]"
APT_LINE = re.compile(
    r"^(?P<name>[^/\s]+)/(?P<suite>\S+)\s+(?P<available>\S+)\s+(?P<arch>\S+)"
    r"\s+\[upgradable from:\s*(?P<installed>[^\]]+)\]"
)


def run(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    env = dict(os.environ, LC_ALL="C", LANG="C")
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)


def parse_apt_upgradable(text: str) -> list[dict]:
    updates = []
    for line in text.splitlines():
        m = APT_LINE.match(line.strip())
        if not m:
            continue
        suite = m.group("suite")
        updates.append(
            {
                "source": "apt",
                "name": m.group("name"),
                "installed": m.group("installed").strip(),
                "available": m.group("available"),
                "security": "security" in suite,
                "detail": suite,
            }
        )
    return updates


def parse_eeprom(text: str) -> list[dict]:
    """Parse `rpi-eeprom-update` output into update entries (only when an update is available).

    The output has blocks like:
        BOOTLOADER: update available
           CURRENT: Tue 25 Jan 14:30:41 UTC 2022 (1643121041)
            LATEST: Thu 16 May 10:10:10 UTC 2024 (1715854210)
             VL805: up to date
           CURRENT: 000138c0
            LATEST: 000138c0
    """
    updates = []
    component = None
    status = None
    current = latest = None

    def flush():
        if component and status and "update available" in status.lower():
            updates.append(
                {
                    "source": "eeprom",
                    "name": component.lower(),
                    "installed": current,
                    "available": latest,
                    "security": None,
                    "detail": "Raspberry Pi firmware (rpi-eeprom-update)",
                }
            )

    for raw in text.splitlines():
        line = raw.strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().upper(), value.strip()
        if key in ("BOOTLOADER", "VL805"):
            flush()
            component, status, current, latest = key, value, None, None
        elif key == "CURRENT" and component:
            current = value
        elif key == "LATEST" and component:
            latest = value
    flush()
    return updates


def read_os_release(path: str = "/etc/os-release") -> dict:
    info = {}
    try:
        for line in Path(path).read_text().splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                info[k] = v.strip().strip('"')
    except OSError:
        pass
    return info


def device_model() -> str | None:
    try:
        return Path("/proc/device-tree/model").read_bytes().rstrip(b"\x00").decode(errors="replace")
    except OSError:
        return None


def network_info() -> dict:
    macs = []
    net = Path("/sys/class/net")
    if net.is_dir():
        for iface in sorted(net.iterdir()):
            if iface.name == "lo" or not (iface / "device").exists():
                continue  # skip loopback and virtual interfaces (docker, veth, ...)
            try:
                mac = (iface / "address").read_text().strip().lower()
            except OSError:
                continue
            if mac and mac != "00:00:00:00:00:00" and mac not in macs:
                macs.append(mac)
    ips = []
    if shutil.which("hostname"):
        try:
            ips = [ip for ip in run(["hostname", "-I"], timeout=10).stdout.split() if ":" not in ip]
        except (OSError, subprocess.SubprocessError):
            pass
    return {"macs": macs, "ips": ips}


def collect(refresh: bool) -> dict:
    errors: list[dict] = []
    updates: list[dict] = []

    if shutil.which("apt"):
        if refresh:
            res = run(["apt-get", "update", "-qq"])
            if res.returncode != 0:
                errors.append({"source": "apt", "message": "apt-get update failed: " + res.stderr.strip()[-300:]})
        res = run(["apt", "list", "--upgradable"])
        if res.returncode == 0:
            updates += parse_apt_upgradable(res.stdout)
        else:
            errors.append({"source": "apt", "message": res.stderr.strip()[-300:]})
    else:
        errors.append({"source": "apt", "message": "apt not found"})

    eeprom = shutil.which("rpi-eeprom-update")
    if eeprom:
        res = run([eeprom])
        # exit status 1 means "update available" on some versions, so don't treat it as an error
        out = res.stdout + res.stderr
        if "BOOTLOADER" in out:
            updates += parse_eeprom(out)
        elif res.returncode not in (0, 1):
            errors.append({"source": "eeprom", "message": out.strip()[-300:]})

    osr = read_os_release()
    return {
        "schema_version": SCHEMA_VERSION,
        "collector_version": COLLECTOR_VERSION,
        "hostname": socket.gethostname(),
        "device_type": "raspberrypi" if (device_model() or "").startswith("Raspberry Pi") else "linux",
        "model": device_model(),
        "collected_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "os": {
            "name": osr.get("PRETTY_NAME") or platform.system(),
            "version": osr.get("VERSION_ID"),
            "build": platform.release(),
        },
        "network": network_info(),
        "reboot_required": Path("/var/run/reboot-required").exists(),
        "updates": updates,
        "errors": errors,
    }


def write_atomic(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    with os.fdopen(fd, "w") as fh:
        fh.write(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def push(url: str, token: str, report: dict) -> None:
    name = re.sub(r"[^A-Za-z0-9._-]", "-", report["hostname"])[:64]
    req = urllib.request.Request(
        url.rstrip("/") + "/reports/" + name,
        data=json.dumps(report).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"receiver answered HTTP {resp.status}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--refresh", action="store_true", help="run 'apt-get update' first (needs root)")
    p.add_argument("--output", type=Path, help="write the report to this file")
    p.add_argument("--push", metavar="URL", help="POST the report to the update receiver at URL")
    p.add_argument("--token-file", type=Path, help="file holding the receiver token (for --push)")
    args = p.parse_args(argv)

    report = collect(args.refresh)
    text = json.dumps(report, indent=2)

    if args.output:
        write_atomic(args.output, text + "\n")
    if args.push:
        if not args.token_file:
            p.error("--push needs --token-file")
        push(args.push, args.token_file.read_text().strip(), report)
    if not args.output and not args.push:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
