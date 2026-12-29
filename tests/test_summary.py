import json
from datetime import datetime, timezone

import summary
import update_summary

NOW = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)


def report(**kw):
    base = {
        "schema_version": 1,
        "hostname": "pi",
        "device_type": "raspberrypi",
        "collected_at": "2026-12-23T07:50:00+08:00",  # 10 minutes before NOW
        "os": {"name": "Debian GNU/Linux 12 (bookworm)", "version": "12", "build": "6.6.62"},
        "network": {"macs": ["DC:A6:32:00:00:01"], "ips": ["192.168.1.5"]},
        "reboot_required": False,
        "updates": [],
        "errors": [],
    }
    base.update(kw)
    return base


def test_up_to_date():
    s = summary.summarise_report("pi", report(), NOW)
    assert s.status == summary.STATUS_OK
    assert s.mac == "dc:a6:32:00:00:01"
    assert s.summary == "up to date"
    assert 0.1 < s.age_hours < 0.2


def test_security_updates_listed_first():
    updates = [
        {"source": "apt", "name": "vim", "installed": "1", "available": "2", "security": False},
        {"source": "apt", "name": "openssl", "installed": "3.0.14", "available": "3.0.15", "security": True},
    ]
    s = summary.summarise_report("pi", report(updates=updates), NOW)
    assert s.status == summary.STATUS_SECURITY
    assert (s.pending, s.security) == (2, 1)
    assert s.summary.startswith("openssl 3.0.14 to 3.0.15; vim")
    assert "<" not in s.summary and ">" not in s.summary and "|" not in s.summary


def test_updates_reboot_stale_error():
    upd = [{"source": "winget", "name": "Firefox", "installed": "1", "available": "2"}]
    assert summary.summarise_report("x", report(updates=upd), NOW).status == summary.STATUS_UPDATES
    assert summary.summarise_report("x", report(reboot_required=True), NOW).status == summary.STATUS_REBOOT
    old = summary.summarise_report("x", report(collected_at="2026-12-19T00:00:00+00:00"), NOW)
    assert old.status == summary.STATUS_STALE and "96 hours old" in old.summary
    err = summary.summarise_report("x", report(errors=[{"source": "apt", "message": "boom"}]), NOW)
    assert err.status == summary.STATUS_ERROR and "apt: boom" in err.summary


def test_long_lists_are_shortened():
    upd = [{"source": "apt", "name": f"pkg{i}", "available": "2"} for i in range(9)]
    s = summary.summarise_report("x", report(updates=upd), NOW)
    assert s.summary.endswith("and 4 more")


def test_load_statuses_handles_bad_files(tmp_path):
    (tmp_path / "pi.json").write_text(json.dumps(report()))
    (tmp_path / "broken.json").write_text("{nope")
    (tmp_path / ".tmp-123.json").write_text("partial")
    statuses = {s.name: s for s in summary.load_statuses(tmp_path, now=NOW)}
    assert set(statuses) == {"pi", "broken"}
    assert statuses["broken"].status == summary.STATUS_ERROR


def test_cli_exit_codes(tmp_path, capsys):
    (tmp_path / "pi.json").write_text(json.dumps(report(collected_at=datetime.now(timezone.utc).isoformat())))
    assert update_summary.main(["--reports-dir", str(tmp_path)]) == 0
    assert "up-to-date" in capsys.readouterr().out
    (tmp_path / "pc.json").write_text(json.dumps(report(hostname="PC1", updates=[{"name": "KB1"}],
                                                        collected_at=datetime.now(timezone.utc).isoformat())))
    assert update_summary.main(["--reports-dir", str(tmp_path)]) == 1


def test_cli_explains_unreadable_folder(tmp_path, capsys, monkeypatch):
    assert update_summary.main(["--reports-dir", str(tmp_path / "missing")]) == 2
    assert "receiver set up" in capsys.readouterr().err

    def denied(path):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(update_summary.os, "listdir", denied)
    assert update_summary.main(["--reports-dir", str(tmp_path)]) == 2
    assert "sudo" in capsys.readouterr().err
