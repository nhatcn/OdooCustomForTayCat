import json
import re
import threading
from datetime import datetime, timedelta, timezone

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_SA_CATALOG_LOCK = threading.Lock()
_SA_CATALOG_CACHE = {}


def _resolve_pack_source(
    has_order_type,
    order_type,
    user_name,
    create_user_name,
    partner_name,
    origin,
    client_order_ref,
    team_name,
):
    if has_order_type and order_type in ("shopee", "tiktok", "odoo"):
        return order_type
    creator = f"{user_name or ''} {create_user_name or ''}".lower()
    if "odoobot" in creator:
        return "tiktok"
    blob = f"{partner_name or ''} {origin or ''} {client_order_ref or ''} {team_name or ''}".lower()
    if "shopee" in blob:
        return "shopee"
    if re.search(r"tik\s?tok", blob):
        return "tiktok"
    return "odoo"


def _resolve_cancel_meta(
    state,
    tiktok_status="",
    shopee_status="",
    tiktok_reason="",
    shopee_reason="",
    shopee_buyer_reason="",
):
    is_cancelled = (
        state == "cancel"
        or tiktok_status == "CANCELLED"
        or shopee_status in ("CANCELLED", "IN_CANCEL")
    )
    if not is_cancelled:
        return False, "", ""
    label = "Đang yêu cầu hủy" if shopee_status == "IN_CANCEL" and state != "cancel" else "Đã hủy"
    reason = next(
        (str(x).strip() for x in (tiktok_reason, shopee_reason, shopee_buyer_reason) if str(x or "").strip()),
        "",
    )
    return True, label, reason


def _dt_to_ms(dt):
    if not dt:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


