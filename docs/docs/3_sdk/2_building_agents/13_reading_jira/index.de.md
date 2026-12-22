---
title: Jira aus einem Agent lesen
description: Lassen Sie einen Agent Tickets aus Jira Cloud oder Jira Data Center per JQL abfragen, mit Beschreibungen als lesbarem Text.
source_sha: b005c8d99064adf736bdca995fd79abf29fe597bf211789db8abb47e05622ff3
---

# Jira aus einem Agent lesen

Ein Agent, der mit aktuellen Jira-Daten arbeitet, etwa einer, der Fragen zu einer Fix-Version beantwortet, fragt Jira
direkt ab. Core enthält dafür einen Jira-Client, der nur liest. Er funktioniert gleich gegen Jira Cloud und Jira Data
Center 10.3 und 11.3 und liest selbst keine Agent-Konfiguration: Ihr Agent bindet eine Verbindungskonfiguration ein und
übergibt sie.

## Die Verbindungskonfiguration

`JiraConnectionConfig` ist eine `StepConfig`, daher injiziert der Dispatcher sie in jeden Schritt, der sie als Parameter
deklariert.

| Feld          | Zweck                                                                                                   |
| ------------- | ------------------------------------------------------------------------------------------------------- |
| `base_url`    | Wo Jira erreichbar ist, z. B. `https://acme.atlassian.net` oder `https://jira.acme.ch/jira`.            |
| `deployment`  | `cloud` oder `data_center`. Bestimmt, wie sich der Agent anmeldet und wie Ergebnisse geblättert werden. |
| `email`       | Nur Jira Cloud: das Konto, zu dem das API-Token gehört.                                                 |
| `api_token`   | Ein Jira-Cloud-API-Token ohne Bereiche oder ein persönliches Zugriffstoken von Jira Data Center.        |
| `max_tickets` | Vom Deployment festgelegt (1'000): Eine Suche mit mehr Treffern schlägt fehl, statt gekürzt zu werden.  |

Das Token ist ein Passwortfeld. Alle, die den Agent nutzen, lesen, was dieses Konto lesen darf. Geben Sie dem Agent
deshalb ein eigenes Jira-Benutzerkonto mit Lesezugriff, das nur die Projekte sieht, die er braucht. Die Antworten von
Jira auf eine ungültige Abfrage können verraten, ob eine Version oder ein Feld in irgendeinem Projekt existiert, das das
Konto sieht. Ein auf die Projekte des Agents beschränktes Konto begrenzt also auch, was diese Antworten preisgeben. Wie
die Tokens erstellt werden, ist bei der [Jira-Wissensquelle](../../../2_platform/8_knowledges/#jira-issues) beschrieben;
dieselben Tokens funktionieren hier.

## Tickets in einem Schritt finden

Fügen Sie die Konfiguration Ihrer Agent-Konfiguration hinzu und rufen Sie in einem Schritt
`JiraTicketSearch.find_tickets` auf. Die Methode gibt jedes passende Ticket zurück, folgt dabei dem Paging von Jira bis
zum Ende und sortiert nach Projekt und Nummer.

```python
from swiss_ai_hub.core.jira import JiraConnectionConfig, JiraJql, JiraTicketSearch


class TicketAgentConfig(AgentConfig):
    jira: JiraConnectionConfig


class TicketAgent(Agent):
    @step()
    async def collect_tickets(self, event: VersionRequestedEvent, jira: JiraConnectionConfig) -> TicketsFoundEvent:
        projects = ["ENG", "SD"]
        versions = [v for v in await JiraTicketSearch.find_versions(jira, projects) if v.name == event.version]
        tickets = await JiraTicketSearch.find_tickets(
            jira, projects, clauses=['issuetype != "Sub-task"', JiraJql.fix_version_clause(versions)]
        )
        return TicketsFoundEvent(keys=[ticket.key for ticket in tickets])
```

`find_versions` listet alle Versionen der Projekte auf (Name, veröffentlicht, archiviert, Veröffentlichungsdatum),
sodass der Agent eine Version, die Jira kennt, vor der Suche von einem Tippfehler unterscheiden kann. Eine Version
gehört zu einem Projekt: Zwei Projekte können je eine „2.4.0“ haben. `fix_version_clause` findet die Versionen über ihre
ID, was beide abdeckt und kein Quoting braucht.

Jede Klausel wird in Klammern gesetzt und nach der Projekteinschränkung mit `AND` verbunden, sodass ein `OR` darin keine
anderen Projekte erreicht. Jeder andere Wert aus einer Chat-Nachricht muss durch `JiraJql.string_literal()` gehen.
Ungequotet in die Abfrage eingefügt, würde `2.4" OR project = HR` ein anderes Projekt lesen.

## Klauseln, die ein Modell schreibt

Klammern allein halten eine ganze Klausel nicht an ihrem Platz. Die Klausel `issuetype = Bug) OR (labels = internal`
schliesst die Klammern, die um sie gesetzt werden, und die kombinierte Abfrage ist gültiges JQL, das jedes Projekt
liest. Deshalb wird jede Klausel für sich geprüft, bevor die Klauseln kombiniert geprüft werden:

1. `JiraJql.structure_problems` prüft jede Klausel lokal, ausserhalb ihrer Zeichenketten in Anführungszeichen (`\`
   maskiert überall das nächste Zeichen): Klammern müssen aufgehen, jede Zeichenkette muss geschlossen sein, und
   `ORDER BY` wird abgelehnt, weil die Suche die Reihenfolge selbst festlegt.
2. Jira prüft jede Klausel für sich. Cloud wird pro Anfrage `POST /rest/api/3/jql/parse?validation=strict` eine Abfrage
   gestellt, weil Jira weder die Reihenfolge seiner Antworten dokumentiert noch, dass es eine Abfrage unverändert
   zurückgibt. Data Center zählt jede Abfrage mit `search?maxResults=0` und antwortet bei einer ungültigen mit 400.
3. Jira prüft die kombinierte Abfrage.

`JiraInvalidQueryError.clause_index` nennt die erste Klausel, die fehlschlug, mit ihrem Index in den übergebenen
`clauses`, in der ersten Stufe, die fehlschlug. Er ist `None`, wenn nur die Kombination fehlschlägt. Übergeben Sie
zuerst den Filter einer Administratorin oder eines Administrators und danach die Bedingung eines Modells: Index 0 ist
dann ein Konfigurationsproblem, Index 1 korrigiert das Modell. Jede Suche lehnt ausserdem ein Ticket aus einem Projekt
ausserhalb der Einschränkung ab (`JiraMalformedAnswerError`).

Um eine Klausel in einer Schleife zu prüfen und zu korrigieren, öffnen Sie eine Sitzung. Sie meldet sich einmal an,
prüft die Projekte einmal und merkt sich die Klauseln, die Jira schon akzeptiert hat. Eine Korrektur fragt Jira also nur
nach der Klausel, die sich geändert hat:

```python
async with JiraTicketSearch.session(jira, projects) as session:
    versions = await session.versions()
    jql = await session.check([admin_filter, condition])  # prüft, sucht nie
    tickets = await session.tickets([admin_filter, condition])
```

Die Session führt die Projektschlüssel als `session.projects`, in der Reihenfolge der Einschränkung, und jedes Projekt
so, wie Jira es beschreibt, als `session.project_details`: ein `JiraProject` mit `key`, `name` (z. B. *GitHub aihub-core
(import)*) und `issue_types`, den Namen der Vorgangstypen, die das Projekt aufführt. Eine Projektantwort ohne
Vorgangstypen, wie sie ein älteres Data Center geben kann, führt keine auf. Beides stammt aus der Sichtbarkeitsprüfung,
die die Session ohnehin macht, und kostet daher keine Anfrage. Geben Sie einem Modell die Namen, damit es ein Projekt
erkennt, das der Benutzer mit einem Wort daraus nennt, und die Vorgangstypen, damit es einen Typ so schreibt, wie Jira
ihn aufführt. Die Namen der Vorgangstypen kommen in der Sprache des Jira-Kontos hinter dem Token: Data Center lehnt in
JQL einen übersetzten Namen (*Aufgabe*) ab und nimmt die ID des Typs oder seinen ursprünglichen Namen (*Task*);
verwenden Sie daher ein auf Englisch gestelltes Konto.

Ein `JiraTicket` enthält `key`, `url`, `project`, `issue_type`, `status`, `summary`, `description`, `labels`,
`components` und `fix_versions`. Die Beschreibung ist Markdown, umgewandelt aus dem HTML, das Jira rendert.
Überschriften, Listen, Tabellen und Codeblöcke bleiben erhalten, und kein Rich-Text-JSON erreicht das Modell. Melder und
Bearbeiter werden nicht gelesen.

## Fehler

Jeder Fehler ist ein `JiraError` mit einer englischen Meldung, die nie das Token oder die Abfrage enthält. Fangen Sie
die Unterklassen ab, um Ihren Benutzern in ihrer Sprache zu sagen, was schiefgelaufen ist:

| Fehler                     | Ausgelöst, wenn                                                                                                           |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `JiraConfigurationError`   | Ein Wert fehlt, die URL ins Innere der Plattform zeigt oder unter der URL keine Jira-REST-API antwortet.                  |
| `JiraAuthenticationError`  | Jira die Anmeldedaten ablehnt.                                                                                            |
| `JiraProjectNotFoundError` | Ein Projekt nicht existiert, das Konto es nicht sehen darf oder es umbenannt wurde (`renamed_to`).                        |
| `JiraInvalidQueryError`    | Die JQL ungültig ist, z. B. ein unbekanntes Feld oder eine unbekannte Fix-Version; `problems` enthält Jiras eigene Worte. |
| `JiraMalformedAnswerError` | Jira in einer Form antwortet, die seine API nicht zusagt, oder ein Ticket ausserhalb der Projekte zurückgibt.             |
| `JiraTooManyTicketsError`  | Mehr Tickets passen als `max_tickets`.                                                                                    |
| `JiraRequestError`         | Jira mit einem anderen Fehler antwortet.                                                                                  |

Die Prüfungen laufen vor der Suche, in dieser Reihenfolge. Das ist wichtig, weil Jira Cloud eine ungültige Abfrage und
beide Editionen ein Projekt, das das Konto nicht sehen darf, mit null Tickets statt mit einem Fehler beantworten. Das
sähe sonst wie ein Release ohne Tickets aus. Aus demselben Grund wird eine Prüfantwort streng gelesen: Eine
Cloud-Antwort ohne ein Ergebnis pro Abfrage oder eine Data-Center-Zählung, die keine Zahl ist, löst
`JiraMalformedAnswerError` aus, statt als gültige Abfrage durchzugehen. Jiras eigene Worte in `problems` können Werte
aus jedem Projekt nennen, das das Konto sieht. Zeigen Sie sie dem Modell, das die Klausel schrieb, oder protokollieren
Sie sie, aber nicht im Chat.

## Hinweise zum Deployment

- **Netzwerk**: Ein Agent-Container braucht das Netzwerk `egress`, um Jira zu erreichen.
- **Internes Jira**: URLs, die ins Innere der Plattform zeigen (Docker-Servicenamen, `localhost`, private Adressen),
  werden abgelehnt, weil eine Agent-Administratorin oder ein Agent-Administrator die URL festlegt. Ein Jira, das nur im
  Firmennetz erreichbar ist, erlaubt ein Operator mit `JIRA_ALLOWED_PRIVATE_HOSTS` (kommagetrennte Hostnamen) auf dem
  Container des Agents.
- **Rate Limits**: Drosselung (429) und Gateway-Fehler werden einige Male wiederholt, unter Beachtung von `Retry-After`;
  eine Wartezeit über 30 Sekunden schlägt sofort fehl.
- **Cloud-Tokens**: API-Tokens mit Bereichen und Servicekonten werden noch nicht unterstützt, weil sie nur über das
  API-Gateway von Atlassian statt unter der Site-URL antworten.
