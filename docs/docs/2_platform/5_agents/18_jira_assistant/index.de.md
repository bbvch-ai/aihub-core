---
title: Jira-Assistent
description: Ein Chat-Assistent, der eine Anfrage aus den aktuellen Tickets seiner Jira-Projekte beantwortet — Versionshinweise, eine Ticketprüfung oder eine Frage zu Tickets, wie es seine Anweisungen sagen.
source_sha: 25cb144b66bf635d7752952fb48e4cf504993adc5ae9800304599334aa3cf9ee
---

# Jira-Assistent

Der **Jira-Assistent** antwortet aus den Tickets in Jira, so wie sie gerade sind. Fragen Sie ihn *„Versionshinweise für
2.0"*, *„Wie viele Bugs sind noch offen?"* oder *„Warum wurde ABC-12 verschoben?"*.

Was er antwortet, bestimmt die Administration. Ein Blueprint deckt viele Verwendungen ab, jede ein Profil mit eigenen
Anweisungen: Versionshinweise für Kunden, eine Qualitätsprüfung vor der Sprintplanung, Fragen zu einem Release oder
einem Sprint. Drei Vorlagen werden mitgeliefert.

Er funktioniert mit **Jira Cloud** und **Jira Data Center** und liest nur: In Jira wird nie etwas geschrieben.

::: info Getestet mit Jira Data Center
**Alle Tickets auf einmal** wurde mit Jira Data Center 10.3.29 getestet, Verbindung und Abfragen auch mit 11.3.15.
**Schritt für Schritt** wurde dafür nur mit einem simulierten Jira getestet. Probieren Sie es mit Ihrem eigenen Jira
aus, bevor Sie sich darauf verlassen.
:::

## Zwei Arten zu antworten

Jedes Profil antwortet auf eine von zwei Arten. Sie wird unter **Art der Antwort** gewählt:

|                              | Alle Tickets auf einmal                                                  | Schritt für Schritt                                                                     |
| ---------------------------- | ------------------------------------------------------------------------ | --------------------------------------------------------------------------------------- |
| **Geeignet für**             | Texte über ein ganzes Release: Versionshinweise, Qualitätsprüfungen      | Fragen: wie viele, welche, wer, wann, warum                                             |
| **So geht es**               | Liest jedes passende Ticket vollständig und schreibt dann eine Antwort   | Schlägt in mehreren Schritten nach und lädt nur, was die Frage braucht                  |
| **Kann lesen**               | Titel, Beschreibung, Typ, Status, Versionen, Labels, Komponenten         | Auch Personen, Daten, Kommentare, Verlauf, verknüpfte Tickets, Bilder, Sprints und mehr |
| **Zahlen**                   | Die Plattform zählt Tickets, Typen und Status, den Rest zählt das Modell | Die Plattform zählt, addiert und berechnet die Anteile                                  |
| **Höchstens**                | 300 Tickets, solange sie in die Eingabe des Modells passen               | 2000 Tickets pro Abfrage                                                                |
| **Von den Vorlagen genutzt** | Versionshinweise, Ticket-Qualitätsprüfung                                | Fragen zu Tickets                                                                       |

Wählen Sie **Schritt für Schritt**, wenn Fragen gestellt werden. Wählen Sie **Alle Tickets auf einmal**, wenn jedes
Ticket im Text vorkommen soll. Brauchen Sie beides, erstellen Sie zwei Profile.

Profile, die es schon vor **Schritt für Schritt** gab, antworten weiterhin mit allen Tickets auf einmal. Die
Administration stellt sie von Hand um.

## Wer sieht was

::: warning Benutzer sehen, was das Jira-Konto sieht
Der Assistent weiss nicht, wer fragt. Alle, die das Profil verwenden dürfen, sehen, was sein **Jira-Konto** lesen darf,
und nicht, was sie selbst in Jira sehen könnten. Wählen Sie das Konto entsprechend.
:::

- **In den erlaubten Projekten kann alles in die Antwort gelangen, was das Konto lesen darf.** Mit **Schritt für
  Schritt** gehören dazu interne und eingeschränkte Kommentare, der Änderungsverlauf und die Namen der Personen, die ein
  Ticket gemeldet, bearbeitet, geändert oder kommentiert haben.
- **Tickets ausserhalb werden genannt, aber nie geöffnet.** Verweist ein lesbares Ticket auf eines ausserhalb der
  erlaubten Projekte oder des festen Filters, z. B. als Verknüpfung oder übergeordnetes Ticket, können dessen Schlüssel,
  Titel, Status und Typ erscheinen.
- **Sprints erscheinen so, wie sie auf einem Ticket stehen,** mit Name, Daten und Ziel, auch wenn ein anderes Team sie
  angelegt hat.
- **Was nachgeschlagen wurde, bleibt beim Chat.** Mit **Schritt für Schritt** werden nicht nur die Antwort, sondern auch
  die nachgeschlagenen Tickettexte, Kommentare und Verläufe mit den Daten des Chats aufbewahrt. Ein Ticket, das in Jira
  später gelöscht oder eingeschränkt wird, lässt sich dort weiterhin lesen.
- **Nach einer Änderung am Profil werden frühere Ergebnisse nicht mehr verwendet.** Das gilt für eine andere
  Jira-Adresse, ein anderes Konto, andere Projekte, einen anderen festen Filter oder andere zusätzliche Felder. Was
  bereits im Chat steht, bleibt.
- **Bilder werden nicht anonymisiert.** Sie gehen unverändert an das Modell des Profils, auch wenn die Plattform
  Personendaten in Texten maskiert.

Sollen eingeschränkte Kommentare nicht in den Chat gelangen, verwenden Sie ein Konto, das sie nicht lesen kann.

## Schritt für Schritt

Das Modell antwortet mit drei Abfragen, die nur lesen: **Tickets suchen**, **Tickets zählen** und **Tickets lesen**. Es
entscheidet, welche es braucht, liest die Ergebnisse und schlägt weiter nach, bis es antworten kann.

### Was Sie fragen können

| Thema                 | Zum Beispiel                                                                                                          |
| --------------------- | --------------------------------------------------------------------------------------------------------------------- |
| **Zahlen**            | *„Wie viele offene Bugs hat jedes Projekt?"*, *„Wie hoch ist der Anteil der Bugs in 2.0?"*                            |
| **Ein Ticket**        | *„Worum geht es in ABC-12, und warum wurde es verschoben?"*, *„Was zeigt der Screenshot in ABC-12?"*                  |
| **Personen**          | *„Welche offenen Tickets hat Anna Meier?"*, *„Wer hat die meisten Bugs gemeldet?"*                                    |
| **Änderungen**        | *„Wie viele Tickets hat Anna Meier letzte Woche geschlossen?"*, *„Welche Tickets wurden im Oktober wieder geöffnet?"* |
| **Themen**            | *„Wie viele Tickets erwähnen das Login?"*, *„In welchen Beschreibungen fehlen Akzeptanzkriterien?"*                   |
| **Releases**          | *„Welche Releases sind überfällig?"*, *„Was ist in 2.0 noch offen?"*                                                  |
| **Sprints und Epics** | *„Wie viele Story Points sind im laufenden Sprint noch offen?"*, *„Wie weit ist jedes Epic?"*                         |
| **Das Backlog**       | *„Welches sind die ersten zehn Tickets im Backlog?"*                                                                  |

Folgefragen funktionieren: Die Ergebnisse hinter den letzten fünf Antworten sind zur Hand. Fragen Sie nach *„meinen
Tickets"*, fragt der Assistent nach Ihrem Namen, denn er weiss nicht, wer Sie in Jira sind.

### Woher die Zahlen stammen

Die Plattform zählt Tickets, addiert Story Points und berechnet die Anteile. Das Modell gibt die Zahlen weiter. Das
schliesst einen häufigen Fehler aus: ein Modell, das eine lange Liste selbst zählt und sich dabei verzählt.

Richtig ist deshalb nicht jede Antwort:

