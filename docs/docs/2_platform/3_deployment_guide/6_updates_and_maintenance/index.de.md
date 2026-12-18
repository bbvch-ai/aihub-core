---
title: Updates & Wartung
source_sha: 9c49e30a364de3d6bb96aafa9da6b8abe826917ebe79082a52204c198c3b7898
---

# Updates und Wartung

## Architektur

Der Swiss AI Hub trennt die Kernplattformkomponenten vom kundenspezifischen Code. Die Kernplattform (dieses Repository)
enthält gemeinsame Basiskomponenten wie API, Web, Dagster und Bot. Kunden-Repositories enthalten benutzerdefinierte
Agents, Pipelines und Prozesse. Beide verwenden unabhängige semantische Versionierung und können separat aktualisiert
werden.

Kundenseitiger Code fixiert sich über `pyproject.toml` auf eine bestimmte Core-Version:

```toml
[project.dependencies]
swiss-ai-hub = { git = "https://github.com/bbvch-ai/aihub-core.git", tag = "v1.2.3" }
```

Das bedeutet, dass Core-Updates Kunden-Deployments nicht automatisch beeinflussen. Kunden steuern, wann sie neue
Core-Versionen übernehmen.

______________________________________________________________________

## Versionierung

Die Kernplattform verwendet semantische Versionierung:

- Major (X.0.0): Breaking Changes und Architekturanpassungen
- Minor (0.X.0): Neue Funktionen, abwärtskompatible Änderungen
- Patch (0.0.X): Bugfixes und Sicherheitspatches

Es sind drei Versionstags verfügbar:

| Tag       | Beschreibung                | Stabilität |
| --------- | --------------------------- | ---------- |
| `latest`  | Neueste stabile Version     | Hoch       |
| `nightly` | Neuester Entwicklungs-Build | Mittel     |
| `v1.2.3`  | Spezifischer Versionstag    | Höchste    |

Kundenseitiger Code verwendet eigene, unabhängige Versionsnummern.

### Release-Prozess

Wenn ein PR mit einem Versions-Label (`major`, `minor` oder `patch`) in `main` gemerged wird, berechnet CI/CD die neue
Version, erstellt einen Git-Tag und erstellt alle betroffenen Services. Docker-Images werden mit dem Versionstag unter
`ghcr.io/bbvch-ai/aihub-core/*` veröffentlicht. Ein Changelog wird automatisch generiert.

Jede Version veröffentlicht zudem eigenständige Deployment-Bundles als GitHub Release Assets:

- `swissaihub-<version>.tar.gz` — CPU-only Deployment-Bundle
- `swissaihub-<version>-gpu.tar.gz` — GPU-fähiges Deployment-Bundle

Diese Bundles enthalten alles, was für ein Deployment benötigt wird: `docker-compose.yml` mit versionsgebundenen
Image-Tags, alle Service-Konfigurationsdateien, eine `.env.template` mit Platzhalter-Secrets und ein
`setup-env.sh`-Skript, das eine `.env`-Datei mit kryptographisch sicheren Zufallswerten für alle Passwörter, Tokens und
Signierschlüssel generiert.

Beispiel Core-Images:

```
ghcr.io/bbvch-ai/aihub-core/api:v1.2.3
ghcr.io/bbvch-ai/aihub-core/dagster:v1.2.3
ghcr.io/bbvch-ai/aihub-core/web:v1.2.3
```

Kundenseitiger Code folgt dem gleichen CI/CD-Muster:

```
ghcr.io/bbvch-ai/aihub-core-<customer>/agent:v1.2.3
ghcr.io/bbvch-ai/aihub-core-<customer>/pipeline:v1.2.3
```

