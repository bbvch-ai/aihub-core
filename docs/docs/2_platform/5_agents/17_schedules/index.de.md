---
title: Zeitpläne
source_sha: 22c29da2f439a68a2b3d64618c948786b6b69d5816ee6191afaf39d1df198db9
description: Agentenprofile automatisch zu festgelegten Zeiten ausführen oder eine eigene Nachricht an einen Chat-Agenten planen. Ein Profil kann mehrere Zeitpläne haben, die einzeln pausiert, fortgesetzt und bearbeitet werden.
---

# Zeitpläne

Ein **Zeitplan** startet ein Agentenprofil automatisch zu den festgelegten Zeiten: stündlich, werktags um 07:30, am
Ersten jedes Monats. Sie verwalten Zeitpläne auf der Seite **Zeitpläne** der Admin-Oberfläche. Es gibt zwei Arten:

- Ein **persönlicher Zeitplan** sendet zu jedem Zeitpunkt Ihre eigene Nachricht in Ihrem Namen an einen Chat-Agenten,
  den Sie nutzen dürfen: «Fasse die Tickets von gestern zusammen» werktags um 07:00.
- Ein **Systemzeitplan** startet einen Agenten, der für unbeaufsichtigte Läufe gebaut ist, etwa den
  [Email Processing Agent](../12_email_classification_agent/). Er gehört der Organisation, nicht einer Person.

Ein Profil kann mehrere Zeitpläne haben. Jeder hat eigene Zeiten, einen eigenen Pausenschalter und einen eigenen
Verlauf. So können Sie dieselbe Posteingangssortierung während der Bürozeiten alle fünf Minuten und nachts stündlich
laufen lassen.

## Wer Zeitpläne verwalten darf

**Persönliche Zeitpläne** brauchen die Berechtigung **Zeitpläne → Ansehen & nutzen** (`aihub.user.service.schedule`,
Vorlage «Nachrichten an Agenten planen»). Jede Rolle, die den gesamten Benutzerzugriff gewährt, enthält sie, also die
Standardrolle **AIHubUser**, und über die unten genannte Verwaltungsberechtigung auch die Rollen **AIHubAdmin** und
**AIHubAgentAdmin**. Die engeren Standardrollen wie **AIHubTenantUser** und **AIHubAgentUser** enthalten sie nicht. Sie
können nur Chat-Agenten planen, die Sie nutzen dürfen, und Sie sehen und ändern nur Ihre eigenen persönlichen Zeitpläne.

**Systemzeitpläne** brauchen zweierlei:

- die Berechtigung **Zeitpläne → Verwalten** (`aihub.admin.service.schedule`), die in den Rollen **AIHubAdmin** und
  **AIHubAgentAdmin** enthalten ist, und
- Verwaltungszugriff auf das Agentenprofil, das der Zeitplan ausführt.

Wer Zeitpläne verwaltet, sieht auch die persönlichen Zeitpläne aller Benutzer im Mandanten und kann sie pausieren oder
löschen, aber nicht ändern oder fortsetzen: Ihre Läufe handeln im Namen ihres Besitzers.

Zeitpläne gehören zu dem Mandanten, in dem sie erstellt wurden.

## Einen Zeitplan erstellen

1. Öffnen Sie **Zeitpläne** und wählen Sie **Neuer Zeitplan**. Wenn Sie Zeitpläne verwalten, wählen Sie **Persönlich**
   oder **System**.
2. Geben Sie einen Namen ein und wählen Sie das Agentenprofil.
3. Schreiben Sie bei einem persönlichen Zeitplan die Nachricht.
4. Wählen Sie die Wiederholung: **Stündlich**, **Täglich**, **Werktags**, **Wöchentlich** oder **Benutzerdefiniert** für
   einen beliebigen Cron-Ausdruck. Der Editor beschreibt den Zeitplan in Worten und zeigt die nächsten fünf Läufe.
5. Wählen Sie die Zeitzone. Die Zeiten gelten in dieser Zone, sodass «täglich um 08:00» auch über die Umstellung auf
   Sommer- oder Winterzeit um 08:00 bleibt.
6. Speichern Sie.

Ein neuer Zeitplan startet keine Läufe, die vor dem Speichern fällig waren. Der Agent eines Zeitplans lässt sich später
nicht ändern; erstellen Sie für einen anderen Agenten einen neuen Zeitplan.

## Pausieren und fortsetzen

Der Schalter **Aktiv** pausiert einen Zeitplan. Solange er pausiert ist, läuft nichts. Wenn Sie ihn fortsetzen, werden
die verpassten Läufe **nicht** gestartet; er macht einfach mit dem nächsten Zeitpunkt weiter. Beim Ändern der Zeiten
gilt dasselbe: Läufe nach den alten Zeiten werden nicht nachgeholt. Ein pausierter Zeitplan lässt sich frei bearbeiten;
das Laufzeitlimit des Deployments wird beim Fortsetzen geprüft.

## Status

