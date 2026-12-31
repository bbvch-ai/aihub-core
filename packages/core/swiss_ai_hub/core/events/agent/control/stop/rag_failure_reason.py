from enum import StrEnum


class RAGFailureReason(StrEnum):
    """Why a RAG run failed to produce a useful answer. Refusals because of the input or a live source's answer live
    on `RefusalStopEvent`."""

    CONTEXT_INSUFFICIENT = "context_insufficient"
    EXPERT_DECLINED = "expert_declined"
    EXPERT_ERRORED = "expert_errored"
    FEW_SHOT_REJECTED = "few_shot_rejected"
    NO_ACCESSIBLE_KNOWLEDGE = "no_accessible_knowledge"
