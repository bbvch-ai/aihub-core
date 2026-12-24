"""The text of Data Center is simulated from its documentation and other tools' reports; no server was available."""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from swiss_ai_hub.core.jira.jira_sprint import JiraSprint

_ZURICH = ZoneInfo("Europe/Zurich")
_VALUES = {
    "activatedDate": "2026-12-07T09:00:00.000+01:00",
    "autoStartStop": "false",
    "completeDate": "2026-12-18T17:30:00.000+01:00",
    "endDate": "2026-12-18T23:30:00.000Z",
    "goal": "Invoices can be exported",
    "id": "7",
    "incompleteIssuesDestinationId": "<null>",
    "name": "Sprint A",
    "rapidViewId": "3",
    "sequence": "12",
    "startDate": "2026-12-07T09:00:00.000+01:00",
    "state": "CLOSED",
    "synced": "false",
}
_ID_FIRST = ["id", "rapidViewId", "state", "name", "startDate", "endDate", "completeDate", "sequence", "goal"]
_ID_LAST = ["rapidViewId", "state", "name", "goal", "startDate", "endDate", "completeDate", "sequence", "id"]
_ORDERS = [list(_VALUES), _ID_FIRST, _ID_LAST]


def _text(order: list[str] | None = None, **values: str) -> str:
    known = {**_VALUES, **values}
    parts = ",".join(f"{key}={known[key]}" for key in order or _VALUES)
    return f"com.atlassian.greenhopper.service.sprint.Sprint@1f2e3d[{parts}]"


def _object(**values: Any) -> dict[str, Any]:
    return {"id": 7, "name": "Sprint A", "state": "active", "boardId": 1, **values}


def _sprint(answer: dict[str, Any] | str) -> JiraSprint:
    return JiraSprint.from_answer(answer, _ZURICH)


class TestObject:
    def test_every_value_is_read_with_times_in_the_accounts_zone(self):
        sprint = _sprint(
            _object(
                state="closed",
                goal="Invoices can be exported",
                startDate="2026-12-07T08:00:00.000Z",
                endDate="2026-12-18T23:30:00.000Z",
                completeDate="2026-12-18T16:30:00.000Z",
            )
        )

        assert sprint == JiraSprint(
            id=7,
            name="Sprint A",
            state="closed",
            start=datetime(2026, 12, 7, 9, tzinfo=_ZURICH),
            end=datetime(2026, 12, 19, 0, 30, tzinfo=_ZURICH),
            completed=datetime(2026, 12, 18, 17, 30, tzinfo=_ZURICH),
            goal="Invoices can be exported",
        )

    def test_a_future_sprint_without_dates_and_goal(self):
        sprint = _sprint(_object(state="future"))

        assert (sprint.state, sprint.start, sprint.end, sprint.completed, sprint.goal) == (
            "future",
            None,
            None,
            None,
            "",
        )


class TestText:
    @pytest.mark.parametrize("order", _ORDERS)
    def test_it_reads_as_the_object_does(self, order: list[str]):
        expected = _object(
            state="closed",
            goal="Invoices can be exported",
            startDate="2026-12-07T08:00:00.000Z",
            endDate="2026-12-18T23:30:00.000Z",
            completeDate="2026-12-18T16:30:00.000Z",
        )

        assert _sprint(_text(order)) == _sprint(expected)

    def test_absent_values_are_none(self):
        absent = dict.fromkeys(["startDate", "endDate", "completeDate", "activatedDate", "goal"], "<null>")

        sprint = _sprint(_text(state="FUTURE", **absent))

        assert (sprint.state, sprint.start, sprint.end, sprint.completed, sprint.goal) == (
            "future",
            None,
            None,
            None,
            "",
        )

    @pytest.mark.parametrize("order", _ORDERS)
    @pytest.mark.parametrize(
        "written",
        [
            "Login, start page",
            "[Team A] login [draft]",
            "a]",
            "key=value, id=99",
            "a,id=99",
            "id=99",
            "a,id=99,id=98",
            "a,state=ACTIVE,id=99,b",
            "two\nlines,id=99",
            "a,synced=x,id=99,b",
            "",
        ],
    )
    def test_a_name_or_goal_is_read_whole_whatever_it_holds(self, order: list[str], written: str):
        for free_text in ("name", "goal"):
            sprint = _sprint(_text(order, **{free_text: written}))

            assert (sprint.id, sprint.state) == (7, "closed")
            assert getattr(sprint, free_text) == written

    def test_a_name_and_a_goal_that_both_hold_an_id(self):
        sprint = _sprint(_text(name="B,id=98", goal="A,id=99"))

        assert (sprint.id, sprint.name, sprint.goal) == (7, "B,id=98", "A,id=99")

    @pytest.mark.parametrize("order", [list(_VALUES), _ID_FIRST])
    @pytest.mark.parametrize("completed", [_VALUES["completeDate"], "<null>"])
    def test_a_key_not_known_here_is_left_out_wherever_it_stands(self, order: list[str], completed: str):
        """After a name or a goal it cannot be told from their text."""
        expected = _sprint(_text(order, completeDate=completed))
        for before in order:
            sprint = _sprint(
                _text(order, completeDate=completed).replace(f"{before}=", f"originBoardId=3,{before}=", 1)
            )
            after = order[order.index(before) - 1] if order.index(before) else None
            kept = {after: f"{_VALUES[after]},originBoardId=3"} if after in ("name", "goal") else {}

            assert sprint == expected.model_copy(update=kept)

        assert _sprint(_text(order, completeDate=completed)[:-1] + ",originBoardId=3]").id == 7

    @pytest.mark.parametrize("order", _ORDERS)
    def test_a_key_not_known_here_after_an_absent_goal_is_no_goal(self, order: list[str]):
        assert _sprint(_text(order, goal="<null>,originBoardId=3")) == _sprint(_text(order, goal="<null>"))

    @pytest.mark.parametrize(
        "text", ["", "Sprint A", "Sprint@1f[]", "Sprint@1f[id=7,id=8]", "Sprint@1f[id=7,state=ACTIVE]"]
    )
    def test_a_text_that_is_no_sprint_is_refused(self, text: str):
        with pytest.raises((KeyError, ValueError)):
            _sprint(text)

    def test_a_text_with_hundreds_of_keys_is_refused_rather_than_searched_through(self):
        with pytest.raises(ValueError, match="cannot be told apart"):
            _sprint(_text(goal=",id=1" * 5_000))
