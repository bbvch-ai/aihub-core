from typing import Annotated, Literal

from pydantic import BaseModel, Field

from swiss_ai_hub.core.generative_ai.structured_extraction.document_match import DocumentMatch

_VERDICTS: dict[str, Literal["yes", "no", "unsure"]] = {
    "same": "yes",
    "similar": "unsure",
    "other": "no",
    "unknown": "unsure",
}


class DocumentKindMatch(BaseModel):
    """How the kind of a document relates to the kind a request names, such as "rental agreements".

    A relation rather than a verdict: asked for "yes", "no" or "unsure", models said "yes" to a neighbouring kind.
    """

    document_kind: Annotated[
        str,
        Field(
            description="The kind of document this is, in the words of its own title or heading, e.g. 'Franchise "
            "Agreement'."
        ),
    ]
    relation: Annotated[
        Literal["same", "similar", "other", "unknown"],
        Field(description="How the kind of the document relates to the requested kind."),
    ]

    @property
    def as_match(self) -> DocumentMatch:
        """The relation as a verdict, with the document's own kind as the reason the user reads."""
        return DocumentMatch(verdict=_VERDICTS[self.relation], reason=self.document_kind)
