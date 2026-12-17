from typing import Annotated, Self

from pydantic import Field
from swiss_ai_hub.core.form import Checkbox, InputText, MultiSelect
from swiss_ai_hub.core.form.form import Form
from swiss_ai_hub.core.generative_ai import DocumentType

from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString


class KnowledgeDocumentConfig(Form):
    """Whether the model may work on whole knowledge documents, and on which part of each collection.

    The documents come from the collections the knowledge tool lists, narrowed to what the asking user may read; the
    glob and the document types limit them further, before anything reaches the model, so a model can only narrow them.
    """

    enabled: Annotated[
        bool | Checkbox,
        Field(description="Let the model list, search and read whole documents of the knowledge collections."),
    ] = False
    path_glob: Annotated[
        str | InputText | None,
        Field(description="Only documents whose path in its collection matches this glob, e.g. 'invoices/**'."),
    ] = None
    narrow_references: Annotated[
        bool,
        Field(description="Whether `#` references only pick among the configured collections instead of adding some."),
    ] = False
    document_types: Annotated[
        list[str] | MultiSelect,
        Field(
            description="Only documents of these types, of a type next to one, or of no recorded type; empty for every "
            "type. A request can narrow them, never widen them. Stored as names, so a type the catalog no longer "
            "holds is ignored instead of failing the profile."
        ),
    ] = []
    discovery: Annotated[
        bool | Checkbox,
        Field(
            description="Let the model search for the documents first and read only those it selects, instead of "
            "every document in the collections and path filter."
        ),
    ] = False

    @classmethod
    def as_form(cls) -> Self:
        """Without `discovery`: only a blueprint that reads every document unless told to search offers it, by adding
        `discovery_input()` to its own form."""
        return cls(
            enabled=Checkbox(
                label=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.enabled.label"),
                help=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.enabled.help"),
            ),
            path_glob=cls.path_glob_input(),
        )

    @staticmethod
    def discovery_input() -> Checkbox:
        return Checkbox(
            label=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.discovery.label"),
            help=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.discovery.help"),
        )

    @staticmethod
    def document_types_input() -> MultiSelect:
        """Every type of the catalog but `OTHER`, which stands for none of them."""
        return MultiSelect(
            label=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.document_types.label"),
            help=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.document_types.help"),
            options=[
                {
                    "label": AgentLocaleString.from_i18n_path(f"agent.knowledge_documents.document_types.{kind.value}"),
                    "value": kind.value,
                }
                for kind in DocumentType
                if kind is not DocumentType.OTHER
            ],
            option_label="label",
            option_value="value",
            filter=True,
        )

    @staticmethod
    def path_glob_input() -> InputText:
        return InputText(
            label=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.path_glob.label"),
            help=AgentLocaleString.from_i18n_path("agent.knowledge_documents.config.path_glob.help"),
        )
