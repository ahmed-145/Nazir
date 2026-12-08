from unittest.mock import Mock

import pytest

from heartbeat import daemon, notify


def test_heartbeat_age_uses_marker_mtime(monkeypatch, tmp_path):
    marker = tmp_path / "heartbeat"
    monkeypatch.setattr(daemon, "HEARTBEAT_FILE", marker)
    assert daemon.heartbeat_age() == 9999
    marker.touch()
    monkeypatch.setattr(daemon.time, "time", lambda: marker.stat().st_mtime + 42)
    assert daemon.heartbeat_age() == pytest.approx(42)


def test_critical_notification_uses_session_bus(monkeypatch):
    execute = Mock()
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/fixture-bus")
    monkeypatch.setattr(notify.subprocess, "run", execute)
    notify.notify("Heartbeat stale", "Restarting", urgency="critical")
    args, kwargs = execute.call_args
    assert args[0][0] == "gdbus"
    assert '{"urgency": <byte 2>}' in args[0]
    assert kwargs["env"]["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/tmp/fixture-bus"
