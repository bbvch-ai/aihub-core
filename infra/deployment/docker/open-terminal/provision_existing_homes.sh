#!/bin/bash
# Recreate the account of every home already on the volume before the sandbox starts.
#
# The sandbox keeps its accounts in the container's /etc/passwd, not on the homes volume, and upstream creates one
# only on a user's first request, with the next free uid. After the container is recreated a user can therefore get
# the uid that owns another user's home and read it with their shell commands until that other user's first request,
# and homes restored from the sandbox-files bucket come back owned by root. Provisioning every home up front closes
# that window: each account keeps the uid its home is owned by where it can, and its home is owned by it either way.
#
# Runs as the image's server user: provisions through sudo, then starts the upstream entrypoint through `sudo -u`,
# because only a new login picks up the groups added here and the server reads homes through those groups.
set -euo pipefail

SERVER_USER=user
ACCOUNT_NAME='^[a-z_][a-z0-9_-]{0,31}$'
FIRST_ACCOUNT_UID=1000

if [ "$(id -u)" -ne 0 ]; then
  sudo "$0"
  exec sudo --preserve-env --set-home -u "${SERVER_USER}" /app/entrypoint.sh "$@"
fi

server_uid=$(id -u "${SERVER_USER}")

usable_uid() {
  local uid="$1"
  [ -n "${uid}" ] && [ "${uid}" -ge "${FIRST_ACCOUNT_UID}" ] && [ "${uid}" -ne "${server_uid}" ] \
    && ! getent passwd "${uid}" >/dev/null && ! getent group "${uid}" >/dev/null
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

provision_home() {
  local home="$1" name uid
  name=$(basename "${home}")
  if [ "${name}" = "${SERVER_USER}" ] || ! [[ "${name}" =~ ${ACCOUNT_NAME} ]] || getent passwd "${name}" >/dev/null \
    || getent group "${name}" >/dev/null; then
    return 0
  fi
  uid=$(previous_uid "${home}")
  if usable_uid "${uid}"; then
    groupadd -g "${uid}" "${name}"
    useradd -M -d "${home}" -s /bin/bash -u "${uid}" -g "${name}" "${name}"
  else
    useradd -M -d "${home}" -s /bin/bash -U "${name}"
  fi
  chown -R -h "${name}:${name}" "${home}"
  chmod 2770 "${home}"
  usermod -aG "${name}" "${SERVER_USER}"
  echo "Provisioned sandbox account ${name} (uid $(id -u "${name}")) for its existing home"
}

for home in /home/*/; do
  [ -L "${home%/}" ] || provision_home "${home%/}"
done
