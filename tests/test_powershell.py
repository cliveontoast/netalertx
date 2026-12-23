import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell (pwsh) not installed")
def test_windows_collector_powershell_checks():
    res = subprocess.run(
        ["pwsh", "-NoProfile", "-File", str(ROOT / "tests" / "windows" / "Collect-Updates.Tests.ps1")],
        capture_output=True, text=True, timeout=120,
    )
    assert res.returncode == 0, res.stdout + res.stderr
