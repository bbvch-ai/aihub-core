---
title: Ereignisreferenz
source_sha: f8e2935655ebbd9d734a62d065d5ca20feec1d10c330eff3d47808dff59c1d97
---

# Ereignisreferenz

Diese Seite bietet eine vollständige Referenz zur Ereignishierarchie, zur Auswahl des richtigen Basisereignisses und
einen Katalog aller verfügbaren Ereignisse.

## Steuer-, Anzeige- und kombinierte Ereignisse

Das Framework unterscheidet zwischen Ereigniskategorien basierend auf deren Auswirkung auf den Workflow:

| Kategorie                 | Basisklasse              | Löst Dispatcher aus | Anwendungsfall                                             |
| :------------------------ | :----------------------- | :------------------ | :--------------------------------------------------------- |
| **Steuerung**             | `ControlEvent`           | Ja                  | Workflow-Statusübergänge, Schrittabhängigkeiten            |
| **Anzeige**               | `DisplayEvent`           | Nein                | UI-Updates, Streaming-Ausgabe, Observability               |
| **Steuerung und Anzeige** | `ControlAndDisplayEvent` | Ja                  | Beides: treibt Workflow voran UND wird in der UI angezeigt |

**Steuerereignisse** (Control events) beeinflussen den Kontrollfluss des Workflows. Wenn ein `ControlEvent`
veröffentlicht wird, evaluiert der Dispatcher alle Schritte, um festzustellen, ob neue Schritte ausgeführt werden
sollen. Nur `ControlEvent`-Typen (oder Unterklassen) können Schritt-Eingabeanforderungen erfüllen.

**Anzeigeereignisse** (Display events) lösen den Dispatcher nicht aus. Verwenden Sie diese für hochfrequente Updates,
die in der UI erscheinen sollen, aber keine erneute Schrittauswertung verursachen dürfen. Eine gestreamte LLM-Antwort
kann Hunderte von `ChunkEvent`-Instanzen pro Minute emittieren; würde man diese zu Steuerereignissen machen, würde dies
zu unnötigem Dispatcher-Overhead führen.

**Kombinierte Ereignisse** (Combined events) benötigen beide Verhaltensweisen – sie beeinflussen den Workflow UND
erscheinen in der UI. Die meisten semantischen Ereignisse (`LLMEvent`, `RetrieverEvent` usw.) erben von
`ControlAndDisplayEvent`.

**Protokollereignisse sind kombinierte Ereignisse.** Aufrufe zwischen Schritten und Capabilities, etwa die Anfrage an
eine Capability und ihr Ergebnis oder eine Entscheidung der Tool-Schleife, gehören zum Protokoll, und wer als Admin
einen Run liest, muss sie sehen. Der Ereignisverlauf listet nur Anzeigeereignisse, deshalb erben diese von
`ControlAndDisplayEvent` und geben sich einen `_display_name` und eine `_display_description`. Die Beschreibung ist eine
kurze Fortschrittsangabe ("Erinnerungen abrufen"), da Chat-Clients wie OpenWebUI sie als Live-Status zeigen, während der
Agent arbeitet. Jedes hat ausserdem eine Komponente im Ereignisverlauf der Admin-UI. Verwenden Sie einfaches
`ControlEvent` für interne Buchführung, die kein Leser braucht. Nur die JetStream-Kopie des Dispatchers löst Schritte
aus; die Anzeigekopie geht über NATS Core hinaus und löst nie etwas erneut aus.

```python
from swiss_ai_hub.core.events.control.control_event import ControlEvent
from swiss_ai_hub.core.events.display.display_event import DisplayEvent
from swiss_ai_hub.core.events.control_and_display_event import ControlAndDisplayEvent

# Control event: triggers dispatcher, can satisfy step dependencies
class AnalysisCompleteEvent(ControlEvent):
    summary: str

# Display event: does NOT trigger dispatcher, UI-only
class ProgressUpdateEvent(DisplayEvent):
    percent_complete: float
    status_message: str

# Combined: triggers dispatcher AND displays in UI
class RetrieveEvent(ControlAndDisplayEvent):
    nodes: list[IngestedNode]
```

