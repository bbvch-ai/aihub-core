import pytest

from swiss_ai_hub.core.jira.jira_status import JiraStatus


class TestStatus:
    def test_a_status_carries_its_category(self):
        status = JiraStatus.from_answer(
            {
                "id": 3,
                "name": "In review",
                "statusCategory": {"id": 4, "key": "indeterminate", "name": "In Arbeit"},
            }
        )

        assert status == JiraStatus(id="3", name="In review", category="indeterminate", category_name="In Arbeit")

    @pytest.mark.parametrize(
        ("category", "done"),
        [("done", True), ("new", False), ("indeterminate", False), ("undefined", None), (None, None)],
    )
    def test_the_category_alone_says_whether_it_is_done(self, category: str | None, done: bool | None):
        assert JiraStatus(id="1", name="Done", category=category).done is done

    def test_a_status_without_a_category_is_read(self):
        assert JiraStatus.from_answer({"id": "1", "name": "Open"}).done is None
