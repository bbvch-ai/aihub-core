---
title: Einrichten von Mandanten
source_sha: 0971d7b42bd7036365d39ec52d24d1493a97c58c75008239eaf2da190613dc06
---

# Einrichten von Mandanten

Das Erstellen von Mandanten erfordert die Planung Ihrer Organisationsstruktur und das Verständnis, welche Aufgaben jede
Benutzergruppe ausführen können sollte. Dieses Kapitel behandelt praktische Ansätze für das Mandanten-Design.

## Planung Ihrer Mandantenstruktur

Beginnen Sie damit, die Gruppen zu identifizieren, die getrennte Arbeitsbereiche benötigen. Häufige Muster:

**Organisationshierarchie**: Systemadministratoren, Manager und Abteilungen erhalten jeweils einen eigenen Mandanten.
Dies trennt technische Operationen von der Geschäftsverwaltung und der täglichen Arbeit.

**Geschäftseinheiten**: Marketing, Vertrieb, Engineering, Operations erhalten jeweils einen Mandanten. Sie teilen sich
einige Ressourcen (unternehmensweite Agents), haben aber einheitsspezifische Agents.

**Kundenisolation**: Jeder Kunde erhält einen eigenen Mandanten. Nützlich für Service Provider oder SaaS-Deployments,
bei denen Kunden niemals die Daten oder Agents anderer Kunden sehen dürfen.

**Umgebungsseparation**: Entwicklung, Staging und Produktion laufen als separate Mandanten. Entwickler können im
Entwicklungs-Mandanten experimentieren, ohne die Produktionsnutzer zu beeinflussen.

**Compliance-Grenzen**: Gesetzliche Anforderungen können eine Trennung zwischen Entitäten, geografischen Regionen oder
Datenklassifizierungen vorschreiben. Jede regulierte Grenze wird zu einem Mandanten.

## Das Drei-Ebenen-Muster

Die meisten Deployments profitieren von drei Ebenen von Mandanten:

```mermaid
graph TD
    T1[Level 1: Sysadmin Tenant]
    T2[Level 2: Management Tenant]
    T3A[Level 3: Finance Tenant]
    T3B[Level 3: HR Tenant]
    T3C[Level 3: Legal Tenant]

    T1 -->|creates & deploys| Agents[Agent Classes]
    T1 -->|configures| Pipelines[Data Pipelines]
    T2 -->|creates instances| AgentInst[Agent Instances]
    T2 -->|creates & manages| T3A
    T2 -->|creates & manages| T3B
    T2 -->|creates & manages| T3C
    AgentInst -->|assigned to| T3A
    AgentInst -->|assigned to| T3B
    AgentInst -->|assigned to| T3C

    style T1 fill:#ffebee
    style T2 fill:#fff3e0
    style T3A fill:#e8f5e9
    style T3B fill:#e8f5e9
    style T3C fill:#e8f5e9
```

### Ebene 1: Systemadministration

Erstellen Sie einen Mandanten für Personen, die die Plattforminfrastruktur warten. Diese Benutzer:

- Deployen Agent- und Prozess-Code auf der Plattform
- Konfigurieren Daten-Pipelines für das Ingestieren von Dokumenten
- Verwalten Plattform-Services und Monitoring
- Haben vollen Zugriff auf alle Plattformfunktionen

Dies sind typischerweise 2-5 Personen: Ihr DevOps-Team, Lead-Entwickler oder IT-Mitarbeiter, die für die Plattform
verantwortlich sind.

### Ebene 2: Geschäftsadministration

Erstellen Sie einen Mandanten für Personen, die die Plattform für Geschäftsbenutzer administrieren. Diese Benutzer:

- Erstellen und konfigurieren neue Mandanten
- Fügen Benutzer zu Mandanten hinzu und weisen Rollen zu
- Erstellen Agent-Instanzen aus deployten Klassen
- Überwachen die Agent-Performance und führen Evaluationen durch
- Verwalten Wissensdatenbanken (Ingestionsstatus anzeigen, Probleme beheben)

Dies sind Business-Analysten, Projektmanager oder Abteilungsleiter, die die Bedürfnisse der Organisation verstehen, aber
keinen Code schreiben.

