"""
title: AI-Hub Language
description: Tells the AI-Hub API which language a plain model chat is in, because OpenWebUI's own connection does not.
required_open_webui_version: 0.6.0
"""

from typing import Annotated, Any

from open_webui.models.models import Models
from pydantic import BaseModel

USER_LANGUAGE_VARIABLE = "{{USER_LANGUAGE}}"
AIHUB_PIPELINE_PREFIX = "aihub-pipeline."

# Must stay in sync with ``AIHUB_MANAGED_META_KEY`` in the OpenWebUI provisioner, which marks the models our API serves.
AIHUB_MANAGED_META_KEY = "aihub_managed"


class Filter:
    """Adds the user's language to the body of requests to models our API serves.

    A plain model reaches the API through OpenWebUI's OpenAI connection, which forwards no language header and offers
    none as a placeholder for custom ones. The field goes to our own models only: a connection an admin adds to another
    provider may refuse a request with a field it does not know. Agents are left out because their pipe sends the header.
    """

    class Valves(BaseModel):
        pass

    def __init__(self) -> None:
        self.valves = self.Valves()

    @staticmethod
    async def _is_served_by_aihub(model_id: Annotated[str, "Model id from the request"]) -> bool:
        """Workspace models wrap another id, and only the wrapped one carries the provisioner's marker."""
        model = await Models.get_model_by_id(model_id)
        if model and model.base_model_id:
            model_id = model.base_model_id
            model = await Models.get_model_by_id(model_id)
        if not model or not model.meta or model_id.startswith(AIHUB_PIPELINE_PREFIX):
            return False
        return bool(model.meta.model_dump().get(AIHUB_MANAGED_META_KEY))

    async def inlet(
        self,
        body: Annotated[dict[str, Any], "Request body"],
        __metadata__: Annotated[dict[str, Any] | None, "Request metadata, holding the prompt variables"] = None,
        __request__: Annotated[Any, "FastAPI request, for the browser's languages"] = None,
    ) -> dict[str, Any]:
        chosen_language = ((__metadata__ or {}).get("variables") or {}).get(USER_LANGUAGE_VARIABLE)
        browser_language = __request__.headers.get("Accept-Language") if __request__ else None
        languages = ", ".join(language for language in (chosen_language, browser_language) if language)
        if languages and await self._is_served_by_aihub(str(body.get("model") or "")):
            body["locale"] = languages
        return body
