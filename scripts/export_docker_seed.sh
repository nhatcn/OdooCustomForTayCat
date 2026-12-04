#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DB_NAME="${1:-taycat_ce}"
FILESTORE_SRC="${HOME}/.local/share/Odoo/filestore/${DB_NAME}"
SEED_DIR="${ROOT_DIR}/docker/seed"

mkdir -p "${SEED_DIR}"
echo "[1/2] Dumping PostgreSQL database '${DB_NAME}' -> ${SEED_DIR}/taycat_ce.sql.gz..."
rm -f "${SEED_DIR}/taycat_ce.dump" "${SEED_DIR}/taycat_ce.sql.gz"
pg_dump --no-owner --no-privileges "${DB_NAME}" \
    | grep -vE '^(SET transaction_timeout|\\restrict|\\unrestrict)' \
    | gzip -c > "${SEED_DIR}/taycat_ce.sql.gz"

if [ -d "${FILESTORE_SRC}" ]; then
    echo "[2/2] Syncing filestore '${FILESTORE_SRC}' -> ${SEED_DIR}/filestore..."
    rm -rf "${SEED_DIR}/filestore"
    cp -a "${FILESTORE_SRC}" "${SEED_DIR}/filestore"
else
    echo "[2/2] Warning: filestore not found at ${FILESTORE_SRC}"
fi

echo "Done! Seed ready at ${SEED_DIR}"