> In der aktuellen Implementierung erfordert das **Erstellen und Konfigurieren von Mandanten** (Schritte 1–3 unten) die
> `AIHubSysAdmin`-Realm-Rolle. Gewähren Sie diese den Personen, die diese Rolle der Ebene 2 ausfüllen, damit sie den
> Mandanten-Lebenszyklus verwalten können; die verbleibenden Aktivitäten der Ebene 2 (Agent-Instanzen, Evaluationen,
> Wissen) sind gewöhnliche In-Mandanten-Admin-Aufgaben.

### Ebene 3: Endbenutzer

Erstellen Sie Mandanten für Personen, die Agents nutzen, um Aufgaben zu erledigen. Diese Benutzer:

- Chatten mit Agents, die für ihre Rolle relevant sind
- Nehmen an Prozessen teil, die ihre Abteilung betreffen
- Können keine administrativen Oberflächen sehen oder Agent-Instanzen erstellen

Dies sind alle anderen in Ihrer Organisation.

## Erstellen eines Mandanten

Ein Mandant existiert in **zwei Speichern**: einer Keycloak-Gruppe unter `/tenants/<id>` (die Quelle der Wahrheit für
die Existenz und Mitgliedschaft des Mandanten) und dem eigenen Metadaten-Speicher der Plattform (Anzeigename,
Beschreibung, Zugriffsregeln). Das Erstellen eines Mandanten bedeutet daher, **zuerst die Keycloak-Gruppe zu erstellen
und dann Metadaten daran anzuhängen** über die Mandanten-Administrations-UI. Die Reihenfolge ist wichtig – Sie können
keinen Mandanten konfigurieren, dessen Keycloak-Gruppe noch nicht existiert.

::: warning Erforderliche Rolle: `AIHubSysAdmin`
Die Mandantenadministration wird durch die **`AIHubSysAdmin`** Keycloak-Realm-Rolle gesteuert. Nur Benutzer mit dieser
Realm-Rolle sehen die Einstiegspunkte der Mandantenadministration und können den Erstellungs-/Konfigurationsfluss
erreichen. Eine reguläre Mandanten-Admin-Rolle (z. B. `AIHubAdmin`) ist **nicht** ausreichend – diese Rolle
administriert _innerhalb_ eines Mandanten, nicht den Mandanten-Lebenszyklus selbst.
:::

### Schritt 1 – Erstellen der Keycloak-Gruppe (Voraussetzung)

Öffnen Sie die **Keycloak-Admin-Konsole**, wechseln Sie zum **Swiss AI-Hub (`aihub`) Realm** und gehen Sie zu **Groups →
`tenants`**. Klicken Sie auf der Registerkarte **Child groups** auf **Create group** und geben Sie die ID des Mandanten
ein – zum Beispiel `finance`. Dies erstellt die Gruppe `/tenants/finance`.

![Erstellen der Mandantengruppe unter /tenants/ in der Keycloak-Admin-Konsole](../../../../media/platform/creating_tenants/01_keycloak_create_group.png)

Die Gruppen-ID wird zum unveränderlichen Bezeichner des Mandanten. Verwenden Sie einen kurzen, kleingeschriebenen,
URL-sicheren Slug (`finance`, `acme-corp`, `production`); der menschenlesbare Anzeigename wird später als Metadaten
festgelegt.

> Mandantengruppen werden auch automatisch durch IDP-zu-Mandanten-Mappings erstellt (siehe _IDP-basierte
> Mandantenzuweisung_). Diese Gruppen kommen **Nicht konfiguriert** an und erscheinen genau im selben
> Konfigurationsfluss, der unten beschrieben wird.

### Schritt 2 – Mandantenadministration öffnen

Die Mandantenadministration ist eine **separate, nur für Systemadministratoren zugängliche Anwendung**, die unter
`sysadmin.<Ihre-Domain>` (in der lokalen Entwicklung: `http://localhost:3334`) bereitgestellt wird. Sie müssen diese URL
nicht eingeben – erreichen Sie sie über die Hauptanwendung auf eine von zwei Weisen:

- **Mandanten-Umschalter** in der oberen Leiste → **Mandantenadministration** (nur für `AIHubSysAdmin`-Benutzer
  sichtbar), oder
