"""#573's acceptance criteria on which documents a request read from the prompt selects, run from the discover step
through the real selector: a profile without types lets each request choose its types, a `#` reference picks among
the profile's collections, and a request adding no condition of its own selects the same documents every run. The
reading itself is a model's answer, so it is fixed here: these tests prove the code half, not the model's."""

import random
import sys
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    ConversationContextualizedEvent,
    ExtractRecordsEvent,
    KnowledgeReference,
    UserMessageEvent,
)
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentType,
    KnowledgeDocumentListing,
    KnowledgeDocumentSelector,
    KnowledgeDocumentSummary,
    LLMConfig,
)
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.persistence import MilvusVectorStoreConfig
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent import KnowledgeExtractionAgent
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent_config import (
    KnowledgeExtractionAgentConfig,
)
from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_config import KnowledgeToolConfig
from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_source import KnowledgeToolSource
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_config import RecordExtractionConfig
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
LEGAL = BucketNamespacePair(bucket_name="docs", namespace_name="legal")
FINANCE = BucketNamespacePair(bucket_name="docs", namespace_name="finance")
WHOLE = "swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request"
SCOPE = "swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope"
LIVE = {"docs": ["legal", "finance"]}


def _document(
    collection: BucketNamespacePair, path: str, document_type: str | None, issued: str | None = None
) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=f"{collection.namespace_name}/{path}",
        collection=collection,
        collection_name=f"{collection.bucket_name}/{collection.namespace_name}",
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        document_type=document_type,
        document_types=[document_type] if document_type else [],
        document_attributes={"document_date": issued, "document_date_precision": "day" if issued else None},
    )


DOCUMENTS = [
    _document(LEGAL, "contracts/hooli-framework.pdf", "contract", "2024-03-01"),
    _document(LEGAL, "contracts/hooli-sla.pdf", "service_level_agreement", "2024-03-01"),
    _document(LEGAL, "contracts/scan-0042.pdf", None),
    _document(LEGAL, "contracts/hooli-invoice-filed-here.pdf", "invoice", "2025-05-02"),
    _document(FINANCE, "invoices/2025/hooli-1.pdf", "invoice", "2025-02-14"),
    _document(FINANCE, "invoices/2025/hooli-credit.pdf", "credit_note", "2025-03-01"),
    _document(FINANCE, "invoices/2024/hooli-0.pdf", "invoice", "2024-11-03"),
    _document(FINANCE, "invoices/2025/hooli-contract-copy.pdf", "contract", "2025-01-10"),
]


def _reading(
    document_types: list[DocumentType] | None = None, period: tuple[str, str] | None = None
) -> ExtractionRequestAnswer:
    return ExtractionRequestAnswer(
        is_table_request=True,
        confirms_sample=False,
        locations=[],
        fields="number, date, amount",
        document_condition=None,
        period_start=period[0] if period else None,
        period_end=period[1] if period else None,
        document_types=document_types or [],
        attribute_conditions=[],
        instructions=None,
        calculation=None,
        document_kind=None,
        row_terms=None,
        document_terms=None,
    )


def _config(*, path_glob: str | None = None, document_types: list[str] | None = None) -> KnowledgeExtractionAgentConfig:
    """A profile on two collections, with the form off, as #573 ships it."""
    store = MilvusVectorStoreConfig(collection_name="docs", index_namespaces=["legal", "finance"])
    return KnowledgeExtractionAgentConfig(
        agent_id="tables",
        name=LocaleString(en="Tables"),
        description=LocaleString(en="Tables"),
        llm=LLMConfig(model_name="text-generation/dummy"),
        knowledge_tool=KnowledgeToolConfig(sources=[KnowledgeToolSource(vector_store=store)]),
        knowledge_documents=KnowledgeDocumentConfig(path_glob=path_glob, document_types=document_types or []),
        record_extraction=RecordExtractionConfig(confirm_request=False),
    )


def _displayer() -> MagicMock:
    displayer = MagicMock(spec=EventDisplayer)
    displayer.display_chunk = AsyncMock()
    return displayer


class _Thread:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    async def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    async def set(self, key: str, value: Any) -> None:
        self.values[key] = value

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)

    async def pop(self, key: str, default: Any = None) -> Any:
        return self.values.pop(key, default)

    async def set_if_absent(self, key: str, value: Any) -> bool:
        if key in self.values:
            return False
        self.values[key] = value
        return True