## Ereignisse als Fluss-Carrier

Ereignisse dienen zwei unterschiedlichen Zwecken:

1. **Datenträger:** Transportieren von Werten zwischen Schritten
2. **Flussträger:** Steuern der Ausführungsreihenfolge unabhängig von Daten

Ein Schritt kann von einem Ereignis abhängen, um ausschliesslich die Ausführungsreihenfolge sicherzustellen, ohne Daten
von diesem zu benötigen:

```python
class PathA(ControlEvent):
    pass  # No fields — pure flow control

class PathB(ControlEvent):
    pass

@step()
async def decide(self, event: StartEvent) -> PathA | PathB:
    if condition():
        return PathA()
    return PathB()

@step()
async def handle_path_a(self, _: PathA) -> StopEvent:
    # Underscore signals: "I need this event for flow control, not data"
    return StopEvent()
```

Die Konvention `_: EventType` weist auf eine Abhängigkeit von der Existenz eines Ereignisses und nicht von dessen Inhalt
hin. Dieses Muster ist wesentlich für:

- **Bedingte Verzweigung:** Unterschiedliche Schritte werden basierend auf dem emittierten Ereignistyp ausgeführt.
- **Sequenzierung:** Sicherstellen, dass Schritt B auf Schritt A wartet, ohne die Ausgabedaten von A zu benötigen.
- **Synchronisationsbarrieren:** Warten auf ein Signal, dass die Arbeit abgeschlossen ist.

## Ereignishierarchie

```
BaseEvent
├── ControlEvent                    # Triggers dispatcher
│   ├── StartEvent                  # Workflow entry points
│   │   └── UserMessageEvent        # User-initiated workflow
│   ├── StopEvent                   # Workflow termination
│   └── ExceptionEvent              # Error signaling
│
├── DisplayEvent                    # UI-only, no dispatcher trigger
│   ├── ChunkEvent                  # Streaming text chunks
│   ├── ThoughtEvent                # Agent reasoning display
│   └── CostEvent                   # Cost tracking display
│       └── LLMCostEvent            # LLM-specific costs
│
├── ControlAndDisplayEvent          # Both behaviors
│   ├── SemanticEvent               # OpenInference-compatible (OTEL/Phoenix/Langfuse)
│   │   ├── LLMEvent                # LLM invocation
│   │   │   └── LLMStopEvent        # Terminal LLM response
│   │   ├── RetrieverEvent          # Document retrieval
│   │   ├── RerankerEvent           # Result reranking
│   │   ├── EmbeddingEvent          # Embedding generation
│   │   ├── ToolEvent               # Tool invocation
│   │   ├── GuardEvent              # Guardrail evaluation
│   │   ├── ChainEvent              # Chain execution
│   │   └── AgentEvent              # Agent invocation
│   │
│   ├── HumanInTheLoopRequestEvent  # HITL requests
│   ├── HumanInTheLoopResponseEvent # HITL responses
│   ├── AgentInTheLoopRequestEvent  # AITL delegation
│   ├── AgentInTheLoopResponseEvent # AITL results
│   ├── BotInTheLoopRequestEvent    # BITL Teams/Slack requests
│   ├── BotInTheLoopResponseEvent   # BITL responses
│   │
│   ├── BaseRetrieveMemoryEvent     # Memory retrieval
│   │   ├── RetrieveUserMemoryEvent
│   │   └── RetrieveOrganizationMemoryEvent
│   ├── BaseStoreMemoryEvent        # Memory persistence
│   │   ├── StoreUserMemoryEvent
│   │   └── StoreOrganizationMemoryEvent
│   │
│   └── RouterEvent                 # LLM routing decisions
```

## Auswahl des richtigen Basisereignisses

