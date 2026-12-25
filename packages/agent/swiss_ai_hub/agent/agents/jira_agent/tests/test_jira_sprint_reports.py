"""Velocity, burndown and what was committed to: nothing is stopped, but the user reads that tickets cannot tell it."""

import pytest
from swiss_ai_hub.core.events.agent import LLMStopEvent, RefusalStopEvent

from swiss_ai_hub.agent.agents.jira_agent.jira_loop_prompt import JiraLoopPrompt
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_reports import JiraSprintReports
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_loop_bench import JiraLoopBench

NOTE = (
    "What a sprint had committed to, its velocity and its burndown cannot be told from Jira's tickets. The tickets "
    "show only today's state."
)
COUNT = ("count_tickets", {"request": "all tickets"})


@pytest.mark.parametrize(
    "message",
    [
        "What is our velocity?",
        "Compare the velocities of both teams",
        "Show the burndown of Sprint 12",
        "Burn-down chart, please",
        "Did we keep the commitment?",
        "Which tickets we committed to are open?",
        "What can we commit to in the next sprint?",
        "Which tickets does each team commit itself to?",
        "What are we committing to?",
        "How many points a team commits to per sprint?",
        "Wie hoch ist die Teamvelocity?",
        "Wie hoch war die Velozität?",
        "Wie ist unsere Sprintgeschwindigkeit?",
        "Wie viele der zugesagten Tickets sind offen?",
        "Haben wir die Zusage gehalten?",
        "Wozu hat sich das Team committet?",
        "Wozu wollen wir uns committen?",
        "Wie viele Punkte können wir zusagen?",
        "Welche Tickets sagte das Team für Sprint 12 zu?",
        "Was das Team zusagte, ist das fertig?",
        "Wozu hat sich das Team verpflichtet?",
        "Quelle est la vélocité de l'équipe ?",
        "L’engagement du sprint 12 est-il tenu ?",
        "Sur quels tickets l'équipe s'est-elle engagée ?",
        "À quoi l'équipe peut-elle s'engager ?",
        "Sur quoi nous engageons-nous ?",
        "À quoi l’équipe s’engage-t-elle ?",
        "Qual è la velocità del team?",
        "A cosa può impegnarsi il team?",
        "A cosa si impegna il team nel prossimo sprint?",
        "Abbiamo rispettato l'impegno dello sprint?",
        "Quali ticket ci siamo impegnati a chiudere?",
    ],
)
def test_words_for_such_a_figure(message: str):
    assert JiraSprintReports.are_asked_for(message)


@pytest.mark.parametrize(
    "message",
    [
        "Which tickets mention the commit?",
        "Commits of last week",
        "How many story points are done in Sprint 12?",
        "Tickets on user engagement",
        "Which tickets help to engage users?",
        "Which commit closed ENG-1?",
        "Sag mir etwas zu ENG-1",
        "Was sagt der Kommentar zu ENG-1?",
        "Quali ticket sono impegnativi?",
        "Which burn rate tickets are open?",
        "Wie viele Tickets sind offen?",
        "Quels tickets sont ouverts ?",
        "Quanti ticket sono aperti?",
    ],
)
def test_other_messages(message: str):
    assert not JiraSprintReports.are_asked_for(message)


@pytest.mark.asyncio
class TestTheNote:
    @pytest.fixture
    def bench(self, monkeypatch: pytest.MonkeyPatch) -> JiraLoopBench:
        return JiraLoopBench(monkeypatch)

    async def test_once_below_an_answer(self, bench: JiraLoopBench):
        """Every call runs, and no model is asked about the message."""
        bench.jira.add_issue("ENG-1")
        bench.writes("", "")
        bench.turn_of([COUNT], [COUNT], "1 ticket is open.")

        stop = await bench.run("What is our velocity, and how many tickets are open?")

        assert isinstance(stop, LLMStopEvent)
        assert stop.notes == [NOTE]
        assert [message for _, message in bench.notices] == [NOTE]
        assert len(await bench.records()) == 2
        assert bench.model.asked == []
        assert bench.model.decisions[0][0].content.endswith(JiraLoopPrompt.SPRINT_REPORT)

    async def test_beside_a_refusal(self, bench: JiraLoopBench):
        bench.writes("")
        bench.turn_of([COUNT], "There is none.")

        stop = await bench.run("What is our velocity?")

        assert isinstance(stop, RefusalStopEvent)
        assert NOTE in stop.notes

    async def test_only_for_the_message_answered(self, bench: JiraLoopBench):
        bench.jira.add_issue("ENG-1")
        bench.writes("")
        bench.turn_of([COUNT], "1 ticket.")

        assert (await bench.run("What is our velocity?", "I cannot tell.", "How many tickets are there?")).notes == []
        assert JiraLoopPrompt.SPRINT_REPORT not in bench.model.decisions[0][0].content

    @pytest.mark.parametrize(
        ("locale", "beginning"),
        [("de", "Was für einen Sprint zugesagt war,"), ("fr", "Les tickets de Jira"), ("it", "Dai ticket di Jira")],
    )
    async def test_in_the_language_of_the_user(self, bench: JiraLoopBench, locale: str, beginning: str):
        bench.locale = locale
        bench.turn_of("-")

        assert any(note.startswith(beginning) for note in (await bench.run("Velocity?")).notes)
