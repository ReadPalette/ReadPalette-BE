#!/usr/bin/env bash
set -euo pipefail
dump=${1:?usage: verify-mysql-restore.sh BACKUP.sql}
test -s "$dump"
export MYSQL_ROOT_PASSWORD
MYSQL_ROOT_PASSWORD=$(openssl rand -hex 32)
container=$(docker run -d --rm --network none --tmpfs /var/lib/mysql -e MYSQL_ROOT_PASSWORD -e MYSQL_DATABASE=restore_check mysql:8.4)
trap 'docker stop "$container" >/dev/null' EXIT
for ((attempt=0; attempt<60; attempt++)); do
  if docker exec "$container" sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -h 127.0.0.1 -u root -e "SELECT 1"' >/dev/null 2>&1; then
    docker exec -i "$container" sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -u root restore_check' < "$dump"
    docker exec "$container" sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -N -u root restore_check -e "SELECT version_num FROM alembic_version"'
    exit 0
  fi
  sleep 2
done
echo 'Temporary MySQL did not become ready' >&2
exit 1
