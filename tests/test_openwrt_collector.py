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
    listing = """\
ca-bundle-20261130-r1 noarch {feeds/base/system/ca-certificates} (MPL-2.0) [upgradable from: ca-bundle-20260816-r1]
luci-base-26.360.27089~eb5f9cd x86_64 {feeds/luci/modules/luci-base} (Apache-2.0) [upgradable from: luci-base-26.288.56989~75a306d]
"""
    assert call("parse_apk_upgradable", stdin=listing).stdout.splitlines() == [
        "ca-bundle|20260816-r1|20261130-r1",
        "luci-base|26.288.56989~75a306d|26.360.27089~eb5f9cd",
    ]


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


@pytest.mark.parametrize("installed", ["25.12.6", "24.10.8"])
def test_every_new_release_is_a_security_update(installed):
    # Stand-ins for the router's own tools: the newest release is 25.12.7 and has firmware for "board".
    stubs = """fetch() { echo '"board"'; }; jsonfilter() { cat >/dev/null; echo 25.12.7; }
        OS_VERSION=$1 BOARD=board TARGET=t UPDATES="" ERRORS=""; check_firmware; printf %s "$UPDATES"; :"""
    source, name, was, available, security, _ = call(stubs, installed).stdout.split("|")
    assert (source, was, available, security) == ("openwrt", installed, "25.12.7", "true")
