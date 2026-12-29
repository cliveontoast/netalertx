"""Checks for the pure shell functions in the OpenWrt collector."""
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "collectors" / "openwrt" / "update-checker.sh"


def call(function, *args, stdin=""):
    return subprocess.run(
        ["sh", "-c", f'. "$0"; {function} "$@"', str(SCRIPT), *args],
        input=stdin, capture_output=True, text=True, timeout=10,
        env={"PATH": "/usr/bin:/bin", "UPDATE_CHECKER_LIB": "1", "UPDATE_CHECKER_CONFIG": "/nonexistent"},
    )


@pytest.mark.parametrize("older, newer", [
    ("25.12.6", "25.12.7"),
    ("25.12.9", "25.12.10"),
    ("24.10.8", "25.12.0"),
    ("25.12.0-rc2", "25.12.0"),
    ("25.12.0-rc2", "25.12.0-rc10"),
])
def test_version_order(older, newer):
    assert call("version_lt", older, newer).returncode == 0
    assert call("version_lt", newer, older).returncode == 1
    assert call("version_lt", older, older).returncode == 1


def test_parse_apk_upgradable():
    line = ("luci-app-firewall-26.1.2-r1 noarch {feeds/luci} (Apache-2.0) "
            "[upgradable from: luci-app-firewall-25.9.1-r3]\n")
    assert call("parse_apk_upgradable", stdin=line).stdout == "luci-app-firewall|25.9.1-r3|26.1.2-r1\n"


def test_parse_opkg_upgradable():
    assert call("parse_opkg_upgradable", stdin="tcpdump - 4.9-1 - 4.99-2\n").stdout == "tcpdump|4.9-1|4.99-2\n"


@pytest.mark.parametrize("args", [
    (), ("192.168.1.50:8765", "goodtoken"), ("http://192.168.1.50:8765",),
    ("http://192.168.1.50:8765", "bad'token"), ("http://x/$(id)", "goodtoken"),
])
def test_install_rejects_bad_settings(args):
    res = call("do_install", *args)
    assert res.returncode == 1
    assert "update-checker:" in res.stderr
