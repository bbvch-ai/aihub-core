from typing import Annotated

from swiss_ai_hub.pipeline.types.ingestion_attempt import IngestionAttempt
from swiss_ai_hub.pipeline.types.ingestion_retry_action import IngestionRetryAction
from swiss_ai_hub.pipeline.types.ingestion_retry_decision import IngestionRetryDecision


class IngestionRetryDecider:
    """Decides, from the run history alone of a partition whose chain did not finish (an asset failed, was canceled or
    was never requested), whether to retry it now, later, or not at all.

    A failure starts with the latest run the retry sensor did not request: the automation run a new or changed file
    triggered, or a run launched by hand. Every retry since then belongs to that failure, and its budget is counted
    per pipeline version, so a release that fixes the cause retries every document the bug left failed.
    """

    @staticmethod
    def decide(
        history: Annotated[list[IngestionAttempt], "Runs of the partition, newest first"],
        pipeline_version: str,
        max_retries: int,
        backoff_seconds: float,
        now: float,
    ) -> IngestionRetryDecision | None:
        """None while a run of the partition is still going, when it has no run at all, or when its newest run
        succeeded within the backoff: that run materialized an upstream asset, and automation carries the chain on from
        there. A run Dagster canceled because its backfill failed counts as a failed attempt; a run someone canceled is
        given up at once, as they stopped it on purpose. Once the backoff has passed after a success, automation has
        dropped the rest of the chain (its backfill failed while the code location was down), and it is retried. That
        success belongs to the failure's runs, so if it was itself a retry it counts against the budget."""
        if not history or not all(attempt.is_finished for attempt in history):
            return None
        if history[0].canceled_on_purpose:
            return IngestionRetryDecider._decision(IngestionRetryAction.GIVE_UP, history, retries_of_this_version=0)
        if history[0].succeeded and not IngestionRetryDecider._stalled(history[0], backoff_seconds, now):
            return None

        failure = IngestionRetryDecider._runs_of_latest_failure(history)
        retries_of_this_version = sum(
            attempt.is_retry and attempt.pipeline_version == pipeline_version for attempt in failure
        )
        latest = history[0]

        if retries_of_this_version >= max_retries:
            action = IngestionRetryAction.GIVE_UP
        elif latest.end_time is not None and now < latest.end_time + backoff_seconds:
            action = IngestionRetryAction.WAIT
        else:
            action = IngestionRetryAction.RETRY
        return IngestionRetryDecider._decision(action, history, retries_of_this_version)

    @staticmethod
    def _decision(
        action: IngestionRetryAction, history: list[IngestionAttempt], retries_of_this_version: int
    ) -> IngestionRetryDecision:
        failure = IngestionRetryDecider._runs_of_latest_failure(history)
        latest = history[0]
        return IngestionRetryDecision(
            action=action,
            origin_run_id=failure[-1].run_id,
            failed_attempts=len(failure),
            retry_number=retries_of_this_version + 1 if action is IngestionRetryAction.RETRY else 0,
            attempt_started_at=latest.start_time,
            failed_at=latest.end_time,
        )

    @staticmethod
    def _stalled(succeeded: IngestionAttempt, backoff_seconds: float, now: float) -> bool:
        """Whether automation had the backoff to request the next asset after this success, and did not."""
        return succeeded.end_time is not None and now >= succeeded.end_time + backoff_seconds

    @staticmethod
    def _runs_of_latest_failure(history: list[IngestionAttempt]) -> list[IngestionAttempt]:
        """The runs from the newest back to the latest one not requested by the retry sensor, both included.

        Only the window the caller fetched is seen; if every run in it is a retry, the oldest one stands in for the
        origin, which keeps the run key stable while that window does not move.
        """
        for index, attempt in enumerate(history):
            if not attempt.is_retry:
                return history[: index + 1]
        return history