class SaleOrderPackingExt(models.Model):
    """Direct Odoo ORM packing fields and BOM-based Sá preparation logic on sale.order."""

    _inherit = "sale.order"

    pack_status = fields.Selection(
        [
            ("open", "Chờ đóng hàng"),
            ("done", "Đã đóng xong"),
            ("hidden", "Đã ẩn khỏi Đóng hàng"),
        ],
        string="Trạng thái đóng hàng",
        default="open",
        index=True,
        copy=False,
    )
    pack_priority = fields.Boolean(string="Ưu tiên đóng hàng", default=False, copy=False)
    pack_done_at = fields.Datetime(string="Đóng xong lúc", copy=False)
    pack_confirmed_by_id = fields.Many2one("res.users", string="Người đóng hàng", copy=False)
    pack_reminded_at = fields.Datetime(string="Nhắc đóng hàng lúc", copy=False)
    pack_reminded_by = fields.Char(string="Người nhắc đóng hàng", copy=False)
    packer_note = fields.Text(string="Ghi chú kho", copy=False)
    packer_note_by = fields.Char(string="Người ghi chú kho", copy=False)
    packer_note_at = fields.Datetime(string="Thời gian ghi chú kho", copy=False)
    pack_picked_up_at = fields.Datetime(string="Shipper lấy lúc", copy=False)
    pack_pickup_id = fields.Many2one(
        "ngminhat.taycat.pack.pickup",
        string="Đợt Shipper lấy hàng",
        ondelete="set null",
        copy=False,
    )
    pack_pickup_seq = fields.Integer(string="Số đợt Shipper", copy=False)

    def _packing_role(self, user=None):
        user = user or self.env.user
        if user.has_group("base.group_system") or user.has_group("ngminhat_taycat_packing.group_packing_admin"):
            return "admin"
        if user.has_group("ngminhat_taycat_packing.group_packing_manager"):
            return "manager"
        return "packer"

    def _check_packing_access(self):
        user = self.env.user
        if not (
            user.has_group("base.group_system")
            or user.has_group("ngminhat_taycat_packing.group_packing_user")
        ):
            raise AccessError(_("Tài khoản chưa được cấp quyền Đóng hàng."))

    def _detect_pack_source(self):
        self.ensure_one()
        if "order_type" in self._fields and self.order_type in ("shopee", "tiktok", "odoo"):
            return self.order_type
        creator = " ".join([self.user_id.name or "", self.create_uid.name or ""]).lower()
        if "odoobot" in creator:
            return "tiktok"
        blob = " ".join(
            [
                self.partner_id.name or "",
                self.origin or "",
                self.client_order_ref or "",
                self.team_id.name or "",
            ]
        ).lower()
        if "shopee" in blob:
            return "shopee"
        if re.search(r"tik\s?tok", blob):
            return "tiktok"
        return "odoo"

    @api.model
    def _build_pack_bom_map(self):
        boms = self.env["mrp.bom"].sudo().search([("active", "=", True)], order="product_id, sequence, id")
        by_prod = {}
        by_tmpl = {}
        for b in boms:
            if b.product_id:
                by_prod.setdefault(b.product_id.id, b)
            elif b.product_tmpl_id:
                by_tmpl.setdefault(b.product_tmpl_id.id, b)
        # Prefetch BOM lines, components, UoMs, and categories in bulk to eliminate N+1 queries
        if boms:
            boms.mapped("bom_line_ids.product_id.categ_id")
            boms.mapped("bom_line_ids.product_uom_id")
            boms.mapped("product_uom_id")
        return {"by_prod": by_prod, "by_tmpl": by_tmpl}

    @api.model
    def _find_best_pack_bom(self, product, bom_map=None):
        if bom_map is not None:
            return (
                bom_map["by_prod"].get(product.id)
                or bom_map["by_tmpl"].get(product.product_tmpl_id.id)
                or self.env["mrp.bom"]
            )
        Bom = self.env["mrp.bom"].sudo()
        return Bom.search(
            [
                "|",
                ("product_id", "=", product.id),
                "&",
                ("product_id", "=", False),
                ("product_tmpl_id", "=", product.product_tmpl_id.id),
                ("active", "=", True),
            ],
            order="product_id, sequence, id",
            limit=1,
        )

    @api.model
    def _is_sa_leaf_product(self, product, depth=0):
        """Stop BOM recursion at Sá / Sau cắt / bulk KG components needed by packing workers."""
        if not product:
            return False
        categ_name = (product.categ_id.complete_name or "").lower()
        name_lower = (product.name or "").lower()
        code_upper = (product.default_code or "").strip().upper()
        uom_lower = (product.uom_id.name or "").strip().lower()

        if "bao bì" in categ_name or ("nvl" in categ_name and "btp" not in categ_name):
            return False
        if depth == 0 and (
            "all / thành phẩm/ sá" in categ_name
            or "all / btp/ sau cắt" in categ_name
            or uom_lower in ("kg", "túi 1kg", "tui 1 kg")
            or "sá" in name_lower.split()
        ):
            return True
        if depth > 0 and (
            "all / thành phẩm/ sá" in categ_name
            or "all / btp/ sau cắt" in categ_name
            or categ_name == "all / btp"
            or uom_lower in ("kg", "túi 1kg", "tui 1 kg")
            or " sá" in name_lower
            or "(kg)" in name_lower
            or code_upper.endswith(("0000", "1000", "K1"))
        ):
            return True
        return False

    @api.model
    def _pack_uom_to_grams(self, qty, uom, product=None, kg_uom=None):
        if not qty:
            return 0.0
        if kg_uom is None:
            kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)
        if uom and kg_uom and uom.category_id == kg_uom.category_id:
            uname = (uom.name or "").strip().lower()
            if uname in ("kg", "g", "gr") or uom.factor >= 1.0 or uom.uom_type == "smaller":
                try:
                    return uom._compute_quantity(qty, kg_uom, round=False) * 1000.0
                except Exception:
                    pass
        uname = (uom.name or "") if uom else ""
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(kg|gr|g)\b", uname, re.IGNORECASE)
        if m:
            val = float(m.group(1).replace(",", "."))
            return qty * (val * 1000.0 if m.group(2).lower() == "kg" else val)
        if product:
            full = f"{product.default_code or ''} {product.name or ''}"
            m2 = re.search(r"(\d+(?:[.,]\d+)?)\s*(kg|gr|g)\b", full, re.IGNORECASE)
            if m2:
                val = float(m2.group(1).replace(",", "."))
                return qty * (val * 1000.0 if m2.group(2).lower() == "kg" else val)
        return 0.0

    @api.model
    def _explode_sa_bom(self, product, qty_per_unit=1.0, uom=None, depth=0, visited=None, bom_map=None, kg_uom=None):
        """Explode real Odoo mrp.bom down to Sá / Sau-cắt components (skipping Packaging/NVL unless NVL leaf)."""
        if not product or depth > 4:
            return []
        if visited is None:
            visited = set()
        if product.id in visited:
            return []
        visited = visited | {product.id}

        if self._is_sa_leaf_product(product, depth=depth):
            grams = self._pack_uom_to_grams(qty_per_unit, uom or product.uom_id, product=product, kg_uom=kg_uom)
            clean_name = re.sub(r"^\[[^\]]*\]\s*", "", product.display_name or product.name or "").strip()
            return [
                {
                    "sku": product.default_code or "",
                    "name": clean_name,
                    "grams": round(grams, 2),
                    "pieces": round(qty_per_unit, 3) if grams <= 0 else 0.0,
                }
            ]

        bom = self._find_best_pack_bom(product, bom_map=bom_map)
        if not bom or not bom.bom_line_ids:
            return []

        bom_qty = bom.product_qty or 1.0
        target_uom = uom or product.uom_id
        if target_uom and bom.product_uom_id and target_uom.category_id == bom.product_uom_id.category_id:
            try:
                unit_in_bom = target_uom._compute_quantity(qty_per_unit, bom.product_uom_id, round=False)
            except Exception:
                unit_in_bom = qty_per_unit
        else:
            unit_in_bom = qty_per_unit
        ratio = unit_in_bom / bom_qty

        agg = {}
        for line in bom.bom_line_ids:
            comp = line.product_id
            if not comp or comp.type == "service" or (line.product_qty or 0.0) <= 0:
                continue
            categ_name = (comp.categ_id.complete_name or "").lower()
            if "bao bì" in categ_name:
                continue
            comp_qty = (line.product_qty or 0.0) * ratio
            comp_uom = line.product_uom_id or comp.uom_id

            if "nvl" in categ_name and "btp" not in categ_name:
                grams = self._pack_uom_to_grams(comp_qty, comp_uom, product=comp, kg_uom=kg_uom)
                clean_name = re.sub(r"^\[[^\]]*\]\s*", "", comp.display_name or comp.name or "").strip()
                key = comp.default_code or clean_name
                if key not in agg:
                    agg[key] = {"sku": comp.default_code or "", "name": clean_name, "grams": 0.0, "pieces": 0.0}
                if grams > 0:
                    agg[key]["grams"] += grams
                else:
                    agg[key]["pieces"] += comp_qty
                continue

            sub_parts = self._explode_sa_bom(
                comp,
                qty_per_unit=comp_qty,
                uom=comp_uom,
                depth=depth + 1,
                visited=visited,
                bom_map=bom_map,
                kg_uom=kg_uom,
            )
            if not sub_parts:
                grams = self._pack_uom_to_grams(comp_qty, comp_uom, product=comp, kg_uom=kg_uom)
                clean_name = re.sub(r"^\[[^\]]*\]\s*", "", comp.display_name or comp.name or "").strip()
                key = comp.default_code or clean_name
                if key not in agg:
                    agg[key] = {"sku": comp.default_code or "", "name": clean_name, "grams": 0.0, "pieces": 0.0}
                if grams > 0:
                    agg[key]["grams"] += grams
                else:
                    agg[key]["pieces"] += comp_qty
            else:
                for p in sub_parts:
                    key = p["sku"] or p["name"]
                    if key not in agg:
                        agg[key] = dict(p)
                    else:
                        agg[key]["grams"] += p["grams"]
                        agg[key]["pieces"] += p["pieces"]

        res = []
        for item in agg.values():
            item["grams"] = round(item["grams"], 2)
            item["pieces"] = round(item["pieces"], 3)
            res.append(item)
        return res

    @api.model
    def _get_cached_sa_info(self, product, uom, cache, bom_map=None, kg_uom=None):
        if not product:
            return {"has_bom": False, "parts": []}
        key = (product.id, uom.id if uom else 0)
        if key in cache:
            return cache[key]
        has_bom = bool(self._find_best_pack_bom(product, bom_map=bom_map)) or self._is_sa_leaf_product(
            product, depth=0
        )
        parts = self._explode_sa_bom(
            product,
            qty_per_unit=1.0,
            uom=uom or product.uom_id,
            depth=0,
            bom_map=bom_map,
            kg_uom=kg_uom,
        )
        info = {"has_bom": has_bom, "parts": parts}
        cache[key] = info
        return info

    @api.model
    def _get_sa_bom_stamp(self):
        self.env.cr.execute(
            """
            SELECT COALESCE((SELECT MAX(write_date)::text FROM mrp_bom), '') || '|' ||
                   COALESCE((SELECT COUNT(*)::text FROM mrp_bom), '0') || '|' ||
                   COALESCE((SELECT MAX(write_date)::text FROM mrp_bom_line), '') || '|' ||
                   COALESCE((SELECT COUNT(*)::text FROM mrp_bom_line), '0') || '|' ||
                   COALESCE((SELECT MAX(write_date)::text FROM product_product), '') || '|' ||
                   COALESCE((SELECT MAX(write_date)::text FROM product_template), '')
            """
        )
        row = self.env.cr.fetchone()
        return row[0] if row else ""

    @api.model
    def _resolve_sa_catalog_and_names(self, unique_pairs, unique_prod_ids, lang):
        db_name = self.env.cr.dbname
        stamp = self._get_sa_bom_stamp()
        with _SA_CATALOG_LOCK:
            entry = _SA_CATALOG_CACHE.get(db_name)
            if not entry or entry.get("stamp") != stamp:
                entry = {"stamp": stamp, "sa": {}, "names": {}}
                _SA_CATALOG_CACHE[db_name] = entry
            missing_pairs = [k for k in unique_pairs if k not in entry["sa"]]
            missing_names = [pid for pid in unique_prod_ids if (lang, pid) not in entry["names"]]
            sa_snapshot = {k: entry["sa"][k] for k in unique_pairs if k in entry["sa"]}
            names_snapshot = {pid: entry["names"][(lang, pid)] for pid in unique_prod_ids if (lang, pid) in entry["names"]}

        if missing_pairs or missing_names:
            Product = self.env["product.product"].sudo().with_context(lang=lang)
            Uom = self.env["uom.uom"].sudo().with_context(lang=lang)
            needed_prod_ids = sorted({pid for pid, _ in missing_pairs} | set(missing_names))
            needed_uom_ids = sorted({uid for _, uid in missing_pairs if uid})
            prods = {p.id: p for p in Product.browse(needed_prod_ids)}
            uoms = {u.id: u for u in Uom.browse(needed_uom_ids)} if needed_uom_ids else {}
            bom_map = self._build_pack_bom_map() if missing_pairs else None
            kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False) if missing_pairs else None

            computed_names = {}
            for pid in missing_names:
                p = prods.get(pid)
                raw = (p.display_name or p.name or "") if p else ""
                computed_names[pid] = re.sub(r"^\[[^\]]*\]\s*", "", raw).strip()

            computed_sa = {}
            for pid, uid in missing_pairs:
                p = prods.get(pid)
                u = uoms.get(uid) if uid else None
                self._get_cached_sa_info(p, u, computed_sa, bom_map=bom_map, kg_uom=kg_uom)

            with _SA_CATALOG_LOCK:
                cur = _SA_CATALOG_CACHE.get(db_name)
                if cur and cur.get("stamp") == stamp:
                    for pid, cname in computed_names.items():
                        cur["names"][(lang, pid)] = cname
                    cur["sa"].update(computed_sa)
            names_snapshot.update(computed_names)
            sa_snapshot.update(computed_sa)

        sa_catalog = {f"{pid}:{uid}": sa_snapshot.get((pid, uid), {"has_bom": False, "parts": []}) for pid, uid in unique_pairs}
        return sa_catalog, names_snapshot

    def _is_order_cancelled_for_packing(self):
        self.ensure_one()
        if self.state == "cancel":
            return True
        if "tiktok_order_status" in self._fields and self.tiktok_order_status == "CANCELLED":
            return True
        if "shopee_order_status" in self._fields and self.shopee_order_status in ("CANCELLED", "IN_CANCEL"):
            return True
        return False

    def _to_packing_dict(self, sa_cache):
        self.ensure_one()
        partner = self.partner_id
        phone = (partner.phone or "") if partner else ""
        if partner and "mobile" in partner._fields and partner.mobile:
            phone = partner.mobile
        address = ", ".join(
            filter(
                None,
                [
                    partner.street if partner else "",
                    partner.street2 if partner else "",
                    partner.city if partner else "",
                    partner.state_id.name if partner and partner.state_id else "",
                ],
            )
        )
        is_cancelled, cancel_label, cancel_reason = _resolve_cancel_meta(
            self.state,
            self.tiktok_order_status if "tiktok_order_status" in self._fields else "",
            self.shopee_order_status if "shopee_order_status" in self._fields else "",
            self.tiktok_cancel_reason if "tiktok_cancel_reason" in self._fields else "",
            self.shopee_cancel_reason if "shopee_cancel_reason" in self._fields else "",
            self.shopee_buyer_cancel_reason if "shopee_buyer_cancel_reason" in self._fields else "",
        )
        items = []
        for l in self.order_line.sorted(key=lambda r: (r.sequence, r.id)):
            if l.display_type or not l.product_id or l.product_id.type == "service":
                continue
            if (l.product_uom_qty or 0.0) <= 0:
                continue
            uom = l.product_uom or l.product_id.uom_id
            sa_info = self._get_cached_sa_info(l.product_id, uom, sa_cache)
            raw_name = l.product_id.display_name or l.name or ""
            clean_name = re.sub(r"^\[[^\]]*\]\s*", "", raw_name).strip()
            items.append(
                {
                    "id": l.id,
                    "order_id": self.id,
                    "sku": l.product_id.default_code or "",
                    "name": clean_name or raw_name,
                    "qty": l.product_uom_qty,
                    "done": 1 if l.pack_done else 0,
                    "lot": l.pack_lot or "",
                    "has_bom": sa_info["has_bom"],
                    "sa_parts": sa_info["parts"],
                }
            )
        return {
            "id": self.id,
            "source": self._detect_pack_source(),
            "label": self.name,
            "customer": partner.name if partner else "",
            "phone": phone,
            "email": (partner.email or "") if partner else "",
            "address": address,
            "note": self.note or self.client_order_ref or "",
            "salesperson": self.user_id.name if self.user_id else "",
            "amount_total": self.amount_total or 0.0,
            "currency": self.currency_id.name if self.currency_id else "VND",
            "priority": 1 if self.pack_priority else 0,
            "status": self.pack_status or "open",
            "created_at": _dt_to_ms(self.create_date or self.date_order) or 0,
            "done_at": _dt_to_ms(self.pack_done_at),
            "confirmed_by": self.pack_confirmed_by_id.id if self.pack_confirmed_by_id else None,
            "confirmed_by_name": self.pack_confirmed_by_id.name if self.pack_confirmed_by_id else "",
            "reminded_at": _dt_to_ms(self.pack_reminded_at),
            "reminded_by": self.pack_reminded_by or "",
            "packer_note": self.packer_note or "",
            "packer_note_by": self.packer_note_by or "",
            "packer_note_at": _dt_to_ms(self.packer_note_at),
            "picked_up_at": _dt_to_ms(self.pack_picked_up_at),
            "pickup_id": self.pack_pickup_id.id if self.pack_pickup_id else None,
            "pickup_seq": self.pack_pickup_seq or None,
            "is_cancelled": is_cancelled,
            "cancel_status_label": cancel_label,
            "cancel_reason": cancel_reason,
            "items": items,
        }

    # ---- RPC Methods called directly by OWL Packing Board (Zero external API) ----
    @api.model
    def get_packing_board_data(self):
        self._check_packing_access()
        ICP = self.env["ir.config_parameter"].sudo()
        states_raw = ICP.get_param("ngminhat_taycat_packing.states", "draft,sent")
        states = [s.strip() for s in states_raw.split(",") if s.strip()] or ["draft", "sent"]
        open_days = int(ICP.get_param("ngminhat_taycat_packing.open_days", "30") or 30)

        now = fields.Datetime.now()
        open_since = now - timedelta(days=open_days)
        done_since = now - timedelta(days=60)

        cr = self.env.cr
        has_order_type = "order_type" in self._fields
        has_tiktok_status = "tiktok_order_status" in self._fields
        has_shopee_status = "shopee_order_status" in self._fields
        has_mobile = "mobile" in self.env["res.partner"]._fields
        phone_expr = "COALESCE(NULLIF(p.mobile, ''), p.phone, '')" if has_mobile else "COALESCE(p.phone, '')"
        order_type_expr = "COALESCE(so.order_type, '')" if has_order_type else "''"
        tt_status_expr = "COALESCE(so.tiktok_order_status, '')" if has_tiktok_status else "''"
        sp_status_expr = "COALESCE(so.shopee_order_status, '')" if has_shopee_status else "''"
        tt_reason_expr = "COALESCE(so.tiktok_cancel_reason, '')" if "tiktok_cancel_reason" in self._fields else "''"
        sp_reason_expr = "COALESCE(so.shopee_cancel_reason, '')" if "shopee_cancel_reason" in self._fields else "''"
        sp_buyer_reason_expr = (
            "COALESCE(so.shopee_buyer_cancel_reason, '')" if "shopee_buyer_cancel_reason" in self._fields else "''"
        )

        status_sql = """
            (
                (COALESCE(so.pack_status, 'open') = 'open' AND so.create_date >= %s)
                OR
                (so.pack_status = 'done' AND (
                    so.pack_done_at >= %s OR (so.pack_done_at IS NULL AND so.create_date >= %s)
                ))
            )
        """
        status_params = (open_since, done_since, done_since)

        odoo_state_cond = "(so.state = ANY(%s) OR so.state = 'cancel')"
        shopee_state_cond = (
            "(so.state = ANY(%s) OR so.state = 'cancel' OR COALESCE(so.shopee_order_status, '') IN ('CANCELLED', 'IN_CANCEL'))"
            if has_shopee_status
            else "(so.state = ANY(%s) OR so.state = 'cancel')"
        )
        tiktok_state_cond = (
            "(so.state = ANY(%s) OR so.state = 'cancel' OR COALESCE(so.tiktok_order_status, '') = 'CANCELLED')"
            if has_tiktok_status
            else "(so.state = ANY(%s) OR so.state = 'cancel')"
        )

        if has_order_type:
            odoo_states_raw = ICP.get_param("ngminhat_taycat_packing.odoo_states", states_raw)
            odoo_states = [s.strip() for s in odoo_states_raw.split(",") if s.strip()] or states
            selected_cte = f"""
                WITH selected AS (
                    (SELECT so.id FROM sale_order so
                     WHERE (so.order_type = 'odoo' OR so.order_type IS NULL)
                       AND {odoo_state_cond}
                       AND {status_sql}
                     ORDER BY COALESCE(so.pack_priority, false) DESC, so.id DESC
                     LIMIT 200)
                    UNION ALL
                    (SELECT so.id FROM sale_order so
                     WHERE so.order_type = 'shopee'
                       AND {shopee_state_cond}
                       AND {status_sql}
                     ORDER BY COALESCE(so.pack_priority, false) DESC, so.id DESC
                     LIMIT 200)
                    UNION ALL
                    (SELECT so.id FROM sale_order so
                     WHERE so.order_type = 'tiktok'
                       AND {tiktok_state_cond}
                       AND {status_sql}
                     ORDER BY COALESCE(so.pack_priority, false) DESC, so.id DESC
                     LIMIT 250)
                )
            """
            query_params = (
                (odoo_states,) + status_params
                + (states,) + status_params
                + (states,) + status_params
            )
        else:
            selected_cte = f"""
                WITH selected AS (
                    SELECT so.id FROM sale_order so
                    WHERE (so.state = ANY(%s) OR so.state = 'cancel')
                      AND {status_sql}
                    ORDER BY COALESCE(so.pack_priority, false) DESC, so.id DESC
                    LIMIT 400
                )
            """
            query_params = (states,) + status_params

        cr.execute(
            f"""
            {selected_cte}
            SELECT
                so.id,
                so.name,
                COALESCE(so.state, '') AS sale_state,
                COALESCE(so.client_order_ref, '') AS client_order_ref,
                COALESCE(so.origin, '') AS origin,
                COALESCE(so.note, '') AS note,
                COALESCE(so.amount_total, 0) AS amount_total,
                COALESCE(so.pack_priority, false) AS pack_priority,
                COALESCE(so.pack_status, 'open') AS pack_status,
                so.create_date,
                so.date_order,
                so.pack_done_at,
                so.pack_confirmed_by_id,
                so.pack_reminded_at,
                COALESCE(so.pack_reminded_by, '') AS pack_reminded_by,
                COALESCE(so.packer_note, '') AS packer_note,
                COALESCE(so.packer_note_by, '') AS packer_note_by,
                so.packer_note_at,
                so.pack_picked_up_at,
                so.pack_pickup_id,
                so.pack_pickup_seq,
                {order_type_expr} AS order_type,
                {tt_status_expr} AS tiktok_order_status,
                {sp_status_expr} AS shopee_order_status,
                {tt_reason_expr} AS tiktok_cancel_reason,
                {sp_reason_expr} AS shopee_cancel_reason,
                {sp_buyer_reason_expr} AS shopee_buyer_cancel_reason,
                COALESCE(p.name, '') AS customer,
                {phone_expr} AS phone,
                COALESCE(p.email, '') AS email,
                COALESCE(p.street, '') AS street,
                COALESCE(p.street2, '') AS street2,
                COALESCE(p.city, '') AS city,
                COALESCE(rcs.name, '') AS state_name,
                COALESCE(up.name, '') AS salesperson,
                COALESCE(cup.name, '') AS create_user_name,
                COALESCE(ct.name::text, '') AS team_name,
                COALESCE(rc.name, 'VND') AS currency,
                COALESCE(conf_p.name, '') AS confirmed_by_name
            FROM (SELECT DISTINCT id FROM selected) sel
            JOIN sale_order so ON so.id = sel.id
            LEFT JOIN res_partner p ON p.id = so.partner_id
            LEFT JOIN res_country_state rcs ON rcs.id = p.state_id
            LEFT JOIN res_users ru ON ru.id = so.user_id
            LEFT JOIN res_partner up ON up.id = ru.partner_id
            LEFT JOIN res_users cu ON cu.id = so.create_uid
            LEFT JOIN res_partner cup ON cup.id = cu.partner_id
            LEFT JOIN crm_team ct ON ct.id = so.team_id
            LEFT JOIN res_currency rc ON rc.id = so.currency_id
            LEFT JOIN res_users conf_u ON conf_u.id = so.pack_confirmed_by_id
            LEFT JOIN res_partner conf_p ON conf_p.id = conf_u.partner_id
            ORDER BY COALESCE(so.pack_priority, false) DESC, so.id DESC
            """,
            query_params,
        )
        order_rows = cr.dictfetchall()

        sa_catalog = {}
        serialized_orders = []
        if order_rows:
            order_ids = [r["id"] for r in order_rows]
            cr.execute(
                """
                SELECT
                    sol.id,
                    sol.order_id,
                    sol.product_id,
                    COALESCE(sol.product_uom, pt.uom_id, 0) AS uom_id,
                    COALESCE(pp.default_code, '') AS sku,
                    COALESCE(sol.name, '') AS line_desc,
                    COALESCE(sol.product_uom_qty, 0) AS qty,
                    COALESCE(sol.pack_done, false) AS pack_done,
                    COALESCE(sol.pack_lot, '') AS pack_lot
                FROM sale_order_line sol
                JOIN product_product pp ON pp.id = sol.product_id
                JOIN product_template pt ON pt.id = pp.product_tmpl_id
                WHERE sol.order_id = ANY(%s)
                  AND COALESCE(sol.display_type, '') = ''
                  AND sol.product_id IS NOT NULL
                  AND COALESCE(pt.type, '') != 'service'
                  AND COALESCE(sol.product_uom_qty, 0) > 0
                ORDER BY sol.order_id, sol.sequence, sol.id
                """,
                (order_ids,),
            )
            line_rows = cr.dictfetchall()

            unique_pairs = {(lr["product_id"], lr["uom_id"]) for lr in line_rows}
            unique_prod_ids = {lr["product_id"] for lr in line_rows}
            lang = self.env.lang or "en_US"
            sa_catalog, prod_names = self._resolve_sa_catalog_and_names(unique_pairs, unique_prod_ids, lang)

            lines_by_order = {}
            for lr in line_rows:
                pid = lr["product_id"]
                uid = lr["uom_id"]
                cname = prod_names.get(pid) or re.sub(r"^\[[^\]]*\]\s*", "", lr["line_desc"]).strip() or lr["line_desc"]
                lines_by_order.setdefault(lr["order_id"], []).append(
                    {
                        "id": lr["id"],
                        "order_id": lr["order_id"],
                        "sku": lr["sku"],
                        "name": cname,
                        "qty": float(lr["qty"]),
                        "done": 1 if lr["pack_done"] else 0,
                        "lot": lr["pack_lot"],
                        "sa_key": f"{pid}:{uid}",
                    }
                )

            for r in order_rows:
                items = lines_by_order.get(r["id"])
                if not items:
                    continue
                address = ", ".join(filter(None, [r["street"], r["street2"], r["city"], r["state_name"]]))
                source = _resolve_pack_source(
                    has_order_type,
                    r["order_type"],
                    r["salesperson"],
                    r["create_user_name"],
                    r["customer"],
                    r["origin"],
                    r["client_order_ref"],
                    r["team_name"],
                )
                is_cancelled, cancel_label, cancel_reason = _resolve_cancel_meta(
                    r["sale_state"],
                    r["tiktok_order_status"],
                    r["shopee_order_status"],
                    r["tiktok_cancel_reason"],
                    r["shopee_cancel_reason"],
                    r["shopee_buyer_cancel_reason"],
                )
                serialized_orders.append(
                    {
                        "id": r["id"],
                        "source": source,
                        "label": r["name"],
                        "customer": r["customer"],
                        "phone": r["phone"],
                        "email": r["email"],
                        "address": address,
                        "note": r["note"] or r["client_order_ref"] or "",
                        "salesperson": r["salesperson"],
                        "amount_total": float(r["amount_total"] or 0.0),
                        "currency": r["currency"] or "VND",
                        "priority": 1 if r["pack_priority"] else 0,
                        "status": r["pack_status"] or "open",
                        "created_at": _dt_to_ms(r["create_date"] or r["date_order"]) or 0,
                        "done_at": _dt_to_ms(r["pack_done_at"]),
                        "confirmed_by": r["pack_confirmed_by_id"] or None,
                        "confirmed_by_name": r["confirmed_by_name"],
                        "reminded_at": _dt_to_ms(r["pack_reminded_at"]),
                        "reminded_by": r["pack_reminded_by"],
                        "packer_note": r["packer_note"],
                        "packer_note_by": r["packer_note_by"],
                        "packer_note_at": _dt_to_ms(r["packer_note_at"]),
                        "picked_up_at": _dt_to_ms(r["pack_picked_up_at"]),
                        "pickup_id": r["pack_pickup_id"] or None,
                        "pickup_seq": r["pack_pickup_seq"] or None,
                        "is_cancelled": is_cancelled,
                        "cancel_status_label": cancel_label,
                        "cancel_reason": cancel_reason,
                        "items": items,
                    }
                )

        pickups = self.env["ngminhat.taycat.pack.pickup"].sudo().search(
            [], order="pickup_date desc, id desc", limit=100
        )
        today_vn = fields.Date.context_today(self.with_context(tz="Asia/Ho_Chi_Minh")).strftime("%Y-%m-%d")
        return {
            "user": {
                "id": self.env.user.id,
                "username": self.env.user.login,
                "display_name": self.env.user.name,
                "role": self._packing_role(self.env.user),
            },
            "today": today_vn,
            "orders": serialized_orders,
            "sa_catalog": sa_catalog,
            "pickups": [p.to_pwa_dict() for p in pickups],
        }

    def packing_toggle_item(self, line_id, done):
        self.ensure_one()
        self._check_packing_access()
        line = self.env["sale.order.line"].sudo().browse(int(line_id)).exists()
        if not line or line.order_id.id != self.id:
            raise UserError(_("Không tìm thấy dòng sản phẩm."))
        line.write({"pack_done": bool(done)})
        if not done and self.pack_status == "done":
            self.sudo().write(
                {
                    "pack_status": "open",
                    "pack_done_at": False,
                    "pack_confirmed_by_id": False,
                }
            )
        return True

    def packing_set_item_lot(self, line_id, lot):
        self.ensure_one()
        self._check_packing_access()
        line = self.env["sale.order.line"].sudo().browse(int(line_id)).exists()
        if not line or line.order_id.id != self.id:
            raise UserError(_("Không tìm thấy dòng sản phẩm."))
        line.write({"pack_lot": str(lot or "").strip()})
        return True

    def packing_check_all(self, done=True):
        self.ensure_one()
        self._check_packing_access()
        lines = self.order_line.sudo().filtered(
            lambda l: not l.display_type and l.product_id and l.product_id.type != "service"
        )
        lines.write({"pack_done": bool(done)})
        if not done and self.pack_status == "done":
            self.sudo().write(
                {
                    "pack_status": "open",
                    "pack_done_at": False,
                    "pack_confirmed_by_id": False,
                }
            )
        return True

    def packing_set_priority(self, priority):
        self.ensure_one()
        self._check_packing_access()
        self.sudo().write({"pack_priority": bool(priority)})
        return True

    def packing_save_note(self, note):
        self.ensure_one()
        self._check_packing_access()
        clean = str(note or "").strip()
        now_dt = fields.Datetime.now() if clean else False
        by_name = self.env.user.name if clean else ""
        self.sudo().write(
            {
                "packer_note": clean,
                "packer_note_by": by_name,
                "packer_note_at": now_dt,
            }
        )
        return {
            "packer_note": clean,
            "packer_note_by": by_name,
            "packer_note_at": _dt_to_ms(now_dt),
        }

    def packing_complete_orders(self):
        self._check_packing_access()
        now_dt = fields.Datetime.now()
        valid_sos = self.sudo().filtered(lambda s: not s._is_order_cancelled_for_packing())
        if len(self) == 1 and not valid_sos:
            raise UserError(_("Đơn hàng đã bị hủy, không thể hoàn tất đóng hàng."))
        if valid_sos:
            lines = valid_sos.mapped("order_line").filtered(
                lambda l: not l.display_type and l.product_id and l.product_id.type != "service" and not l.pack_done
            )
            if lines:
                lines.write({"pack_done": True})
            valid_sos.write(
                {
                    "pack_status": "done",
                    "pack_done_at": now_dt,
                    "pack_confirmed_by_id": self.env.user.id,
                }
            )
        return {
            "count": len(valid_sos),
            "done_at": _dt_to_ms(now_dt),
            "confirmed_by": self.env.user.id,
            "confirmed_by_name": self.env.user.name,
        }

    def packing_hide_orders(self):
        self._check_packing_access()
        if self._packing_role() != "admin":
            raise AccessError(_("Chỉ tài khoản Admin mới có quyền ẩn đơn khỏi màn hình đóng hàng."))
        self.sudo().write({"pack_status": "hidden"})
        return {"count": len(self)}

    def packing_dismiss_cancelled(self):
        """Allow any packing user to confirm discarding cancelled orders from the board."""
        self._check_packing_access()
        valid = self.sudo().filtered(lambda s: s._is_order_cancelled_for_packing())
        if not valid:
            raise UserError(_("Chỉ có thể xác nhận bỏ các đơn đã bị hủy."))
        valid.write({"pack_status": "hidden"})
        return {"count": len(valid)}

    def packing_remind(self, clear=False):
        self.ensure_one()
        self._check_packing_access()
        if clear:
            if self._packing_role() not in ("admin", "manager"):
                raise AccessError(_("Chỉ Quản lý hoặc Admin mới có quyền bỏ nhắc nhở."))
            self.sudo().write({"pack_reminded_at": False, "pack_reminded_by": ""})
            return {"ok": True}
        if self.pack_status == "done":
            raise UserError(_("Đơn hàng này đã đóng xong."))
        mgr = self.env.user.name
        cust = (self.partner_id.name or "").strip() or self.name
        date_str = self.create_date.strftime("%d/%m/%Y") if self.create_date else ""
        msg = f"{mgr} đã nhắc nhở về đơn hàng của khách hàng {cust} ngày {date_str}"
        now_dt = fields.Datetime.now()
        self.sudo().write({"pack_reminded_at": now_dt, "pack_reminded_by": mgr})
        self.env["ngminhat.taycat.pack.notification"].sudo().create(
            {
                "notif_type": "reminder",
                "sale_order_id": self.id,
                "order_label": self.name,
                "customer": self.partner_id.name or "",
                "manager_id": self.env.user.id,
                "manager_name": mgr,
                "message": msg,
                "created_at_dt": now_dt,
            }
        )
        return {"ok": True, "message": msg, "reminded_at": _dt_to_ms(now_dt), "reminded_by": mgr}

    @api.model
    def packing_batch_set_lots(self, updates):
        self._check_packing_access()
        SOL = self.env["sale.order.line"].sudo()
        cnt = 0
        for u in (updates or []):
            line = SOL.browse(int(u.get("id") or 0)).exists()
            if line:
                line.write({"pack_lot": str(u.get("lot") or "").strip()})
                cnt += 1
        return {"count": cnt}


