from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from swiss_ai_hub.core.jira.jira_custom_field import JiraCustomField
from swiss_ai_hub.core.jira.jira_custom_field_kind import JiraCustomFieldKind
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_person import JiraPerson

_ZURICH = ZoneInfo("Europe/Zurich")
_MADE_BY = "com.atlassian.jira.plugin.system.customfieldtypes"
_AGILE = "com.pyxis.greenhopper.jira"


def _answer(schema: dict[str, Any] | None = None, **more: Any) -> dict[str, Any]:
    names = {"id": "customfield_10046", "name": "Story Points", "clauseNames": ["cf[10046]", "Story Points"]}
    return {**names, "custom": True, "schema": schema or {"type": "number", "custom": f"{_MADE_BY}:float"}, **more}


def _field(value_type: str, made_by: str = f"{_MADE_BY}:any", items: str | None = None) -> JiraCustomField:
    return JiraCustomField.from_answer(_answer({"type": value_type, "custom": made_by, "items": items}))


class TestNames:
    def test_the_translated_name_the_stored_name_and_the_id_find_one_field(self):
        """`untranslatedName` is of Cloud; without it the stored name is what a query takes."""
        shown = {"name": "Story-Punkte", "clauseNames": ["Story Points[Number]", "cf[10046]", "Story Points"]}
        for more in ({"untranslatedName": "Story Points"}, {}):
            field = JiraCustomField.from_answer(_answer(**shown, **more))

            assert (field.name, field.stored_name, field.jql) == ("Story-Punkte", "Story Points", "cf[10046]")
            for name in ("story-punkte", " STORY POINTS ", "customfield_10046", "CF[10046]"):
                assert field.is_called(name)
            assert not field.is_called("Points")

    def test_a_field_without_search_names_still_has_its_name_and_id(self):
        field = JiraCustomField.from_answer(_answer(clauseNames=[]))

        assert (field.searchable, field.stored_name) == (False, "Story Points")
        assert field.is_called("story points")
        assert field.is_called("cf[10046]")

    def test_what_made_it_and_the_project_it_belongs_to(self):
        field = JiraCustomField.from_answer(_answer(), "PZ")

        assert (field.type, field.project, field.searchable) == (f"{_MADE_BY}:float", "PZ", True)
        assert JiraCustomField.from_answer(_answer()).project is None


class TestKind:
    @pytest.mark.parametrize(
        ("value_type", "items", "kind"),
        [
            ("number", None, JiraCustomFieldKind.NUMBER),
            ("string", None, JiraCustomFieldKind.TEXT),
            ("option", None, JiraCustomFieldKind.OPTION),
            ("array", "option", JiraCustomFieldKind.OPTION),
            ("array", "string", JiraCustomFieldKind.OPTION),
            ("option-with-child", None, JiraCustomFieldKind.OPTION),
            ("date", None, JiraCustomFieldKind.DATE),
            ("datetime", None, JiraCustomFieldKind.DATE),
            ("user", None, JiraCustomFieldKind.PERSON),
            ("array", "user", JiraCustomFieldKind.PERSON),
            ("any", None, None),
            ("team", None, None),
            ("array", "sd-customerorganization", None),
        ],
    )
    def test_it_follows_from_the_form_of_the_values(
        self, value_type: str, items: str | None, kind: JiraCustomFieldKind | None
    ):
        assert _field(value_type, items=items).kind is kind

    @pytest.mark.parametrize("items", ["json", "string"])
    def test_a_sprint_is_known_by_its_type_in_both_editions(self, items: str):
        assert _field("array", f"{_AGILE}:gh-sprint", items).kind is JiraCustomFieldKind.SPRINT

    def test_an_epic_link_is_read_as_the_key_it_holds(self):
        field = _field("any", f"{_AGILE}:gh-epic-link")

        assert (field.kind, field.read("ENG-7", _ZURICH)) == (JiraCustomFieldKind.TEXT, "ENG-7")

    def test_a_field_without_a_schema_has_no_kind(self):
        field = JiraCustomField.from_answer({"id": "customfield_1", "name": "Old", "custom": True})

        assert (field.kind, field.type, field.searchable) == (None, None, False)


