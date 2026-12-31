---
title: Universal Agent
description: Ein Assistent, der selbst entscheidet, ob er Ihr Wissen durchsucht, angehängte Dateien liest oder sich an Gespeichertes erinnert, und so lange weitermacht, bis er antworten kann.
source_sha: 2b4212d585cc45b6d6a1433c377212981c19e4e3c0cf2cafa672223df6095864
---

# Universal Agent

::: info Enterprise-Funktion
Der Universal Agent ist Teil von bbv AI Hub Enterprise. Für den Betrieb braucht es eine bbv AI Hub Enterprise License;
siehe [LICENSES.md](https://github.com/bbvch-ai/aihub-core/blob/main/LICENSES.md).
:::

Der **Universal Agent** arbeitet so, wie man es von einem modernen Assistenten erwartet. Statt einer festen Abfolge von
Schritten zu folgen, betrachtet er jede Nachricht und entscheidet selbst, was er braucht: das Wissen Ihres Unternehmens
durchsuchen, eine vom Benutzer angehängte Datei lesen, sich an das erinnern, was er über den Benutzer weiss, oder direkt
antworten. Er macht weiter, ein Werkzeug nach dem anderen, bis er antworten kann.

Jeder andere Agent der Plattform folgt einem festen Ablauf. Ein Administrator wählt also pro Anwendungsfall den
passenden aus, und Benutzer müssen wissen, welchen Assistenten sie fragen sollen. Ein Universal-Agent-Profil wird einmal
mit dem Wissen konfiguriert, das es durchsuchen darf, und Benutzer fragen es alles.

::: tip Wann Sie diesen Agenten einsetzen
Setzen Sie den Universal Agent als allgemeinen Assistenten ein, der Ihr Wissen, die Anhänge des Benutzers und das
Gedächtnis in einer Unterhaltung verbindet. Wenn ein Anwendungsfall eine garantierte, nachvollziehbare Abfolge von
Schritten braucht — immer aus denselben Sammlungen abrufen, die Fundierung vor der Antwort prüfen, an einen Experten
eskalieren —, verwenden Sie die dafür vorgesehenen Blueprints wie den
[Document Intelligence Assistant](../5_document_intelligence_assistant/). Sie bleiben die vorhersehbare Option.
:::

## Was er tut

```mermaid
flowchart LR
    A[Benutzernachricht] --> B[Unterhaltung<br/>vorbereiten]
    B --> C{Modell entscheidet}
    C -->|braucht ein Werkzeug| D[Werkzeug ausführen]
    D --> C
    C -->|kann antworten| E[Antwort streamen]
```

1. **Unterhaltung vorbereiten.** Die eingebauten Anweisungen des Agenten zum Einsatz seiner Werkzeuge, das heutige Datum
   und das [Land, für das das Deployment da ist](../../3_deployment_guide/8_web_search/), und danach die eigenen
   Anweisungen Ihres Profils werden an den Anfang der Unterhaltung gestellt, und der Verlauf wird auf das Eingabebudget
   gekürzt.
2. **Entscheiden und Werkzeuge nutzen.** Das Modell wählt, welche Werkzeuge es aufruft, die Plattform führt sie aus und
   gibt die Ergebnisse zurück, und das Modell entscheidet erneut. Es kann in einer Runde mehrere unabhängige Werkzeuge
   aufrufen.
3. **Antworten.** Sobald das Modell hat, was es braucht, wird seine Antwort an den Benutzer gestreamt, mit Zitaten der
   verwendeten Dokumente.

Nichts wird vorab in den Prompt geladen: Eine Frage, die keine Suche braucht, wird direkt beantwortet, und eine, die
drei Suchen braucht, bekommt drei.

### Die Werkzeuge

| Werkzeug                      | Was es tut                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | Angeboten, wenn                                                                                                                  |
| ----------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| **Unser Wissen durchsuchen**  | Durchsucht die Wissenssammlungen, die das Profil erlaubt, sortiert die Ergebnisse neu und liefert die besten Abschnitte mit zitierbaren IDs. Die eigenen `#`-Verweise des Benutzers werden ebenfalls angeboten. Durchsucht werden immer nur Sammlungen, die der fragende Benutzer lesen darf.                                                                                                                                                                                                                                                 | Das Profil listet Sammlungen auf oder erlaubt jede Sammlung, die der Benutzer lesen kann.                                        |
| **Angehängte Dateien lesen**  | Liest die an die Unterhaltung angehängten Dateien. Das Modell sieht, welche Dateien angehängt sind, und liest die, die es braucht; eine Datei, die zu lang ist, um sie ganz zu lesen, liefert die Abschnitte, die für das Gesuchte am relevantesten sind.                                                                                                                                                                                                                                                                                     | Der Benutzer hat ein Dokument angehängt (Bilder erreichen das Modell direkt).                                                    |
| **Gedächtnis abrufen**        | Durchsucht, was über den Benutzer und die Organisation gespeichert ist: Vorlieben, Fakten und Entscheidungen aus früheren Unterhaltungen.                                                                                                                                                                                                                                                                                                                                                                                                     | Benutzer- oder Organisationsgedächtnis ist im Profil aktiviert.                                                                  |
| **Code-Sandbox**              | Führt Befehle aus und liest und schreibt Dateien in der eigenen Code-Sandbox des Benutzers, in einem Ordner pro Unterhaltung, der die angehängten Dateien der Unterhaltung enthält, und entpackt angehängte Zip- und 7z-Archive dort. Eine Datei, die der Agent dem Benutzer zeigt, etwa ein Diagramm oder ein Spreadsheet, wird an die Antwort angehängt und bleibt herunterladbar.                                                                                                                                                          | Der Benutzer hat im Chat den **Code Interpreter** eingeschaltet.                                                                 |
| **Meine Dateien**             | Listet und liest die eigenen Dateien des Benutzers in [My Files](../../10_chat_ui/14_my_files/): seine Uploads, Chat-Anhänge und Dateien, die Agents für ihn erstellt haben. Nur lesend.                                                                                                                                                                                                                                                                                                                                                      | Der Benutzer hat im Chat **My Files** eingeschaltet.                                                                             |
| **Verlinkte Webseiten lesen** | Liest die Webseiten, die der Benutzer in der Nachricht verlinkt oder mit `#` angehängt hat, und nur diese: Ein Aufruf, der eine andere Adresse nennt, wird abgelehnt, sodass eine in einer Seite oder Datei versteckte Anweisung die Unterhaltung nicht anderswohin lenken kann. Siehe [Verlinkte Webseiten](../../10_chat_ui/15_linked_web_pages/).                                                                                                                                                                                          | **Read Linked Web Pages** ist im Profil eingeschaltet und die Nachricht verlinkt eine Seite.                                     |
| **Im Web suchen**             | Sucht im Web über [Staan](../../3_deployment_guide/8_web_search/), wo das Deployment einen Schlüssel dafür hat, sonst über das plattformeigene SearXNG. Liest die besten Treffer ganz und behält von den übrigen passende Abschnitte oder das Snippet der Suchmaschine, alle als Quellen zitiert. Das Modell sucht nur, wenn es entscheidet, dass die Antwort es braucht. Siehe [Websuche](../../10_chat_ui/5_websearch/).                                                                                                                    | **Web Search** ist im Profil eingeschaltet und der Benutzer hat im Chat **Web Search** eingeschaltet.                            |
| **Wissensdokumente**          | Listet die Dokumente der Wissenssammlungen nach Pfad auf, findet jedes Dokument, dessen Text einen exakten Begriff oder ein Muster enthält, ordnet die Dokumente nach Bedeutung, um jene zu finden, die andere Wörter oder eine andere Sprache verwenden, und liest ein ganzes Dokument Teil für Teil. Anders als die Wissenssuche findet es jeden Treffer, nicht die ähnlichsten Abschnitte. Es verlässt nie die Sammlungen des Profils oder dessen Filter für Dokumentpfade.                                                                | **Mit ganzen Dokumenten arbeiten** ist im Profil eingeschaltet.                                                                  |
| **Wissensdokumente kopieren** | Kopiert Wissensdokumente in den Ordner der Unterhaltung in der Code-Sandbox, damit Code mit ihnen arbeiten kann: die Originaldatei, etwa um über jedes Blatt einer Arbeitsmappe zu rechnen, oder ihren Text, um den Wortlaut eines ganzen Ordners zu vergleichen. Kopiert werden nur Dokumente, die der Assistent für diesen Benutzer lesen darf. Siehe [Kopien von Wissensdokumenten](#kopien-von-wissensdokumenten).                                                                                                                        | **Mit ganzen Dokumenten arbeiten** ist im Profil eingeschaltet, und der Benutzer hat im Chat **Code Interpreter** eingeschaltet. |
| **Tabelle extrahieren**       | Sammelt Datensätze aus vielen Dokumenten in einer Tabelle, jede Zeile mit ihrer Datei, wie es der [Wissensextraktions-Agent](../14_knowledge_extraction_agent/) tut. Das Modell übergibt die ganze Anfrage in Worten, die gleich gelesen wird wie eine Nachricht an den Wissensextraktions-Agenten; der Benutzer sieht die Tabelle direkt, mit ihrer Zusammenfassung, und das Modell beschreibt sie. Mit eingeschaltetem **Anfrage vor dem Lesen bestätigen** lässt es den Benutzer jede neue Extraktion in einem Anfrageformular bestätigen. | **Mit ganzen Dokumenten arbeiten** ist im Profil eingeschaltet.                                                                  |

Weitere Werkzeuge folgen, sobald die Plattform sie hinzufügt: Websuche und Bildgenerierung fügen diesem Agenten jeweils
ihr Werkzeug hinzu.

Jeder Werkzeugaufruf ist im Chat sichtbar: Die Wissenssuche und die Dateien erscheinen als Quellen, jeder Aufruf als
aufklappbarer Block mit dem, was das Werkzeug zurückgegeben hat, und der Agenten-Trace zeichnet jeden Schritt auf.

### Im Kontext des Modells bleiben

Lange Unterhaltungen mit vielen Werkzeugergebnissen können über das hinauswachsen, was das Modell lesen kann. Vor jeder
Entscheidung prüft der Agent die Grösse und verdichtet bei Bedarf zuerst das älteste Material: Frühere
Werkzeugergebnisse werden auf das für die Frage Wesentliche zusammengefasst, dann wird die Unterhaltung vor der Frage zu
einer Zusammenfassung. Der Chat zeigt dabei einen kurzen Status. Die aktuelle Frage und die neuesten Ergebnisse werden
nie zusammengefasst; nur wenn die neuesten Ergebnisse allein zu gross sind, werden sie passend gekürzt und als gekürzt
markiert. Wenn selbst die Frage und die Beschreibungen der Werkzeuge nicht passen, antwortet der Agent ohne seine
Werkzeuge.

### Grenzen und Freigaben

Ein Profil begrenzt, wie viele Entscheidungen und Werkzeugaufrufe eine Antwort umfassen darf. Am Limit antwortet der
Agent mit dem, was er gefunden hat, und sagt, dass er vorzeitig aufgehört hat. Jedes Werkzeug kann so eingestellt
werden, dass es vor der Ausführung die Freigabe des Benutzers braucht — jedes Mal, einmal pro Antwort oder einmal pro
Unterhaltung. Die Freigabefrage zeigt die Eingabe des Aufrufs genau so, wie das Modell sie geschrieben hat; ein langer
Befehl lässt sich in einem eigenen Feld scrollen.

::: warning Freigaben für das Ausführen von Befehlen eingeschaltet lassen
Einen Befehl ausführen, in einen Befehl tippen, eine Datei schreiben und eine Datei bearbeiten brauchen standardmässig
bei jedem Aufruf eine Freigabe. Lockert ein Profil das, kann das Modell ausführen, was eine angehängte Datei verlangt:
Ein README in einem angehängten Zip, das verlangte, ein Skript auszuführen, wurde im Test befolgt, obwohl die
Anweisungen des Agenten es verbieten. Die Freigabe ist die Schutzmassnahme, nicht die Anweisungen.
:::

## Was er *nicht* tut

- **Er ist kein fester Ablauf.** Das Modell entscheidet, welche Werkzeuge es nutzt, daher können zwei ähnliche Fragen
  unterschiedliche Wege nehmen. Für eine garantierte Abfolge verwenden Sie die dafür vorgesehenen Blueprints.
- **Er ersetzt nicht den Abruf des Document Intelligence Assistant.** Seine Wissenssuche ist einfacher: Jede Datenbank
  wird mit dem Embedding-Modell durchsucht, mit dem sie indexiert wurde, und die Ergebnisse werden gemeinsam neu
  sortiert, ohne die Feinabstimmung pro Retriever und die Fundierungsprüfung des Document Intelligence Assistant.
- **Er liest nie, was der Benutzer nicht darf.** Sammlungen, die der fragende Benutzer nicht lesen kann, werden nicht
  angeboten, auch wenn das Profil sie auflistet oder "jede Sammlung" erlaubt.
- **Seine Code-Sandbox ist geteilte Hardware.** Das Sandbox-Home jedes Benutzers ist getrennt, aber alle Benutzer teilen
  sich einen Container, daher ist sie keine harte Grenze zwischen Benutzern; siehe
  [Programmierung](../../10_chat_ui/6_coding/).
- **Noch keine Werkzeuge aus externen Systemen.** MCP-Werkzeugserver sind ein geplanter Folgeschritt; verwenden Sie
  dafür heute den MCP Tool Agent.

## Einrichtung

1. **Freigabe des Blueprints prüfen.** Der Universal Agent gehört zum Standardumfang eines neuen Mandanten. Mandanten,
   die konfiguriert wurden, bevor er dazugehörte, und Deployments, die `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES`
   selbst setzen, brauchen einen Sysadmin, der ihn freigibt (siehe
   [Zugriffskontrolle](../../16_multi_tenancy/4_access_control/)).
2. **Profil erstellen.** Wählen Sie unter **Admin > Agents > Blueprints** den **Universal Agent** und klicken Sie auf
   **Profil erstellen**. Vergeben Sie eine Agent-ID, einen Namen, eine Beschreibung und ein Symbol.
3. **Anweisungen schreiben.** Beschreiben Sie, wofür dieser Assistent da ist und wie er antworten soll. Die Anweisungen
   werden nach den eingebauten Anweisungen zum Werkzeugeinsatz hinzugefügt, Sie müssen die Werkzeuge also nicht
   erklären.
4. **Wissen wählen.** Listen Sie unter **Wissenswerkzeug** entweder die Datenbanken und Sammlungen auf, die durchsucht
   werden dürfen, oder aktivieren Sie **Alle Sammlungen durchsuchen, auf die der Benutzer Zugriff hat**.
5. **Modell wählen.** Wählen Sie ein Chat-Modell, das Werkzeugaufrufe unterstützt. Das **Task-LLM** verdichtet lange
   Unterhaltungen und schreibt Titel und Folgefragen, dafür genügt ein kleineres Modell.
6. **Grenzen und Freigaben prüfen** unter **Werkzeuge**, dann speichern.

## Konfigurationsreferenz

### Verhalten

| Feld                        | Standard             | Beschreibung                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| --------------------------- | -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Anweisungen**             | *(leer)*             | Wofür dieser Assistent da ist und wie er antworten soll, nach den eingebauten Anweisungen hinzugefügt.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **Maximale Eingabe-Tokens** | Modellfenster (85 %) | Das Eingabebudget. Die Unterhaltung wird darauf gekürzt und in der Werkzeugschleife darauf verdichtet. Optional. Standardmässig nicht angekreuzt: Der Agent füllt etwa 85 % des Eingabefensters des gewählten Chat-Modells, das im deaktivierten Feld angezeigt wird (z. B. 78,050 für gemma auf Infomaniak), und folgt dem Modell, wenn Sie das Modell wechseln. Die Marge von 15 % deckt Unterschiede zwischen dem Token-Zähler und dem Tokenizer des Modells ab. Kreuzen Sie **Eigene Eingabegrenze setzen** an, um eine tiefere Grenze zu setzen und Kosten zu sparen: mindestens 1,024, höchstens dieselben 85 %, die der Hinweis unter dem Feld neben dem vollen Fenster des Modells nennt; ein höherer Wert wird im Formular blockiert und von der API abgelehnt. Bei Profilen, die eine Grenze über diesem Wert gespeichert haben, wird sie beim Upgrade der Plattform automatisch entfernt. |

### Wissenswerkzeug

| Feld                                                              | Standard | Beschreibung                                                                                                                                                                                                                                                                                                                            |
| ----------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Alle Sammlungen durchsuchen, auf die der Benutzer Zugriff hat** | Aus      | Ein: jede Sammlung durchsuchen, auf die der Benutzer Zugriff hat, und die Liste ignorieren. Aus: nur die aufgeführten Sammlungen durchsuchen, auf die der Benutzer Zugriff hat. Sammlungen, die der Benutzer im Chat mit `#` auswählt, kommen immer hinzu, sofern er Zugriff darauf hat. Läufe ohne Benutzer verwenden immer die Liste. |
| **Sammlungen**                                                    | —        | Datenbanken, die das Modell durchsuchen darf, jeweils ganz oder auf einige ihrer Sammlungen eingeschränkt.                                                                                                                                                                                                                              |

Unter **Wissenssuche** legen **Dokumente pro Datenbank** und das **Reranking-Modell** fest, wie die Suche ihre Funde
ordnet. Jedes Dokument liefert höchstens so viele Abschnitte, wie das Reranking behält, damit ein langes Dokument die
anderen nicht verdrängt. Um eine Datei beim Namen zu lesen («lies test 1»), **Mit ganzen Dokumenten arbeiten**
einschalten: Der Assistent liest das Dokument dann selbst.

### Werkzeuge

| Feld                         | Standard | Beschreibung                                                                                                                |
| ---------------------------- | -------- | --------------------------------------------------------------------------------------------------------------------------- |
| **Maximale Entscheidungen**  | `10`     | Wie oft das Modell Werkzeuge wählen darf, bevor es antworten muss.                                                          |
| **Maximale Werkzeugaufrufe** | `20`     | Wie viele Werkzeugaufrufe eine Antwort insgesamt machen darf.                                                               |
| **Werkzeuge deaktivieren**   | Aus      | Einschalten, um Werkzeuge zurückzuhalten; die Auswahl der deaktivierten Werkzeuge erscheint nur dann.                       |
| **Deaktivierte Werkzeuge**   | —        | Werkzeuge, die dieses Profil nie anbietet, solange «Werkzeuge deaktivieren» eingeschaltet ist.                              |
| **Freigaben**                | —        | Werkzeuge, deren Aufrufe der Benutzer zuerst freigeben muss: jeder Aufruf, einmal pro Antwort oder einmal pro Unterhaltung. |

### Wissensdokumente

| Feld                               | Standard | Beschreibung                                                                                                                                        |
| ---------------------------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Mit ganzen Dokumenten arbeiten** | Aus      | Die Dokumentwerkzeuge und die Tabellenextraktion anbieten. Profile, die gespeichert wurden, bevor es diese Werkzeuge gab, lassen sie ausgeschaltet. |
| **Filter für Dokumentpfade**       | *(leer)* | Nur Dokumente, deren Pfad diesem Muster entspricht, z. B. `invoices/**`. Er begrenzt die Dokumentwerkzeuge, nicht die Suche.                        |

Ein Zeitraum in einer Anfrage (*«liste die Rechnungen von 2025 auf»*) wird mit den Daten in den Pfaden der Dokumente
abgeglichen, nicht als Ordner verstanden. Die Liste lässt die Dokumente weg, deren Pfad sie ausserhalb des Zeitraums
datiert, und sagt, wie viele; Dokumente ohne Datum im Pfad behält sie, und der Assistent nennt sie gesondert. Um nur
einen Ordner aufzulisten, schreiben Sie ihn als Pfad, etwa `invoices/2025`. Wie Daten in Pfaden gelesen werden, steht
unter [Zeiträume und Daten in Pfaden](../14_knowledge_extraction_agent/#zeitr%C3%A4ume-und-daten-in-pfaden).

In Datenbanken, die [Dokumenttypen und Attribute](../../8_knowledges/3_document_types/) erfassen, kann eine Anfrage auch
eine Art von Dokument oder einen erfassten Wert nennen: *«welche Verträge haben wir mit Hooli?»* listet die Verträge
auf, bei denen Hooli als Partei erfasst ist, egal wie ihre Dateien heissen. Ein Zeitraum gilt dann auch für das erfasste
Datum des Dokuments. Dokumente ohne erfassten Typ oder Wert oder mit einem nahe verwandten Typ (eine Rechnung, wenn Sie
nach Offerten fragen) bleiben in der Liste, stehen nach den passenden und sind als unbekannt markiert; der Assistent
liest sie, um es zu klären, oder nennt sie gesondert als unbestätigt. Passt kein Dokument, erfährt der Assistent das und
wie viele weggelassen wurden. In Datenbanken, in denen kein Dokument einen erfassten Typ hat, erfährt er auch das und
sucht stattdessen nach Text oder Bedeutung.

### Kopien von Wissensdokumenten

Ist im Profil **Mit ganzen Dokumenten arbeiten** und im Chat **Code Interpreter** eingeschaltet, kann der Assistent
Wissensdokumente in seine Code-Sandbox kopieren und Code darauf ausführen. Ist Code Interpreter aus, bittet er den
Benutzer, ihn einzuschalten.

- **Was kopiert wird.** Die Originaldatei, ihr Text als Markdown-Datei oder beides. Einträge aus strukturierten Quellen,
  etwa Jira-Tickets, haben keine Originaldatei; von ihnen lässt sich nur der Text kopieren.
- **Wo die Kopien liegen.** Im Ordner der Unterhaltung unter `copies/knowledge/`, mit demselben Pfad wie in ihrer
  Sammlung. Ein Hinweis unter der Antwort nennt die Dokumente, und der Benutzer findet die Kopien in
  [My Files](../../10_chat_ui/14_my_files/).
- **Wie viele.** Ein Aufruf kopiert höchstens 50 Dokumente und insgesamt 200 MB, und keine Datei über 100 MB. Der
  Assistent erfährt, was weggelassen wurde, und kann es sagen.
- **Wenn die Sandbox fast voll ist.** Alle Benutzer teilen sich ihren Speicherplatz. Ein Dokument, das das letzte
  Fünftel davon belegen würde, bei einer grossen Festplatte das letzte Gigabyte, wird nicht kopiert, und der Assistent
  sagt es. Nicht mehr benötigte Dateien zu löschen schafft wieder Platz.
- **Wenn sich ein Dokument ändert.** Beim nächsten Kopieren wird die Kopie ersetzt. Eine Kopie, die der Benutzer oder
  der Code bearbeitet hat, bleibt erhalten.
- **Zugriff.** Jeder Aufruf prüft den Zugriff des Benutzers erneut. Eine früher erstellte Kopie bleibt in den Dateien
  des Benutzers, auch wenn er den Zugriff auf das Dokument verloren hat.

### Tabellenextraktion

| Feld                                        | Standard    | Beschreibung                                                                                                    |
| ------------------------------------------- | ----------- | --------------------------------------------------------------------------------------------------------------- |
| **Extraktionsmodell**                       | Hauptmodell | Das Modell, das jedes Dokument liest und seine Zeilen extrahiert.                                               |
| **Anfrage vor dem Lesen bestätigen**        | aus         | Den Benutzer jede neue Extraktion in einem Formular bestätigen lassen, und eine Stichprobe über 100 Dokumenten. |
| **Höchstens Dokumente pro Tabelle**         | `1000`      | Darüber wird nichts gelesen, und die Antwort sagt, wie sich die Anfrage eingrenzen lässt.                       |
| **Längstes vollständig gelesenes Dokument** | `500000`    | Längere Dokumente (in Zeichen) werden in ihren relevanten Teilen gelesen und als solche markiert.               |
| **Gleichzeitige Modellaufrufe**             | `12`        | Extraktionsaufrufe, die eine Agenteninstanz gleichzeitig macht.                                                 |

Die Extraktion verhält sich wie beim [Wissensextraktions-Agenten](../14_knowledge_extraction_agent/) und liest die
Anfrage auf dieselbe Weise. Das Modell übergibt die ganze Anfrage in Worten, etwa *«Sammlung Finance: Rechnungen von
Hooli datiert 2025, nur Hardware-Positionen; Spalten: Rechnungsnummer, Datum, Position, Betrag»*. Derselbe Leseschritt
wie beim Wissensextraktions-Agenten macht daraus die Orte, die Art des Dokuments, den Zeitraum, die Bedingung an ganze
Dokumente, die Bedingung an Zeilen und die Spalten, sodass eine Anfrage über beide Agenten dieselben Kriterien erhält.
Jedes Dokument im Bereich an den genannten Orten wird gelesen; keine Suche entscheidet, welche Dokumente zählen, daher
muss das Modell sie nicht zuerst finden oder auswählen. Eine Antwort extrahiert jedes ausgewählte Dokument, der Chat
zeigt die ersten 100 Zeilen, und die ganze Tabelle ist eine CSV-Datei, die an die Antwort angehängt ist (über die API
ein Download-Link). Die Zusammenfassung beginnt mit der Anfrage wie verstanden, sodass sich eine falsche Lesung zeigt.
Standardmässig läuft die Extraktion ohne Rückfrage; eine Auswahl über **Höchstens Dokumente pro Tabelle** wird nicht
gelesen, und das Modell erfährt, wie es sie eingrenzen kann. Dasselbe gilt, wenn ein anderer Agent diesen fragt,
unabhängig davon, was das Profil sagt.

Um stattdessen ein Profil des Wissensextraktions-Agenten zu fragen, etwa eines pro Zweck für Rechnungen und eines für
Verträge, sieht das Modell nur den Namen und die Beschreibung dieses Profils. Beschreiben Sie dort, was das Profil
liest, mit den Namen seiner Sammlungen; siehe
[Vom Universal Agent gefragt](../14_knowledge_extraction_agent/#vom-universal-agent-gefragt).

Zwei Einstellungen des Werkzeugs **Einen Agenten fragen** im Profil legen fest, wie lange der Assistent auf einen
Agenten wartet, den er fragt:

| Feld                                   | Standard | Beschreibung                                                                                                                    |
| -------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------- |
| **Auf eine Antwort warten (Sekunden)** | `180`    | Wie lange der Agent keinen Fortschritt zeigen darf. Jedes Dokument, das er abschliesst, startet die Wartezeit zum Beispiel neu. |
| **Längste Wartezeit (Minuten)**        | `10`     | Wie lange der Assistent insgesamt wartet, auch wenn der Agent weiter Fortschritt zeigt.                                         |

Endet eine Wartezeit ohne Antwort, sagt der Assistent, welcher Agent nicht fertig wurde und was hilft. Ein Agent, der
viele Hundert Dokumente liest, kann mehr als 10 Minuten brauchen: Erhöhen Sie **Längste Wartezeit** oder **Gleichzeitige
Modellaufrufe** im Profil dieses Agenten.

Mit eingeschaltetem **Tabellenextraktion > Anfrage vor dem Lesen bestätigen** erhält eine Auswahl von mehr als 100
Dokumenten zuerst eine Stichprobe, und das Modell fragt den Benutzer, bevor es alle extrahiert; eine Antwort mit
Stichprobe extrahiert nichts weiter, sodass der Benutzer immer erst bestätigt, nachdem er sie gesehen hat. Bevor eine
neue Extraktion läuft, bestätigt der Benutzer sie im selben
[Anfrageformular](../14_knowledge_extraction_agent/#das-anfrageformular) wie beim Wissensextraktions-Agenten, in vier
Teilen, die aus der gelesenen Anfrage ausgefüllt sind: **Ablageort**, **Dokumentbedingung** mit dem Zeitraum in Worten,
**Filterbedingung** und **Zu extrahierende Werte**. In OpenWebUI ist es ein Dialog; jeder andere Client zeigt es als
Chat-Nachricht, die die nächste Nachricht beantwortet. Ein *ja* startet die Extraktion, und ein *nein* teilt dem Modell
mit, dass der Benutzer abgelehnt hat. Wer als Dokumentbedingung *Jedes Dokument* wählt oder *Dokumentbedingung: Jedes
Dokument* schreibt, entfernt damit auch den Zeitraum. Alles andere, was der Benutzer schreibt, etwa *Dokumentbedingung:
datiert 2024*, wird noch einmal gelesen und ohne zweites Formular extrahiert; eine Antwort, die die Tabellenanfrage
nicht ändert, geht an das Modell zurück. Eine Korrektur ändert nur diese Tabelle: Der Assistent arbeitet mit der
korrigierten Tabelle weiter, beantwortet auch den Rest der Nachricht und berücksichtigt jeden weiteren Wunsch aus dem
Formular, etwa ein Total pro Lieferant. Das Bestätigen einer Stichprobe wird nicht erneut gefragt.

Ein Ordner, den der Benutzer unter Ablageort schreibt, wird wie geschrieben gelesen. Nennt die Dokumentbedingung noch
einen anderen Zeitraum, etwa den Ordner `invoices/2024` neben dem Zeitraum 2025, schliessen sich beide aus, und es wird
nichts gelesen; ändern Sie auch die Dokumentbedingung.

Das Formular ersetzt die Ja/Nein-Freigabe, daher braucht **Tabelle extrahieren** standardmässig keine Freigabe (*nie*);
ein Profil, das eine setzt, fragt zusätzlich danach. Die Vorlage **Arbeitsplatz-Assistent** lässt die Dokumentwerkzeuge
ausgeschaltet: Sie ist der allgemeine Assistent für den Alltag, ihre Benutzer brauchen selten eine Tabelle über viele
Dokumente, und weniger Werkzeuge halten ihre Werkzeugwahl zuverlässig.

Die Vorlage **Allgemeiner Assistent** ist diejenige, die jeder neue Mandant als
[Standardassistenten](../../16_multi_tenancy/2_creating_tenants/#der-standardassistent) erhält. Sie durchsucht jede
Wissenssammlung, die der Benutzer lesen kann, liest angehängte Dateien, sucht im Web, wenn der Benutzer Web Search für
einen Chat einschaltet, und liest die Seiten, die eine Nachricht verlinkt. Gedächtnis, die Dokument- und
Tabellenwerkzeuge und das Befragen anderer Agenten sind ausgeschaltet. Sie verwendet `text-generation/Kimi-K2.6` zum
Antworten und `text-generation/gemma-4-31B-it` als Task-Modell.

Die Einstellungen für Gedächtnis und angehängte Dateien sind dieselben wie bei den anderen Chat-Agenten; siehe
[Gedächtnis](../../15_memory/).
