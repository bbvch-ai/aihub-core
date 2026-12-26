from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraPerson


class JiraNameSearch(BaseModel):
    """What a call found for the name of who made a change. Whether nobody has it is known only once all calls of the
    answer have ended: another selection may hold their changes."""

    model_config = ConfigDict(frozen=True)

    name: Annotated[str, Field(description="As the model gave it.")]
    found: Annotated[list[str], Field(description="The full names of the people it fits, empty for nobody.")]

    def finds(self, other: Annotated["JiraNameSearch", "A search that found nobody"]) -> bool:
        """Whether someone found here has the other name."""
        return any(JiraPerson(id=name, name=name).matches(other.name) for name in self.found)

    def repeats(self, other: Annotated["JiraNameSearch", "A search already told"]) -> bool:
        """The same name, in capital letters or not, as Jira compares them."""
        return self.name.casefold() == other.name.casefold()

    def nobody(self, t: Annotated[LocaleHandler, "Translations in the run's language"]) -> str:
        """Also true of a person who exists and never made such a change."""
        return t("agent.jira_agent.messages.nobody_changed_by", name=self.name)
