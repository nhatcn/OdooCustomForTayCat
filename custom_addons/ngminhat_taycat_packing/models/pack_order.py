import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)
_SA_CATALOG_LOCK = threading.Lock()
_SA_CATALOG_CACHE = {}

_SA_SHORT_PREFIXES = (
    ("CHD", "điều"),
    ("CDP", "đậu"),
    ("CSR", "SR"),
    ("CHM", "mè"),
    ("KHC", "khóm"),
    ("MEP", "me"),
    ("MCC", "MC"),
    ("XOO", "xoài"),
)


_WEIGHT_TO_KG = {
    "kg": 1.0,
    "kgs": 1.0,
    "kilogram": 1.0,
    "kilograms": 1.0,
    "g": 0.001,
    "gr": 0.001,
    "gram": 0.001,
    "grams": 0.001,
    "mg": 0.000001,
    "tấn": 1000.0,
    "tan": 1000.0,
    "ton": 1000.0,
    "tons": 1000.0,
    "lb": 0.45359237,
    "lbs": 0.45359237,
    "oz": 0.028349523125,
}


def _weight_to_kg_factor(uom):
    """Return multiplier to convert a TRUE weight UoM to kg, or None for pack/piece UoMs.

    Crucial for Tây Cát DB where 'cái', 'Túi', 'Hộp', 'Túi 100g' share uom.category with 'Kg'!
    """
    if not uom:
        return None
    name = (uom.name or "").strip().lower()
    return _WEIGHT_TO_KG.get(name)


def _format_uom_qty_for_sa(qty, uom):
    """Convert true weight UoM to kg; otherwise preserve the exact BoM/order UoM name."""
    w_factor = _weight_to_kg_factor(uom)
    if w_factor is not None:
        return qty * w_factor, "kg", True
    uom_name = (uom.name or "").strip() if uom else ""
    return qty, uom_name, False


def _sa_short_label(code):
    c = (code or "").strip().upper()
    for pfx, short in _SA_SHORT_PREFIXES:
        if c.startswith(pfx) and (len(c) == 3 or not c[3].isalpha()):
            return short
    return ""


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


