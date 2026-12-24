from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.core.jira.jira_attachment import JiraAttachment
    from swiss_ai_hub.core.jira.jira_authentication_error import JiraAuthenticationError
    from swiss_ai_hub.core.jira.jira_client import JiraClient
    from swiss_ai_hub.core.jira.jira_configuration_error import JiraConfigurationError
    from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig, JiraDeployment
    from swiss_ai_hub.core.jira.jira_custom_field import JiraCustomField, JiraCustomFieldValue
    from swiss_ai_hub.core.jira.jira_custom_field_kind import JiraCustomFieldKind
    from swiss_ai_hub.core.jira.jira_error import JiraError
    from swiss_ai_hub.core.jira.jira_field_change import JiraFieldChange
    from swiss_ai_hub.core.jira.jira_history_entry import JiraHistoryEntry
    from swiss_ai_hub.core.jira.jira_html import JiraHtml
    from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
    from swiss_ai_hub.core.jira.jira_jql import JiraJql
    from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
    from swiss_ai_hub.core.jira.jira_person import JiraPerson
    from swiss_ai_hub.core.jira.jira_picture_error import JiraPictureError
    from swiss_ai_hub.core.jira.jira_project import JiraProject
    from swiss_ai_hub.core.jira.jira_project_not_found_error import JiraProjectNotFoundError
    from swiss_ai_hub.core.jira.jira_related_ticket import JiraRelatedTicket
    from swiss_ai_hub.core.jira.jira_request_error import JiraRequestError
    from swiss_ai_hub.core.jira.jira_search_session import JiraSearchSession
    from swiss_ai_hub.core.jira.jira_sprint import JiraSprint
    from swiss_ai_hub.core.jira.jira_status import JiraStatus
    from swiss_ai_hub.core.jira.jira_ticket import JiraTicket
    from swiss_ai_hub.core.jira.jira_ticket_comment import JiraTicketComment
    from swiss_ai_hub.core.jira.jira_ticket_details import JiraTicketDetails
    from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
    from swiss_ai_hub.core.jira.jira_ticket_overview import JiraTicketOverview
    from swiss_ai_hub.core.jira.jira_ticket_part import JiraTicketPart
    from swiss_ai_hub.core.jira.jira_ticket_search import JiraTicketSearch
    from swiss_ai_hub.core.jira.jira_timestamp import JiraTimestamp
    from swiss_ai_hub.core.jira.jira_too_many_tickets_error import JiraTooManyTicketsError
    from swiss_ai_hub.core.jira.jira_version import JiraVersion

__all__ = [
    "JiraAttachment",
    "JiraAuthenticationError",
    "JiraClient",
    "JiraConfigurationError",
    "JiraConnectionConfig",
    "JiraCustomField",
    "JiraCustomFieldKind",
    "JiraCustomFieldValue",
    "JiraDeployment",
    "JiraError",
    "JiraFieldChange",
    "JiraHistoryEntry",
    "JiraHtml",
    "JiraInvalidQueryError",
    "JiraJql",
    "JiraMalformedAnswerError",
    "JiraPerson",
    "JiraPictureError",
    "JiraProject",
    "JiraProjectNotFoundError",
    "JiraRelatedTicket",
    "JiraRequestError",
    "JiraSearchSession",
    "JiraSprint",
    "JiraStatus",
    "JiraTicket",
    "JiraTicketComment",
    "JiraTicketDetails",
    "JiraTicketField",
    "JiraTicketOverview",
    "JiraTicketPart",
    "JiraTicketSearch",
    "JiraTimestamp",
    "JiraTooManyTicketsError",
    "JiraVersion",
]

_CONNECTION_CONFIG_MODULE = "swiss_ai_hub.core.jira.jira_connection_config"
_CUSTOM_FIELD_MODULE = "swiss_ai_hub.core.jira.jira_custom_field"

_LAZY_IMPORTS = {
    "JiraAttachment": "swiss_ai_hub.core.jira.jira_attachment",
    "JiraAuthenticationError": "swiss_ai_hub.core.jira.jira_authentication_error",
    "JiraClient": "swiss_ai_hub.core.jira.jira_client",
    "JiraConfigurationError": "swiss_ai_hub.core.jira.jira_configuration_error",
    "JiraConnectionConfig": _CONNECTION_CONFIG_MODULE,
    "JiraCustomField": _CUSTOM_FIELD_MODULE,
    "JiraCustomFieldKind": "swiss_ai_hub.core.jira.jira_custom_field_kind",
    "JiraCustomFieldValue": _CUSTOM_FIELD_MODULE,
    "JiraDeployment": _CONNECTION_CONFIG_MODULE,
    "JiraError": "swiss_ai_hub.core.jira.jira_error",
    "JiraFieldChange": "swiss_ai_hub.core.jira.jira_field_change",
    "JiraHistoryEntry": "swiss_ai_hub.core.jira.jira_history_entry",
    "JiraHtml": "swiss_ai_hub.core.jira.jira_html",
    "JiraInvalidQueryError": "swiss_ai_hub.core.jira.jira_invalid_query_error",
    "JiraJql": "swiss_ai_hub.core.jira.jira_jql",
    "JiraMalformedAnswerError": "swiss_ai_hub.core.jira.jira_malformed_answer_error",
    "JiraPerson": "swiss_ai_hub.core.jira.jira_person",
    "JiraPictureError": "swiss_ai_hub.core.jira.jira_picture_error",
    "JiraProject": "swiss_ai_hub.core.jira.jira_project",
    "JiraProjectNotFoundError": "swiss_ai_hub.core.jira.jira_project_not_found_error",
    "JiraRelatedTicket": "swiss_ai_hub.core.jira.jira_related_ticket",
    "JiraRequestError": "swiss_ai_hub.core.jira.jira_request_error",
    "JiraSearchSession": "swiss_ai_hub.core.jira.jira_search_session",
    "JiraSprint": "swiss_ai_hub.core.jira.jira_sprint",
    "JiraStatus": "swiss_ai_hub.core.jira.jira_status",
    "JiraTicket": "swiss_ai_hub.core.jira.jira_ticket",
    "JiraTicketComment": "swiss_ai_hub.core.jira.jira_ticket_comment",
    "JiraTicketDetails": "swiss_ai_hub.core.jira.jira_ticket_details",
    "JiraTicketField": "swiss_ai_hub.core.jira.jira_ticket_field",
    "JiraTicketOverview": "swiss_ai_hub.core.jira.jira_ticket_overview",
    "JiraTicketPart": "swiss_ai_hub.core.jira.jira_ticket_part",
    "JiraTicketSearch": "swiss_ai_hub.core.jira.jira_ticket_search",
    "JiraTimestamp": "swiss_ai_hub.core.jira.jira_timestamp",
    "JiraTooManyTicketsError": "swiss_ai_hub.core.jira.jira_too_many_tickets_error",
    "JiraVersion": "swiss_ai_hub.core.jira.jira_version",
}


def __getattr__(name: str):
    if name in _LAZY_IMPORTS:
        from importlib import import_module

        value = getattr(import_module(_LAZY_IMPORTS[name]), name)
        globals()[name] = value
        return value
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
