from typing import Annotated, Any, Literal, Self

from pydantic import Field

from swiss_ai_hub.core.form.base.prime_vue_element import PrimeVueElement
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class DocumentTypeSelect(PrimeVueElement):
    """
    A FormKit element for picking one document type among those ingestion classified in the collections chosen
    elsewhere on the same form.

    The options come from the documents rather than from the whole type catalogue, each with how many documents of
    the chosen collections hold it, so an admin cannot pick a type the collections hold none of; documents without a
    type are counted apart. The value is the type's name, as `DocumentType` stores it.

    `options` name every type the blueprint offers, each with its label and default columns: the counts come from the
    documents at runtime, the words from the blueprint, so the platform needs no translation of either.

    ### Form Duality

    ```python
    class MyConfig(Form):
        document_type: Annotated[DocumentType | DocumentTypeSelect | None, Field(description="Type read")] = None

        @classmethod
        def as_form(cls) -> "MyConfig":
            return cls(
                document_type=DocumentTypeSelect(
                    label=LocaleString(en="Document type"),
                    options=[{"value": "invoice", "label": LocaleString(en="Invoice"),
                              "columns": LocaleString(en="date, issuer, total amount")}],
                    collections_ref="knowledge_tool.sources",
                    columns_ref="instruction.columns",
                ),
            )
    ```
    """

    formkit: Annotated[
        Literal["documentTypeSelect"],
        Field(description="Document type select element."),
    ] = "documentTypeSelect"

    collections_ref: Annotated[
        str | None,
        Field(
            description="Dot path, from the form root, of the list of knowledge sources whose collections supply the "
            "options, e.g. 'knowledge_tool.sources'. Never prefix it with '$': FormKit compiles any schema string "
            "starting with one as an expression. While no collection is chosen there is nothing to offer.",
            alias="collectionsRef",
        ),
    ] = None

    columns_ref: Annotated[
        str | None,
        Field(
            description="Dot path, from the form root, of the text field a picked type pre-fills with its default "
            "columns while that field is empty or still holds the previous type's defaults.",
            alias="columnsRef",
        ),
    ] = None

    placeholder: Annotated[
        LocaleString | str | None,
        Field(description="Placeholder for the select"),
    ] = None

    options: Annotated[
        list[dict[str, Any]],
        Field(description="Every offered type: `value` (its name), `label` and `columns` (its default columns)."),
    ] = []

    def renders_own_unset_state(self) -> bool:
        """An empty select already says no type is picked, so the field needs no enable switch of its own."""
        return True

    def in_locale(self, t: LocaleHandler) -> Self:
        self_copy = super().in_locale(t)
        if isinstance(self_copy.placeholder, LocaleString):
            self_copy.placeholder = t.extract(self_copy.placeholder)
        self_copy.options = [
            {**option, "label": self._text(option.get("label"), t), "columns": self._text(option.get("columns"), t)}
            for option in self_copy.options
        ]
        return self_copy

    @staticmethod
    def _text(value: object, t: LocaleHandler) -> object:
        """A stored form holds a `LocaleString` as its plain dict, so both are read in the user's language."""
        if isinstance(value, dict):
            value = LocaleString.model_validate(value)
        return t.extract(value) if isinstance(value, LocaleString) else value
