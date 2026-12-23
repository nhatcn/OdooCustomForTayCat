# -*- coding: utf-8 -*-
import json
from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.tools import float_compare


TRACKED_BOM_HEADER_FIELDS = {
    "code": "Mã tham chiếu BoM",
    "product_qty": "Sản lượng mẻ",
    "product_uom_id": "ĐVT mẻ",
    "type": "Loại BoM",
    "active": "Trạng thái hoạt động",
    "produce_delay": "Thời gian SX (ngày)",
    "days_to_prepare_mo": "Ngày chuẩn bị MO",
}


class MrpBomPlm(models.Model):
    _inherit = "mrp.bom"

    version = fields.Integer("Số phiên bản", default=1, copy=False, index=True)
    version_label = fields.Char("Phiên bản", compute="_compute_version_label", store=True, index=True)
    previous_bom_id = fields.Many2one("mrp.bom", string="Phiên bản trước", copy=False, ondelete="set null")
    plm_state = fields.Selection(
        [
            ("active", "Đang áp dụng"),
            ("draft_eco", "Bản nháp ECO"),
            ("obsolete", "Phiên bản cũ"),
        ],
        string="Trạng thái phiên bản",
        default="active",
        copy=False,
        index=True,
    )
    version_date = fields.Datetime("Ngày cập nhật phiên bản", default=fields.Datetime.now, copy=False)
    last_change_user_id = fields.Many2one("res.users", string="Cập nhật lần cuối bởi", copy=False)
    last_change_summary = fields.Char("Tóm tắt thay đổi gần nhất", copy=False)

    eco_ids = fields.One2many("ngminhat.taycat.plm.eco", "bom_id", string="Các phiếu ECO")
    history_ids = fields.One2many("ngminhat.taycat.plm.bom.history", "bom_id", string="Lịch sử thay đổi")
    eco_count = fields.Integer("Số ECO", compute="_compute_plm_counts")
    history_count = fields.Integer("Lịch sử", compute="_compute_plm_counts")
    version_count = fields.Integer("Tổng số phiên bản", compute="_compute_plm_counts")

    @api.depends("version")
    def _compute_version_label(self):
        for bom in self:
            bom.version_label = f"v{bom.version or 1}"

    def _compute_plm_counts(self):
        Eco = self.env["ngminhat.taycat.plm.eco"].sudo()
        History = self.env["ngminhat.taycat.plm.bom.history"].sudo()
        BomAll = self.env["mrp.bom"].sudo().with_context(active_test=False)
        for bom in self:
            bom.eco_count = Eco.search_count(["|", ("bom_id", "=", bom.id), ("new_bom_id", "=", bom.id)])
            bom.history_count = History.search_count([("bom_id", "=", bom.id)])
            dom = [("product_tmpl_id", "=", bom.product_tmpl_id.id)]
            if bom.product_id:
                dom.append(("product_id", "=", bom.product_id.id))
            bom.version_count = BomAll.search_count(dom) if bom.product_tmpl_id else 1

    def _get_next_plm_version(self):
        self.ensure_one()
        dom = [("product_tmpl_id", "=", self.product_tmpl_id.id)]
        if self.product_id:
            dom.append(("product_id", "=", self.product_id.id))
        else:
            dom.append(("product_id", "=", False))
        latest = self.env["mrp.bom"].sudo().with_context(active_test=False).search(dom, order="version desc, id desc", limit=1)
        return (latest.version if latest and latest.version else (self.version or 1)) + 1

    def _build_plm_snapshot(self):
        self.ensure_one()
        return {
            "bom_id": self.id,
            "version": self.version_label,
            "code": self.code or "",
            "product": self.product_tmpl_id.display_name,
            "product_variant": self.product_id.display_name if self.product_id else "",
            "product_qty": self.product_qty,
            "product_uom": self.product_uom_id.name if self.product_uom_id else "",
            "type": self.type,
            "components": [
                {
                    "product_id": ln.product_id.id,
                    "code": ln.product_id.default_code or "",
                    "name": ln.product_id.display_name,
                    "qty": ln.product_qty,
                    "uom": ln.product_uom_id.name if ln.product_uom_id else "",
                    "operation": ln.operation_id.name if ln.operation_id else "",
                }
                for ln in self.bom_line_ids
            ],
            "byproducts": [
                {
                    "product_id": bp.product_id.id,
                    "name": bp.product_id.display_name,
                    "qty": bp.product_qty,
                    "uom": bp.product_uom_id.name if bp.product_uom_id else "",
                }
                for bp in self.byproduct_ids
            ],
        }

    def _format_header_val(self, fname, val):
        if fname == "product_uom_id":
            return val.name if val else ""
        if fname == "type":
            return dict(self._fields["type"].selection).get(val, val or "")
        if fname == "active":
            return "Đang hoạt động" if val else "Đã lưu trữ"
        if isinstance(val, float):
            return f"{val:g}"
        return str(val or "(trống)")

    def write(self, vals):
        if self.env.context.get("skip_plm_audit"):
            return super().write(vals)

        tracked_keys = [k for k in vals if k in TRACKED_BOM_HEADER_FIELDS]
        before = {}
        if tracked_keys:
            for bom in self:
                if bom.plm_state == "draft_eco":
                    continue
                before[bom.id] = {k: bom[k] for k in tracked_keys}

        res = super().write(vals)

        if before:
            History = self.env["ngminhat.taycat.plm.bom.history"].sudo()
            now = fields.Datetime.now()
            for bom in self:
                old_map = before.get(bom.id)
                if not old_map:
                    continue
                changes = []
                for k, old_val in old_map.items():
                    new_val = bom[k]
                    if k == "product_qty" and float_compare(old_val or 0.0, new_val or 0.0, precision_digits=4) == 0:
                        continue
                    if old_val == new_val:
                        continue
                    label = TRACKED_BOM_HEADER_FIELDS[k]
                    old_txt = bom._format_header_val(k, old_val)
                    new_txt = bom._format_header_val(k, new_val)
                    changes.append((label, old_txt, new_txt))
                if changes:
                    summary = "; ".join(f"{lb}: {ov} → {nv}" for lb, ov, nv in changes)
                    History.create(
                        {
                            "bom_id": bom.id,
                            "product_tmpl_id": bom.product_tmpl_id.id,
                            "source": "direct",
                            "change_type": "header_update",
                            "version_label": bom.version_label,
                            "summary": summary[:250],
                            "old_value": "; ".join(ov for _, ov, _ in changes)[:250],
                            "new_value": "; ".join(nv for _, _, nv in changes)[:250],
                            "detail": "\n".join(f"• {lb}: {ov} → {nv}" for lb, ov, nv in changes),
                            "user_id": self.env.user.id,
                            "change_date": now,
                        }
                    )
                    bom.with_context(skip_plm_audit=True).write(
                        {
                            "version_date": now,
                            "last_change_user_id": self.env.user.id,
                            "last_change_summary": summary[:250],
                        }
                    )
                    bom.message_post(
                        body=Markup("<b>[Phiên bản] Sửa trực tiếp %s:</b><br/>%s")
                        % (escape(bom.version_label), escape(summary))
                    )
        return res

    def action_create_eco(self):
        self.ensure_one()
        eco = self.env["ngminhat.taycat.plm.eco"].create(
            {
                "name": _("Cập nhật BoM %s (%s → v%s)", self.product_tmpl_id.display_name, self.version_label, self._get_next_plm_version()),
                "product_tmpl_id": self.product_tmpl_id.id,
                "bom_id": self.id,
            }
        )
        eco.action_start_revision()
        return {
            "type": "ir.actions.act_window",
            "name": _("ECO %s", eco.code),
            "res_model": "ngminhat.taycat.plm.eco",
            "res_id": eco.id,
            "view_mode": "form",
        }

    def action_snapshot_version(self):
        History = self.env["ngminhat.taycat.plm.bom.history"].sudo()
        now = fields.Datetime.now()
        for bom in self:
            snap = bom._build_plm_snapshot()
            comp_lines = [f"• {c['name']}: {c['qty']:g} {c['uom']}" for c in snap["components"]]
            summary = _("Lưu mốc %s (%s thành phần, mẻ %g %s)", bom.version_label, len(comp_lines), bom.product_qty, bom.product_uom_id.name or "")
            History.create(
                {
                    "bom_id": bom.id,
                    "product_tmpl_id": bom.product_tmpl_id.id,
                    "source": "snapshot",
                    "change_type": "snapshot",
                    "version_label": bom.version_label,
                    "summary": summary,
                    "detail": "\n".join(comp_lines) or "Chưa có thành phần.",
                    "snapshot_json": json.dumps(snap, ensure_ascii=False, indent=2),
                    "user_id": self.env.user.id,
                    "change_date": now,
                }
            )
            bom.with_context(skip_plm_audit=True).write(
                {
                    "version_date": now,
                    "last_change_user_id": self.env.user.id,
                    "last_change_summary": summary,
                }
            )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Phiên bản BoM"), "message": _("Đã lưu mốc phiên bản BoM thành công."), "type": "success", "sticky": False},
        }

    def action_view_plm_ecos(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("ECO của %s", self.product_tmpl_id.display_name),
            "res_model": "ngminhat.taycat.plm.eco",
            "view_mode": "list,kanban,form",
            "domain": ["|", ("bom_id", "=", self.id), ("new_bom_id", "=", self.id)],
            "context": {"default_product_tmpl_id": self.product_tmpl_id.id, "default_bom_id": self.id},
        }

    def action_view_plm_history(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Lịch sử thay đổi %s (%s)", self.product_tmpl_id.display_name, self.version_label),
            "res_model": "ngminhat.taycat.plm.bom.history",
            "view_mode": "list,form",
            "domain": [("bom_id", "=", self.id)],
        }

    def action_view_plm_versions(self):
        self.ensure_one()
        dom = [("product_tmpl_id", "=", self.product_tmpl_id.id)]
        if self.product_id:
            dom.append(("product_id", "=", self.product_id.id))
        return {
            "type": "ir.actions.act_window",
            "name": _("Các phiên bản BoM - %s", self.product_tmpl_id.display_name),
            "res_model": "mrp.bom",
            "view_mode": "list,form",
            "domain": dom,
            "context": {"active_test": False},
        }


