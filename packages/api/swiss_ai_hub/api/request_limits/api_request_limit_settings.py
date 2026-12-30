from typing import Annotated, ClassVar

from pydantic import Field
from swiss_ai_hub.core.settings import EnvironmentSettings


class ApiRequestLimitSettings(EnvironmentSettings):
    """Bounds on what one request may make the API hold in memory."""

    model_config = EnvironmentSettings.create_settings_config("API_REQUEST_")

    # A MB is 1048576 bytes, as the web shows sizes and as the sandbox mirror counts its cap.
    BYTES_PER_MB: ClassVar[int] = 1024 * 1024

    MAX_BODY_BYTES: Annotated[
        int,
        Field(
            description="Largest request body accepted, in bytes, except multipart uploads and the document parsing "
            "upload, which bound their own. It bounds base64 files sent inline too, which grow by a third when encoded."
        ),
    ] = 64 * 1024 * 1024
    MY_FILES_MAX_UPLOAD_MB: Annotated[
        int,
        Field(
            gt=0,
            description="Largest file one My Files upload may carry, in whole MB of 1,048,576 bytes (the unit the web "
            "shows). The web reads it from the API and refuses a larger file before sending it. The API holds the "
            "whole file in memory while it passes it on to the sandbox.",
        ),
    ] = 50

    @property
    def my_files_max_upload_bytes(self) -> int:
        return self.MY_FILES_MAX_UPLOAD_MB * ApiRequestLimitSettings.BYTES_PER_MB
