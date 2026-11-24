import json
from subprocess import CompletedProcess

import pytest

from dashboard.data import delegation_ratio
from orchestrator import agents, gemini_runner, metrics


def test_coder_records_exactly_one_measured_delegation(monkeypatch):
    data = {"response": "ok", "stats": {"models": {"fixture": {
        "tokens": {"total": 12, "input": 10, "candidates": 2}
    }}}}
    monkeypatch.setattr(gemini_runner.subprocess, "run",
                        lambda *args, **kwargs: CompletedProcess([], 0, json.dumps(data), ""))
    result = agents.CoderAgent().run("write a function")
    assert result.success and result.tokens_used == 12
    assert result.data["dollars_saved"] == pytest.approx((10 * 3 + 2 * 15) / 1e6)
    assert metrics.db_row_count() == 1
    assert delegation_ratio() == (None, 12, None)
    assert delegation_ratio(4) == (4, 12, 75)
    assert "excludes Gemini cost" in metrics.format_report(metrics.lifetime_report())
