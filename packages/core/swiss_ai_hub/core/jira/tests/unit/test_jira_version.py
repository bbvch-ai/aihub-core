from datetime import date
from typing import Any

import pytest

from swiss_ai_hub.core.jira.jira_version import JiraVersion


class TestFromAnswer:
    def test_a_released_version_carries_its_date(self):
        answer = {"id": 10200, "name": "2.4.0", "released": True, "archived": False, "releaseDate": "2026-10-20"}

        version = JiraVersion.from_answer(answer, "ENG")

        assert version == JiraVersion(
            id="10200", name="2.4.0", project="ENG", released=True, archived=False, release_date=date(2026, 10, 20)
        )

    def test_a_version_without_flags_or_date_is_planned(self):
        version = JiraVersion.from_answer({"id": "10201", "name": "2026-Q3"}, "SD")

        assert (version.released, version.archived, version.release_date) == (False, False, None)
        assert (version.start_date, version.description) == (None, "")

    def test_dates_and_description_are_read(self):
        answer = {
            "id": "1",
            "name": "2.4",
            "startDate": "2026-10-01",
            "releaseDate": "2026-10-20",
            "description": "New start page",
        }

        version = JiraVersion.from_answer(answer, "ENG")

        assert (version.start_date, version.release_date) == (date(2026, 10, 1), date(2026, 10, 20))
        assert version.description == "New start page"

    def test_a_date_sent_with_a_time_is_its_day(self):
        """Data Center may send one; no server was available to check it against."""
        answer = {"id": "1", "name": "2.4", "startDate": "", "releaseDate": "2026-10-20T00:00:00.000+0200"}

        version = JiraVersion.from_answer(answer, "ENG")

        assert (version.start_date, version.release_date) == (None, date(2026, 10, 20))


class TestIsOverdue:
    @pytest.mark.parametrize(
        ("changed", "overdue"),
        [
            ({}, True),
            ({"release_date": date(2026, 10, 21)}, False),
            ({"release_date": date(2026, 10, 22)}, False),
            ({"release_date": None}, False),
            ({"released": True}, False),
            ({"archived": True}, False),
        ],
    )
    def test_only_a_planned_version_whose_day_has_passed(self, changed: dict[str, Any], overdue: bool):
        version = JiraVersion(id="1", name="2.4", project="ENG", release_date=date(2026, 10, 20))

        assert version.model_copy(update=changed).is_overdue(date(2026, 10, 21)) is overdue
