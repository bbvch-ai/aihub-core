import logging
import re
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DocumentAttribute, DocumentAttributeCondition, DocumentType

logger = logging.getLogger(__name__)

# The names of the type whose documents almost always carry a narrower title, in the agent's languages.
_GENERAL_KIND_WORDS = frozenset(
    "contract contracts agreement agreements vertrag verträge verträgen vereinbarung vereinbarungen contrat contrats "
    "accord accords contratto contratti accordo accordi".split()
)
_FILLER_WORDS = frozenset(
    "a all an and any each every of or the "
    "alle aller allen das dem den der des die ein eine einem einen einer eines jede jeden jeder oder über und von vom "
    "au aux chaque d de des du et l la le les ou par sur tous tout toute toutes un une "
    "dei del della delle dello degli di e gli i il lo o ogni tutta tutte tutti tutto uno una".split()
)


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
    def narrower_kind(kind: Annotated[object, "The kind of document as the model wrote it"]) -> object:
        """No kind when it only names the type "contract": a model asked whether a license agreement is one of "all
        agreements" also says no, and right documents would be left out."""
        return kind if isinstance(kind, str) and ReadConditions.narrowing_words(kind) else None

    @staticmethod
    def narrowing_words(text: Annotated[str, "A kind of document, or a condition that may name one"]) -> set[str]:
        """Its words beside articles, prepositions, "all" and the names of the type "contract"."""
        return set(re.findall(r"\w+", text.casefold())) - _GENERAL_KIND_WORDS - _FILLER_WORDS

    @staticmethod
    def beyond_kind(
        documents: Annotated[str | None, "The condition on the documents, in words"],
        kind: Annotated[str | None, "The kind of document, in words"],
    ) -> str | None:
        """The condition without the part that only repeats the kind, which is judged on its own: judged once more next
        to the extraction, a document the kind left open could be dropped instead of marked for checking. The form lists
        the parts with semicolons, and a model that reads it again may copy the line."""
        if not documents or not kind:
            return documents
        parts = [part.strip() for part in documents.split(";")]
        kept = [part for part in parts if part.casefold() != kind.strip().casefold()]
        return documents if len(kept) == len(parts) else "; ".join(kept) or None

    @staticmethod
    def only_for_rows(
        condition: DocumentAttributeCondition,
        rows: Annotated[str | None, "The condition on the rows, in words"],
        documents: Annotated[str | None, "The condition on the documents, in words"],
    ) -> bool:
        """Whether the condition repeats one the rows carry: on the document it would leave out right documents."""
        readable = condition.readable()
        return readable is not None and readable.stated_in(rows) and not readable.stated_in(documents)
