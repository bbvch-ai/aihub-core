from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator


class ExtractRecordsRequest(BaseModel):
    """What a model passes to `extract_records`: the whole table request in words, read by the same step as the
    Knowledge Extraction Agent's chat message, or the go-ahead for a selection whose sample the user agreed to.

    The words carry every criterion (place, kind of document, period, condition on documents and on rows, columns), so
    the tool and the agent get the same criteria from the same request; structured arguments next to them could only
    disagree with them.
    """

    request: Annotated[
        str,
        Field(
            description="The whole table request in words, complete on its own: the collection or folder if the user "
            "named one, the kind of document, the period in words (never as a year folder the user did not write), "
            "the condition on whole documents (e.g. a supplier or party), the condition on rows, and the columns. "
            "E.g. 'Collection Finance: invoices from Hooli dated 2025, only hardware lines; columns: invoice number, "
            "date, item, amount'. Write out anything an earlier message said instead of referring to it. Required "
            "for a new extraction."
        ),
    ] = ""
    confirm_sample: Annotated[
        bool,
        Field(
            description="True to extract every document of the selection the user was shown a sample of, after the "
            "user agreed; the request is then ignored. False for a new extraction."
        ),
    ] = False

    @model_validator(mode="after")
    def _a_new_extraction_has_a_request(self) -> Self:
        if not self.confirm_sample and not self.request.strip():
            raise ValueError(
                "a new extraction needs the request in words; to extract a sampled selection, confirm_sample"
            )
        return self