Wenn Sie ein benutzerdefiniertes Ereignis erstellen, erben Sie von der spezifischsten anwendbaren Basisklasse:

| Wenn Ihr Ereignis darstellt...            | Erben Sie von                                                 | Vorteile                                           |
| :---------------------------------------- | :------------------------------------------------------------ | :------------------------------------------------- |
| Workflow-Startbedingung                   | `StartEvent`                                                  | Als Einstiegspunkt erkannt                         |
| Benutzernachricht, die Workflow initiiert | `UserMessageEvent`                                            | Chat-Verlauf, Locale, Benutzeridentität            |
| Workflow-Beendigung                       | `StopEvent`                                                   | Signalisiert Abschluss                             |
| Fehler/Fehlschlag                         | `ExceptionEvent`                                              | Fehlerbehandlungsmuster                            |
| LLM-Aufrufergebnis                        | `LLMEvent`                                                    | Token-Zähler, Nachrichten, OpenInference-Spans     |
| Terminale LLM-Antwort                     | `LLMStopEvent`                                                | Kombiniert LLM-Daten mit Workflow-Beendigung       |
| Dokumentenabruf                           | `RetrieverEvent`                                              | Abgerufene Nodes, OpenInference-Spans              |
| Reranking-Operation                       | `RerankerEvent`                                               | Eingabe-/Ausgabe-Nodes, OpenInference-Spans        |
| Embedding-Generierung                     | `EmbeddingEvent`                                              | Vektoren, Modellinformationen, OpenInference-Spans |
| Tool-/Funktionsaufruf                     | `ToolEvent`                                                   | Tool-Name, Parameter, OpenInference-Spans          |
| Guardrail-Prüfung                         | `GuardEvent`                                                  | Guard-Ergebnis, OpenInference-Spans                |
| Menschliche Genehmigung benötigt          | `HumanInTheLoopRequestEvent`                                  | Workflow-Aussetzung, UI-Eingabeaufforderung        |
| Agenten-Delegation                        | `AgentInTheLoopRequestEvent`                                  | Cross-Agent-Kommunikation                          |
| Speicherabruf                             | `RetrieveUserMemoryEvent` / `RetrieveOrganizationMemoryEvent` | Speicher-Suchergebnisse                            |
| Speicherspeicherung                       | `StoreUserMemoryEvent` / `StoreOrganizationMemoryEvent`       | Speicherbestätigung                                |
| Streaming-Text-Chunk                      | `ChunkEvent`                                                  | Echtzeit-UI-Updates (nur Anzeige)                  |
| Agenten-Gedanke/Argumentation             | `ThoughtEvent`                                                | Transparenzanzeige (nur Anzeige)                   |
| Kosteninformationen                       | `LLMCostEvent`                                                | Token-Nutzung, Preisgestaltung (nur Anzeige)       |
| Generischer Workflow-Status               | `ControlAndDisplayEvent`                                      | Löst Dispatcher + UI-Anzeige aus                   |
| Generisches UI-Update                     | `DisplayEvent`                                                | Nur UI, kein Dispatcher-Overhead                   |

## Semantische Ereignisse und OpenInference

