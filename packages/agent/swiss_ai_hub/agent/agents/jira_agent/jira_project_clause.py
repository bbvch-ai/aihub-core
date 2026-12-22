from typing import Annotated

from pydantic import BaseModel, Field


class JiraProjectClause(BaseModel):
    """A project clause of a condition that names a permitted project by a word of its name, e.g. `project =
    "aihub-core"` for GHC "GitHub aihub-core (import)". Jira knows no project by that word, so the clause is
    corrected once, for all its values together, to the keys they mean."""

    written: Annotated[str, Field(description="The clause as the condition writes it.")]
    negated: Annotated[
        bool, Field(description="Whether the clause excludes the projects, by its operator or a NOT before it.")
    ]
    under_negation: Annotated[
        bool, Field(description="Whether a NOT or ! right before the clause turns its operator around.")
    ] = False
    words: Annotated[list[str], Field(description="The values read as a permitted project's name.")]
    keys: Annotated[
        list[str],
        Field(description="The permitted keys the clause means: those its words match and those it names itself."),
    ]
