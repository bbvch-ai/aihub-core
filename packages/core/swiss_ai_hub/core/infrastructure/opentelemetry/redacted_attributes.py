from typing import Annotated

from opentelemetry.attributes import BoundedAttributes
from opentelemetry.util.types import Attributes

from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor


class RedactedAttributes:
    @staticmethod
    def of(
        attributes: Attributes, dropped: Annotated[int, "How many the SDK already dropped"], redactor: TelemetryRedactor
    ) -> BoundedAttributes:
        redacted = BoundedAttributes(attributes=redactor.redact_fields(attributes or {}), extended_attributes=True)
        redacted.dropped = dropped
        return redacted
