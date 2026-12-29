import pytest

from swiss_ai_hub.core.displayers.stream.ticket_link_corrector import TicketLinkCorrector

_SITE = "https://jira.acme.ch/jira"
_MADE_UP = "https://jira.example.com/browse"


def _in_every_piece_size(text: str, *seen: str) -> str:
    """The text comes out the same however the chunks are cut."""
    results = set()
    for size in (1, 2, 3, 7, len(text) or 1):
        corrector = TicketLinkCorrector(_SITE, seen)
        shown = [corrector.feed(text[start : start + size]) for start in range(0, len(text), size)]
        results.add("".join([*shown, corrector.finish()]))
    [result] = results
    return result


class TestMadeUpAddress:
    @pytest.mark.parametrize(
        "around",
        [
            "{}",
            "See {} for more.",
            "[ENG-7]({}) is done",
            "[{}]({})",
            "<{}>",
            '{{"answer": "Look at {}", "links": ["{}"]}}',
            '{{"answer": "First {}\\nthen"}}',
            "Is it {}?",
            "It is {}.",
            "**{}**, then *{}*",
            "`{}`",
            "| {} | Done |",
            "siehe {}。",
            "<think>{}</think>x",
        ],
    )
    def test_it_gets_the_site_of_this_jira(self, around: str):
        written, right = f"{_MADE_UP}/ENG-7", f"{_SITE}/browse/ENG-7"

        assert _in_every_piece_size(around.format(written, written)) == around.format(right, right)

    @pytest.mark.parametrize("address", ["http://jira/browse/A_B2-10", "https://x.test/a/b/browse/A_B2-10"])
    def test_scheme_port_and_path_do_not_matter(self, address: str):
        assert _in_every_piece_size(address) == f"{_SITE}/browse/A_B2-10"

    def test_several_in_one_text(self):
        text = "\n".join(f"- [ENG-{number}]({_MADE_UP}/ENG-{number})" for number in range(1, 5))

        assert _in_every_piece_size(text) == text.replace(_MADE_UP, f"{_SITE}/browse")

    @pytest.mark.parametrize("separator", [",", ";", ""])
    def test_each_of_two_that_are_joined_without_a_space(self, separator: str):
        right = [f"{_SITE}/browse/ENG-{number}" for number in range(1, 4)]
        written = [right[0], f"{_MADE_UP}/ENG-2", right[2]]

        assert _in_every_piece_size(separator.join(written), *right) == separator.join(right)

    def test_one_inside_another_address_leaves_the_part_before_it(self):
        before = "https://a.test/login?next="

        assert _in_every_piece_size(f"{before}{_MADE_UP}/ENG-9") == f"{before}{_SITE}/browse/ENG-9"

    def test_one_whose_beginning_was_seen_with_a_longer_number_only(self):
        assert _in_every_piece_size(f"{_MADE_UP}/ENG-1", f"See {_MADE_UP}/ENG-12") == f"{_SITE}/browse/ENG-1"


class TestUnchanged:
    @pytest.mark.parametrize(
        "seen",
        ["See https://other.test/browse/ABC-1.", "[x](https://other.test/browse/ABC-1?focusedCommentId=5)"],
    )
    def test_an_address_the_model_saw(self, seen: str):
        text = "It is a copy of [ABC-1](https://other.test/browse/ABC-1)."

        assert _in_every_piece_size(text, "Hi", seen) == text

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "Oh, the fish with http or https: hhttp",
            "https://example.com/docs/page",
            "https://example.com/browse",
            "https://example.com/browse/ENG",
            "https://example.com/browse/ENG-7/comments",
            "https://example.com/browse/ENG-7?focusedCommentId=5",
            f"{_SITE}/browse/ENG-7",
            "ENG-7 and /browse/ENG-7",
            f"{_SITE}/browse/ENG-1,{_SITE}/browse/ENG-2",
            f"{_SITE}/browse/ENG-1;{_SITE}/browse/ENG-2",
            f"{_SITE}/browse/ENG-1&{_SITE}/browse/ENG-2",
            f"https://a.test/login?next={_SITE}/browse/ENG-9",
            "https://",
        ],
    )
    def test_everything_else(self, text: str):
        assert _in_every_piece_size(text) == text


class TestHoldingBack:
    def test_only_the_start_of_an_address_waits(self):
        corrector = TicketLinkCorrector(_SITE, [])

        shown = [
            corrector.feed(chunk)
            for chunk in ("With", " the ht", "ml. See ht", "tps://x.test/browse/EN", "G-7", ") ok")
        ]

        assert shown == ["Wit", "h the ", "html. See ", "", "", f"{_SITE}/browse/ENG-7) ok"]
        assert corrector.finish() == ""
