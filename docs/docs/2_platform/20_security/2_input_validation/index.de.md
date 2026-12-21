---
title: Eingabevalidierung
source_sha: 50b1ebc192dfb0c86c1391cc81f2cfe38ae2429c091a41ddba279efdfdd8dee4
---

# Eingabevalidierung

Der Swiss AI Hub implementiert eine Eingabevalidierung, um vor gängigen Angriffsvektoren wie Pfad-Traversal,
MIME-Typ-Verwechslung und fehlerhaften Daten zu schützen.

## Validierung von Datei-Uploads

### Dateityp-Whitelist

Die Plattform beschränkt Uploads auf etwa 40 zugelassene Dateierweiterungen in verschiedenen Kategorien: Dokumentformate
(PDF, Office, Text, Markdown), Bildformate (JPEG, PNG, TIFF, WebP), Audioformate (WAV, MP3) und strukturierte Daten
(JSON, XML).

### MIME-Typ-Validierung

Die Plattform validiert, dass der bereitgestellte Content-Typ mit dem erwarteten MIME-Typ für die Dateierweiterung
übereinstimmt. Dies verhindert MIME-Typ-Verwechslungsangriffe, bei denen sich bösartige Dateien mit inkorrekten
MIME-Typen tarnen.

### Dateinamenvalidierung

Dateinamen müssen mit alphanumerischen Zeichen beginnen und werden validiert, um Folgendes zu blockieren:

- Pfad-Traversal-Versuche (`..`, `/`, `\`, Null-Bytes)
- Erweiterungs-Spoofing (maximal 3 durch Punkte getrennte Teile, 10-Zeichen-Erweiterungsbegrenzung)

### Dateigrössenvalidierung

Dateien müssen grösser als 0 Bytes sein. Leere Dateien werden abgelehnt. Maximale Grössenbeschränkungen werden auf
Anwendungs- oder Reverse-Proxy-Ebene erzwungen.

Eine in My Files hochgeladene Datei darf standardmässig bis zu 50 MB gross sein (`API_REQUEST_MY_FILES_MAX_UPLOAD_MB`,
in MB zu 1'048'576 Bytes). Die Weboberfläche lehnt eine grössere Datei ab, bevor sie gesendet wird. Die API lehnt einen
Upload, der einen grösseren Body ankündigt, mit `413` ab, bevor sie das Formular liest, und einen ohne Längenangabe
gesendeten mit `413`, sobald mehr als das angekommen ist (in beiden Fällen mit 64 KB Spielraum für die
Formular-Rahmendaten); die Datei selbst wird geprüft, sobald sie angekommen ist.

### Inline an Agenten gesendete Dateien

API-Aufrufer können einem Agenten Dateien als Base64 innerhalb der Anfrage senden. Diese werden separat geprüft, bevor
etwas gespeichert wird:

- Ein Anfrage-Body grösser als `API_REQUEST_MAX_BODY_BYTES` (64 MB) wird mit `413` abgelehnt, während er eintrifft und
  bevor er gelesen wird, unabhängig von seinem Content-Typ. Formular-Uploads, deren Dateien auf die Festplatte
  ausgelagert werden, werden von ihrem eigenen Endpunkt begrenzt (My Files: siehe oben), und der Upload für das
  Dokument-Parsing begrenzt sich selbst; eine Anfrage, die lediglich als `multipart/form-data` gekennzeichnet ist, wird
  wie jede andere begrenzt.
- Jede Datei ist auf `AGENT_INLINE_FILE_MAX_FILE_BYTES` (25 MB) begrenzt, und eine Anfrage auf
  `AGENT_INLINE_FILE_MAX_FILES_PER_REQUEST` (10) Dateien.
- Der Dateiname darf keine Pfadtrennzeichen enthalten, der Inhalt muss gültiges Base64 sein, und der Typ muss einer
  sein, den die Dokumentleser der Agenten unterstützen. Bilder werden abgelehnt, da sie in die Nachricht selbst gehören.
- Bilder innerhalb einer Nachricht sind auf `AGENT_INLINE_IMAGE_MAX_BYTES` (5 MB) begrenzt und müssen PNG, JPEG, GIF
  oder WebP sein, damit kein gespeichertes Bild Skripte enthalten kann, wie es ein SVG kann. Eine Nachricht darf weder
  einen Dateipfad für ein Bild angeben noch auf ein Bild verweisen, das für einen anderen Agenten gespeichert wurde:
  Gespeicherte Bilder werden nach dem Digest ihres Inhalts benannt, sodass nur jemand, der ein Bild besitzt, darauf
  verweisen kann.
- Alle Dateien und Bilder einer Anfrage werden geprüft, bevor die erste gespeichert wird, sodass eine abgelehnte Anfrage
  nichts zurücklässt.

## Validierung von Namespace- und Datenbanknamen

Datenbank- und Namespace-Namen folgen ähnlichen Validierungsregeln, um Pfad-Traversal in logischen Speicherpfaden zu
verhindern.

## Wovor die Eingabevalidierung schützt

- Pfad-Traversal-Angriffe
- MIME-Typ-Verwechslung
- Erweiterungs-Spoofing
- Null-Byte-Injection
- Uploads ausführbarer Dateien
- Ressourcenerschöpfung (mittels Grössenbegrenzungen)

## Verwandte Dokumentation

- [Authentifizierung & Autorisierung](../1_authentication/) - Benutzeridentität und Zugriffssteuerung
- [Container-Sicherheit](../3_container_security/) - Isolierte Dateiverarbeitung
- [RBAC](../../11_access_management/2_permissions/) - Berechtigungsbasierte Upload-Beschränkungen
