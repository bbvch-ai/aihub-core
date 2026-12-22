from typing import Annotated, Self

from pydantic import Field, TypeAdapter

from swiss_ai_hub.core.form.all_form_options import ALL_FORM_OPTIONS
from swiss_ai_hub.core.form.elements.column_select import ColumnSelect
from swiss_ai_hub.core.form.form import Form
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.i18n.locale_string import LocaleString

_DATE = LocaleString(en="Date", de="Datum")


class _TableConfig(Form):
    columns: Annotated[list[str] | ColumnSelect, Field(description="Columns every table holds")] = []

    @classmethod
    def as_form(cls) -> Self:
        return cls(columns=ColumnSelect(label="Columns", type_ref="table.kind", columns_by_type={"invoice": [_DATE]}))


class TestColumnSelect:
    def test_the_announced_element_carries_its_props_under_their_frontend_names(self):
        dumped = ColumnSelect(label="Columns", type_ref="table.kind", columns_by_type={"invoice": ["Date"]}).model_dump(
            by_alias=True
        )

        assert dumped["formkit"] == "columnSelect"
        assert dumped["typeRef"] == "table.kind"
        assert dumped["columnsByType"] == {"invoice": ["Date"]}

    def test_an_announced_element_is_read_back_as_a_column_select(self):
        element = ColumnSelect(label="Columns", name="columns", columns_by_type={"invoice": [_DATE]})

        restored = TypeAdapter(ALL_FORM_OPTIONS).validate_python(element.model_dump(by_alias=True))

        assert isinstance(restored, ColumnSelect)
        assert restored.in_locale(LocaleHandler("de")).columns_by_type == {"invoice": ["Datum"]}

    def test_the_columns_are_read_one_by_one_in_the_users_language(self):
        element = ColumnSelect(label="Columns", columns_by_type={"invoice": [_DATE, "Line item"]})

        assert element.in_locale(LocaleHandler("de")).columns_by_type == {"invoice": ["Datum", "Line item"]}

    def test_an_empty_list_is_a_valid_unset_state_so_the_field_is_neither_required_nor_switched(self):
        (element,) = _TableConfig.as_form().to_formkit_form()

        assert element.required is False
        assert element.nullable is not True
