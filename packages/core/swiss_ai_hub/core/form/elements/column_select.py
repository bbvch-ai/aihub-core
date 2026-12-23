from typing import Annotated, Literal, Self

from pydantic import Field

from swiss_ai_hub.core.form.base.prime_vue_element import PrimeVueElement
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class ColumnSelect(PrimeVueElement):
    """
    A FormKit element for the columns a table holds: several picked from the columns of the type chosen in another
    field of the same form, plus any the admin types in.

    Picking a type fills in its columns while none are picked yet or the previous type's are still all there, so a
    type change never throws away columns the admin chose. The value is the list of column names in the admin's
    language, as a table's header shows them.

    ### Form Duality

    ```python
    class MyConfig(Form):
        columns: Annotated[list[str] | ColumnSelect, Field(description="Columns every table holds")] = []

        @classmethod
        def as_form(cls) -> "MyConfig":
            return cls(
                columns=ColumnSelect(
                    label=LocaleString(en="Columns"),
                    type_ref="instruction.document_type",
                    columns_by_type={"invoice": [LocaleString(en="Date"), LocaleString(en="Total amount")]},
                ),
            )
    ```
    """

    formkit: Annotated[Literal["columnSelect"], Field(description="Column select element.")] = "columnSelect"

    type_ref: Annotated[
        str | None,
        Field(
            description="Dot path, from the form root, of the field holding the picked type, e.g. "
            "'instruction.document_type'. Never prefix it with '$': FormKit compiles any schema string starting with "
            "one as an expression. Without a picked type only typed-in columns are offered.",
            alias="typeRef",
        ),
    ] = None

    columns_by_type: Annotated[
        dict[str, list[LocaleString | str]],
        Field(
            description="The columns offered for each type, by the type's name, in table order.", alias="columnsByType"
        ),
    ] = {}

    placeholder: Annotated[LocaleString | str | None, Field(description="Placeholder for the select")] = None

    def renders_own_unset_state(self) -> bool:
        """An empty select already says no column is picked, so the field needs no enable switch of its own."""
        return True

    def in_locale(self, t: LocaleHandler) -> Self:
        self_copy = super().in_locale(t)
        if isinstance(self_copy.placeholder, LocaleString):
            self_copy.placeholder = t.extract(self_copy.placeholder)
        self_copy.columns_by_type = {
            kind: [self._text(column, t) for column in columns] for kind, columns in self_copy.columns_by_type.items()
        }
        return self_copy

    @staticmethod
    def _text(value: LocaleString | str | dict, t: LocaleHandler) -> str:
        """A stored form holds a `LocaleString` as its plain dict, so both are read in the user's language."""
        if isinstance(value, dict):
            value = LocaleString.model_validate(value)
        return t.extract(value) if isinstance(value, LocaleString) else value
