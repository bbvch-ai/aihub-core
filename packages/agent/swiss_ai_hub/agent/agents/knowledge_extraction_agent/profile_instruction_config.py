from typing import Annotated, Any, Self

from pydantic import Field
from swiss_ai_hub.core.form import ColumnSelect, DocumentTypeSelect, LocaleInput
from swiss_ai_hub.core.form.form import Form
from swiss_ai_hub.core.generative_ai import DocumentType, DocumentTypeCatalog
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

_TEXTS = "agent.knowledge_extraction_agent.config.instruction"


class ProfileInstructionConfig(Form):
    """What one Data Extraction profile is for, in one place: the instructions added for every request, the one
    document type it reads and the columns every table holds.

    With a type, the profile reads only documents classified as it, so the request adds only where, when and which
    (#573, step 7). Without one (a profile stored before this section existed) the profile keeps its earlier settings.
    """

    prompt: Annotated[
        LocaleString | LocaleInput,
        Field(description="Instructions added after the agent's own for every request of this profile."),
    ] = AgentLocaleString.from_i18n_path(f"{_TEXTS}.prompt.default")
    document_type: Annotated[
        str | DocumentTypeSelect | None,
        Field(description="The one document type this profile reads; None until an admin picks one."),
    ] = None
    columns: Annotated[
        list[str] | ColumnSelect,
        Field(description="Columns every table holds first, in order; empty for the type's default set."),
    ] = []

    @classmethod
    def as_form(cls) -> Self:
        return cls(
            prompt=LocaleInput(
                label=AgentLocaleString.from_i18n_path(f"{_TEXTS}.prompt.label"),
                help=AgentLocaleString.from_i18n_path(f"{_TEXTS}.prompt.help"),
                input_type="textarea",
                rows=4,
            ),
            document_type=DocumentTypeSelect(
                label=AgentLocaleString.from_i18n_path(f"{_TEXTS}.document_type.label"),
                help=AgentLocaleString.from_i18n_path(f"{_TEXTS}.document_type.help"),
                placeholder=AgentLocaleString.from_i18n_path(f"{_TEXTS}.document_type.placeholder"),
                options=cls.type_options(),
                collections_ref="knowledge_tool.sources",
                required=True,
            ),
            columns=ColumnSelect(
                label=AgentLocaleString.from_i18n_path(f"{_TEXTS}.columns.label"),
                help=AgentLocaleString.from_i18n_path(f"{_TEXTS}.columns.help"),
                placeholder=AgentLocaleString.from_i18n_path(f"{_TEXTS}.columns.placeholder"),
                type_ref="instruction.document_type",
                columns_by_type=cls.columns_by_type(),
            ),
        )

    @property
    def kind(self) -> DocumentType | None:
        """The picked type, or None when none is picked or the catalog no longer holds it."""
        if not isinstance(self.document_type, str) or self.document_type not in DocumentType:
            return None
        kind = DocumentType(self.document_type)
        return None if kind is DocumentType.OTHER else kind

    @property
    def table_columns(self) -> str | None:
        """The picked columns, comma-separated as the extraction reads them, or the picked type's default set in English
        when none was picked."""
        picked = [column.strip() for column in self.columns if column.strip()] if isinstance(self.columns, list) else []
        if picked or self.kind is None:
            return ", ".join(picked) or None
        return ", ".join(column.en or "" for column in self.default_columns(self.kind))

    @staticmethod
    def type_options() -> list[dict[str, Any]]:
        """Every catalog type but `OTHER`, which stands for none of them, with its name."""
        return [
            {
                "value": kind.value,
                "label": AgentLocaleString.from_i18n_path(f"agent.knowledge_documents.document_types.{kind.value}"),
            }
            for kind in ProfileInstructionConfig._offered_types()
        ]

    @staticmethod
    def columns_by_type() -> dict[str, list[LocaleString | str]]:
        """The columns the column select offers once a type is picked."""
        return {
            kind.value: list(ProfileInstructionConfig.default_columns(kind))
            for kind in ProfileInstructionConfig._offered_types()
        }

    @staticmethod
    def default_columns(kind: DocumentType) -> list[LocaleString]:
        """The values ingestion records for the type, in the catalog's order; `parties` is derived from the issuer and
        recipient, so it is left out."""
        return [
            AgentLocaleString.from_i18n_path(
                f"agent.knowledge_documents.document_attributes.{definition.attribute.value.removeprefix('document_')}"
            )
            for definition in DocumentTypeCatalog.applicable(kind)
            if not definition.is_derived
        ]

    @staticmethod
    def _offered_types() -> list[DocumentType]:
        return [kind for kind in DocumentType if kind is not DocumentType.OTHER]
