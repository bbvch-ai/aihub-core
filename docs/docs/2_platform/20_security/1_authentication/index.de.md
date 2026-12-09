---
title: Authentifizierung und Autorisierung
source_sha: a9a02a93c954aba0cb83ea103eb355b51e0b1ead434b123840d9fb8306d5a890
---

# Authentifizierung und Autorisierung

Der Swiss AI Hub implementiert Authentifizierung und Autorisierung basierend auf den Industriestandard-Protokollen
OpenID Connect (OIDC) und OAuth 2.0. Dieser standardbasierte Ansatz gewährleistet die Kompatibilität mit Enterprise
Identity Providern und sorgt gleichzeitig für eine sichere Zugriffskontrolle über alle Plattformressourcen hinweg.

## Authentifizierung: OpenID Connect (OIDC)

Die Plattform authentifiziert Benutzer über OpenID Connect, eine Identitätsschicht, die auf OAuth 2.0 aufbaut. Dies
ermöglicht eine sichere Benutzerauthentifizierung über Enterprise Identity Provider wie Microsoft Entra ID (Azure Active
Directory) und unterstützt gleichzeitig den OAuth 2.0 Authorization Code Flow.

### So funktioniert die Authentifizierung

**Token-basierte Authentifizierung:** Benutzer authentifizieren sich über den Identity Provider ihrer Organisation, der
ein JSON Web Token (JWT) ausstellt, das kryptografisch signierte Claims über die Identität des Benutzers enthält. Die
Plattform validiert diese Tokens bei jeder Anfrage, um deren Authentizität und Aktualität zu gewährleisten.

**JWT Token-Validierung:** Die Plattform ruft öffentliche Schlüssel vom JWKS (JSON Web Key Set)-Endpunkt des Identity
Providers ab und verwendet diese, um die kryptografische Signatur jedes JWT Tokens zu verifizieren. Diese Validierung
umfasst die Überprüfung des Ausstellers, der Zielgruppe, der Ablaufzeit und der Signaturintegrität des Tokens gemäss dem
JWT-Standard (RFC 7519).

**Auflösung der Benutzeridentität:** Nach erfolgreicher Token-Validierung extrahiert die Plattform die eindeutige
Benutzerkennung (OID) und grundlegende Profilinformationen (Name, E-Mail) aus den JWT Token-Claims. Rollenzuweisungen
werden lokal innerhalb der Plattform über Mandanten-bezogene Rollenentitäten verwaltet und nicht vom Identity Provider
abgerufen.

### Unterstützte Authentifizierungsmethoden

**OAuth 2.0 Authorization Code Flow:** Die primäre Authentifizierungsmethode für interaktive Benutzer folgt dem OAuth
2.0 Authorization Code Flow mit PKCE (Proof Key for Code Exchange). Benutzer werden zur Authentifizierung an den
Identity Provider ihrer Organisation weitergeleitet und erhalten nach erfolgreicher Anmeldung einen sicheren
Autorisierungscode, der gegen Access Tokens ausgetauscht wird.

**Bearer Token Authentifizierung:** Für den API-Zugriff und programmatische Integrationen unterstützt die Plattform die
Standard-OAuth 2.0 Bearer Token Authentifizierung. API-Clients präsentieren gültige JWT Tokens im HTTP Authorization
Header, die mit demselben JWKS-basierten Verifizierungsprozess validiert werden.

## Autorisierung: Berechtigungsbasierte Zugriffskontrolle

Die Autorisierung wird unabhängig von der Authentifizierung implementiert, was eine konsistente Zugriffskontrolle
ermöglicht, unabhängig davon, wie sich Benutzer authentifizieren. Die Plattform bewertet Berechtigungen für jede
API-Anfrage basierend auf den zugewiesenen Rollen des Benutzers und dem hierarchischen Berechtigungsmodell, das unter
[Berechtigungen](../../11_access_management/2_permissions/) beschrieben ist.

### Integration von Enterprise Identity Providern

Die Plattform integriert sich über standardisierte OIDC/OAuth 2.0-Protokolle mit Enterprise Identity Providern. Jeder
OIDC-konforme Provider (Microsoft Entra ID, Google Workspace, Okta, Auth0, Keycloak) kann zur Authentifizierung
verwendet werden.

