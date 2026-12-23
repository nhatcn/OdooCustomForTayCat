# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.tools import format_datetime

MAX_NODES_SAFETY = 250
MAX_DEPTH_ALL = 12


class SaleOrderTraceabilityExt(models.Model):
    _inherit = "sale.order"

    def action_open_traceability_mindmap(self):
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "stock_report_generic",
            "name": _("Truy xuất nguồn gốc - %s", self.name),
            "context": {
                "active_id": self.id,
                "active_model": "sale.order",
                "default_view": "mindmap",
                "url": "/stock/output_format/stock?active_id=:active_id&active_model=:active_model",
            },
        }


class MrpStockReportMindmap(models.TransientModel):
    _inherit = "stock.traceability.report"

    # ------------------------------------------------------------------
    # Support sale.order in standard Odoo table traceability as well
    # ------------------------------------------------------------------
    @api.model
    def get_lines(self, line_id=False, **kw):
        context = dict(self.env.context)
        model = kw and kw.get("model_name") or context.get("model")
        rec_id = kw and kw.get("model_id") or context.get("active_id")
        level = kw and kw.get("level") or 1
        if rec_id and model == "sale.order" and not line_id:
            so = self.env["sale.order"].browse(int(rec_id)).exists()
            lines = self.env["stock.move.line"]
            if so:
                pickings = so.picking_ids.filtered(
                    lambda p: p.state == "done" and p.picking_type_id.code == "outgoing"
                )
                all_lines = pickings.move_ids.move_line_ids.filtered(lambda m: m.state == "done")
                lot_lines = all_lines.filtered(lambda m: m.lot_id)
                lines = lot_lines or all_lines
            move_line_vals = self._lines(line_id, model_id=rec_id, model=model, level=level, move_lines=lines)
            final_vals = sorted(move_line_vals, key=lambda v: v["date"], reverse=True)
            return self._final_vals_to_lines(final_vals, level)
        return super().get_lines(line_id=line_id, **kw)

    # ------------------------------------------------------------------
    # Mind Map tree API
    # ------------------------------------------------------------------
    def _mm_fmt_qty(self, ml):
        uom_from = ml.product_uom_id
        uom_to = ml.product_id.uom_id
        qty = uom_from._compute_quantity(ml.quantity, uom_to, rounding_method="HALF-UP") if uom_from and uom_to else ml.quantity
        if abs(qty - round(qty)) < 1e-6:
            qty_str = f"{int(round(qty)):,}".replace(",", ".")
        else:
            qty_str = f"{qty:,.3f}".rstrip("0").rstrip(".").replace(",", "X").replace(".", ",").replace("X", ".")
        return f"{qty_str} {uom_to.name or ''}".strip()

    def _mm_fmt_dt(self, dt):
        if not dt:
            return ""
        try:
            dt_vn = fields.Datetime.context_timestamp(self.with_context(tz="Asia/Ho_Chi_Minh"), dt)
            return dt_vn.strftime("%d/%m/%Y %H:%M")
        except Exception:
            return format_datetime(self.env, dt, tz=False, dt_format=False) or ""

    def _mm_classify_move_line(self, ml):
        move = ml.move_id
        picking = ml.picking_id or move.picking_id
        if move.production_id:
            return "mo", "Lệnh SX", "mrp.production", move.production_id.id, move.production_id.name
        if move.raw_material_production_id:
            return "mo_raw", "Tiêu thụ SX", "mrp.production", move.raw_material_production_id.id, move.raw_material_production_id.name
        if picking:
            code = picking.picking_type_id.code
            if code == "incoming":
                return "receipt", "Phiếu nhập", "stock.picking", picking.id, picking.name
            if code == "outgoing":
                return "delivery", "Phiếu giao", "stock.picking", picking.id, picking.name
            return "internal", "Điều chuyển", "stock.picking", picking.id, picking.name
        if move.is_inventory:
            return "adjustment", "Kiểm kê", "stock.move", move.id, "Điều chỉnh tồn kho"
        if move.scrapped and move.scrap_id:
            return "scrap", "Hủy / Phế", "stock.scrap", move.scrap_id.id, move.scrap_id.name
        return "move", "Dịch chuyển", "stock.move", move.id, move.reference or "Dịch chuyển kho"

    def _mm_child_move_lines(self, ml):
        # 1. Check MRP linked lines (finished -> consumed raw materials)
        linked, _is_used = self._get_linked_move_lines(ml)
        if linked:
            return linked.sorted(key=lambda m: (m.date or fields.Datetime.now(), m.id), reverse=True)
        # 2. Fall back to upstream stock moves matching product + lot
        upstream = self._get_move_lines(ml)
        if upstream:
            return upstream.sorted(key=lambda m: (m.date or fields.Datetime.now(), m.id), reverse=True)
        return self.env["stock.move.line"]

    def _mm_build_move_node(self, ml, depth, max_depth, ancestors, state):
        kind, badge, res_model, res_id, title = self._mm_classify_move_line(ml)
        partner_name = ""
        picking = ml.picking_id or ml.move_id.picking_id
        if picking and picking.partner_id:
            partner_name = picking.partner_id.name
        route_str = f"{ml.location_id.name or ''} → {ml.location_dest_id.name or ''}".strip(" →")
        dt_str = self._mm_fmt_dt(ml.move_id.date or ml.date)
        qty_str = self._mm_fmt_qty(ml)

        node_key = f"ml_{ml.id}_{depth}_{state['count']}"
        state["count"] += 1
        if depth > state["max_depth_seen"]:
            state["max_depth_seen"] = depth

        node = {
            "key": node_key,
            "kind": kind,
            "badge": badge,
            "title": title,
            "subtitle": ml.product_id.display_name or "",
            "partner": partner_name,
            "qty": qty_str,
            "date": dt_str,
            "route": route_str,
            "lot_id": ml.lot_id.id if ml.lot_id else False,
            "lot_name": ml.lot_id.name if ml.lot_id else "",
            "res_model": res_model,
            "res_id": res_id,
            "model": "stock.move.line",
            "model_id": ml.id,
            "depth": depth,
            "has_more": False,
            "is_expanded": False,
            "children": [],
        }

        if ml.id in ancestors:
            return node

        # Only fetch upstream children if we still have budget to check/expand
        children_mls = self._mm_child_move_lines(ml).filtered(lambda c: c.id not in ancestors)
        if not children_mls:
            return node

        if depth >= max_depth or state["count"] >= MAX_NODES_SAFETY:
            node["has_more"] = True
            if state["count"] >= MAX_NODES_SAFETY:
                state["truncated"] = True
            return node

        next_ancestors = ancestors | {ml.id}
        children_nodes = []
        for c_ml in children_mls:
            if state["count"] >= MAX_NODES_SAFETY:
                node["has_more"] = True
                state["truncated"] = True
                break
            children_nodes.append(
                self._mm_build_move_node(c_ml, depth + 1, max_depth, next_ancestors, state)
            )
        node["children"] = children_nodes
        node["is_expanded"] = bool(children_nodes)
        return node

    def _mm_root_and_first_lines(self, model, rec_id, lot_name=False):
        MoveLine = self.env["stock.move.line"]
        if model == "sale.order":
            so = self.env["sale.order"].browse(int(rec_id)).exists()
            if not so:
                return None, MoveLine
            pickings = so.picking_ids.filtered(
                lambda p: p.state == "done" and p.picking_type_id.code == "outgoing"
            )
            all_lines = pickings.move_ids.move_line_ids.filtered(lambda m: m.state == "done")
            lot_lines = all_lines.filtered(lambda m: m.lot_id)
            root = {
                "key": f"root_so_{so.id}",
                "kind": "sale_order",
                "badge": "Đơn bán",
                "title": so.name,
                "subtitle": so.partner_id.name or "Khách lẻ",
                "partner": "",
                "qty": f"{len(pickings)} phiếu giao",
                "date": self._mm_fmt_dt(so.date_order or so.create_date),
                "route": "",
                "lot_id": False,
                "lot_name": "",
                "res_model": "sale.order",
                "res_id": so.id,
                "model": "sale.order",
                "model_id": so.id,
                "depth": 0,
            }
            return root, (lot_lines or all_lines).sorted(key=lambda m: (m.date or fields.Datetime.now(), m.id), reverse=True)

        if model == "stock.picking":
            pk = self.env["stock.picking"].browse(int(rec_id)).exists()
            if not pk:
                return None, MoveLine
            code = pk.picking_type_id.code
            kind = "receipt" if code == "incoming" else ("delivery" if code == "outgoing" else "internal")
            badge = "Phiếu nhập" if code == "incoming" else ("Phiếu giao" if code == "outgoing" else "Điều chuyển")
            all_lines = pk.move_ids.move_line_ids.filtered(lambda m: m.state == "done")
            lot_lines = all_lines.filtered(lambda m: m.lot_id)
            root = {
                "key": f"root_pk_{pk.id}",
                "kind": kind,
                "badge": badge,
                "title": pk.name,
                "subtitle": pk.partner_id.name or pk.origin or "",
                "partner": "",
                "qty": f"{len(lot_lines or all_lines)} dòng",
                "date": self._mm_fmt_dt(pk.date_done or pk.scheduled_date),
                "route": f"{pk.location_id.name or ''} → {pk.location_dest_id.name or ''}".strip(" →"),
                "lot_id": False,
                "lot_name": "",
                "res_model": "stock.picking",
                "res_id": pk.id,
                "model": "stock.picking",
                "model_id": pk.id,
                "depth": 0,
            }
            return root, (lot_lines or all_lines).sorted(key=lambda m: (m.date or fields.Datetime.now(), m.id), reverse=True)

        if model == "mrp.production":
            mo = self.env["mrp.production"].browse(int(rec_id)).exists()
            if not mo:
                return None, MoveLine
            lines = mo.move_finished_ids.mapped("move_line_ids").filtered(lambda m: m.state == "done")
            if not lines:
                lines = mo.move_raw_ids.mapped("move_line_ids").filtered(lambda m: m.state == "done")
            root = {
                "key": f"root_mo_{mo.id}",
                "kind": "mo",
                "badge": "Lệnh SX",
                "title": mo.name,
                "subtitle": mo.product_id.display_name or "",
                "partner": "",
                "qty": f"{mo.qty_produced or mo.product_qty:g} {mo.product_uom_id.name or ''}".strip(),
                "date": self._mm_fmt_dt(mo.date_finished or mo.date_start),
                "route": "",
                "lot_id": mo.lot_producing_id.id if mo.lot_producing_id else False,
                "lot_name": mo.lot_producing_id.name if mo.lot_producing_id else "",
                "res_model": "mrp.production",
                "res_id": mo.id,
                "model": "mrp.production",
                "model_id": mo.id,
                "depth": 0,
            }
            return root, lines.sorted(key=lambda m: (m.date or fields.Datetime.now(), m.id), reverse=True)

        if model == "stock.lot":
            lot = self.env["stock.lot"].browse(int(rec_id)).exists()
            if not lot:
                return None, MoveLine
            lines = MoveLine.search([("lot_id", "=", lot.id), ("state", "=", "done")], order="date desc, id desc")
            root = {
                "key": f"root_lot_{lot.id}",
                "kind": "lot",
                "badge": "Lô / Serial",
                "title": lot.name,
                "subtitle": lot.product_id.display_name or "",
                "partner": "",
                "qty": f"{len(lines)} dịch chuyển",
                "date": self._mm_fmt_dt(lot.create_date),
                "route": "",
                "lot_id": lot.id,
                "lot_name": lot.name,
                "res_model": "stock.lot",
                "res_id": lot.id,
                "model": "stock.lot",
                "model_id": lot.id,
                "depth": 0,
            }
            return root, lines

        if model == "stock.move.line":
            ml = MoveLine.browse(int(rec_id)).exists()
            if not ml:
                return None, MoveLine
            kind, badge, res_model, res_id, title = self._mm_classify_move_line(ml)
            root = {
                "key": f"root_ml_{ml.id}",
                "kind": kind,
                "badge": badge,
                "title": title,
                "subtitle": ml.product_id.display_name or "",
                "partner": "",
                "qty": self._mm_fmt_qty(ml),
                "date": self._mm_fmt_dt(ml.move_id.date or ml.date),
                "route": f"{ml.location_id.name or ''} → {ml.location_dest_id.name or ''}".strip(" →"),
                "lot_id": ml.lot_id.id if ml.lot_id else False,
                "lot_name": ml.lot_id.name if ml.lot_id else "",
                "res_model": res_model,
                "res_id": res_id,
                "model": "stock.move.line",
                "model_id": ml.id,
                "depth": 0,
            }
            return root, self._mm_child_move_lines(ml)

        return None, MoveLine

    @api.model
    def get_mindmap_tree(self, given_context=None, max_depth=3):
        ctx = dict(given_context or self.env.context)
        model = ctx.get("model") or ctx.get("active_model")
        rec_id = ctx.get("active_id")
        lot_name = ctx.get("lot_name") or False

        # max_depth == 0 or None means "expand all" (capped safely at MAX_DEPTH_ALL)
        if not max_depth or int(max_depth) <= 0:
            eff_depth = MAX_DEPTH_ALL
            applied_depth = 0
        else:
            eff_depth = min(max(1, int(max_depth)), MAX_DEPTH_ALL)
            applied_depth = eff_depth

        if not model or not rec_id:
            return {"root": None, "stats": {"total_nodes": 0, "max_depth_seen": 0, "truncated": False, "applied_depth": applied_depth}}

        root, first_lines = self._mm_root_and_first_lines(model, rec_id, lot_name=lot_name)
        if not root:
            return {"root": None, "stats": {"total_nodes": 0, "max_depth_seen": 0, "truncated": False, "applied_depth": applied_depth}}

        state = {"count": 1, "max_depth_seen": 0, "truncated": False}
        ancestors = {int(rec_id)} if model == "stock.move.line" else set()
        children = []
        for ml in first_lines:
            if state["count"] >= MAX_NODES_SAFETY:
                root["has_more"] = True
                state["truncated"] = True
                break
            children.append(
                self._mm_build_move_node(ml, 1, eff_depth, ancestors, state)
            )
        root["children"] = children
        root["has_more"] = root.get("has_more", False)
        root["is_expanded"] = bool(children)

        return {
            "root": root,
            "stats": {
                "total_nodes": state["count"],
                "max_depth_seen": state["max_depth_seen"],
                "truncated": state["truncated"],
                "applied_depth": applied_depth,
            },
        }

    @api.model
    def get_mindmap_children(self, model_name, model_id, depth=1, ancestor_ids=None):
        """Lazy-load direct children of a single collapsed mind map node."""
        if model_name != "stock.move.line" or not model_id:
            return []
        ml = self.env["stock.move.line"].browse(int(model_id)).exists()
        if not ml:
            return []
        ancestors = {int(x) for x in (ancestor_ids or [])}
        ancestors.add(ml.id)
        state = {"count": 0, "max_depth_seen": int(depth), "truncated": False}
        next_mls = self._mm_child_move_lines(ml).filtered(lambda c: c.id not in ancestors)
        result = []
        for c_ml in next_mls[:50]:
            result.append(
                self._mm_build_move_node(c_ml, int(depth) + 1, int(depth) + 1, ancestors, state)
            )
        return result