class MrpBomLinePlm(models.Model):
    _inherit = "mrp.bom.line"

    def _log_plm_line_event(self, bom, change_type, product, summary, old_val="", new_val=""):
        if not bom or bom.plm_state == "draft_eco":
            return
        now = fields.Datetime.now()
        self.env["ngminhat.taycat.plm.bom.history"].sudo().create(
            {
                "bom_id": bom.id,
                "product_tmpl_id": bom.product_tmpl_id.id,
                "source": "direct",
                "change_type": change_type,
                "version_label": bom.version_label,
                "product_id": product.id if product else False,
                "summary": summary[:250],
                "old_value": old_val[:250] if old_val else False,
                "new_value": new_val[:250] if new_val else False,
                "detail": summary,
                "user_id": self.env.user.id,
                "change_date": now,
            }
        )
        bom.with_context(skip_plm_audit=True).write(
            {
                "version_date": now,
                "last_change_user_id": self.env.user.id,
                "last_change_summary": summary[:250],
            }
        )
        bom.message_post(body=Markup("<b>[Phiên bản]</b> %s") % escape(summary))

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get("skip_plm_audit"):
            for ln in lines:
                new_txt = f"{ln.product_qty:g} {ln.product_uom_id.name or ''}".strip()
                ln._log_plm_line_event(
                    ln.bom_id,
                    "line_add",
                    ln.product_id,
                    f"Thêm NVL {ln.product_id.display_name}: {new_txt}",
                    old_val="—",
                    new_val=new_txt,
                )
        return lines

    def write(self, vals):
        if self.env.context.get("skip_plm_audit"):
            return super().write(vals)
        watch = {"product_id", "product_qty", "product_uom_id", "operation_id"}
        if not (watch & set(vals.keys())):
            return super().write(vals)

        before = {
            ln.id: (ln.product_id, ln.product_qty, ln.product_uom_id, ln.operation_id)
            for ln in self
        }
        res = super().write(vals)
        for ln in self:
            old_prod, old_qty, old_uom, old_op = before[ln.id]
            diffs = []
            if old_prod != ln.product_id:
                diffs.append(f"SP: {old_prod.display_name} → {ln.product_id.display_name}")
            if float_compare(old_qty or 0.0, ln.product_qty or 0.0, precision_digits=4) != 0 or old_uom != ln.product_uom_id:
                diffs.append(f"SL: {old_qty:g} {old_uom.name or ''} → {ln.product_qty:g} {ln.product_uom_id.name or ''}".strip())
            if old_op != ln.operation_id:
                diffs.append(f"Công đoạn: {old_op.name or '—'} → {ln.operation_id.name or '—'}")
            if diffs:
                old_txt = f"{old_qty:g} {old_uom.name or ''}".strip()
                new_txt = f"{ln.product_qty:g} {ln.product_uom_id.name or ''}".strip()
                ln._log_plm_line_event(
                    ln.bom_id,
                    "line_update",
                    ln.product_id,
                    f"Sửa NVL {ln.product_id.display_name} ({'; '.join(diffs)})",
                    old_val=old_txt,
                    new_val=new_txt,
                )
        return res

    def unlink(self):
        if not self.env.context.get("skip_plm_audit"):
            snapshots = [
                (ln.bom_id, ln.product_id, f"{ln.product_qty:g} {ln.product_uom_id.name or ''}".strip())
                for ln in self
            ]
        else:
            snapshots = []
        res = super().unlink()
        for bom, prod, old_txt in snapshots:
            if bom.exists():
                self._log_plm_line_event(
                    bom,
                    "line_remove",
                    prod,
                    f"Xóa NVL {prod.display_name} (SL cũ: {old_txt})",
                    old_val=old_txt,
                    new_val="Đã xóa",
                )
        return res