**Generische OIDC-Integration:** Die Plattform verbindet sich mit dem konfigurierten OIDC-Provider als OAuth 2.0
Autorisierungsserver und Identity Provider. Die Benutzerauthentifizierung wird an den Provider delegiert, der die
Anmeldeinformationen-Validierung, Multi-Faktor-Authentifizierung und Sitzungsverwaltung gemäss den
Sicherheitsrichtlinien der Organisation handhabt.

**Lokale Rollenverwaltung:** Benutzerprofile werden aus JWT Token-Claims (Name, E-Mail, OID) extrahiert. Rollen werden
lokal innerhalb der Plattform über Mandanten-bezogene Rollenzuweisungen verwaltet und nicht vom Identity Provider
synchronisiert. Dies entkoppelt die Plattformautorisierung von jedem spezifischen Gruppen- oder Rollenmodell eines
Identity Providers.

### So funktioniert die Autorisierung

Autorisierungsentscheidungen werden unabhängig von der Authentifizierung getroffen. Nachdem die Identität eines
Benutzers durch OIDC-Authentifizierung festgestellt wurde, bestimmt die Plattform, auf welche Ressourcen und Operationen
der Benutzer basierend auf seinen zugewiesenen Rollen zugreifen kann.

**Berechtigungsbewertungsprozess:**

1. Die Plattform löst die Rollenzuweisungen des Benutzers aus der lokalen, Mandanten-bezogenen Rollendatenbank auf
2. Jede Rolle ist mit einem Satz von Zugriffsregeln verknüpft, die in der Plattformdatenbank gespeichert sind
3. Für jede API-Anfrage bewertet die Plattform die erforderliche Berechtigung anhand der Zugriffsregeln des Benutzers
4. Zugriffsregeln unterstützen hierarchische Übereinstimmungen mit Wildcard-Mustern für eine flexible
   Berechtigungsverwaltung
5. Die Autorisierungsentscheidung (Gewähren oder Verweigern) wird getroffen und für Audit-Zwecke protokolliert

**API-Level-Berechtigungsdurchsetzung:** Jeder API-Endpunkt deklariert seine erforderlichen Berechtigungen. Diese
Berechtigungen werden automatisch überprüft, bevor die Endpunktlogik ausgeführt wird, um sicherzustellen, dass kein
Ressourcenzugriff die Autorisierung umgeht. Die Berechtigungsbewertung verwendet das hierarchische Berechtigungsmodell,
das unter [Berechtigungen](../../11_access_management/2_permissions/) beschrieben ist.

**Dynamische Autorisierung:** Für Operationen, die Laufzeit-Berechtigungsprüfungen erfordern, bietet die Plattform
programmatischen Zugriff auf das Berechtigungsbewertungssystem. Dies ermöglicht das Filtern von Ergebnismengen basierend
auf Benutzerberechtigungen, die Implementierung unterschiedlicher Verhaltensweisen für verschiedene Zugriffsebenen und
die Validierung von Berechtigungen vor ressourcenintensiven Operationen.

## Dynamische Erkennung von Identity Providern

Die Anmeldeseite erkennt dynamisch verfügbare Identity Provider von Keycloak zur Laufzeit. Wenn ein Benutzer die
Anmeldeseite besucht, ruft das Frontend `GET /api/v1/auth-providers/` auf – einen nicht authentifizierten API-Endpunkt,
der die Keycloak Admin API unter Verwendung eines dedizierten, auf das geringste Privileg beschränkten Service-Accounts
(`aihub-api-service`) mit nur der `view-identity-providers`-Berechtigung abfragt.

Die API filtert die Providerliste, um nur aktivierte, sichtbare Provider einzuschliessen, und gibt deren Alias,
Anzeigenamen und Symbol zurück. Die Ergebnisse werden 5 Minuten lang gecached. Das Frontend rendert für jeden Provider
einen gebrandeten Login-Button. Das Klicken auf einen Button initiiert den OIDC Authorization Code Flow, wobei
`kc_idp_hint` auf den Alias des Providers gesetzt wird, wodurch der Benutzer direkt zum upstream Identity Provider
umgeleitet wird, ohne Keycloaks Login-Theme anzuzeigen.

