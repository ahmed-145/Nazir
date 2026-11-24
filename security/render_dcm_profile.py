"""Render the DCM policy with literal, deployment-specific AppArmor paths."""
import re
import shutil
import subprocess
from pathlib import Path

SECURITY = Path(__file__).resolve().parent


def render(root, home, node, dcm):
    variables = []
    for name, path in {"ROOT": root, "HOME": home, "NODE": node, "DCM": dcm}.items():
        value = str(Path(path).resolve(strict=True))
        if value == "/" or not re.fullmatch(r"[\w @./+-]+", value):
            raise ValueError(f"Unsupported AppArmor path for {name}: {value!r}")
        variables.append(f'@{{NAZIR_{name}}}="{value}"')
    template = (SECURITY / "apparmor/nazir-desktop-cmd").read_text()
    return template.replace("# NAZIR_PATH_VARIABLES", "\n".join(variables))


if __name__ == "__main__":
    node = shutil.which("node")
    if not node:
        raise SystemExit("Install Node.js first")
    npm = subprocess.check_output(["npm", "root", "-g"], text=True).strip()
    print(render(SECURITY.parent, Path.home(), node,
                 Path(npm) / "@wonderwhy-er/desktop-commander"))
