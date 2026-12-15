import secrets
from datetime import UTC, datetime
from typing import Self

from mongoengine import BinaryField, DateTimeField, Document, StringField

from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn


class BrandingImageEntity(Document):
    """A logo or favicon a tenant uploaded, served to browsers by its id.

    The id is random, not a hash of the bytes: with a content hash, anyone holding a customer's public logo
    could ask the instance whether that customer is a tenant. A replaced image gets a new id, so the content
    behind an id never changes and browsers may cache it for good.
    """

    meta = {"collection": "branding_images", "indexes": ["tenant_id"]}

    id = StringField(primary_key=True)
    tenant_id = StringField(required=True)
    content_type = StringField(required=True)
    data = BinaryField(required=True)
    created_at = DateTimeField(default=lambda: datetime.now(UTC))

    @classmethod
    @trace_fn
    def store(cls, tenant_id: str, data: bytes, content_type: str) -> Self:
        image = cls(id=secrets.token_urlsafe(24), tenant_id=tenant_id, content_type=content_type, data=data)
        image.save(force_insert=True)
        return image

    @classmethod
    @trace_fn
    def get_by_id(cls, image_id: str) -> Self | None:
        return cls.objects(id=image_id).first()

    @classmethod
    @trace_fn
    def delete_by_id(cls, image_id: str) -> None:
        cls.objects(id=image_id).delete()

    @classmethod
    @trace_fn
    def delete_for_tenant(cls, tenant_id: str) -> None:
        cls.objects(tenant_id=tenant_id).delete()

    @staticmethod
    def detect_content_type(data: bytes) -> str | None:
        """Reads the format from the file's first bytes, since the content type an uploader declares proves nothing."""
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        if data.startswith(b"\x00\x00\x01\x00"):
            return "image/x-icon"
        return None
