#!/usr/bin/env python3
"""Merge a fresh DB (db2) while keeping Users, Shopee, and TikTok data from an existing DB (db1).

Safety guarantees:
  - By default writes into a separate output DB (--out-db) cloned from db2, leaving BOTH db1 and db2 untouched.
  - Supports --dry-run to inspect counts and potential conflicts without modifying anything.
  - Matches users by LOWER(TRIM(login)) and syncs res_groups_users_rel via XML IDs (never assumes IDs match).
  - Remaps foreign keys (users, companies, products, templates, warehouses, locations, partners, sale orders).
  - Allocates fresh IDs for copied Shopee/TikTok sale_order & sale_order_line rows to avoid colliding with db2 orders.
  - Syncs all modified PostgreSQL sequences at the end.

Usage examples:
  # 1. Dry-run preview (read-only on db1 & db2):
  python3 scripts/merge_db2_keep_channels_users.py --db1 taycat_ce --db2 taycat_new --dry-run

  # 2. Create merged DB 'taycat_merged' from existing db2 + db1 (Shopee/TikTok/Users):
  python3 scripts/merge_db2_keep_channels_users.py --db1 taycat_ce --db2 taycat_new --out-db taycat_merged

  # 3. Restore db2 directly from a .dump file first, then merge into taycat_merged:
  python3 scripts/merge_db2_keep_channels_users.py --db1 taycat_ce --dump /path/to/db2.dump --out-db taycat_merged

  # 4. In-place merge directly into db2 (destructive to db2 Shopee/TikTok tables; take a backup first!):
  python3 scripts/merge_db2_keep_channels_users.py --db1 taycat_ce --db2 taycat_new --in-place --force
"""
import argparse
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import psycopg2
from psycopg2 import sql
from psycopg2.extras import RealDictCursor

CHANNEL_TABLES_ORDERED = [
    # Base shop & config tables
    "ecommerce_shop",
    "shopee_shop",
    "shopee_product_category",
    "tiktok_service",
    "tiktok_shop",
    "tiktok_delivery_carrier",
    "tiktok_delivery_service",
    "tiktok_payment_method",
    "tiktok_stock_warehouse",
    "stock_warehouse_tiktok_stock_warehouse_rel",
    "tiktok_product_category",
    "tiktok_product_brand",
    # Product mappings & images
    "ecommerce_product",
    "ecommerce_product_image",
    "ecommerce_product_location_line",
    "ecommerce_product_wholesale",
    "ecommerce_product_delivery_carrier_rel",
    "tiktok_product_template",
    "tiktok_product_product",
    # Operations / queues / webhooks / logs
    "wizard_sync_ecommerce_shopee",
    "shopee_shop_wizard_sync_ecommerce_shopee_rel",
    "shopee_queue_order",
    "log_history_shopee",
    "ecommerce_webhook",
    "ecommerce_transaction_log",
    "tiktok_queue_order",
    "tiktok_webhook",
    "tiktok_api_request",
    "tiktok_import_export_operation",
]

# Columns on channel tables that are FK references to non-channel tables
EXTERNAL_FK_RULES = {
    "create_uid": "user",
    "write_uid": "user",
    "user_id": "user",
    "company_id": "company",
    "temporary_company_id": "company",
    "odoo_variant_id": "product_product",
    "odoo_product_id": "product_product",
    "odoo_tmpl_id": "product_template",
    "odoo_product_template_id": "product_template",
    "sale_id": "sale_order",
    "partner_id": "partner",
    "warehouse_id": "warehouse",
    "odoo_location_id": "location",
    "team_id": "team",
    "carrier_id": "carrier",
    "payment_term_id": "payment_term",
}

PRESERVED_PARAM_PATTERNS = ("%shopee%", "%tiktok%")


def connect_db(dbname, host, port, user, password):
    conn = psycopg2.connect(dbname=dbname, host=host, port=port, user=user, password=password)
    conn.autocommit = False
    return conn


def get_existing_tables(cur):
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    return {r[0] for r in cur.fetchall()}