class TestRead:
    @pytest.mark.parametrize(("value", "shown"), [(3.0, "3"), (0.5, "0.5"), (100.0, "100"), (0, "0"), (-2.5, "-2.5")])
    def test_a_number_keeps_its_digits(self, value: float, shown: str):
        assert str(_field("number").read(value, _ZURICH)) == shown

    def test_numbers_add_up_exactly(self):
        field = _field("number")

        assert field.read(0.1, _ZURICH) + field.read(0.2, _ZURICH) == Decimal("0.3")

    @pytest.mark.parametrize(
        ("value_type", "items", "value", "read"),
        [
            ("string", None, "Beta", "Beta"),
            ("string", None, "2026-01-05", "2026-01-05"),
            ("option", None, {"id": "1", "value": "High"}, ["High"]),
            ("option-with-child", None, {"value": "Switzerland", "child": {"value": "Bern"}}, ["Switzerland / Bern"]),
            ("option-with-child", None, {"value": "Switzerland"}, ["Switzerland"]),
            ("array", "option", [{"value": "Web"}, {"value": "Mobile"}], ["Web", "Mobile"]),
            ("array", "string", ["red", "green"], ["red", "green"]),
            ("date", None, "2026-01-05", date(2026, 1, 5)),
            ("datetime", None, "2026-01-05T23:30:00.000+0000", datetime(2026, 1, 6, 0, 30, tzinfo=_ZURICH)),
        ],
    )
    def test_a_value_is_read_as_its_kind(self, value_type: str, items: str | None, value: Any, read: Any):
        assert _field(value_type, items=items).read(value, _ZURICH) == read

    def test_people_are_a_list_whether_one_or_several_can_be_chosen(self):
        anna, jan = {"accountId": "a-1", "displayName": "Anna Meier"}, {"name": "jkunz", "displayName": "Jan Kunz"}

        assert _field("user").read(anna, _ZURICH) == [JiraPerson(id="a-1", name="Anna Meier")]
        assert [p.name for p in _field("array", items="user").read([anna, jan], _ZURICH)] == ["Anna Meier", "Jan Kunz"]

    @pytest.mark.parametrize("value", [None, []])
    @pytest.mark.parametrize("schema", [("option", None), ("array", "option"), ("array", "user"), ("user", None)])
    def test_an_empty_list_is_no_choice(self, schema: tuple[str, str | None], value: Any):
        assert _field(schema[0], items=schema[1]).read(value, _ZURICH) == []

    @pytest.mark.parametrize("value_type", ["number", "string", "date", "datetime"])
    def test_an_empty_single_value_is_none(self, value_type: str):
        assert _field(value_type).read(None, _ZURICH) is None

    @pytest.mark.parametrize(
        ("value_type", "items", "value"),
        [
            ("number", None, {"value": 3}),
            ("string", None, {"text": "x"}),
            ("date", None, "soon"),
            ("option", None, {"id": "1"}),
            ("option", None, {"value": None}),
            ("array", "option", [{"value": "Web"}, {"value": 5}]),
            ("option-with-child", None, {"value": "Switzerland", "child": {"value": None}}),
            ("array", "string", ["red", None]),
            ("array", "user", ["anna"]),
        ],
    )
    def test_a_value_of_another_form_fails_instead_of_counting_as_empty(
        self, value_type: str, items: str | None, value: Any
    ):
        field = _field(value_type, items=items)
        with pytest.raises(JiraMalformedAnswerError, match=r"Story Points \(customfield_10046\)"):
            field.read(value, _ZURICH)

    @pytest.mark.parametrize("value", ["Sprint@1f[id=7]", {"id": 7, "name": "A", "state": "paused"}, {"id": 7}])
    def test_a_sprint_that_cannot_be_read_fails(self, value: Any):
        field = _field("array", f"{_AGILE}:gh-sprint", "json")
        with pytest.raises(JiraMalformedAnswerError, match="cannot be read as sprint"):
            field.read([value], _ZURICH)

    def test_reading_a_field_without_a_kind_is_a_mistake_in_our_code(self):
        field = _field("any")
        with pytest.raises(ValueError, match="check its kind first"):
            field.read("x", _ZURICH)
