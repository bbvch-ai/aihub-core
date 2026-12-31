---
title: Technische Referenz - Zugriffssteuerung
source_sha: 151bb0cf9dc40adc0fd2c179a369c6a87afd3c65c32002eb415d0ff0283a2feb
---

# Technische Referenz: Zugriffssteuerung

Dieses Kapitel dokumentiert die technischen Details, wie die Plattform die Zugriffssteuerung durchsetzt. Diese
Informationen sind nützlich für Systemadministratoren, die Mandanten und Rollen konfigurieren, sowie für Entwickler, die
die Plattform erweitern.

## Format der Zugriffsregeln

Zugriffsregeln verwenden ein hierarchisches Muster: `aihub.[user|admin].<service>.<resource>.<identifier>`

Beispiele:

```
aihub.user.agent.>                      # All agents (user access)
aihub.admin.agent.research.*            # All research agents (admin access)
aihub.user.knowledge.hr-docs.policies   # Specific knowledge namespace
aihub.admin.service.tenant              # Tenant management service
```

### Platzhalter

**Ein-Ebenen-Platzhalter** (`*`) stimmt mit genau einem Segment überein:

- `agent.research.*` stimmt mit `agent.research.instance-1` überein, aber nicht mit `agent.research.team.instance-1`

**Mehr-Ebenen-Platzhalter** (`>`) stimmt mit einem oder mehreren Segmenten am Ende überein:

- `agent.>` stimmt mit `agent.research.instance-1`, `agent.analysis.team.special` und jedem anderen Agent-Pfad überein
- Muss das letzte Token in der Regel sein

### Admin- vs. Benutzerregeln

Regeln, die mit `aihub.admin.*` beginnen, gewähren administrativen Zugriff. Benutzer mit Admin-Zugriff haben automatisch
gleichwertigen Benutzerzugriff.

Ein Benutzer mit `aihub.admin.agent.>` kann auf Ressourcen zugreifen, die entweder `aihub.admin.agent.*` oder
`aihub.user.agent.*` erfordern.

### Die Chat-Oberfläche ist eine separate Achse

Die oben genannten Regeln steuern die Plattform-API. Die Chat-Oberfläche hat ihre eigene Administratorrolle, die durch
die Keycloak-Realm-Rolle `AIHubSysAdmin` gewährt wird, und nicht durch eine Mandantenrolle oder Zugriffsregel. Das
Halten von `aihub.admin.*` in einem Mandanten macht Sie nicht zu einem Chat-Administrator, und ein Chat-Administrator zu
sein, gewährt keine Einsicht in die Uploads oder Konversationen anderer Benutzer – diese sind standardmäßig auf ihren
Eigentümer beschränkt. Siehe
[ADR: OpenWebUI-Administratoren auf eigene Dateien und Chats beschränken](/arc42/decisions/2026_09_07_openwebui_admin_scoped_to_own_data.md).

## Berechtigungsauflösung

Wenn eine Anfrage eingeht, führt die Plattform Folgendes aus:

1. Extrahiert die Identität des Benutzers aus dem Authentifizierungstoken
2. Liest den `X-Tenant-Id`-Header, um den Mandantenkontext zu bestimmen
3. Fragt die Rollen des Benutzers innerhalb dieses spezifischen Mandanten ab
4. Sammelt alle Zugriffsregeln aus diesen Rollen
5. Ruft die Zugriffsregeln des Mandanten ab
6. Überprüft, ob der Mandant, der Benutzer und bei einem API-Token auch dessen Geltungsbereich die angeforderte Aktion
   zulassen

```mermaid
sequenceDiagram
    participant User
    participant API
    participant Database

    User->>API: Request with X-Tenant-Id
    API->>Database: Get user roles in tenant
    Database-->>API: Role IDs
    API->>Database: Get access rules for roles
    Database-->>API: User access rules
    API->>Database: Get tenant access rules
    Database-->>API: Tenant access rules
    API->>API: Check both rule sets
    API-->>User: Success or 403 Forbidden
```

