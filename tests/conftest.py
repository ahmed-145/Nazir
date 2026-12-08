import pytest

from orchestrator import metrics


@pytest.fixture(autouse=True)
def metrics_db(tmp_path, monkeypatch):
    path = tmp_path / "metrics.db"
    monkeypatch.setenv("NAZIR_METRICS_DB", str(path))
    monkeypatch.setattr(metrics, "DB_PATH", path)
    return path


@pytest.fixture(autouse=True)
def default_brain(monkeypatch):
    monkeypatch.setenv("NAZIR_BRAIN", "claude")