def _resolve_order_created_dt(source, shopee_ct=None, tiktok_ct=None, date_order=None, create_date=None):
    """Return actual order placement timestamp: marketplace create_time/date_order for Shopee/TikTok, create_date for manual Odoo."""
    if source == "shopee":
        return shopee_ct or date_order or create_date
    if source == "tiktok":
        return tiktok_ct or date_order or create_date
    return create_date or date_order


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
    pack_deliver_today_date = fields.Date(string="Ngày hẹn giao trong ngày", copy=False, index=True)
    pack_deliver_today_by = fields.Char(string="Người đánh dấu giao hôm nay", copy=False)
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
    pack_updated_at = fields.Datetime(string="Đơn cập nhật SP lúc", copy=False, index=True)
    pack_update_summary = fields.Char(string="Tóm tắt cập nhật SP", copy=False)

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
        Bom = self.env["mrp.bom"].sudo()
        dom = [("active", "=", True)]
        if "is_customer_rnd_bom" in Bom._fields:
            dom.append(("is_customer_rnd_bom", "=", False))
        boms = Bom.search(dom, order="product_id, sequence, id")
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
        dom = [
            "|",
            ("product_id", "=", product.id),
            "&",
            ("product_id", "=", False),
            ("product_tmpl_id", "=", product.product_tmpl_id.id),
            ("active", "=", True),
        ]
        if "is_customer_rnd_bom" in Bom._fields:
            dom.append(("is_customer_rnd_bom", "=", False))
        return Bom.search(dom, order="product_id, sequence, id", limit=1)

    @api.model
    def _is_product_sa_excluded(self, product, sa_settings):
        if not product or not sa_settings:
            return False
        if product.id in sa_settings["excluded_product_ids"]:
            return True
        return self.env["ngminhat.taycat.pack.config"].match_excluded_sku(
            product.default_code,
            sa_settings["excluded_sku_tokens"],
        )

    @api.model
    def _has_allowed_sa_child(self, product, bom_map, allowed_sa_pids, visited):
        """Return True if product has an active BoM containing another configured Sá component."""
        bom = self._find_best_pack_bom(product, bom_map=bom_map)
        if not bom or not bom.bom_line_ids:
            return False
        for line in bom.bom_line_ids:
            comp = line.product_id
            if not comp or (line.product_qty or 0.0) <= 0 or comp.id in visited:
                continue
            if comp.id in allowed_sa_pids:
                return True
        return False

    @api.model
    def _explode_sa_bom(
        self,
        product,
        qty_per_unit=1.0,
        uom=None,
        depth=0,
        visited=None,
        bom_map=None,
        kg_uom=None,
        sa_settings=None,
    ):
        """Explode mrp.bom strictly to leaf configured Sá BoM products with honest BoM/order UoMs.

        True weight UoMs (g/kg/lb/oz/tấn) are converted to kg; non-weight UoMs (Túi, Hộp, cái...)
        preserve their exact Odoo UoM name instead of faking kg or 'phần'.
        """
        if not product or depth > 3:
            return []
        if sa_settings is None:
            sa_settings = self.env["ngminhat.taycat.pack.config"].get_sa_prep_settings()
        if self._is_product_sa_excluded(product, sa_settings):
            return []
        if visited is None:
            visited = set()
        if product.id in visited:
            return []
        visited = visited | {product.id}

        allowed_sa_pids = sa_settings["allowed_sa_product_ids"]
        target_uom = uom or product.uom_id

        # Only stop at product if it is in allowed Sá AND does NOT wrap another allowed Sá child (e.g. CB3KH / SET2100 / KHOK050)
        if product.id in allowed_sa_pids and not self._has_allowed_sa_child(product, bom_map, allowed_sa_pids, visited):
            out_qty, out_uom, is_weight = _format_uom_qty_for_sa(qty_per_unit, target_uom)
            clean_name = re.sub(r"^\[[^\]]*\]\s*", "", product.display_name or product.name or "").strip()
            sku = product.default_code or ""
            return [
                {
                    "sku": sku,
                    "name": clean_name,
                    "short": _sa_short_label(sku),
                    "qty": round(out_qty, 4),
                    "uom": out_uom,
                    "is_weight": is_weight,
                }
            ]

        bom = self._find_best_pack_bom(product, bom_map=bom_map)
        if not bom or not bom.bom_line_ids:
            # No BoM to recurse into: if product itself is in allowed Sá, emit it with its exact UoM
            if product.id in allowed_sa_pids:
                out_qty, out_uom, is_weight = _format_uom_qty_for_sa(qty_per_unit, target_uom)
                clean_name = re.sub(r"^\[[^\]]*\]\s*", "", product.display_name or product.name or "").strip()
                sku = product.default_code or ""
                return [
                    {
                        "sku": sku,
                        "name": clean_name,
                        "short": _sa_short_label(sku),
                        "qty": round(out_qty, 4),
                        "uom": out_uom,
                        "is_weight": is_weight,
                    }
                ]
            return []

        bom_qty = bom.product_qty or 1.0
        bom_uom = bom.product_uom_id or product.uom_id
        # Safe conversion: ONLY convert when exact same UoM OR both are true weight units (avoids broken Tây Cát category factors like Túi 100g = 10kg!)
        if target_uom and bom_uom and target_uom.id == bom_uom.id:
            unit_in_bom = qty_per_unit
        else:
            f_src = _weight_to_kg_factor(target_uom)
            f_dst = _weight_to_kg_factor(bom_uom)
            if f_src is not None and f_dst is not None and f_dst > 0:
                unit_in_bom = qty_per_unit * (f_src / f_dst)
            elif product.id in allowed_sa_pids and f_src is None and f_dst is not None:
                # e.g. XOO0000 ordered as 'Túi 100g' while its BoM is in 'Kg' -> keep honest order UoM!
                out_qty, out_uom, is_weight = _format_uom_qty_for_sa(qty_per_unit, target_uom)
                clean_name = re.sub(r"^\[[^\]]*\]\s*", "", product.display_name or product.name or "").strip()
                sku = product.default_code or ""
                return [
                    {
                        "sku": sku,
                        "name": clean_name,
                        "short": _sa_short_label(sku),
                        "qty": round(out_qty, 4),
                        "uom": out_uom,
                        "is_weight": is_weight,
                    }
                ]
            else:
                unit_in_bom = qty_per_unit
        ratio = unit_in_bom / bom_qty

        agg = {}
        for line in bom.bom_line_ids:
            comp = line.product_id
            if not comp or comp.type == "service" or (line.product_qty or 0.0) <= 0:
                continue
            if self._is_product_sa_excluded(comp, sa_settings):
                continue
            categ_name = (comp.categ_id.complete_name or "").lower()
            if "bao bì" in categ_name:
                continue
            comp_qty = (line.product_qty or 0.0) * ratio
            comp_uom = line.product_uom_id or comp.uom_id

            if comp.id in allowed_sa_pids and not self._has_allowed_sa_child(comp, bom_map, allowed_sa_pids, visited):
                out_qty, out_uom, is_weight = _format_uom_qty_for_sa(comp_qty, comp_uom)
                clean_name = re.sub(r"^\[[^\]]*\]\s*", "", comp.display_name or comp.name or "").strip()
                sku = comp.default_code or ""
                key = (sku or clean_name, out_uom)
                if key not in agg:
                    agg[key] = {
                        "sku": sku,
                        "name": clean_name,
                        "short": _sa_short_label(sku),
                        "qty": 0.0,
                        "uom": out_uom,
                        "is_weight": is_weight,
                    }
                agg[key]["qty"] += out_qty
                continue

            # Only recurse into intermediate finished/combo products — never pierce BTP Oval/Sau cắt/NVL
            if comp.id not in allowed_sa_pids and ("btp" in categ_name or "nvl" in categ_name):
                continue

            sub_parts = self._explode_sa_bom(
                comp,
                qty_per_unit=comp_qty,
                uom=comp_uom,
                depth=depth + 1,
                visited=visited,
                bom_map=bom_map,
                kg_uom=kg_uom,
                sa_settings=sa_settings,
            )
            for p in sub_parts:
                key = (p["sku"] or p["name"], p["uom"])
                if key not in agg:
                    agg[key] = dict(p)
                else:
                    agg[key]["qty"] += p["qty"]

        res = []
        for item in agg.values():
            item["qty"] = round(item["qty"], 4)
            res.append(item)
        return res

    @api.model
    def _get_cached_sa_info(self, product, uom, cache, bom_map=None, kg_uom=None, sa_settings=None):
        if not product:
            return {"excluded": False, "has_bom": False, "parts": []}
        key = (product.id, uom.id if uom else 0)
        if key in cache:
            return cache[key]
        if sa_settings is None:
            sa_settings = self.env["ngminhat.taycat.pack.config"].get_sa_prep_settings()
        excluded = self._is_product_sa_excluded(product, sa_settings)
        parts = (
            []
            if excluded
            else self._explode_sa_bom(
                product,
                qty_per_unit=1.0,
                uom=uom or product.uom_id,
                depth=0,
                bom_map=bom_map,
                kg_uom=kg_uom,
                sa_settings=sa_settings,
            )
        )
        info = {"excluded": excluded, "has_bom": bool(parts), "parts": parts}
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
                   COALESCE((SELECT MAX(write_date)::text FROM product_template), '') || '|' ||
                   COALESCE((
                       SELECT string_agg(key || '=' || COALESCE(value, ''), ';' ORDER BY key)
                       FROM ir_config_parameter
                       WHERE key LIKE 'ngminhat_taycat_packing.%'
                   ), '')
            """
        )
        row = self.env.cr.fetchone()
        return row[0] if row else ""

    @api.model
    def _resolve_sa_catalog_and_names(self, unique_pairs, unique_prod_ids, lang, sa_settings=None):
        db_name = self.env.cr.dbname
        stamp = "v3|" + self._get_sa_bom_stamp()
        unique_uom_ids = sorted({uid for _, uid in unique_pairs if uid})
        with _SA_CATALOG_LOCK:
            entry = _SA_CATALOG_CACHE.get(db_name)
            if not entry or entry.get("stamp") != stamp:
                entry = {"stamp": stamp, "sa": {}, "names": {}, "uoms": {}}
                _SA_CATALOG_CACHE[db_name] = entry
            missing_pairs = [k for k in unique_pairs if k not in entry["sa"]]
            missing_names = [pid for pid in unique_prod_ids if (lang, pid) not in entry["names"]]
            missing_uoms = [uid for uid in unique_uom_ids if (lang, uid) not in entry["uoms"]]
            sa_snapshot = {k: entry["sa"][k] for k in unique_pairs if k in entry["sa"]}
            names_snapshot = {pid: entry["names"][(lang, pid)] for pid in unique_prod_ids if (lang, pid) in entry["names"]}
            uoms_snapshot = {uid: entry["uoms"][(lang, uid)] for uid in unique_uom_ids if (lang, uid) in entry["uoms"]}

        if missing_pairs or missing_names or missing_uoms:
            if sa_settings is None and missing_pairs:
                sa_settings = self.env["ngminhat.taycat.pack.config"].get_sa_prep_settings()
            Product = self.env["product.product"].sudo().with_context(lang=lang)
            Uom = self.env["uom.uom"].sudo().with_context(lang=lang)
            needed_prod_ids = sorted({pid for pid, _ in missing_pairs} | set(missing_names))
            needed_uom_ids = sorted({uid for _, uid in missing_pairs if uid} | set(missing_uoms))
            prods = {p.id: p for p in Product.browse(needed_prod_ids)} if needed_prod_ids else {}
            uoms = {u.id: u for u in Uom.browse(needed_uom_ids)} if needed_uom_ids else {}
            bom_map = self._build_pack_bom_map() if missing_pairs else None
            kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False) if missing_pairs else None

            computed_names = {}
            for pid in missing_names:
                p = prods.get(pid)
                raw = (p.display_name or p.name or "") if p else ""
                computed_names[pid] = re.sub(r"^\[[^\]]*\]\s*", "", raw).strip()

            computed_uoms = {uid: (uoms[uid].name or "").strip() if uoms.get(uid) else "" for uid in missing_uoms}

            computed_sa = {}
            for pid, uid in missing_pairs:
                p = prods.get(pid)
                u = uoms.get(uid) if uid else None
                self._get_cached_sa_info(p, u, computed_sa, bom_map=bom_map, kg_uom=kg_uom, sa_settings=sa_settings)

            with _SA_CATALOG_LOCK:
                cur = _SA_CATALOG_CACHE.get(db_name)
                if cur and cur.get("stamp") == stamp:
                    for pid, cname in computed_names.items():
                        cur["names"][(lang, pid)] = cname
                    for uid, uname in computed_uoms.items():
                        cur["uoms"][(lang, uid)] = uname
                    cur["sa"].update(computed_sa)
            names_snapshot.update(computed_names)
            uoms_snapshot.update(computed_uoms)
            sa_snapshot.update(computed_sa)

        sa_catalog = {
            f"{pid}:{uid}": sa_snapshot.get((pid, uid), {"excluded": False, "has_bom": False, "parts": []})
            for pid, uid in unique_pairs
        }
        return sa_catalog, names_snapshot, uoms_snapshot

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
                    "product_id": l.product_id.id,
                    "sku": l.product_id.default_code or "",
                    "name": clean_name or raw_name,
                    "qty": l.product_uom_qty,
                    "uom": (uom.name or "").strip() if uom else "",
                    "done": 1 if l.pack_done else 0,
                    "lot": l.pack_lot or "",
                    "sa_excluded": sa_info["excluded"],
                    "has_bom": sa_info["has_bom"],
                    "sa_parts": sa_info["parts"],
                }
            )
        source = self._detect_pack_source()
        order_dt = _resolve_order_created_dt(
            source,
            self.shopee_create_time if "shopee_create_time" in self._fields else None,
            self.tiktok_create_time if "tiktok_create_time" in self._fields else None,
            self.date_order,
            self.create_date,
        )
        return {
            "id": self.id,
            "source": source,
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
            "deliver_today_date": self.pack_deliver_today_date.strftime("%Y-%m-%d") if self.pack_deliver_today_date else "",
            "deliver_today_by": self.pack_deliver_today_by or "",
            "status": self.pack_status or "open",
            "created_at": _dt_to_ms(order_dt) or 0,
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
            "updated_at": _dt_to_ms(self.pack_updated_at),
            "update_summary": self.pack_update_summary or "",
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
        has_shopee_ct = "shopee_create_time" in self._fields
        has_tiktok_ct = "tiktok_create_time" in self._fields
        has_mobile = "mobile" in self.env["res.partner"]._fields
        phone_expr = "COALESCE(NULLIF(p.mobile, ''), p.phone, '')" if has_mobile else "COALESCE(p.phone, '')"
        order_type_expr = "COALESCE(so.order_type, '')" if has_order_type else "''"
        sp_ct_expr = "so.shopee_create_time" if has_shopee_ct else "NULL::timestamp"
        tt_ct_expr = "so.tiktok_create_time" if has_tiktok_ct else "NULL::timestamp"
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
        sp_dt_sql = "COALESCE(so.shopee_create_time, so.date_order, so.create_date)" if has_shopee_ct else "COALESCE(so.date_order, so.create_date)"
        tt_dt_sql = "COALESCE(so.tiktok_create_time, so.date_order, so.create_date)" if has_tiktok_ct else "COALESCE(so.date_order, so.create_date)"
        status_sql_sp = f"""
            (
                (COALESCE(so.pack_status, 'open') = 'open' AND {sp_dt_sql} >= %s)
                OR
                (so.pack_status = 'done' AND (
                    so.pack_done_at >= %s OR (so.pack_done_at IS NULL AND {sp_dt_sql} >= %s)
                ))
            )
        """
        status_sql_tt = f"""
            (
                (COALESCE(so.pack_status, 'open') = 'open' AND {tt_dt_sql} >= %s)
                OR
                (so.pack_status = 'done' AND (
                    so.pack_done_at >= %s OR (so.pack_done_at IS NULL AND {tt_dt_sql} >= %s)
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
                       AND {status_sql_sp}
                     ORDER BY COALESCE(so.pack_priority, false) DESC, {sp_dt_sql} DESC, so.id DESC
                     LIMIT 200)
                    UNION ALL
                    (SELECT so.id FROM sale_order so
                     WHERE so.order_type = 'tiktok'
                       AND {tiktok_state_cond}
                       AND {status_sql_tt}
                     ORDER BY COALESCE(so.pack_priority, false) DESC, {tt_dt_sql} DESC, so.id DESC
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
                so.pack_deliver_today_date,
                COALESCE(so.pack_deliver_today_by, '') AS pack_deliver_today_by,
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
                so.pack_updated_at,
                COALESCE(so.pack_update_summary, '') AS pack_update_summary,
                {order_type_expr} AS order_type,
                {sp_ct_expr} AS shopee_create_time,
                {tt_ct_expr} AS tiktok_create_time,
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

        sa_settings = self.env["ngminhat.taycat.pack.config"].get_sa_prep_settings()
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
            sa_catalog, prod_names, uom_names = self._resolve_sa_catalog_and_names(
                unique_pairs,
                unique_prod_ids,
                lang,
                sa_settings=sa_settings,
            )

            lines_by_order = {}
            for lr in line_rows:
                pid = lr["product_id"]
                uid = lr["uom_id"]
                cname = prod_names.get(pid) or re.sub(r"^\[[^\]]*\]\s*", "", lr["line_desc"]).strip() or lr["line_desc"]
                lines_by_order.setdefault(lr["order_id"], []).append(
                    {
                        "id": lr["id"],
                        "order_id": lr["order_id"],
                        "product_id": pid,
                        "sku": lr["sku"],
                        "name": cname,
                        "qty": float(lr["qty"]),
                        "uom": uom_names.get(uid, ""),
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
                order_dt = _resolve_order_created_dt(
                    source,
                    r["shopee_create_time"],
                    r["tiktok_create_time"],
                    r["date_order"],
                    r["create_date"],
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
                        "deliver_today_date": r["pack_deliver_today_date"].strftime("%Y-%m-%d") if r["pack_deliver_today_date"] else "",
                        "deliver_today_by": r["pack_deliver_today_by"] or "",
                        "status": r["pack_status"] or "open",
                        "created_at": _dt_to_ms(order_dt) or 0,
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
                        "updated_at": _dt_to_ms(r["pack_updated_at"]),
                        "update_summary": r["pack_update_summary"] or "",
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
            "pack_settings": {
                "excluded_sku_tokens": sa_settings["excluded_sku_tokens"],
                "excluded_product_ids": sorted(sa_settings["excluded_product_ids"]),
                "excluded_label": ", ".join(sa_settings["excluded_sku_tokens"]) or "ngoại lệ",
            },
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

    def packing_set_deliver_today(self, enabled=True):
        self._check_packing_access()
        valid = self.sudo().filtered(lambda s: not s._is_order_cancelled_for_packing())
        if len(self) == 1 and not valid:
            raise UserError(_("Đơn hàng đã bị hủy, không thể đánh dấu giao trong hôm nay."))
        if enabled:
            today_vn = fields.Date.context_today(self.with_context(tz="Asia/Ho_Chi_Minh"))
            by_name = self.env.user.name
            valid.write({"pack_deliver_today_date": today_vn, "pack_deliver_today_by": by_name})
            date_str = today_vn.strftime("%Y-%m-%d")
        else:
            valid.write({"pack_deliver_today_date": False, "pack_deliver_today_by": ""})
            date_str = ""
            by_name = ""
        return {
            "count": len(valid),
            "deliver_today_date": date_str,
            "deliver_today_by": by_name,
        }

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
                    "pack_updated_at": False,
                    "pack_update_summary": False,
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

    def packing_ack_update(self):
        self.ensure_one()
        self._check_packing_access()
        self.sudo().write({"pack_updated_at": False, "pack_update_summary": False})
        return {"ok": True}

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


def _fmt_pack_qty(val):
    num = float(val or 0.0)
    if abs(num - round(num)) < 1e-6:
        return str(int(round(num)))
    return f"{num:.2f}".rstrip("0").rstrip(".")


class SaleOrderLinePackingExt(models.Model):
    _inherit = "sale.order.line"

    pack_done = fields.Boolean(string="Đã đóng", default=False, copy=False)
    pack_lot = fields.Char(string="Mã lô đóng hàng", default="", copy=False)

    _PACK_TRACKED_FIELDS = frozenset({"product_id", "product_uom_qty", "product_uom", "display_type", "order_id"})

    def _packing_should_track(self):
        ctx = self.env.context
        if ctx.get("skip_pack_change_check") or ctx.get("install_mode") or ctx.get("module"):
            return False
        if "ngminhat.taycat.pack.notification" not in self.env:
            return False
        return True

    @api.model
    def _packing_snapshot_order_lines(self, order):
        """Return dict keyed by product_id -> {name, qty, uom} for packable lines of a sale.order."""
        snap = {}
        for line in order.order_line:
            if line.display_type or not line.product_id or line.product_id.type == "service":
                continue
            qty = float(line.product_uom_qty or 0.0)
            if qty <= 0:
                continue
            pid = line.product_id.id
            clean_name = re.sub(r"^\[[^\]]*\]\s*", "", line.product_id.display_name or line.product_id.name or "").strip()
            uom_name = (line.product_uom.name or "").strip() if line.product_uom else ""
            if pid in snap:
                snap[pid]["qty"] += qty
            else:
                snap[pid] = {
                    "name": clean_name or line.product_id.name or "",
                    "qty": qty,
                    "uom": uom_name,
                }
        return snap

    @api.model
    def _packing_diff_summary(self, before_map, after_map):
        """Build a concise Vietnamese diff summary for added/removed/changed order lines."""
        parts = []
        all_pids = list(dict.fromkeys(list(before_map.keys()) + list(after_map.keys())))
        for pid in all_pids:
            b = before_map.get(pid)
            a = after_map.get(pid)
            if not b and a:
                parts.append(f"Thêm {_fmt_pack_qty(a['qty'])} {a['uom']} {a['name']}".replace("  ", " "))
            elif b and not a:
                parts.append(f"Bớt {_fmt_pack_qty(b['qty'])} {b['uom']} {b['name']}".replace("  ", " "))
            elif b and a and abs(b["qty"] - a["qty"]) > 1e-6:
                parts.append(f"Sửa {a['name']}: {_fmt_pack_qty(b['qty'])} → {_fmt_pack_qty(a['qty'])}")
        if not parts:
            return ""
        if len(parts) > 4:
            return "; ".join(parts[:4]) + f" và {len(parts) - 4} SP khác"
        return "; ".join(parts)

    @api.model
    def _packing_capture_orders(self, order_ids):
        if not order_ids or not self._packing_should_track():
            return
        store = self.env.cr.precommit.data.setdefault("taycat_pack_before_lines", {})
        SaleOrder = self.env["sale.order"].sudo()
        unique_ids = {int(oid) for oid in order_ids if oid and int(oid) not in store}
        if not unique_ids:
            return
        for order in SaleOrder.browse(list(unique_ids)).exists():
            if order._detect_pack_source() != "odoo":
                continue
            store[order.id] = self._packing_snapshot_order_lines(order)
        if store and not self.env.cr.precommit.data.get("taycat_pack_flush_registered"):
            self.env.cr.precommit.data["taycat_pack_flush_registered"] = True
            self.env.cr.precommit.add(self._packing_flush_line_changes)

    @api.model
    def _packing_flush_line_changes(self):
        cr = self.env.cr
        if cr.closed:
            return
        store = cr.precommit.data.pop("taycat_pack_before_lines", None) or {}
        cr.precommit.data.pop("taycat_pack_flush_registered", None)
        if not store:
            return
        try:
            ICP = self.env["ir.config_parameter"].sudo()
            states_raw = ICP.get_param("ngminhat_taycat_packing.states", "draft,sent")
            odoo_states_raw = ICP.get_param("ngminhat_taycat_packing.odoo_states", states_raw)
            odoo_states = {s.strip() for s in odoo_states_raw.split(",") if s.strip()} or {"draft", "sent"}

            SaleOrder = self.env["sale.order"].sudo().with_context(skip_pack_change_check=True)
            PackNotif = self.env["ngminhat.taycat.pack.notification"].sudo()
            now_dt = fields.Datetime.now()

            for order_id, before_map in store.items():
                # Skip brand-new orders (they trigger "new order" alert instead of "updated").
                if not before_map:
                    continue
                order = SaleOrder.browse(order_id).exists()
                if not order:
                    continue
                if order._detect_pack_source() != "odoo":
                    continue
                if order.pack_status == "hidden" or order._is_order_cancelled_for_packing():
                    continue
                if order.state not in odoo_states:
                    continue

                after_map = self._packing_snapshot_order_lines(order)
                summary = self._packing_diff_summary(before_map, after_map)
                if not summary:
                    continue

                order.write(
                    {
                        "pack_updated_at": now_dt,
                        "pack_update_summary": summary[:250],
                    }
                )
                customer_name = order.partner_id.name or "Khách lẻ"
                PackNotif.create(
                    {
                        "notif_type": "order_updated",
                        "sale_order_id": order.id,
                        "order_label": order.name,
                        "customer": customer_name,
                        "manager_id": self.env.user.id,
                        "manager_name": self.env.user.name,
                        "message": f"Đơn {customer_name} ({order.name}) vừa cập nhật: {summary}",
                        "created_at_dt": now_dt,
                    }
                )
        except Exception as exc:
            _logger.warning("Failed to record packing order line update notification: %s", exc)

    @api.model_create_multi
    def create(self, vals_list):
        if self._packing_should_track():
            oids = [v.get("order_id") for v in vals_list if v.get("order_id")]
            if oids:
                self._packing_capture_orders(oids)
        return super().create(vals_list)

    def write(self, vals):
        if self._packing_should_track() and (self._PACK_TRACKED_FIELDS & set(vals.keys())):
            oids = self.mapped("order_id").ids
            if vals.get("order_id"):
                oids.append(vals["order_id"])
            self._packing_capture_orders(oids)
        return super().write(vals)

    def unlink(self):
        if self._packing_should_track():
            self._packing_capture_orders(self.mapped("order_id").ids)
        return super().unlink()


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
    sale_order_id = fields.Many2one("sale.order", string="Đơn hàng", ondelete="set null", index=True)
    order_label = fields.Char(string="Mã đơn")
    customer = fields.Char(string="Khách hàng")
    manager_id = fields.Many2one("res.users", string="Người nhắc")
    manager_name = fields.Char(string="Tên người nhắc")
    message = fields.Char(string="Nội dung", required=True)
    created_at_dt = fields.Datetime(string="Thời gian", default=fields.Datetime.now, index=True)

    @api.model
    def send_test_notification(self):
        user = self.env.user
        if not (user.has_group("base.group_system") or user.has_group("ngminhat_taycat_packing.group_packing_admin")):
            raise AccessError(_("Chỉ tài khoản Admin mới có quyền gửi thông báo kiểm tra."))
        now_dt = fields.Datetime.now()
        now_vn = fields.Datetime.context_timestamp(self.with_context(tz="Asia/Ho_Chi_Minh"), now_dt)
        time_str = now_vn.strftime("%H:%M:%S")
        msg = f"Thông báo test từ {user.name} lúc {time_str}. Test thông báo, giọng đọc"
        rec = self.sudo().create(
            {
                "notif_type": "test_broadcast",
                "order_label": "TEST",
                "customer": "Kiểm tra hệ thống",
                "manager_id": user.id,
                "manager_name": user.name,
                "message": msg,
                "created_at_dt": now_dt,
            }
        )
        return {"id": rec.id, "message": msg}

    @api.model
    def get_alert_poll_state(self, since_ms=0):
        """Lightweight global poll endpoint for packing alerts across all Odoo screens."""
        user = self.env.user
        allowed = (
            user.has_group("base.group_system")
            or user.has_group("ngminhat_taycat_packing.group_packing_admin")
            or user.has_group("ngminhat_taycat_packing.group_packing_manager")
            or user.has_group("ngminhat_taycat_packing.group_packing_user")
        )
        if not allowed:
            return {"allowed": False, "user_id": user.id, "open_orders": [], "notifications": []}

        ICP = self.env["ir.config_parameter"].sudo()
        states_raw = ICP.get_param("ngminhat_taycat_packing.states", "draft,sent")
        states = [s.strip() for s in states_raw.split(",") if s.strip()] or ["draft", "sent"]
        odoo_states_raw = ICP.get_param("ngminhat_taycat_packing.odoo_states", states_raw)
        odoo_states = [s.strip() for s in odoo_states_raw.split(",") if s.strip()] or states
        open_days = int(ICP.get_param("ngminhat_taycat_packing.open_days", "30") or 30)
        open_since = fields.Datetime.now() - timedelta(days=open_days)

        SaleOrder = self.env["sale.order"]
        has_order_type = "order_type" in SaleOrder._fields
        has_shopee_ct = "shopee_create_time" in SaleOrder._fields
        has_tiktok_ct = "tiktok_create_time" in SaleOrder._fields
        has_shopee_status = "shopee_order_status" in SaleOrder._fields
        has_tiktok_status = "tiktok_order_status" in SaleOrder._fields

        sp_dt = "COALESCE(so.shopee_create_time, so.date_order, so.create_date)" if has_shopee_ct else "COALESCE(so.date_order, so.create_date)"
        tt_dt = "COALESCE(so.tiktok_create_time, so.date_order, so.create_date)" if has_tiktok_ct else "COALESCE(so.date_order, so.create_date)"
        sp_cancel = "AND COALESCE(so.shopee_order_status, '') NOT IN ('CANCELLED', 'IN_CANCEL')" if has_shopee_status else ""
        tt_cancel = "AND COALESCE(so.tiktok_order_status, '') <> 'CANCELLED'" if has_tiktok_status else ""

        cr = self.env.cr
        if has_order_type:
            cr.execute(
                f"""
                SELECT so.id, so.name, COALESCE(p.name, '') AS customer, COALESCE(so.order_type, 'odoo') AS source
                FROM sale_order so
                LEFT JOIN res_partner p ON p.id = so.partner_id
                WHERE COALESCE(so.pack_status, 'open') = 'open'
                  AND so.state <> 'cancel'
                  AND (
                    ((so.order_type = 'odoo' OR so.order_type IS NULL) AND so.state = ANY(%s) AND so.create_date >= %s)
                    OR (so.order_type = 'shopee' AND so.state = ANY(%s) {sp_cancel} AND {sp_dt} >= %s)
                    OR (so.order_type = 'tiktok' AND so.state = ANY(%s) {tt_cancel} AND {tt_dt} >= %s)
                  )
                ORDER BY so.id DESC
                LIMIT 300
                """,
                (odoo_states, open_since, states, open_since, states, open_since),
            )
        else:
            cr.execute(
                """
                SELECT so.id, so.name, COALESCE(p.name, '') AS customer, 'odoo' AS source
                FROM sale_order so
                LEFT JOIN res_partner p ON p.id = so.partner_id
                WHERE COALESCE(so.pack_status, 'open') = 'open'
                  AND so.state = ANY(%s)
                  AND so.create_date >= %s
                ORDER BY so.id DESC
                LIMIT 300
                """,
                (states, open_since),
            )
        open_orders = cr.dictfetchall()
        notifications = self.get_recent_notifications(since_ms=since_ms)
        return {
            "allowed": True,
            "user_id": user.id,
            "open_orders": open_orders,
            "notifications": notifications,
        }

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
