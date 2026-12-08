#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SEED_DIR="${ROOT_DIR}/docker/seed"

DB_NAME="taycat_ce"
DB_USER="${POSTGRES_USER:-odoo}"
MODE="auto"
PACK_BUNDLE=false

for arg in "$@"; do
    case "$arg" in
        --local)
            MODE="local"
            ;;
        --docker)
            MODE="docker"
            ;;
        --pack)
            PACK_BUNDLE=true
            ;;
        -h|--help)
            echo "Usage: $0 [db_name] [--docker|--local] [--pack]"
            echo "  db_name   Database name (default: taycat_ce)"
            echo "  --docker  Force export from Docker containers (taycat_odoo_db & taycat_odoo_app)"
            echo "  --local   Force export from host PostgreSQL & ~/.local/share/Odoo/filestore"
            echo "  --pack    Also create portable archive taycat_seed_YYYY-MM-DD.tar.gz in repo root"
            exit 0
            ;;
        *)
            DB_NAME="$arg"
            ;;
    esac
done

if [ "${MODE}" = "auto" ]; then
    if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' 2>/dev/null | grep -qx 'taycat_odoo_db'; then
        MODE="docker"
    else
        MODE="local"
    fi
fi

mkdir -p "${SEED_DIR}"
rm -f "${SEED_DIR}/taycat_ce.dump" "${SEED_DIR}/taycat_ce.sql.gz"
rm -rf "${SEED_DIR}/filestore"

if [ "${MODE}" = "docker" ]; then
    echo "[1/2] Dumping PostgreSQL database '${DB_NAME}' from container 'taycat_odoo_db'..."
    docker exec taycat_odoo_db pg_dump -U "${DB_USER}" --no-owner --no-privileges "${DB_NAME}" \
        | grep -vE '^(SET transaction_timeout|\\restrict|\\unrestrict)' \
        | gzip -c > "${SEED_DIR}/taycat_ce.sql.gz"

    if docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qx 'taycat_odoo_app'; then
        echo "[2/2] Copying filestore from 'taycat_odoo_app:/var/lib/odoo/filestore/${DB_NAME}'..."
        if docker exec taycat_odoo_app test -d "/var/lib/odoo/filestore/${DB_NAME}"; then
            docker cp "taycat_odoo_app:/var/lib/odoo/filestore/${DB_NAME}" "${SEED_DIR}/filestore"
        else
            echo "[2/2] Warning: /var/lib/odoo/filestore/${DB_NAME} not found inside taycat_odoo_app"
        fi
    else
        echo "[2/2] Warning: container 'taycat_odoo_app' not found, skipping filestore copy"
    fi
else
    FILESTORE_SRC="${HOME}/.local/share/Odoo/filestore/${DB_NAME}"
    echo "[1/2] Dumping local PostgreSQL database '${DB_NAME}' -> ${SEED_DIR}/taycat_ce.sql.gz..."
    pg_dump --no-owner --no-privileges "${DB_NAME}" \
        | grep -vE '^(SET transaction_timeout|\\restrict|\\unrestrict)' \
        | gzip -c > "${SEED_DIR}/taycat_ce.sql.gz"

    if [ -d "${FILESTORE_SRC}" ]; then
        echo "[2/2] Copying local filestore '${FILESTORE_SRC}' -> ${SEED_DIR}/filestore..."
        cp -a "${FILESTORE_SRC}" "${SEED_DIR}/filestore"
    else
        echo "[2/2] Warning: filestore not found at ${FILESTORE_SRC}"
    fi
fi

chmod -R a+rX "${SEED_DIR}"

if [ "${PACK_BUNDLE}" = true ]; then
    ARCHIVE_PATH="${ROOT_DIR}/taycat_seed_$(date +%F).tar.gz"
    echo "[3/3] Packing portable seed bundle -> ${ARCHIVE_PATH}..."
    tar -C "${ROOT_DIR}" -czf "${ARCHIVE_PATH}" docker/seed
    echo "Bundle created: ${ARCHIVE_PATH}"
fi

echo "Done! Seed ready at ${SEED_DIR}"
