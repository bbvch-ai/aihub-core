import re
from typing import ClassVar

from openai import APIStatusError


class ModelQuotaExhaustedError(APIStatusError):
    """The provider's token quota is used up, so no call succeeds until it is renewed.

    Not a ``RateLimitError`` on purpose: llama-index retries that one, and against a limit that a wait of seconds does
    not lift, each retry only keeps the user waiting.
    """

    STATUS_CODE: ClassVar[int] = 429

    # What Infomaniak and OpenAI name a used-up quota. A limit per minute has other names and stays retryable.
    PROVIDER_CODES: ClassVar[re.Pattern[str]] = re.compile(r"maximum_token_reached|insufficient_quota")

    @classmethod
    def matches(cls, status_code: int, body: str) -> bool:
        return status_code == cls.STATUS_CODE and cls.PROVIDER_CODES.search(body) is not None
