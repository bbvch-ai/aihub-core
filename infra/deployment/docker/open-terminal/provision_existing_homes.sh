#!/bin/bash
# Recreate the account of every home already on the volume before the sandbox starts.
#
# The sandbox keeps its accounts in the container's /etc/passwd, not on the homes volume, and upstream creates one
# only on a user's first request, with the next free uid. After the container is recreated a user can therefore get
# the uid that owns another user's home and read it with their shell commands until that other user's first request,
# and homes restored from the sandbox-files bucket come back owned by root. Provisioning every home up front closes
# that window: each account keeps the uid its home is owned by where it can, and its home is owned by it either way.
#
# The accounts are appended to the account files in one write, with the entries useradd would make. A useradd per
# home rewrites every account file each time, so start-up grew with the square of the number of homes: 1000 homes
# took over three minutes, past the probes that then restart the container into the same loop.
#
# Runs as the image's server user: provisions through sudo, then starts the upstream entrypoint through `sudo -u`,
# because only a new login picks up the groups added here and the server reads homes through those groups.
set -euo pipefail

SERVER_USER=user
ACCOUNT_NAME='^[a-z_][a-z0-9_-]{0,31}$'
FIRST_ACCOUNT_UID=1000
LAST_ACCOUNT_UID=60000

if [ "$(id -u)" -ne 0 ]; then
  sudo "$0"
  exec sudo --preserve-env --set-home -u "${SERVER_USER}" /app/entrypoint.sh "$@"
fi

server_uid=$(id -u "${SERVER_USER}")
days_since_epoch=$(($(date +%s) / 86400))
declare -A claimed_uids=()
passwd_entries=()
group_entries=()
shadow_entries=()
gshadow_entries=()
provisioned_homes=()

usable_uid() {
  local uid="$1"
  [[ "${uid}" =~ ^[0-9]+$ ]] && [ "${uid}" -ge "${FIRST_ACCOUNT_UID}" ] && [ "${uid}" -le "${LAST_ACCOUNT_UID}" ] \
    && [ "${uid}" -ne "${server_uid}" ] && [ -z "${claimed_uids[${uid}]:-}" ] \
    && ! getent passwd "${uid}" >/dev/null && ! getent group "${uid}" >/dev/null
}

free_uid() {
  local uid
  for ((uid = FIRST_ACCOUNT_UID; uid <= LAST_ACCOUNT_UID; uid++)); do
    if usable_uid "${uid}"; then
      echo "${uid}"
      return 0
    fi
  done
  return 1
}

previous_uid() {
  local home="$1" uid
  uid=$(stat -c '%u' "${home}")
  if [ "${uid}" -eq 0 ]; then
    # A restored home: the bucket holds no folder metadata, so its files carry the owner.
    uid=$(find "${home}" -xdev -type f ! -uid 0 ! -uid "${server_uid}" -printf '%U\n' -quit)
  fi
  echo "${uid}"
}

claim_account() {
  local home="$1" name uid
  name=$(basename "${home}")
  if [ "${name}" = "${SERVER_USER}" ] || ! [[ "${name}" =~ ${ACCOUNT_NAME} ]] || getent passwd "${name}" >/dev/null \
    || getent group "${name}" >/dev/null; then
    return 0
  fi
  uid=$(previous_uid "${home}")
  usable_uid "${uid}" || uid=$(free_uid)
  claimed_uids[${uid}]="${name}"
  passwd_entries+=("${name}:x:${uid}:${uid}::${home}:/bin/bash")
  group_entries+=("${name}:x:${uid}:${SERVER_USER}")
  shadow_entries+=("${name}:!:${days_since_epoch}:0:99999:7:::")
  gshadow_entries+=("${name}:!::${SERVER_USER}")
  provisioned_homes+=("${uid}:${home}")
}

for home in /home/*/; do
  [ -L "${home%/}" ] || claim_account "${home%/}"
done
[ "${#provisioned_homes[@]}" -gt 0 ] || exit 0

printf '%s\n' "${passwd_entries[@]}" >>/etc/passwd
printf '%s\n' "${group_entries[@]}" >>/etc/group
printf '%s\n' "${shadow_entries[@]}" >>/etc/shadow
printf '%s\n' "${gshadow_entries[@]}" >>/etc/gshadow

for entry in "${provisioned_homes[@]}"; do
  uid="${entry%%:*}"
  home="${entry#*:}"
  chown -R -h "${uid}:${uid}" "${home}"
  chmod 2770 "${home}"
  echo "Provisioned sandbox account ${claimed_uids[${uid}]} (uid ${uid}) for its existing home"
done
