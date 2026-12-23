"""Run the NetAlertX plugin script against stand-in NetAlertX modules."""
import importlib
import json
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def fake_netalertx(monkeypatch, log_dir, settings):
    written = {}

    class Plugin_Objects:
        def __init__(self, result_file):
            self.result_file = result_file
            self.objects = []

        def add_object(self, **kw):
            self.objects.append(kw)

        def write_result_file(self):
            written["file"] = self.result_file
            written["objects"] = self.objects

    mods = {
        "plugin_helper": types.SimpleNamespace(Plugin_Objects=Plugin_Objects),
        "const": types.SimpleNamespace(logPath=str(log_dir)),
        "helper": types.SimpleNamespace(get_setting_value=lambda k: settings.get(k)),
        "logger": types.SimpleNamespace(mylog=lambda *a: None, Logger=lambda *a: None),
        "conf": types.SimpleNamespace(tz=None),
        "pytz": types.SimpleNamespace(timezone=lambda name: name),
    }
    for name, mod in mods.items():
        monkeypatch.setitem(sys.modules, name, mod)
    return written


def test_plugin_writes_one_object_per_device(monkeypatch, tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    now = datetime.now(timezone.utc).isoformat()
    (reports / "PC1.json").write_text(json.dumps({
        "schema_version": 1, "hostname": "PC1", "device_type": "windows", "collected_at": now,
        "os": {"name": "Microsoft Windows 11 Pro", "version": "24H2", "build": "26100.2605"},
        "network": {"macs": ["aa:bb:cc:dd:ee:ff"], "ips": ["192.168.1.20"]},
        "updates": [{"source": "windows_update", "name": "2026-12 Cumulative Update", "security": True}],
        "errors": [],
    }))
    written = fake_netalertx(monkeypatch, tmp_path, {
        "UPDCHK_REPORTS_DIR": str(reports), "UPDCHK_STALE_HOURS": 48, "TIMEZONE": "UTC", "LOG_LEVEL": "none"})
    monkeypatch.syspath_prepend(str(ROOT / "update_checker"))
    sys.modules.pop("script", None)
    script = importlib.import_module("script")

    assert script.main() == 0
    assert written["file"].endswith("plugins/last_result.UPDCHK.log")
    (obj,) = written["objects"]
    assert obj["primaryId"] == "PC1"
    assert obj["secondaryId"] == "windows"
    assert obj["watched1"] == "security-updates"
    assert (obj["watched2"], obj["watched3"]) == ("1", "1")
    assert obj["watched4"] == "Microsoft Windows 11 Pro 24H2 26100.2605"
    assert obj["foreignKey"] == "aa:bb:cc:dd:ee:ff"


def test_plugin_config_is_consistent():
    cfg = json.loads((ROOT / "update_checker" / "config.json").read_text())
    assert cfg["code_name"] == "update_checker"
    assert cfg["unique_prefix"] == "UPDCHK"
    functions = {s["function"]: s for s in cfg["settings"]}
    for fn in ("RUN", "CMD", "RUN_SCHD", "WATCH", "REPORT_ON", "REPORTS_DIR", "STALE_HOURS"):
        assert fn in functions
    assert "/update_checker/script.py" in functions["CMD"]["default_value"]
    columns = {c["column"] for c in cfg["database_column_definitions"]}
    assert {"objectPrimaryId", "watchedValue1", "foreignKey", "status"} <= columns
