"""Turn saved update reports into one status line per device.

Used by the NetAlertX plugin (script.py) and by the standalone
tools/update_summary.py, so it must not import anything from NetAlertX.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# Status values, worst first.
STATUS_ERROR = "error"
STATUS_STALE = "stale"
STATUS_SECURITY = "security-updates"
STATUS_UPDATES = "updates"
STATUS_REBOOT = "reboot-needed"
STATUS_OK = "up-to-date"


@dataclass
class DeviceStatus:
    name: str                       # report file name (usually the hostname)
    hostname: str
    device_type: str
    status: str
    pending: int = 0
    security: int = 0
    os_version: str = ""
    mac: str | None = None
    ip: str | None = None
    collected_at: str = ""
    age_hours: float | None = None
    reboot_required: bool = False
    summary: str = ""
    problems: list[str] = field(default_factory=list)

    @property
    def needs_attention(self) -> bool:
        return self.status != STATUS_OK


def _parse_time(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _os_text(os_info: dict | None) -> str:
    if not isinstance(os_info, dict):
        return ""
    parts = [os_info.get("name"), os_info.get("version"), os_info.get("build")]
    return " ".join(str(p) for p in parts if p)


def summarise_report(name: str, report: dict, now: datetime, stale_hours: float = 48,
                     max_listed: int = 5) -> DeviceStatus:
    updates = [u for u in report.get("updates") or [] if isinstance(u, dict)]
    security = sum(1 for u in updates if u.get("security") is True)
    network = report.get("network") or {}
    macs = [m for m in network.get("macs") or [] if isinstance(m, str)]
    ips = [i for i in network.get("ips") or [] if isinstance(i, str)]
    errors = [e for e in report.get("errors") or [] if isinstance(e, dict)]

    collected = _parse_time(report.get("collected_at", ""))
    age = (now - collected).total_seconds() / 3600 if collected else None

    problems = [f"{e.get('source', '?')}: {e.get('message', '')}".strip() for e in errors]
    if age is None:
        problems.append("report has no valid collected_at time")
    elif age > stale_hours:
        problems.append(f"last report is {age:.0f} hours old")

    if errors and not updates:
        status = STATUS_ERROR
    elif age is None or age > stale_hours:
        status = STATUS_STALE
    elif security:
        status = STATUS_SECURITY
    elif updates:
        status = STATUS_UPDATES
    elif report.get("reboot_required"):
        status = STATUS_REBOOT
    else:
        status = STATUS_OK

    listed = sorted(updates, key=lambda u: (u.get("security") is not True, u.get("source", ""), u.get("name", "")))
    bits = []
    for u in listed[:max_listed]:
        label = u.get("name", "?")
        if u.get("available") and u.get("source") != "windows_update":
            label += f" {u.get('installed') or '?'} to {u['available']}"
        bits.append(label)
    if len(listed) > max_listed:
        bits.append(f"and {len(listed) - max_listed} more")
    if report.get("reboot_required"):
        bits.append("reboot pending")
    bits += problems

    return DeviceStatus(
        name=name,
        hostname=str(report.get("hostname") or name),
        device_type=str(report.get("device_type") or "unknown"),
        status=status,
        pending=len(updates),
        security=security,
        os_version=_os_text(report.get("os")),
        mac=macs[0].lower() if macs else None,
        ip=ips[0] if ips else None,
        collected_at=str(report.get("collected_at") or ""),
        age_hours=age,
        reboot_required=bool(report.get("reboot_required")),
        summary="; ".join(bits) if bits else "up to date",
        problems=problems,
    )


def load_statuses(reports_dir: Path, now: datetime | None = None, stale_hours: float = 48) -> list[DeviceStatus]:
    now = now or datetime.now(timezone.utc)
    statuses = []
    for path in sorted(Path(reports_dir).glob("*.json")):
        if path.name.startswith("."):
            continue
        try:
            report = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(report, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError) as exc:
            statuses.append(DeviceStatus(name=path.stem, hostname=path.stem, device_type="unknown",
                                         status=STATUS_ERROR, summary=f"unreadable report: {exc}",
                                         problems=[str(exc)]))
            continue
        statuses.append(summarise_report(path.stem, report, now, stale_hours))
    return statuses