- die **Mandantenadministration**-Karte auf dem **Mandanten-Auswahlbildschirm** (`/select-tenant`).

![Der Einstiegspunkt zur Mandantenadministration auf dem Mandanten-Auswahlbildschirm](../../../../media/platform/creating_tenants/02_enter_tenant_administration.png)

Beide Wege führen Sie zur Seite **Mandanten** (`/tenants`), die jeden Mandanten und seinen Status auflistet (Aktiv,
Verwaist, Nicht konfiguriert — siehe [Mandantenstatus](#mandantenstatus)).

Die obere Leiste wechselt zwischen **Tenants** und der **Zugriffsmatrix** (`/access-matrix`), die den Zugriff von bis zu
sieben Mandanten auf jede Ressource nebeneinander zeigt (siehe
[Zugriffsmatrix](../4_access_control/#zugriffsmatrix-sysadmin)).

### Schritt 3 – Mandanten konfigurieren

Klicken Sie auf der Seite **Mandanten** auf die gestrichelte Karte **Neuer Mandant**. (Wenn die Karte deaktiviert ist,
gibt es noch keine nicht konfigurierten Keycloak-Gruppen – gehen Sie zurück zu Schritt 1.) Der Dialog **Mandanten
konfigurieren** hängt Metadaten an Ihre Keycloak-Gruppe an:

![Die Seite „Mandanten“ mit der Karte „Neuer Mandant“](../../../../media/platform/creating_tenants/03_new_tenant_card.png)

- **Keycloak Mandanten-ID** – ein Dropdown-Menü der Keycloak-Gruppen unter `/tenants/`, die noch keine Metadaten haben.
  Wählen Sie die Gruppe aus, die Sie in Schritt 1 erstellt haben (z. B. `finance`).
- **Mandantenname** – der menschenlesbare Anzeigename, den Benutzer bei der Auswahl eines Mandanten sehen
  („Finanzabteilung“, „Kunde – Acme Corp“, „Produktion“). Muss eindeutig sein.
- **Beschreibung** – wofür der Mandant ist. Hilft aktuellen und zukünftigen Administratoren, seinen Zweck zu verstehen.
- **Zugriffsregeln** – optionale Regeln, die den **maximalen Umfang** für jeden im Mandanten definieren (siehe
  [Mandantenumfang festlegen](#mandantenumfang-festlegen)). Sie können dies leer lassen und später verfeinern.

![Der Dialog „Mandanten konfigurieren“ mit der nicht konfigurierten Keycloak-Gruppe im Dropdown „Keycloak Mandanten-ID“](../../../../media/platform/creating_tenants/04_configure_tenant_dialog.png)

Klicken Sie auf **Speichern**. Die Plattform initialisiert die Standardrollen des Mandanten, fügt den initialisierten
Superuser (`SUPERUSER_EMAIL`) der Keycloak-Gruppe des Mandanten hinzu und schreibt die Metadaten, die festhalten, welche
Rollen spätere Mitglieder erhalten (`AIHubTenantUser`). Der Mandant wird sofort **Aktiv** und ist für seine Mitglieder
auswählbar. Gewähren seine Zugriffsregeln den Universal Agent, erhält er kurz darauf auch einen Standardassistenten;
siehe [Der Standardassistent](#der-standardassistent).

![Der neu erstellte Mandant wird in der Mandantenliste als „Aktiv“ angezeigt](../../../../media/platform/creating_tenants/05_tenant_active.png)

Die Open-WebUI-Einstellungen des Mandanten verwalten Chat-Modifikationen, einschliesslich des lokalisierten Mods Chat
disclaimer. Die Konfiguration ist unter [Open WebUI-Modifikationen](../../10_chat_ui/16_openwebui_mods/) beschrieben.

> Es gibt kein separates „Umfang“-Feld im Erstellungsformular. Mandantengrenzen werden durch **Zugriffsregeln**
> ausgedrückt, die Sie zum Zeitpunkt der Erstellung festlegen oder später über die Registerkarte **Übersicht** des
> Mandanten bearbeiten können.

### Der Standardassistent

Ein hier konfigurierter Mandant und der Startup-Mandant einer neuen Installation erhalten einen fertigen Assistenten
namens „Allgemeiner Assistent“, ein Profil des Universal Agent, damit ihre Mitglieder sofort chatten können. Er wird nur
erstellt, wenn:

- **die Zugriffsregeln des Mandanten den Universal Agent gewähren.** Die Standardregeln tun das, weil
  `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES` `UniversalAgent` enthält. Leere Zugriffsregeln oder Regeln ohne den
  Universal Agent lassen den Mandanten ohne Assistenten;
- **der Universal Agent läuft;** und
- **LiteLLM jedes Modell auflistet, das der Assistent verwendet:** `text-generation/Kimi-K2.6`,
  `text-generation/gemma-4-31B-it`, `embedding/bge-m3` und `reranker/bge`. Aufgelistet heisst, dass LiteLLM das Modell
  kennt, nicht, dass sein Anbieter antwortet. Bis alle vier aufgelistet sind, wartet der Mandant, und der Assistent
  erscheint, sobald sie es sind. GPU-Deployments und Kubernetes-Deployments ohne Infomaniak listen sie nicht auf, ihre
  Mandanten erhalten daher keinen.

Der Assistent erscheint dann innerhalb von etwa zwei Minuten, nachdem der Universal Agent läuft. Mandanten, die über die
Mandantenbereitstellung (`POST /admin/tenants/provision`, die der LCDM-Hub-Sync verwendet) übertragen werden, und
Mandanten, die vor diesem Release bestanden, erhalten keinen.

Der Assistent antwortet in der Sprache des Benutzers, liest die Dateien, die ein Benutzer anhängt, durchsucht die
Wissensdatenbanken, die der Benutzer lesen darf, und liest die Webseiten, die eine Nachricht verlinkt. Der Chat bietet
für ihn die Schalter Web Search und Code Interpreter an, beide ausgeschaltet, bis der Benutzer sie für einen Chat
einschaltet. Er speichert und ruft keine Erinnerungen ab.

Die Rolle `AIHubTenantUser` des Mandanten erhält eine Regel für ihn, `aihub.user.agent.UniversalAgent.<Assistenten-ID>`,
und die Zugriffsregeln des Mandanten eine auf der Stufe, auf der sie den Universal Agent gewähren. Rollen mit weiteren
Assistentenregeln, etwa `AIHubUser`, erreichen ihn ebenfalls.

Nach der Erstellung gehört der Assistent den Administratoren des Mandanten:

- **Änderungen und Löschen sind endgültig.** Die Plattform erstellt ihn nie wieder.
- **Eine gelöschte Rolle `AIHubTenantUser` bleibt gelöscht.** Löscht ein Admin die Rolle, bevor der Assistent existiert,
  wird der Assistent keiner Rolle gewährt.
- **Eine entfernte Regel wird einmal wieder hinzugefügt.** Entfernt ein Admin die Regel des Assistenten aus den
  Zugriffsregeln, bevor der Assistent existiert, fügt die Plattform sie wieder hinzu, solange die Regeln den Universal
  Agent noch gewähren. Gewähren sie ihn nicht mehr, erhält der Mandant keinen Assistenten.
- **Das Löschen des Mandanten löscht seinen Assistenten** einige Minuten später.

Mandanten, deren Zugriffsregeln jeden Assistenten gewähren, etwa `aihub.admin.>` oder `aihub.user.agent.>`, erreichen
auch die Standardassistenten anderer Mandanten und verlieren einen, wenn dessen Mandant gelöscht wird. Siehe
[Zugriffskontrolle](../4_access_control/).

## Mandantenumfang festlegen

Die **Zugriffsregeln** eines Mandanten (das Feld **Zugriffsregeln** im Konfigurationsformular, später auf der
Registerkarte **Übersicht** bearbeitbar) bestimmen den maximalen Zugriff, den jeder in diesem Mandanten haben kann.
Stellen Sie sich diese als das Ziehen einer Grenze um Ressourcen vor.

Für einen Mandanten der Finanzabteilung könnten Sie den Umfang festlegen auf:

- Finanzbezogene Agents (Reporting-Agents, Richtlinien-Agents, Genehmigungs-Workflows)
- Finanz-Wissensdatenbanken (für Manager, die Ingestionsprobleme beheben)
- Spezifische Prozesse (Budgetgenehmigungs-Workflow, Spesenabrechnung)

Ein Benutzer im Finanz-Mandanten kann nicht auf HR-Agents zugreifen, selbst wenn Sie ihm eine Administratorrolle
innerhalb des Finanz-Mandanten geben. Die Mandantengrenze verhindert dies.

### Breit anfangen vs. eng anfangen

Sie haben zwei Ansätze:

**Breiter Umfang**: Geben Sie dem Mandanten zunächst Zugriff auf alles. Benutzer können alle Agents, alle Services, alle
Prozesse sehen. Wenn Sie lernen, was sie tatsächlich benötigen, schränken Sie den Umfang ein, indem Sie den Zugriff auf
ungenutzte Ressourcen entfernen.

**Enger Umfang**: Geben Sie dem Mandanten nur Zugriff auf bestimmte Ressourcen. Wenn Benutzer weitere Funktionen
anfordern, erweitern Sie den Umfang schrittweise.

Ein breiter Umfang ist anfänglich einfacher, erfordert aber später mehr Bereinigung. Ein enger Umfang ist sicherer, aber
Benutzer werden Zugriff anfordern, sobald sie Bedürfnisse entdecken.

Für Endbenutzer-Mandanten (Abteilungen, Kunden) beginnen Sie eng. Diese Benutzer benötigen keine breite Sichtbarkeit –
sie benötigen spezifische Tools. Für Management-Mandanten beginnen Sie breit, da diese Benutzer Flexibilität benötigen,
um die Plattform zu administrieren.

## Rollen innerhalb von Mandanten konfigurieren

Das Speichern eines neuen Mandanten **initialisiert automatisch eine Reihe von Standardrollen**, sodass der Mandant
sofort nutzbar ist. Um diese zu überprüfen oder zu erweitern, öffnen Sie den Mandanten aus der Mandantenliste und
wechseln Sie zur Registerkarte **Rollen** (`/tenants/<id>/roles`). Rollen definieren, was Benutzer innerhalb der
Mandantengrenzen tun können; jede Rolle trägt ihre eigenen Zugriffsregeln, die durch die des Mandanten begrenzt sind.

Für einen Abteilungs-Mandanten könnten Sie hinzufügen:

**Standardbenutzer**: Kann mit Abteilungs-Agents chatten, an Prozessen teilnehmen, aber nichts erstellen oder ändern.

**Teamleiter**: Kann Agent-Instanzen erstellen, Agents für sein Team konfigurieren, Evaluationsergebnisse anzeigen, aber
keine Benutzer verwalten oder Mandanteneinstellungen ändern.

**Abteilungsadministrator**: Volle Kontrolle innerhalb des Abteilungs-Mandanten – kann Benutzer hinzufügen, Rollen
zuweisen, Agents erstellen und alle Abteilungsressourcen verwalten.

Diese Rollen gelten nur innerhalb dieses Mandanten. Ein Benutzer, der im Finanz-Mandanten „Abteilungsadministrator“ ist,
hat keine Privilegien im HR-Mandanten, es sei denn, diese wurden explizit gewährt.

## Rollen an Benutzer zuweisen

Öffnen Sie den Mandanten und wechseln Sie zur Registerkarte **Benutzer** (`/tenants/<id>/users`). Sie listet die der
Plattform bekannten Benutzer auf; für jeden weisen Sie **die Rollen dieses Mandanten zu oder entziehen sie**.

Der Benutzer-_Lebenszyklus_ – das Erstellen von Konten, das Löschen von Konten, das Föderieren von einem externen
Identitätsanbieter – wird in **Keycloak** verwaltet, nicht hier. Ein Benutzer wird Mandantenmitglied durch die
Keycloak-Gruppenmitgliedschaft (die Gruppe `/tenants/<id>`), was auch der Weg ist, wie IDP-basierte Mappings Benutzer
automatisch hinzufügen. Die Registerkarte „Benutzer“ ist der Ort, an dem Sie diesen Mitgliedern ihre In-Mandanten-Rollen
zuweisen.

Benutzer können zu mehreren Mandanten gehören. Jemand könnte sein:

- Standardbenutzer in ihrem Abteilungs-Mandanten
- Teamleiter in einem funktionsübergreifenden Projekt-Mandanten
- Administrator in einem Test-Mandanten zum Ausprobieren neuer Funktionen

## Startverhalten des Mandanten

Wenn sich jemand zum ersten Mal anmeldet, tritt er automatisch dem Startup-Mandanten (dem, den die Plattform beim ersten
Start initialisiert hat – siehe `AIHUB_STARTUP_TENANT_*`) mit den Registrierungsrollen bei. Auf Installationen, die ab
diesem Release eingerichtet werden, gibt der Startup-Mandant späteren Mitgliedern `AIHubTenantUser` (die
Standardmodelle, den Standardassistenten des Mandanten und ihre eigenen Dateien und Erinnerungen); auf älteren
Installationen gibt er ihnen `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`. Konfigurieren Sie die Rollen mit
Umgebungsvariablen:

```bash
AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES='AIHubAdmin,AIHubUser'
AIHUB_USER_SIGNUP_REGULAR_USER_ROLES='AIHubUser'
```

Das erste Mitglied jedes Mandanten erhält die Admin-Rollen, damit jemand den Mandanten sofort administrieren kann.
Spätere Mitglieder erhalten die Rollen, die der Mandant bei seiner Erstellung gespeichert hat (`AIHubTenantUser`), in
einem Mandanten, der vor diesem Release erstellt wurde, dagegen die regulären Rollen. Das erste Mitglied ist, wer sich
zuerst beim Mandanten anmeldet, auch der Superuser: Dass er beim Erstellen der Gruppe des Mandanten hinzugefügt wird,
zählt nicht. Meldet sich der Superuser oder die falsche Person zuerst an, weist ein Systemadministrator der vorgesehenen
Person auf der Registerkarte **Benutzer** des Mandanten die Rolle `AIHubAdmin` zu. Siehe
[Standardrollen und Rollenzuweisung für neue Benutzer](/2_platform/11_access_management/3_default_roles/) (Englisch).

Diese automatische Zuweisung erfolgt nur einmal pro Benutzer. Danach fügen Sie sie bei Bedarf explizit zu anderen
Mandanten hinzu.

## Häufige Konfigurationen

### Einzelnes Unternehmen mit Abteilungen

Systemadministrator-Mandant → Management-Mandant → Ein Mandant pro Abteilung

Manager erstellen Abteilungs-Mandanten und konfigurieren, auf welche Agents jede Abteilung zugreifen kann.
Abteilungsbenutzer sehen nur die Ressourcen ihrer Abteilung.

### Multi-Kunden-SaaS

Systemadministrator-Mandant → Management-Mandant → Ein Mandant pro Kunde

Jeder Kunden-Mandant ist isoliert. Kunden können die Agents oder Daten anderer Kunden nicht sehen. Manager onboarden
neue Kunden, indem sie einen Mandanten erstellen, relevante Agents konfigurieren und die Benutzer dieses Kunden
hinzufügen.

### Beratungsunternehmen

Systemadministrator-Mandant → Management-Mandant → Ein Mandant pro Kundenprojekt

Projekt-Mandanten geben Beratern Zugriff auf klientenspezifische Agents und Wissen. Wenn ein Projekt endet, archivieren
Sie den Mandanten. Wenn ein Berater einem neuen Projekt beitritt, fügen Sie ihn dem Mandanten dieses Projekts hinzu.

### Entwicklungs-Workflow

Systemadministrator-Mandant → Entwicklungs-Mandant → Staging-Mandant → Produktions-Mandant

Entwickler arbeiten im Entwicklungs-Mandanten mit gelockerten Kontrollen. Der Staging-Mandant spiegelt die Produktion
für Tests wider. Der Produktions-Mandant hat strenge Zugriffskontrollen. Dieselben Agents, derselbe Code,
unterschiedliche Mandanten für unterschiedliche Zwecke.

## Mandantenstatus

Da Mandanten in zwei Speichern existieren – Keycloak (Gruppe unter `/tenants/<id>`, die Quelle der Wahrheit für die
Existenz) und dem eigenen Metadaten-Speicher der Plattform (Anzeigename, Beschreibung, Zugriffsregeln) – können sie in
drei Zuständen beobachtet werden:

- **Aktiv**: Sowohl die Keycloak-Gruppe als auch die Metadaten sind vorhanden. Endbenutzer können den Mandanten
  erreichen.
- **Verwaist**: Metadaten sind vorhanden, aber die Keycloak-Gruppe ist verschwunden (z. B. hat ein Operator die Gruppe
  außerband entfernt). Endbenutzer können den Mandanten nicht erreichen. Systemadministratoren sehen ihn als
  schreibgeschützt mit einer reinen Metadaten-Löschaktion.
- **Nicht konfiguriert**: Die Keycloak-Gruppe existiert, aber es wurden keine Metadaten angehängt. Endbenutzer können
  den Mandanten noch nicht erreichen. Systemadministratoren sehen ihn im „Mandanten konfigurieren“-Fluss, wo das
  Anhängen von Metadaten ihn auf „Aktiv“ setzt und ihm, wie jedem neuen Mandanten, einen
  [Standardassistenten](#der-standardassistent) gibt.

Die Mandantenadministrations-App (`sysadmin.<Ihre-Domain>`, Route `/tenants`) zeigt alle drei Zustände an. Die Aktion
„Mandanten konfigurieren“ hängt Metadaten an eine nicht konfigurierte Gruppe an und ist der primäre Weg, über den eine
vom Operator erstellte Keycloak-Gruppe (z. B. für ein IDP-zu-Mandanten-Mapping) zu einem nutzbaren Mandanten wird.

## Mandanten-Lebenszyklus

Mandanten bleiben bestehen, bis sie explizit gelöscht werden. Sie können:

**Mandanten archivieren**: Entfernen Sie alle Benutzer, aber behalten Sie den Mandanten und seine Rollen. Nützlich für
abgeschlossene Projekte oder inaktive Kunden. Niemand kann darauf zugreifen, aber die Konfiguration bleibt erhalten,
falls Sie sie reaktivieren müssen.

**Mandanten löschen**: Entfernen Sie die Metadaten der Plattform für den Mandanten. Die Keycloak-Gruppe selbst bleibt
unberührt – die Bereinigung der Gruppe ist ein separater Schritt in der Keycloak-Admin-Konsole. Das Löschen ist auf der
Metadatenseite dauerhaft. Der Standardassistent des Mandanten wird einige Minuten später gelöscht.

::: warning Schutz vor letztem Mandanten
Die Plattform erfordert, dass mindestens ein Mandant verbleibt. Das Löschen wird blockiert, wenn es das System ohne
verbleibende Mandanten zurücklassen würde. Jeder Mandant – einschliesslich desjenigen, den die Plattform beim ersten
Start initialisiert hat – kann gelöscht werden, solange mindestens ein anderer Mandant existiert. Der Startup-Mandant
trägt keine Marker auf Datenbankebene, die ihn von später konfigurierten Mandanten unterscheiden.
:::

## Praktische Tipps

::: tip Best Practices
**Dokumentieren Sie Ihre Entscheidungen**: Schreiben Sie auf, warum Sie jeden Mandanten erstellt haben und welchen
Umfang er haben soll. Sechs Monate später, wenn sich Rollen geändert haben, verhindert diese Dokumentation Verwirrung.

**Beginnen Sie einfach**: Ein Management-Mandant und ein Endbenutzer-Mandant funktionieren für viele Organisationen.
Fügen Sie Komplexität nur hinzu, wenn Sie sie benötigen.

**Mit eingeschränkten Benutzern testen**: Erstellen Sie ein Testkonto, fügen Sie es einem neuen Mandanten hinzu und
überprüfen Sie, was dieser Benutzer sehen kann. Nicht annehmen – verifizieren.

**Vierteljährlich überprüfen**: Personen wechseln Rollen. Projekte enden. Neue Abteilungen bilden sich. Ihre
Mandantenstruktur sollte sich mit Ihrer Organisation entwickeln.

**Wachstum planen**: „Kunde 1“ funktioniert, wenn Sie drei Kunden haben. „Kunde – Acme Corp“ funktioniert, wenn Sie
dreihundert haben.
:::
