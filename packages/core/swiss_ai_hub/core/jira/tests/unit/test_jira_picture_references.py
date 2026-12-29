import pytest

from swiss_ai_hub.core.jira.jira_picture_references import JiraPictureReferences

_CLOUD = "https://acme.atlassian.net"
_DATA_CENTER = "https://jira.acme.ch/jira"


class TestAttachmentId:
    @pytest.mark.parametrize(
        ("site", "source"),
        [
            (_CLOUD, "/rest/api/3/attachment/content/10001"),
            (_CLOUD, f"{_CLOUD}/rest/api/3/attachment/thumbnail/10001?size=small"),
            (_DATA_CENTER, "/jira/secure/attachment/10001/login.png"),
            (_DATA_CENTER, f"{_DATA_CENTER}/secure/thumbnail/10001/_thumb_10001.png"),
        ],
    )
    def test_an_attached_picture_is_known_by_its_address(self, site: str, source: str):
        assert JiraPictureReferences.attachment_id(source, site) == "10001"

    @pytest.mark.parametrize(
        "source",
        [
            None,
            "/images/icons/emoticons/smile.png",
            "/rest/api/2/universal_avatar/view/type/issuetype/avatar/10300",
            "https://example.com/rest/api/3/attachment/content/10001",
            "https://acme.atlassian.net.example.com/rest/api/3/attachment/content/10001",
            "/plugins/x/rest/api/3/attachment/content/10001",
            "/secure/attachment/10001x/a.png",
        ],
    )
    def test_icons_and_other_sites_are_none(self, source: str | None):
        assert JiraPictureReferences.attachment_id(source, _CLOUD) is None

    def test_another_application_on_the_same_host_is_none(self):
        assert JiraPictureReferences.attachment_id("/secure/attachment/10001/a.png", _DATA_CENTER) is None


class TestShownIn:
    def test_each_picture_is_listed_once_in_the_order_shown(self):
        html = "".join(f'<img src="/rest/api/3/attachment/content/{number}">' for number in (12, 7, 12))

        assert JiraPictureReferences.shown_in(html, _CLOUD) == ["12", "7"]
        assert JiraPictureReferences.shown_in(None, _CLOUD) == []
