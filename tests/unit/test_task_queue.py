from unittest.mock import Mock

import pytest

from orchestrator import task_queue


@pytest.fixture
def queue(tmp_path, monkeypatch):
    memory = tmp_path / "memory"
    monkeypatch.setattr(task_queue, "MEMORY_DIR", memory)
    monkeypatch.setattr(task_queue, "CURRENT_TASK_FILE", memory / "current_task.md")
    monkeypatch.setattr(task_queue, "TASK_LOG_FILE", memory / "task_log.jsonl")
    return task_queue


def test_failed_task_stays_pending_until_completion(queue):
    assert not queue.has_task()
    assert queue.tail_log() == []
    queue.write_task("prepare shipment report")
    assert queue.has_task()

    queue.mark_failed("prepare shipment report", "temporary timeout")
    assert queue.read_current_task() == "prepare shipment report"
    assert queue.tail_log(1)[0]["error"] == "temporary timeout"

    queue.mark_done("prepare shipment report", "report ready")
    assert queue.is_done()
    assert not queue.has_task()
    history = queue.tail_log()
    assert [entry["status"] for entry in history] == ["failed", "completed"]
    assert history[-1]["result"] == "report ready"


def test_wait_for_task_honors_pause_then_picks_up_new_work(queue, monkeypatch):
    queue.write_task(queue.PAUSE_MARKER)
    assert queue.is_paused()
    assert not queue.has_task()
    sleep = Mock(side_effect=lambda _: queue.write_task("resume work"))
    monkeypatch.setattr(queue.time, "sleep", sleep)

    assert queue.wait_for_task() == "resume work"
    sleep.assert_called_once_with(30)


def test_wait_for_task_returns_empty_at_timeout(queue, monkeypatch):
    monkeypatch.setattr(queue.time, "time", Mock(side_effect=[0, 0, 2]))
    sleep = Mock()
    monkeypatch.setattr(queue.time, "sleep", sleep)

    assert queue.wait_for_task(poll_interval=1, timeout=2) == ""
    sleep.assert_called_once_with(1)
