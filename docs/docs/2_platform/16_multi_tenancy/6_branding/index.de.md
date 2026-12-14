---
title: Tenant-Branding
description: Wie ein Tenant den AI Hub mit eigenem Logo, Favicon, eigenen Farben, eigener Schrift und eigenem Titel zeigt, was die Standardwerte sind und was sich nicht anpassen lässt.
---

# Tenant-Branding

Jeder Tenant kann den AI Hub unter seiner eigenen Marke zeigen. Ein Systemadministrator legt das Branding pro Tenant
fest, und alle Mitglieder des Tenants sehen es, sobald sie den Tenant öffnen. Ein Tenant ohne Branding sieht genau so
aus wie die Standardoberfläche der Plattform; kein Tenant muss etwas einrichten.

## Was sich anpassen lässt

| Einstellung | Wo sie erscheint                                                                                                                | Standard                          |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------- | --------------------------------- |
| App-Titel   | Browser-Tab, Alternativtext des Logos, Begrüssung auf der Anmeldeseite und auf dem Home-Dashboard                               | Swiss AI Hub                      |
| Logo        | Kopfleiste der Verwaltungsoberfläche, Anmeldeseite, Anmeldeseite von Keycloak                                                   | Das AI-Hub-Logo                   |
| Favicon     | Browser-Tab                                                                                                                     | Das AI-Hub-Symbol                 |
| Primärfarbe | Schaltflächen, Links, der aktive Navigationspunkt, die Schaltfläche «Sign In» bei Keycloak                                      | Schwarz (dunkler Modus: Weiss)    |
| Akzentfarbe | Ausgewählte Einträge in Listen und Menüs, die linke Fläche der Anmeldeseite, der Streifen über dem Anmeldeformular von Keycloak | Schwarz                           |
| Schrift     | Alle Texte der Oberfläche                                                                                                       | Die Systemschriften der Plattform |

- **Farben** sind Hex-Werte wie `#0055aa`. Die Oberfläche leitet daraus hellere und dunklere Töne für Hover-Zustände und
  den dunklen Modus ab und wählt darauf weisse oder schwarze Schrift, je nachdem, was besser lesbar ist.
- **Die Schrift** ist nur ein Name, zum Beispiel `Source Sans 3`. Sie wird verwendet, wo sie auf dem Gerät installiert
  ist, was bei einer Firmenschrift auf verwalteten Geräten üblich ist; sonst übernehmen die Schriften der Plattform.
  Schriftdateien lassen sich nicht hochladen, und Schriften werden nie von einem externen Dienst geladen.
- **Das Logo** erscheint im hellen und im dunklen Modus gleich; es sollte daher auf beiden Hintergründen lesbar sein,
  etwa mit einer eigenen Hintergrundfarbe. Es ist eine PNG-, JPEG- oder WebP-Datei von höchstens 512 KB, **das Favicon**
  eine PNG- oder ICO-Datei von höchstens 128 KB. SVG-Dateien werden abgelehnt, weil ein SVG, das von der Adresse des
  Hubs geöffnet wird, Skripte ausführen könnte.

## Welches Branding eine Seite zeigt

- **Innerhalb eines Tenants** zeigt jede Seite das Branding dieses Tenants. Ein Wechsel des Tenants wechselt auch das
  Branding, ohne Neuladen.
- **Vor der Anmeldung** (Anmeldeseite, Tenant-Auswahl) ist noch kein Tenant bekannt. Diese Seiten zeigen daher das
  Branding der Instanz selbst: das des Start-Tenants (`AIHUB_STARTUP_TENANT_ID`). Auf einer Instanz für einen einzelnen
  Kunden ist das dessen Marke, auf einer geteilten Instanz die Marke des Betreibers, nie die eines Kunden. Ein
  Tenant-Anmeldelink schickt seine Benutzer direkt zu ihrem Identitätsanbieter; sie sehen die Anmeldeseite gar nicht.
- **Fehlerseiten**, etwa für eine Adresse, die es nicht gibt, zeigen das Branding des Tenants in der Adresse, auch wenn
  die Adresse direkt geöffnet wird, etwa über ein Lesezeichen oder einen Link. Eine Adresse ohne einen Tenant, dem der
  Benutzer angehört, behält das Branding der Seite, von der man kam, oder zeigt direkt geöffnet das Branding der
  Instanz.
- **Sobald die Instanz selbst ein Branding hat**, verlinkt die Anmeldeseite nicht mehr auf bbv.
- **Die Anmeldeseite von Keycloak**, das Formular für Benutzername und Passwort, zeigt ebenfalls das Branding der
  Instanz: ihr Logo, die Primärfarbe auf der Schaltfläche «Sign In» und die Akzentfarbe als Streifen über dem Formular.
  Keycloak kann das Branding nicht lesen; die Seite lädt es deshalb als Stylesheet vom Hub
  (`/api/v1/branding/default/keycloak.css`), und eine Änderung erscheint dort innerhalb einer Minute. Die Seite wartet
  nicht auf den Hub: Antwortet er langsam, zeigt sie das Standardaussehen, bis das Branding eintrifft; ist er nicht
  erreichbar, behält sie das Standardaussehen. Ihr Browser-Tab zeigt unabhängig vom Branding nur «Sign in», weil
  Keycloak den Titel des Tabs aus seinem Realm nimmt. Dafür braucht es das eigene Keycloak-Theme des AI Hub, das
  Docker-Compose-Installationen einbinden; Kubernetes-Installationen liefern es noch nicht mit. Keycloak liest die Texte
  des Themes, etwa diesen Tab-Titel, nur beim Start; eine Docker-Compose-Installation startet Keycloak deshalb von
  selbst neu, sobald ein Update das Theme ändert.

