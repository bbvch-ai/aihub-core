from typing import Annotated

from pydantic import BaseModel, Field


class DatabaseNamesDTO(BaseModel):
    """A knowledge database and its folders by name only, for views that list them without browsing them, so they
    pay no per-folder document count."""

    name: Annotated[str, Field(description="Name of the database.")]
    display_name: Annotated[str | None, Field(description="Localized display name of the database.")]
    namespace_display_names: Annotated[
        dict[str, str | None],
        Field(description="Each visible namespace's name with its localized display name, in stored order."),
    ]
