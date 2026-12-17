from typing import Annotated, Self

from pydantic import Field, model_validator
from swiss_ai_hub.core.generative_ai import KnowledgeDocumentCriteria

from swiss_ai_hub.agent.capabilities.record_extraction.extract_records_arguments import ExtractRecordsArguments


class ExtractRecordsToolArguments(ExtractRecordsArguments):
    """An `extract_records` call as its request form shows and answers it: the places, rows and columns the request
    was read as (`ExtractionCallReading.as_arguments`). A separate model, so the selection preview and the blueprint's
    structured selection keep their fields; the model itself passes `ExtractRecordsRequest`."""

    any_of: Annotated[
        list[KnowledgeDocumentCriteria],
        Field(
            description=f"{ExtractRecordsArguments.model_fields['any_of'].description} Required for a new extraction."
        ),
    ] = []
    fields: Annotated[
        str,
        Field(
            description=f"{ExtractRecordsArguments.model_fields['fields'].description} Required for a new extraction."
        ),
    ] = ""
    confirm_sample: Annotated[
        bool,
        Field(
            description="True to extract every document of the selection the user was shown a sample of, after the "
            "user agreed; the other arguments are then ignored. False for a new extraction."
        ),
    ] = False

    @model_validator(mode="after")
    def _a_new_extraction_names_its_documents_and_columns(self) -> Self:
        if not self.confirm_sample and not (self.any_of and self.fields.strip()):
            raise ValueError("a new extraction needs any_of and fields; to extract a sampled selection, confirm_sample")
        return self
