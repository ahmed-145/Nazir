import os
import shutil

import pytest

from orchestrator import gemini_runner


def test_live_gemini(tmp_path, monkeypatch):
    if not shutil.which("gemini") or not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        pytest.skip("requires Gemini CLI and an API key")
    monkeypatch.setattr(gemini_runner, "PROJECT_ROOT", tmp_path)
    assert gemini_runner.run_gemini("Reply OK", new_session=True).strip()
