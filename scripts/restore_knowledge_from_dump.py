#!/usr/bin/env python3
"""Extract and restore the 9 legacy Knowledge tables (+ cover ir_attachment rows) from a backup .dump."""
import argparse
import gzip
import os
import re
import subprocess
import sys

KNOWLEDGE_TABLES = [
    "knowledge_cover",
    "knowledge_article_template_category",
    "knowledge_article",
    "knowledge_article_stage",
    "knowledge_article_favorite",
    "knowledge_article_member",
    "knowledge_article_thread",
    "knowledge_invite",
    "knowledge_invite_res_partner_rel",
]

DEFAULT_DUMP = "/home/ngminhat/odoo/taycat07.12/taycat.bizapps.vn_2026-12-07-01-02-38.dump"
DEFAULT_OUT = "/home/ngminhat/odoo/docker/seed/knowledge_restore.sql.gz"


def build_restore_sql(dump_path):
    """Build a standalone idempotent SQL script restoring Knowledge tables, PKs, constraints, FKs, and cover attachments."""
    import tempfile

    toc_out = subprocess.check_output(["pg_restore", "-l", dump_path], text=True, errors="ignore")
    schema_toc = []
    for line in toc_out.splitlines():
        if "knowledge_" not in line:
            continue
        if any(skip in line for skip in ("TABLE DATA", "SEQUENCE SET", "TEXT SEARCH", "knowledge_article__body_index")):
            continue
        schema_toc.append(line)

    with tempfile.NamedTemporaryFile("w", suffix=".list", delete=False) as tf:
        tf.write("\n".join(schema_toc) + "\n")
        toc_path = tf.name
    try:
        ddl_sql = subprocess.check_output(["pg_restore", "-s", "-L", toc_path, "-f", "-", dump_path], text=True, errors="ignore")
    finally:
        if os.path.exists(toc_path):
            os.unlink(toc_path)

    clean_ddl_lines = []
    for line in ddl_sql.splitlines():
        if line.startswith(("\\restrict", "\\unrestrict", "SET transaction_timeout", "SELECT pg_catalog.set_config")):
            continue
        if line.startswith("ALTER TABLE ") and " OWNER TO " in line:
            continue
        clean_ddl_lines.append(line)
    ddl_body = "\n".join(clean_ddl_lines)

    # Split into pre-FK schema (tables, sequences, defaults, comments) and post-data (PKs, unique constraints, indexes, FKs)
    fk_split = ddl_body.split("\n--\n-- Name:")
    pre_data_parts = []
    post_data_parts = []
    for idx, chunk in enumerate(fk_split):
        prefix = "" if idx == 0 else "\n--\n-- Name:"
        block = prefix + chunk
        if "Type: CONSTRAINT" in block or "Type: FK CONSTRAINT" in block or "Type: INDEX" in block or "COMMENT ON CONSTRAINT" in block:
            post_data_parts.append(block)
        else:
            pre_data_parts.append(block)

    pre_fk_parts = pre_data_parts
    fk_parts = post_data_parts

    # Extract cover ir_attachment IDs referenced by knowledge_cover (usually 82..88)
    cover_data_sql = subprocess.check_output(["pg_restore", "-a", "-t", "knowledge_cover", "-f", "-", dump_path], text=True, errors="ignore")
    cover_att_ids = set()
    for line in cover_data_sql.splitlines():
        if line and line[0].isdigit():
            cols = line.split("\t")
            if len(cols) > 1 and cols[1].isdigit():
                cover_att_ids.add(cols[1])

    att_inserts = []
    if cover_att_ids:
        att_out = subprocess.check_output(["pg_restore", "-a", "-t", "ir_attachment", "-f", "-", dump_path], text=True, errors="ignore")
        copy_hdr = next((l for l in att_out.splitlines() if l.startswith("COPY ")), "")
        col_list = []
        m = re.match(r"COPY\s+\S+\s*\(([^)]+)\)\s+FROM", copy_hdr)
        if m:
            col_list = [c.strip() for c in m.group(1).split(",")]
        for line in att_out.splitlines():
            if not (line and line[0].isdigit()):
                continue
            cols = line.split("\t")
            if cols[0] in cover_att_ids and len(cols) == len(col_list):
                def _sql_val(v):
                    if v == "\\N":
                        return "NULL"
                    if v == "t":
                        return "TRUE"
                    if v == "f":
                        return "FALSE"
                    return "'" + v.replace("'", "''") + "'"
                vals_sql = ", ".join(_sql_val(v) for v in cols)
                cols_sql = ", ".join(col_list)
                att_inserts.append(
                    f"INSERT INTO public.ir_attachment ({cols_sql}) VALUES ({vals_sql}) ON CONFLICT (id) DO NOTHING;"
                )

    # Extract data (-a) for each knowledge table
    data_chunks = []
    for tbl in KNOWLEDGE_TABLES:
        d_sql = subprocess.check_output(["pg_restore", "-a", "-t", tbl, "-f", "-", dump_path], text=True, errors="ignore")
        lines = []
        for line in d_sql.splitlines():
            if line.startswith(("\\restrict", "\\unrestrict", "SET transaction_timeout", "SELECT pg_catalog.set_config")):
                continue
            lines.append(line)
        data_chunks.append("\n".join(lines))

    # Extract sequence setvals
    seq_lines = []
    out_all = subprocess.check_output(["pg_restore", "-l", dump_path], text=True, errors="ignore")
    seq_names = []
    for l in out_all.splitlines():
        if "SEQUENCE SET" in l and "knowledge_" in l:
            parts = l.split()
            for p in parts:
                if p.startswith("knowledge_"):
                    seq_names.append(p)
                    break

    drop_sql = "\n".join(f'DROP TABLE IF EXISTS public."{t}" CASCADE;' for t in reversed(KNOWLEDGE_TABLES))

    seq_fix_sql = """
DO $$
DECLARE
    seq_rec RECORD;
    max_id BIGINT;
BEGIN
    FOR seq_rec IN
        SELECT table_name, column_name, pg_get_serial_sequence('public.' || table_name, column_name) AS seq_name
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name LIKE 'knowledge_%'
           AND column_default LIKE 'nextval%'
    LOOP
        IF seq_rec.seq_name IS NOT NULL THEN
            EXECUTE format('SELECT COALESCE(MAX(%I), 0) FROM public.%I', seq_rec.column_name, seq_rec.table_name) INTO max_id;
            IF max_id > 0 THEN
                EXECUTE format('SELECT setval(%L, %s, true)', seq_rec.seq_name, max_id);
            END IF;
        END IF;
    END LOOP;
END $$;
"""

    url_fix_sql = """
UPDATE public.knowledge_article
   SET body = replace(
       replace(body, 'https://taycat.bizapps.vn/web/image/', '/web/image/'),
       'http://taycat.bizapps.vn/web/image/', '/web/image/'
   )
 WHERE body LIKE '%taycat.bizapps.vn/web/image/%';
"""

    full_sql = "\n".join([
        "BEGIN;",
        drop_sql,
        "\n".join(att_inserts),
        "".join(pre_fk_parts),
        "\n".join(data_chunks),
        "".join(fk_parts),
        url_fix_sql,
        seq_fix_sql,
        "COMMIT;",
    ])
    return full_sql


def main():
    parser = argparse.ArgumentParser(description="Build Knowledge tables SQL bundle from EE .dump")
    parser.add_argument("--dump", default=DEFAULT_DUMP, help="Path to source .dump")
    parser.add_argument("--out", default=DEFAULT_OUT, help="Output .sql.gz file")
    args = parser.parse_args()

    sql_text = build_restore_sql(args.dump)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with gzip.open(args.out, "wt", encoding="utf-8") as gz:
        gz.write(sql_text)
    size_kb = os.path.getsize(args.out) / 1024.0
    print(f"Wrote {args.out} ({size_kb:.1f} KB, {len(sql_text)} chars)")


if __name__ == "__main__":
    main()
