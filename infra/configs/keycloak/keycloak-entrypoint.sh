#!/bin/bash
# Keycloak entrypoint for all stages.
# Substitutes environment variables in the realm JSON template before import,
# then starts Keycloak.
#
# Usage: keycloak-entrypoint.sh <kc.sh args...>
#   Dev:  keycloak-entrypoint.sh start-dev
#   Prod: keycloak-entrypoint.sh start --hostname=... --proxy-headers=...
#
# Keycloak's --import-realm does not support env var substitution natively,
# so we pre-process the template file with a pure-bash envsubst
# (the Keycloak image has no envsubst/perl/awk). Placeholders use the
# keycloak-config-cli syntax so all realm config files share one convention:
#   $(env:VAR)       — replaced with the env value (inside JSON strings)
#   "$(envjson:VAR)" — replaced including the quotes with the raw env value
#                      (used to inject JSON arrays like SUPERUSER_ROLES_JSON)
#
# Realm configuration mechanisms (see ADR 2026_06_12):
# - aihub-realm.json: Imported via --import-realm (creates realm on first
#   start only; existing realms are skipped by Keycloak's design).
# - Managed infra config (clients, scopes, roles, authentication flows,
#   identity providers): Reconciled on every start by the keycloak-config-cli
#   one-shot service (keycloak-config in docker-compose) — not by this script.
#   This includes the Langfuse sysadmin gate (custom browser flow, deny
#   sub-flows, marker client scope, and the realm browserFlow binding).
# - Realm token and session lifespans: Applied via kcadm update after startup,
#   but only while a lifespan still holds the Keycloak default (30 min idle /
#   10 h max / 5 min access token) — the first-start-only realm import never
#   propagates them to existing deployments, while operator overrides made in
#   the admin console must survive.
# - Realm mail server: once KEYCLOAK_SMTP_TENANT_ID, KEYCLOAK_SMTP_CLIENT_ID and
#   KEYCLOAK_SMTP_MAILBOX are set, written while the realm has none (the realm
#   import leaves smtpServer empty) or while the platform's server holds
#   another client id or tenant. Any other mail server is the operator's and
#   is kept.
# - SMTP client secret: written to Keycloak's file vault (tmpfs), which the
#   realm references as ${vault.smtp-client-secret}, so it never enters the
#   realm export or database.
# - Federated users: every identity provider gets the Hardcoded Role mapper
#   that grants AIHubFederatedUser, and users linked before it existed get the
#   role, so the managed flows deny all of them the password form and password
#   reset. Identity providers are bootstrap-only, so neither would otherwise
#   reach existing realms or identity providers added in the admin console.
# - Admin API scope: aihub-api-service gets the kc-admin-api default client
#   scope, which Keycloak creates only after the realm import.

set -euo pipefail

mkdir -p /opt/keycloak/data/import

VAULT_DIR=/opt/keycloak/vault
mkdir -p "$VAULT_DIR"
if [[ -n "${KEYCLOAK_SMTP_CLIENT_SECRET:-}" ]]; then
  printf '%s' "$KEYCLOAK_SMTP_CLIENT_SECRET" > "$VAULT_DIR/aihub_smtp-client-secret"
fi

