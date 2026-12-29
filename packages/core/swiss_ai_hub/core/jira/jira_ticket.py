from typing import Annotated, Any, ClassVar, Self

from pydantic import BaseModel, Field

from swiss_ai_hub.core.jira.jira_html import JiraHtml

_REST_PATH = "/rest/api/"


class JiraTicket(BaseModel):
    """One Jira ticket as an agent reads it: what a release note or a summary is written from.

    The description is markdown converted from the HTML Jira renders, the one text format Cloud and Data Center share.
    The reporter and the assignee are left out: no reader needs them, and they are people's names.
    """

    FIELDS: ClassVar[list[str]] = [
        "summary",
        "issuetype",
        "status",
        "labels",
        "components",
        "fixVersions",
        "description",
    ]

    key: Annotated[str, Field(description="Issue key, e.g. ABC-123.")]
    url: Annotated[str, Field(description="Where a person opens the ticket, from the site Jira reports itself at.")]
    project: Annotated[str, Field(description="Key of the project the ticket belongs to.")]
    issue_type: Annotated[str | None, Field(description="Issue type name, e.g. Bug or Story.")] = None
    status: Annotated[str | None, Field(description="Status name.")] = None
    status_category: Annotated[
        str | None,
        Field(
            description="Jira's status category key: new, indeterminate or done; undefined or absent for some Data "
            "Center statuses."
        ),
    ] = None
    summary: Annotated[str, Field(description="The ticket's summary.")]
    description: Annotated[str, Field(description="The description as markdown; empty when there is none.")] = ""
    labels: Annotated[list[str], Field(description="Labels.")] = []
    components: Annotated[list[str], Field(description="Component names.")] = []
    fix_versions: Annotated[list[str], Field(description="Fix version names.")] = []

    @classmethod
    def from_search_hit(
        cls, hit: Annotated[dict[str, Any], "One issue of a REST v2 search, with renderedFields"]
    ) -> Self:
        """The raw v2 description is wiki-markup text, never rich-text JSON; it stands in only when Jira rendered
        nothing for a description that has text."""
        fields = hit["fields"]
        site = cls.site_of(hit)
        rendered = (hit.get("renderedFields") or {}).get("description")
        raw = fields.get("description")
        return cls(
            key=hit["key"],
            url=f"{site}/browse/{hit['key']}",
            project=cls.project_of(hit["key"]),
            issue_type=cls._name(fields.get("issuetype")),
            status=cls._name(fields.get("status")),
            status_category=cls._category(fields.get("status")),
            summary=fields.get("summary") or "",
            description=JiraHtml.to_markdown(rendered, site) or (raw if isinstance(raw, str) else ""),
            labels=sorted(fields.get("labels") or []),
            components=sorted(cls._name(component) for component in fields.get("components") or []),
            fix_versions=sorted(cls._name(version) for version in fields.get("fixVersions") or []),
        )

    @staticmethod
    def site_of(hit: Annotated[dict[str, Any], "One issue, project or other answer of REST v2 with `self`"]) -> str:
        """The site Jira reports itself at, with a Data Center context path, e.g. https://jira.acme.ch/jira."""
        return hit["self"].split(_REST_PATH, 1)[0]

    @staticmethod
    def project_of(issue_key: Annotated[str, "Issue key, e.g. ABC-123"]) -> str:
        return issue_key.rsplit("-", 1)[0]

    @property
    def number(self) -> int:
        return int(self.key.rsplit("-", 1)[1])

    @property
    def done(self) -> bool | None:
        """Whether Jira counts the ticket as done, None when it does not say. A status name cannot tell: "Ready for
        test" and "Ausgeliefert" are each workflow's own words, while the category's key is the same everywhere."""
        match self.status_category:
            case "done":
                return True
            case "new" | "indeterminate":
                return False
            case _:
                return None

    @staticmethod
    def _category(status: dict[str, Any] | None) -> str | None:
        return ((status or {}).get("statusCategory") or {}).get("key")

    @staticmethod
    def _name(value: dict[str, Any] | None) -> str | None:
        return (value or {}).get("name")
