import collect

APT_OUTPUT = """Listing...
libssl3/stable-security 3.0.15-1~deb12u1 arm64 [upgradable from: 3.0.14-1~deb12u2]
raspi-config/stable 20241205 all [upgradable from: 20241104]
not a package line
"""

EEPROM_UPDATE = """BOOTLOADER: update available
   CURRENT: Tue 25 Jan 14:30:41 UTC 2022 (1643121041)
    LATEST: Thu 16 May 10:10:10 UTC 2024 (1715854210)
   RELEASE: default (/lib/firmware/raspberrypi/bootloader-2711/default)
            Use raspi-config to change the release.

  VL805_FW: Dedicated VL805 EEPROM
     VL805: up to date
   CURRENT: 000138c0
    LATEST: 000138c0
"""

EEPROM_CURRENT = """BOOTLOADER: up to date
   CURRENT: Thu 16 May 10:10:10 UTC 2024 (1715854210)
    LATEST: Thu 16 May 10:10:10 UTC 2024 (1715854210)
"""


def test_parse_apt_upgradable():
    updates = collect.parse_apt_upgradable(APT_OUTPUT)
    assert [u["name"] for u in updates] == ["libssl3", "raspi-config"]
    assert updates[0] == {
        "source": "apt",
        "name": "libssl3",
        "installed": "3.0.14-1~deb12u2",
        "available": "3.0.15-1~deb12u1",
        "security": True,
        "detail": "stable-security",
    }
    assert updates[1]["security"] is False


def test_parse_eeprom_update_available():
    updates = collect.parse_eeprom(EEPROM_UPDATE)
    assert len(updates) == 1
    assert updates[0]["name"] == "bootloader"
    assert updates[0]["installed"].startswith("Tue 25 Jan")
    assert updates[0]["available"].startswith("Thu 16 May")


def test_parse_eeprom_up_to_date():
    assert collect.parse_eeprom(EEPROM_CURRENT) == []
    assert collect.parse_eeprom("") == []


def test_read_os_release(tmp_path):
    f = tmp_path / "os-release"
    f.write_text('PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nVERSION_ID="12"\n')
    info = collect.read_os_release(str(f))
    assert info["PRETTY_NAME"] == "Debian GNU/Linux 12 (bookworm)"
    assert info["VERSION_ID"] == "12"


def test_collect_produces_valid_report(monkeypatch):
    import receiver

    monkeypatch.setattr(collect.shutil, "which", lambda name: None)  # no apt, no eeprom tool
    report = collect.collect(refresh=False)
    assert receiver.validate_report(report) is None
    assert report["errors"][0]["source"] == "apt"
