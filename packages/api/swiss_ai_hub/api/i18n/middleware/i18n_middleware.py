import logging
import re

from starlette.datastructures import Headers, QueryParams
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from swiss_ai_hub.core.i18n import LocaleHandler

logger = logging.getLogger(__name__)


class I18nMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint):
        locale = self.extract_locale(request.headers, request.path_params, request.query_params)

        logger.debug(f"Setting user locale: {locale}")
        request.state.locale = locale

        return await call_next(request)

    @staticmethod
    def extract_locale(headers: Headers, path_params: dict[str, str], query_params: QueryParams) -> str:
        return I18nMiddleware.get_preferred_locale(
            headers.get("lang")
            or headers.get("locale")
            or headers.get("Accept-Language")
            or path_params.get("locale")
            or query_params.get("locale")
            or LocaleHandler.DEFAULT_LOCALE
        )

    @staticmethod
    def get_preferred_locale(accept_language: str) -> str:
        pattern = re.compile(r"^([a-z]{2})", re.IGNORECASE)
        languages = accept_language.split(",")
        for language in languages:
            match = pattern.match(language.strip())
            if match and match.group(1).lower() in LocaleHandler.LOCALE_WHITE_LIST:
                return match.group(1).lower()
        return LocaleHandler.DEFAULT_LOCALE