Dieser Ansatz eliminiert jegliche Frontend-Konfiguration für Identity Provider – das Hinzufügen oder Entfernen eines IdP
ist eine reine Keycloak-Änderung.

### Konfigurieren von Provider-Symbolen

Jeder Identity Provider kann ein benutzerdefiniertes Symbol auf seinem Login-Button anzeigen. Symbole werden direkt in
der `config`-Map des Keycloak Identity Providers als `icon`-Feld unter Verwendung von PrimeIcon CSS-Klassen (z. B.
`pi-microsoft`, `pi-google`) konfiguriert. Provider ohne konfiguriertes Symbol greifen auf `pi-sign-in` zurück.

Um ein Symbol festzulegen, fügen Sie das Feld `icon` zur Konfiguration des Identity Providers in
`infra/deployment/templates/configs/keycloak/bootstrap/identity-providers.json.j2` hinzu:

```json
"config": {
  "clientId": "...",
  "icon": "pi-microsoft"
}
```

### Direkter Keycloak-Login

Wenn `KEYCLOAK_SHOW_KEYCLOAK_LOGIN=true` (API-Umgebungsvariable, Standard: `true`), erscheint ein zusätzlicher "Login
with Keycloak"-Button neben den Buttons der föderierten Provider. Dies ermöglicht die Anmeldung mit
Benutzername/Passwort über Keycloaks eigenen Benutzer-Store – nützlich für Entwicklungsumgebungen oder Deployments, bei
denen einige Benutzer sich direkt mit Keycloak und nicht über einen externen IdP authentifizieren.

### Login-Links pro Tenant

`/{locale}/auth/login/<idp-alias>` zeigt einen einzigen Login-Button für einen Identity Provider. Die Seite löst den
Alias über `GET /api/v1/auth-providers/<idp-alias>` auf. Der Endpunkt liefert den Provider, solange er aktiviert und
nicht link-only ist, andernfalls `null`. Provider, die auf Keycloaks Login-Seite ausgeblendet sind, werden trotzdem
aufgelöst, weil Keycloak `kc_idp_hint` für sie weiterhin berücksichtigt. Ein unbekannter Alias führt zurück zur
allgemeinen Anmeldeseite. Tenants, die sich einen Identity Provider teilen, teilen sich auch dessen Link.

### Tenant-Adresse als Login-Link

Die eigene Adresse eines Tenants kann zugleich sein Login-Link sein. Öffnet ein nicht angemeldeter Besucher
`/<tenant-id>` oder eine Seite darunter, mit oder ohne Sprachpräfix (`/acme`, `/en/acme/service/openai`), leitet das
Frontend ihn mit `kc_idp_hint` direkt zum Identity Provider dieses Tenants weiter – ohne Providerliste und ohne
Login-Button. Nach dem Login kehrt der Benutzer auf die geöffnete Seite zurück, und der Tenant wird zu seinem aktiven
Tenant, sofern er Mitglied ist.

Die Zuordnung von Tenant-ID zu IdP-Alias wird pro Instanz über `KEYCLOAK_TENANT_IDP_ALIASES` festgelegt
(API-Umgebungsvariable, Standard: leer):

```bash
KEYCLOAK_TENANT_IDP_ALIASES='acme=acme-entra,beta=shared-idp,gamma=shared-idp'
```

- Tenants, die sich einen Identity Provider teilen, werden demselben Alias zugeordnet.
- Leer schaltet die Funktion aus: Besucher gelangen wie bisher auf die Anmeldeseite. Das ist der Standard, dedizierte
  Kundeninstanzen sind also nicht betroffen.
- Ein fehlerhafter Eintrag oder ein doppelt aufgeführter Tenant verhindert den Start der API.
- Ein Alias wird nach derselben Regel verwendet wie ein Login-Link pro Tenant: Sein Identity Provider muss aktiviert und
  nicht auf "Account Linking Only" gesetzt sein, und auf Keycloaks Login-Seite ausgeblendete Provider werden akzeptiert.

