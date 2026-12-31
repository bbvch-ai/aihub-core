from typing import Annotated, Any, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field


class JiraAttachment(BaseModel):
    """A file attached to a ticket: its name is shown, and only a picture is ever read."""

    PICTURE_TYPES: ClassVar[frozenset[str]] = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
    LARGEST_PICTURE_BYTES: ClassVar[int] = 5_000_000

    model_config = ConfigDict(frozen=True)

    id: Annotated[str, Field(description="Jira's attachment id.")]
    filename: Annotated[str, Field(description="The file's name.")]
    mime_type: Annotated[str, Field(description="The type Jira recorded, without parameters, e.g. image/png.")] = ""
    size: Annotated[int, Field(description="Size in bytes, as Jira recorded it.")] = 0
    content_url: Annotated[str, Field(description="Where Jira says the file is; only Data Center reads it there.")] = ""

    @classmethod
    def from_answer(cls, answer: Annotated[dict[str, Any], "One entry of a ticket's attachment field"]) -> Self:
        return cls(
            id=str(answer["id"]),
            filename=answer.get("filename") or "",
            mime_type=cls.bare_type(answer.get("mimeType") or ""),
            size=answer.get("size") or 0,
            content_url=answer.get("content") or "",
        )

    @property
    def is_readable_picture(self) -> bool:
        return self.mime_type in self.PICTURE_TYPES and self.size <= self.LARGEST_PICTURE_BYTES

    @staticmethod
    def bare_type(content_type: Annotated[str, "A content type, e.g. image/png;charset=UTF-8"]) -> str:
        return content_type.split(";")[0].strip().lower()