| Status              | Bedeutung                                                                                           |
| ------------------- | --------------------------------------------------------------------------------------------------- |
| Aktiv               | Läuft zum nächsten angezeigten Zeitpunkt.                                                           |
| Pausiert            | Läuft erst wieder nach dem Fortsetzen.                                                              |
| Agent offline       | Der Agent läuft nicht. Fällige Läufe werden übersprungen, bis er wieder da ist.                     |
| Kann nicht laufen   | Der Agent unterstützt keine Zeitpläne mehr.                                                         |
| Ungültiger Zeitplan | Der gespeicherte Zeitplan ist ungültig und läuft nie. Das betrifft nur Zeitpläne aus einem Upgrade. |
| Gestoppt            | Der Besitzer eines persönlichen Zeitplans darf ihn nicht mehr ausführen. Die Liste nennt den Grund. |

**Letzter Lauf** zeigt, wann der Zeitplan zuletzt einen Lauf gestartet hat und ob der Start gelang. Ob der Lauf selbst
erfolgreich war, sehen Sie im Verlauf des Agenten.

## Wie Läufe sich verhalten

- Die Läufe eines Systemzeitplans sind **Systemläufe**: Sie tragen keinen Benutzer, und der Agent arbeitet mit der
  Konfiguration seines eigenen Profils.
- Die Läufe eines persönlichen Zeitplans sind Chat-Nachrichten **im Namen des Besitzers** und werden in der Sprache
  beantwortet, die der Besitzer beim Speichern verwendet hat. Vor jedem Lauf prüft die Plattform, ob der Besitzer noch
  Mitglied des Mandanten ist, noch Nachrichten planen und den Agenten noch nutzen darf. Wenn nicht, wird der Lauf nicht
  gestartet und der Zeitplan zeigt **Gestoppt** mit dem Grund; sobald der Zugriff wieder besteht, läuft er von selbst
  weiter. Er zeigt **Gestoppt** bis zu seinem nächsten Zeitpunkt, es sei denn, der Besitzer speichert ihn vorher oder
  setzt ihn fort; dabei wird der Zugriff sofort geprüft.
- Ein persönlicher Lauf handelt mit allem, was Sie selbst nutzen dürfen, ausser ein
  [beschränktes API-Token](../../18_api/5_api_tokens/#agenten-laufe) hat den Zeitplan gespeichert: Seine Läufe bleiben
  dann im Geltungsbereich dieses Tokens. Die Agenten und das Wissen zu wählen, die die Läufe eines Zeitplans nutzen
  dürfen, folgt mit [#2779](https://github.com/bbvch-ai/aihub-core/issues/2779).
- Die Läufe eines Zeitplans landen in einem eigenen Gesprächsverlauf.
- War die Plattform nicht erreichbar, werden Läufe der höchstens letzten 15 Minuten nachgeholt; ältere werden
  übersprungen.
- Ihr Betreiber kann begrenzen, wie oft Zeitpläne laufen dürfen, je Zeitplan und insgesamt
  (`SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH`, `SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH`). Der Editor sagt Ihnen vor dem
  Speichern, wenn ein Zeitplan eine Grenze überschreiten würde.
- Ihre persönlichen Zeitpläne dürfen zusammen standardmässig höchstens 1500 Mal in 30 Tagen laufen, genug für zehn
  tägliche Zeitpläne und einen stündlichen (`SCHEDULER_MAX_RUNS_PER_OWNER_PER_MONTH`). Pausierte Zeitpläne und solche,
  die Sie nicht mehr ausführen dürfen, zählen nicht.
- Beim Löschen eines Zeitplans bleiben seine früheren Läufe erhalten. Beim Löschen eines Agentenprofils werden seine
  Zeitpläne gelöscht.

## Upgrade von Profil-Zeitplänen

Bevor es diese Seite gab, war ein Zeitplan eine Einstellung am Agentenprofil. Beim Upgrade wird jede solche Einstellung
zu einem Zeitplan in dem Mandanten, in dem das Profil erstellt wurde, benannt nach seinem Profil, und behält ihren
Verlauf. Ein Profil, dessen Mandant sich nicht bestimmen lässt, etwa eines aus einem Skript, landet im Startmandanten.
Eine ungültige Einstellung bleibt als **Ungültiger Zeitplan** erhalten, damit Sie ihn korrigieren oder löschen können.

::: warning Persönliche Zeitpläne sind nach dem Upgrade für die meisten Benutzer verfügbar
Mitglieder mit **AIHubUser**, **AIHubAdmin** oder **AIHubAgentAdmin** können ab dem Upgrade persönliche Zeitpläne
erstellen, ohne dass eine Rolle geändert wird. Ihre Ausführungen handeln mit allem, was der Besitzer nutzen darf, da
sich ein Zeitplan noch nicht auf einige Agenten und Wissen beschränken lässt. Um persönliche Zeitpläne auf einige
Benutzer zu beschränken, geben Sie den anderen eine Rolle ohne `aihub.user.service.schedule`, zum Beispiel
**AIHubTenantUser** zusammen mit den Agenten und dem Wissen, die sie brauchen.
:::
