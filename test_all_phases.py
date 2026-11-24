"""Run offline tests by default. Select live or diagnostics explicitly."""
import argparse
import subprocess
import sys
from pathlib import Path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", nargs="?", choices=["offline", "live", "diagnostics"], default="offline")
    suite = parser.parse_args().suite
    directory = {"offline": "unit", "live": "integration", "diagnostics": "diagnostics"}[suite]
    sys.exit(subprocess.call([sys.executable, "-m", "pytest", "-q", "-rs", f"tests/{directory}"],
                             cwd=Path(__file__).resolve().parent))
