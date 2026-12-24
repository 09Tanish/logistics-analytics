#!/usr/bin/env bash
# ---------------------------------------------------------------------
# Prepares the development container: Python environment, MySQL 8 and the
# SYNTHETIC sample. Runs by itself when a Codespace is created or rebuilt.
#
# Uses no secrets: the database passwords are generated here and written to
# .env, which Git ignores.
# ---------------------------------------------------------------------
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# On your own computer this folder may hold your own environment and passwords.
if [[ -d .venv/Scripts ]] || { [[ -e .env ]] && ! grep -q '^OLIST_ENV=cloud$' .env; }; then
    echo "This folder has a set-up that this script did not create. Nothing was changed." >&2
    echo "Use GitHub Codespaces, or open a fresh clone in the container." >&2
    exit 1
fi

sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
    mysql-server-8.0 python3-venv >/dev/null

python3 -m venv --clear .venv
.venv/bin/python -m pip install --quiet --only-binary=:all: --require-hashes -r requirements.lock
.venv/bin/python -m pip install --quiet --no-deps --no-build-isolation -e .
git config core.hooksPath .githooks # refuses commits with data or credentials

sudo bash scripts/cloud/setup_mysql_dev.sh
.venv/bin/olist-pipeline run --sample --schema-prefix olist_test

echo "Ready. Run the tests with: .venv/bin/python -m pytest"
