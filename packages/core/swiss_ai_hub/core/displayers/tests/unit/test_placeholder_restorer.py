import pytest

from swiss_ai_hub.core.displayers.stream.placeholder_restorer import PlaceholderRestorer

_TEXTS = {"[JQL-1]": "status = Done", "[JQL-2]": "type = Bug", "JQL-1": "status = Done"}


def _restored(text: str, pieces: int, texts: dict[str, str] = _TEXTS) -> str:
    restorer = PlaceholderRestorer(texts)
    shown = [restorer.feed(text[start : start + pieces]) for start in range(0, len(text), pieces)]
    return "".join([*shown, restorer.finish()])


@pytest.mark.parametrize("pieces", [1, 2, 3, 100])
class TestRestored:
    @pytest.mark.parametrize(
        ("text", "restored"),
        [
            ("[JQL-1]", "status = Done"),
            ("By [JQL-1], then [JQL-2].", "By status = Done, then type = Bug."),
            ("By JQL-1", "By status = Done"),
            ("[[JQL-1]]", "[status = Done]"),
            ("[JQL-1][JQL-1]", "status = Donestatus = Done"),
            ("[JQL-[JQL-1]", "[JQL-status = Done"),
        ],
    )
    def test_a_placeholder_becomes_its_text(self, pieces: int, text: str, restored: str):
        assert _restored(text, pieces) == restored

    @pytest.mark.parametrize(
        "text", ["JQL-10", "MYJQL-1", "https://jira.test/browse/JQL-1", "[JQL-3]", "[JQL", "", "a [ b"]
    )
    def test_anything_else_stays(self, pieces: int, text: str):
        assert _restored(text, pieces) == text

    def test_a_text_put_back_is_not_searched_again(self, pieces: int):
        assert _restored("[A] [B]", pieces, {"[A]": "[B]", "[B]": "b"}) == "[B] b"


class TestStreaming:
    def test_only_what_may_become_a_placeholder_waits(self):
        restorer = PlaceholderRestorer({"[JQL-1]": "status = Done"})

        assert [restorer.feed(chunk) for chunk in ("Found [", "x] by [JQL", "-1", "] now")] == [
            "Found ",
            "[x] by ",
            "",
            "status = Done now",
        ]
        assert restorer.finish() == ""