- Das Modell kann für eine Frage die falschen Tickets auswählen, zwei Zahlen verwechseln oder eine Antwort schlecht
  formulieren.
- Es kann etwas weglassen, das ihm eine Abfrage gesagt hat, oder etwas hinzufügen, das keine Abfrage gesagt hat.
- Die Plattform vergleicht die Zahlen einer Antwort mit den Abfragen. Findet sie eine Zahl nicht, steht das im Log des
  Assistenten, nicht beim Benutzer.

**So prüfen Sie eine Antwort:** Öffnen Sie im Chat die Schritte des Laufs. Dort steht jede Abfrage. Führen Sie sie in
Jira aus, wenn eine Zahl wichtig ist.

### Wie er Ihre Frage liest

- **Erledigt und offen.** Ein Ticket ist erledigt, wenn sein Status in Jira zur Kategorie *Fertig* (*Done*) gehört, egal
  wie der Status heisst.
- **Personen findet er über den Namen.** Der Vor- oder der Nachname genügt. Es zählen ganze Namen: *„Jan"* findet
  *„Jana"* nicht. Zwei Personen mit passendem Namen werden getrennt gezeigt. Als Bearbeiter oder Autor werden Personen
  mit einem deaktivierten Konto nicht über den Namen gefunden. Fragen Sie stattdessen nach den Zahlen pro Bearbeiter
  oder Autor: Dort sind sie enthalten.
- **Änderungen.** Sie können fragen, wer Status, Typ, Priorität, Lösung, Bearbeiter, Autor, Versionen, Komponenten,
  Labels, Fälligkeitsdatum, Titel oder Beschreibung geändert hat, und wann. Gezählt werden Tickets, nicht Änderungen:
  Eines, das geschlossen und wieder geöffnet wurde, zählt einmal als geschlossen, und die Abfrage sagt, wie viele der
  Tickets heute erledigt sind.
- **Wörter.** In Titeln und Beschreibungen sucht die Plattform nach ganzen Wörtern oder ihrem Anfang, in Gross- oder
  Kleinbuchstaben. Wörter mit bis zu drei Buchstaben müssen ganz übereinstimmen. Der zweite Teil eines zusammengesetzten
  Worts wird nicht gefunden: *„Fehler"* findet *„Anmeldefehler"* nicht. Wörter in Kommentaren sucht Jira selbst; diese
  Zahlen sind darum ungefähr, und ein Hinweis sagt es.
- **Zeitzone.** Tage und Uhrzeiten richten sich nach der Zeitzone im Profil des Jira-Kontos.
- **JQL.** Geben Sie eine Bedingung wie `status = Done AND fixVersion = "2.0"` ein, läuft sie genau so, wie Sie sie
  geschrieben haben, innerhalb der Projekte und des festen Filters des Profils. Der Name eines Sprints darin umfasst wie
  in Jira jeden Sprint, der den Text enthält. Bei `=` und `in` nennt ein Hinweis sie; bei `!=` und `not in` lässt Jira
  sie alle weg. Setzen Sie die Bedingung ans Ende der Nachricht oder auf eine eigene Zeile, damit klar ist, wo sie
  endet.

### Releases, Epics, Sprints und Story Points

- **Releases:** Start- und Releasedatum, Stand und Beschreibung. *Überfällig* heisst: nicht veröffentlicht, und das
  Datum ist vorbei.
- **Epics:** wie viele Tickets eines Epics erledigt sind. Unteraufgaben zählen beim Epic nicht mit.
- **Sprints und Story Points** brauchen keine Einstellung; der Assistent findet die Felder selbst. Er sagt es, wenn er
  nicht erkennen kann, welches Feld gemeint ist.
  - **Nennen Sie einen Sprint so, wie Jira ihn anzeigt.** Bei *„Sprint 1"* zählen die Tickets von *Sprint 10* nicht mit,
    obwohl Jiras eigene Suche sie fände. Passt nur ein längerer Name, etwa *ABC Sprint 1*, nimmt der Assistent diesen,
    und ein Hinweis sagt es. Passen mehrere, zählt er sie auf. Zwei Sprints mit demselben Namen werden getrennt gezeigt,
    mit ihren IDs. Wählen Sie einen über seine ID, sagen Sie es dazu: *„Sprint-ID 72"*.
  - Jira Cloud hat zwei Felder für Punkte: **Story Points** auf Scrum-Boards und **Story point estimate** in
    team-verwalteten Projekten. Jedes Projekt und jedes Feld erhält eine eigene Summe. Sie werden nie zusammengezählt,
    da jedes Team auf seine Art schätzt.
  - Die Anzahl der Tickets ohne Punkte steht immer dabei.
  - Ein Ticket, das in den nächsten Sprint mitgenommen wurde, zählt in jedem Sprint, in dem es war, und *erledigt*
    heisst heute erledigt, nicht am Ende des Sprints. Was für einen Sprint zugesagt war, ist nicht bekannt.
- **Backlog:** in der Reihenfolge von Jira. Ihr Board kann einige andere Tickets zeigen, da jedes Board einen eigenen
  Filter hat. Ordnet jemand ein Backlog mit mehr als 100 Tickets in den Sekunden um, in denen es gelesen wird, kann ein
  Ticket in der Liste fehlen, oder der Assistent bittet Sie, es noch einmal zu versuchen. Das betrifft nur Listen in der
  Reihenfolge des Backlogs.

### Hinweise neben der Antwort

Einiges ist zu wichtig, um es dem Modell zu überlassen. Die Plattform schreibt es selbst, als Hinweis neben die Antwort
und in der Sprache des Benutzers:

| Wann                                                                              | Der Hinweis                                                                                                                                                          |
| --------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Der feste Filter lässt nur erledigte Tickets übrig                                | *Dieser Assistent sieht nur erledigte Tickets, in seinen Zahlen fehlen deshalb die offenen.*                                                                         |
| Die Frage gilt Tickets, die der feste Filter ausblendet                           | *Ob es offene Tickets gibt, lässt sich hier nicht sagen: Dieser Assistent sieht nur erledigte Tickets.*                                                              |
| Die Frage gilt Velocity, Burndown oder Zusage                                     | *Was für einen Sprint zugesagt war, seine Velocity und sein Burndown lassen sich aus den Tickets von Jira nicht ablesen. Die Tickets zeigen nur den heutigen Stand.* |
| Ein längerer Sprintname wurde genommen                                            | *Ich sehe kein Ticket in einem Sprint, der genau "Sprint 1" heisst, deshalb habe ich "ABC Sprint 1" genommen.*                                                       |
| Ein Sprint wurde über seine ID gewählt                                            | *Der Sprint mit der ID 72 heisst "ABC Sprint 1".*                                                                                                                    |
| Niemand mit dem gefragten Namen hat so etwas geändert                             | *Niemand, dessen Name zu "Anna" passt, hat diese Änderung an den angeschauten Tickets gemacht.*                                                                      |
| Tickets hatten keinen Platz                                                       | *Aus Platzgründen nicht gelesen: ABC-12, ABC-15.*                                                                                                                    |
| Eine Abfrage traf auf zu viele Tickets zu                                         | *Eine Abfrage traf auf mehr als 2000 Tickets zu und wurde nicht gezählt. …*                                                                                          |
| Eine Abfrage ist fehlgeschlagen                                                   | *Eine Abfrage ist fehlgeschlagen, deshalb ist diese Antwort vielleicht unvollständig. …*                                                                             |
| Jira hat die Kommentare nach Wörtern durchsucht                                   | *Jira selbst hat die Kommentare nach Wörtern durchsucht, deshalb sind diese Zahlen ungefähr.*                                                                        |
| Es wurde kein Ticket gelesen, und kein anderer Hinweis sagt, warum                | *Für diese Antwort wurde kein Ticket gelesen.*                                                                                                                       |
| Die Antwort stammt aus der Liste der Releases                                     | *Diese Antwort stützt sich auf die Liste der Versionen in Jira; es wurde kein Ticket gelesen.*                                                                       |
| Die Antwort stammt aus dem bisherigen Gespräch                                    | *Diese Antwort stützt sich auf das, was früher in diesem Gespräch gelesen wurde. Es wurde nichts neu gelesen.*                                                       |
| Das eingegebene JQL wurde nicht akzeptiert oder nicht verwendet, oder es sortiert | Was damit geschah                                                                                                                                                    |