### Dreischichtige Überprüfung

Der Zugriff erfordert das Bestehen jeder Schicht, die zutrifft:

**Schicht 1: Mandantengrenze** – Erlaubt der Mandant diese Ressource überhaupt?

Wenn die Zugriffsregeln des Mandanten die angeforderte Ressource nicht enthalten, wird der Zugriff sofort verweigert,
ohne die Benutzerrollen zu überprüfen.

**Schicht 2: Benutzerberechtigungen** – Erlaubt die Rolle des Benutzers diese Aktion?

Nachdem bestätigt wurde, dass der Mandant die Ressource zulässt, überprüft das System, ob die Rollen des Benutzers die
erforderliche Berechtigung gewähren.

**Schicht 3: Geltungsbereich des Tokens** – Erlaubt das API-Token, mit dem die Anfrage gestellt wird, diese Ressource?

Eine Anfrage mit einem vom Benutzer ausgestellten API-Token wird zusätzlich gegen den Geltungsbereich des Tokens
geprüft, eine Liste von Zugriffsregeln im selben Format. Der Geltungsbereich begrenzt auch die
[Berechtigungen auf Service-Ebene](#berechtigungen-auf-service-ebene), er muss also die Services nennen, die das Token
aufruft. Er kann den Zugriff nur einschränken, nie erweitern. Der Standard-Geltungsbereich `aihub.admin.>` lässt alles
durch. Anmeldungen und das statische Superuser-Token der Plattform haben keinen Geltungsbereich, für sie entfällt diese
Schicht. Siehe [API-Token](../../18_api/5_api_tokens/#beschranken-was-ein-token-erreicht).

Jede Schicht, die zutrifft, muss bestanden werden, damit der Zugriff gewährt wird.

### Beispiel

Mandant hat: `aihub.user.agent.research.*`

Benutzer hat: `aihub.user.agent.>` (aus seiner Rolle)

Benutzeranfrage: `aihub.user.agent.research.instance-1`

- Mandantenprüfung: ✓ (Mandant erlaubt Forschungs-Agents)
- Benutzerprüfung: ✓ (Benutzerrolle erlaubt alle Agents)
- Ergebnis: Zugriff gewährt

Benutzeranfrage: `aihub.user.agent.finance.instance-1`

- Mandantenprüfung: ✗ (Mandant erlaubt nur Forschungs-Agents)
- Ergebnis: Zugriff verweigert (Benutzerprüfung nicht ausgewertet)

Derselbe Benutzer stellt mit einem API-Token, dessen Geltungsbereich `aihub.user.service.agent` und
`aihub.user.agent.research.instance-1` ist, die Anfrage: `aihub.user.agent.research.instance-2`

- Mandantenprüfung: ✓ (Mandant erlaubt Forschungs-Agents)
- Benutzerprüfung: ✓ (Benutzerrolle erlaubt alle Agents)
- Prüfung des Geltungsbereichs: ✗ (das Token ist auf `instance-1` beschränkt)
- Ergebnis: Zugriff verweigert

## Berechtigungen auf Service-Ebene

Jeder Service erfordert eine Basisberechtigung: `aihub.user.service.<service-name>`

Bevor ressourcenspezifische Berechtigungen überprüft werden, verifiziert das System, ob der Benutzer Zugriff auf den
Service selbst hat.

Um auf einen Agent zuzugreifen, benötigen Sie:

- Service-Zugriff: `aihub.user.service.agent`
- Ressourcenzugriff: `aihub.user.agent.<agent-class>.<agent-id>`

Wenn der Mandant keinen Service-Zugriff gewährt, sind keine Ressourcen in diesem Service zugänglich, unabhängig von
anderen Regeln.

## Pfadparameter-Substitution

Berechtigungsvorlagen verwenden Platzhalter, die aus der Anfrage aufgelöst werden:

Template: `aihub.user.agent.{agent_class}.{agent_id}`

Request: `GET /api/v1/agents/research/instance-alpha`

Resolved permission: `aihub.user.agent.research.instance-alpha`

Das System überprüft diese konkrete Berechtigung anhand der Benutzer- und Mandanten-Zugriffsregeln.

## Zugriffsstufen

Das System gibt drei Stufen zurück:

**ACCESS_DENIED**: Keine Berechtigung. Gibt HTTP 403 zurück.

**ACCESS_USER**: Benutzerzugriff zum Anzeigen und Interagieren mit der Ressource.

**ACCESS_ADMIN**: Admin-Zugriff zum Ändern, Konfigurieren oder Löschen der Ressource.

Controller können zwischen Benutzer- und Admin-Zugriff für Audit-Zwecke unterscheiden, obwohl viele Operationen nur
prüfen, ob der Zugriff gewährt wird (nicht verweigert).

## Konfiguration über Umgebungsvariablen

Konfigurieren Sie das Standardverhalten über Umgebungsvariablen:

```bash
# Start-Mandant (wird beim ersten Start eingerichtet; danach ein gewöhnlicher Mandant)
# ACCESS_RULES leer lassen, um die Obergrenze aus den Modellen dieser Instanz abzuleiten,
# abzüglich AIHUB_TENANT_DEFAULT_ACCESS_EXCLUDED_MODELS. "aihub.admin.>" setzen für
# uneingeschränkten Zugriff; das überspringt zugleich die Modell-Gateway-Abfrage beim ersten Start.
AIHUB_STARTUP_TENANT_NAME="Swiss AI Hub"
AIHUB_STARTUP_TENANT_ACCESS_RULES=""
AIHUB_TENANT_DEFAULT_ACCESS_EXCLUDED_MODELS="text-generation/Apertus-70B-Instruct-2509"

# Agent-Blueprints, die die Obergrenze eines neuen Mandanten gewährt. Jeder andere Blueprint bleibt
# für diesen Mandanten verborgen, bis ein Sysadmin ihn freigibt.
AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES="LLMWrappingAgent,FewShotAgent,RAGAgent,UniversalAgent"

# Rollen für das erste Mitglied eines Mandanten und für spätere Mitglieder von Mandanten, die vor diesem Release erstellt wurden
AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES='AIHubAdmin,AIHubUser'
# Spätere Mitglieder von Mandanten, die ab jetzt erstellt werden, erhalten AIHubTenantUser (siehe Standardrollen)
AIHUB_USER_SIGNUP_REGULAR_USER_ROLES='AIHubUser'
```

Die Standardrollen und die Registrierungseinstellungen sind unter
[Standardrollen und Rollenzuweisung für neue Benutzer](/2_platform/11_access_management/3_default_roles/) (Englisch)
beschrieben.

Der Universal Agent in `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES` gibt einem neuen Mandanten auch seinen
[Standardassistenten](../2_creating_tenants/#der-standardassistent). Ein Mandant, dessen Obergrenze den Blueprint des
Universal Agent gewährt, erhält einen, und einer, dessen Obergrenze ihn nicht gewährt, weil sie geleert oder die Klasse
abgewählt wurde, erhält keinen. Die Blueprint-Regel allein erreicht den Assistenten nicht, da sie ein Token kürzer ist
als die Regel des Assistenten. Die Obergrenze des Mandanten erhält daher zusätzlich
`aihub.admin.agent.UniversalAgent.<Assistenten-ID>` (oder die Benutzerregel, wenn die Obergrenze den Blueprint nur auf
Benutzerstufe gewährt). Eine Obergrenze, die bereits jeden Assistenten erreicht, etwa `aihub.admin.>`, bleibt
unverändert. Deployments, die `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES` selbst setzen, behalten ihre Liste, und ihre
neuen Mandanten erhalten keinen Standardassistenten, solange sie `UniversalAgent` nicht enthält.

## Sysadmin-Zugriff

Benutzer mit der Keycloak-Realm-Rolle `AIHubSysAdmin` erhalten impliziten Admin-Zugriff auf jeden Mandanten und jede
Ressource. Die oben beschriebenen Mandanten- und Rollenprüfungen werden umgangen, und ein Sysadmin wird überall als
Admin behandelt.

Die Umgehung gilt nur für eine Anmeldung und für das unten beschriebene statische `SUPERUSER_TOKEN`. Ein API-Token, das
ein Sysadmin ausstellt, trägt sie nicht: Das Token handelt mit den Rollen, die sein Eigentümer im Mandanten hat,
innerhalb der Zugriffsregeln des Mandanten, und die Sysadmin-Endpunkte weisen es ab. Siehe
[API-Token](../../18_api/5_api_tokens/) und
[ADR: Von Benutzern ausgestellte API-Token tragen keine Sysadmin-Umgehung](/arc42/decisions/2026_12_14_user_issued_api_tokens_carry_no_sysadmin_bypass.md).

Sysadmins können auch ohne Mandantenkontext agieren, was mandantenübergreifende Endpunkte wie die
Mandantenverwaltungs-UI ermöglicht. Jeder Sysadmin ist ein echter Keycloak-Benutzer mit einer echten Benutzer-ID, sodass
seine Aktionen in Langfuse nachvollziehbar bleiben und sie in Mandantenmitgliederlisten wie jeder andere Benutzer
erscheinen.

Weisen Sie die `AIHubSysAdmin`-Realm-Rolle in Keycloak direkt oder über Identitätsanbieter-Mapper zu. Die Plattform
richtet auch ein dediziertes Superuser-Konto aus `SUPERUSER_EMAIL` / `SUPERUSER_PASSWORD` ein (der Benutzername wird
gleich `SUPERUSER_EMAIL` gesetzt, sodass sich dieses Konto mit seiner E-Mail-Adresse anmeldet) und materialisiert
`SUPERUSER_TOKEN` als Bearer-Token für diesen Benutzer, damit interne Services die API ohne Browsersitzung aufrufen
können.

Sparsam verwenden — Sysadmin-Zugriff ist für die Plattformadministration gedacht, nicht für den täglichen Betrieb.

## Zugriffsmatrix (Sysadmin)

Die Seite **Zugriffsmatrix** der Mandantenadministration (`/access-matrix`) stellt jede Ressource der Instanz bis zu
sieben aktiven Mandanten auf einmal gegenüber. Jede Zelle zeigt den wirksamen Zugriff des Mandanten: **kein**,
**Benutzer** oder **Admin**, als Strich, Benutzersymbol oder Krone, erklärt durch die Legende über der Tabelle. Fährt
man über eine Zelle, nennt sie den Mandanten und die Stufe und, in den Worten der Ansicht «Was diese Regeln gewähren»
des Mandanten, was diese Stufe erlaubt («Nutzen», «Konfigurieren & löschen», ...). Die Seite ist nur lesend; Zugriffe
ändern Sie in den Einstellungen des Mandanten. Nur Benutzer mit `AIHubSysAdmin` können sie öffnen.

Jeder Mandant wird mit seinen eigenen Zugriffsregeln ausgewertet, nie als Sysadmin. Nur aktive Mandanten werden zu
Spalten: Ein Mandant ohne Keycloak-Gruppe (verwaist) oder ohne Metadaten (nicht konfiguriert) fehlt. Neue Services,
Agents, Prozesse, Wissensdatenbanken und Modelle erscheinen ohne Konfiguration, weil die Seite sie live liest.

**Mandanten.** Die Seite öffnet mit den ersten sieben aktiven Mandanten nach Name. Der Mandantenfilter listet jeden
aktiven Mandanten auf und nimmt bis zu sieben; die Matrix wird mit der neuen Auswahl neu geladen, wenn sich die Liste
schliesst, oder sofort, wenn Sie einen Mandanten aus dem geschlossenen Filter entfernen, und die geöffneten Zeilen
bleiben offen. Die Grenze hält die Seite reaktionsschnell: Der Server wertet jede Zeile der Instanz einmal pro
Mandantenspalte aus, die Wartezeit wächst also mit jedem weiteren Mandanten, und eine Matrix mit Dutzenden Mandanten ist
auch zu breit, um sie mit blossem Auge zu vergleichen.

**Aufbau.** Die Zeilen sind gruppiert wie die Ansicht «Was diese Regeln gewähren» eines Mandanten: ein Abschnitt pro
Service, nach Bezeichnung sortiert, darunter die Fähigkeiten des Services, dann seine Agent-Typen, Wissensdatenbanken,
Prozesstypen oder Modellfähigkeiten und unter diesen die Profile, Ordner, Prozesse und Modelle. Beim Laden sind die
Abschnitte geöffnet; die Typen, Datenbanken und Fähigkeiten darunter sind geschlossen und zeigen, wie viele Einträge sie
enthalten. **Alle aufklappen** und **Alle zuklappen** öffnen oder schliessen jede Ebene. Jede Zeile zeigt rechts die
Regel, die sie prüft, ohne das führende `aihub.user.` oder `aihub.`, sodass eine Admin-Regel als `admin.…` erscheint
(beim Darüberfahren erscheint die volle Regel). Die Suche findet den Namen, den technischen Namen oder die Regel einer
Zeile, ohne das Präfix `aihub.user.` / `aihub.admin.`, ab drei Zeichen; sie behält die übergeordneten Zeilen und den
Inhalt jedes Treffers und öffnet die übergeordneten Zeilen. Der Abschnittsfilter ist der Filter nach Ressourcentyp, und
der Mandantenfilter wählt die Spalten.

**Was jede Zeile prüft**

| Zeile                                                                              | Geprüfte Regel                                                                                                                                                                                                                                                                                                        |
| ---------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Service (Abschnittszeile)                                                          | `aihub.user.service.<name>`. Zeigt Admin nur, wenn der Service Routen für Service-Administratoren hat.                                                                                                                                                                                                                |
| Fähigkeit unter einem Service (Gedächtnis, eigene Dateien, Datenbank erstellen...) | Die eigene Regel der Route. Eine Regel, die mit `aihub.user.` beginnt, zeigt nie mehr als Benutzer.                                                                                                                                                                                                                   |
| Agent-Typ                                                                          | Admin, wenn `aihub.admin.agent.<typ>` greift (Profile dürfen erstellt werden). Sonst Benutzer, wenn irgendeine Regel unterhalb des Typs greift (der Typ wird aufgelistet).                                                                                                                                            |
| Agent-Profil                                                                       | `aihub.user.agent.<typ>.<id>`                                                                                                                                                                                                                                                                                         |
| Prozesstyp                                                                         | Keine eigenen Zellen: Zugriff wird pro Prozess gewährt. Zeigt, wie viele seiner Prozesse jeder Mandant hat. Das Erstellen von Prozessen ist die Zeile «Instanzen erstellen» des Abschnitts.                                                                                                                           |
| Prozess                                                                            | `aihub.user.process.<typ>.<id>`                                                                                                                                                                                                                                                                                       |
| Wissensdatenbank                                                                   | Admin, wenn `aihub.admin.knowledge.<datenbank>` greift («Verwalten»: die Datenbank konfigurieren, Ordner hinzufügen, sie löschen), sonst kein. Nie Benutzer: Lesen wird pro Ordner gewährt, daher zeigt ein Mandant, der jeden Ordner lesen darf, hier trotzdem **kein**; die Ordnerzeilen zeigen, was er lesen darf. |
| Wissensordner                                                                      | `aihub.user.knowledge.<datenbank>.<ordner>`                                                                                                                                                                                                                                                                           |
| Modellfähigkeit                                                                    | Keine eigenen Zellen: Keine Regel deckt eine ganze Fähigkeit ab. Zeigt, wie viele ihrer Modelle jeder Mandant nutzen darf.                                                                                                                                                                                            |
| Modell                                                                             | `aihub.user.model.<fähigkeit>.<name>`. Ein Modell ist entweder nutzbar oder nicht, daher zeigt es nie mehr als Benutzer.                                                                                                                                                                                              |

**Service-Gates.** Jede Route prüft zuerst das Gate ihres Services, als Ja oder Nein, und danach ihre eigene Regel
(siehe [Berechtigungen auf Service-Ebene](#berechtigungen-auf-service-ebene)). Die Matrix folgt dem:

- Die Abschnittszeile eines Services zeigt sein eigenes Gate. Ein dort geschlossenes Gate leert die Zeilen darunter
  nicht: Ein Modell wird über Chat (`openai`) genutzt, nicht über den Service KI-Modelle, und ein chatfähiges Profil
  ebenfalls über Chat.
- Wenn jedes Gate vor einer Ressource geschlossen ist, zeigt die Zelle **kein** und ist als **blockiert** (⊘) markiert.
  Gewähren die Regeln mehr, zeigt die Zelle diese Stufe orange gestrichelt, damit eine Berechtigung, die die
  Service-Gates aufheben, sich von einem einfachen «kein Zugriff» abhebt. Der Tooltip nennt die geschlossenen Services.
- Ein offenes Gate senkt die Stufe nie. Eine Ausnahme: Ein Gate, hinter dem nur Benutzerrouten liegen, gibt höchstens
  **Benutzer**, solange der Service, der die Ressource verwaltet, geschlossen ist. Die Zelle zeigt dann **Benutzer**,
  als blockiert markiert, und der Tooltip sagt, was die Regeln gewähren würden.
- Eine Ressource kann über mehr als einen Service erreichbar sein. Agent-Profile, mit denen man chatten kann, sind auch
  über `openai` erreichbar (die OpenAI-kompatible Chat-API); Wissensordner über `file` (ihre Quelldokumente). Modelle
  gelten nur über `openai` als nutzbar, den Service, der sie aufruft. Das Gate `model` filtert nur die Modellauswahl,
  und die Wahl eines Embedding-Modells für eine Wissensdatenbank gehört zum Service `knowledge`.

Eine Zeile, deren Name sich in keiner Zugriffsregel schreiben lässt (zum Beispiel ein Ordnername mit Punkt), wird mit
einer Warnung und ohne Zellen aufgeführt, weil keinem Mandanten Zugriff darauf gewährt werden kann. Wenn das
Modell-Gateway nicht erreichbar ist, fehlen die Modelle und die Seite sagt es; jede andere Zeile bleibt korrekt.

::: warning Wege, die die Matrix nicht zeigen kann
Die Bot-Integrationen (Teams, Slack) und die eigene Modell- und Wissenssichtbarkeit von OpenWebUI prüfen die
Ressourcenregel ohne Service-Gate. Ein Mandant, dessen Zelle als blockiert markiert ist, kann die Ressource dort also
trotzdem erreichen.

Auch Agents lesen Wissensordner ohne Service-Gate, und nur die Ordner, die ihr Profil aufführt: Die Wissenswerkzeuge
eines Agents lesen davon jene, welche die fragende Person lesen darf, und ein RAG- oder Namespace-Auswahl-Profil ohne
«Auf die Rechte der Benutzerin oder des Benutzers beschränken» liest sie, ohne eine Ordnerregel zu prüfen. Eine als
blockiert markierte Ordnerzelle heisst also, dass Benutzer den Ordner nicht direkt öffnen können (durchsuchen, suchen,
Quelldokumente), nicht, dass kein Agent ihn liest.
:::

## Validierungsregeln

::: warning Anforderungen an das Format der Zugriffsregeln
Beim Erstellen von Zugriffsregeln:

**Erforderliches Format**:

- Muss mit `aihub.user.` oder `aihub.admin.` beginnen.
- Nur Kleinbuchstaben, Zahlen, Punkte, Bindestriche, Unterstriche, `*`, `>` sind erlaubt.
- Mehr-Ebenen-Platzhalter `>` nur am Ende.

**`>` erfasst die eigene Wurzel nicht**:

`aihub.admin.knowledge.>` erfasst `aihub.admin.knowledge.hr-docs`, aber **nicht** das blosse `aihub.admin.knowledge` —
`>` verlangt mindestens ein weiteres Segment. Einige Berechtigungen sind genau deshalb auf einer blossen Wurzel
abgesichert, weil die Ressource noch nicht existiert: das Erstellen einer Wissensdatenbank wird gegen
`aihub.admin.knowledge` geprüft, denn eine noch nicht erstellte Datenbank kann von keiner Regel benannt werden. Ein
Regelsatz, der beides abdecken soll, muss beide Formen führen — deshalb wird `AIHubKnowledgeAdmin` mit
`aihub.admin.knowledge` *und* `aihub.admin.knowledge.>` angelegt. Das gilt für Mandanten-Obergrenzen ebenso wie für
Rollen: eine Obergrenze, die nur die `.>`-Form enthält, kappt die Wurzel-Berechtigung für jede Rolle im Mandanten.

**Verboten**:

- Großbuchstaben
- Sonderzeichen außer `.`, `-`, `_`, `*`, `>`
- `>` mitten in einer Regel

Das System validiert Regeln beim Erstellen oder Bearbeiten von Mandanten und Rollen. Ungültige Regeln lösen einen Fehler
mit dem spezifischen Problem aus.
:::

## Gängige Muster

### Breiter Plattformzugriff

```
aihub.admin.>
```

Voller Admin-Zugriff auf alles. Verwenden Sie dies für Sysadmin-Mandanten.

### Service-Administratoren

```
aihub.admin.service.user
aihub.admin.service.role
aihub.admin.service.tenant
```

Können Benutzer, Rollen und Mandanten verwalten, aber keine anderen Services.

### Abteilungszugriff

```
aihub.user.agent.department-finance.*
aihub.user.knowledge.finance-docs.>
aihub.user.process.finance-workflows.*
```

Zugriff nur auf finanzspezifische Ressourcen.

### Lesezugriff

```
aihub.user.agent.>
aihub.user.knowledge.>
```

Kann Agents und Wissen anzeigen und nutzen, aber nicht erstellen oder ändern.

### Power-Benutzer

```
aihub.user.>
aihub.admin.agent.<department>.*
aihub.admin.knowledge.<department>-docs.>
```

Benutzerzugriff überall, Admin-Zugriff nur auf Abteilungsressourcen.

## Fehlerbehebung bei Zugriffsproblemen

::: details Checkliste zur Fehlerbehebung
Bei der Fehlerbehebung überprüfen Sie diese Punkte der Reihe nach:

1. **Mandantenauswahl**: Verifizieren Sie, dass der Benutzer den beabsichtigten Mandanten ausgewählt hat
2. **Mandantengrenze**: Bestätigen Sie, dass die Zugriffsregeln des Mandanten die Ressource enthalten
3. **Benutzerzugehörigkeit**: Verifizieren Sie, dass der Benutzer dem Mandanten angehört
4. **Rollenzuweisung**: Prüfen Sie, ob der Benutzer Rollen in diesem Mandanten hat
5. **Rollenregeln**: Überprüfen Sie, was diese Rollen erlauben
6. **Service-Zugriff**: Verifizieren Sie, dass eine Berechtigung auf Service-Ebene existiert
7. **Zugriffsmatrix**: Vergleichen Sie die Spalte des Mandanten mit anderen unter Mandantenadministration →
   Zugriffsmatrix

Die Plattform gibt detaillierte Fehlermeldungen zurück, die angeben, welche Berechtigung fehlgeschlagen ist. Verwenden
Sie dies, um die fehlende Regel zu identifizieren.
:::

## Leistungshinweise

Die Zugriffsprüfung ist optimiert:

- Regeln werden einmal pro Anfrage kompiliert
- Mehrere Berechtigungsprüfungen für denselben Benutzer verwenden die kompilierten Regeln wieder
- Komplexe Platzhalter-Muster haben minimale Auswirkungen auf die Leistung
- Rollenänderungen treten sofort ohne Cache-Verzögerungen in Kraft

Das Wechseln von Mandanten löst eine vollständige Cache-Invalidierung im Frontend aus, wodurch Daten neu abgerufen
werden.
