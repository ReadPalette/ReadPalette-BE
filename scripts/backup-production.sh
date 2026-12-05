#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/.." && pwd)
env_file=${1:?usage: backup-production.sh ENV_FILE OUTPUT_DIR}
output=${2:?usage: backup-production.sh ENV_FILE OUTPUT_DIR}
mkdir -p "$output"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
temp=$(mktemp "$output/.readpalette-$stamp.XXXXXX")
trap 'rm -f -- "$temp"' EXIT
docker compose --env-file "$env_file" -f "$root/docker-compose.prod.yml" exec -T db sh -ec '
  export MYSQL_PWD="$MYSQL_PASSWORD"
  exec mysqldump -u "$MYSQL_USER" --single-transaction --quick --no-tablespaces --set-gtid-purged=OFF -- "$MYSQL_DATABASE"
' > "$temp"
test -s "$temp"
target="$output/readpalette-$stamp.sql"
ln -- "$temp" "$target"
printf '%s\n' "$target"