Das Frontend löst den Tenant über `GET /api/v1/auth-providers/tenants/{tenant_id}` auf – einen nicht authentifizierten
Endpunkt, der `{"alias": "<alias>"}` oder `{"alias": null}` zurückgibt. Er liest nur die konfigurierte Zuordnung und
prüft nie, ob ein Tenant existiert: Ein unbekannter und ein existierender, aber nicht aufgeführter Tenant erhalten
dieselbe Antwort und landen beide auf der Anmeldeseite, oder auf der Willkommensseite, wenn
`KEYCLOAK_LOGIN_WELCOME_PAGE` eingeschaltet ist. Ein aufgeführter Tenant gibt sich durch die Weiterleitung zu seinem
Identity Provider zu erkennen, wie es jeder funktionierende Login-Link muss.

Kann eine Sitzung auf einer Tenant-Seite nicht erneuert werden, nimmt der Benutzer denselben Weg: zum Identity Provider
des Tenants und danach zurück auf die Seite. Login-Links pro Tenant funktionieren neben Tenant-Adressen weiter.

### Willkommensseite für geteilte Instanzen

Auf einer Instanz, die mehrere Organisationen bedient, würde die allgemeine Anmeldeseite jedem den Identity Provider
jedes Tenants zeigen. Mit `KEYCLOAK_LOGIN_WELCOME_PAGE=true` (Umgebungsvariable auf `api` und `sysadmin-api`, Standard:
`false`) ersetzt eine Willkommensnachricht die Provider-Buttons. Sie verweist Besucher auf den Login-Link ihrer
Organisation oder an ihren Administrator.

Der Schalter wirkt in der API, nicht nur auf der Seite. `GET /api/v1/auth-providers/` liefert dann `welcome_page: true`
und keinen föderierten Provider und fragt Keycloak gar nicht erst ab. Login-Links pro Tenant funktionieren weiterhin.
Ist zusätzlich `KEYCLOAK_SHOW_KEYCLOAK_LOGIN` auf `true` gesetzt, zeigt die Willkommensseite einen kleinen Link
"Anmelden" zu Keycloaks eigener Login-Seite für Konten mit Benutzername/Passwort, für Administratoren wie für Benutzer.

Zwei Dinge deckt der Schalter nicht ab:

- **Keycloaks Login-Seite** listet jeden Identity Provider auf, der dort nicht ausgeblendet ist. Der Login-Link der
  Willkommensseite, die Anmeldung in OpenWebUI und jede von Hand gebaute Autorisierungs-URL führen dorthin. Aktivieren
  Sie auf einer geteilten Instanz in der Keycloak Admin Console **Hide on login page** für den Identity Provider jedes
  Tenants. Login-Links pro Tenant sind davon nicht betroffen.
- **Tenants ohne Link** haben keinen Zugang. Geben Sie jedem Tenant seinen Link oder tragen Sie ihn in
  `KEYCLOAK_TENANT_IDP_ALIASES` ein, damit seine Adresse als Link dient, bevor Sie den Schalter einschalten.

## Admin Service Authentifizierung über OAuth2 Proxy

