import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("cli", ["claude", "gemini"])
def test_cli(cli):
    if not shutil.which(cli):
        pytest.skip(f"{cli} is not installed")
    subprocess.run([cli, "--version"], check=True, timeout=30)


def test_dcm_install():
    if not shutil.which("npm"):
        pytest.skip("npm unavailable")
    root = Path(subprocess.check_output(["npm", "root", "-g"], text=True).strip())
    if not (root / "@wonderwhy-er/desktop-commander").exists():
        pytest.skip("DCM unavailable")
    assert (root / "@wonderwhy-er/desktop-commander/dist/index.js").is_file()


def test_apparmor():
    try:
        profiles = Path("/sys/kernel/security/apparmor/profiles").read_text()
    except (FileNotFoundError, PermissionError):
        pytest.skip("AppArmor profile list unavailable")
    assert "nazir-desktop-cmd (enforce)" in profiles