Die ersten beiden Hinweise gibt es auch für Profile, die nur offene Tickets, nur solche mit oder nur solche ohne Lösung
sehen. Ein solches Profil nennt weder einen Anteil erledigter Tickets noch den eines einzelnen Status oder einer Lösung,
die alle seine Tickets haben, da die Zahl in die Irre führen würde. Von den Hinweisen unter *Was die Antwort über die
Abfrage sagt* können auch jene zu Projekten und Vorgangstypen erscheinen.

Auch Links auf Tickets werden geprüft: Erfindet das Modell die Adresse eines Ticket-Links, setzt die Plattform die
Adresse Ihres Jira ein.

### Wenn eine Abfrage nichts liefert

Passt kein Ticket, sagt der Assistent das in eigenen Worten. Gilt die Frage Tickets, die der feste Filter ausblendet,
sagt die Plattform, dass sich das nicht beantworten lässt, statt 0 zu nennen. Kennt Jira einen Wert nicht, etwa einen
Sprint oder eine Komponente, wird nichts gezählt: Der Assistent erhält die Meldung von Jira im Wortlaut und sagt es
Ihnen oder fragt auf andere Weise nach. Ist Jira nicht erreichbar, das Profil falsch eingerichtet oder umfasst eine
Frage zu viele Tickets, sagt ein fester Satz, was zu tun ist, wie unter *Wenn er nicht antwortet* beschrieben. Haben
andere Abfragen funktioniert, erhalten Sie deren Antwort mit einem Hinweis.

### Was er Schritt für Schritt nicht kann

- **Arbeitsprotokolle, Branches, Pull Requests, Boards und ihre Spalten** sowie der Inhalt angehängter Dateien. Von
  Dateien liest er nur die Namen. Ausgenommen sind Bilder, die in einer Beschreibung oder einem Kommentar zu sehen sind
  (siehe unten).
- **Velocity, Burndown, Zusage gegenüber Erledigtem, Tickets, die in einen Sprint kamen oder herausgenommen wurden,
  Durchlaufzeit und wie lange ein Ticket in einem Status war.** Der Assistent ist angewiesen, das zu sagen, statt zu
  schätzen. Gilt die Frage Velocity, Burndown oder Zusage, soll er damit beginnen und keine solche Zahl nennen. Ein
  Modell kann trotzdem eine Velocity nennen, die es aus den heutigen Punkten errechnet hat; der Hinweis von oben steht
  in jedem Fall neben der Antwort.
- **Tickets mit leerem Feld beachten, wenn Sie einen Wert ausschliessen.** Jira lässt sie weg: *„ohne Komponente A"*
  findet kein Ticket, das gar keine Komponente hat, und `component != A` im JQL, das Sie eingeben, auch nicht. Dasselbe
  gilt für Versionen, Labels, Sprints und jedes andere Feld, das leer sein kann. Die Antwort weist nicht darauf hin.
  Sollen sie dabei sein, fragen Sie nach *„ohne Komponente A oder ganz ohne Komponente"*.
- **Wie ein Sprint bei seinem Ende aussah.** Punkte und Status sind die von heute. Ein Ticket, das aus einem Sprint
  genommen wurde, nennt ihn nicht mehr.
- **Ein Sprint ohne Ticket in den Projekten des Profils,** etwa ein leerer künftiger.
- **Wer einen Sprint, Story Points, das übergeordnete Ticket, eine Verknüpfung, einen Anhang, einen Kommentar oder ein
  zusätzliches Feld geändert hat.** Zu einem einzelnen Ticket kann er den ganzen Verlauf zeigen.
- **Verhindern, dass ein Modell etwas weglässt, hinzufügt oder folgert.** Es kann einen Teil dessen weglassen, was ihm
  eine Abfrage gegeben hat, etwa die Tickets ohne Punkte, eine eigene Bemerkung hinzufügen oder etwas folgern, das
  Tickets nicht zeigen, etwa warum ein Sprint in Rückstand geriet. Was die Abfragen gesagt haben, steht in den Schritten
  des Laufs.
- **Jeder Grund in einer langen Diskussion.** Gefragt, warum etwas entschieden wurde, kann das Modell einen Grund nennen
  und einen anderen weglassen.
- **Mehr als 2000 Tickets in einer Abfrage.** Dann bittet er, die Frage einzugrenzen. Ganze Tickets liest er 20 auf
  einmal.
- **Bilder** nur mit einem Modell, das Bilder annimmt: PNG, JPEG, GIF und WebP bis 5 MB, vier pro Abfrage und acht pro
  Antwort. Keines lässt sich lesen, wenn die Adresse im Profil von der in Jira eingestellten Basis-URL abweicht.
- **Ein Feld, das die Konfiguration eines Projekts ausblendet,** gilt als leer.
- **Auf Jira Data Center** lassen sich Tickets nicht nach Epic zählen. Tragen Sie *Epic Link* bei den **Zusätzlichen
  Feldern** ein, sollte er den Schlüssel des Epics zeigen und danach zählen können; das ist nicht getestet.

## Alle Tickets auf einmal

Der Assistent macht aus der Anfrage eine JQL-Abfrage, liest jedes Ticket, das diese Abfrage auswählt, und gibt sie alle
dem Modell, das daraus antwortet.

```mermaid
flowchart TD
    A[Nachricht] --> B[JQL-Bedingung<br/>für die Anfrage schreiben]
    B --> C{Akzeptiert Jira sie,<br/>innerhalb der Projekte<br/>und des festen Filters?}
    C -- Nein, Jira sagt warum --> B
    C -- Weiterhin nein --> R[In einem Satz sagen, warum]
    C -- Ja --> E[Jedes passende Ticket lesen]
    E --> F{Passen alle in die<br/>Eingabe des Modells?}
    F -- Nein --> R
    F -- Ja --> H[Aus den gelesenen Tickets antworten,<br/>wie die Anweisungen sagen]
    H --> J[Folgefragen vorschlagen]
```

1. **Abfrage schreiben.** Das Modell schreibt eine JQL-Bedingung aus der Anfrage, den **Anweisungen für die Abfrage**,
   den Projekten mit ihren Jira-Namen, den Vorgangstypen, die jedes Projekt aufführt, ihren Versionen (neueste zuerst)
   und dem heutigen Datum. Frühere Anfragen im Gespräch zählen: Nach *„Was ist in 2.0?"* wählt *„nur die Bugs"* die Bugs
   von 2.0. JQL in der Nachricht wird unverändert verwendet.
2. **Prüfen.** Zuerst prüft der Assistent selbst die Projekte, die die Bedingung nennt (siehe unten), dann prüft Jira
   die Bedingung allein und zusammen mit der Projekteinschränkung und dem **festen JQL-Filter** des Profils. Lehnt einer
   der beiden sie ab, erfährt das Modell den Grund und schreibt sie neu, höchstens in drei Versuchen. Jiras eigener Text
   erreicht nur das Modell und das Protokoll des Assistenten, nie den Chat.
3. **Tickets lesen.** Jedes Ticket, das die Abfrage auswählt, wird gelesen: Schlüssel, Link, Typ, Status,
   Zusammenfassung, Lösungsversionen, Labels, Komponenten und die ganze Beschreibung. Kommentare, Anhänge, der
   Änderungsverlauf, der Autor und der Bearbeiter werden nicht gelesen; danach gefragt, sagt der Assistent, dass sie ihm
   nicht zur Verfügung stehen, nie, dass es keine gibt.