Interne Admin Services (Dagster, Attu, SeaweedFS) werden durch [OAuth2 Proxy](https://oauth2-proxy.github.io/)-Instanzen
geschützt, die vor jedem Service liegen. OAuth2 Proxy handhabt den gesamten OIDC-Login-Flow gegenüber Keycloak, bevor
authentifizierte Anfragen an den Upstream-Service weitergeleitet werden. Nur Benutzer mit der Rolle `AIHubSysAdmin`
können auf diese Services zugreifen.

Jeder Pfad auf `litellm.<domain>` läuft über `oauth2proxy-litellm`, auch die OpenAI-kompatiblen Inferenz-Routen, und
verlangt eine SSO-Sitzung mit `AIHubSysAdmin` vor dem Login von LiteLLM selbst. LiteLLM hat keine eigene öffentliche
Route: Die Services des Hubs rufen es innerhalb des Docker-Netzwerks auf, und ein LiteLLM-Schlüssel, der von aussen
verwendet wird, würde die Modell-Zugriffsregeln und Nutzungslimits des Hubs umgehen. Clients ausserhalb des Hubs
verwenden stattdessen die [OpenAI-kompatible API](../../18_api/1_openai_compatible_api/) des Hubs.

Aufgrund des Split-Horizon-Netzwerks in Docker-Deployments (Container verwenden interne Hostnamen, Browser externe URLs)
wird die OIDC-Erkennung übersprungen und Endpunkte werden explizit konfiguriert.

## LiteLLM-Schlüssel

Jeder Modellaufruf, den der Hub für einen Benutzer macht, trägt dessen eigenen LiteLLM-Schlüssel. Damit wird der Aufruf
dem Budget und den Kosten dieses Benutzers zugerechnet (siehe [Kostenkontrolle](../../14_cost_control/)). Der Hub
erstellt den Schlüssel bei der ersten Anfrage des Benutzers. Er leitet ihn mit HMAC-SHA256 aus dem LiteLLM-Master-Key
ab, sodass sich der Schlüssel weder aus der Benutzer-ID noch aus anderen Angaben berechnen lässt, die andere Benutzer
sehen können. Benutzer sehen ihren Schlüssel nie.

Frühere Releases leiteten den Schlüssel allein aus der Benutzer-ID ab. Diese Schlüssel bleiben gültig, damit Agenten,
die auf einem älteren Release aufbauen, weiter funktionieren. Weil LiteLLM keine öffentliche Route hat, lassen sie sich
nur innerhalb des Docker-Netzwerks verwenden.

Diese Container eines Docker-Compose-Deployments kennen den Master-Key:

| Container                                                                                                           | Variable                                                                        | Wozu                                                                                  |
| ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `litellm`                                                                                                           | `LITELLM_MASTER_KEY`                                                            | Es ist der Master-Key von LiteLLM selbst                                              |
| `mineru-api`                                                                                                        | `MINERU_VL_API_KEY`                                                             | Ruft sein Vision-Language-Modell über LiteLLM auf                                     |
| `api`, jeder Agent-Container und die Code-Server der Pipelines `default_rag`, `shared_rag` und `document_ingestion` | `LITE_LLM_PROXY_API_KEY`, in den meisten zusätzlich `MINERU_VLM_SERVER_API_KEY` | LiteLLM-Benutzer anlegen, ihre Schlüssel ableiten und Aufrufe ohne Benutzer ausführen |

Die [Referenz der Umgebungsvariablen](../../3_deployment_guide/9_environment_variables/) nennt jeden Container. Dass
diese Container den Schlüssel jedes Benutzers berechnen können, gibt ihnen nichts Neues, denn mit dem Master-Key lässt
sich ohnehin für jeden Benutzer ein Schlüssel erstellen. Ein neuer Master-Key gibt jedem Benutzer bei seiner nächsten
Anfrage einen neuen Schlüssel; die aus dem alten abgeleiteten Schlüssel bleiben gültig, bis sie in LiteLLM entfernt
werden.

## Langfuse-Zugriff

Langfuse sitzt nicht hinter einem OAuth2 Proxy — es nutzt seine native Keycloak-SSO-Integration (OIDC-Client
`langfuse`). Der Zugriff ist direkt in Keycloak auf Benutzer mit der Rolle `AIHubSysAdmin` beschränkt: Der
`langfuse`-Client trägt den Marker-Client-Scope `langfuse-sysadmin-gate`, der eine bedingte Zugriffsverweigerung in den
Authentifizierungs-Flows aktiviert (Browser-Flow `browser-aihub` und Post-Broker-Login-Flow). Benutzer ohne
`AIHubSysAdmin` werden beim Keycloak-Login abgewiesen — sowohl bei neuen Logins über den Identity Provider als auch bei
bestehenden SSO-Sitzungen.

## Härtung: Zugriff auf die Keycloak Admin Console

Die Keycloak Admin Console (`https://auth.<domain>/admin/`) ist durch Benutzername und Passwort geschützt, aber
standardmässig von jeder IP-Adresse aus zugänglich. Für Produktions-Deployments wird dringend empfohlen, den Zugriff auf
die Admin Console und den Metriken-Endpunkt auf bekannte Administrator-IP-Adressen zu beschränken.

### Empfohlen: IP-Allowlisting via Traefik

Die Plattform verwendet Traefik v3 als ihren Reverse Proxy. Traefiks
[`ipAllowList`](https://doc.traefik.io/traefik/middlewares/http/ipallowlist/) Middleware kann den Zugriff auf die
Keycloak Admin-Pfade einschränken, während die OIDC Login-Endpunkte für alle Benutzer öffentlich zugänglich bleiben.

**Implementierungsschritte:**

1. Fügen Sie eine Umgebungsvariable zu `.env` mit Ihren erlaubten IP-Bereichen hinzu:

   ```bash
   KEYCLOAK_ADMIN_ALLOWED_IPS="203.0.113.0/24,198.51.100.10/32"
   ```

2. Fügen Sie in `docker-compose.yml` einen zweiten Traefik-Router für Admin-Pfade zu den `keycloak`-Service-Labels hinzu
   (neben dem bestehenden `keycloak`-Router):

   ```yaml
   # Admin-only router with IP restriction (higher priority than public router)
   - "traefik.http.routers.keycloak-admin.rule=Host(`auth.${DOMAIN}`) && (PathPrefix(`/admin`) || PathPrefix(`/metrics`))"
   - "traefik.http.routers.keycloak-admin.entrypoints=websecure"
   - "traefik.http.routers.keycloak-admin.tls=true"
   - "traefik.http.routers.keycloak-admin.priority=7500"
   - "traefik.http.routers.keycloak-admin.middlewares=keycloak-admin-ipallowlist,keycloak-security-headers"
   - "traefik.http.routers.keycloak-admin.service=keycloak"
   # IP allowlist middleware
   - "traefik.http.middlewares.keycloak-admin-ipallowlist.ipallowlist.sourcerange=${KEYCLOAK_ADMIN_ALLOWED_IPS}"
   ```

Der öffentliche Router (Priorität 7000) bedient weiterhin OIDC-Endpunkte (`/realms/...`) ohne Einschränkung, während der
Admin-Router (Priorität 7500) `/admin`- und `/metrics`-Anfragen abfängt und Verbindungen von nicht in der Allowlist
enthaltenen IPs mit einer `403 Forbidden`-Antwort ablehnt.

::: tip
Das gleiche Muster kann auf jeden Service angewendet werden, der über Traefik exponiert wird. Erwägen Sie auch, den
Zugriff auf das Traefik-Dashboard selbst einzuschränken, wenn es in der Produktion aktiviert ist.
:::

## Keycloak Realm-Rollen und automatische Zuweisung

Keycloak verwaltet Realm-Level-Rollen, die bestimmen, ob ein Benutzer auf die Plattform zugreifen darf. Diese Rollen
sind grobe Zugangstore – feingranulare Berechtigungen werden lokal von der Plattform über Mandanten-bezogene Rollen
verwaltet (siehe [Berechtigungen](../../11_access_management/2_permissions/)).

Zwei Realm-Rollen wirken sich auf die Plattform aus:

| Rolle           | Effekt                                                                                                                                                                        |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `AIHubAccess`   | Für den Plattform-Login erforderlich. Benutzer ohne diese Rolle werden im Keycloak Login Flow abgelehnt.                                                                      |
| `AIHubSysAdmin` | Plattform-Administrator. Wird vom Token gelesen, um Admin-Zugriff zu gewähren und die OAuth2-Proxy Admin-Tools (Dagster, Attu, SeaweedFS, Backup) sowie Langfuse zu schützen. |

::: info Realm-Rollen vs. Plattform-Rollen
Das `aihub`-Realm definiert nur diese beiden Rollen. Feingranulare, alltägliche Berechtigungen werden separat durch
**Mandanten-bezogene Rollen** innerhalb der Plattform verwaltet – diese können Namen wie `AIHubUser` oder `AIHubAdmin`
teilen, sind aber unabhängig von Keycloak Realm-Rollen und werden nicht vom IdP abgeleitet. Weisen Sie in Ihrem Identity
Provider nur `AIHubAccess` und `AIHubSysAdmin` zu.

Für die Operator-Einrichtung der Azure App-Registrierung und Rollenzuweisung siehe
[Identity Provider Einrichtung](../../3_deployment_guide/10_identity_provider_setup/).
:::

Standardmässig werden neuen Benutzern keine Rollen automatisch zugewiesen. Dies stellt sicher, dass Benutzer, die von
einem externen Identity Provider föderiert werden, nur die Rollen erhalten, die explizit aus ihren IdP-Claims gemappt
wurden, gemäss dem Prinzip der geringsten Rechte.

### Konfiguration der automatischen Rollenzuweisung

Wenn Ihr Deployment erfordert, dass alle neuen Benutzer eine Standardrolle (z. B. `AIHubUser`) erhalten, kann dies in
Keycloak konfiguriert werden:

**Option 1: Realm-Standardrollen (gilt für alle neuen Benutzer)**

In der Keycloak Admin Console navigieren Sie zu **Realm Settings > User Registration > Default Roles** und fügen die
gewünschten Rollen hinzu. Alternativ können Sie das `defaultRoles`-Array in der Bootstrap-Realm-Konfigurationsvorlage
(`infra/deployment/templates/configs/keycloak/bootstrap/groups.json.j2` — nur beim ersten Start angewendet) festlegen:

```json
"defaultRoles": ["AIHubUser"]
```

**Option 2: Identity Provider Mapper (gilt pro IdP)**

Für eine granularere Kontrolle konfigurieren Sie Rollen-Mapper für einzelne Identity Provider. Dies ermöglicht
unterschiedliche Rollen für Benutzer aus verschiedenen Organisationen. Fügen Sie einen **Hardcoded Role** Mapper-Eintrag
zum `identityProviderMappers`-Array in
`infra/deployment/templates/configs/keycloak/bootstrap/identity-providers.json.j2` hinzu:

| Feld        | Wert                |
| ----------- | ------------------- |
| Name        | `default-user-role` |
| Mapper Type | Hardcoded Role      |
| Role        | `AIHubUser`         |

Dies weist die Rolle nur Benutzern zu, die sich über diesen spezifischen Identity Provider authentifizieren.

::: warning Identity Provider sind Bootstrap-Konfiguration
Identity Provider und ihre Mapper werden aus `bootstrap/identity-providers.json.j2` **nur beim ersten Start** durch den
Realm-Import übernommen – sie werden nicht von keycloak-config-cli abgeglichen. Änderungen in der Keycloak Admin Console
überstehen Neustarts, und Änderungen an der Konfigurationsdatei erreichen ein bereits initialisiertes Deployment nur
über die Admin Console (oder eine frische Realm-Datenbank).
:::

**Option 3: Claim-basierte Rollenzuweisung (bedingte Zuweisung)**

Für eine bedingte Rollenzuweisung basierend auf IdP-Claims (z. B. Azure AD App-Rollen) verwenden Sie das bestehende
`oidc-role-idp-mapper`-Muster, das bereits in `bootstrap/identity-providers.json.j2` konfiguriert ist. Jede Azure AD
App-Rolle wird einer entsprechenden Keycloak Realm-Rolle zugeordnet. Um eine neue Zuordnung hinzuzufügen, fügen Sie
einen Eintrag zum `identityProviderMappers`-Array hinzu:

```json
{
  "name": "role-mapper-my-role",
  "identityProviderAlias": "azure-ad",
  "identityProviderMapper": "oidc-role-idp-mapper",
  "config": {
    "syncMode": "INHERIT",
    "claim": "roles",
    "claim.value": "MyAzureAppRole",
    "role": "AIHubUser"
  }
}
```

::: warning
Die `AIHubAccess`-Rolle wird auf Keycloak Login Flow-Ebene über den Authentifizierungsfluss "Post Broker Login -
AIHubAccess Check" erzwungen. Benutzern ohne diese Rolle wird der Zugriff unabhängig von anderen Rollenzuweisungen
verweigert. Stellen Sie sicher, dass Ihre Rollenzuweisungsstrategie `AIHubAccess` für Benutzer einschliesst, die sich
anmelden können sollen.
:::

## Sicherheitsstandards und operationale Fähigkeiten

### Standardkonformität

Die Authentifizierungs- und Autorisierungsimplementierung hält sich an Industriestandard-Protokolle und
-Spezifikationen:

**OIDC- und OAuth 2.0-Standards:**

- OpenID Connect Core 1.0 für die Authentifizierung
- OAuth 2.0 Authorization Framework (RFC 6749)
- OAuth 2.0 Authorization Code Flow mit PKCE
- JSON Web Token (JWT) - RFC 7519
- JSON Web Key Set (JWKS) - RFC 7517
- OAuth 2.0 Bearer Token Usage (RFC 6750)

**Kryptografische Sicherheit:** Alle JWT Tokens werden mittels RSA-256 kryptografischer Signaturen validiert.
Öffentliche Schlüssel werden vom JWKS-Endpunkt des Identity Providers abgerufen und zur Leistungsverbesserung gecached.
Die Token-Validierung umfasst die Signaturverifikation, Aussteller-Validierung, Zielgruppen-Validierung und
Ablaufzeitprüfung bei jeder Anfrage.

### Audit und Monitoring

Alle Authentifizierungs- und Autorisierungsereignisse werden umfassend mit strukturierten Metadaten für Audit- und
Sicherheitsüberwachungszwecke protokolliert. Dies umfasst Benutzeridentität, angeforderte Ressourcen,
Berechtigungsbewertungen, Zugriffsentscheidungen und den vollständigen Anforderungskontext.

**Sicherheitsereignisprotokollierung:** Die Plattform integriert sich in OpenTelemetry-Standards, um strukturierte,
nachvollziehbare Sicherheitsereignisse bereitzustellen. Dies ermöglicht die Korrelation von Sicherheitsereignissen über
verteilte Systemkomponenten hinweg und unterstützt Compliance-Anforderungen für Audit-Trails.

**Echtzeit-Sicherheitsmonitoring:** Sicherheitsteams können Authentifizierungsmuster, Autorisierungsfehler,
Token-Validierungsereignisse und Zugriffsmuster in Echtzeit überwachen. Diese Transparenz ermöglicht die schnelle
Erkennung und Reaktion auf potenzielle Sicherheitsvorfälle.

### Regulatorische und Enterprise-Compliance

Die Authentifizierungs- und Autorisierungsarchitektur unterstützt die Einhaltung regulatorischer Anforderungen und
Enterprise-Sicherheitsstandards:

**Datenschutz-Compliance:**

- DSGVO-konforme Benutzerauthentifizierung und Datenverarbeitung
- Einhaltung des Schweizer Datenschutzgesetzes durch Self-Hosted-Deployment-Optionen
- Umfassende Audit-Trails zur Erfüllung regulatorischer Anforderungen an die Zugriffsprotokollierung
- Datenhoheit wird durch On-Premises- oder Schweizer Cloud-Deployment gewahrt

**Enterprise-Sicherheitsanforderungen:**

- Unterstützung der Multi-Faktor-Authentifizierung über Enterprise Identity Provider
- Integration in bestehende Enterprise-Identitätsinfrastruktur
- Schutz vor gängigen Authentifizierungsangriffen (Token-Replay, Session Hijacking, CSRF)
- Sicheres Token-Lifecycle-Management mit Ablauf und Widerruf
- HTTPS-only-Kommunikation für alle Authentifizierungsflüsse

**Best Practices für Sicherheit:**

- Zero-Trust-Sicherheitsmodell mit Authentifizierung für jeden API-Zugriff
- Trennung von Authentifizierungs- und Autorisierungsbelangen
- Prinzip der geringsten Rechte durch ein granulareres Berechtigungssystem
- Defense-in-Depth mit mehreren Schichten von Sicherheitskontrollen
- Regelmässige Token-Validierung und Refresh-Mechanismen

Dieser standardbasierte Ansatz zur Authentifizierung und Autorisierung stellt sicher, dass die Plattform
Enterprise-Sicherheitsanforderungen erfüllt und gleichzeitig mit Standard-Identity-Providern und
Sicherheitsinfrastrukturen interoperabel bleibt. Die Verwendung von OIDC und OAuth 2.0 bietet bewährte
Sicherheitsmechanismen, die in Unternehmensumgebungen weithin verstanden, geprüft und vertrauenswürdig sind.
