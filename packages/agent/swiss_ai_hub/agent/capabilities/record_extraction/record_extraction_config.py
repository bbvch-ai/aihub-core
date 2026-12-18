from typing import Annotated, Self

from pydantic import Field
from swiss_ai_hub.core.form import Checkbox, InputNumber, InputText, ModelSelect
from swiss_ai_hub.core.form.constraints import Ge, Le
from swiss_ai_hub.core.form.form import Form

from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString


class RecordExtractionConfig(Form):
    """How tables are extracted from knowledge documents: with which model, and within which limits.

    One answer extracts every document of a selection, so the ceiling bounds its time and cost: every file is one or
    more model calls. Nothing is cut: a selection above the ceiling is not extracted, the answer asks to narrow it,
    and every row goes into the table's file. Without `confirm_request` nothing is asked back, so a run nobody watches
    (another agent asking, later a schedule) ends with a table or a text answer instead of a question.

    `columns` fixes what a profile's table always holds, so a profile made for one purpose keeps its shape whatever a
    request asks: a request can add columns after them, never drop one. Only the Knowledge Extraction Agent's form
    offers it; a blueprint whose tables serve many purposes leaves it empty.
    """

    # A blank default rather than None: an optional field hides behind an "Enable" switch in the form.
    columns: Annotated[
        str | InputText,
        Field(
            description="Columns every table of this profile holds first, comma-separated; a request adds its own "
            "after them. Empty: the request names every column."
        ),
    ] = ""

    confirm_request: Annotated[
        bool | Checkbox,
        Field(
            description="Ask the user to confirm the request in a form, and a sample of a large selection, before "
            "reading. A run asked by another agent never asks."
        ),
    ] = False

    extraction_model_name: Annotated[
        str | ModelSelect | None,
        Field(description="Model that reads each document and extracts its rows; the main model when empty."),
    ] = None
    max_documents_total: Annotated[
        int | InputNumber,
        Field(
            description="Above this many matching documents nothing is read; the answer says how to narrow the request."
        ),
        Ge(1),
        Le(10_000),
    ] = 1000
    max_document_chars: Annotated[
        int | InputNumber,
        Field(description="Longer documents are read only in their relevant parts and marked as partly read."),
        Ge(1000),
        Le(2_000_000),
    ] = 500_000
    max_parallel_extractions: Annotated[
        int | InputNumber,
        Field(description="How many extraction calls to the model one agent replica makes at once."),
        Ge(1),
        Le(32),
    ] = 4

    @classmethod
    def as_form(cls) -> Self:
        return cls(
            confirm_request=Checkbox(
                label=cls._text("confirm_request.label"),
                help=cls._text("confirm_request.help"),
            ),
            extraction_model_name=ModelSelect(
                label=cls._text("extraction_model_name.label"),
                help=cls._text("extraction_model_name.help"),
                mode="chat",
            ),
            max_documents_total=InputNumber(
                label=cls._text("max_documents_total.label"),
                help=cls._text("max_documents_total.help"),
                min=1,
                max=10_000,
                step=100,
            ),
            max_document_chars=InputNumber(
                label=cls._text("max_document_chars.label"),
                help=cls._text("max_document_chars.help"),
                min=1000,
                max=2_000_000,
                step=10_000,
            ),
            max_parallel_extractions=InputNumber(
                label=cls._text("max_parallel_extractions.label"),
                help=cls._text("max_parallel_extractions.help"),
                min=1,
                max=32,
            ),
        )

    @classmethod
    def columns_input(cls) -> InputText:
        return InputText(label=cls._text("columns.label"), help=cls._text("columns.help"))

    @property
    def profile_columns(self) -> str | None:
        """The profile's columns as stored, or None when it sets none."""
        return (self.columns.strip() or None) if isinstance(self.columns, str) else None

    @staticmethod
    def _text(key: str) -> AgentLocaleString:
        return AgentLocaleString.from_i18n_path(f"agent.record_extraction.config.{key}")
