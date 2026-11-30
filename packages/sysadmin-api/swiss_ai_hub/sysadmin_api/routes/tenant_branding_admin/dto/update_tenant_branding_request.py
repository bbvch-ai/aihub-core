from swiss_ai_hub.core.persistence import TenantBrandingValues


class UpdateTenantBrandingRequest(TenantBrandingValues):
    """Changes a tenant's title, colours or font. Omit a field to keep it; send null to return it to the default."""
