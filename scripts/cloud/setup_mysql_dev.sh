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
#   3. Creates three accounts, each with a freshly generated random password
#      unless it already exists, and (re-)applies their grants every run:
#        olist_admin  schema set-up and migrations (`olist-admin migrate`)
#        olist_app    the pipeline: SELECT + INSERT only on raw, so raw
#                     source records can never be updated or deleted
#        olist_bi     dashboards and reports: reads the warehouse only
#   4. For a new account, writes its password to .env (git-ignored):
#      OLIST_DB_PASSWORD, OLIST_DB_ADMIN_PASSWORD, OLIST_DB_BI_PASSWORD.
#      Passwords are never printed. Keeping the admin password in .env is
#      acceptable ONLY for this disposable development database.
#   5. Runs `olist-admin migrate` for the real and test raw schemas when the
#      project virtual environment exists.
#
# Needs root, because it connects to MySQL with Ubuntu's auth_socket root
# login. The files it creates belong to the user who called sudo.
# Usage: sudo bash scripts/cloud/setup_mysql_dev.sh
# ---------------------------------------------------------------------
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ENV_FILE="${ROOT_DIR}/.env"
APP_USER="olist_app"
ADMIN_USER="olist_admin"
BI_USER="olist_bi"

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

# setup_account USER TEMPLATE PLACEHOLDER ENV_KEY
setup_account() {
    local user="$1" template="$2" placeholder="$3" env_key="$4"
    local exists password
    exists="$(mysql --protocol=socket -uroot -N -e \
        "SELECT COUNT(*) FROM mysql.user WHERE user='${user}' AND host='localhost';")"
    # URL-safe alphabet: no quotes or backslashes, so it is safe in SQL and sed.
    # For an existing account CREATE USER IF NOT EXISTS is a no-op, so the
    # generated value is then never used as a password.
    password="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
    sed "s/${placeholder}/${password}/" "${template}" | mysql --protocol=socket -uroot
    if [[ "${exists}" != "0" ]]; then
        echo "User ${user}@localhost already exists; grants re-applied (password unchanged)."
        return
    fi
    echo "Created ${user}@localhost with a generated password."
    if [[ ! -f "${ENV_FILE}" ]]; then
        install -m 600 -o "${SUDO_UID:-0}" -g "${SUDO_GID:-0}" \
            "${ROOT_DIR}/.env.example" "${ENV_FILE}"
    fi
    # Replace (or append) the password and OLIST_ENV in .env.
    python3 - "${ENV_FILE}" "${env_key}" "${password}" <<'PY'
import re, sys
from pathlib import Path
path, key, password = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
text = path.read_text(encoding="utf-8")
for name, value in ((key, password), ("OLIST_ENV", "cloud")):
    pattern = re.compile(rf"^{name}=.*$", re.MULTILINE)
    line = f"{name}={value}"
    text = pattern.sub(line, text) if pattern.search(text) else text + f"\n{line}\n"
path.write_text(text, encoding="utf-8")
PY
    chmod 600 "${ENV_FILE}"
    echo "Password for ${user} stored in .env as ${env_key} (git-ignored)."
}

# Runs a project command as the user who called sudo, so that no file that it
# creates belongs to root.
as_caller() {
    if [[ -n "${SUDO_USER:-}" ]]; then sudo -u "${SUDO_USER}" "$@"; else "$@"; fi
}

setup_account "${ADMIN_USER}" "${ROOT_DIR}/config/mysql/create_admin_user.example.sql" \
    "<ADMIN_PASSWORD>" OLIST_DB_ADMIN_PASSWORD
setup_account "${APP_USER}" "${ROOT_DIR}/config/mysql/create_app_user.example.sql" \
    "<STRONG_PASSWORD>" OLIST_DB_PASSWORD
setup_account "${BI_USER}" "${ROOT_DIR}/config/mysql/create_bi_user.example.sql" \
    "<BI_PASSWORD>" OLIST_DB_BI_PASSWORD

if [[ -x "${ROOT_DIR}/.venv/bin/olist-admin" ]]; then
    echo "Migrating the raw layers as ${ADMIN_USER}..."
    cd "${ROOT_DIR}"
    as_caller .venv/bin/olist-admin migrate
    as_caller .venv/bin/olist-admin migrate --schema-prefix olist_test
else
    echo "No .venv yet: run 'olist-admin migrate' after installing the project."
fi

echo "MySQL dev database ready: $(mysql --protocol=socket -uroot -N -e 'SELECT VERSION();')"
