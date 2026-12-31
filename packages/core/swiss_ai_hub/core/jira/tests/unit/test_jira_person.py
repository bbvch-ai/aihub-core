import pytest

from swiss_ai_hub.core.jira.jira_person import JiraPerson


class TestFromAnswer:
    def test_only_the_id_and_the_display_name_are_kept(self):
        person = JiraPerson.from_answer(
            {"accountId": "5b10", "displayName": "Anna Meier", "emailAddress": "anna@acme.test", "timeZone": "UTC"}
        )

        assert person is not None
        assert person.model_dump() == {"id": "5b10", "name": "Anna Meier"}

    def test_data_center_is_found_by_the_username(self):
        person = JiraPerson.from_answer({"name": "ameier", "key": "JIRAUSER10100", "displayName": "Anna Meier"})

        assert person == JiraPerson(id="ameier", name="Anna Meier")

    def test_a_person_without_a_display_name_keeps_the_id(self):
        assert JiraPerson.from_answer({"accountId": "unknown"}) == JiraPerson(id="unknown", name=None)

    @pytest.mark.parametrize("answer", [None, {}, {"displayName": "Automation"}])
    def test_nobody_is_none(self, answer: dict | None):
        assert JiraPerson.from_answer(answer) is None


class TestMatches:
    @pytest.mark.parametrize("asked", ["Jana", "jana müller", "Muller", "MÜLLER, Jana", "'Jana'"])
    def test_whole_words_match_whatever_the_order_case_and_accents(self, asked: str):
        assert JiraPerson(id="1", name="Müller, Jana (Acme)").matches(asked)

    @pytest.mark.parametrize("asked", ["Jan", "Jana Meier", "", "  ", "-"])
    def test_a_part_of_a_word_another_name_and_nothing_do_not(self, asked: str):
        assert not JiraPerson(id="1", name="Jana Müller").matches(asked)

    @pytest.mark.parametrize("asked", ["«Jana»", "...jana_2--", "¿jana_2?"])
    def test_only_punctuation_around_a_word_is_dropped(self, asked: str):
        assert JiraPerson(id="1", name="Jana (jana_2)").matches(asked)
        assert not JiraPerson(id="1", name="jana 2").matches("jana_2")

    def test_a_double_name_is_one_word(self):
        person = JiraPerson(id="1", name="Jan-Peter Meier")

        assert person.matches("jan-peter")
        assert not person.matches("Jan")

    def test_a_person_without_a_name_is_never_matched(self):
        assert not JiraPerson(id="1").matches("Jana")
