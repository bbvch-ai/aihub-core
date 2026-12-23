---
title: API-Token
description: Generieren, beschränken, prüfen und widerrufen Sie persönliche API-Token, um REST API-Anfragen zu authentifizieren.
source_sha: 02e9791c4f0d62ec832743d5136f0b1ece7bed169d579606ece68a3cbbe08364
---

# API-Token

Der Aufruf der REST API von einem Skript, einer Integration oder der Kommandozeile erfordert ein Bearer-Token. Anstatt
das kurzlebige JWT aus Ihrer Browser-Session wiederzuverwenden, erstellen Sie ein langlebiges persönliches Token
(präfixiert mit `sk-`), das sich als Ihr eigener Benutzer mit Ihren eigenen Berechtigungen authentifiziert. Ein Token
gilt in allen Mandanten, denen Sie angehören, bis es abläuft oder Sie es widerrufen. Ein
[Geltungsbereich](#beschranken-was-ein-token-erreicht) kann es auf bestimmte Agenten, Wissensdatenbanken oder Services
beschränken.

::: info Systemadministratoren
Ein Token trägt nie die Rolle `AIHubSysAdmin`. Wenn Sie Systemadministrator sind, hat Ihr Token nur die Rollen, die Sie
im Mandanten haben, in dem es handelt, und Funktionen der Systemadministration, etwa die Systemadministrations-API unter
`https://sysadmin.<domain>/api/v1`, lehnen es ab. Melden Sie sich an, um sie zu nutzen.
:::

## Token in der Admin-Oberfläche verwalten

Öffnen Sie **API-Token** im Service-Menü der Admin-Oberfläche. Die Seite listet Ihre Token auf, die neuesten zuerst,
einschliesslich abgelaufener:

| Spalte            | Bedeutung                                                                                                   |
| ----------------- | ----------------------------------------------------------------------------------------------------------- |
| Name              | Der Name, den Sie dem Token beim Generieren gegeben haben.                                                  |
| Erstellt          | Wann das Token generiert wurde.                                                                             |
| Läuft ab          | Das Ablaufdatum, markiert als Aktiv, Läuft bald ab (innerhalb von sieben Tagen) oder Abgelaufen.            |
| Zuletzt verwendet | Wann das Token zuletzt eine Anfrage authentifiziert hat, auf etwa fünf Minuten genau, oder «Nie verwendet». |

### Ein Token generieren

1. Klicken Sie auf **Token generieren**.
2. Geben Sie einen Namen ein, an dem Sie später erkennen, was das Token verwendet, zum Beispiel das Skript oder die
   Integration.
3. Wählen Sie, wie lange das Token gültig bleibt: 30 Tage, 90 Tage, 6 Monate, 1 Jahr oder ein eigenes Datum.
4. Klicken Sie auf **Generieren**.

Ein hier generiertes Token hat vollen Zugriff: Es erreicht alles, was Sie erreichen. Um ein Token auf bestimmte Agenten
oder Wissen zu beschränken, erstellen Sie es [über die API](#token-uber-die-api-verwalten) mit einem Geltungsbereich.

::: danger Kopieren Sie das Token sofort
Der Token-Wert wird nur einmal angezeigt, im Dialog, der sich nach dem Generieren öffnet, und keine Seite und kein
Endpunkt gibt ihn je wieder zurück. Kopieren Sie ihn, bevor Sie den Dialog schliessen. Wenn Sie ihn verlieren,
widerrufen Sie das Token und generieren Sie ein neues.
:::

### Ein Token widerrufen

Klicken Sie auf das Papierkorb-Symbol in der Zeile des Tokens und bestätigen Sie. Das Widerrufen löscht das Token
dauerhaft und invalidiert sofort jeden Client, der es noch verwendet. Widerrufen Sie ein Token, sobald Sie vermuten,
dass es offengelegt wurde, und widerrufen Sie Token, die Sie nicht mehr verwenden.

## Das Token verwenden

Senden Sie das `sk-`-Token als Bearer-Anmeldeinformation bei jeder API-Anfrage:

```bash
curl https://<your-deployment>/api/v1/active/agents/instances \
  -H "Authorization: Bearer sk-..."
```

`active` im Pfad löst sich zu Ihrem aktiven Mandanten auf. Um in einem anderen Mandanten zu handeln, dem Sie angehören,
setzen Sie stattdessen dessen ID ein.

Dieser Aufruf liefert die Agenten, die Sie verwenden dürfen, seitenweise: 20 pro Seite, solange Sie nicht `page_size`
angeben (höchstens 100), und `page` wählt die Seite, beginnend bei 1. Die Antwort enthält die Agenten unter `instances`,
dazu `total`, `total_pages` und in `instance_counts` die Anzahl Agenten pro Agentenklasse. Jeder Eintrag enthält, was
eine Liste anzeigt; die vollständige Konfiguration eines Agenten liefert
`GET /api/v1/active/agents/classes/{agent_class}/instances/{agent_id}`. `online`, `agent_class` und `search` (ein Teil
des Namens) schränken die Liste ein.

## Token über die API verwalten

Die obige Seite ist ein Client derselben Endpunkte, die Skripte direkt aufrufen können. Das Erstellen eines Tokens über
die API erfordert bereits eine Anmeldeinformation, daher generieren Sie das erste am einfachsten in der
Admin-Oberfläche.

| Operation | Endpoint                                       |
| --------- | ---------------------------------------------- |
| Create    | `POST /api/v1/{tenant_id}/tokens/`             |
| List      | `GET /api/v1/{tenant_id}/tokens/`              |
| Revoke    | `DELETE /api/v1/{tenant_id}/tokens/{token_id}` |

Der Create-Endpunkt erwartet einen Namen mit 1 bis 100 Zeichen, ein Ablaufdatum, das ein zukünftiges ISO-8601
Datums-/Zeitformat sein muss, und optional einen [Geltungsbereich](#beschranken-was-ein-token-erreicht) (`scope`), der
standardmässig vollen Zugriff gewährt (`["aihub.admin.>"]`):

```json
{
  "name": "hr-bot-script",
  "expiry_date": "2027-12-31T23:59:59Z",
  "scope": ["aihub.user.service.openai", "aihub.user.agent.RAGAgent.hr-bot"]
}
```

Eine `201`-Antwort enthält den Token-Wert, als einzige Antwort überhaupt:

```json
{
  "id": "...",
  "name": "hr-bot-script",
  "expiry_date": "2027-12-31T23:59:59Z",
  "scope": ["aihub.user.service.openai", "aihub.user.agent.RAGAgent.hr-bot"],
  "token": "sk-..."
}
```

Der List-Endpunkt gibt für jedes Token `id`, `name`, `created_at`, `expiry_date`, `last_used_at` und `scope` zurück,
aber niemals den Token-Wert. Das Widerrufen eines Tokens, das nicht existiert oder jemand anderem gehört, beantwortet
die API mit `404`.

Nur Ihr Login oder ein Token mit vollem Zugriff kann Token erstellen. Ein beschränktes Token wird mit `403` abgelehnt,
damit ein offengelegtes, eng beschränktes Token sich kein weiter reichendes erstellen kann. Ein beschränktes Token,
dessen Geltungsbereich `aihub.user.service.token` enthält, kann Ihre Token weiterhin auflisten und widerrufen.

::: details Ein Token ohne die Admin-Oberfläche in der Swagger UI erstellen
Die Swagger UI unter `https://<your-deployment>/api/v1/docs` akzeptiert das Zugriffstoken, das Ihr Browser nach dem
Einloggen besitzt.

1. Öffnen Sie die Entwicklertools des Browsers, wechseln Sie zum Netzwerk-Tab und klicken Sie auf eine beliebige Anfrage
   an die API.
2. Suchen Sie unter den Anfrage-Headern nach `Authorization: Bearer eyJ...` und kopieren Sie den Wert nach `Bearer `.
3. Klicken Sie in der Swagger UI auf Authorize, fügen Sie den Wert ohne das Präfix `Bearer ` in das HTTPBearer-Feld ein
   und klicken Sie auf Authorize, dann auf Close.
4. Suchen Sie `POST /api/v1/{tenant_id}/tokens/` (Create API Token), klicken Sie auf Try it out, setzen Sie `tenant_id`
   auf `active`, geben Sie den obigen Anfragekörper an und klicken Sie auf Execute.

Kopieren Sie das Zugriffstoken, nicht das ID-Token. Die API validiert die `account`-Audience, die nur das Zugriffstoken
enthält; ein ID-Token (zum Beispiel aus dem Eintrag `oidc.user:...` im lokalen Speicher) schlägt mit
`401 ... Invalid token` fehl.
:::

## Beschränken, was ein Token erreicht

Der Geltungsbereich eines Tokens ist eine Liste von Zugriffsregeln im selben
[Format wie die Regeln einer Rolle](../../16_multi_tenancy/4_access_control/#access-rule-format). Eine Anfrage ist nur
erlaubt, wo Ihre Rollen, der Mandant und der Geltungsbereich sie alle erlauben. Ein Geltungsbereich kann daher
einschränken, was ein Token erreicht, es aber nie erweitern: Das Token erreicht nie mehr als Sie, und es verliert den
Zugriff auf einen Agenten oder eine Datenbank bei seiner nächsten Anfrage, sobald Sie ihn verlieren.

Der Geltungsbereich `aihub.admin.>` ist voller Zugriff, das Token erreicht also alles, was Sie erreichen. Token, die in
der Admin-Oberfläche generiert, über die API ohne Geltungsbereich erstellt oder vor der Einführung von Geltungsbereichen
erstellt wurden, haben vollen Zugriff.

### Die aufgerufenen Services einschliessen

Jeder Endpunkt gehört zu einem [Service](../../16_multi_tenancy/4_access_control/#service-level-permissions), und eine
Anfrage braucht die Regel des Services im Geltungsbereich sowie eine Regel für die Ressource, die sie erreicht:

| Service-Regel                  | Endpunkte                                      |
| ------------------------------ | ---------------------------------------------- |
| `aihub.user.service.openai`    | Die OpenAI-kompatible API unter `/openai`      |
| `aihub.user.service.agent`     | Agenten-Endpunkte unter `/agents`              |
| `aihub.user.service.knowledge` | Wissensdatenbanken unter `/knowledge`          |
| `aihub.user.service.thread`    | Threads unter `/threads`                       |
| `aihub.user.service.event`     | Der Live-Event-Stream unter `/events/ws`       |
| `aihub.user.service.token`     | Auflisten und Widerrufen Ihrer Token `/tokens` |

Eine Anfrage, deren Service im Geltungsbereich fehlt, wird mit `403` abgelehnt, auch wenn der Geltungsbereich die
Ressource nennt.

### Beispiele

| Geltungsbereich                                                  | Erreicht                                                                                                                                   |
| ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `aihub.user.service.openai`, `aihub.user.agent.RAGAgent.hr-bot`  | Chats mit der Instanz `hr-bot` von `RAGAgent` über die OpenAI-kompatible API, ohne ihr Wissen: siehe [Agenten-Läufe](#agenten-l%C3%A4ufe). |
| `aihub.user.service.agent`, `aihub.user.agent.RAGAgent.hr-bot`   | Die Agenten-Endpunkte dieser einen Instanz.                                                                                                |
| `aihub.user.service.knowledge`, `aihub.user.knowledge.manuals.>` | Auflisten und Durchsuchen der Wissensdatenbank `manuals`, und keiner anderen.                                                              |
| `aihub.user.>`                                                   | Alles, was Sie nutzen können, aber keine Administration, auch wenn Sie den Mandanten verwalten.                                            |
| `aihub.admin.>`                                                  | Alles, was Sie erreichen, wie wenn Sie angemeldet sind.                                                                                    |

### Threads und Live-Events

Ein beschränktes Token liest, setzt fort und ändert einen Thread nur, wenn jeder Agent darin im Geltungsbereich liegt:
die dem Thread hinzugefügten Agenten und jene, die darin geantwortet haben, etwa ein Agent, zu dem Sie mitten im Chat
gewechselt haben, oder ein Sub-Agent, den ein anderer Agent aufgerufen hat. Thread-Listen lassen die übrigen Threads
weg. Ein Token, das auf einen Agenten beschränkt ist, der an Sub-Agenten delegiert, braucht daher auch die Sub-Agenten
in seinem Geltungsbereich.

Der Live-Event-Stream unter `/events/ws` braucht `aihub.user.service.event` und sendet einem beschränkten Token nur die
Events der Threads, die es lesen könnte.

### Agenten-Läufe

Ein Lauf, den ein beschränktes Token startet, bleibt im Geltungsbereich, ebenso jeder Lauf, an den er Arbeit abgibt:

- Er durchsucht nur das Wissen, das der Geltungsbereich nennt, auch wenn der Agent mit mehr konfiguriert ist. Ein Agent,
  dessen Wissen ganz ausserhalb des Geltungsbereichs liegt, teilt mit, dass kein Wissen verfügbar ist.
- Er ruft nur die Agenten auf, die der Geltungsbereich nennt. Ein Aufruf eines anderen Agenten schlägt mit einer Meldung
  fehl, die diesen Agenten nennt, und einem Modell, das Agenten als Tools wählt, werden nur jene im Geltungsbereich
  angeboten.
- Er liest und speichert Ihr Gedächtnis nur, wenn der Geltungsbereich `aihub.user.memory.user` enthält, und liest das
  Gedächtnis der Organisation nur, wenn er `aihub.user.memory.organization` enthält.

Ein Token für den Chat mit einem Agenten nennt daher neben dem Agenten selbst das Wissen, das der Agent durchsuchen
soll, und das Gedächtnis, das er nutzen soll:

```text
aihub.user.service.openai
aihub.user.agent.RAGAgent.hr-bot
aihub.user.knowledge.policies.>
aihub.user.memory.user
```

Der Geltungsbereich beschränkt nicht das Modell, mit dem der Agent konfiguriert ist, die Websuche und das Abrufen von
Webseiten, die Code-Sandbox oder Tools, die sich mit eigenen Zugangsdaten bei einem anderen Service anmelden. Eine
Folgefrage in einem Thread, der unter einem anderen Geltungsbereich beantwortet wurde, verwendet die für die vorherige
Antwort gefundenen Quellen nicht wieder.

Ein persönlicher [Zeitplan](../../5_agents/17_schedules/), den ein beschränktes Token speichert, behält den
Geltungsbereich: Jeder seiner Läufe bleibt darin, auch nachdem das Token widerrufen wurde oder abgelaufen ist. Wird der
Zeitplan erneut gespeichert, über die API oder auf der Seite **Zeitpläne**, erhält er stattdessen den Geltungsbereich
dieser Speicherung, und eine Anmeldung hat keinen.

Der Trace des Laufs in Langfuse trägt das Tag `token-scoped` und den Geltungsbereich als Metadaten `token_scope`. Ein
Token mit vollem Zugriff (`aihub.admin.>`) startet Läufe genau wie eine Anmeldung.

Das Superuser-Token, das Betreiber für interne Services konfigurieren (`SUPERUSER_TOKEN`), hat keinen Geltungsbereich
und ist nicht betroffen.
