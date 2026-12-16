from typing import Annotated, Self

from dagster import DagsterRunStatus, RunRecord
from pydantic import BaseModel, Field

INGESTION_RETRY_TAG = "aihub/ingestion_retry"
PIPELINE_VERSION_TAG = "aihub/pipeline_version"


class IngestionAttempt(BaseModel):
    """One run that materialized (or tried to materialize) an asset of a document's partition."""

    run_id: str
    is_retry: Annotated[bool, Field(description="Requested by the retry sensor rather than by automation or by hand.")]
    pipeline_version: Annotated[str | None, Field(description="Pipeline version a retry ran with.")] = None
    is_finished: bool
    succeeded: Annotated[
        bool,
        Field(
            description="Finished without failing; a partition's run can succeed while another of its assets failed."
        ),
    ] = False
    start_time: Annotated[
        float | None,
        Field(description="Unix time the run started; its end time for a run that failed before starting."),
    ] = None
    end_time: Annotated[float | None, Field(description="Unix time the run ended; None while it has not.")] = None
    canceled_on_purpose: Annotated[
        bool,
        Field(description="Canceled by someone, rather than by Dagster after the backfill it belonged to failed."),
    ] = False

    @classmethod
    def from_run_record(
        cls, record: RunRecord, backfill_failed: Annotated[bool, "Whether the run's backfill, if any, failed"]
    ) -> Self:
        tags = record.dagster_run.tags
        return cls(
            run_id=record.dagster_run.run_id,
            is_retry=INGESTION_RETRY_TAG in tags,
            pipeline_version=tags.get(PIPELINE_VERSION_TAG),
            is_finished=record.dagster_run.is_finished,
            succeeded=record.dagster_run.status == DagsterRunStatus.SUCCESS,
            start_time=record.start_time or record.end_time,
            end_time=record.end_time,
            canceled_on_purpose=record.dagster_run.status == DagsterRunStatus.CANCELED and not backfill_failed,
        )
