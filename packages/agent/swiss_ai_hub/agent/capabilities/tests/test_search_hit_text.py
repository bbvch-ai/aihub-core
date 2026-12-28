"""How the hits of one search share the room the model has for them."""

import pytest

from swiss_ai_hub.agent.capabilities.web_search.search_hit_text import SearchHitText


def _text(text: str, best_first: str | None = None) -> SearchHitText:
    return SearchHitText(text=text, best_first=best_first or text, cut_marker="[cut]")


def test_hits_that_fit_are_left_whole():
    texts = [_text("One."), _text("Two.")]

    assert SearchHitText.sharing(texts, 8, len) == texts


def test_what_a_short_hit_leaves_goes_to_the_longer_ones():
    long, short = SearchHitText.sharing([_text("word " * 100), _text("Short.")], 100, len)

    assert (short.text, short.marker) == ("Short.", "")
    assert 85 <= len(long.text) <= 94
    assert long.marker == "[cut]"


def test_the_last_hit_keeps_as_much_as_the_first():
    first, *_, last = SearchHitText.sharing([_text("word " * 100)] * 5, 200, len)

    assert first.text == last.text != ""


@pytest.mark.parametrize("room", [15, 25, 29, 40])
def test_a_text_is_cut_at_a_word_and_never_beyond_its_room(room: int):
    words = "The standard rate is 8.1 percent since 2024."

    (hit,) = SearchHitText.sharing([_text(words)], room, len)

    kept = hit.text.removesuffix(" […]")
    assert len(hit.text) <= room
    assert kept != hit.text
    assert words.startswith(kept + " ")


@pytest.mark.parametrize("room", [3, 0, -5])
def test_without_room_nothing_is_kept(room: int):
    (hit,) = SearchHitText.sharing([_text("The standard rate is 8.1 percent.")], room, len)

    assert hit.text == ""


def test_a_text_of_one_long_word_is_cut_inside_it():
    (hit,) = SearchHitText.sharing([_text("x" * 60)], 14, len)

    assert hit.text.startswith("xxx")
    assert len(hit.text) <= 14


def test_a_script_without_spaces_is_not_cut_back_to_its_only_space():
    (hit,) = SearchHitText.sharing([_text("2025 年 " + "通胀率保持稳定" * 40)], 100, len)

    assert 90 <= len(hit.text) <= 100


def test_a_page_that_does_not_fit_keeps_what_matters_most_instead_of_its_start():
    page = "Menu. Home. Contact. " * 10 + "The rate is 8.1 percent."

    (hit,) = SearchHitText.sharing([_text(page, "The rate is 8.1 percent.\n\n" + page)], 40, len)

    assert hit.text.startswith("The rate is 8.1 percent.")
