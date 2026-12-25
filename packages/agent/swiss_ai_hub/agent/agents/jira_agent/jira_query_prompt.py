from collections.abc import Callable, Sequence
from datetime import date
from typing import Annotated, ClassVar

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraProject, JiraVersion

from swiss_ai_hub.agent.capabilities.conversation.newest_turns import NewestTurns

_KEY = "agent.jira_agent.prompt"


class JiraQueryPrompt:
    """What the query model reads: the instructions, what it may select from, and the user's requests.

    It never sees the fixed filter: the filter is the admin's, applied whatever the condition says, and a model that
    knew it could only try to work around it. It sees the user's earlier requests, not the answers, so a long answer
    cannot push the earlier question out of the room, and a follow-up ("only the bugs") keeps what it refers to.
    """

    MAX_LISTED_VERSIONS: ClassVar[int] = 200
    EARLIER_REQUESTS_TOKENS: ClassVar[int] = 2000
    ANSWER_FIELDS: ClassVar[str] = "summary, issue type, status, labels, components, fix versions, description"

    @staticmethod
    def newest_versions(
        versions: Annotated[Sequence[JiraVersion], "Every version of the permitted projects"],
    ) -> list[JiraVersion]:
        """Jira lists versions in its own order per project. Newest first here: unarchived before archived, the
        latest release date first with undated ones (usually the upcoming) ahead, then the newest id, since Jira
        numbers versions site-wide as they are created."""
        return sorted(
            versions,
            key=lambda version: (
                not version.archived,
                version.release_date or date.max,
                int(version.id) if version.id.isdigit() else 0,
            ),
            reverse=True,
        )

    @classmethod
    def earlier_requests(
        cls,
        history: Annotated[list[ChatMessage], "The conversation, the current message last"],
        counter: Annotated[Callable[[str], list[int]], "The query model's token counter"],
    ) -> list[str]:
        """The user's earlier messages that fit a small room, newest first."""
        asked = [message for message in history[:-1] if message.role == MessageRole.USER and (message.content or "")]
        kept = NewestTurns.within(asked, cls.EARLIER_REQUESTS_TOKENS, counter)
        return [message.content or "" for message in reversed(kept)]

    @staticmethod
    def step_by_step_rules(
        on_cloud: Annotated[bool, "Whether the Jira is Cloud, where an epic is a parent"],
        extra: Annotated[Sequence[str], "How a condition names sprint, story points and additional fields"],
    ) -> str:
        """Added to the profile's instructions when a tool call is turned into a condition. Code refuses a person or a
        text search and names the right argument; it could not see a clause that was left out."""
        epic = "parent" if on_cloud else '"Epic Link"'
        return "\n".join(
            [
                "- Never leave out a part of the request. When it names a person or words to look for in the text, "
                'write that clause too, e.g. assignee = "Name" or text ~ "word", even if it may be refused.',
                f"- The tickets of an epic: {epic} = ABC-1, with the epic's key.",
                "- The backlog: statusCategory != Done AND issuetype not in subTaskIssueTypes() AND (sprint is EMPTY "
                "OR sprint not in (openSprints(), futureSprints())), also without the epics, by the name the projects "
                "list for that type.",
                "- For !=, not in and NOT, Jira leaves out tickets where the field is empty. So always write which you "
                'mean. "Does not have X" includes them: (component != "X" OR component is EMPTY). "Has another value", '
                'such as a version that is not released, does not: (fixVersion != "X" AND fixVersion is not EMPTY). '
                "Type, status and project are never empty.",
                *extra,
            ]
        )

    @classmethod
    def messages(
        cls,
        instructions: Annotated[str, "The profile's query instructions"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
        versions: Annotated[Sequence[JiraVersion], "The versions, newest first"],
        today: Annotated[date, "Today's date, for relative dates"],
        earlier: Annotated[Sequence[str], "The user's earlier requests, newest first"],
        request: Annotated[str, "The user's message"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> list[ChatMessage]:
        listed = versions[: cls.MAX_LISTED_VERSIONS]
        version_lines = "\n".join(cls._version_line(version) for version in listed) or t(f"{_KEY}.no_versions")
        if len(versions) > len(listed):
            version_lines += "\n" + t(f"{_KEY}.older_versions", count=len(versions) - len(listed))
        system = cls.paragraphs(
            t(f"{_KEY}.query_role"),
            t(f"{_KEY}.query_instructions", instructions=instructions),
            t(
                f"{_KEY}.query_rules",
                projects=cls.named_projects(projects),
                today=today.isoformat(),
                fields=cls.ANSWER_FIELDS,
            ),
            t(f"{_KEY}.query_issue_types", types=cls._issue_type_lines(projects, t)),
            t(f"{_KEY}.query_versions", versions=version_lines),
            t(f"{_KEY}.query_format"),
        )
        earlier_lines = "\n".join(f"- {text}" for text in earlier) or t(f"{_KEY}.no_earlier_requests")
        user = cls.paragraphs(
            t(f"{_KEY}.request_earlier", earlier=earlier_lines), t(f"{_KEY}.request_current", request=request)
        )
        return [ChatMessage(role=MessageRole.SYSTEM, content=system), ChatMessage(role=MessageRole.USER, content=user)]

    @staticmethod
    def named_projects(projects: Annotated[Sequence[JiraProject], "The permitted projects"]) -> str:
        """Each key with its Jira name, e.g. GHC ("GitHub aihub-core (import)"), so the model can tell which project a
        word of the request means and write its key."""
        return ", ".join(
            project.key if project.name == project.key else f'{project.key} ("{project.name}")' for project in projects
        )

    @staticmethod
    def paragraphs(*texts: str) -> str:
        """Paragraphs are separate translations, since the YAML formatter drops blank lines inside a block."""
        return "\n\n".join(texts)

    @staticmethod
    def _issue_type_lines(projects: Sequence[JiraProject], t: LocaleHandler) -> str:
        """One line per list, the projects sharing it together, so a model writes "defect" as the type Jira knows
        rather than one it guessed."""
        listed: dict[tuple[str, ...], list[str]] = {}
        for project in projects:
            listed.setdefault(tuple(project.issue_types), []).append(project.key)
        not_listed = t(f"{_KEY}.issue_types_not_listed")
        return "\n".join(
            f"- {', '.join(keys)}: {', '.join(types) if types else not_listed}" for types, keys in listed.items()
        )

    @staticmethod
    def _version_line(version: JiraVersion) -> str:
        states = [
            state for state, applies in (("released", version.released), ("archived", version.archived)) if applies
        ]
        if version.release_date:
            states.append(f"release date {version.release_date.isoformat()}")
        suffix = f" ({', '.join(states)})" if states else ""
        return f'- "{version.name}" in {version.project}{suffix}'
