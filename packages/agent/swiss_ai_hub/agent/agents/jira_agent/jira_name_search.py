from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraPerson


class JiraNameSearch(BaseModel):
    """What a call found for the name of a person. Whether nobody has it is known only once all calls of the answer
    have ended: another selection may hold their tickets."""

    model_config = ConfigDict(frozen=True)

    argument: Annotated[Literal["assignee", "reporter", "changed_by"], Field(description="Where the name was given.")]
    name: Annotated[str, Field(description="As the model gave it.")]
    found: Annotated[list[str], Field(description="The full names of the people it fits, empty for nobody.")]

    def finds(self, other: Annotated["JiraNameSearch", "A search that found nobody"]) -> bool:
        """Whether someone found here has the other name, for the same argument."""
        return self.argument == other.argument and any(
            JiraPerson(id=name, name=name).matches(other.name) for name in self.found
        )

    def repeats(self, other: Annotated["JiraNameSearch", "A search already told"]) -> bool:
        """The same name for the same argument, in capital letters or not, as Jira compares them."""
        return self.argument == other.argument and self.name.casefold() == other.name.casefold()

    def nobody(self, t: Annotated[LocaleHandler, "Translations in the run's language"]) -> str:
        """Also true of a person who exists and has no such ticket."""
        return t(f"agent.jira_agent.messages.nobody_{self.argument}", name=self.name)