4. **Antworten.** Jedes Ticket geht vollständig an das Modell, mit den **Anweisungen für die Antwort**, der Anzahl
   passender Tickets, ihrer Anzahl je Vorgangstyp und Status und der Abfrage, die sie ausgewählt hat. Unterwegs wird
   nichts zusammengefasst oder weggelassen: Passen die Tickets nicht in die Eingabe des Modells, sagt der Assistent das,
   statt aus einem Teil davon zu antworten. Wählt die Abfrage mehr oder weniger aus, als die Anfrage verlangt, oder
   liest sie ein Wort der Anfrage als anderen Wert (*„Defects"* als Vorgangstyp Bug, *„aihub-core"* als Projekt GHC),
   erfährt der Benutzer das: Was der Assistent selbst weiss, steht als fester Hinweis neben der Antwort (siehe *Was die
   Antwort über die Abfrage sagt*), und das Modell wird angewiesen, den Rest zu nennen, etwa ein Statuswort oder ein
   Datum, das als etwas anderes gelesen wurde. Wählt die Abfrage zwei oder mehr Lösungsversionen aus, erreichen die
   Tickets das Modell nach Lösungsversion und dann nach Vorgangstyp gruppiert, sodass ein Vergleich jedes Ticket unter
   sein eigenes Release und seinen eigenen Typ stellt.
5. **Folgefragen.** Wie bei jedem Chat-Assistenten erhält das Gespräch einen Titel, und es werden Folgefragen
   vorgeschlagen.

Die ausgeführte Abfrage und die Anzahl gelesener Tickets erscheinen als Gedanken des Laufs (*„Abfrage: fixVersion =
"2.0""*, *„42 Tickets aus Jira gelesen."*), sodass Benutzer sehen, was ausgewählt wurde.

### Wenn er nicht antwortet

Jede Anfrage, die sich nicht beantworten lässt, erhält einen Satz in der Sprache des Benutzers, der sagt, was zu ändern
ist oder wer es beheben kann. Eine Version, die der Benutzer genannt hat, wird nie durch eine andere ersetzt oder
weggelassen, ebenso wenig ein Ticketschlüssel, den der Benutzer mit Projektpräfix nennt (GHC-12), wenn die Abfrage nach
ihm als Schlüssel fragt: Er wird nachgeschlagen und nie ersetzt. Eine Version gilt als genannt, wenn die Anfrage sie
enthält, ausser innerhalb einer längeren Version, die existiert (*„1.0"* in *„was hat sich in 1.0.3 geändert?"*): Dort
wird der Fehler des Modells korrigiert. Eine vom Modell erfundene Version, die die Projekte nicht haben, wird
korrigiert, wenn die Abfrage Tickets nach ihr auswählt, auch wenn Jira sie annimmt, was geschieht, wenn ein anderes
Projekt, das das Konto sieht, diese Version hat. Schreibt das Modell sie weiterhin, sagt die Antwort, dass es diese
Version nicht gibt, und nennt die bekannten. Eine, die die Abfrage ausschliesst, geht unverändert an Jira: Die einzige
Korrektur würde stattdessen eine echte Version ausschliessen und deren Tickets verbergen.

Projekte, Vorgangstypen und abgelehnte Werte werden so behandelt:

