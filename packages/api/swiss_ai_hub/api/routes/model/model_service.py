import logging
from typing import Annotated

import httpx
from fastapi import HTTPException
from openai import APIStatusError
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.infrastructure import LiteLLMProxySettings, LiteLLMService, ModelRequirements, trace_fn

from swiss_ai_hub.api.routes.model.dto.model_dto import ModelDTO, ModelTypeGroupDTO

logger = logging.getLogger(__name__)


class ModelService:
    """
    Provides functionality to retrieve model information.
    """

    @staticmethod
    @trace_fn
    async def get_model_list(user: UserIdentity) -> list[ModelDTO]:
        response = await LiteLLMProxySettings().httpx_aclient.get(
            url="v1/model/info", headers=await LiteLLMService.authorization_header_for_user(user)
        )
        access_checker = AccessChecker.from_user(user)
        models: list[ModelDTO] = []
        for model in ModelService._models_in(response):
            capability, _, name = model.model_name.partition("/")
            if not access_checker.has_access_to_model(capability, name):
                logger.warning(f"User '{user.id}' does not have access to model '{model.model_name}'.")
                continue
            models.append(model)
        return models

    @staticmethod
    @trace_fn
    async def get_catalog() -> list[ModelDTO]:
        """Every model LiteLLM lists, whoever may use it, read with the master key.

        For work the platform does on no user's behalf, such as checking that a default assistant's models are
        served before creating it. Listed means LiteLLM knows the model, not that its provider answers.
        """
        response = await LiteLLMProxySettings().httpx_aclient.get(url="v1/model/info")
        return ModelService._models_in(response)

    @staticmethod
    def _models_in(response: httpx.Response) -> list[ModelDTO]:
        """The listed models with their costs in microunits; a model whose name lacks a capability prefix is left
        out, since no access rule can name it."""
        ModelService._raise_for_gateway_error(response)
        models: list[ModelDTO] = []
        for model_data in response.json()["data"]:
            model = ModelDTO.model_validate(model_data)
            if not model.model_name.partition("/")[2]:
                logger.warning(f"Model name '{model.model_name}' does not contain a capability prefix.")
                continue
            models.append(model.model_copy(update={"model_info": model.convert_costs_to_microunits()}))
        return models

    @staticmethod
    def _raise_for_gateway_error(response: httpx.Response) -> None:
        """
        The listing is a raw LiteLLM call rather than an OpenAI SDK one, so its failures are raised as the SDK's
        own status error: `ModelGatewayErrorHandler` then maps, logs and reports them as it does every model call,
        passing a budget or rate-limit rejection through and turning this deployment's own faults into 502.
        """
        if not response.is_error:
            return

        has_json_body = bool(response.content) and response.headers.get("content-type", "").startswith(
            "application/json"
        )
        body = response.json() if has_json_body else None
        raise APIStatusError(f"Error code: {response.status_code} - {response.text}", response=response, body=body)

    @staticmethod
    @trace_fn
    async def get_model_by_name(user: UserIdentity, model_name: str) -> ModelDTO:
        models = await ModelService.get_model_list(user)

        for model in models:
            if model.model_name == model_name:
                return model

        raise HTTPException(status_code=404, detail=f"Model '{model_name}' not found")

    @staticmethod
    @trace_fn
    async def get_grouped_model_list(user: UserIdentity) -> list[ModelTypeGroupDTO]:
        models = await ModelService.get_model_list(user)

        grouped: dict[str, list[ModelDTO]] = {}

        for model in models:
            model_type = model.model_info.mode or "other"
            if model_type not in grouped:
                grouped[model_type] = []
            grouped[model_type].append(model)

        result = [
            ModelTypeGroupDTO(name=model_type, models=models_in_group)
            for model_type, models_in_group in grouped.items()
        ]

        return sorted(result, key=lambda x: x.name)

    @staticmethod
    @trace_fn
    async def get_models_by_mode(
        user: UserIdentity,
        mode: str,
        requirements: Annotated[ModelRequirements | None, "What a listed model must offer"] = None,
        include_special_purpose: Annotated[bool, "Also list models built for one job, such as OCR"] = False,
    ) -> list[ModelDTO]:
        """Lists the models a picker of this mode may offer, sorted by the name it shows."""
        requirements = requirements or ModelRequirements()
        models = await ModelService.get_model_list(user)
        selectable = [
            model
            for model in models
            if model.model_info.mode == mode
            and (include_special_purpose or model.is_general_purpose)
            and requirements.admits(model.model_info.model_dump())
        ]
        return sorted(selectable, key=lambda model: model.display_name.casefold())
