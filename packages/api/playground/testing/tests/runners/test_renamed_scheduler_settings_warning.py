"""The startup warning for a scheduler variable still set under the name it had before #2655."""

import logging

import pytest

from swiss_ai_hub.api.runners.lifetime.initialize_db import warn_about_renamed_scheduler_settings

_OLD = "SCHEDULER_MAX_RUNS_PER_PROFILE_PER_MONTH"


def test_warns_when_the_old_name_is_still_set(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    """Settings ignore unknown variables, so without the warning the ceiling it set would vanish silently."""
    monkeypatch.setenv(_OLD, "500")

    with caplog.at_level(logging.WARNING):
        warn_about_renamed_scheduler_settings()

    assert f"{_OLD} is set but no longer read" in caplog.text
    assert "SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH" in caplog.text


def test_stays_quiet_when_only_the_new_name_is_set(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    monkeypatch.delenv(_OLD, raising=False)
    monkeypatch.setenv("SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH", "500")

    with caplog.at_level(logging.WARNING):
        warn_about_renamed_scheduler_settings()

    assert caplog.text == ""