Durchsuchen Sie alle Releases unter
[github.com/bbvch-ai/aihub-core/releases](https://github.com/bbvch-ai/aihub-core/releases).

______________________________________________________________________

## Updates

### Core-Plattform-Updates

Laden Sie das neue Release-Bundle von [GitHub Releases](https://github.com/bbvch-ai/aihub-core/releases) herunter und
entpacken Sie es neben Ihrem aktuellen Deployment:

```bash
# Download the new version
VERSION="v1.3.0"
curl -L "https://github.com/bbvch-ai/aihub-core/releases/download/${VERSION}/swissaihub-${VERSION}.tar.gz" \
  | tar -xz -C /tmp/swissaihub-update

# Copy your existing .env into the new bundle
cp .env /tmp/swissaihub-update/.env

# Review any new environment variables added in the release
diff <(grep -oP '^[A-Z_]+=' .env.template) <(grep -oP '^[A-Z_]+=' /tmp/swissaihub-update/.env.template)

# Replace the deployment files
cp -r /tmp/swissaihub-update/* .

# Pull new images and restart
docker compose pull
docker compose up -d
```

Ein Release mit Datenmigration sichert die Dokumentdatenbank, bevor es migriert, siehe
[Releases mit Datenmigration](#releases-mit-datenmigration).

Abwärtskompatible Updates (Patch- und Minor-Versionen) erfordern lediglich das Pulling neuer Images und einen Neustart.
Die `docker-compose.yml` des Release-Bundles referenziert bereits die korrekten versionsgebundenen Image-Tags.
Kundenseitiger Code läuft unverändert weiter.

Major Core-Updates mit Breaking Changes erfordern koordinierte Updates. Kundenseitiger Code muss aktualisiert werden, um
mit der neuen Core-Version zu funktionieren. Sowohl Core- als auch kundenseitiger Code werden während eines
Wartungsfensters gemeinsam aktualisiert.

### Neue Speicher-Buckets

`seaweedfs-init` legt bei jedem Lauf alle fehlenden SeaweedFS-Buckets an, und `docker compose up -d` startet es bei
jedem Aufruf erneut. Das obige Update legt deshalb die Buckets an, die ein Release hinzufügt. Nur ein Update, das
ausgewählte Services startet, etwa `docker compose up -d <service>` oder `--no-deps`, überspringt es. Führen Sie es dann
selbst aus:

```bash
docker compose up seaweedfs-init
```

Ein fehlender Bucket scheitert zur Laufzeit, nicht beim Start. Ohne den Bucket `parse-cache` scheitert jedes
MinerU-Parsing eines Dokuments mit `NoSuchBucket`. Office-Dokumente werden weiterhin geparst, nur ohne Cache, sodass
jeder Lesevorgang sie erneut konvertiert und eine Warnung protokolliert. Der Bucket speichert geparste Dokumente nach
Inhalts-Hash zwischen, und Einträge laufen nach 7 Tagen ab. Ein abgelaufener Eintrag wird erneut geparst, daher braucht
nichts davon ein Backup.

Der Bucket `sandbox-files` enthält den Einweg-Spiegel des Code-Sandbox-Home-Verzeichnisses jedes Benutzers (die Dateien
hinter **Meine Dateien**). Er wird auf die gleiche Weise angelegt und benötigt `SANDBOX_MIRROR_S3_ACCESS_KEY`,
`SANDBOX_MIRROR_S3_SECRET_KEY`, `SANDBOX_MIRROR_INTERVAL_SECONDS` und `SANDBOX_MIRROR_MAX_HOME_MB` in Ihrer `.env` (der
Prüfschritt oben zeigt sie an). Einer `.env` aus einem früheren Release fehlt `SANDBOX_MIRROR_MAX_HOME_MB`; ergänzen Sie
den Schlüssel (leer kopiert jedes Home-Verzeichnis vollständig, wie bisher). Der Spiegel verwendet eine auf diesen
Bucket beschränkte S3-Identität, erstellen Sie `seaweedfs-s3` daher neu, damit die Identität wirksam wird. In der
Sandbox gelöschte oder überschriebene Dateien werden 7 Tage lang unter `.deleted/` aufbewahrt.

### Ablauf von Bucket-Inhalten

Vier Bereiche laufen von selbst ab: `dagster` nach 1 Tag sowie `parse-cache`, `sandbox-files/.deleted/` und
`agent-files` nach 7 Tagen. Der einmalig laufende Service `seaweedfs-ttl-init` schreibt diese bei jedem Lauf als
TTL-Regeln des SeaweedFS-Filers, und ein Start von `seaweedfs-init` startet ihn mit, sodass auch
`docker compose up seaweedfs-init` sie anwendet. Sein Log listet jede Regel auf, die er geprüft hat:

```bash
docker compose logs seaweedfs-ttl-init
```

Konnte eine Regel nicht geschrieben werden, erscheint der Service als `Exited (1)`, und sein Log nennt die fehlende
Regel. Der Rest des Stacks startet trotzdem, aber Objekte, die bis zum nächsten erfolgreichen Lauf geschrieben werden,
laufen nie ab. Führen Sie ihn erneut aus, sobald der Filer erreichbar ist:

```bash
docker compose up seaweedfs-ttl-init
```

Der Ablaufzeitpunkt eines Objekts wird beim Schreiben festgelegt. Eine geänderte Regel betrifft nur neue Objekte.

::: warning
Wenden Sie auf diese Buckets niemals eine S3-Lifecycle-Konfiguration (`put-bucket-lifecycle-configuration`) an. Seit
SeaweedFS 4.32 lassen Lifecycle-Konfigurationen Objekte nur über einen Admin- und Worker-Service ablaufen, den die
Plattform nicht betreibt, und seit 4.24 löscht das Anwenden einer solchen Konfiguration die TTL-Regel, die SeaweedFS
4.01 für diesen Bucket angelegt hat, sodass nichts mehr abläuft, was danach geschrieben wird. Siehe ADR
`2026_10_27_bucket_expiry_via_filer_ttl`.
:::

### Zustand des SeaweedFS-Masters

Der Master speichert die Identität des Clusters in seinem Datenverzeichnis. Geht dieses Verzeichnis verloren oder wird
es aus einem anderen Zeitpunkt als die Volume-Daten wiederhergestellt, legt der Master keine Volumes mehr an, sobald ein
Volume-Server die ihm bekannte Identität meldet, und Schreibvorgänge scheitern, sobald die vorhandenen Volumes voll
sind. Nachdem Sie geprüft haben, dass keine Daten fehlen, nehmen Sie das Anlegen von Volumes wieder auf:

```bash
docker compose exec seaweedfs-master sh -c 'echo volume.growth.resume | weed shell -master=localhost:9333'
```

Erstellen Sie vor einem SeaweedFS-Upgrade einen gemeinsamen Snapshot aller `seaweedfs-*`-Volumes und von etcd, und
stellen Sie sie gemeinsam wieder her.

### Aufbewahrung des LiteLLM-Spend-Logs

Der Spend Log von LiteLLM speichert standardmässig keinen Text von Prompts oder Antworten und löscht seine Zeilen pro
Aufruf nach einer Anzahl Tage, die jedes Deployment festlegt. Ergänzen Sie beide Schlüssel in Ihrer `.env` vor
`docker compose up -d`:

- `LITELLM_STORE_PROMPTS_IN_SPEND_LOGS='false'`. Setzen Sie `true` nur, wenn Ihr Auftragsverarbeitungsvertrag das
  Speichern des Texts von Prompts und Antworten abdeckt.
- `LITELLM_SPEND_LOG_RETENTION_DAYS='90'`, in ganzen Tagen und ohne Einheit. Wählen Sie die Zahl, die Ihr
  Auftragsverarbeitungsvertrag nennt. Deployments, die die Zeilen pro Aufruf länger benötigen, müssen den Wert vor dem
  Upgrade setzen.

Ein falscher Aufbewahrungswert hindert LiteLLM nicht am Start. Ein leerer Wert oder einer, der keine Zahl ist, schaltet
die Bereinigung aus, und LiteLLM protokolliert nur eine Warnung, wenn der Job läuft. LiteLLM liest nur die führende Zahl
und Einheit, daher ändert eine Einheit die Bedeutung: `90d` bleibt 90 Tage, aber `90h` bewahrt 90 Stunden auf. Prüfen
Sie nach der ersten Nacht, ob der Wert akzeptiert wurde; keine Ausgabe bedeutet, dass er es wurde:

```bash
docker compose logs litellm 2>&1 | grep "Invalid maximum_spend_logs_retention_period"
```

Der Job läuft jede Nacht um 02:00 Uhr (UTC, sofern der Container nicht `TZ` setzt) und löscht jede Zeile, die älter als
die Aufbewahrungsdauer ist. Vor diesem Release lief die Bereinigung fast nie, weil sie 30 Tage ab jedem Neustart von
LiteLLM zählte. Die ersten Nächte bauen daher einen Rückstand ab, höchstens etwa 500.000 Zeilen pro Nacht. Eine Nacht,
in der der Job nicht fertig wurde, protokolliert die Warnung `Spend log cleanup run finished: outcome=budget_exhausted`
(oder `outcome=batch_cap_reached`), und die nächste Nacht setzt fort. Eine Nacht, in der LiteLLM um 02:00 Uhr nicht
läuft, wird übersprungen, und der nächste Lauf löscht alles, was in der Zwischenzeit abgelaufen ist. So schätzen Sie,
wie viele Nächte der Rückstand braucht; ersetzen Sie dabei `90`, den Standardwert, durch die Aufbewahrungsdauer Ihres
Deployments:

```bash
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d litellm -tA' <<'SQL'
select count(*) as rows_to_delete, ceil(count(*) / 500000.0) as nights
from "LiteLLM_SpendLogs" where "startTime" < now() - interval '90 days';
SQL
```

Gelöschte Zeilen verschwinden auch von der Seite **Logs** der LiteLLM-Oberfläche, die danach nur noch die Tage innerhalb
der Aufbewahrungsdauer zeigt. Die Nutzungsansichten und Kostenberichte lesen die Tagessummen von LiteLLM, die der Job
nie löscht.

Ist `LITELLM_LOG=INFO` für den Service `litellm` gesetzt, protokolliert LiteLLM zusätzlich beim Start
`Spend log cleanup scheduled with cron: 0 2 * * *` und `Spend log cleanup run finished: outcome=completed`, sobald der
Lauf einer Nacht alles Abgelaufene gelöscht hat. Ohne diese Einstellung erscheinen nur die oben genannten Warnungen.

Zeilen, die vor dem Upgrade geschrieben wurden, behalten ihre Prompts und Antworten, bis sie älter als die
Aufbewahrungsdauer sind, und Backups halten Kopien während `BACKUP_RETENTION_DAYS`. Postgres verwendet den Platz
gelöschter Zeilen wieder, gibt ihn aber nicht an die Festplatte zurück.

### OpenWebUI 0.12.5

Das Release, das OpenWebUI von 0.11.4 auf 0.12.5 aktualisiert, ändert beim ersten Start die Datenbank von OpenWebUI.
Eine ältere OpenWebUI-Version kann danach nicht mehr mit ihr arbeiten, und eine Rückkehr zu 0.11.4 erfordert das
Wiederherstellen der Datenbank. Vor `docker compose up -d`:

1. Sichern Sie die Datenbank von OpenWebUI:

   ```bash
   docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc openwebui' > openwebui-before-0.12.5.dump
   ```

2. Listen Sie die eigenen Milvus-Collections von OpenWebUI auf. Collections ohne das Präfix `open_webui_` gehören zu den
   Wissensdatenbanken und werden nicht angetastet.

   ```bash
   docker compose exec open-webui sh -c 'curl -s -X POST "$MILVUS_URI/v2/vectordb/collections/list" \
     -H "Authorization: Bearer $MILVUS_TOKEN" -H "Content-Type: application/json" \
     -d "{\"dbName\":\"$MILVUS_DB\"}"' | grep -o 'open_webui_[a-z0-9_]*'
   ```

   Beim ersten Start kopiert OpenWebUI jede davon in eine neue Collection und beendet den Start erst, wenn jede Kopie
   fertig ist. Ist die Liste nicht leer, sichern Sie auch Milvus, und lassen Sie den ersten Start mit einem einzigen
   OpenWebUI-Worker laufen: Jeder Worker startet die Kopie, und die acht Worker eines Produktions-Deployments könnten
   gegenseitig ihre Kopien verwerfen. Legen Sie `openwebui-one-worker.yml` neben `docker-compose.yml` an:

   ```yaml
   services:
     open-webui:
       environment:
         UVICORN_WORKERS: "1"
   ```

   Starten Sie dann OpenWebUI allein, warten Sie, bis es healthy ist, und fahren Sie mit dem vollständigen Update fort:

   ```bash
   docker compose pull
   docker compose -f docker-compose.yml -f openwebui-one-worker.yml up -d --wait open-webui
   docker compose up -d
   ```

`docker compose up -d` stoppt den alten OpenWebUI-Container, bevor es den neuen startet, was die Migrationen
voraussetzen: Lassen Sie nie zwei OpenWebUI-Versionen gleichzeitig mit derselben Datenbank laufen.

Nach dem Update:

- Benutzer, die nie eine Sprache gewählt haben, starten jetzt auf Englisch, unabhängig von der Sprache ihres Browsers.
  `openwebui-init` stellt eine von früheren Releases gespeicherte Standardsprache `de` auf `en-US` um. Benutzer wählen
  ihre Sprache unter **Settings > General**.
- Ein Browser, der den Chat in den Tagen vor dem Update geöffnet hat, kann noch das vorherige OpenWebUI aus seinem Cache
  laden. Ein vollständiges Neuladen (`Ctrl+Shift+R`, oder `Cmd+Shift+R` unter macOS) lädt das neue. Ab 0.12.5 weist
  OpenWebUI Browser an, bei jedem Besuch nach einer neueren Seite zu suchen, daher brauchen spätere Updates das nicht
  mehr.

### Kundenseitige Code-Updates

Kundenseitiger Code kann unabhängig aktualisiert werden, wenn die Core-Versionsfixierung unverändert bleibt.
Aktualisieren Sie die Kunden-Image-Tags in `docker-compose.yml`, ziehen Sie die neuen Images und starten Sie die
Kunden-Services neu.

Wenn kundenseitiger Code eine neue Core-Version übernimmt, aktualisieren Sie die Core-Versionsfixierung in
`pyproject.toml`, erstellen Sie die Kunden-Images neu und deployen Sie dann sowohl Core- als auch Kunden-Updates
zusammen.

______________________________________________________________________

## Rollbacks

### VM-Snapshots

VM-Snapshots erfassen den gesamten Systemzustand. Ein Rollback stellt die komplette VM aus einem Pre-Update-Snapshot
wieder her und setzt alle Services gleichzeitig in ihren vorherigen Zustand zurück.

### Versionstags

Wenn die Daten mit der vorherigen Version kompatibel bleiben, führen Sie ein Rollback durch, indem Sie das vorherige
Release-Bundle herunterladen, Ihre `.env`-Datei wiederherstellen und neu starten:

```bash
# Download the previous version's bundle
PREVIOUS="v1.2.3"
curl -L "https://github.com/bbvch-ai/aihub-core/releases/download/${PREVIOUS}/swissaihub-${PREVIOUS}.tar.gz" \
  | tar -xz -C /tmp/swissaihub-rollback

# Restore previous compose and configs, keep your .env
cp .env /tmp/swissaihub-rollback/.env
cp -r /tmp/swissaihub-rollback/* .

# Roll back
docker compose pull
docker compose up -d
```

Core- und kundenseitiger Code können unabhängig voneinander zurückgerollt werden, wenn sie separat aktualisiert wurden.
Wenn beide zusammen aktualisiert wurden, rollen Sie zuerst den Core und dann den kundenseitigen Code zurück.

::: warning Dienste mit ausschliesslich vorwärtsgerichteten Migrationen lassen sich so nicht zurückrollen
«Wenn die Daten kompatibel bleiben» ist die entscheidende Bedingung, und sie gilt nicht für jeden Dienst. Langfuse führt
beim Start ausschliesslich vorwärtsgerichtete Postgres- und ClickHouse-Migrationen aus. Sobald ein Update diese
angewendet hat, stellt das Herunterladen des vorherigen Bundles die älteren **Binaries** gegen das neuere **Schema**
wieder her. Einen unterstützten Downgrade-Pfad gibt es nicht.

Auch das Wiederherstellen eines Backups von vor dem Update ist kein Rollback: Die Wiederherstellung prüft nur, ob die
erwarteten Artefakte vorhanden sind, enthält keine Schema-Versionsmarkierung und setzt Postgres und ClickHouse
unabhängig voneinander zurück — ohne Konsistenzprüfung zwischen beiden und ohne anschliessenden Migrationsschritt.

Erstellen Sie vor einem Release-Update, das Langfuse anhebt, ein Backup, das Sie als einmalig betrachten, und planen Sie
die Wiederherstellung vorwärts statt als Rollback.
:::

### Releases mit Datenmigration

Manche Releases ändern die Form gespeicherter Plattformdaten. Ihre Datenmigrationen laufen im einmaligen Dienst
`migrate`, auf den alle anderen Dienste warten. Eine Migration läuft so einmal pro Update, und eine fehlgeschlagene
stoppt `docker compose up`, bevor ein Dienst Anfragen bedient. Das Herunterladen des vorherigen Bundles setzt den Code
zurück, nicht die Daten, deshalb brauchen diese Releases die folgenden Schritte. Sie gelten ab dem ersten Release, das
den Dienst `migrate` enthält; frühere Releases haben keinen, und es gelten die Schritte unter
[Versionstags](#versionstags). Die Begründung jeder Regel steht im ADR
[`2026_09_22_migrate_from_mongoengine_to_beanie`](/arc42/decisions/2026_09_22_migrate_from_mongoengine_to_beanie.md), in
dessen Nachtrag vom 2026-12-07.

#### Das Backup vor der Migration

Hat ein Update Migrationen anzuwenden, sichert die Plattform zuerst die Dokumentdatenbank (FerretDB) in den
Backup-Bucket, migriert dann und startet danach die Dienste. Währenddessen läuft nichts anderes, deshalb braucht das
Backup keine Ausfallzeit über das Update hinaus, und ein Update ohne Migrationen erstellt kein Backup. Diese Backups
werden getrennt von den täglichen Backups aufbewahrt (siehe [Backup und Wiederherstellung](../4_backup_and_recovery/))
und erscheinen nicht in `full_restore_job`.

Dauert das Sichern der Dokumentdatenbank bei jedem solchen Update für Ihre Installation zu lange, setzen Sie
`MIGRATION_PRE_BACKUP_ENABLED=false` in `.env` und erstellen vor jedem Update ein eigenes Backup, etwa einen VM-Snapshot
oder einen Lauf von `backup_job`. `migrate` verweigert dann das Anwenden von Migrationen, bis Sie dieses Backup für den
Lauf bestätigen:

```bash
docker compose run --rm -e MIGRATION_BACKUP_CONFIRMED=true migrate
docker compose up -d
```

#### Zurückrollen

Rollen Sie in dieser Reihenfolge zurück. Die Rückwärtsmigrationen liegen im **neueren** Release, deshalb laufen sie,
bevor dessen Dateien ersetzt werden:

```bash
# 1. With the newer release still in place, undo its migrations back to the version you return to
PREVIOUS="v1.2.3"
docker compose run --rm migrate rollback --to-version "${PREVIOUS}"

# 2. Then deploy the previous bundle as under "Version tags"
curl -L "https://github.com/bbvch-ai/aihub-core/releases/download/${PREVIOUS}/swissaihub-${PREVIOUS}.tar.gz" \
  | tar -xz -C /tmp/swissaihub-rollback
cp .env /tmp/swissaihub-rollback/.env
cp -r /tmp/swissaihub-rollback/* .
docker compose pull
docker compose up -d
```

`rollback` ändert nichts und bricht mit einem Fehler ab, wenn keine Version angegeben ist, wenn die Version kein
getaggtes Release ist (Nightly-Builds sind keine Rollback-Ziele) oder wenn eine Migration dazwischen nicht rückgängig zu
machen ist. Der letzte Fall ist ein Release, das Daten entfernt hat, die die ältere Version noch liest: Die Plattform
liefert eine solche Änderung ein Release nach dem Code aus, der das Feld nicht mehr liest. Ein Rollback um ein Release
funktioniert deshalb immer, ein weiteres möglicherweise nicht. Stellen Sie in diesem Fall stattdessen das Backup vor der
Migration wieder her, siehe unten.

Jeder Lauf von `rollback` wird protokolliert: wer ihn ausgeführt hat, aus welchem Release und mit welcher Zielversion.

#### Das Backup vor der Migration wiederherstellen

Stellen Sie es wieder her, wenn `rollback` nicht helfen kann. Starten Sie die Wiederherstellung des Backups vor der
Migration in der Dagster-Oberfläche des Backups, wählen Sie das zu Beginn des Updates erstellte Backup und stellen Sie
dann das vorherige Bundle wie in Schritt 2 oben bereit. Starten Sie das neuere Release nach der Wiederherstellung nicht
erneut: Sein Schritt `migrate` würde dieselben Migrationen noch einmal anwenden. Das Backup entstand, während kein
Dienst lief, deshalb gehen bei einer Wiederherstellung direkt nach dem Update keine Daten verloren; je länger das neuere
Release Benutzern gedient hat, desto mehr ihrer Daten verwirft die Wiederherstellung.

#### Wenn `migrate` das Update stoppt

| `migrate` meldet                                                          | Was passiert ist                                                                      | Was zu tun ist                                                                                                                                                                                                                        |
| ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Die Datenbank steht auf einer Migration, die dieses Release nicht enthält | Ein älteres Release wurde gegen Daten gestartet, die ein neueres Release migriert hat | Stellen Sie das neuere Release wieder bereit, führen Sie dessen `rollback --to-version` aus und stellen Sie dann das ältere bereit. Es gibt keine Übersteuerung: Das ältere Release würde seine Migrationen ein zweites Mal anwenden. |
| Ein Backup muss bestätigt werden                                          | Migrationen stehen an, und `MIGRATION_PRE_BACKUP_ENABLED=false` ist gesetzt           | Erstellen Sie ein eigenes Backup und führen Sie `migrate` einmal mit `MIGRATION_BACKUP_CONFIRMED=true` aus                                                                                                                            |
| Das Backup vor der Migration ist fehlgeschlagen                           | Das Update stoppte vor dem Migrieren, die Daten sind unverändert                      | Beheben Sie die Ursache (oft fehlender Platz im Backup-Bucket) und führen Sie das Update erneut aus                                                                                                                                   |
| Eine Migration ist fehlgeschlagen                                         | Das Update stoppte, bevor ein Dienst startete                                         | Beheben Sie die Ursache und führen Sie das Update erneut aus: Migrationen sind für erneute Läufe geschrieben. Führen Sie **kein** `rollback` aus; es würde stattdessen die vorherige, gesunde Migration rückgängig machen.            |

Eine vollständige Wiederherstellung mit `full_restore_job` setzt alle Dienste auf den Zeitpunkt eines täglichen Backups
zurück und verwirft alle seither geschriebenen Daten. Um eine Datenmigration rückgängig zu machen, ist sie nicht nötig:
Das Backup vor der Migration deckt die einzigen Daten ab, die eine Migration ändert.

______________________________________________________________________

## Kompatibilität

Kundenseitiger Code fixiert sich auf bestimmte Core-Versionen, um die Stabilität zu gewährleisten. Eine
Kompatibilitätsmatrix verfolgt, welche Kundenversionen mit welchen Core-Versionen funktionieren:

| Kundenversion | Core-Version | Status      | Anmerkungen            |
| ------------- | ------------ | ----------- | ---------------------- |
| v1.0.0        | v0.1.2       | Legacy      | Ende der Unterstützung |
| v1.1.0        | v1.2.3       | Unterstützt | Aktuelle Produktion    |
| v1.2.0        | v1.2.3       | Unterstützt | Neueste Funktionen     |
| v2.0.0        | v2.3.4       | Testphase   | Nächste Major Release  |

Staging-Umgebungen sollten der Produktionsinfrastruktur entsprechen und repräsentative Datensätze verwenden, um die
Kompatibilität vor Produktions-Updates zu testen.

______________________________________________________________________

## Monitoring

Der Observability Stack umfasst Langfuse für KI-spezifisches Tracing, OpenTelemetry für verteiltes Tracing und optional
SigNoz Cloud für externe Metriken und Logs. Überwachen Sie Core-Services (API, Web, Dagster) und Kunden-Services
(Agents, Pipelines, Prozesse) während und nach Updates.

______________________________________________________________________

## Kontinuierliche Postgres-Wartung

Die Plattform beinhaltet eine automatisierte Datenbankwartung, die Operatoren nicht manuell planen müssen. Zwei Jobs
laufen in derselben Dagster-Instanz als Backup (UI unter `http://localhost:3004`) und halten die `dagster`-Datenbank
über die Zeit begrenzt: Das wöchentliche `dagster_cleanup_job` entfernt ausführliche Log-Einträge und temporäre
Framework-Ereignisse aus den `event_logs`, und das monatliche `postgres_repack_job` gibt über `pg_repack` Speicherplatz
auf der Festplatte frei. Beide sind gegenseitig exklusiv mit Backups über die Tag-Concurrency des Dagster
Run-Coordinators.

Das sorgt dafür, dass der Postgres-Footprint eines 5 Jahre alten Deployments mit dem eines 3 Monate alten vergleichbar
bleibt. Siehe [Backup und Wiederherstellung](../4_backup_and_recovery/#kontinuierliche-postgres-wartung) für
Aufbewahrungsfristen und den `MAINTENANCE_DISABLED` Kill-Switch.

______________________________________________________________________

## Verwandte Dokumentation

- [Deployment-Optionen](../1_deployment_options/) – Pro-Instanz-Architektur
- [Multi-Tenancy](../../16_multi_tenancy/) – Logische Trennung innerhalb von Instanzen
- [Backup und Wiederherstellung](../4_backup_and_recovery/) – Backup-Strategien
- [Core-Komponenten](../../../1_vision_and_positioning/3_core_components/) – Komponentenabhängigkeiten
