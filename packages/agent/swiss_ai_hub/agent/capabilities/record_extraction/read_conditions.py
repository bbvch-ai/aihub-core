import logging
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DocumentAttribute, DocumentAttributeCondition, DocumentType

logger = logging.getLogger(__name__)


class ReadConditions:
    """What a model's reading of conditions on documents is cleaned of, the same for a request and for a profile's
    instructions."""

    @staticmethod
    def known_types(names: Annotated[object, "The types as the model wrote them"]) -> object:
        """A type the catalog does not hold (a retired one the facets name, one the model made up) is dropped rather
        than failing the whole reading: the condition stays in document_condition in words, so the judge reads it."""
        if not isinstance(names, list):
            return names
        unknown = [name for name in names if isinstance(name, str) and name not in DocumentType]
        if unknown:
            logger.warning("[knowledge-extraction] unknown document types %r dropped", unknown)
        return [name for name in names if name not in unknown]

    @staticmethod
    def known_attributes(conditions: Annotated[object, "The conditions as the model wrote them"]) -> object:
        """A condition on an attribute the catalog does not hold is dropped like an unreadable bound, for the same
        reason as an unknown type."""
        if not isinstance(conditions, list):
            return conditions
        unknown = [
            condition
            for condition in conditions
            if isinstance(condition, dict)
            and isinstance(attribute := condition.get("attribute"), str)
            and attribute not in DocumentAttribute
        ]
        if unknown:
            logger.warning(
                "[knowledge-extraction] conditions on unknown attributes %r dropped",
                [condition["attribute"] for condition in unknown],
            )
        return [condition for condition in conditions if condition not in unknown]

    @staticmethod
    def only_for_rows(
        condition: DocumentAttributeCondition,
        rows: Annotated[str | None, "The condition on the rows, in words"],
        documents: Annotated[str | None, "The condition on the documents, in words"],
    ) -> bool:
        """Whether the condition repeats one the rows carry: on the document it would leave out right documents."""
        readable = condition.readable()
        return readable is not None and readable.stated_in(rows) and not readable.stated_in(documents)
