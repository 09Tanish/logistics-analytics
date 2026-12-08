#!/usr/bin/env bash
# ---------------------------------------------------------------------
# setup_mysql_dev.sh: DISPOSABLE cloud/Linux development database only.
#
# Not used on Windows. For a local Windows set-up see README.md
# ("Windows set-up").
#
# What it does (idempotent):
#   1. Starts the local MySQL 8 service if it is not running.
#   2. Creates the project schemas (sql/setup/01_create_schemas.sql).
#   3. Creates the least-privilege 'olist_app'@'localhost' user with a
#      freshly generated random password, unless the user already exists.
#   4. Writes that password to .env (git-ignored). The password is never
#      printed and never stored anywhere else.
#
# Needs root, because it connects to MySQL with Ubuntu's auth_socket root
# login.
# Usage: sudo bash scripts/cloud/setup_mysql_dev.sh
# ---------------------------------------------------------------------
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env"
APP_USER="olist_app"

if ! command -v mysql >/dev/null 2>&1; then
    echo "MySQL client not found. Install with: apt-get install -y mysql-server-8.0" >&2
    exit 1
fi

if ! mysqladmin ping --silent >/dev/null 2>&1; then
    echo "Starting MySQL service..."
    service mysql start >/dev/null
    for _ in $(seq 1 30); do
        mysqladmin ping --silent >/dev/null 2>&1 && break
        sleep 1
    done
fi

echo "Creating schemas..."
mysql --protocol=socket -uroot < "${ROOT_DIR}/sql/setup/01_create_schemas.sql"

user_exists="$(mysql --protocol=socket -uroot -N -e \
    "SELECT COUNT(*) FROM mysql.user WHERE user='${APP_USER}' AND host='localhost';")"

if [[ "${user_exists}" == "0" ]]; then
    echo "Creating user ${APP_USER}@localhost with a generated password..."
    # URL-safe alphabet: no quotes or backslashes, so it is safe in SQL.
    password="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
    # Build the grants from the template, substituting the password in memory only.
    sed "s/<STRONG_PASSWORD>/${password}/" \
        "${ROOT_DIR}/config/mysql/create_app_user.example.sql" \
        | mysql --protocol=socket -uroot

    if [[ ! -f "${ENV_FILE}" ]]; then
        cp "${ROOT_DIR}/.env.example" "${ENV_FILE}"
    fi
    # Replace (or append) OLIST_DB_PASSWORD and OLIST_ENV in .env.
    python3 - "${ENV_FILE}" "${password}" <<'PY'
import re, sys
from pathlib import Path
path, password = Path(sys.argv[1]), sys.argv[2]
text = path.read_text(encoding="utf-8")
for key, value in (("OLIST_DB_PASSWORD", password), ("OLIST_ENV", "cloud")):
    pattern = re.compile(rf"^{key}=.*$", re.MULTILINE)
    line = f"{key}={value}"
    text = pattern.sub(line, text) if pattern.search(text) else text + f"\n{line}\n"
path.write_text(text, encoding="utf-8")
PY
    chmod 600 "${ENV_FILE}"
    echo "Password stored in .env (git-ignored)."
else
    echo "User ${APP_USER}@localhost already exists; .env left unchanged."
fi

echo "MySQL dev database ready: $(mysql --protocol=socket -uroot -N -e 'SELECT VERSION();')"