bash_envsubst() {
  local content
  content=$(cat "$1")
  while IFS= read -r var; do
    if [[ -v $var ]]; then
      content=${content//"\$(env:$var)"/"${!var}"}
      content=${content//"\"\$(envjson:$var)\""/"${!var}"}
    fi
  done < <(compgen -v)
  echo "$content"
}

bash_envsubst /opt/keycloak/data/import-templates/aihub-realm.json \
  > /opt/keycloak/data/import/aihub-realm.json

KCADM=/opt/keycloak/bin/kcadm.sh

# The realm import leaves the mail server empty, so this writes it to new and
# existing realms alike. The platform's mail server is the one on the platform's
# host that logs in as KEYCLOAK_SMTP_MAILBOX; it is rewritten whenever its
# client id or tenant differ from KEYCLOAK_SMTP_*, so replacing the Entra app
# needs only the variables and a restart. Any other mail server, including an
# operator's own Microsoft 365 mailbox on the same host, was set in the admin
# console and is kept.
apply_realm_mail_server_default() {
  if [[ -z "${KEYCLOAK_SMTP_TENANT_ID:-}" || -z "${KEYCLOAK_SMTP_CLIENT_ID:-}" \
    || -z "${KEYCLOAK_SMTP_MAILBOX:-}" ]]; then
    echo "KEYCLOAK_SMTP_TENANT_ID, KEYCLOAK_SMTP_CLIENT_ID or KEYCLOAK_SMTP_MAILBOX is empty; leaving realm mail server unchanged."
    return
  fi

  local current
  # kcadm returns nested objects empty unless their fields are listed.
  if ! current=$($KCADM get realms/aihub --fields 'smtpServer(host,user,authTokenUrl,authTokenClientId)' 2> /dev/null); then
    echo "ERROR: Failed to read realm mail server; leaving unchanged."
    return
  fi
  current=${current//[[:space:]]/}
  if [[ "$current" == *'"host":'* ]] \
    && [[ "$current" != *'"host":"smtp.office365.com"'* \
      || "$current" != *"\"user\":\"$KEYCLOAK_SMTP_MAILBOX\""* ]]; then
    echo "Realm mail server set by an operator; leaving unchanged."
    return
  fi
  if [[ "$current" == *"\"authTokenClientId\":\"$KEYCLOAK_SMTP_CLIENT_ID\""* \
    && "$current" == *"/$KEYCLOAK_SMTP_TENANT_ID/oauth2/"* ]]; then
    echo "Realm mail server up to date; leaving unchanged."
    return
  fi

  local smtp_file=/tmp/aihub-smtp-server.json
  cat > "$smtp_file.template" << 'SMTP_EOF'
{ "smtpServer": {"auth": "true", "authTokenClientId": "$(env:KEYCLOAK_SMTP_CLIENT_ID)", "authTokenClientSecret": "${vault.smtp-client-secret}", "authTokenScope": "https://outlook.office365.com/.default", "authTokenUrl": "https://login.microsoftonline.com/$(env:KEYCLOAK_SMTP_TENANT_ID)/oauth2/v2.0/token", "authType": "token", "from": "$(env:KEYCLOAK_SMTP_MAILBOX)", "fromDisplayName": "Swiss AI-Hub", "host": "smtp.office365.com", "port": "587", "ssl": "false", "starttls": "true", "user": "$(env:KEYCLOAK_SMTP_MAILBOX)"} }
SMTP_EOF
  bash_envsubst "$smtp_file.template" > "$smtp_file"
  $KCADM update realms/aihub -f "$smtp_file" \
    && echo "Realm mail server applied." \
    || echo "ERROR: Failed to apply realm mail server."
  rm -f "$smtp_file" "$smtp_file.template"
}

FEDERATED_ROLE=AIHubFederatedUser
FEDERATED_MAPPER=aihub-federated-user-role

# The role is created here too because keycloak-config (which manages it) may
# not have run yet when this upgrade start reaches this point; the mapper cannot
# reference a missing role.
mark_federated_users() {
  if ! $KCADM get "roles/$FEDERATED_ROLE" -r aihub > /dev/null 2>&1; then
    $KCADM create roles -r aihub -s "name=$FEDERATED_ROLE" > /dev/null \
      || { echo "ERROR: Failed to create role $FEDERATED_ROLE; federated users not marked."; return; }
  fi

  local aliases members alias mappers linked user_id
  if ! aliases=$($KCADM get identity-provider/instances -r aihub --fields alias --format csv --noquotes) \
    || ! members=$($KCADM get "roles/$FEDERATED_ROLE/users" -r aihub --fields id --format csv --noquotes -l 1000000); then
    echo "ERROR: Failed to read identity providers or role members; federated users not marked."
    return
  fi

  for alias in $aliases; do
    if ! mappers=$($KCADM get "identity-provider/instances/$alias/mappers" -r aihub --fields name --format csv --noquotes); then
      echo "ERROR: Failed to read mappers of identity provider $alias."
      continue
    fi
    if ! grep -qx "$FEDERATED_MAPPER" <<< "$mappers"; then
      $KCADM create "identity-provider/instances/$alias/mappers" -r aihub \
        -s "name=$FEDERATED_MAPPER" -s "identityProviderAlias=$alias" \
        -s identityProviderMapper=oidc-hardcoded-role-idp-mapper \
        -s config.syncMode=FORCE -s "config.role=$FEDERATED_ROLE" > /dev/null \
        && echo "Added $FEDERATED_MAPPER mapper to identity provider $alias." \
        || echo "ERROR: Failed to add $FEDERATED_MAPPER mapper to identity provider $alias."
    fi

    if ! linked=$($KCADM get users -r aihub -q "idpAlias=$alias" --fields id --format csv --noquotes -l 1000000); then
      echo "ERROR: Failed to read users linked to identity provider $alias."
      continue
    fi
    for user_id in $linked; do
      if ! grep -qx "$user_id" <<< "$members"; then
        $KCADM add-roles -r aihub --uid "$user_id" --rolename "$FEDERATED_ROLE" \
          && echo "Granted $FEDERATED_ROLE to user $user_id linked to $alias." \
          || echo "ERROR: Failed to grant $FEDERATED_ROLE to user $user_id."
      fi
    done
  done
}

API_SERVICE_CLIENT_ID=aihub-api-service
ADMIN_API_SCOPE=kc-admin-api

# Keycloak 26.8.2+ refuses Admin REST API tokens without kc-admin-api (401), and
# its migration assigns the scope to admin-cli and security-admin-console only.
# The realm import ignores the reference in aihub-api-service because Keycloak
# creates the scope after importing, and keycloak-config, which assigns it too,
# may not have run yet or may have failed: without the scope every Admin API
# call of the API fails.
grant_api_service_admin_api_scope() {
  local scope_id client_id assigned
  if ! scope_id=$($KCADM get client-scopes -r aihub --fields id,name --format csv --noquotes \
    | grep -x "[^,]*,$ADMIN_API_SCOPE" | cut -d, -f1) || [[ -z "$scope_id" ]]; then
    echo "ERROR: Client scope $ADMIN_API_SCOPE not found; $API_SERVICE_CLIENT_ID cannot call the Admin API."
    return
  fi
  if ! client_id=$($KCADM get clients -r aihub -q "clientId=$API_SERVICE_CLIENT_ID" --fields id --format csv --noquotes) \
    || [[ -z "$client_id" ]] \
    || ! assigned=$($KCADM get "clients/$client_id/default-client-scopes" -r aihub --fields name --format csv --noquotes); then
    echo "ERROR: Failed to read client $API_SERVICE_CLIENT_ID; $ADMIN_API_SCOPE not assigned."
    return
  fi
  if grep -qx "$ADMIN_API_SCOPE" <<< "$assigned"; then
    return
  fi
  $KCADM update "clients/$client_id/default-client-scopes/$scope_id" -r aihub \
    && echo "Added $ADMIN_API_SCOPE to the default client scopes of $API_SERVICE_CLIENT_ID." \
    || echo "ERROR: Failed to add $ADMIN_API_SCOPE to $API_SERVICE_CLIENT_ID."
}

# Post-startup configuration applied on every start: realm token and session
# lifespans via kcadm (the realm import only runs on first start, so existing
# deployments would otherwise never pick up lifespan changes and stay on
# Keycloak defaults of 30 min idle / 10 h max / 5 min access token). Each
# lifespan is only written while it still holds the Keycloak default — values
# customized by operators in the admin console are left untouched.
(
  echo "Waiting for Keycloak to be ready before applying post-startup configuration..."
  until $KCADM config credentials \
    --server http://localhost:8080 \
    --realm master \
    --user "$KC_BOOTSTRAP_ADMIN_USERNAME" \
    --password "$KC_BOOTSTRAP_ADMIN_PASSWORD" > /dev/null 2>&1; do
    sleep 3
  done

  current_lifespans=$($KCADM get realms/aihub \
    --fields ssoSessionIdleTimeout,ssoSessionMaxLifespan,accessTokenLifespan 2> /dev/null)
  lifespan_updates=()
  if [[ "$current_lifespans" =~ \"ssoSessionIdleTimeout\"[[:space:]]*:[[:space:]]*1800([^0-9]|$) ]]; then
    lifespan_updates+=(-s ssoSessionIdleTimeout=432000)
  fi
  if [[ "$current_lifespans" =~ \"ssoSessionMaxLifespan\"[[:space:]]*:[[:space:]]*36000([^0-9]|$) ]]; then
    lifespan_updates+=(-s ssoSessionMaxLifespan=2592000)
  fi
  if [[ "$current_lifespans" =~ \"accessTokenLifespan\"[[:space:]]*:[[:space:]]*300([^0-9]|$) ]]; then
    lifespan_updates+=(-s accessTokenLifespan=3600)
  fi
  if [ ${#lifespan_updates[@]} -gt 0 ]; then
    $KCADM update realms/aihub "${lifespan_updates[@]}" \
      && echo "Realm token and session lifespans applied successfully." \
      || echo "ERROR: Failed to apply realm token and session lifespans."
  else
    echo "Realm token and session lifespans differ from Keycloak defaults; leaving unchanged."
  fi

  grant_api_service_admin_api_scope
  apply_realm_mail_server_default
  mark_federated_users
) &

exec /opt/keycloak/bin/kc.sh "$@" --import-realm --vault=file --vault-dir="$VAULT_DIR"
