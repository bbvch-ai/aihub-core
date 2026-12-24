import re
from typing import Annotated
from urllib.parse import urljoin

from bs4 import BeautifulSoup

_ATTACHMENT_PATHS = re.compile(
    r"^(?:rest/api/\d+/attachment/(?:content|thumbnail)|secure/(?:attachment|thumbnail))/(\d+)(?:[/?]|$)"
)


class JiraPictureReferences:
    """Which attachments the HTML Jira renders shows as pictures.

    Most images there are icons and emoji, so an image counts by its address alone: Cloud shows an attachment at
    ``/rest/api/3/attachment/content/{id}``, Data Center at ``/secure/attachment/{id}/{name}``, or as a thumbnail.
    """

    @staticmethod
    def attachment_id(
        source: Annotated[str | None, "The src of an image"], site: Annotated[str, "Jira's own address"]
    ) -> str | None:
        """None for an icon and for a picture on any other site, whose address may imitate an attachment's."""
        address = urljoin(f"{site}/", source or "")
        if not address.startswith(f"{site}/"):
            return None
        found = _ATTACHMENT_PATHS.match(address.removeprefix(f"{site}/"))
        return found.group(1) if found else None

    @classmethod
    def shown_in(
        cls, html: Annotated[str | None, "Rendered HTML"], site: Annotated[str, "Jira's own address"]
    ) -> list[str]:
        """The attachment ids in the order shown, each once."""
        images = BeautifulSoup(html or "", "html.parser").find_all("img")
        found = [cls.attachment_id(image.get("src"), site) for image in images]
        return list(dict.fromkeys(attachment for attachment in found if attachment))