def get_table_columns(cur, table):
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        ORDER BY ordinal_position
        """,
        (table,),
    )
    return [r[0] for r in cur.fetchall()]


def get_table_pk_cols(cur, table):
    cur.execute(
        """
        SELECT kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
        WHERE tc.table_schema = 'public' AND tc.table_name = %s AND tc.constraint_type = 'PRIMARY KEY'
        ORDER BY kcu.ordinal_position
        """,
        (table,),
    )
    return [r[0] for r in cur.fetchall()]


def get_sequence_for_col(cur, table, col="id"):
    cur.execute("SELECT pg_get_serial_sequence(%s, %s)", (f"public.{table}", col))
    row = cur.fetchone()
    return row[0] if row and row[0] else None


def sync_sequence(cur, table, col="id"):
    seq = get_sequence_for_col(cur, table, col)
    if not seq:
        return
    cur.execute(
        sql.SQL("SELECT COALESCE(MAX({c}), 0) FROM {t}").format(c=sql.Identifier(col), t=sql.Identifier(table))
    )
    max_id = cur.fetchone()[0] or 0
    if max_id > 0:
        cur.execute("SELECT setval(%s, %s, true)", (seq, max_id))
    else:
        cur.execute("SELECT setval(%s, 1, false)", (seq,))


def db_exists(admin_conn, dbname):
    with admin_conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,))
        return cur.fetchone() is not None


def terminate_connections(admin_conn, dbname):
    with admin_conn.cursor() as cur:
        cur.execute(
            """
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = %s AND pid <> pg_backend_pid()
            """,
            (dbname,),
        )


def clone_database(args, src_db, dst_db):
    admin = connect_db("postgres", args.host, args.port, args.user, args.password)
    admin.autocommit = True
    try:
        if db_exists(admin, dst_db):
            if not args.force:
                raise RuntimeError(f"Output DB '{dst_db}' already exists. Pass --force to drop & recreate it.")
            print(f"[clone] Dropping existing output DB '{dst_db}'...")
            terminate_connections(admin, dst_db)
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(dst_db)))
        print(f"[clone] Cloning '{src_db}' -> '{dst_db}'...")
        terminate_connections(admin, src_db)
        with admin.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE DATABASE {} WITH TEMPLATE {} OWNER {}").format(
                    sql.Identifier(dst_db),
                    sql.Identifier(src_db),
                    sql.Identifier(args.user),
                )
            )
    finally:
        admin.close()


def restore_dump_into_db(args, dump_path, dst_db):
    if not os.path.isfile(dump_path):
        raise FileNotFoundError(f"Dump file not found: {dump_path}")
    admin = connect_db("postgres", args.host, args.port, args.user, args.password)
    admin.autocommit = True
    try:
        if db_exists(admin, dst_db):
            if not args.force:
                raise RuntimeError(f"DB '{dst_db}' already exists. Pass --force to drop & recreate it from dump.")
            print(f"[restore] Dropping existing DB '{dst_db}'...")
            terminate_connections(admin, dst_db)
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(dst_db)))
        print(f"[restore] Creating DB '{dst_db}'...")
        with admin.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE DATABASE {} WITH ENCODING 'UTF8' TEMPLATE template0 OWNER {}").format(
                    sql.Identifier(dst_db),
                    sql.Identifier(args.user),
                )
            )
    finally:
        admin.close()

    env = os.environ.copy()
    env["PGPASSWORD"] = args.password
    cmd = [
        "pg_restore",
        "--no-owner",
        "--no-privileges",
        "-h", args.host,
        "-p", str(args.port),
        "-U", args.user,
        "-d", dst_db,
        dump_path,
    ]
    print(f"[restore] Restoring '{dump_path}' into '{dst_db}'...")
    res = subprocess.run(cmd, env=env, text=True, capture_output=True)
    if res.returncode not in (0, 1):
        raise RuntimeError(f"pg_restore failed (code {res.returncode}):\n{res.stderr[:2000]}")
    if res.returncode == 1:
        print("[restore] pg_restore finished with minor warnings (code 1).")


def discover_channel_tables(cur1, cur2):
    t1 = get_existing_tables(cur1)
    t2 = get_existing_tables(cur2)
    auto_pat = lambda t: (
        t.startswith("tiktok_")
        or t.startswith("shopee_")
        or t.startswith("ecommerce_")
        or t == "log_history_shopee"
        or t == "wizard_sync_ecommerce_shopee"
        or t == "stock_warehouse_tiktok_stock_warehouse_rel"
    )
    ordered = [t for t in CHANNEL_TABLES_ORDERED if t in t1 and t in t2]
    extra = sorted(t for t in (t1 & t2) if auto_pat(t) and t not in ordered)
    missing_in_db2 = sorted(t for t in t1 if (t in CHANNEL_TABLES_ORDERED or auto_pat(t)) and t not in t2)
    return ordered + extra, missing_in_db2


def build_name_id_map(cur1, cur2, table, key_expr="LOWER(TRIM(name::text))"):
    """Map db1 record id -> db2 record id by normalized name/key."""
    t1 = get_existing_tables(cur1)
    t2 = get_existing_tables(cur2)
    if table not in t1 or table not in t2:
        return {}, {}
    cur1.execute(f"SELECT id, {key_expr} AS k FROM {table}")
    src = cur1.fetchall()
    cur2.execute(f"SELECT id, {key_expr} AS k FROM {table}")
    dst_rows = cur2.fetchall()
    dst_by_key = {}
    dst_ids = set()
    for did, dk in dst_rows:
        dst_ids.add(did)
        if dk:
            dst_by_key.setdefault(dk, did)
    mapping = {}
    for sid, sk in src:
        if sk and sk in dst_by_key:
            mapping[sid] = dst_by_key[sk]
        elif sid in dst_ids:
            mapping[sid] = sid
    return mapping, dst_ids


def build_product_code_map(cur1, cur2, table):
    """Map db1 product_product/product_template id -> db2 id using default_code first, then fallback id if same."""
    cur1.execute(f"SELECT id, NULLIF(LOWER(TRIM(default_code)), '') FROM {table}")
    src = cur1.fetchall()
    cur2.execute(f"SELECT id, NULLIF(LOWER(TRIM(default_code)), '') FROM {table}")
    dst_rows = cur2.fetchall()
    dst_by_code = {}
    dst_code_by_id = {}
    for did, dc in dst_rows:
        dst_code_by_id[did] = dc
        if dc:
            dst_by_code.setdefault(dc, did)
    mapping = {}
    unmatched = 0
    for sid, sc in src:
        if sc and sc in dst_by_code:
            mapping[sid] = dst_by_code[sc]
        elif sid in dst_code_by_id and not sc and not dst_code_by_id[sid]:
            mapping[sid] = sid
        else:
            unmatched += 1
    return mapping, unmatched


def build_group_xmlid_map(cur1, cur2):
    cur1.execute(
        "SELECT res_id, module || '.' || name FROM ir_model_data WHERE model = 'res.groups'"
    )
    src_xml = {rid: xid for rid, xid in cur1.fetchall()}
    cur2.execute(
        "SELECT module || '.' || name, res_id FROM ir_model_data WHERE model = 'res.groups'"
    )
    dst_by_xml = {xid: rid for xid, rid in cur2.fetchall()}
    gmap = {}
    for sid, xid in src_xml.items():
        if xid in dst_by_xml:
            gmap[sid] = dst_by_xml[xid]
    return gmap


def merge_users(cur1, cur2, dry_run=False, deactivate_db2_only=False):
    """Keep all users & passwords & groups from db1 inside target (db2), matching by LOWER(TRIM(login))."""
    u_cols1 = set(get_table_columns(cur1, "res_users"))
    u_cols2 = set(get_table_columns(cur2, "res_users"))
    common_u_cols = u_cols1 & u_cols2

    p_cols1 = set(get_table_columns(cur1, "res_partner"))
    p_cols2 = set(get_table_columns(cur2, "res_partner"))
    common_p_cols = p_cols1 & p_cols2

    company_map, dst_company_ids = build_name_id_map(cur1, cur2, "res_company")
    default_company_id = min(dst_company_ids) if dst_company_ids else 1
    group_map = build_group_xmlid_map(cur1, cur2)

    cur1_dict = cur1.connection.cursor(cursor_factory=RealDictCursor)
    cur2_dict = cur2.connection.cursor(cursor_factory=RealDictCursor)

    cur1_dict.execute("SELECT * FROM res_users ORDER BY id")
    src_users = cur1_dict.fetchall()
    cur1_dict.execute("SELECT * FROM res_partner")
    src_partners = {r["id"]: r for r in cur1_dict.fetchall()}

    cur2_dict.execute("SELECT * FROM res_users ORDER BY id")
    dst_users = cur2_dict.fetchall()
    dst_by_login = {}
    for du in dst_users:
        lk = (du["login"] or "").strip().lower()
        if lk:
            dst_by_login[lk] = du

    src_logins = {(u["login"] or "").strip().lower() for u in src_users if (u["login"] or "").strip()}
    db2_only_users = [du for du in dst_users if (du["login"] or "").strip().lower() not in src_logins]

    user_id_map = {}
    partner_id_map = {}
    updated_count = 0
    inserted_count = 0

    # Columns preserved from db1 onto matched db2 users
    preserve_u_cols = [
        c for c in ("active", "password", "signature", "notification_type", "share", "totp_secret")
        if c in common_u_cols
    ]
    preserve_p_cols = [
        c for c in ("name", "email", "phone", "mobile", "lang", "tz")
        if c in common_p_cols
    ]

    for su in src_users:
        lk = (su["login"] or "").strip().lower()
        sp = src_partners.get(su["partner_id"])
        if lk in dst_by_login:
            du = dst_by_login[lk]
            user_id_map[su["id"]] = du["id"]
            if sp:
                partner_id_map[sp["id"]] = du["partner_id"]
            updated_count += 1
            if not dry_run:
                # Update user fields (password, active, signature, etc.)
                if preserve_u_cols:
                    set_clause = sql.SQL(", ").join(
                        sql.SQL("{} = %s").format(sql.Identifier(c)) for c in preserve_u_cols
                    )
                    vals = [su[c] for c in preserve_u_cols] + [du["id"]]
                    cur2.execute(
                        sql.SQL("UPDATE res_users SET {} WHERE id = %s").format(set_clause),
                        vals,
                    )
                if sp and preserve_p_cols:
                    set_p = sql.SQL(", ").join(
                        sql.SQL("{} = %s").format(sql.Identifier(c)) for c in preserve_p_cols
                    )
                    pvals = [sp[c] for c in preserve_p_cols] + [du["partner_id"]]
                    cur2.execute(
                        sql.SQL("UPDATE res_partner SET {} WHERE id = %s").format(set_p),
                        pvals,
                    )
        else:
            inserted_count += 1
            if dry_run:
                user_id_map[su["id"]] = -su["id"]
                continue
            # Create partner in target DB first
            target_company = company_map.get(su.get("company_id"), default_company_id)
            p_insert_cols = [
                c for c in ("name", "email", "phone", "mobile", "lang", "tz", "active", "type", "is_company", "display_name")
                if c in common_p_cols
            ]
            p_vals = [sp.get(c) if sp else None for c in p_insert_cols]
            if "name" in p_insert_cols and not p_vals[p_insert_cols.index("name")]:
                p_vals[p_insert_cols.index("name")] = su["login"]
            if "active" in p_insert_cols and p_vals[p_insert_cols.index("active")] is None:
                p_vals[p_insert_cols.index("active")] = True
            if "company_id" in common_p_cols:
                p_insert_cols.append("company_id")
                p_vals.append(target_company)
            cur2.execute(
                sql.SQL("INSERT INTO res_partner ({}) VALUES ({}) RETURNING id").format(
                    sql.SQL(", ").join(sql.Identifier(c) for c in p_insert_cols),
                    sql.SQL(", ").join(sql.Placeholder() for _ in p_insert_cols),
                ),
                p_vals,
            )
            new_pid = cur2.fetchone()[0]
            if sp:
                partner_id_map[sp["id"]] = new_pid

            # Create user in target DB
            u_insert_cols = [
                c for c in ("login", "password", "active", "signature", "notification_type", "share", "totp_secret")
                if c in common_u_cols
            ]
            u_vals = [su.get(c) for c in u_insert_cols]
            if "partner_id" in common_u_cols:
                u_insert_cols.append("partner_id")
                u_vals.append(new_pid)
            if "company_id" in common_u_cols:
                u_insert_cols.append("company_id")
                u_vals.append(target_company)
            cur2.execute(
                sql.SQL("INSERT INTO res_users ({}) VALUES ({}) RETURNING id").format(
                    sql.SQL(", ").join(sql.Identifier(c) for c in u_insert_cols),
                    sql.SQL(", ").join(sql.Placeholder() for _ in u_insert_cols),
                ),
                u_vals,
            )
            new_uid = cur2.fetchone()[0]
            user_id_map[su["id"]] = new_uid
            # Ensure res_company_users_rel includes target company
            cur2.execute(
                "INSERT INTO res_company_users_rel (cid, user_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (target_company, new_uid),
            )

    # Sync res_groups_users_rel from db1 -> target (mapped by XML ID)
    groups_synced = 0
    if not dry_run:
        cur1.execute("SELECT gid, uid FROM res_groups_users_rel")
        src_gu = cur1.fetchall()
        # Keep only mapped groups for db1 users so db1 permissions win cleanly
        mapped_uids = sorted(set(user_id_map.values()))
        mapped_gids = sorted(set(group_map.values()))
        if mapped_uids and mapped_gids:
            cur2.execute(
                "DELETE FROM res_groups_users_rel WHERE uid = ANY(%s) AND gid = ANY(%s)",
                (mapped_uids, mapped_gids),
            )
        for s_gid, s_uid in src_gu:
            t_gid = group_map.get(s_gid)
            t_uid = user_id_map.get(s_uid)
            if t_gid and t_uid:
                cur2.execute(
                    "INSERT INTO res_groups_users_rel (gid, uid) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (t_gid, t_uid),
                )
                groups_synced += 1

        if deactivate_db2_only and db2_only_users:
            keep_system = {1, 2}
            deact_ids = [u["id"] for u in db2_only_users if u["id"] not in keep_system and u["active"]]
            if deact_ids:
                cur2.execute("UPDATE res_users SET active = false WHERE id = ANY(%s)", (deact_ids,))

    cur1_dict.close()
    cur2_dict.close()

    return {
        "user_id_map": user_id_map,
        "partner_id_map": partner_id_map,
        "updated": updated_count,
        "inserted": inserted_count,
        "groups_synced": groups_synced,
        "db2_only": len(db2_only_users),
        "company_map": company_map,
        "default_company_id": default_company_id,
    }


def merge_channel_sale_orders(cur1, cur2, user_info, dry_run=False):
    """Copy missing Shopee/TikTok sale_order + sale_order_line rows from db1 into target DB."""
    so_cols1 = set(get_table_columns(cur1, "sale_order"))
    so_cols2 = set(get_table_columns(cur2, "sale_order"))
    common_so = [c for c in get_table_columns(cur1, "sale_order") if c in so_cols2 and c != "id"]

    sol_cols1 = set(get_table_columns(cur1, "sale_order_line"))
    sol_cols2 = set(get_table_columns(cur2, "sale_order_line"))
    common_sol = [c for c in get_table_columns(cur1, "sale_order_line") if c in sol_cols2 and c != "id"]

    if "order_type" not in so_cols1:
        print("[orders] WARNING: db1 has no sale_order.order_type column — skipping order merge.")
        return {}, {"inserted": 0, "matched": 0, "lines_inserted": 0}

    prod_map, _ = build_product_code_map(cur1, cur2, "product_product")
    uom_map, _ = build_name_id_map(cur1, cur2, "uom_uom")
    curr_map, _ = build_name_id_map(cur1, cur2, "res_currency", key_expr="LOWER(TRIM(name))")
    wh_map, _ = build_name_id_map(cur1, cur2, "stock_warehouse", key_expr="LOWER(TRIM(name))")
    team_map, _ = build_name_id_map(cur1, cur2, "crm_team")
    pricelist_map, _ = build_name_id_map(cur1, cur2, "product_pricelist")
    company_map = user_info["company_map"]
    default_company = user_info["default_company_id"]
    uid_map = user_info["user_id_map"]
    partner_map = user_info["partner_id_map"]

    # Index existing target orders by shopee_id, tiktok_id, name
    cur2.execute(
        f"""
        SELECT id, name,
               {"NULLIF(TRIM(shopee_id::text), '')" if "shopee_id" in so_cols2 else "NULL"} AS shopee_id,
               {"NULLIF(TRIM(tiktok_id::text), '')" if "tiktok_id" in so_cols2 else "NULL"} AS tiktok_id
        FROM sale_order
        """
    )
    dst_by_shopee = {}
    dst_by_tiktok = {}
    dst_by_name = {}
    for did, dname, sp_id, tt_id in cur2.fetchall():
        if dname:
            dst_by_name[dname.strip()] = did
        if sp_id:
            dst_by_shopee[sp_id] = did
        if tt_id:
            dst_by_tiktok[tt_id] = did

    cur1_dict = cur1.connection.cursor(cursor_factory=RealDictCursor)
    cur1_dict.execute(
        "SELECT * FROM sale_order WHERE order_type IN ('shopee', 'tiktok') ORDER BY id"
    )
    src_orders = cur1_dict.fetchall()

    # Load source partners referenced by those orders
    src_pids = sorted({o["partner_id"] for o in src_orders if o.get("partner_id")})
    src_partners = {}
    if src_pids:
        cur1_dict.execute("SELECT * FROM res_partner WHERE id = ANY(%s)", (src_pids,))
        src_partners = {r["id"]: r for r in cur1_dict.fetchall()}

    # Index target partners by normalized name
    cur2.execute("SELECT id, LOWER(TRIM(name)) FROM res_partner WHERE name IS NOT NULL")
    dst_partner_by_name = {}
    for did, dn in cur2.fetchall():
        if dn:
            dst_partner_by_name.setdefault(dn, did)

    p_cols_common = [
        c for c in get_table_columns(cur1, "res_partner")
        if c in set(get_table_columns(cur2, "res_partner"))
        and c in ("name", "email", "phone", "mobile", "street", "street2", "city", "zip", "active", "type", "is_company", "ecommerce_channel", "lang", "tz")
    ]

    def ensure_partner(old_pid):
        if not old_pid:
            return None
        if old_pid in partner_map:
            return partner_map[old_pid]
        sp = src_partners.get(old_pid)
        if not sp:
            return None
        nk = (sp.get("name") or "").strip().lower()
        if nk and nk in dst_partner_by_name:
            partner_map[old_pid] = dst_partner_by_name[nk]
            return dst_partner_by_name[nk]
        if dry_run:
            return -old_pid
        vals = [sp.get(c) for c in p_cols_common]
        cur2.execute(
            sql.SQL("INSERT INTO res_partner ({}) VALUES ({}) RETURNING id").format(
                sql.SQL(", ").join(sql.Identifier(c) for c in p_cols_common),
                sql.SQL(", ").join(sql.Placeholder() for _ in p_cols_common),
            ),
            vals,
        )
        npid = cur2.fetchone()[0]
        partner_map[old_pid] = npid
        if nk:
            dst_partner_by_name[nk] = npid
        return npid

    order_id_map = {}
    matched = 0
    inserted = 0
    lines_inserted = 0
    missing_order_lines_map = {}

    cur1_dict.execute(
        """
        SELECT sol.* FROM sale_order_line sol
        JOIN sale_order so ON so.id = sol.order_id
        WHERE so.order_type IN ('shopee', 'tiktok')
        ORDER BY sol.order_id, sol.sequence, sol.id
        """
    )
    for ln in cur1_dict.fetchall():
        missing_order_lines_map.setdefault(ln["order_id"], []).append(ln)

    channel_cols_update = [
        c for c in common_so
        if c == "order_type" or c.startswith("shopee_") or c.startswith("tiktok_")
    ]

    for so in src_orders:
        sp_id = str(so.get("shopee_id")).strip() if so.get("shopee_id") is not None else ""
        tt_id = str(so.get("tiktok_id")).strip() if so.get("tiktok_id") is not None else ""
        sname = (so.get("name") or "").strip()

        target_oid = (
            (sp_id and dst_by_shopee.get(sp_id))
            or (tt_id and dst_by_tiktok.get(tt_id))
            or (sname and dst_by_name.get(sname))
            or None
        )
        if target_oid:
            order_id_map[so["id"]] = target_oid
            matched += 1
            if not dry_run and channel_cols_update:
                set_clause = sql.SQL(", ").join(
                    sql.SQL("{} = COALESCE({}, %s)").format(sql.Identifier(c), sql.Identifier(c))
                    for c in channel_cols_update
                )
                cur2.execute(
                    sql.SQL("UPDATE sale_order SET {} WHERE id = %s").format(set_clause),
                    [so.get(c) for c in channel_cols_update] + [target_oid],
                )
            continue

        inserted += 1
        if dry_run:
            order_id_map[so["id"]] = -so["id"]
            lines_inserted += len(missing_order_lines_map.get(so["id"], []))
            continue

        partner_id = ensure_partner(so.get("partner_id"))
        if not partner_id:
            continue
        p_inv = ensure_partner(so.get("partner_invoice_id")) or partner_id
        p_ship = ensure_partner(so.get("partner_shipping_id")) or partner_id

        # Skip optional FKs we cannot safely resolve
        insert_cols = []
        insert_vals = []
        for c in common_so:
            v = so.get(c)
            if c == "partner_id":
                v = partner_id
            elif c == "partner_invoice_id":
                v = p_inv
            elif c == "partner_shipping_id":
                v = p_ship
            elif c in ("create_uid", "write_uid", "user_id", "pack_confirmed_by_id"):
                v = uid_map.get(v, 1) if v else None
            elif c == "company_id":
                v = company_map.get(v, default_company)
            elif c == "currency_id":
                v = curr_map.get(v, v)
            elif c == "warehouse_id":
                v = wh_map.get(v)
            elif c == "team_id":
                v = team_map.get(v)
            elif c == "pricelist_id":
                v = pricelist_map.get(v)
            elif c in ("pack_pickup_id", "fiscal_position_id", "payment_term_id", "analytic_account_id", "campaign_id", "medium_id", "source_id", "opportunity_id", "incoterm"):
                v = None
            insert_cols.append(c)
            insert_vals.append(v)

        cur2.execute(
            sql.SQL("INSERT INTO sale_order ({}) VALUES ({}) RETURNING id").format(
                sql.SQL(", ").join(sql.Identifier(c) for c in insert_cols),
                sql.SQL(", ").join(sql.Placeholder() for _ in insert_cols),
            ),
            insert_vals,
        )
        new_oid = cur2.fetchone()[0]
        order_id_map[so["id"]] = new_oid
        if sp_id:
            dst_by_shopee[sp_id] = new_oid
        if tt_id:
            dst_by_tiktok[tt_id] = new_oid
        if sname:
            dst_by_name[sname] = new_oid

        # Insert lines
        for ln in missing_order_lines_map.get(so["id"], []):
            l_cols = []
            l_vals = []
            for c in common_sol:
                v = ln.get(c)
                if c == "order_id":
                    v = new_oid
                elif c == "product_id":
                    v = prod_map.get(v) if v else None
                elif c == "product_uom":
                    v = uom_map.get(v) if v else None
                elif c == "order_partner_id":
                    v = partner_id
                elif c == "salesman_id":
                    v = uid_map.get(v, 1) if v else None
                elif c in ("create_uid", "write_uid"):
                    v = uid_map.get(v, 1) if v else None
                elif c == "company_id":
                    v = company_map.get(v, default_company)
                elif c == "currency_id":
                    v = curr_map.get(v, v)
                elif c in ("linked_line_id", "combo_item_id", "product_packaging_id", "route_id"):
                    v = None
                l_cols.append(c)
                l_vals.append(v)
            cur2.execute(
                sql.SQL("INSERT INTO sale_order_line ({}) VALUES ({})").format(
                    sql.SQL(", ").join(sql.Identifier(c) for c in l_cols),
                    sql.SQL(", ").join(sql.Placeholder() for _ in l_cols),
                ),
                l_vals,
            )
            lines_inserted += 1

    cur1_dict.close()
    return order_id_map, {"inserted": inserted, "matched": matched, "lines_inserted": lines_inserted}


def merge_channel_tables(cur1, cur2, tables, user_info, order_id_map, max_api_log_days=7, dry_run=False):
    uid_map = user_info["user_id_map"]
    company_map = user_info["company_map"]
    default_company = user_info["default_company_id"]
    partner_map = user_info["partner_id_map"]

    prod_map, unm_prod = build_product_code_map(cur1, cur2, "product_product")
    tmpl_map, unm_tmpl = build_product_code_map(cur1, cur2, "product_template")
    wh_map, _ = build_name_id_map(cur1, cur2, "stock_warehouse")
    loc_map, _ = build_name_id_map(cur1, cur2, "stock_location", key_expr="LOWER(TRIM(complete_name))")
    team_map, _ = build_name_id_map(cur1, cur2, "crm_team")
    carrier_map, _ = build_name_id_map(cur1, cur2, "delivery_carrier")
    pterm_map, _ = build_name_id_map(cur1, cur2, "account_payment_term")

    cutoff_dt = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=max_api_log_days) if max_api_log_days > 0 else None

    stats = []
    if not dry_run:
        # Disable FK checks during bulk replace of interdependent channel tables
        cur2.execute("SET LOCAL session_replication_role = 'replica'")

    for tbl in tables:
        cols1 = get_table_columns(cur1, tbl)
        cols2 = set(get_table_columns(cur2, tbl))
        common_cols = [c for c in cols1 if c in cols2]
        if not common_cols:
            continue

        where_sql = ""
        params = ()
        if tbl == "tiktok_api_request" and cutoff_dt and "create_date" in cols1:
            where_sql = " WHERE create_date >= %s"
            params = (cutoff_dt,)

        cur1.execute(f"SELECT COUNT(*) FROM {tbl}{where_sql}", params)
        cnt = cur1.fetchone()[0]
        stats.append((tbl, cnt))
        if dry_run:
            continue

        cur2.execute(sql.SQL("TRUNCATE TABLE {} CASCADE").format(sql.Identifier(tbl)))
        if cnt == 0:
            sync_sequence(cur2, tbl)
            continue

        cur1_dict = cur1.connection.cursor(cursor_factory=RealDictCursor)
        cur1_dict.execute(f"SELECT * FROM {tbl}{where_sql}", params)
        rows = cur1_dict.fetchall()
        cur1_dict.close()

        insert_sql = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            sql.Identifier(tbl),
            sql.SQL(", ").join(sql.Identifier(c) for c in common_cols),
            sql.SQL(", ").join(sql.Placeholder() for _ in common_cols),
        )
        batch = []
        for r in rows:
            vals = []
            for c in common_cols:
                v = r[c]
                if v is not None and c in EXTERNAL_FK_RULES:
                    rule = EXTERNAL_FK_RULES[c]
                    if rule == "user":
                        v = uid_map.get(v, 1)
                    elif rule == "company":
                        v = company_map.get(v, default_company)
                    elif rule == "product_product":
                        v = prod_map.get(v)
                    elif rule == "product_template":
                        v = tmpl_map.get(v)
                    elif rule == "sale_order":
                        v = order_id_map.get(v)
                    elif rule == "partner":
                        v = partner_map.get(v)
                    elif rule == "warehouse":
                        v = wh_map.get(v)
                    elif rule == "location":
                        v = loc_map.get(v)
                    elif rule == "team":
                        v = team_map.get(v)
                    elif rule == "carrier":
                        v = carrier_map.get(v)
                    elif rule == "payment_term":
                        v = pterm_map.get(v)
                vals.append(v)
            batch.append(vals)

        cur2.executemany(insert_sql, batch)
        sync_sequence(cur2, tbl)

    if not dry_run:
        cur2.execute("SET LOCAL session_replication_role = 'origin'")

    return stats, {"unmapped_products": unm_prod, "unmapped_templates": unm_tmpl}


def merge_config_params(cur1, cur2, dry_run=False):
    cur1.execute(
        "SELECT key, value FROM ir_config_parameter WHERE key ILIKE ANY(%s)",
        (list(PRESERVED_PARAM_PATTERNS),),
    )
    rows = cur1.fetchall()
    if not dry_run:
        for k, v in rows:
            cur2.execute(
                """
                INSERT INTO ir_config_parameter (key, value, create_uid, create_date, write_uid, write_date)
                VALUES (%s, %s, 1, NOW(), 1, NOW())
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, write_date = NOW()
                """,
                (k, v),
            )
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description="Merge fresh db2 while keeping Users, Shopee, and TikTok data from db1.")
    parser.add_argument("--db1", required=True, help="Existing DB (source of Users, Shopee, TikTok)")
    parser.add_argument("--db2", help="Fresh DB (base business data). Required unless --dump is given.")
    parser.add_argument("--dump", help="Optional .dump file to restore as db2 first")
    parser.add_argument("--out-db", help="Output DB name (default: <db2>_merged). Keeps db1 & db2 untouched!")
    parser.add_argument("--in-place", action="store_true", help="Write directly into --db2 instead of cloning to --out-db")
    parser.add_argument("--force", action="store_true", help="Allow dropping existing --out-db / --db2")
    parser.add_argument("--host", default=os.environ.get("PGHOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PGPORT", "5432")))
    parser.add_argument("--user", default=os.environ.get("PGUSER", "odoo"))
    parser.add_argument("--password", default=os.environ.get("PGPASSWORD", "odoo"))
    parser.add_argument("--skip-orders", action="store_true", help="Do not copy Shopee/TikTok sale_order rows (keep shops, tokens, mappings, queues, users)")
    parser.add_argument("--max-api-log-days", type=int, default=7, help="Keep only recent N days of tiktok_api_request logs (0 = keep all, default: 7)")
    parser.add_argument("--deactivate-db2-only-users", action="store_true", help="Deactivate users present only in db2 and not in db1")
    parser.add_argument("--dry-run", action="store_true", help="Preview counts & warnings without modifying any database")
    args = parser.parse_args()

    if not args.db2 and not args.dump:
        parser.error("Provide either --db2 or --dump.")

    if args.dry_run:
        if not args.db2:
            parser.error("--dry-run requires --db2 (an existing database).")
        target_db = args.db2
    elif args.dump:
        target_db = args.out_db or args.db2 or f"{args.db1}_merged"
        restore_dump_into_db(args, args.dump, target_db)
    elif args.in_place:
        if not args.force:
            parser.error("--in-place requires --force (please back up db2 first!).")
        target_db = args.db2
    else:
        target_db = args.out_db or f"{args.db2}_merged"
        clone_database(args, args.db2, target_db)

    print(f"[merge] Source (db1): {args.db1}  |  Target: {target_db}  |  dry_run={args.dry_run}")
    conn1 = connect_db(args.db1, args.host, args.port, args.user, args.password)
    conn2 = connect_db(target_db, args.host, args.port, args.user, args.password)

    try:
        cur1 = conn1.cursor()
        cur2 = conn2.cursor()

        tables, missing_in_db2 = discover_channel_tables(cur1, cur2)
        print(f"[tables] Common Shopee/TikTok tables: {len(tables)}")
        if missing_in_db2:
            print(f"[tables] WARNING — present in db1 but missing in db2 (install/upgrade modules first!): {missing_in_db2}")

        # 1. Users
        user_info = merge_users(cur1, cur2, dry_run=args.dry_run, deactivate_db2_only=args.deactivate_db2_only_users)
        print(
            f"[users] matched/updated: {user_info['updated']}, inserted from db1: {user_info['inserted']}, "
            f"groups synced: {user_info['groups_synced']}, db2-only users: {user_info['db2_only']}"
        )

        # 2. Orders
        if args.skip_orders:
            order_id_map = {}
            print("[orders] Skipped (--skip-orders)")
        else:
            order_id_map, o_stats = merge_channel_sale_orders(cur1, cur2, user_info, dry_run=args.dry_run)
            print(
                f"[orders] Shopee/TikTok matched in db2: {o_stats['matched']}, "
                f"inserted from db1: {o_stats['inserted']} ({o_stats['lines_inserted']} lines)"
            )

        # 3. Channel tables
        t_stats, fk_warn = merge_channel_tables(
            cur1, cur2, tables, user_info, order_id_map,
            max_api_log_days=args.max_api_log_days,
            dry_run=args.dry_run,
        )
        print(f"[channel tables] Copied {len(t_stats)} tables (product unmatched: {fk_warn['unmapped_products']}, tmpl unmatched: {fk_warn['unmapped_templates']}):")
        for tbl, cnt in t_stats:
            if cnt > 0:
                print(f"  - {tbl}: {cnt} rows")

        # 4. Config parameters
        p_cnt = merge_config_params(cur1, cur2, dry_run=args.dry_run)
        print(f"[config params] Preserved Shopee/TikTok ir_config_parameter rows: {p_cnt}")

        if args.dry_run:
            conn2.rollback()
            print("[done] DRY RUN complete — ZERO changes written.")
        else:
            # Final sequence sync on core touched tables
            for core_tbl in ("res_users", "res_partner", "sale_order", "sale_order_line"):
                sync_sequence(cur2, core_tbl)
            conn2.commit()
            print(f"[done] Merge committed successfully to '{target_db}'!")
            print(
                f"[next] Upgrade custom modules on '{target_db}' (or let Docker entrypoint handle it), "
                f"and copy filestore from db2 if restoring from a separate dump."
            )
    except Exception:
        conn2.rollback()
        raise
    finally:
        conn1.close()
        conn2.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
