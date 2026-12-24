from collections.abc import Collection
from typing import Annotated, Any, ClassVar, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_attachment import JiraAttachment
from swiss_ai_hub.core.jira.jira_custom_field import JiraCustomField
from swiss_ai_hub.core.jira.jira_history_entry import JiraHistoryEntry
from swiss_ai_hub.core.jira.jira_html import JiraHtml
from swiss_ai_hub.core.jira.jira_picture_references import JiraPictureReferences
from swiss_ai_hub.core.jira.jira_related_ticket import JiraRelatedTicket
from swiss_ai_hub.core.jira.jira_ticket import JiraTicket
from swiss_ai_hub.core.jira.jira_ticket_comment import JiraTicketComment
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_ticket_overview import JiraTicketOverview


class JiraTicketDetails(BaseModel):
    """One whole ticket. A part that was not asked for is None, never an empty list, and its number still says how
    much there is to load; the history has no number, because Jira gives none without loading it."""

    OVERVIEW_FIELDS: ClassVar[list[JiraTicketField]] = [
        field for field in JiraTicketField if field is not JiraTicketField.DESCRIPTION
    ]
    FIELDS: ClassVar[list[str]] = [*JiraTicketField, "attachment", "comment", "subtasks", "issuelinks"]

    model_config = ConfigDict(frozen=True)

    overview: Annotated[
        JiraTicketOverview, Field(description="Every field but the description, whose text here is markdown instead.")
    ]
    description: Annotated[
        str, Field(description="Markdown, with a marker where a picture of the ticket is shown; empty without one.")
    ]
    description_picture_ids: Annotated[list[str], Field(description="Attachments shown in the description.")] = []
    attachments: Annotated[list[JiraAttachment], Field(description="Every attached file.")] = []

    comments: Annotated[list[JiraTicketComment] | None, Field(description="Newest first.")] = None
    related: Annotated[
        list[JiraRelatedTicket] | None, Field(description="The parent, the sub-tasks, then the linked tickets.")
    ] = None
    epic_tickets: Annotated[
        list[JiraRelatedTicket] | None,
        Field(description="The tickets of an epic within the scope; None also for a ticket that is no epic."),
    ] = None

    comment_count: Annotated[
        int, Field(description="How many comments Jira counts. Fewer in `comments` means some could not be read.")
    ] = 0
    link_count: Annotated[int, Field(description="How many linked tickets there are.")] = 0
    subtask_count: Annotated[int, Field(description="How many sub-tasks there are.")] = 0
    has_parent: Annotated[bool, Field(description="Whether the ticket has a parent.")] = False
    is_epic: Annotated[
        bool, Field(description="Whether it holds other tickets above sub-task level. Only Cloud says so.")
    ] = False

    @classmethod
    def from_search_hit(
        cls,
        hit: Annotated[dict[str, Any], "One issue of a REST v2 search for `FIELDS`, with renderedFields"],
        zone: Annotated[ZoneInfo, "The time zone of the account's Jira profile"],
        permitted_projects: Annotated[Collection[str], "Keys of the projects tickets may be read from"],
        comments: Annotated[list[JiraTicketComment] | None, "Its comments, if asked for"] = None,
        related: Annotated[list[JiraRelatedTicket] | None, "Its related tickets, if asked for"] = None,
        epic_tickets: Annotated[list[JiraRelatedTicket] | None, "The tickets of this epic, if asked for"] = None,
        history: Annotated[list[JiraHistoryEntry] | None, "Its whole history, if asked for"] = None,
        custom_fields: Annotated[Collection[JiraCustomField], "The custom fields the search asked for"] = (),
    ) -> Self:
        fields, site = hit["fields"], JiraTicket.site_of(hit)
        html, raw = (hit.get("renderedFields") or {}).get("description"), fields.get("description")
        pictures = cls.file_names(hit)
        return cls(
            overview=JiraTicketOverview.from_search_hit(
                hit, cls.OVERVIEW_FIELDS, zone, permitted_projects, history, custom_fields
            ),
            description=JiraHtml.to_markdown(html, site, pictures) or (raw if isinstance(raw, str) else ""),
            description_picture_ids=[i for i in JiraPictureReferences.shown_in(html, site) if i in pictures],
            attachments=[JiraAttachment.from_answer(answer) for answer in fields.get("attachment") or []],
            comments=comments,
            related=related,
            epic_tickets=epic_tickets,
            comment_count=JiraTicketComment.count_in(hit),
            link_count=len(fields.get("issuelinks") or []),
            subtask_count=len(fields.get("subtasks") or []),
            has_parent=bool(fields.get("parent")),
            is_epic=cls.holds_tickets(hit),
        )

    @staticmethod
    def file_names(hit: Annotated[dict[str, Any], "One issue with the attachment field"]) -> dict[str, str]:
        """The ticket's attachments by id: a picture counts as the ticket's own only when its id is among them."""
        return {str(answer["id"]): answer.get("filename") or "" for answer in hit["fields"].get("attachment") or []}

    @staticmethod
    def holds_tickets(hit: Annotated[dict[str, Any], "One issue with the issue type"]) -> bool:
        """Level 1 is an epic; Data Center gives no level, since an epic there is tied by a custom field."""
        return ((hit["fields"].get("issuetype") or {}).get("hierarchyLevel") or 0) >= 1

    @property
    def key(self) -> str:
        return self.overview.key

    @property
    def history(self) -> list[JiraHistoryEntry] | None:
        """Every change, newest first; None when it was not asked for."""
        return self.overview.loaded_history

    @property
    def pictures(self) -> list[JiraAttachment]:
        """The ticket's own attachments shown in the text that was read, in the order shown, whatever their kind;
        those in comments only when the comments were loaded."""
        shown = [*self.description_picture_ids, *(i for comment in self.comments or [] for i in comment.picture_ids)]
        attachment_of = {attachment.id: attachment for attachment in self.attachments}
        return [attachment_of[attachment_id] for attachment_id in dict.fromkeys(shown)]