`SemanticEvent`-Unterklassen implementieren die Methode `to_semantic_convention()`, die Attribute erzeugt, die mit der
[OpenInference-Spezifikation](https://github.com/Arize-ai/openinference) kompatibel sind. Dies ermöglicht die
Integration mit:

- **Arize Phoenix:** Trace-Visualisierung und Debugging
- **Langfuse:** LLM-Observability und -Analysen
- **Jedem OpenTelemetry-kompatiblen System:** Standard-Span-Attribute

```python
from swiss_ai_hub.core.events.semantic import RetrieverEvent

# RetrieverEvent automatically exports OpenInference attributes:
# - openinference.span.kind: "RETRIEVER"
# - retrieval.documents.{i}.document.id
# - retrieval.documents.{i}.document.content
# - retrieval.documents.{i}.document.score

event = RetrieverEvent.from_nodes(retrieved_nodes)
otel_attributes = event.to_semantic_convention()
```

Beim Erstellen von Agents, die Observability benötigen, bevorzugen Sie semantische Ereignisse gegenüber generischen
`ControlAndDisplayEvent`:

```python
# Preferred: semantic event for observability
from swiss_ai_hub.core.events.semantic import RetrieverEvent

@step()
async def retrieve(self, event: UserMessageEvent) -> RetrieverEvent:
    nodes = await retriever.retrieve(event.user_query)
    return RetrieverEvent.from_nodes(nodes)  # OpenInference-compatible

# Discouraged: generic event loses observability benefits
class MyRetrieveEvent(ControlAndDisplayEvent):
    nodes: list[NodeWithScore]  # No OpenInference integration
```

## Referenz der verfügbaren Ereignisse

### Steuerereignisse (lösen Dispatcher aus)

| Ereignis         | Modul                              | Zweck                                 |
| :--------------- | :--------------------------------- | :------------------------------------ |
| `ControlEvent`   | `control.ControlEvent`             | Basisklasse für alle Steuerereignisse |
| `StartEvent`     | `control.start.StartEvent`         | Workflow-Einstiegspunkt               |
| `StopEvent`      | `control.stop.StopEvent`           | Workflow-Beendigung                   |
| `ExceptionEvent` | `control.exception.ExceptionEvent` | Fehler-Signalisierung                 |

### Anzeigeereignisse (nur UI)

| Ereignis       | Modul                  | Zweck                                 |
| :------------- | :--------------------- | :------------------------------------ |
| `DisplayEvent` | `display.DisplayEvent` | Basisklasse für Anzeigeereignisse     |
| `ChunkEvent`   | `display.ChunkEvent`   | Streaming-Textausgabe                 |
| `ThoughtEvent` | `display.ThoughtEvent` | Transparenz der Agenten-Argumentation |
| `NoticeEvent`  | `display.NoticeEvent`  | Ein Hinweis neben der Antwort         |
| `CostEvent`    | `cost.CostEvent`       | Kostenverfolgung Basis                |
| `LLMCostEvent` | `cost.LLMCostEvent`    | LLM-Token-/Kostenberichterstattung    |

Ein Hinweis, den der Benutzer dazu lesen muss, wie eine Antwort zustande kam (Wissen, das mangels Zugriff ausgelassen
wurde, ein unlesbarer Anhang oder eine unlesbare Seite, Anonymisierung, eine Werkzeugschleife, die an ihrer Grenze
stoppte), ist ein `NoticeEvent`, gesendet mit
`EventDisplayer.display_notice(kind, message, items=..., severity=..., hint=...)`. Schreiben Sie ihn nie als
`ChunkEvent`: Jeder Chat-Client zeigt einen Hinweis getrennt von der Antwort (eine Karte unter der Antwort in OpenWebUI,
ein Warnungs-Container in Teams, ein Kontextblock in Slack, `aihub_notices` in der OpenAI-kompatiblen API), während ein
Chunk sich wie die Antwort des Modells liest. Siehe ADR `2026_12_18_notices_shown_apart_from_the_answer`.

Ein Agent, den ein aufrufender Agent fragen kann, behält auf seinem Stop-Ereignis, was seine Hinweise sagten:
`LLMStopEvent.notes` (und damit `RefusalStopEvent.notes`) enthält die Sätze in der Sprache des Laufs. Clients zeigen sie
nie, da die Karten das schon getan haben. `answer_text()` gibt nur die Antwort zurück, wie bei jedem anderen
Stop-Ereignis; Code, der die Hinweise braucht, liest `notes`. Ein aufrufendes Modell erhält sie von `AgentTools` als
sein Werkzeugergebnis, gekennzeichnet als seinem eigenen Benutzer noch nicht gezeigt, ausser nach einer Antwort in einem
Antwortschema, die es nur als ihr JSON erhält.

### Semantische Ereignisse (OpenInference-kompatibel)

| Ereignis         | Modul                               | OpenInference Span-Typ |
| :--------------- | :---------------------------------- | :--------------------- |
| `SemanticEvent`  | `semantic.SemanticEvent`            | Basisklasse (abstrakt) |
| `LLMEvent`       | `semantic.llm.LLMEvent`             | `LLM`                  |
| `LLMStopEvent`   | `semantic.llm.LLMStopEvent`         | `LLM` (terminal)       |
| `RetrieverEvent` | `semantic.retriever.RetrieverEvent` | `RETRIEVER`            |
| `RerankerEvent`  | `semantic.reranker.RerankerEvent`   | `RERANKER`             |
| `EmbeddingEvent` | `semantic.embedding.EmbeddingEvent` | `EMBEDDING`            |
| `ToolEvent`      | `semantic.tool.ToolEvent`           | `TOOL`                 |
| `GuardEvent`     | `semantic.guard.GuardEvent`         | `GUARDRAIL`            |
| `ChainEvent`     | `semantic.chain.ChainEvent`         | `CHAIN`                |
| `AgentEvent`     | `semantic.agent.AgentEvent`         | `AGENT`                |

### Interaktionsereignisse

| Ereignis                                 | Modul                         | Zweck                                                             |
| :--------------------------------------- | :---------------------------- | :---------------------------------------------------------------- |
| `UserMessageEvent`                       | `user.UserMessageEvent`       | Benutzerinitiierter Workflow-Start                                |
| `HumanInTheLoopRequestEvent`             | `human_in_the_loop.request`   | Basisklasse für HITL-Anfragen                                     |
| `HumanInTheLoopInputRequestEvent`        | `human_in_the_loop.request`   | Popup mit Texteingabefeld                                         |
| `HumanInTheLoopConfirmationRequestEvent` | `human_in_the_loop.request`   | Ja/Nein-Schaltflächenauswahl                                      |
| `HumanInTheLoopChatRequestEvent`         | `human_in_the_loop.request`   | Chat-Nachricht (Fallback)                                         |
| `HumanInTheLoopQuestionsRequestEvent`    | `human_in_the_loop.request`   | Bis zu 6 Auswahlfragen: Dialog in OpenWebUI, sonst Chat-Nachricht |
| `HumanInTheLoopResponseEvent`            | `human_in_the_loop.response`  | Basisklasse für HITL-Antworten                                    |
| `AgentInTheLoopRequestEvent`             | `agent_in_the_loop.request`   | An einen anderen Agenten delegieren                               |
| `AgentInTheLoopResponseEvent`            | `agent_in_the_loop.response`  | Ergebnis des delegierten Agenten                                  |
| `AgentInTheLoopExceptionEvent`           | `agent_in_the_loop.exception` | Fehler des delegierten Agenten                                    |
| `BotInTheLoopRequestEvent`               | `bot_in_the_loop.request`     | Nachricht an Teams/Slack-Kanal senden                             |
| `BotInTheLoopResponseEvent`              | `bot_in_the_loop.response`    | Antwort von Teams/Slack-Benutzer                                  |

**HITL-Hilfsklassen** (keine Ereignisse, sondern Workflow-Dienstprogramme):

| Helfer                       | UI-Verhalten                                              |
| :--------------------------- | :-------------------------------------------------------- |
| `HumanInTheLoopInput`        | Popup-Dialog für die freie Texteingabe                    |
| `HumanInTheLoopConfirmation` | Ja/Nein-Schaltflächenauswahl                              |
| `HumanInTheLoopChat`         | Nachricht im Chat-Stream (Fallback für einfache UIs/APIs) |

### Speicherereignisse

| Ereignis                          | Modul             | Zweck                                     |
| :-------------------------------- | :---------------- | :---------------------------------------- |
| `BaseRetrieveMemoryEvent`         | `memory.retrieve` | Basis für Speicherabruf                   |
| `RetrieveUserMemoryEvent`         | `memory.retrieve` | Benutzerbezogener Speicherabruf           |
| `RetrieveOrganizationMemoryEvent` | `memory.retrieve` | Organisationsbezogener Speicherabruf      |
| `BaseStoreMemoryEvent`            | `memory.store`    | Basis für Speicherspeicherung             |
| `StoreUserMemoryEvent`            | `memory.store`    | Benutzerbezogene Speicherspeicherung      |
| `StoreOrganizationMemoryEvent`    | `memory.store`    | Organisationsbezogene Speicherspeicherung |
| `AddMemoryToChatHistoryEvent`     | `memory.history`  | Erweiterter Chatverlauf                   |

### Guard-Ereignisse

| Ereignis                         | Modul                       | Zweck                                 |
| :------------------------------- | :-------------------------- | :------------------------------------ |
| `GuardAcceptEvent`               | `guard.GuardAcceptEvent`    | Guard akzeptiert                      |
| `GuardRejectionEvent`            | `guard.GuardRejectionEvent` | Guard abgelehnt                       |
| `AgentSuitabilityAcceptEvent`    | `guard`                     | Agent kann Anfrage bearbeiten         |
| `AgentSuitabilityRejectEvent`    | `guard`                     | Agent kann Anfrage nicht bearbeiten   |
| `ContextSufficientAcceptEvent`   | `guard`                     | Ausreichender Kontext verfügbar       |
| `ContextInsufficientRejectEvent` | `guard`                     | Unzureichender Kontext                |
| `SensitiveInfoAcceptEvent`       | `guard`                     | Keine sensiblen Informationen erkannt |
| `SensitiveInfoRejectEvent`       | `guard`                     | Sensible Informationen erkannt        |

### Capability-Ereignisse

Anfragen und Ergebnisse der Capabilities, die jeder Chat-Blueprint aufruft (siehe die Capabilities des Agent-SDK). Alle
sind `ControlAndDisplayEvent`s, sofern nicht anders vermerkt.

| Ereignis                          | Modul                            | Zweck                                                                              |
| --------------------------------- | -------------------------------- | ---------------------------------------------------------------------------------- |
| `ContextualizeConversationEvent`  | `conversation`                   | Fragt nach der Anfrage des Zuges, der Meta-Fragen-Prüfung und dem Titel            |
| `ConversationContextualizedEvent` | `conversation`                   | Der gekürzte Verlauf und die Anfrage, für die der Zug beantwortet wird             |
| `ComposeContextEvent`             | `conversation`                   | Fragt nach dem Prompt mit eingefügten Kontextblöcken                               |
| `ContextComposedEvent`            | `conversation`                   | Der Verlauf, den das Modell erhält, innerhalb des Eingabebudgets                   |
| `CompleteConversationEvent`       | `conversation`                   | Beendet den Zug: Folgefragen, dann das Stop-Ereignis                               |
| `NotAMetaQuestionEvent`           | `self_awareness`                 | Die Nachricht ist eine normale Anfrage; gibt die Einstiegsschritte frei            |
| `RecallMemoryEvent`               | `memory.recall`                  | Fragt nach den für eine Anfrage relevanten Benutzer- und Organisationserinnerungen |
| `MemoryRecalledEvent`             | `memory.recall`                  | Ein Block pro Erinnerungsbereich                                                   |
| `MemoryStorageRequestedEvent`     | `memory.request`                 | Startet den eigenen Run des Erinnerungsschreibers, ohne darauf zu warten           |
| `SearchKnowledgeEvent`            | `knowledge`                      | Fragt nach den besten Abschnitten der referenzierten Sammlungen für eine Anfrage   |
| `KnowledgeSearchedEvent`          | `knowledge`                      | Der gefundene Block und seine Abschnitte, als Quellen aufgeführt                   |
| `ReadAttachedFilesEvent`          | `attached_file`                  | Fragt nach den Dateien der Nachricht, passend zum verbleibenden Platz              |
| `AttachedFilesReadEvent`          | `attached_file`                  | Die Inhalte der Dateien als ein Kontextblock                                       |
| `AttachedFileEvent`               | `attached_file` (`DisplayEvent`) | Eine Datei: der Text, den das Modell erhielt, ihr Status und ihre Zitations-ID     |
| `KnowledgeDocumentReadEvent`      | `knowledge` (`DisplayEvent`)     | Ein Teil, den ein Dokument-Tool las, als Quelle mit seiner Zitations-ID aufgeführt |

### Tool-Schleifen-Ereignisse

Das Modell entscheidet, welche Tools es verwendet, bis es fertig ist. Alle sind `ControlAndDisplayEvent`s, sofern nicht
anders vermerkt. Der Zustand der Schleife reist auf diesen Ereignissen mit, sodass der Verlauf jede Iteration zeigt.

| Ereignis                    | Modul                        | Zweck                                                                                 |
| --------------------------- | ---------------------------- | ------------------------------------------------------------------------------------- |
| `RunToolLoopEvent`          | `tool_loop`                  | Lässt die Schleife ein Tool-Set ausführen, antwortend oder Kontext sammelnd           |
| `ToolLoopIterationEvent`    | `tool_loop`                  | Das Modell ist mit Entscheiden an der Reihe, einmal pro Iteration                     |
| `ToolCallsDecidedEvent`     | `tool_loop`                  | Die Tools, die das Modell in dieser Iteration gewählt hat                             |
| `ToolCallApprovedEvent`     | `tool_loop`                  | Ein Aufruf, der nach einer allfälligen Freigabe ausgeführt werden darf                |
| `ToolResultEvent`           | `tool_loop`                  | Das Ergebnis eines Aufrufs, im Block des Tools im Chat angezeigt                      |
| `ToolLoopFinishedEvent`     | `tool_loop`                  | Die Antwort (antwortend) oder der gesammelte Kontext (sammelnd)                       |
| `ToolLoopStatusEvent`       | `tool_loop` (`DisplayEvent`) | Was die Schleife tut, während sie im Hintergrund sammelt                              |
| `ToolLoopCondensedEvent`    | `tool_loop` (`DisplayEvent`) | Frühere Ergebnisse oder Züge, verdichtet, damit sie in den Kontext des Modells passen |
| `ToolApprovalRequestEvent`  | `tool_loop`                  | Eine Ja/Nein-Bestätigung, bevor ein Tool läuft (eine HITL-Anfrage)                    |
| `ToolApprovalResponseEvent` | `tool_loop`                  | Die Antwort des Benutzers darauf                                                      |

### Dienstprogramme-Ereignisse

| Ereignis                           | Modul                          | Zweck                   |
| :--------------------------------- | :----------------------------- | :---------------------- |
| `RouterEvent`                      | `router.RouterEvent`           | LLM-Routingentscheidung |
| `LanguageEvent`                    | `common.LanguageEvent`         | Spracherkennung         |
| `LimitChatHistoryEvent`            | `common.LimitChatHistoryEvent` | Gekürzter Verlauf       |
| `StandaloneQuestionCondenserEvent` | `common`                       | Frage-Neuformulierung   |

## Benutzerdefinierte Ereignisse

Benutzerdefinierte Ereignisse sind Pydantic-Modelle. Alle Felder erfordern Typannotationen:

```python
from swiss_ai_hub.core.events.control.control_event import ControlEvent

class AnalysisCompleteEvent(ControlEvent):
    summary: str
    confidence: float
    findings: list[str]
    metadata: dict | None = None
```

::: warning Die Stop-Ereignis-Einschränkung
Kein Schritt darf von `StopEvent` oder einer seiner Unterklassen als Eingabeparameter abhängen. Wenn ein `StopEvent`
emittiert wird, wird die Ausführung beendet und nachfolgende Schritte werden nicht geplant. Einzelheiten und das
korrekte Muster finden Sie im [Ausführungsmodell](../9_execution_model/#die-dangling-stop-verletzung).
:::