class _Run:
    """One message to the agent, read as `reading`, resolved the way `ExtractionPlanner.plan` resolves it."""

    def __init__(self, config: KnowledgeExtractionAgentConfig, listing: list[KnowledgeDocumentSummary]) -> None:
        self.config = config
        self.listing = listing
        self.thread = _Thread()
        self.history: list[ChatMessage] = []

    async def ask(
        self, message: str, reading: ExtractionRequestAnswer, references: list[KnowledgeReference] | None = None
    ) -> tuple[ExtractRecordsEvent, list[str], AsyncMock]:
        self.history.append(ChatMessage(role=MessageRole.USER, content=message))
        event = UserMessageEvent(
            messages=list(self.history), user=fake_user(), locale="en", knowledge_references=references or []
        )
        ctx = ConversationContextualizedEvent(history=list(self.history), query=message)
        list_documents = AsyncMock(side_effect=self._listed)
        with (
            patch(f"{WHOLE}.ExtractionRequestReading.ask", AsyncMock(return_value=reading)),
            patch(f"{WHOLE}.KnowledgeDocumentReader.list_documents", list_documents),
            patch(
                "swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_scope.UserScopedRetrievers.namespaces_of",
                side_effect=lambda database: LIVE.get(database, []),
            ),
            patch(
                f"{SCOPE}.KnowledgeCollectionResolver.pair_of",
                side_effect=lambda ref: BucketNamespacePair(bucket_name=ref.database, namespace_name=ref.namespace),
            ),
            patch(f"{SCOPE}.KnowledgeCollectionLabel.of_reference", side_effect=lambda ref, _: ref.namespace),
        ):
            request = await KnowledgeExtractionAgent().discover_step(
                ctx,
                event,
                agent_config=self.config,
                displayer=_displayer(),
                t=T,
                thread=self.thread,
                run_context=_Thread(),
            )
            assert isinstance(request, ExtractRecordsEvent)
            selected = await KnowledgeDocumentSelector.resolve(
                request.collections,
                request.selection,
                sys.maxsize,
                self.config.knowledge_documents.path_glob or None,
                restricting_types=KnowledgeDocumentScope.types_of(self.config.knowledge_documents.document_types),
                strict_types=self.config.knowledge_documents.strict_types,
            )
        self.history.append(ChatMessage(role=MessageRole.ASSISTANT, content="| number | date | amount |"))
        return request, [document.id for document in selected.documents], list_documents

    async def _listed(self, collections: list[BucketNamespacePair], *_: Any) -> KnowledgeDocumentListing:
        wanted = {(pair.bucket_name, pair.namespace_name) for pair in collections}
        return KnowledgeDocumentListing.from_summaries(
            [
                document
                for document in self.listing
                if (document.collection.bucket_name, document.collection.namespace_name) in wanted
            ]
        )


class TestProfileWithoutTypes:
    """AC 3: with no types in the profile, each request chooses its types in the chat, and the profile is unchanged."""

    @pytest.mark.asyncio
    async def test_contracts_then_invoices_in_one_chat_each_read_their_type(self):
        config = _config()
        run = _Run(config, DOCUMENTS)

        _, contracts, _ = await run.ask("all contracts with Hooli", _reading([DocumentType.CONTRACT]))
        _, invoices, _ = await run.ask(
            "invoices from Hooli in 2025", _reading([DocumentType.INVOICE], ("2025-01-01", "2025-12-31"))
        )

        assert sorted(contracts) == [
            "finance/invoices/2025/hooli-contract-copy.pdf",
            "legal/contracts/hooli-framework.pdf",
            "legal/contracts/hooli-sla.pdf",
            "legal/contracts/scan-0042.pdf",
        ]
        assert sorted(invoices) == [
            "finance/invoices/2025/hooli-1.pdf",
            "finance/invoices/2025/hooli-credit.pdf",
            "legal/contracts/hooli-invoice-filed-here.pdf",
            "legal/contracts/scan-0042.pdf",
        ]
        assert config == _config()

    @pytest.mark.asyncio
    async def test_no_document_classified_as_invoice_is_read_for_contracts(self):
        _, contracts, _ = await _Run(_config(), DOCUMENTS).ask(
            "all contracts with Hooli", _reading([DocumentType.CONTRACT])
        )

        invoices = {document.id for document in DOCUMENTS if document.document_type == "invoice"}
        assert invoices.isdisjoint(contracts)


class TestReferencePicksACollection:
    """AC 6: in a profile with two collections, `#` picking one of them reads only that one."""

    @pytest.mark.asyncio
    async def test_a_reference_to_one_of_the_two_collections_reads_only_it(self):
        legal = KnowledgeReference(database="docs", namespace="legal")

        request, selected, list_documents = await _Run(_config(), DOCUMENTS).ask(
            "number, date and amount of every document", _reading(), [legal]
        )

        assert request.collections == [LEGAL]
        assert list_documents.await_args_list
        assert all(call.args[0] == [LEGAL] for call in list_documents.await_args_list)
        assert selected
        assert all(document_id.startswith("legal/") for document_id in selected)

    @pytest.mark.asyncio
    async def test_without_a_reference_both_collections_are_read(self):
        request, selected, _ = await _Run(_config(), DOCUMENTS).ask(
            "number, date and amount of every document", _reading()
        )

        assert sorted(request.collections, key=lambda pair: pair.namespace_name) == [FINANCE, LEGAL]
        assert len(selected) == len(DOCUMENTS)

    @pytest.mark.asyncio
    async def test_a_reference_outside_the_profile_cannot_add_its_collection(self):
        hr = KnowledgeReference(database="hr", namespace="policies")
        legal = KnowledgeReference(database="docs", namespace="legal")

        with patch.dict(LIVE, {"hr": ["policies"]}):
            request, _, _ = await _Run(_config(), DOCUMENTS).ask("every document", _reading(), [hr, legal])

        assert request.collections == [LEGAL]


class TestRepeatableSelection:
    """AC 8: without discovery, narrowed by a glob and a type, a request adding no condition selects the same
    documents on every run, whatever order the documents are listed in."""

    @pytest.mark.asyncio
    async def test_the_same_request_selects_the_same_documents_on_every_run(self):
        config = _config(path_glob="contracts/**", document_types=["contract"])
        shuffled = random.Random(573)
        runs = []
        for _ in range(5):
            listing = list(DOCUMENTS)
            shuffled.shuffle(listing)
            request, selected, _ = await _Run(config, listing).ask("party, start date and notice period", _reading())
            runs.append((request.selection, request.collections, selected))

        assert all(run == runs[0] for run in runs)
        assert sorted(runs[0][2]) == [
            "legal/contracts/hooli-framework.pdf",
            "legal/contracts/hooli-sla.pdf",
            "legal/contracts/scan-0042.pdf",
        ]