class SaleOrderLinePackingExt(models.Model):
    _inherit = "sale.order.line"

    pack_done = fields.Boolean(string="Đã đóng", default=False, copy=False)
    pack_lot = fields.Char(string="Mã lô đóng hàng", default="", copy=False)


class NgminhatTaycatPackMixLot(models.Model):
    _name = "ngminhat.taycat.pack.mix.lot"
    _description = "Bảng mã lô MIX 8 vị theo ngày"
    _order = "lot_date desc, id desc"

    lot_date = fields.Date(string="Ngày áp dụng", required=True, index=True)
    lots_json = fields.Text(string="JSON mã lô 8 vị", default="{}")

    _sql_constraints = [
        ("lot_date_uniq", "unique(lot_date)", "Mỗi ngày chỉ có 1 bảng mã lô MIX 8 vị."),
    ]

    @api.model
    def get_mix_lot_data(self, date_str=None):
        today = fields.Date.context_today(self.with_context(tz="Asia/Ho_Chi_Minh")).strftime("%Y-%m-%d")
        date_key = str(date_str or today)[:10]
        rec = self.sudo().search([("lot_date", "=", date_key)], limit=1)
        exact = bool(rec)
        if not rec and not date_str:
            rec = self.sudo().search([], order="lot_date desc", limit=1)
        try:
            lots = json.loads(rec.lots_json or "{}") if rec else {}
        except Exception:
            lots = {}
        rows = self.sudo().search([], order="lot_date desc", limit=120)
        history = []
        for r in rows:
            try:
                hl = json.loads(r.lots_json or "{}")
            except Exception:
                hl = {}
            history.append({"date": r.lot_date.strftime("%Y-%m-%d"), "lots": hl})
        return {"date": date_key, "today": today, "exact": exact, "lots": lots, "history": history}

    @api.model
    def save_mix_lot_data(self, date_str, lots):
        today = fields.Date.context_today(self.with_context(tz="Asia/Ho_Chi_Minh")).strftime("%Y-%m-%d")
        date_key = str(date_str or today)[:10]
        lots_str = json.dumps(lots or {}, ensure_ascii=False)
        rec = self.sudo().search([("lot_date", "=", date_key)], limit=1)
        if rec:
            rec.write({"lots_json": lots_str})
        else:
            self.sudo().create({"lot_date": date_key, "lots_json": lots_str})
        return self.get_mix_lot_data(date_key)


