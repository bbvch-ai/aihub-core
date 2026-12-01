---
title: Datenaufbewahrungsrichtlinien
source_sha: 9468bf67169e7b402007c825c1babd896f83603cc91680af89077f08b2dab219
---

## Strategie zur Datenaufbewahrung

Die Plattform implementiert eine gestufte Aufbewahrungsstrategie:

**Ephemere Daten (automatische Löschung nach 30 Tagen)**: Hochleistungs-Arbeitsspeicher, der in Redis gespeichert ist,
läuft automatisch ab. Ausführungsspezifische Daten bieten ein festes 30-Tage-Fenster für das Debugging. Der
Konversationsspeicher verwendet eine gleitende 30-Tage-Ablaufzeit, die bei jedem Zugriff zurückgesetzt wird.

**Workflow-Ereignisse (doppelte Beschränkungen)**: NATS JetStream verwaltet Workflow-Ereignisse mit sowohl zeitbasierten
(30 Tage) als auch kapazitätsbasierten (10 Millionen Nachrichten) Grenzen. Bei Deployments mit hohem Durchsatz können
Ereignisse vor Ablauf der 30-Tages-Frist gelöscht werden, wenn die Kapazität erreicht ist.

**Permanenter Speicher (manuelles Lifecycle-Management)**: NoSQL-Speicher bewahrt den Konversationsverlauf auf
unbestimmte Zeit ohne automatischen Ablauf auf. Organisationen müssen explizite Daten-Lifecycle-Richtlinien
implementieren, die auf regulatorische Anforderungen und geschäftliche Bedürfnisse abgestimmt sind.

**Operative Implikationen**: Organisationen haben ein 30-Tage-Fenster für die forensische Analyse von
Workflow-Ausführungsdetails. Kritische Ausführungsinformationen sollten vor Erreichen der 30-Tages-Schwelle für eine
langfristige Aufbewahrung im permanenten Speicher abgelegt werden. Compliance-Untersuchungen, die eine
Workflow-Rekonstruktion erfordern, sind auf das verfügbare Aufbewahrungsfenster beschränkt.

**Dagster Betriebs-Logs (separater Aufbewahrungspfad)**: Ausführliche Python-Logger-Einträge (`DEBUG`, `INFO`,
`WARNING`), die von Pipelines und Agents ausgegeben werden, sowie temporäre Framework-interne Ereignisse
(`HANDLED_OUTPUT`, `LOADED_INPUT`, `ENGINE_EVENT`, `ASSET_MATERIALIZATION_PLANNED`, `STEP_OUTPUT`) werden vom
kontinuierlichen Wartungssubsystem der Plattform automatisch bereinigt, um ein unbegrenztes Wachstum von Postgres zu
verhindern. Standard-Aufbewahrungsfenster sind 7 Tage für `DEBUG`, 60 Tage für `INFO`/`WARNING` und 30 Tage für
temporäre Framework-Ereignisse; konfigurierbar pro Deployment über die Umgebungsvariablen
`DAGSTER_*_LOG_RETENTION_DAYS`. Asset Materialisierungen, Schritt-Erfolge/-Fehler und Ausführungsdatensätze werden von
diesem Subsystem **niemals** bereinigt – sie bleiben für die Lebensdauer des Deployments verfügbar, es sei denn, sie
werden explizit gelöscht. Weitere Details finden Sie unter
[Backup und Wiederherstellung](../../3_deployment_guide/4_backup_and_recovery/#kontinuierliche-postgres-wartung).

**Spend-Logs des LLM-Gateways (LiteLLM)**: LiteLLM schreibt für jeden Aufruf über das Gateway eine Zeile in seinen Spend
Log: seine Kosten, die Tokens, das Modell, die Benutzer- und Tenant-IDs, Request-Tags, die IP-Adresse des Clients,
Zeitangaben und Status. Der Text von Prompts und Antworten wird nur gespeichert, wo
`LITELLM_STORE_PROMPTS_IN_SPEND_LOGS=true` gesetzt ist; standardmässig ist dies ausgeschaltet. Ein Job in LiteLLM löscht
jede Nacht um 02:00 Uhr (UTC, sofern der Container nicht `TZ` setzt) die Zeilen, die älter als
`LITELLM_SPEND_LOG_RETENTION_DAYS` sind (standardmässig 90 Tage). Eine Nacht, in der LiteLLM zu dieser Zeit nicht läuft,
wird übersprungen, und der nächste Lauf löscht alles, was in der Zwischenzeit abgelaufen ist. `0` löscht bei jedem Lauf
jede Zeile, und keine Zahl bewahrt Zeilen für immer auf; setzen Sie stattdessen eine grosse Zahl. Die täglichen
Nutzungssummen von LiteLLM, die seine Nutzungsansichten und die Kostenberichte lesen, enthalten keinen Prompt-Text und
werden unbegrenzt aufbewahrt. Zeilen, die vor dem Upgrade auf diese Einstellungen geschrieben wurden, behalten ihren
Text, bis sie ablaufen, und Backups halten Kopien während `BACKUP_RETENTION_DAYS`. Langfuse-Traces bewahren Prompts
separat auf (siehe [Low-Level-Traces](../../12_auditing/2_low_level_traces/)). Die LiteLLM-eigene Variable
`STORE_PROMPTS_IN_SPEND_LOGS` muss ungesetzt bleiben: Sie schaltet das Speichern von Prompts ein, unabhängig davon, was
`LITELLM_STORE_PROMPTS_IN_SPEND_LOGS` sagt. Die Schritte für das Upgrade finden Sie unter
[Updates und Wartung](../../3_deployment_guide/6_updates_and_maintenance/#aufbewahrung-des-litellm-spend-logs).
