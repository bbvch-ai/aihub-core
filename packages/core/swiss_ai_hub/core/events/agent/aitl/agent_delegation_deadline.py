from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, Field


class AgentDelegationDeadline(BaseModel):
    """
    The caller's deadline on a delegated run that may push it back while it makes progress.

    Carried to the delegated run because only that run knows it is progressing. The timeout event travels as data, since
    its class may be the caller's own and unknown to the delegate.
    """

    subject: Annotated[str, Field(description="Schedule subject of the deadline; a new message on it replaces it.")]
    target_subject: Annotated[str, Field(description="Control subject of the caller the timeout is delivered to.")]
    timeout_event: Annotated[dict[str, Any], Field(description="The serialized timeout event of the request.")]
    timeout_seconds: Annotated[float, Field(gt=0, description="How long the run may go without progress.")]
    max_timeout_seconds: Annotated[float, Field(gt=0, description="How long the caller waits in total.")]
    latest_at: Annotated[datetime, Field(description="When the wait ends whatever the progress.")]