class NgminhatTaycatPackPickup(models.Model):
    _name = "ngminhat.taycat.pack.pickup"
    _description = "Đợt Shipper lấy hàng trong ngày"
    _order = "pickup_date desc, id desc"

    pickup_date = fields.Date(string="Ngày lấy hàng", required=True, index=True)
    seq_no = fields.Integer(string="Đợt thứ", required=True, default=1)
    channel = fields.Char(string="Kênh bán", default="all")
    note = fields.Char(string="Ghi chú đợt")
    order_count = fields.Integer(string="Số đơn", default=0)
    sale_order_ids = fields.One2many("sale.order", "pack_pickup_id", string="Các đơn đã bàn giao")
    order_ids_json = fields.Text(default="[]")
    order_labels_json = fields.Text(default="[]")
    created_by_id = fields.Many2one("res.users", string="Người lập")
    created_by_name = fields.Char(string="Tên người lập")
    created_at_dt = fields.Datetime(string="Thời gian tạo", default=fields.Datetime.now)

    def to_pwa_dict(self):
        self.ensure_one()
        try:
            order_ids = json.loads(self.order_ids_json or "[]")
        except Exception:
            order_ids = []
        try:
            order_labels = json.loads(self.order_labels_json or "[]")
        except Exception:
            order_labels = []
        return {
            "id": self.id,
            "pickup_date": self.pickup_date.strftime("%Y-%m-%d") if self.pickup_date else "",
            "seq_no": self.seq_no,
            "channel": self.channel or "all",
            "note": self.note or "",
            "order_count": self.order_count,
            "order_ids": order_ids,
            "order_labels": order_labels,
            "created_by_name": self.created_by_name or "",
            "created_at": _dt_to_ms(self.created_at_dt) or _dt_to_ms(self.create_date) or 0,
        }

    @api.model
    def create_pickup_batch(self, pickup_date, channel, note, order_ids):
        self.env["sale.order"]._check_packing_access()
        today = fields.Date.context_today(self.with_context(tz="Asia/Ho_Chi_Minh")).strftime("%Y-%m-%d")
        dkey = str(pickup_date or today)[:10]
        clean_ids = [int(x) for x in (order_ids or []) if str(x).isdigit()]
        last = self.sudo().search([("pickup_date", "=", dkey)], order="seq_no desc", limit=1)
        seq_no = (last.seq_no + 1) if last else 1
        matched = self.env["sale.order"].sudo().search([("id", "in", clean_ids)], order="id asc") if clean_ids else self.env["sale.order"].sudo()
        now_dt = fields.Datetime.now()
        pickup = self.sudo().create(
            {
                "pickup_date": dkey,
                "seq_no": seq_no,
                "channel": str(channel or "all"),
                "note": str(note or "").strip(),
                "order_count": len(matched),
                "order_ids_json": json.dumps(matched.ids),
                "order_labels_json": json.dumps(matched.mapped("name")),
                "created_by_id": self.env.user.id,
                "created_by_name": self.env.user.name,
                "created_at_dt": now_dt,
            }
        )
        if matched:
            matched.write(
                {
                    "pack_picked_up_at": now_dt,
                    "pack_pickup_id": pickup.id,
                    "pack_pickup_seq": seq_no,
                }
            )
        return pickup.to_pwa_dict()

    def delete_pickup_batch(self):
        self.ensure_one()
        if self.env["sale.order"]._packing_role() != "admin":
            raise AccessError(_("Chỉ Admin mới có quyền xóa đợt lấy hàng."))
        orders = self.sudo().sale_order_ids
        if orders:
            orders.write({"pack_picked_up_at": False, "pack_pickup_id": False, "pack_pickup_seq": 0})
        self.sudo().unlink()
        return True


