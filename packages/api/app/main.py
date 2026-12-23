# ruff: noqa: E402
from swiss_ai_hub.core.infrastructure import AihubInstrumentor

AihubInstrumentor().instrument()

from swiss_ai_hub.core.auth import TokenAndOauth2Handler
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.infrastructure import enable_logging

from swiss_ai_hub.api.routes import (
    AccessController,
    AgentController,
    ApiHealthController,
    AuthProviderController,
    BrandingController,
    DatasetController,
    EventController,
    FileController,
    I18nController,
    IncidentController,
    KnowledgeController,
    ModelController,
    MyAccountController,
    MyTenantController,
    NotificationController,
    OpenaiController,
    OrganizationMemoryController,
    ParsingController,
    ProcessController,
    RoleController,
    ScheduleController,
    SuiteController,
    ThreadController,
    TokenController,
    TranslationController,
    UserController,
    UserKnowledgeController,
    UserMemoryController,
    WebhookController,
)
from swiss_ai_hub.api.runners import ApiRunner

enable_logging()


runner = ApiRunner()
auth = TokenAndOauth2Handler.from_auth_settings()


runner.mount(
    ApiHealthController(auth=auth).get_health().get_ready(),
    AuthProviderController(auth=auth).get_auth_providers().get_auth_provider().get_tenant_auth_provider(),
    BrandingController(auth=auth)
    .get_default_branding()
    .get_keycloak_stylesheet()
    .get_tenant_branding()
    .get_branding_image(),
    SuiteController(auth=auth).get_suite(),
    MyTenantController(auth=auth).get_my_tenants().get_my_active_tenant().set_my_active_tenant(),
    MyAccountController(auth=auth)
    .get_my_account()
    .get_my_identity()
    .resolve_my_access_levels()
    .get_my_dashboard()
    .update_my_dashboard()
    .update_my_locale(),
    UserController(auth=auth).get_user().get_users().assign_role().revoke_role(),
    I18nController(auth=auth).get_my_locale(),
    EventController(auth=auth)
    .ws()
    .get_agent_events_in_thread()
    .resolve_thread_for_display()
    .get_agent_event_timeseries()
    .get_llm_spend_by_user()
    .get_llm_spend_by_tenant(),
    ModelController(auth=auth).get_litellm_models().get_litellm_models_by_mode().get_litellm_model(),
    ThreadController(auth=auth)
    .get_user_threads()
    .create_thread()
    .get_thread()
    .add_agent_to_thread()
    .remove_agent_from_thread()
    .add_user_to_thread()
    .remove_user_from_thread()
    .get_open_chat_hitl()
    .get_extracted_table_download_url(),
    AgentController(auth=auth)
    .get_agent_classes()
    .get_agent_class()
    .get_agent_class_instances()
    .create_agent_instance()
    .get_agent_instance()
    .update_agent_instance()
    .delete_agent_instance()
    .get_agent_instance_threads()
    .get_all_agent_instances()
    .initiate_file_upload()
    .validate_file_upload()
    .get_image(),
    ProcessController(auth=auth)
    .get_process_classes()
    .get_process_class()
    .get_process_class_instances()
    .create_process_instance()
    .get_process_instance()
    .update_process_instance()
    .delete_process_instance()
    .get_all_process_instances()
    .get_process_walkthroughs()
    .get_process_start_forms()
    .get_process_open_forms()
    .send_process_start_form()
    .send_process_open_form(),
    TokenController(auth=auth).create_token().list_tokens().revoke_token(),
    RoleController(auth=auth).get_role().get_roles().create_role().update_role().delete_role(),
    ScheduleController(auth=auth)
    .get_schedule_capabilities()
    .get_schedules()
    .get_schedule_targets()
    .preview_schedule()
    .get_schedule()
    .create_schedule()
    .update_schedule()
    .pause_schedule()
    .resume_schedule()
    .delete_schedule(),
    AccessController(auth=auth)
    .get_access_capabilities()
    .get_access_presets()
    .get_default_tenant_rules()
    .get_tenant_access_matrix(),
    OpenaiController(auth=auth)
    .with_openwebui_mods()
    .get_models()
    .get_model_with_assistants()
    .get_embeddings()
    .chat_completion_with_assistants()
    .generate_image()
    .stt()
    .tts(),
    DatasetController(auth=auth).create_dataset().get_datasets().get_dataset().update_dataset(),
    KnowledgeController(
        auth=auth,
        translation_llm_config=LLMConfig.deterministic("text-generation/gemma-4-31B-it"),
    )
    .get_ingestors()
    .get_source_pipelines()
    .create_database()
    .update_database_source()
    .request_classification()
    .create_namespace()
    .update_namespace()
    .get_databases()
    .count_document_types()
    .resolve_openwebui_references()
    .get_documents_for_namespace()
    .get_document_by_id()
    .get_nodes_for_document()
    .get_summary_nodes_for_document()
    .initiate_document_upload()
    .validate_document_upload()
    .get_supported_file_types()
    .get_document_url()
    .delete_document()
    .batch_delete_documents()
    .delete_namespace()
    .delete_database(),
    FileController(auth=auth).get_file_url().get_figure().get_anonymous_file_url().get_anonymous_file_redirect(),
    NotificationController(auth=auth).get_notifications().update_notifications().update_notification(),
    IncidentController(auth=auth).get_incident_availability().get_incident_form().create_incident(),
    UserKnowledgeController(auth=auth)
    .list_user_files()
    .get_user_file_content()
    .preview_user_file()
    .upload_user_file()
    .create_user_folder()
    .move_user_file()
    .delete_user_file(),
    UserMemoryController(auth=auth)
    .get_user_memories()
    .search_user_memories()
    .delete_user_memory()
    .delete_all_user_memories()
    .update_user_memory(),
    OrganizationMemoryController(auth=auth)
    .get_organization_memories()
    .search_organization_memories()
    .delete_organization_memory()
    .delete_all_organization_memories()
    .update_organization_memory(),
    ParsingController(auth=auth).parse_document(),
    TranslationController(auth=auth).translate(),
    WebhookController(auth=auth).openwebui(),
)

app = runner.create_app()
