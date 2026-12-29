#!/usr/bin/env python3
"""Print the state of every device report, without NetAlertX.

  sudo python3 update_summary.py --reports-dir /var/lib/update-checker/reports
  sudo python3 update_summary.py --json
  sudo python3 update_summary.py --ntfy-url https://ntfy.sh/my-secret-topic   # push if anything needs attention

The receiver's reports folder is only readable by root, hence sudo.

Exit status: 0 when every device is up to date, 1 when something needs attention,
2 when the reports can't be read.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "update_checker"))
from summary import load_statuses  # noqa: E402


def format_table(statuses) -> str:
    if not statuses:
        return "No device reports found."
    rows = [("DEVICE", "TYPE", "STATUS", "PENDING", "SECURITY", "DETAILS")]
    for s in statuses:
        rows.append((s.hostname, s.device_type, s.status, str(s.pending), str(s.security), s.summary))
    widths = [max(len(r[i]) for r in rows) for i in range(5)]
    lines = []
    for r in rows:
        lines.append("  ".join(r[i].ljust(widths[i]) for i in range(5)) + "  " + r[5])
    return "\n".join(lines)


def send_ntfy(url: str, statuses) -> None:
    attention = [s for s in statuses if s.needs_attention]
    body = "\n".join(f"{s.hostname}: {s.status} ({s.summary})" for s in attention)
    req = urllib.request.Request(url, data=body.encode(), method="POST",
                                 headers={"Title": f"{len(attention)} device(s) need updates", "Tags": "package"})
    urllib.request.urlopen(req, timeout=30).close()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reports-dir", type=Path, default=Path("/var/lib/update-checker/reports"))
    p.add_argument("--stale-hours", type=float, default=48)
    p.add_argument("--json", action="store_true", help="print JSON instead of a table")
    p.add_argument("--ntfy-url", help="send a push notification to this ntfy topic URL when something needs attention")
    args = p.parse_args(argv)

    try:
        os.listdir(args.reports_dir)
    except PermissionError:
        print(f"No permission to read {args.reports_dir}. Run this command again with sudo in front.", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"Can't read the reports folder: {exc}. Is the receiver set up?", file=sys.stderr)
        return 2

    statuses = load_statuses(args.reports_dir, stale_hours=args.stale_hours)
    if args.json:
        print(json.dumps([asdict(s) for s in statuses], indent=2))
    else:
        print(format_table(statuses))

    needs = any(s.needs_attention for s in statuses)
    if needs and args.ntfy_url:
        send_ntfy(args.ntfy_url, statuses)
    return 1 if needs else 0


if __name__ == "__main__":
    sys.exit(main())
