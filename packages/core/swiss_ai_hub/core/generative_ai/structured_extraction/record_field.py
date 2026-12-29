import re
import unicodedata
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

RecordFieldType = Literal["string", "number", "integer", "boolean"]
RecordFieldMeaning = Literal["plain", "defined", "evident", "undefined"]

_NON_IDENTIFIER_CHARACTERS = re.compile(r"[^a-z0-9]+")


class RecordField(BaseModel):
    """One column of an extracted record.

    Only primitive types, because the schema is rebuilt into a model by jambo, which reads nothing but `properties`
    and would silently drop a nested or free-form value. Names are normalised on parse so two runs that spell a column
    differently ("Invoice Number", "invoice-number") still produce the same column.
    """

    name: Annotated[str, Field(description="Short snake_case identifier of the field, e.g. 'invoice_number'")]
    type: Annotated[RecordFieldType, Field(description="JSON type of the value: string, number, integer or boolean")]
    description: Annotated[str, Field(description="What the field holds and in which format, in one sentence")]
    meaning: Annotated[
        RecordFieldMeaning,
        Field(
            description="For a field with listed kinds: 'defined' when the request explains them, 'evident' when "
            "anyone can tell them apart, 'undefined' when only a contract or a rule could; otherwise 'plain'"
        ),
    ] = "plain"

    @property
    def printed_only(self) -> bool:
        """What the document does not print would be the model's guess: nothing it was given tells the kinds apart."""
        return self.meaning == "undefined"

    @model_validator(mode="after")
    def read_as_printed(self) -> Self:
        """A yes or no is never printed as such, so a boolean could only be guessed; as text it is what stands there."""
        if self.printed_only and self.type == "boolean":
            self.type = "string"
        return self

    @field_validator("name")
    @classmethod
    def normalise_name(cls, name: str) -> str:
        """Never raises: the wrapping LLM retries on validation errors, and an identical request cannot fix a name.

        An empty result is left for `RecordSchema.validated` to reject once, with every other problem of the schema.
        A name shadowing a Pydantic attribute (`json`, `copy`, `schema`) is suffixed rather than rejected, because
        jambo accepts it with only a warning and the generated model would hide the attribute.
        """
        ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
        normalised = _NON_IDENTIFIER_CHARACTERS.sub("_", ascii_name.strip().lower()).strip("_")
        if normalised[:1].isdigit():
            normalised = f"field_{normalised}"
        if normalised and hasattr(BaseModel, normalised):
            normalised = f"{normalised}_field"
        return normalised
