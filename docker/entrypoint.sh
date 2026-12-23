#!/bin/bash
set -euo pipefail

DB_HOST="${HOST:-db}"
DB_PORT="${PORT:-5432}"
DB_USER="${USER:-odoo}"
DB_PASSWORD="${PASSWORD:-odoo}"
DB_NAME="${ODOO_DB_NAME:-taycat_ce}"
FILESTORE_TARGET="/var/lib/odoo/filestore/${DB_NAME}"

export PGPASSWORD="${DB_PASSWORD}"

echo "[entrypoint] Waiting for PostgreSQL at ${DB_HOST}:${DB_PORT}..."
until pg_isready -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" >/dev/null 2>&1; do
    sleep 1
done

DB_EXISTS="$(psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='${DB_NAME}'")"
if [ "${DB_EXISTS}" != "1" ]; then
    echo "[entrypoint] Initializing database '${DB_NAME}'..."
    createdb -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -E UTF8 -T template0 "${DB_NAME}"

    if [ -f "/seed/taycat_ce.sql.gz" ]; then
        echo "[entrypoint] Restoring /seed/taycat_ce.sql.gz into '${DB_NAME}'..."
        gunzip -c "/seed/taycat_ce.sql.gz" | sed '/^SET transaction_timeout/d' | psql -v ON_ERROR_STOP=1 -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" >/dev/null
    elif [ -f "/seed/taycat_ce.dump" ]; then
        echo "[entrypoint] Restoring /seed/taycat_ce.dump into '${DB_NAME}'..."
        pg_restore --no-owner --no-privileges --role="${DB_USER}" \
            -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" \
            "/seed/taycat_ce.dump"
    fi
    psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" -c \
        "DELETE FROM ir_attachment WHERE url LIKE '/web/assets/%';" >/dev/null 2>&1 || true
fi

if [ -d "/seed/filestore" ] && [ ! -d "${FILESTORE_TARGET}" ]; then
    echo "[entrypoint] Copying /seed/filestore to ${FILESTORE_TARGET}..."
    mkdir -p "/var/lib/odoo/filestore"
    cp -r --no-preserve=ownership "/seed/filestore" "${FILESTORE_TARGET}"
    chmod -R u+rwX "${FILESTORE_TARGET}"
fi

# Auto-upgrade custom modules only when packaged custom_addons code changes
ADDONS_HASH_FILE="/var/lib/odoo/.last_custom_addons_hash"
CURRENT_HASH="$(find /opt/odoo/custom_addons -type f ! -path '*/__pycache__/*' ! -name '*.pyc' -print0 | LC_ALL=C sort -z | xargs -0 -r sha256sum | sha256sum | awk '{print $1}')"
PREVIOUS_HASH=""
if [ -f "${ADDONS_HASH_FILE}" ]; then
    PREVIOUS_HASH="$(cat "${ADDONS_HASH_FILE}")"
fi

MODULES="${AUTO_UPGRADE_MODULES:-ngminhat_taycat_studio,ngminhat_taycat_tiktok,ngminhat_taycat_shopee,ngminhat_knowledge,ngminhat_taycat_ai,ngminhat_taycat_production_plan,ngminhat_taycat_packing,ngminhat_taycat_mcp,ngminhat_taycat_backup,ngminhat_taycat_plm,ngminhat_taycat_rnd,ngminhat_taycat_forecast}"

if [ -f "/seed/knowledge_restore.sql.gz" ]; then
    HAS_KNOWLEDGE=$(psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" -tAc "SELECT to_regclass('public.knowledge_article') IS NOT NULL;" 2>/dev/null || echo "t")
    if [ "${HAS_KNOWLEDGE}" != "t" ]; then
        echo "[entrypoint] Restoring Knowledge database tables from /seed/knowledge_restore.sql.gz..."
        gunzip -c /seed/knowledge_restore.sql.gz | psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" -v ON_ERROR_STOP=1 >/dev/null
    fi
fi

if [ "${CURRENT_HASH}" != "${PREVIOUS_HASH}" ]; then
    echo "[entrypoint] Detected custom_addons update (${CURRENT_HASH:0:12}), checking/upgrading modules..."
    UNINSTALLED=$(psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" -tAc \
        "SELECT COALESCE(string_agg(m, ','), '') FROM unnest(string_to_array('${MODULES}', ',')) AS m LEFT JOIN ir_module_module im ON im.name = m WHERE im.state IS DISTINCT FROM 'installed';" 2>/dev/null || echo "")
    if [ -n "${UNINSTALLED}" ]; then
        echo "[entrypoint] Installing new modules: ${UNINSTALLED}"
        python3 /opt/odoo/odoo-bin -c /etc/odoo/odoo.conf -d "${DB_NAME}" \
            -i "${UNINSTALLED}" --without-demo=all --stop-after-init --no-http --log-level=warn
    fi
    python3 /opt/odoo/odoo-bin -c /etc/odoo/odoo.conf -d "${DB_NAME}" \
        -u "${MODULES}" \
        --i18n-overwrite --stop-after-init --no-http --log-level=warn
    psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" -c \
        "DELETE FROM ir_attachment WHERE url LIKE '/web/assets/%';" >/dev/null 2>&1 || true
    echo "${CURRENT_HASH}" > "${ADDONS_HASH_FILE}"
fi

# Ensure wkhtmltopdf inside container fetches report CSS/logo via internal port 8069
psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${DB_NAME}" -c \
    "INSERT INTO ir_config_parameter (key, value, create_uid, create_date, write_uid, write_date) VALUES ('report.url', 'http://127.0.0.1:8069', 1, NOW(), 1, NOW()) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, write_date = NOW();" >/dev/null 2>&1 || true

echo "[entrypoint] Starting Odoo 18 CE..."
exec "$@"
