from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_html import JiraHtml
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_picture_references import JiraPictureReferences
from swiss_ai_hub.core.jira.jira_timestamp import JiraTimestamp


class JiraTicketComment(BaseModel):
    """One comment as an agent reads it.

    Internal and restricted comments are included: whoever may use the agent sees what its Jira account sees. The
    sync pipeline, whose files more people read, leaves them out with its own class.
    """

    model_config = ConfigDict(frozen=True)

    id: Annotated[str, Field(description="Jira's comment id.")]
    author: Annotated[JiraPerson | None, Field(description="Who wrote it, if Jira says.")] = None
    created: Annotated[datetime, Field(description="When, in the time zone of the account's Jira profile.")]
    text: Annotated[str, Field(description="Markdown, with a marker where a picture of the ticket is shown.")]
    picture_ids: Annotated[list[str], Field(description="Attachments shown as pictures in it.")] = []

    @classmethod
    def from_answer(
        cls,
        answer: Annotated[dict[str, Any], "One comment"],
        html: Annotated[str | None, "The comment as Jira renders it"],
        pictures: Annotated[Mapping[str, str], "File names of the ticket's attachments by their id"],
        site: Annotated[str, "Jira's own address"],
        zone: Annotated[ZoneInfo, "The time zone of the account's Jira profile"],
    ) -> Self:
        body = answer.get("body")
        return cls(
            id=str(answer["id"]),
            author=JiraPerson.from_answer(answer.get("author")),
            created=JiraTimestamp.in_zone(answer["created"], zone),
            text=JiraHtml.to_markdown(html, site, pictures) or (body if isinstance(body, str) else ""),
            picture_ids=[i for i in JiraPictureReferences.shown_in(html, site) if i in pictures],
        )

    @staticmethod
    def are_all_embedded(hit: Annotated[dict[str, Any], "One issue of a search with the comment field"]) -> bool:
        """A search embeds only the newest comments of a ticket (20 on Cloud), but gives their total."""
        embedded = hit["fields"].get("comment") or {}
        return embedded.get("total", 0) <= len(embedded.get("comments") or [])

    @staticmethod
    def embedded_in(
        hit: Annotated[dict[str, Any], "One issue of a search with the comment field and renderedFields"],
    ) -> list[tuple[dict[str, Any], str | None]]:
        """Each comment with its HTML, which sits apart from it under ``renderedFields``."""
        rendered = ((hit.get("renderedFields") or {}).get("comment") or {}).get("comments") or []
        html_of = {comment["id"]: comment.get("body") for comment in rendered}
        comments = (hit["fields"].get("comment") or {}).get("comments") or []
        return [(comment, html_of.get(comment["id"])) for comment in comments]
