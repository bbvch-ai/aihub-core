from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence.rag.datalake.entities import BucketEntity, NamespaceEntity

from swiss_ai_hub.api.routes.knowledge.dto.namespace_dto import NamespaceDTO


class DatabaseNamesDTO(BaseModel):
    """A knowledge database and its folders by name only, for views that list them without browsing them, so they
    pay no per-folder document count."""

    name: Annotated[str, Field(description="Name of the database.")]
    display_name: Annotated[str | None, Field(description="Localized display name of the database.")]
    namespace_display_names: Annotated[
        dict[str, str | None],
        Field(description="Each visible namespace's name with its localized display name, in stored order."),
    ]

    @classmethod
    def from_bucket(
        cls, bucket: BucketEntity, display_name: str | None, namespaces: list[NamespaceEntity], t: LocaleHandler
    ) -> Self:
        """The database label is passed in because ``KnowledgeService`` extracts it for ``DatabaseDTO`` too; the
        folder labels use ``NamespaceDTO``'s extraction, so both listings read the same."""
        return cls(
            name=bucket.db_name,
            display_name=display_name,
            namespace_display_names={
                namespace.namespace_name: NamespaceDTO.safe_extract_locale_from_entity(namespace.display_name, t)
                for namespace in namespaces
            },
        )