## Was sich nicht anpassen lässt

- **Der Chat.** Der Chat läuft in OpenWebUI. Dessen Lizenz schränkt ein Rebranding ein, und Name und Logo gelten für die
  ganze Instanz, nicht pro Tenant.
- **Die E-Mails von Keycloak und sein übriges Aussehen.** Einladungen und E-Mails zum Zurücksetzen des Passworts kommen
  von Keycloak, das für alle Tenants einen Realm verwendet; das Branding eines einzelnen Tenants erreicht Keycloak daher
  nie. Die Anmeldeseite von Keycloak übernimmt nur Logo und Farben der Instanz, nicht Titel, Schrift oder Favicon.
- **Die Systemadministrations-Oberfläche.** Sie gehört der Plattform, nicht einem Tenant, und behält das
  Standardaussehen.

## Branding festlegen

Ein Systemadministrator legt das Branding eines Tenants in der Systemadministrations-Oberfläche unter
`https://sysadmin.<domain>` fest: den Tenant öffnen und zum Reiter **Branding** wechseln.

- **App-Titel** ist ein Textfeld. Bleibt es leer, gilt der Standard.
- **Schriftart** schlägt Schriften vor, die auf fast jedem Windows-Gerät und Mac vorhanden sind, und nimmt auch den
  Namen jeder anderen Schrift, etwa einer Firmenschrift auf verwalteten Geräten. Ist die Schrift auf Ihrem eigenen Gerät
  nicht installiert, sagt die Seite das, denn die Vorschau zeigt dann die Schrift der Plattform. Bleibt das Feld leer,
  gilt der Standard.
- **Primärfarbe** und **Akzentfarbe** nehmen eine Farbe aus der Farbauswahl (das Quadrat vor dem Feld) oder einen
  Hex-Wert im Feld. **Standard verwenden** leert eines davon.
- **Logo** und **Favicon** nehmen ein Bild von Ihrem Computer, **Standard verwenden** holt das Standardbild zurück. Eine
  Datei mit falschem Typ oder zu gross wird schon bei der Auswahl abgelehnt.
- Die **Vorschau** neben dem Formular zeigt die Oberfläche des Tenants und seine Anmeldeseite mit Ihren Änderungen, im
  hellen oder dunklen Modus, in dem die Systemadministrations-Oberfläche gerade ist. Der Teil zur Anmeldeseite zählt nur
  für den Start-Tenant, dessen Branding das der Instanz ist.
- Vor **Speichern** wird nichts gespeichert, auch keine Bilder. **Änderungen verwerfen** kehrt zum gespeicherten Stand
  zurück, **Auf Plattform-Standard zurücksetzen** leert alle Felder und Bilder.

Wie bei den Rollen und Benutzern des Tenants muss Ihr Konto Mitglied der Keycloak-Gruppe des Tenants sein. Sonst zeigt
die Seite einen Hinweis statt des Formulars.

Mitglieder sehen eine Änderung, sobald ihre Oberfläche das Branding neu lädt, spätestens nach fünf Minuten. Ein
Browser-Tab, der das alte Branding schon gezeigt hat, zeigt es noch einen Moment, bevor das neue es ersetzt. Wird ein
Tenant gelöscht, werden auch sein Branding und seine Bilder gelöscht.

### Über die API

Skripte und Deployments können dieselben Werte über die Systemadministrations-API unter
`https://sysadmin.<domain>/api/v1` setzen, mit dem Access-Token einer Anmeldung, die die Rolle `AIHubSysAdmin` hat, oder
mit dem `SUPERUSER_TOKEN` der Plattform. Ein [API-Token](../../18_api/5_api_tokens/), das ein Benutzer
generiert hat, wird dort abgelehnt, auch das eines Systemadministrators, weil es diese Rolle nie trägt.

Titel, Farben und Schrift setzen. Weggelassene Felder behalten ihren Wert, ein Feld mit `null` kehrt zum Standard
zurück:

```bash
curl -X PATCH "https://sysadmin.<domain>/api/v1/admin/tenants/<tenant-id>/branding" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"app_title": "Acme AI", "primary_color": "#0055aa", "accent_color": "#ffb000", "font_family": null}'
```

Logo oder Favicon hochladen, oder entfernen, damit wieder der Standard erscheint:

```bash
curl -X PUT "https://sysadmin.<domain>/api/v1/admin/tenants/<tenant-id>/branding/logo" \
  -H "Authorization: Bearer $TOKEN" -F "file=@acme-logo.png"

curl -X DELETE "https://sysadmin.<domain>/api/v1/admin/tenants/<tenant-id>/branding/favicon" \
  -H "Authorization: Bearer $TOKEN"
```

Jeder Aufruf antwortet mit dem ganzen Branding des Tenants.