- **Ein Wort aus dem Jira-Namen eines Projekts ist dieses Projekt.** *„aihub-core"* in einem Profil, das GHC *„GitHub
  aihub-core (import)"* liest, wird als GHC gelesen: Die Wörter müssen in dieser Reihenfolge in Schlüssel und Namen des
  Projekts vorkommen. Jira kennt kein Projekt namens *„aihub-core"*, daher soll das Modell stattdessen den Schlüssel
  schreiben oder das Projekt weglassen, wenn das Profil nur dieses eine liest. Ein ausgeschlossenes Projekt (*„nicht
  aihub-core"*) bleibt ausgeschlossen. Ein Wort, das keines der Projekte des Profils nennt, beendet die Runde mit den
  Projekten, die es liest; ein unbekanntes Wort nach *„nicht"* überlässt der Assistent Jira.
- **Eine Anfrage, die einige der Projekte nennt, wird auf sie beschränkt.** In einem Profil, das mehrere Projekte liest,
  muss eine Anfrage, die einige davon nennt, per Schlüssel oder mit einem solchen Wort, mit einer einzigen Bedingung
  `project in (…)` beantwortet werden, die mit `AND` an den Rest gebunden ist. Ein Schlüssel, der nur in einem
  Ticketschlüssel steht (GHC-49), zählt nicht. Der Assistent prüft das selbst und korrigiert die Abfrage, wenn die
  Bedingung fehlt. Ein Schlüssel, der zugleich ein Alltagswort ist (*API*, *WEB*), kann das ebenfalls auslösen; die
  Antwort sagt dann, wie sie das Wort gelesen hat.
- **Vorgangstypen werden so geschrieben, wie Jira sie aufführt.** Aus *„Defects"* wird der aufgeführte Typ *Bug*. Lehnt
  Jira einen Wert in einer Bedingung zum Vorgangstyp ab, ersetzt das Modell ihn durch einen aufgeführten Typ oder
  entfernt die Bedingung. Ein abgelehnter Status, ein Label oder eine Komponente wird nie durch eine Vermutung ersetzt:
  Die Bedingung wird entfernt, und ein Hinweis neben der Antwort sagt, dass die Abfrage nicht danach ausgewählt hat.

| Situation                                                                           | Was der Benutzer liest                                                                              |
| ----------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Eine Version, die es nicht gibt                                                     | Dass es sie nicht gibt, mit bis zu zehn bekannten Versionen der angefragten Projekte                |
| Ein Projekt, das das Profil nicht lesen darf, oder ein Wort, das keines davon nennt | Welche Projekte es liest, mit ihren Namen                                                           |
| Eine Projektbedingung, die das Modell nicht wie verlangt schreiben kann             | Das Wort und das Projekt, als das es gelesen wurde, und den Schlüssel zu nennen oder es wegzulassen |
| Ein Ticketschlüssel, den es nicht gibt oder der nicht gelesen werden darf           | Dass es ihn in den Projekten, die das Profil liest, nicht gibt                                      |
| JQL in der Nachricht, das Jira ablehnt oder das sortiert (`ORDER BY`)               | Das JQL, und es zu prüfen oder die Anfrage in Worten zu beschreiben                                 |
| Nach drei Versuchen keine Abfrage, die Jira akzeptiert                              | Den letzten Versuch, und Feld und Wert zu nennen („Bugs in Lösungsversion 2.0")                     |
| Kein Ticket passt                                                                   | Dass keines in den Projekten passt, und mit dem festen Filter, wenn einer gesetzt ist               |
| Mehr Tickets passen, als das Profil lesen darf (300)                                | Die Anfrage einzugrenzen, z. B. nach Version, Vorgangstyp oder Status                               |
| Die Tickets passen nicht in die Eingabe des Modells                                 | Ihre Grösse gegenüber dem Platz, die drei grössten, und die Anfrage einzugrenzen                    |
| Ein einzelnes Ticket passt allein nicht                                             | Seinen Schlüssel, und es wegzulassen                                                                |
| Zugangsdaten abgelehnt, Projekt weg oder umbenannt, fester Filter ungültig          | Dass die Administration es beheben muss                                                             |
| Jira nicht erreichbar oder antwortet mit einer Anmeldeseite                         | Es später erneut zu versuchen, oder dass die Administration die URL prüfen soll                     |

### Was die Antwort über die Abfrage sagt

Hat eine Korrektur einen Wert geändert, den die Benutzerin oder der Benutzer genannt hat, sieht sie oder er pro Wert
einen festen Hinweis in der Sprache der Anfrage, der sagt, was die Abfrage stattdessen getan hat. Dieselben Hinweise
begleiten die drei Ablehnungen, die davon handeln, was die Abfrage ausgewählt hat: Kein Ticket passt, mehr Tickets
passen, als das Profil lesen darf, und die Tickets passen nicht in die Eingabe des Modells. Jeder Hinweis sagt nur, wie
die Abfrage ausgewählt hat, nie, was die Tickets sind.

Die Hinweise erscheinen getrennt vom Text der Antwort, so wie jeder Client einen Hinweis zeigt: als Karte unter der
Antwort in OpenWebUI, als Container in Teams, als Kontextblock in Slack und als `aihub_notices` in der
OpenAI-kompatiblen API. Ein Hinweis zur Abfrage (`query_reading`) ist eine Warnung, wenn die Abfrage andere Tickets
ausgewählt hat, als die Wörter verlangten, und eine Information, wenn sie ein Wort als Projekt gelesen hat oder nichts
auszuschliessen war. Der Hinweis, dass eine Antwort abgeschnitten wurde (`answer_cut_short`), ist eine Warnung; der
Hinweis, dass der Assistent Kommentare und ähnliche Felder nicht liest (`fields_not_read`), ist eine Information, da ihn
auch eine so benannte Produktfunktion auslöst. Ein aufrufender Agent liest sie nach der Antwort (siehe *Aufruf aus einem
Agenten oder einem Ablauf*).

| Was geschah                                                                                           | Der Hinweis, z. B.                                                                                                                    |
| ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| Jira kennt eine Komponente, einen Status oder einen anderen Wert nicht, und die Abfrage liess ihn weg | *Jira kennt im Feld component den Wert "aihub-core" nicht, darum lief die Abfrage ohne ihn; sie hat keine Tickets nach component …*   |
| Der Wert ist ein Wort eines der Projekte des Profils                                                  | *Die Abfrage hat "aihub-core" als Projekt GHC gelesen, nicht als Wert des Felds component, und darum nicht nach component gefiltert.* |
| Jira kennt das Feld selbst nicht                                                                      | *Jira kennt das Feld "components" nicht, darum lief die Abfrage ohne es.*                                                             |
| Ein Wert, den Jira nicht kennt, sollte ausgeschlossen werden                                          | *… kein Ticket hat ihn, es gab also nichts auszuschliessen.*                                                                          |
| Einige Werte einer Liste wurden abgelehnt, der Rest blieb                                             | *Jira kennt Feature, Enhancement im Feld issuetype nicht, darum hat die Abfrage nur Bug behalten; …*                                  |
| Ein abgelehnter Wert wurde durch einen anderen ersetzt                                                | *… die Abfrage hat die Tickets stattdessen nach Bug ausgewählt, nicht nach "Defect".*                                                 |
| Ein abgelehnter Wert wurde zu einer Textsuche                                                         | *… die Abfrage hat stattdessen mit einer Suche summary ~ danach gesucht.*                                                             |
| Ein Wort eines Projektnamens wurde als das Projekt gelesen                                            | *Die Abfrage hat "aihub-core" als Projekt GHC gelesen.*                                                                               |
| Die Abfrage wählte Vorgangstypen, die die Anfrage nicht nennt (*„Features"* als Story, Epic)          | *Die Abfrage hat die Vorgangstypen Story, Epic gewählt, die die Anfrage nicht nennt; sie hat nur Story, Epic ausgewählt. …*           |

Ein Vorgangstyp gilt als genannt, wenn die Anfrage ihn in der Einzahl oder einer Mehrzahl schreibt (*Bugs*, *Stories*,
*Sub-tasks*) oder den deutschen, französischen oder italienischen Namen eines der Standardtypen von Jira nennt
(*Fehler*, *tâches*, *Aufgaben*). *Defects*, *Features* und *Enhancements* nennen keinen. Eine Folgefrage, die keinen
Typ nennt, behält die Typen, die die frühere Anfrage genannt hat.

Grenzen:

- **Nur englische Jira-Meldungen.** Die Hinweise werden aus den englischen Fehlermeldungen von Jira gelesen. Ist das
  Jira-Konto des Profils auf eine andere Sprache gestellt, wird kein Hinweis gezeigt, und die Antwort verlässt sich
  allein auf das Modell (siehe *Einrichtung*).
- **Zwei unbekannte Felder auf Data Center.** Verwendet eine Anfrage zwei Felder, die Jira Data Center nicht kennt,
  erhält nur das erste einen Hinweis.
- **Aufrufer mit JSON.** Ein Aufrufer, der ein JSON-Antwortschema verlangt, erhält die Hinweise ebenfalls als Hinweise,
  nie im JSON. Ein aufrufender Agent, der JSON verlangt, erhält nur das JSON, ohne die Hinweise.
- **Clients, die nur den Text der Antwort lesen.** Ein einfacher OpenAI-Client, der `aihub_notices` übergeht (ein
  Skript, n8n), die Prozess-Engine, die die Antwort aus `output_messages` liest, und der Gesprächsverlauf
  (`/thread/{id}/history`) sehen die Hinweise nicht. Die Prozess-Engine findet sie in `notes` des Stop-Events.
- **Alltagswörter.** *Task* und *Story* im alltäglichen Sinn gelten als Nennung der Typen Task und Story, sodass für sie
  kein Hinweis folgt.

Eine Antwort, die länger ist, als das Modell auf einmal schreiben darf, wird dort abgeschnitten. Ein Hinweis daneben
sagt dann, dass sie unvollständig ist und wie man nach einem Teil fragt, z. B. nach einem Vorgangstyp, Projekt oder
einer Version auf einmal. Eine JSON-Antwort wird nie abgeschnitten weitergegeben, sondern stattdessen abgelehnt (siehe
*Aufruf aus einem Agenten oder einem Ablauf*). Hat das Modell die ganze Grenze verbraucht, bevor es Text geschrieben
hat, wie es ein Reasoning-Modell kann, wird die Runde als `selection_too_large` abgelehnt, mit den Hinweisen zur Abfrage
neben dem Satz, statt mit einer leeren Antwort zu enden.

Eine Anfrage zu Kommentaren, Anhängen, dem Änderungsverlauf, dem Autor oder dem Bearbeiter erhält neben der Antwort
einen Hinweis, dass der Assistent sie nicht liest, damit ein fehlender Kommentar nie als *„es gibt keinen"* gelesen
wird. Der Hinweis folgt auf Wörter wie *Kommentare*, *wer hat gemeldet*, *Autor*, *Bearbeiter*, *Anhänge* oder *was
wurde diskutiert* auf Deutsch, Englisch, Französisch und Italienisch. Eine Produktfunktion, die wie ein solches Feld
heisst, zeigt den Hinweis ebenfalls (*„reporter dashboard"*, *„authors page"*, *„attachments upload"*, *„comment
rendering bug"*, *„change history feature"*, *„discussed in the 0.327 planning"*, *„for authors of plugins"*); der
Hinweis stimmt trotzdem, aber ein Profil für Versionshinweise liest sich besser, wenn Anfragen diese Wörter meiden.
Tickets, die aus einem anderen Tracker importiert wurden, können ihren Autor in der Beschreibung nennen, z. B. ein
GitHub-@Login: Die Antwort kann ihn neben dem Hinweis nennen, da er Text der Beschreibung ist, nicht Jiras Feld für den
Autor (Reporter).

## Was er *nicht* tut

Bei beiden Arten zu antworten:

- **Er schreibt nie in Jira.**
- **Er prüft nicht, ob eine Antwort vollständig oder richtig ist.** Siehe *Woher die Zahlen stammen* und *Tickets, die
  in einer langen Antwort fehlen*.
- **Er beantwortet keine Fragen über sich selbst.** Jede Nachricht gilt als Anfrage zu Tickets; *„Was hat sich in 2.0
  geändert?"* ist eine Frage zu den Tickets von 2.0.
- **Er liest ein Jira pro Profil** und dort nur die aufgeführten Projekte.

Mit **Alle Tickets auf einmal** (zur anderen Art siehe *Was er Schritt für Schritt nicht kann*):

- **Er liest keine Kommentare, Anhänge, Arbeitsprotokolle, keinen Änderungsverlauf, weder Autor noch Bearbeiter und
  keine verlinkten Seiten.**
- **Er teilt eine grosse Anfrage nicht in Portionen auf.** Eine Antwort pro Anfrage: Fragen Sie nach einem Teil eines
  Release, wenn es nicht passt.
- **Er prüft nicht, ob die Antwort jedes Ticket nennt.** Er liest jedes Ticket, das die Abfrage auswählt, und gibt sie
  alle dem Modell, doch in einer langen Antwort kann das Modell einige auslassen, ohne dass etwas darauf hinweist (siehe
  *Getestete Grössen und Modelleinstellungen*). Wenn jedes Ticket zählt, vergleichen Sie die Antwort mit der Anzahl
  gelesener Tickets, die als Gedanke des Laufs erscheint, oder mit der Liste in Jira, oder fragen Sie nach einem
  kleineren Teil, etwa nach einem Vorgangstyp nach dem anderen.
- **Er zählt keine Tickets pro Projekt.** Das Modell erhält die Anzahl pro Vorgangstyp und Status; eine Anzahl pro
  Projekt zählt es selbst, und diese kann falsch sein. Verwenden Sie für solche Fragen **Schritt für Schritt**.

## Einrichtung

1. **Blueprint freigeben.** Der Jira-Assistent gehört nicht zum Standardumfang eines neuen Mandanten; eine
   Sysadmin-Rolle gibt ihn frei (siehe [Zugriffskontrolle](../../16_multi_tenancy/4_access_control/)).
2. **Profil erstellen.** Starten Sie auf der Seite **Agents** der Admin-UI mit einer Vorlage oder mit dem Blueprint
   **Jira-Assistent**:
   - **Versionshinweise:** Versionshinweise einer Lösungsversion für Kunden, auf Englisch und Deutsch. Verwandte Tickets
     teilen sich einen Punkt, und jeder Punkt endet mit Links auf die Tickets, die er abdeckt. Unteraufgaben lässt der
     feste Filter weg.
   - **Ticket-Qualitätsprüfung:** Was in Tickets vor der Planung fehlt oder unklar ist, jeweils mit einem Vorschlag.
   - **Fragen zu Tickets:** Antwortet Schritt für Schritt auf Fragen zu Tickets, Releases, Sprints und Epics.
3. **Jira verbinden.** Geben Sie unter **Jira** die URL, die Edition und das Token ein:
   - **Jira Cloud:** die Site-URL (`https://acme.atlassian.net`), die E-Mail-Adresse des Kontos und ein klassisches
     **API-Token ohne Scopes**, erstellt unter *id.atlassian.com → Security → API tokens*. Tokens mit Scopes werden
     nicht unterstützt.
   - **Jira Data Center:** die Basis-URL einschliesslich eines allfälligen Kontextpfads (`https://jira.acme.ch/jira`)
     und ein **Personal Access Token**.
   - Verwenden Sie ein Konto, das nur sieht, was alle Benutzer des Profils sehen dürfen (siehe *Wer sieht was*), und
     kein weiteres Projekt. Der Assistent liest mit dessen Berechtigungen, und Jiras Fehlermeldungen können Werte aus
     jedem Projekt nennen, das das Konto sieht.
   - Für Fragen zu Personen (**Schritt für Schritt**) braucht das Konto die globale Berechtigung **Browse users and
     groups** (Benutzer und Gruppen durchsuchen). Ohne sie liefert die Personensuche von Jira niemanden und keinen
     Fehler, der Assistent findet also keinen Namen.
   - Stellen Sie die Sprache dieses Kontos auf Englisch. Jira führt Vorgangstypen in der Sprache des Kontos auf, lehnt
     die übersetzten Namen in einer Abfrage aber ab (beobachtet auf Jira Data Center 10.3 und 11.3); eine Frage zu einem
     Typ kann dann scheitern oder ohne Hinweis andere Typen umfassen. Auch die Hinweise neben einer Antwort brauchen
     Jiras Meldungen auf Englisch (siehe *Was die Antwort über die Abfrage sagt*). Massgebend ist die Sprache des
     Jira-Kontos hinter dem Token, nicht die des Chat-Benutzers.
4. **Projekte aufführen** und bei Bedarf einen **festen JQL-Filter**, den jedes Ticket erfüllen muss, z. B.
   `labels = customer-visible` oder `issuetype not in subTaskIssueTypes()`. Das Modell, das die Abfrage schreibt, sieht
   den Filter nie und kann ihn nicht entfernen. Bedenken Sie, was der Filter mit den Zahlen macht: Mit
   `statusCategory = Done` weiss der Assistent nichts von den offenen Tickets.
5. **Art der Antwort wählen:** **Alle Tickets auf einmal** oder **Schritt für Schritt** (siehe *Zwei Arten zu
   antworten*). Für **Schritt für Schritt** können Sie ausserdem **Zusätzliche Felder** nennen (siehe unten).
6. **Anweisungen schreiben.** Die **Anweisungen für die Abfrage** sagen, wie aus einer Anfrage JQL wird: welche Felder
   zu verwenden sind oder ein genaues JQL zum Ausfüllen. Nennen Sie das Produkt, wenn sein Name kein Wort aus dem
   Jira-Namen des Projekts ist, z. B. *„aihub-core ist das Projekt GHC"*: Der Assistent erkennt nur Wörter aus dem
   Jira-Namen und lehnt ein Produktwort ab, das er keinem Projekt zuordnen kann. Mit **Schritt für Schritt** liest auch
   das antwortende Modell sie, z. B. *„das nächste Release ist 4.1"*. Die **Anweisungen für die Antwort** sagen, was zu
   antworten ist: Format, Zielgruppe, Sprache.
7. **Modell wählen** und speichern. **Schritt für Schritt** braucht ein Chat-Modell, das Tool-Aufrufe unterstützt.
   Fragen Sie das Profil etwas, dessen Antwort Sie kennen, um die Verbindung zu prüfen: Jedes Verbindungsproblem beendet
   die Runde mit einem Satz im Chat. Manche Ursachen teilen sich einen Satz, z. B. eine Data-Center-URL ohne ihren
   Kontextpfad und ein Host, den die Plattform ablehnt (siehe unten); das Log des Agenten nennt die Ursache.

::: warning Ein Jira im Firmennetz
Die Plattform verweigert Verbindungen zu internen Adressen — Docker-Servicenamen, `localhost`, private IP-Bereiche —,
damit ein Profil nicht auf die plattformeigenen Dienste zeigen kann. Um ein nur intern erreichbares Jira Data Center
zuzulassen, trägt der Betrieb dessen Hostnamen in **`JIRA_ALLOWED_PRIVATE_HOSTS`** in der Umgebung des Deployments ein
(kommagetrennt), und der Agent-Container braucht ausgehenden Netzwerkzugriff darauf.
:::

### Zusätzliche Felder

Mit **Schritt für Schritt** kann der Assistent auch eigene Felder wie *Aufwand* oder *Kunde* anzeigen, durchsuchen, zum
Gruppieren verwenden und bei Zahlen addieren. Tragen Sie sie bei **Zusätzliche Felder** ein. Sprint und Story Points
brauchen keinen Eintrag.

- **Geben Sie den Namen ein, wie Jira ihn dem Konto des Profils anzeigt.** Jira übersetzt manche Namen; bei einem Konto
  in einer anderen Sprache lautet der Name also anders. Die ID funktioniert immer, z. B. `customfield_10046`.
- **Geben Sie die ID ein, wenn zwei Felder gleich heissen** oder wenn ein Feld wie eines heisst, das jedes Jira hat,
  etwa *Priority*.
- **Tragen Sie das Feld für Punkte hier ein,** wenn das Feld des Teams für Story Points anders heisst. Es wird dann
  unter diesem Namen addiert.
- **Ein Name, der nicht funktioniert, hält das Profil nie an.** Nur eine Frage, die das Feld braucht, wird abgelehnt,
  mit dem Grund.
- Unterstützt werden Zahlen, Texte, Auswahlen, Daten und Personen, Felder besonderer Apps meist nicht.

## Aufruf aus einem Agenten oder einem Ablauf

Ein anderer Agent kann ein Profil des Jira-Assistenten fragen, z. B. der Universal Agent über seine Agenten-Werkzeuge,
oder ein Prozessschritt.

- **Nennen Sie das Produkt und die Projekte in der Beschreibung des Profils.** Ein aufrufender Agent wählt ein Profil
  allein nach seiner Beschreibung, daher sehen zwei Profile mit dem Text der Vorlage gleich aus: Schreiben Sie z. B.
  *„Beantwortet Fragen zu Tickets von aihub-core (Jira-Projekt GHC) …"*. Nennen Sie das Produkt auch in den Anweisungen
  für die Abfrage, wenn es kein Wort aus dem Jira-Namen des Projekts ist (siehe *Einrichtung*).
- **Wählen Sie die Art der Antwort nach der Aufgabe.** Ein Profil mit **Schritt für Schritt** gibt einem anderen Agenten
  eine Zahl oder eine Angabe, eines mit **Alle Tickets auf einmal** einen Text über ein ganzes Release.
- **Senden Sie pro Aufruf eine vollständige Anfrage.** Jeder delegierte Aufruf beginnt ein neues Gespräch mit einer
  einzigen Nachricht, daher bedeutet ihm *„nur die Bugs"* nichts. Schreiben Sie *„die Bugs der Lösungsversion 2.0"*.
- **Die Hinweise lesen.** Die Hinweise, die der Benutzer neben einer Antwort oder einer Ablehnung sieht, stehen auf dem
  Stop-Event als `notes` (`LLMStopEvent.notes`). Über die Agenten-Werkzeuge erhält das aufrufende Modell sie nach der
  Antwort, unter *„Hinweise dazu, wie diese Antwort zustande kam, dem Benutzer noch nicht angezeigt:"*, da ein als
  Werkzeug aufgerufener Assistent in einem eigenen Gespräch läuft und seine Karten den Benutzer des aufrufenden Agenten
  nie erreichen. Ein Aufrufer, der JSON verlangt hat, erhält nur das JSON, ohne die Hinweise.
- **Auf den Grund reagieren.** Eine Runde ohne Antwort endet mit einem `RefusalStopEvent`, dessen `reason` sagt, warum,
  neben dem Satz, den der Benutzer lesen würde:

| `reason`                  | Bedeutung                                                                                                                                                                                       | Was ein Aufrufer tun kann                                  |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| `no_matches`              | Kein Ticket passt                                                                                                                                                                               | Melden; die Anfrage erweitern                              |
| `out_of_scope`            | Die Anfrage gilt Tickets, die der feste Filter ausblendet, z. B. offenen, wo nur erledigte sichtbar sind (nur bei **Schritt für Schritt**)                                                      | Nicht als 0 verstehen; ein Profil fragen, das sie sieht    |
| `unknown_value`           | Die genannte Version, das Projekt oder Ticket gibt es nicht oder es darf nicht gelesen werden                                                                                                   | Einen der Werte wählen, die die Antwort aufführt           |
| `invalid_query`           | Keine Abfrage, die Jira akzeptiert, JQL in der Anfrage, das Jira ablehnt, oder eine Projektbedingung, die das Modell nicht schreiben konnte                                                     | Die Anfrage umformulieren oder den Projektschlüssel nennen |
| `too_many_results`        | Mehr Tickets passen, als das Profil lesen darf                                                                                                                                                  | Die Anfrage eingrenzen                                     |
| `selection_too_large`     | Die Tickets passen nicht in die Eingabe des Modells, die JSON-Antwort passt nicht in seine Ausgabegrenze, oder das Modell hat die ganze Ausgabegrenze verbraucht, bevor es Text geschrieben hat | Die Anfrage eingrenzen, z. B. ein Typ auf einmal           |
| `item_too_large`          | Ein einzelnes Ticket passt allein nicht                                                                                                                                                         | Dieses Ticket weglassen                                    |
| `invalid_configuration`   | Das Profil ist falsch eingerichtet (Verbindung, Projekte, fester Filter, Anweisungen)                                                                                                           | Die Administration informieren; Wiederholen hilft nicht    |
| `access_denied`           | Jira hat die Zugangsdaten abgelehnt                                                                                                                                                             | Die Administration informieren                             |
| `source_answer_malformed` | Auf Jiras Antwort ist kein Verlass (z. B. eine Anmeldeseite)                                                                                                                                    | Die Administration informieren                             |
| `source_unavailable`      | Jira war nicht erreichbar                                                                                                                                                                       | Später erneut versuchen                                    |

Ob ein Aufrufer den Grund sieht, dass eine Antwort an der Ausgabegrenze abgeschnitten wurde
(`finish_reason = "length"`), und die Hinweise, hängt davon ab, wie er aufruft:

| Kanal                                                               | Ablehnungs-`reason`                                   | `finish_reason = "length"`                            | Hinweise                                                  |
| ------------------------------------------------------------------- | ----------------------------------------------------- | ----------------------------------------------------- | --------------------------------------------------------- |
| Agenten-Werkzeuge (das aufrufende Modell)                           | Ja, als `{"reason": …, "answer": …}`                  | Nein; nur der Hinweis auf Unvollständigkeit, als Text | Nach der Antwort, als noch nicht angezeigt gekennzeichnet |
| Stop-Event über NATS oder den WebSocket (`AgentInTheLoop`, Clients) | Ja, `RefusalStopEvent.reason`                         | Ja, auf dem `LLMStopEvent`                            | `notes` auf dem Stop-Event und `NoticeEvent`s             |
| Prozess-Engine (`agent_stop_event`)                                 | Ja                                                    | Ja                                                    | `agent_stop_event.notes`                                  |
| OpenAI-kompatible API, ohne Antwortschema                           | Nein; der Satz als `content`, `finish_reason: "stop"` | Nein; immer `"stop"`                                  | `aihub_notices`                                           |
| OpenAI-kompatible API, mit Antwortschema                            | Nein; der Satz in `message.refusal`                   | Nein                                                  | `aihub_notices`                                           |

Mit **Schritt für Schritt** kann ein Aufruf, der kein Ticket findet, trotzdem eine Antwort sein: Wer JSON verlangt hat,
erhält eine gewöhnliche Antwort, wenn nichts passt, nicht `no_matches`.

Ein Aufrufer, der ein JSON-Antwortschema verlangt, erhält eine Ablehnung unverändert, nie in das Schema gezwungen. Eine
an der Ausgabegrenze abgeschnittene Antwort wird dann abgelehnt, als `selection_too_large`, mit den Hinweisen zur
Abfrage neben dem Satz wie bei jeder Ablehnung mit Hinweisen: Die Korrektur, die das JSON gültig macht, könnte es zu
früh schliessen und unbemerkt Tickets weglassen. Fragen Sie nach weniger Tickets, z. B. nach einer Version oder einem
Vorgangstyp auf einmal. Vollständiges JSON, das nur bis zur Grenze mit Leerraum aufgefüllt ist, wird als Antwort
weitergegeben, ohne Hinweis, dass es unvollständig sei. Ging die Grenze an das Nachdenken des Modells und kam kein
Antworttext, läuft die Korrektur weiterhin, ohne Nachdenken, und auch dann erscheint kein solcher Hinweis.

## Konfigurationsreferenz

| Feld                            | Standard                    | Beschreibung                                                                                                                                                                   |
| ------------------------------- | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Jira-URL**                    | —                           | Die Basis-URL von Jira. Weiterleitungen werden nicht verfolgt; geben Sie die Adresse ein, unter der Jira antwortet.                                                            |
| **Jira-Edition**                | Jira Cloud                  | Jira Cloud oder Jira Data Center.                                                                                                                                              |
| **E-Mail-Adresse des Kontos**   | —                           | Nur Jira Cloud: die E-Mail-Adresse des Kontos, zu dem das API-Token gehört.                                                                                                    |
| **Token**                       | —                           | API-Token ohne Scopes (Cloud) oder Personal Access Token (Data Center). Wird verschlüsselt gespeichert und maskiert angezeigt; lassen Sie die Maske stehen, um es zu behalten. |
| **Jira-Projekte**               | —                           | Schlüssel der Projekte, die der Assistent lesen darf. Jede Abfrage ist auf sie beschränkt.                                                                                     |
| **Fester JQL-Filter**           | *(leer)*                    | JQL, das jedes Ticket zusätzlich erfüllen muss, unabhängig von der Anfrage. Das Modell sieht es nie.                                                                           |
| **Art der Antwort**             | Alle Tickets auf einmal     | Alle Tickets auf einmal oder Schritt für Schritt. Die Vorlage Fragen zu Tickets stellt Schritt für Schritt ein.                                                                |
| **Zusätzliche Felder**          | *(leer)*                    | Nur für Schritt für Schritt: weitere Jira-Felder, mit Namen oder ID.                                                                                                           |
| **Anweisungen für die Abfrage** | Felder und Beispiele        | Wie aus einer Anfrage eine JQL-Bedingung wird. Höchstens 8000 Zeichen.                                                                                                         |
| **Anweisungen für die Antwort** | Aus den Tickets antworten   | Wie die ausgewählten Tickets beantwortet werden. Höchstens 8000 Zeichen.                                                                                                       |
| **Maximale Eingabe-Tokens**     | *(das Fenster des Modells)* | Die Modelleingabe, die sich Verlauf und Tickets teilen. Ohne Wert 85 % des Eingabefensters des Modells.                                                                        |

Die Modelleinstellungen und das **Task LLM** (Titel und Folgefragen) sind dieselben wie bei den anderen
Chat-Assistenten.

Unter **Tools**, nur für **Schritt für Schritt**:

| Feld                         | Standard | Beschreibung                                                                                                    |
| ---------------------------- | -------- | --------------------------------------------------------------------------------------------------------------- |
| **Maximale Entscheidungen**  | `10`     | Wie oft das Modell Abfragen wählen darf, bevor es antworten muss.                                               |
| **Maximale Werkzeugaufrufe** | `20`     | Wie viele Abfragen eine Antwort insgesamt machen darf.                                                          |
| **Werkzeuge deaktivieren**   | Aus      | Einschalten, um einige Abfragen zurückzuhalten; die Auswahl Deaktivierte Werkzeuge erscheint nur dann.          |
| **Deaktivierte Werkzeuge**   | —        | Abfragen, die dieses Profil nie anbietet, solange Werkzeuge deaktivieren eingeschaltet ist.                     |
| **Freigaben**                | —        | Abfragen, die der Benutzer zuerst freigeben muss. Standardmässig braucht keine eine Freigabe, da sie nur lesen. |

Fest für **Schritt für Schritt**: höchstens **2000 Tickets** pro Abfrage, **20** ganze Tickets pro Abfrage und **100**
Zeilen pro Zählung.

Vom Deployment festgelegt, nicht vom Profil, für **Alle Tickets auf einmal**: höchstens **300 Tickets** pro Anfrage,
**16 384 Tokens** pro Antwort (oder die eigene Grenze des Modells, wenn sie tiefer ist). Bei beiden Arten hat das Modell
**3** Versuche, eine Abfrage zu schreiben, die Jira akzeptiert. Die Abfrage wird mit höchstens **8192** Ausgabe-Tokens
geschrieben (oder der eigenen Grenze des Modells, wenn sie tiefer ist).

## Getestete Grössen und Modelleinstellungen

Diese Messungen gelten für **Alle Tickets auf einmal**. Für **Schritt für Schritt** gibt es noch keine.

Versionshinweise auf Englisch und Deutsch aus der Vorlage **Versionshinweise**, mit `gemma-4-31B-it` (91 824 Eingabe-
und 8192 Ausgabe-Tokens; Temperatur 0,2, Timeout 300 s, das jedes Warten auf den nächsten Teil des Modells begrenzt,
nicht die ganze Antwort; Eingabebudget 78 050). Jedes Ticket war in jeder Sprache einmal verlinkt, und eine Frage über
die 120 Tickets fand die Angabe am Ende jeder der 12 längsten Beschreibungen, in beiden Editionen. Eingabe- und
Ausgabe-Tokens sind die der Antwort, wie LiteLLM sie gezählt hat; die Dauer reicht vom Senden der Anfrage bis zum Ende
der Runde und enthält daher den Aufruf für die Folgefragen nach der Antwort. Die Zeilen für Jira Data Center wurden auf
Version 10.3.29 gemessen.

| Tickets | Modell         | Edition               | Eingabe-Tokens | Antwort vollständig | Dauer |
| ------- | -------------- | --------------------- | -------------- | ------------------- | ----- |
| 10      | gemma-4-31B-it | Jira Cloud            | 2432           | ja (776 Tokens)     | 29 s  |
| 30      | gemma-4-31B-it | Jira Cloud            | 6548           | ja (1968 Tokens)    | 45 s  |
| 60      | gemma-4-31B-it | Jira Cloud            | 12 657         | ja (3939 Tokens)    | 67 s  |
| 120     | gemma-4-31B-it | Jira Cloud            | 24 962         | ja (7845 Tokens)    | 302 s |
| 10      | gemma-4-31B-it | Jira Data Center 10.3 | 2582           | ja (727 Tokens)     | 14 s  |
| 30      | gemma-4-31B-it | Jira Data Center 10.3 | 6659           | ja (1845 Tokens)    | 33 s  |
| 60      | gemma-4-31B-it | Jira Data Center 10.3 | 12 710         | ja (3698 Tokens)    | 85 s  |
| 120     | gemma-4-31B-it | Jira Data Center 10.3 | 24 896         | ja (7528 Tokens)    | 87 s  |

Die 87 s auf Jira Data Center gegenüber 302 s auf Jira Cloud bei 120 Tickets sagen nichts über die Editionen aus: Auf
Jira Cloud brauchte dieselbe Antwort einmal auch nur 99 s. Die Dauer hängt am ehesten von der Auslastung des Anbieters
ab und weniger von der Version: Zwei spätere Läufe dieser Antwort auf Jira Cloud brauchten 302 s und 354 s und
verbrachten den Grossteil dieser Zeit mit Warten zwischen den Teilstücken. Der Lauf mit 354 s schlug nicht fehl, weil
das Timeout von 300 s jedes Warten auf den nächsten Teil des Modells begrenzt, nicht die ganze Antwort.

Bei 120 Tickets brauchen die beiden Sprachen fast alle 8192 Ausgabe-Tokens des Modells; eine grössere Version oder eine
dritte Sprache wird abgeschnitten, und ein Hinweis sagt, dass sie unvollständig ist. Fragen Sie nach einer Sprache oder
nach einem Vorgangstyp nach dem anderen.

### Tickets, die in einer langen Antwort fehlen

In Versionshinweisen für eine Version mit 55 Tickets auf Jira Cloud, mit `gemma-4-31B-it` und einem
Versionshinweis-Profil, las der Assistent in jeder von 30 Antworten alle 55 Tickets, und jede Antwort endete regulär,
nicht an der Ausgabegrenze. 16 Antworten nannten jedes Ticket; die übrigen 14 liessen 1 bis 4 aus, im Mittel 0,83 pro
Antwort (25 von 1650 Ticket-Nennungen). Die Antworten verwendeten den ausgelieferten Prompt und zwei Formulierungen der
Anfrage (*„Release notes for v2.12"* und *„Write the release notes for v2.12"*, je 15), gemessen am 22.12.2026.

Am selben Tag wurde derselbe Antwort-Prompt für *„Release notes for v2.12"* 30-mal direkt an das Modell geschickt, ohne
den Agenten: 3 Antworten waren vollständig, und 27 liessen 1 bis 5 Tickets aus, im Mittel 1,63. Die Rate unterscheidet
sich von Sitzung zu Sitzung.

Diese Läufe deuten, ohne es zu beweisen, auf eine Grenze des Modells hin: Dieselben wenigen Tickets fehlen immer wieder,
und sowohl die Reihenfolge der Tickets im Prompt als auch ein Label (`deferred`) an einem von ihnen änderten, wie oft.
Gemessen wurden eine Version und ein Modell; andere Versionen, Modelle und Anweisungen können mehr oder weniger
auslassen.