class NgminhatTaycatPackNotification(models.Model):
    _name = "ngminhat.taycat.pack.notification"
    _description = "Thông báo nhắc nhở đóng hàng"
    _order = "id desc"

    notif_type = fields.Char(string="Loại", default="reminder")
    sale_order_id = fields.Many2one("sale.order", string="Đơn hàng", ondelete="set null")
    order_label = fields.Char(string="Mã đơn")
    customer = fields.Char(string="Khách hàng")
    manager_id = fields.Many2one("res.users", string="Người nhắc")
    manager_name = fields.Char(string="Tên người nhắc")
    message = fields.Char(string="Nội dung", required=True)
    created_at_dt = fields.Datetime(string="Thời gian", default=fields.Datetime.now, index=True)

    @api.model
    def get_recent_notifications(self, since_ms=0):
        domain = []
        if since_ms and int(since_ms) > 0:
            since_dt = datetime.fromtimestamp(int(since_ms) / 1000.0, tz=timezone.utc).replace(tzinfo=None)
            domain.append(("created_at_dt", ">", since_dt))
        notifs = self.sudo().search(domain, order="id desc", limit=50)
        return [
            {
                "id": n.id,
                "type": n.notif_type or "reminder",
                "order_id": n.sale_order_id.id if n.sale_order_id else None,
                "order_label": n.order_label or "",
                "customer": n.customer or "",
                "manager_id": n.manager_id.id if n.manager_id else None,
                "manager_name": n.manager_name or "",
                "message": n.message or "",
                "created_at": _dt_to_ms(n.created_at_dt) or _dt_to_ms(n.create_date) or 0,
            }
            for n in notifs
        ]
