#!/usr/bin/env python3
"""Automated Odoo 18 EE -> CE database restore, clean, and custom module setup script.

Usage examples:
  ./odoo-venv/bin/python3 scripts/migrate_ee_to_ce.py --folder /home/ngminhat/odoo/taycat --db taycat_ce --force
  ./odoo-venv/bin/python3 scripts/migrate_ee_to_ce.py \
      --dump /path/to/backup.dump --filestore /path/to/filestore_dir --db my_ce_db --force
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import psycopg2

ODOO_ROOT = "/home/ngminhat/odoo"
CUSTOM_ADDONS = os.path.join(ODOO_ROOT, "custom_addons")
ODOO_BIN = os.path.join(ODOO_ROOT, "odoo-bin")
PYTHON_BIN = sys.executable
FILESTORE_BASE = os.path.expanduser("~/.local/share/Odoo/filestore")

LOG_ACCESS_COLUMNS = {"id", "create_uid", "create_date", "write_uid", "write_date"}
EE_VIEW_TYPES = {"gantt", "map", "cohort", "grid"}

# Preserved PostgreSQL tables whose business records are reused by ngminhat_taycat_tiktok / ngminhat_taycat_shopee
PRESERVED_EXTRA_TABLES = {
    # TikTok tables & relations
    "tiktok_service",
    "tiktok_shop",
    "tiktok_delivery_carrier",
    "tiktok_delivery_service",
    "tiktok_payment_method",
    "tiktok_stock_warehouse",
    "stock_warehouse_tiktok_stock_warehouse_rel",
    "tiktok_product_category",
    "tiktok_product_brand",
    "tiktok_product_template",
    "tiktok_product_product",
    "tiktok_api_request",
    "tiktok_queue_order",
    "tiktok_webhook",
    "tiktok_import_export_operation",
    # Shopee / Ecommerce tables & relations
    "ecommerce_shop",
    "shopee_shop",
    "shopee_product_category",
    "ecommerce_product",
    "shopee_queue_order",
    "log_history_shopee",
    "ecommerce_webhook",
    "ecommerce_transaction_log",
    "wizard_sync_ecommerce_shopee",
    "shopee_shop_wizard_sync_ecommerce_shopee_rel",
    # Knowledge tables & relations
    "knowledge_article",
    "knowledge_article_favorite",
    "knowledge_article_member",
    "knowledge_article_stage",
    "knowledge_article_template_category",
    "knowledge_article_thread",
    "knowledge_cover",
    "knowledge_invite",
    "knowledge_invite_res_partner_rel",
}

# Preserved columns on CE tables (e.g. sale_order) reused by ngminhat_taycat_tiktok / ngminhat_taycat_shopee
PRESERVED_EXTRA_COLUMNS = {
    "sale_order": lambda col: (
        col in ("order_type", "order_number", "ecommerce_shipping_carrier", "check_message_tiktok", "error_message_tiktok", "error_has_product_not_link_msg", "check_has_product_not_link")
        or col.startswith("tiktok_")
        or col.startswith("shopee_")
    ),
}


def get_available_ce_addons():
    avail = set()
    for base in (os.path.join(ODOO_ROOT, "addons"), os.path.join(ODOO_ROOT, "odoo", "addons")):
        if os.path.isdir(base):
            for d in os.listdir(base):
                if os.path.isdir(os.path.join(base, d)) and os.path.isfile(os.path.join(base, d, "__manifest__.py")):
                    avail.add(d)
    return avail


def get_custom_addons():
    custom = set()
    if os.path.isdir(CUSTOM_ADDONS):
        for d in os.listdir(CUSTOM_ADDONS):
            if os.path.isdir(os.path.join(CUSTOM_ADDONS, d)) and os.path.isfile(os.path.join(CUSTOM_ADDONS, d, "__manifest__.py")):
                custom.add(d)
    return custom


def resolve_backup_inputs(args):
    dump_path = args.dump
    filestore_path = args.filestore
    if args.folder:
        folder = os.path.abspath(args.folder)
        if not os.path.isdir(folder):
            raise FileNotFoundError(f"Backup folder not found: {folder}")
        if not dump_path:
            dumps = [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".dump")]
            if len(dumps) != 1:
                raise RuntimeError(f"Expected exactly 1 .dump file in {folder}, found: {dumps}")
            dump_path = dumps[0]
        if not filestore_path:
            dirs = [os.path.join(folder, d) for d in os.listdir(folder) if os.path.isdir(os.path.join(folder, d))]
            if len(dirs) != 1:
                raise RuntimeError(f"Expected exactly 1 filestore directory in {folder}, found: {dirs}")
            filestore_path = dirs[0]
    if not dump_path or not os.path.isfile(dump_path):
        raise FileNotFoundError(f"Dump file not found: {dump_path}")
    if not filestore_path or not os.path.isdir(filestore_path):
        raise FileNotFoundError(f"Filestore directory not found: {filestore_path}")
    return os.path.abspath(dump_path), os.path.abspath(filestore_path)


def recreate_db_and_restore(dump_path, filestore_path, db_name, db_owner, force=False):
    conn = psycopg2.connect(dbname="postgres")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
    exists = cur.fetchone() is not None
    if exists:
        if not force:
            cur.close()
            conn.close()
            raise RuntimeError(f"Database '{db_name}' already exists. Pass --force to overwrite.")
        print(f"[1/5] Dropping existing database '{db_name}'...")
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
            (db_name,),
        )
        cur.execute(f'DROP DATABASE "{db_name}"')
    cur.close()
    conn.close()

    print(f"[1/5] Creating database '{db_name}' (owner={db_owner})...")
    subprocess.run(
        ["createdb", "-O", db_owner, "-E", "UTF8", "-l", "C.UTF-8", "-T", "template0", db_name],
        check=True,
    )

    print(f"[2/5] Restoring dump {os.path.basename(dump_path)} into '{db_name}'...")
    subprocess.run(
        ["pg_restore", "-d", db_name, "--no-owner", "--no-privileges", "-j", "4", dump_path],
        check=True,
    )

    os.makedirs(FILESTORE_BASE, exist_ok=True)
    target_fs = os.path.join(FILESTORE_BASE, db_name)
    if os.path.exists(target_fs):
        if not force:
            raise RuntimeError(f"Filestore '{target_fs}' already exists. Pass --force to overwrite.")
        shutil.rmtree(target_fs)
    print(f"[2/5] Copying filestore to {target_fs}...")
    shutil.copytree(filestore_path, target_fs)


def sanitize_studio_views(cur):
    cur.execute("SELECT arch_db FROM ir_ui_view WHERE id = 3202")
    row = cur.fetchone()
    if row and row[0]:
        new_dict = {}
        for lang, xml_str in row[0].items():
            root = ET.fromstring(xml_str)
            for xp in list(root.findall("xpath")):
                if xp.get("expr") == "//list[1]":
                    root.remove(xp)
            new_dict[lang] = ET.tostring(root, encoding="unicode")
        cur.execute("UPDATE ir_ui_view SET arch_db = %s WHERE id = 3202", (json.dumps(new_dict),))

    cur.execute("SELECT arch_db FROM ir_ui_view WHERE id = 3219")
    row = cur.fetchone()
    if row and row[0]:
        arch_dict = row[0]
        for lang in arch_dict:
            arch_dict[lang] = arch_dict[lang].replace("//field[@name='product_type']", "//field[@name='type']")
        cur.execute("UPDATE ir_ui_view SET arch_db = %s WHERE id = 3219", (json.dumps(arch_dict),))

    cur.execute("SELECT arch_db FROM ir_ui_view WHERE id = 3747")
    row = cur.fetchone()
    if row and row[0]:
        arch_dict = row[0]
        for lang in arch_dict:
            arch_dict[lang] = arch_dict[lang].replace("//field[@name='payment_due_date']", "//field[@name='payment_term_id']")
        cur.execute("UPDATE ir_ui_view SET arch_db = %s WHERE id = 3747", (json.dumps(arch_dict),))


def clean_ee_to_ce(db_name, avail):
    print(f"[3/5] Cleaning Enterprise & missing-module metadata on '{db_name}'...")
    conn = psycopg2.connect(dbname=db_name)
    conn.autocommit = False
    cur = conn.cursor()

    cur.execute("SELECT name FROM ir_module_module WHERE state != 'uninstalled'")
    mod_names = {r[0] for r in cur.fetchall()}
    cur.execute("SELECT DISTINCT module FROM ir_model_data WHERE module NOT LIKE '\\_\\_%' AND module != 'TC'")
    imd_mods = {r[0] for r in cur.fetchall()}
    missing_modules = sorted((mod_names | imd_mods) - avail)

    # Preserve valid Studio customizations
    sanitize_studio_views(cur)
    cur.execute(
        """
        SELECT id, action FROM ir_ui_menu
        WHERE id IN (SELECT res_id FROM ir_model_data WHERE module='studio_customization' AND model='ir.ui.menu')
        """
    )
    bad_studio_menus = [
        mid for mid, act in cur.fetchall()
        if act in ("ir.actions.act_window,1159", "ir.actions.act_window,1160", "ir.actions.act_window,1161")
    ]
    if bad_studio_menus:
        cur.execute("DELETE FROM ir_ui_menu WHERE id = ANY(%s)", (bad_studio_menus,))
        cur.execute(
            "DELETE FROM ir_model_data WHERE module='studio_customization' AND model='ir.ui.menu' AND res_id = ANY(%s)",
            (bad_studio_menus,),
        )
    cur.execute("DELETE FROM ir_ui_view WHERE id IN (3609, 3743)")
    cur.execute("DELETE FROM ir_model_data WHERE module='studio_customization' AND model='ir.ui.view' AND res_id IN (3609, 3743)")
    cur.execute("DELETE FROM ir_act_window WHERE id IN (1159, 1160, 1161)")
    cur.execute("DELETE FROM ir_model_data WHERE module='studio_customization' AND model='ir.actions.act_window' AND res_id IN (1159, 1160, 1161)")
    cur.execute(
        """
        UPDATE ir_model_data SET module = '__custom__'
        WHERE module = 'studio_customization'
          AND model IN ('ir.model.fields', 'ir.model.fields.selection', 'ir.default', 'ir.ui.view', 'ir.actions.act_window', 'ir.ui.menu')
        """
    )

    cur.execute(
        """
        SELECT m.id, m.model FROM ir_model m
        JOIN ir_model_data d ON d.model='ir.model' AND d.res_id=m.id
        WHERE d.module = ANY(%s)
          AND m.id NOT IN (SELECT res_id FROM ir_model_data WHERE model='ir.model' AND module != ALL(%s))
        """,
        (missing_modules, missing_modules),
    )
    missing_models = cur.fetchall()
    missing_model_ids = [r[0] for r in missing_models]
    missing_model_names = [r[1] for r in missing_models]

    def exclusive_ids(model_name):
        cur.execute(
            """
            SELECT DISTINCT d.res_id FROM ir_model_data d
            WHERE d.model = %s AND d.module = ANY(%s)
              AND d.res_id NOT IN (
                  SELECT res_id FROM ir_model_data WHERE model = %s AND module != ALL(%s)
              )
            """,
            (model_name, missing_modules, model_name, missing_modules),
        )
        return [r[0] for r in cur.fetchall()]

    # Crons & server actions
    cron_ids = set(exclusive_ids("ir.cron"))
    server_ids = set(exclusive_ids("ir.actions.server"))
    if missing_model_ids:
        cur.execute(
            "SELECT id FROM ir_act_server WHERE model_id = ANY(%s) OR crud_model_id = ANY(%s)",
            (missing_model_ids, missing_model_ids),
        )
        server_ids.update(r[0] for r in cur.fetchall())
    if server_ids:
        cur.execute("SELECT id FROM ir_cron WHERE ir_actions_server_id = ANY(%s)", (list(server_ids),))
        cron_ids.update(r[0] for r in cur.fetchall())
    if cron_ids:
        cur.execute("DELETE FROM ir_cron WHERE id = ANY(%s)", (list(cron_ids),))

    # Views
    view_ids = set(exclusive_ids("ir.ui.view"))
    cur.execute("SELECT id FROM ir_ui_view WHERE type = ANY(%s)", (list(EE_VIEW_TYPES),))
    view_ids.update(r[0] for r in cur.fetchall())
    if missing_model_names:
        cur.execute("SELECT id FROM ir_ui_view WHERE model = ANY(%s)", (missing_model_names,))
        view_ids.update(r[0] for r in cur.fetchall())
    key_patterns = [f"{m}.%" for m in missing_modules if m != "studio_customization"]
    if key_patterns:
        cur.execute("SELECT id FROM ir_ui_view WHERE key LIKE ANY(%s)", (key_patterns,))
        view_ids.update(r[0] for r in cur.fetchall())
    if view_ids:
        cur.execute(
            """
            WITH RECURSIVE child_views AS (
                SELECT id FROM ir_ui_view WHERE id = ANY(%s)
                UNION
                SELECT v.id FROM ir_ui_view v JOIN child_views cv ON v.inherit_id = cv.id
            ) SELECT id FROM child_views
            """,
            (list(view_ids),),
        )
        all_view_ids = [r[0] for r in cur.fetchall()]
        cur.execute("DELETE FROM ir_act_window_view WHERE view_id = ANY(%s)", (all_view_ids,))
        cur.execute("UPDATE ir_act_window SET view_id = NULL WHERE view_id = ANY(%s)", (all_view_ids,))
        cur.execute("UPDATE ir_act_window SET search_view_id = NULL WHERE search_view_id = ANY(%s)", (all_view_ids,))
        cur.execute("UPDATE ir_ui_view SET mode = 'primary', inherit_id = NULL WHERE id = ANY(%s)", (all_view_ids,))
        cur.execute("DELETE FROM ir_ui_view WHERE id = ANY(%s)", (all_view_ids,))

    # Actions
    act_window_ids = set(exclusive_ids("ir.actions.act_window"))
    if missing_model_names:
        cur.execute("SELECT id FROM ir_act_window WHERE res_model = ANY(%s)", (missing_model_names,))
        act_window_ids.update(r[0] for r in cur.fetchall())
    awv_ids = set(exclusive_ids("ir.actions.act_window.view"))
    cur.execute("SELECT id FROM ir_act_window_view WHERE view_mode = ANY(%s)", (list(EE_VIEW_TYPES),))
    awv_ids.update(r[0] for r in cur.fetchall())
    if act_window_ids:
        cur.execute("SELECT id FROM ir_act_window_view WHERE act_window_id = ANY(%s)", (list(act_window_ids),))
        awv_ids.update(r[0] for r in cur.fetchall())
    if awv_ids:
        cur.execute("DELETE FROM ir_act_window_view WHERE id = ANY(%s)", (list(awv_ids),))
    if act_window_ids:
        cur.execute("DELETE FROM ir_act_window WHERE id = ANY(%s)", (list(act_window_ids),))

    cur.execute("SELECT id, view_mode FROM ir_act_window WHERE view_mode ~ '(gantt|map|cohort|grid)'")
    for aw_id, vm in cur.fetchall():
        modes = [m.strip() for m in vm.split(",") if m.strip() and m.strip() not in EE_VIEW_TYPES]
        cur.execute("UPDATE ir_act_window SET view_mode = %s WHERE id = %s", (",".join(modes) if modes else "list,form", aw_id))

    if server_ids:
        cur.execute("DELETE FROM ir_act_server WHERE id = ANY(%s)", (list(server_ids),))
    for mname, tbl in (("ir.actions.client", "ir_act_client"), ("ir.actions.act_url", "ir_act_url")):
        ids = exclusive_ids(mname)
        if ids:
            cur.execute(f"DELETE FROM {tbl} WHERE id = ANY(%s)", (ids,))
    report_ids = set(exclusive_ids("ir.actions.report"))
    if missing_model_names:
        cur.execute("SELECT id FROM ir_act_report_xml WHERE model = ANY(%s)", (missing_model_names,))
        report_ids.update(r[0] for r in cur.fetchall())
    if report_ids:
        cur.execute("DELETE FROM ir_act_report_xml WHERE id = ANY(%s)", (list(report_ids),))

    # Menus
    menu_ids = set(exclusive_ids("ir.ui.menu"))
    if menu_ids:
        cur.execute(
            """
            WITH RECURSIVE child_menus AS (
                SELECT id FROM ir_ui_menu WHERE id = ANY(%s)
                UNION
                SELECT m.id FROM ir_ui_menu m JOIN child_menus cm ON m.parent_id = cm.id
            ) SELECT id FROM child_menus
            """,
            (list(menu_ids),),
        )
        all_menu_ids = [r[0] for r in cur.fetchall()]
        cur.execute("UPDATE ir_ui_menu SET parent_id = NULL WHERE id = ANY(%s)", (all_menu_ids,))
        cur.execute("DELETE FROM ir_ui_menu WHERE id = ANY(%s)", (all_menu_ids,))

    action_tables = {
        "ir.actions.act_window": "ir_act_window",
        "ir.actions.server": "ir_act_server",
        "ir.actions.client": "ir_act_client",
        "ir.actions.report": "ir_act_report_xml",
        "ir.actions.act_url": "ir_act_url",
    }
    cur.execute("SELECT id, action FROM ir_ui_menu WHERE action IS NOT NULL AND action != ''")
    dangling = []
    for mid, act in cur.fetchall():
        if "," in act:
            amodel, aid = act.split(",", 1)
            tbl = action_tables.get(amodel)
            if tbl and aid.isdigit():
                cur.execute(f"SELECT 1 FROM {tbl} WHERE id = %s", (int(aid),))
                if not cur.fetchone():
                    dangling.append(mid)
    if dangling:
        cur.execute("UPDATE ir_ui_menu SET action = NULL WHERE id = ANY(%s)", (dangling,))

    # Filters, rules, accesses, groups, attachments, config params, oauth, mail, dashboards, reports
    if missing_model_names:
        cur.execute("DELETE FROM ir_filters WHERE model_id = ANY(%s)", (missing_model_names,))

    rule_ids = set(exclusive_ids("ir.rule"))
    if missing_model_ids:
        cur.execute("SELECT id FROM ir_rule WHERE model_id = ANY(%s)", (missing_model_ids,))
        rule_ids.update(r[0] for r in cur.fetchall())
    if rule_ids:
        cur.execute("DELETE FROM ir_rule WHERE id = ANY(%s)", (list(rule_ids),))

    access_ids = set(exclusive_ids("ir.model.access"))
    if missing_model_ids:
        cur.execute("SELECT id FROM ir_model_access WHERE model_id = ANY(%s)", (missing_model_ids,))
        access_ids.update(r[0] for r in cur.fetchall())
    if access_ids:
        cur.execute("DELETE FROM ir_model_access WHERE id = ANY(%s)", (list(access_ids),))

    group_ids = exclusive_ids("res.groups")
    if group_ids:
        cur.execute("SELECT res_id FROM ir_model_data WHERE module='base' AND name='group_system'")
        sys_gid = cur.fetchone()
        if sys_gid:
            cur.execute(
                """
                UPDATE ir_model_access a SET group_id = %s
                WHERE a.group_id = ANY(%s)
                  AND EXISTS (SELECT 1 FROM ir_model_data d WHERE d.model='ir.model.access' AND d.res_id=a.id AND d.module != ALL(%s))
                """,
                (sys_gid[0], group_ids, missing_modules),
            )
        cur.execute("DELETE FROM ir_model_access WHERE group_id = ANY(%s)", (group_ids,))
        cur.execute("DELETE FROM res_groups WHERE id = ANY(%s)", (group_ids,))

    cur.execute("DELETE FROM ir_attachment WHERE url LIKE '/web/assets/%'")
    att_ids = exclusive_ids("ir.attachment")
    if att_ids:
        cur.execute(
            "DELETE FROM ir_attachment WHERE id = ANY(%s) AND (res_model IS DISTINCT FROM 'knowledge.cover')",
            (att_ids,),
        )
    # Normalize internal Knowledge image URLs so legacy embedded screenshots load locally
    cur.execute("SELECT to_regclass('public.knowledge_article')")
    if cur.fetchone()[0]:
        cur.execute(
            """
            UPDATE knowledge_article
               SET body = replace(
                   replace(body, 'https://taycat.bizapps.vn/web/image/', '/web/image/'),
                   'http://taycat.bizapps.vn/web/image/', '/web/image/'
               )
             WHERE body LIKE '%taycat.bizapps.vn/web/image/%'
            """
        )

    param_ids = exclusive_ids("ir.config_parameter")
    if param_ids:
        cur.execute("DELETE FROM ir_config_parameter WHERE id = ANY(%s)", (param_ids,))
    cur.execute(
        """
        DELETE FROM ir_config_parameter
        WHERE key LIKE 'saas_client.%' OR key LIKE 'biz_%'
           OR key LIKE 'account_online_synchronization.%'
           OR key LIKE 'stock_barcode.%' OR key LIKE 'iap_extract%'
           OR key LIKE 'mail_mobile.%'
        """
    )

    oauth_ids = exclusive_ids("auth.oauth.provider")
    if oauth_ids:
        cur.execute("DELETE FROM auth_oauth_provider WHERE id = ANY(%s)", (oauth_ids,))

    tmpl_ids = set(exclusive_ids("mail.template"))
    if missing_model_ids:
        cur.execute("SELECT id FROM mail_template WHERE model_id = ANY(%s)", (missing_model_ids,))
        tmpl_ids.update(r[0] for r in cur.fetchall())
    if tmpl_ids:
        cur.execute("DELETE FROM mail_template WHERE id = ANY(%s)", (list(tmpl_ids),))

    act_type_ids = exclusive_ids("mail.activity.type")
    if act_type_ids:
        cur.execute("SELECT DISTINCT activity_type_id FROM mail_activity WHERE activity_type_id = ANY(%s)", (act_type_ids,))
        used_types = {r[0] for r in cur.fetchall()}
        del_types = [i for i in act_type_ids if i not in used_types]
        if used_types:
            cur.execute("UPDATE mail_activity_type SET category = 'default', res_model = NULL WHERE id = ANY(%s)", (list(used_types),))
        if del_types:
            cur.execute("DELETE FROM mail_activity_type WHERE id = ANY(%s)", (del_types,))

    subtype_ids = set(exclusive_ids("mail.message.subtype"))
    if missing_model_names:
        cur.execute("SELECT id FROM mail_message_subtype WHERE res_model = ANY(%s)", (missing_model_names,))
        subtype_ids.update(r[0] for r in cur.fetchall())
    if subtype_ids:
        cur.execute("UPDATE mail_message SET subtype_id = NULL WHERE subtype_id = ANY(%s)", (list(subtype_ids),))
        cur.execute("DELETE FROM mail_followers_mail_message_subtype_rel WHERE mail_message_subtype_id = ANY(%s)", (list(subtype_ids),))
        cur.execute("DELETE FROM mail_message_subtype WHERE id = ANY(%s)", (list(subtype_ids),))

    for mname, tbl in (
        ("spreadsheet.dashboard", "spreadsheet_dashboard"),
        ("spreadsheet.dashboard.group", "spreadsheet_dashboard_group"),
        ("account.report.expression", "account_report_expression"),
        ("account.report.column", "account_report_column"),
        ("account.report.line", "account_report_line"),
        ("account.report", "account_report"),
        ("digest.tip", "digest_tip"),
        ("iap.service", "iap_service"),
        ("web_tour.tour", "web_tour_tour"),
        ("barcode.rule", "barcode_rule"),
        ("report.paperformat", "report_paperformat"),
    ):
        ids = exclusive_ids(mname)
        if ids:
            cur.execute(f"DELETE FROM {tbl} WHERE id = ANY(%s)", (ids,))

    # Constraints, inherits, selections, fields, relations
    constraint_ids = set(exclusive_ids("ir.model.constraint"))
    if missing_model_ids:
        cur.execute("SELECT id FROM ir_model_constraint WHERE model = ANY(%s)", (missing_model_ids,))
        constraint_ids.update(r[0] for r in cur.fetchall())
    if constraint_ids:
        cur.execute("DELETE FROM ir_model_constraint WHERE id = ANY(%s)", (list(constraint_ids),))

    inherit_ids = set(exclusive_ids("ir.model.inherit"))
    if missing_model_ids:
        cur.execute(
            "SELECT id FROM ir_model_inherit WHERE model_id = ANY(%s) OR parent_id = ANY(%s)",
            (missing_model_ids, missing_model_ids),
        )
        inherit_ids.update(r[0] for r in cur.fetchall())
    if inherit_ids:
        cur.execute("DELETE FROM ir_model_inherit WHERE id = ANY(%s)", (list(inherit_ids),))

    cur.execute(
        """
        SELECT f.id, m.model, f.name, f.ttype, f.store, f.relation_table
        FROM ir_model_fields f JOIN ir_model m ON m.id = f.model_id
        WHERE f.id IN (SELECT res_id FROM ir_model_data WHERE model = 'ir.model.fields' AND module = ANY(%s))
          AND f.id NOT IN (SELECT res_id FROM ir_model_data WHERE model = 'ir.model.fields' AND module != ALL(%s))
        """,
        (missing_modules, missing_modules),
    )
    missing_field_ids = []
    cols_to_drop = []
    m2m_tables_to_drop = set()
    for fid, model_name, fname, ttype, store, rel_tbl in cur.fetchall():
        if model_name not in missing_model_names and fname in LOG_ACCESS_COLUMNS:
            continue
        missing_field_ids.append(fid)
        tbl = model_name.replace(".", "_")
        keep_col_fn = PRESERVED_EXTRA_COLUMNS.get(tbl)
        if model_name not in missing_model_names and store and ttype not in ("one2many", "many2many"):
            if not (keep_col_fn and keep_col_fn(fname)):
                cols_to_drop.append((tbl, fname))
        if ttype == "many2many" and rel_tbl:
            m2m_tables_to_drop.add(rel_tbl)

    sel_ids = set(exclusive_ids("ir.model.fields.selection"))
    if missing_field_ids:
        cur.execute("SELECT id FROM ir_model_fields_selection WHERE field_id = ANY(%s)", (missing_field_ids,))
        sel_ids.update(r[0] for r in cur.fetchall())
    if sel_ids:
        cur.execute("DELETE FROM ir_model_fields_selection WHERE id = ANY(%s)", (list(sel_ids),))
    if missing_field_ids:
        cur.execute("DELETE FROM ir_default WHERE field_id = ANY(%s)", (missing_field_ids,))
        cur.execute("DELETE FROM ir_model_fields WHERE id = ANY(%s)", (missing_field_ids,))

    if m2m_tables_to_drop:
        cur.execute(
            "SELECT DISTINCT relation_table FROM ir_model_fields WHERE relation_table = ANY(%s)",
            (list(m2m_tables_to_drop),),
        )
        m2m_tables_to_drop -= {r[0] for r in cur.fetchall()}

    cur.execute(
        "DELETE FROM ir_model_relation WHERE module IN (SELECT id FROM ir_module_module WHERE name = ANY(%s)) RETURNING name",
        (missing_modules,),
    )
    rel_names = {r[0] for r in cur.fetchall()}

    def drop_relation(tbl):
        cur.execute(
            """
            SELECT c.relkind FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname = %s
            """,
            (tbl,),
        )
        row = cur.fetchone()
        if not row:
            return
        if row[0] in ("r", "p"):
            cur.execute(f'DROP TABLE IF EXISTS "{tbl}" CASCADE')
        elif row[0] == "v":
            cur.execute(f'DROP VIEW IF EXISTS "{tbl}" CASCADE')
        elif row[0] == "m":
            cur.execute(f'DROP MATERIALIZED VIEW IF EXISTS "{tbl}" CASCADE')

    for mname in missing_model_names:
        tbl = mname.replace(".", "_")
        if tbl in PRESERVED_EXTRA_TABLES:
            continue
        drop_relation(tbl)

    for tbl in m2m_tables_to_drop | rel_names:
        if tbl in PRESERVED_EXTRA_TABLES:
            continue
        cur.execute("SELECT 1 FROM ir_model WHERE replace(model, '.', '_') = %s", (tbl,))
        if cur.fetchone():
            continue
        cur.execute("SELECT 1 FROM ir_model_relation WHERE name = %s", (tbl,))
        if cur.fetchone():
            continue
        drop_relation(tbl)

    for tbl, col in cols_to_drop:
        cur.execute(
            """
            SELECT 1 FROM information_schema.columns c
            JOIN pg_class pc ON pc.relname = c.table_name
            JOIN pg_namespace pn ON pn.oid = pc.relnamespace AND pn.nspname = 'public'
            WHERE c.table_schema='public' AND c.table_name=%s AND c.column_name=%s
              AND pc.relkind IN ('r', 'p')
            """,
            (tbl, col),
        )
        if cur.fetchone():
            cur.execute(f'ALTER TABLE "{tbl}" DROP COLUMN IF EXISTS "{col}" CASCADE')

    # Relax legacy NOT NULL on preserved shopee_shop.sync_inventory
    cur.execute("SELECT to_regclass('shopee_shop')")
    if cur.fetchone()[0]:
        cur.execute("ALTER TABLE shopee_shop ALTER COLUMN sync_inventory DROP NOT NULL")

    if missing_model_ids:
        cur.execute("DELETE FROM ir_model WHERE id = ANY(%s)", (missing_model_ids,))
    cur.execute("DELETE FROM ir_model_data WHERE module = ANY(%s)", (missing_modules,))

    # Fix overwritten CE MRP & Sale action domains/contexts
    act_fixes = [
        ("sale.action_orders", "[('state', 'not in', ('draft', 'sent', 'cancel')), '|', ('order_type', '=', 'odoo'), ('order_type', '=', False)]", "{}"),
        ("sale.action_quotations", "['|', ('order_type', '=', 'odoo'), ('order_type', '=', False)]", "{'search_default_my_quotation': 1}"),
        ("sale.action_quotations_with_onboarding", "['|', ('order_type', '=', 'odoo'), ('order_type', '=', False)]", "{'search_default_my_quotation': 1}"),
        ("mrp.mrp_bom_form_action", "[]", "{'default_company_id': allowed_company_ids[0]}"),
        ("mrp.mrp_production_action", "[('picking_type_id.active', '=', True)]", "{'search_default_todo': True, 'default_company_id': allowed_company_ids[0]}"),
        ("mrp.mrp_production_action_picking_deshboard", "[('picking_type_id', '=', active_id)]", "{'default_picking_type_id': active_id}"),
        ("mrp.mrp_unbuild", None, "{}"),
    ]
    for xmlid, dom, ctx_str in act_fixes:
        mod, name = xmlid.split(".", 1)
        cur.execute("SELECT res_id FROM ir_model_data WHERE model='ir.actions.act_window' AND module=%s AND name=%s", (mod, name))
        r = cur.fetchone()
        if r:
            cur.execute("UPDATE ir_act_window SET domain = %s, context = %s WHERE id = %s", (dom, ctx_str, r[0]))

    # Keep only modules present on disk in ir_module_module
    all_on_disk = avail | get_custom_addons()
    cur.execute("DELETE FROM ir_module_module WHERE name != ALL(%s)", (list(all_on_disk),))

    conn.commit()
    cur.close()
    conn.close()


def install_custom_modules_and_finalize(db_name, custom_modules):
    addons_path = f"{os.path.join(ODOO_ROOT, 'addons')},{CUSTOM_ADDONS}"
    print(f"[4/5] Installing/upgrading custom CE modules ({', '.join(custom_modules)})...")
    subprocess.run(
        [PYTHON_BIN, ODOO_BIN, f"--addons-path={addons_path}", "-d", db_name, "-i", ",".join(custom_modules), "--stop-after-init", "--no-http", "--log-level=warn"],
        check=True,
    )

    print(f"[5/5] Rebuilding SQL views, asset bundles, and verifying '{db_name}'...")
    sys.path.insert(0, ODOO_ROOT)
    import odoo
    from odoo.tools import config

    config.parse_config([f"--addons-path={addons_path}", "-d", db_name, "--no-http"])
    reg = odoo.modules.registry.Registry(db_name)
    with reg.cursor() as cr:
        env = odoo.api.Environment(cr, odoo.SUPERUSER_ID, {})
        recreated = []
        for mname, model in env.items():
            if not model._abstract and not model._transient and not model._auto:
                cr.execute("SELECT to_regclass(%s)", (model._table,))
                if not cr.fetchone()[0]:
                    model.init()
                    recreated.append(model._table)
        env["ir.module.module"].update_list()
        for bname in ("web.assets_frontend", "web.assets_backend", "web.assets_web"):
            env["ir.qweb"]._get_asset_bundle(bname)
        cr.commit()

        # Final counts
        cr.execute("SELECT COALESCE(order_type, 'odoo'), count(*) FROM sale_order GROUP BY 1 ORDER BY 1")
        so_counts = dict(cr.fetchall())
        print("  Recreate SQL views:", recreated)
        print("  Sale orders by channel:", so_counts)
        print("  TikTok services:", env["tiktok.service"].search_count([]))
        print("  TikTok shops:", env["tiktok.shop"].search_count([]))
        print("  TikTok categories:", env["tiktok.product.category"].search_count([]))
        print("  TikTok brands:", env["tiktok.product.brand"].search_count([]))
        print("  TikTok product templates:", env["tiktok.product.template"].search_count([]))
        print("  TikTok product variants:", env["tiktok.product.product"].search_count([]))
        print("  TikTok API requests:", env["tiktok.api.request"].search_count([]))
        print("  TikTok queue orders:", env["tiktok.queue.order"].search_count([]))
        print("  TikTok webhooks:", env["tiktok.webhook"].search_count([]))
        print("  Shopee apps (ecommerce.shop):", env["ecommerce.shop"].search_count([]))
        print("  Shopee shops:", env["shopee.shop"].search_count([]))
        print("  Shopee categories:", env["shopee.product.category"].search_count([]))
        print("  Shopee products (ecommerce.product):", env["ecommerce.product"].search_count([]))
        print("  Shopee queue orders:", env["shopee.queue.order"].search_count([]))
        print("  Shopee history logs:", env["log.history.shopee"].search_count([]))
        print("  Shopee webhooks:", env["ecommerce.webhook"].search_count([]))
        print("  Shopee mismatch/tx logs:", env["ecommerce.transaction.log"].search_count([]))
        print("  MRP orders:", env["mrp.production"].search_count([]))
        print("  Partners:", env["res.partner"].search_count([]))


def main():
    parser = argparse.ArgumentParser(description="Restore & clean Odoo 18 EE backup into CE database.")
    parser.add_argument("--folder", help="Backup folder containing 1 .dump file and 1 filestore folder")
    parser.add_argument("--dump", help="Path to PostgreSQL .dump file")
    parser.add_argument("--filestore", help="Path to filestore directory")
    parser.add_argument("--db", required=True, help="Target PostgreSQL database name")
    parser.add_argument("--owner", default=os.environ.get("USER", "ngminhat"), help="PostgreSQL DB owner")
    parser.add_argument("--force", action="store_true", help="Drop existing target DB and filestore before restoring")
    parser.add_argument(
        "--modules",
        default="ngminhat_taycat_studio,ngminhat_taycat_tiktok,ngminhat_taycat_shopee,ngminhat_knowledge,ngminhat_taycat_ai",
        help="Comma-separated custom modules to install",
    )
    args = parser.parse_args()

    dump_path, filestore_path = resolve_backup_inputs(args)
    avail = get_available_ce_addons()
    recreate_db_and_restore(dump_path, filestore_path, args.db, args.owner, force=args.force)
    clean_ee_to_ce(args.db, avail)
    custom_modules = [m.strip() for m in args.modules.split(",") if m.strip()]
    install_custom_modules_and_finalize(args.db, custom_modules)
    print(f"\nDONE! Run Odoo with:\n  {PYTHON_BIN} {ODOO_BIN} --addons-path=addons,custom_addons -d {args.db} --dev=all")


if __name__ == "__main__":
    main()
