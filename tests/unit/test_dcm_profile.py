import shutil
import subprocess
from pathlib import Path

import pytest

from security.render_dcm_profile import render

ROOT = Path(__file__).resolve().parents[2]


def test_profile_and_registration_use_same_confinement(tmp_path):
    paths = [tmp_path / name for name in ["my checkout", "my home", "node", "@vendor/dcm"]]
    for path in paths:
        path.mkdir(parents=True)
    policy = render(*paths)
    for path in paths:
        assert f'"{path}"' in policy
    assert 'deny "@{NAZIR_ROOT}/.env"' in policy
    assert "profile nazir-desktop-cmd " in policy
    wrapper = (ROOT / "security/dcm-node").read_text()
    assert 'exec /usr/bin/aa-exec -p nazir-desktop-cmd -- node "$@"' in wrapper
    readme = (ROOT / "README.md").read_text()
    assert "claude mcp add desktop-commander -- /usr/local/bin/dcm-node" in readme
    assert "claude mcp add desktop-commander -- node " not in readme
    parser = shutil.which("apparmor_parser", path="/usr/sbin:/sbin")
    if parser and Path("/etc/apparmor.d/tunables/global").exists():
        subprocess.run([parser, "-Q", "-T"], input=policy, text=True, check=True)


def test_profile_does_not_interpret_paths_as_patterns(tmp_path):
    pattern = tmp_path / "*"
    pattern.mkdir()
    with pytest.raises(ValueError):
        render(pattern, tmp_path, tmp_path, tmp_path)
