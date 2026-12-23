# -*- coding: utf-8 -*-
import json
from collections import defaultdict
from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import float_compare


class TaycatPlmStage(models.Model):
    _name = "ngminhat.taycat.plm.stage"
    _description = "Giai đoạn duyệt thay đổi BoM (ECO)"
    _order = "sequence, id"

    name = fields.Char("Tên giai đoạn", required=True)
    sequence = fields.Integer("Thứ tự", default=10)
    fold = fields.Boolean("Thu gọn trên Kanban", default=False)
    is_approval_stage = fields.Boolean("Giai đoạn duyệt", default=False)
    is_applied = fields.Boolean("Giai đoạn Đã áp dụng", default=False)
    is_cancelled = fields.Boolean("Giai đoạn Đã hủy", default=False)
    description = fields.Text("Mô tả")


class TaycatPlmEcoType(models.Model):
    _name = "ngminhat.taycat.plm.eco.type"
    _description = "Loại thay đổi BoM (ECO)"
    _order = "sequence, id"

    name = fields.Char("Loại thay đổi", required=True)
    sequence = fields.Integer("Thứ tự", default=10)
    active = fields.Boolean("Hoạt động", default=True)


class TaycatPlmEco(models.Model):
    _name = "ngminhat.taycat.plm.eco"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Phiếu thay đổi BoM (ECO)"
    _order = "id desc"

    def _default_stage_id(self):
        return self.env["ngminhat.taycat.plm.stage"].search([], order="sequence, id", limit=1).id

    def _default_type_id(self):
        return self.env["ngminhat.taycat.plm.eco.type"].search([], order="sequence, id", limit=1).id

    code = fields.Char("Mã ECO", readonly=True, copy=False, default="Mới", index=True)
    name = fields.Char("Tiêu đề thay đổi", required=True, tracking=True)
    active = fields.Boolean("Hoạt động", default=True)
    type_id = fields.Many2one("ngminhat.taycat.plm.eco.type", string="Loại thay đổi", default=_default_type_id, tracking=True)
    stage_id = fields.Many2one(
        "ngminhat.taycat.plm.stage",
        string="Giai đoạn",
        default=_default_stage_id,
        group_expand="_read_group_stage_ids",
        tracking=True,
        index=True,
    )
    state = fields.Selection(
        [
            ("draft", "Mới"),
            ("progress", "Đang chỉnh sửa"),
            ("applied", "Đã áp dụng"),
            ("cancel", "Đã hủy"),
        ],
        string="Trạng thái",
        default="draft",
        tracking=True,
        index=True,
    )

    product_tmpl_id = fields.Many2one("product.template", string="Sản phẩm", required=True, tracking=True, index=True)
    bom_id = fields.Many2one(
        "mrp.bom",
        string="BoM hiện tại (Gốc)",
        domain="[('product_tmpl_id', '=', product_tmpl_id)]",
        tracking=True,
    )
    new_bom_id = fields.Many2one("mrp.bom", string="BoM phiên bản mới (Nháp)", readonly=True, copy=False)
    old_version = fields.Integer("Phiên bản cũ", related="bom_id.version", readonly=True)
    new_version = fields.Integer("Phiên bản mới", related="new_bom_id.version", readonly=True)
    company_id = fields.Many2one("res.company", string="Công ty", default=lambda self: self.env.company)

    user_id = fields.Many2one("res.users", string="Người phụ trách", default=lambda self: self.env.user, tracking=True)
    approved_by_id = fields.Many2one("res.users", string="Người duyệt / Áp dụng", readonly=True, copy=False)
    applied_date = fields.Datetime("Ngày áp dụng", readonly=True, copy=False)
    effectivity_date = fields.Date("Ngày hiệu lực dự kiến", default=fields.Date.context_today, tracking=True)

    reason = fields.Html("Lý do / Ghi chú thay đổi")
    change_ids = fields.One2many("ngminhat.taycat.plm.eco.change", "eco_id", string="Chi tiết thay đổi")
    change_count = fields.Integer("Số điểm khác biệt", compute="_compute_change_count")
    is_manager = fields.Boolean(compute="_compute_is_manager")
    stage_is_applied = fields.Boolean(related="stage_id.is_applied")
    stage_is_cancelled = fields.Boolean(related="stage_id.is_cancelled")

    @api.model
    def _read_group_stage_ids(self, stages, domain):
        return stages.search([], order="sequence, id")

    def _compute_change_count(self):
        for rec in self:
            rec.change_count = len(rec.change_ids)

    def _compute_is_manager(self):
        is_mgr = self.env.user.has_group("ngminhat_taycat_plm.group_ngminhat_taycat_plm_manager")
        for rec in self:
            rec.is_manager = is_mgr

    @api.onchange("product_tmpl_id")
    def _onchange_product_tmpl_id(self):
        if self.product_tmpl_id and (not self.bom_id or self.bom_id.product_tmpl_id != self.product_tmpl_id):
            self.bom_id = self.env["mrp.bom"].search(
                [("product_tmpl_id", "=", self.product_tmpl_id.id), ("active", "=", True)],
                order="version desc, id desc",
                limit=1,
            )

    @api.onchange("bom_id")
    def _onchange_bom_id(self):
        if self.bom_id and not self.product_tmpl_id:
            self.product_tmpl_id = self.bom_id.product_tmpl_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("code") or vals.get("code") == "Mới":
                vals["code"] = self.env["ir.sequence"].next_by_code("ngminhat.taycat.plm.eco") or "ECO/NEW"
            if vals.get("bom_id") and not vals.get("product_tmpl_id"):
                bom = self.env["mrp.bom"].browse(vals["bom_id"])
                vals["product_tmpl_id"] = bom.product_tmpl_id.id
        return super().create(vals_list)

    def action_start_revision(self):
        """Clone current BoM into an inactive draft revision (vN+1) so production BoM remains untouched."""
        for rec in self:
            if rec.state != "draft":
                continue
            if not rec.bom_id:
                raise UserError(_("Vui lòng chọn BoM gốc cần tạo phiên bản mới."))
            if rec.new_bom_id:
                continue

            next_ver = rec.bom_id._get_next_plm_version()
            old_bom = rec.bom_id
            new_bom = old_bom.with_context(skip_plm_audit=True, active_test=False).copy(
                default={
                    "active": False,
                    "version": next_ver,
                    "previous_bom_id": old_bom.id,
                    "plm_state": "draft_eco",
                    "version_date": False,
                    "last_change_user_id": self.env.user.id,
                    "last_change_summary": _("Tạo bản nháp v%s từ %s qua %s", next_ver, old_bom.version_label, rec.code),
                }
            )
            in_prog_stage = self.env["ngminhat.taycat.plm.stage"].search(
                [("is_applied", "=", False), ("is_cancelled", "=", False)],
                order="sequence, id",
                offset=1,
                limit=1,
            )
            vals = {"new_bom_id": new_bom.id, "state": "progress"}
            if in_prog_stage:
                vals["stage_id"] = in_prog_stage.id
            rec.write(vals)
            rec.message_post(
                body=Markup(
                    "Đã tạo bản nháp BoM <b>%s</b> từ phiên bản gốc <b>%s</b>."
                )
                % (escape(new_bom.version_label), escape(old_bom.version_label))
            )
        return True

    def action_open_new_bom(self):
        self.ensure_one()
        target = self.new_bom_id or self.bom_id
        if not target:
            raise UserError(_("Chưa có BoM nào để mở."))
        return {
            "type": "ir.actions.act_window",
            "name": _("BoM %s (%s)", target.display_name, target.version_label),
            "res_model": "mrp.bom",
            "res_id": target.id,
            "view_mode": "form",
            "context": {"active_test": False, "plm_eco_id": self.id},
        }

    def action_open_old_bom(self):
        self.ensure_one()
        if not self.bom_id:
            raise UserError(_("Không có BoM gốc."))
        return {
            "type": "ir.actions.act_window",
            "name": _("BoM gốc %s (%s)", self.bom_id.display_name, self.bom_id.version_label),
            "res_model": "mrp.bom",
            "res_id": self.bom_id.id,
            "view_mode": "form",
            "context": {"active_test": False},
        }

    def _build_diff_commands(self):
        self.ensure_one()
        old_bom = self.bom_id.sudo().with_context(active_test=False)
        new_bom = self.new_bom_id.sudo().with_context(active_test=False)
        if not old_bom or not new_bom:
            return []

        cmds = [(5, 0, 0)]

        # 1. Header fields diff
        header_specs = [
            ("product_qty", "Sản lượng mẻ", lambda b: b.product_qty),
            ("product_uom_id", "ĐVT mẻ", lambda b: b.product_uom_id.name if b.product_uom_id else ""),
            ("code", "Mã tham chiếu BoM", lambda b: b.code or ""),
            ("type", "Loại BoM", lambda b: dict(b._fields["type"].selection).get(b.type, b.type)),
            ("produce_delay", "Thời gian SX (ngày)", lambda b: b.produce_delay),
            ("days_to_prepare_mo", "Ngày chuẩn bị MO", lambda b: b.days_to_prepare_mo),
        ]
        for fname, label, getter in header_specs:
            ov = getter(old_bom)
            nv = getter(new_bom)
            if isinstance(ov, (int, float)) and isinstance(nv, (int, float)):
                if float_compare(ov, nv, precision_digits=4) == 0:
                    continue
                cmds.append(
                    (
                        0,
                        0,
                        {
                            "section": "header",
                            "change_type": "update",
                            "item_label": label,
                            "old_qty": float(ov),
                            "new_qty": float(nv),
                            "delta_qty": float(nv - ov),
                            "old_value": f"{ov:g}",
                            "new_value": f"{nv:g}",
                        },
                    )
                )
            elif str(ov) != str(nv):
                cmds.append(
                    (
                        0,
                        0,
                        {
                            "section": "header",
                            "change_type": "update",
                            "item_label": label,
                            "old_value": str(ov or "(trống)"),
                            "new_value": str(nv or "(trống)"),
                        },
                    )
                )

        # 2. Component lines diff (aggregated by product_id)
        def _agg_lines(bom, attr):
            res = defaultdict(lambda: {"qty": 0.0, "uom": "", "uom_id": False, "ops": set(), "product": False})
            for ln in getattr(bom, attr):
                pid = ln.product_id.id
                res[pid]["product"] = ln.product_id
                res[pid]["qty"] += ln.product_qty
                res[pid]["uom"] = ln.product_uom_id.name if ln.product_uom_id else ""
                res[pid]["uom_id"] = ln.product_uom_id.id if ln.product_uom_id else False
                op = getattr(ln, "operation_id", False)
                if op:
                    res[pid]["ops"].add(op.name)
            return res

        for section, attr in (("component", "bom_line_ids"), ("byproduct", "byproduct_ids")):
            old_map = _agg_lines(old_bom, attr)
            new_map = _agg_lines(new_bom, attr)
            for pid in sorted(set(old_map) | set(new_map)):
                in_old = pid in old_map
                in_new = pid in new_map
                if in_new and not in_old:
                    n = new_map[pid]
                    cmds.append(
                        (
                            0,
                            0,
                            {
                                "section": section,
                                "change_type": "add",
                                "product_id": pid,
                                "item_label": n["product"].display_name,
                                "new_qty": n["qty"],
                                "delta_qty": n["qty"],
                                "new_uom_id": n["uom_id"],
                                "old_value": "—",
                                "new_value": f"{n['qty']:g} {n['uom']}".strip(),
                            },
                        )
                    )
                elif in_old and not in_new:
                    o = old_map[pid]
                    cmds.append(
                        (
                            0,
                            0,
                            {
                                "section": section,
                                "change_type": "remove",
                                "product_id": pid,
                                "item_label": o["product"].display_name,
                                "old_qty": o["qty"],
                                "delta_qty": -o["qty"],
                                "old_uom_id": o["uom_id"],
                                "old_value": f"{o['qty']:g} {o['uom']}".strip(),
                                "new_value": "Đã xóa",
                            },
                        )
                    )
                else:
                    o = old_map[pid]
                    n = new_map[pid]
                    qty_diff = float_compare(o["qty"], n["qty"], precision_digits=4) != 0
                    uom_diff = o["uom_id"] != n["uom_id"]
                    ops_diff = o["ops"] != n["ops"]
                    if qty_diff or uom_diff or ops_diff:
                        old_txt = f"{o['qty']:g} {o['uom']}".strip()
                        new_txt = f"{n['qty']:g} {n['uom']}".strip()
                        if ops_diff:
                            old_txt += f" [{', '.join(sorted(o['ops'])) or '—'}]"
                            new_txt += f" [{', '.join(sorted(n['ops'])) or '—'}]"
                        cmds.append(
                            (
                                0,
                                0,
                                {
                                    "section": section,
                                    "change_type": "update",
                                    "product_id": pid,
                                    "item_label": n["product"].display_name,
                                    "old_qty": o["qty"],
                                    "new_qty": n["qty"],
                                    "delta_qty": n["qty"] - o["qty"],
                                    "old_uom_id": o["uom_id"],
                                    "new_uom_id": n["uom_id"],
                                    "old_value": old_txt,
                                    "new_value": new_txt,
                                },
                            )
                        )
        return cmds

    def action_compute_changes(self):
        for rec in self:
            if not rec.bom_id or not rec.new_bom_id:
                continue
            rec.write({"change_ids": rec._build_diff_commands()})
        return True

    def action_submit_review(self):
        review_stage = self.env["ngminhat.taycat.plm.stage"].search([("is_approval_stage", "=", True)], order="sequence, id", limit=1)
        for rec in self:
            if rec.state != "progress":
                continue
            rec.action_compute_changes()
            if review_stage:
                rec.stage_id = review_stage.id
            rec.message_post(body=_("Đã gửi yêu cầu duyệt (%s điểm khác biệt so với %s).", len(rec.change_ids), rec.bom_id.version_label))
        return True

    def action_apply(self):
        if not self.env.user.has_group("ngminhat_taycat_plm.group_ngminhat_taycat_plm_manager"):
            raise UserError(_("Chỉ Quản lý Sản xuất / Phiên bản BoM mới được phép áp dụng phiên bản BoM mới."))

        applied_stage = self.env["ngminhat.taycat.plm.stage"].search([("is_applied", "=", True)], order="sequence, id", limit=1)
        History = self.env["ngminhat.taycat.plm.bom.history"].sudo()
        now = fields.Datetime.now()

        for rec in self:
            if rec.state == "applied":
                continue
            if rec.state == "cancel":
                raise UserError(_("Không thể áp dụng ECO đã hủy."))
            if not rec.new_bom_id:
                raise UserError(_("Chưa có BoM bản nháp mới. Hãy bấm 'Tạo phiên bản mới' trước."))

            rec.action_compute_changes()
            old_bom = rec.bom_id.sudo().with_context(active_test=False)
            new_bom = rec.new_bom_id.sudo().with_context(active_test=False)

            diff_lines = []
            for ch in rec.change_ids:
                prefix = {"add": "+ Thêm", "remove": "- Xóa", "update": "~ Sửa"}.get(ch.change_type, "•")
                if ch.change_type == "add":
                    diff_lines.append(f"{prefix} {ch.item_label}: {ch.new_value}")
                elif ch.change_type == "remove":
                    diff_lines.append(f"{prefix} {ch.item_label}: {ch.old_value}")
                else:
                    diff_lines.append(f"{prefix} {ch.item_label}: {ch.old_value} → {ch.new_value}")
            summary_short = _("Áp dụng %s (%s → %s): %s thay đổi", rec.code, old_bom.version_label, new_bom.version_label, len(rec.change_ids))
            diff_text = "\n".join(diff_lines) if diff_lines else "Không có khác biệt về định mức/cấu trúc."

            old_snapshot = old_bom._build_plm_snapshot()
            new_snapshot = new_bom._build_plm_snapshot()

            old_bom.with_context(skip_plm_audit=True).write(
                {
                    "active": False,
                    "plm_state": "obsolete",
                    "last_change_user_id": self.env.user.id,
                    "last_change_summary": _("Đã thay thế bởi %s (%s)", new_bom.version_label, rec.code),
                }
            )
            new_bom.with_context(skip_plm_audit=True).write(
                {
                    "active": True,
                    "plm_state": "active",
                    "version_date": now,
                    "last_change_user_id": self.env.user.id,
                    "last_change_summary": summary_short,
                }
            )

            History.create(
                {
                    "bom_id": new_bom.id,
                    "product_tmpl_id": rec.product_tmpl_id.id,
                    "eco_id": rec.id,
                    "source": "eco",
                    "change_type": "version_apply",
                    "version_label": new_bom.version_label,
                    "summary": summary_short,
                    "old_value": old_bom.version_label,
                    "new_value": new_bom.version_label,
                    "detail": diff_text,
                    "snapshot_json": json.dumps({"old": old_snapshot, "new": new_snapshot}, ensure_ascii=False, indent=2),
                    "user_id": self.env.user.id,
                    "change_date": now,
                }
            )

            rec_vals = {
                "state": "applied",
                "approved_by_id": self.env.user.id,
                "applied_date": now,
            }
            if applied_stage:
                rec_vals["stage_id"] = applied_stage.id
            rec.write(rec_vals)

            chatter_html = Markup("<b>%s</b><br/><pre style='white-space:pre-wrap;font-size:12px;'>%s</pre>") % (
                escape(summary_short),
                escape(diff_text),
            )
            rec.message_post(body=chatter_html)
            new_bom.message_post(body=chatter_html)
            old_bom.message_post(body=Markup("Phiên bản này đã được lưu trữ và thay thế bởi <b>%s</b> (%s).") % (escape(new_bom.version_label), escape(rec.code)))
        return True

    def action_cancel(self):
        cancel_stage = self.env["ngminhat.taycat.plm.stage"].search([("is_cancelled", "=", True)], order="sequence, id", limit=1)
        for rec in self:
            if rec.state == "applied":
                raise UserError(_("Không thể hủy ECO đã áp dụng."))
            if rec.new_bom_id and not rec.new_bom_id.active:
                mo_count = self.env["mrp.production"].sudo().search_count([("bom_id", "=", rec.new_bom_id.id)])
                if not mo_count:
                    rec.new_bom_id.with_context(skip_plm_audit=True).unlink()
            vals = {"state": "cancel"}
            if cancel_stage:
                vals["stage_id"] = cancel_stage.id
            rec.write(vals)
            rec.message_post(body=_("Đã hủy phiếu ECO."))
        return True


class TaycatPlmEcoChange(models.Model):
    _name = "ngminhat.taycat.plm.eco.change"
    _description = "Chi tiết khác biệt BoM trong ECO"
    _order = "section, change_type, id"

    eco_id = fields.Many2one("ngminhat.taycat.plm.eco", string="ECO", required=True, ondelete="cascade")
    section = fields.Selection(
        [
            ("header", "Thông tin chung"),
            ("component", "Thành phần (NVL)"),
            ("byproduct", "Phụ phẩm"),
        ],
        string="Mục",
        default="component",
        readonly=True,
    )
    change_type = fields.Selection(
        [
            ("add", "Thêm mới"),
            ("remove", "Đã xóa"),
            ("update", "Thay đổi"),
        ],
        string="Loại",
        required=True,
        readonly=True,
    )
    product_id = fields.Many2one("product.product", string="Sản phẩm / NVL", readonly=True)
    item_label = fields.Char("Nội dung / Thành phần", readonly=True)
    old_qty = fields.Float("SL cũ", digits="Product Unit of Measure", readonly=True)
    new_qty = fields.Float("SL mới", digits="Product Unit of Measure", readonly=True)
    delta_qty = fields.Float("Chênh lệch", digits="Product Unit of Measure", readonly=True)
    old_uom_id = fields.Many2one("uom.uom", string="ĐVT cũ", readonly=True)
    new_uom_id = fields.Many2one("uom.uom", string="ĐVT mới", readonly=True)
    old_value = fields.Char("Giá trị cũ", readonly=True)
    new_value = fields.Char("Giá trị mới", readonly=True)


class TaycatPlmBomHistory(models.Model):
    _name = "ngminhat.taycat.plm.bom.history"
    _description = "Lịch sử phiên bản & thay đổi BoM"
    _order = "change_date desc, id desc"

    bom_id = fields.Many2one("mrp.bom", string="BoM", required=True, ondelete="cascade", index=True)
    product_tmpl_id = fields.Many2one("product.template", string="Sản phẩm", index=True)
    eco_id = fields.Many2one("ngminhat.taycat.plm.eco", string="Phiếu ECO", ondelete="set null")
    source = fields.Selection(
        [
            ("eco", "Qua ECO"),
            ("direct", "Sửa trực tiếp"),
            ("snapshot", "Chụp mốc (Snapshot)"),
        ],
        string="Nguồn",
        default="direct",
        required=True,
        index=True,
    )
    change_type = fields.Selection(
        [
            ("version_apply", "Áp dụng phiên bản mới"),
            ("snapshot", "Lưu mốc phiên bản"),
            ("header_update", "Sửa thông tin BoM"),
            ("line_add", "Thêm thành phần"),
            ("line_update", "Sửa thành phần"),
            ("line_remove", "Xóa thành phần"),
        ],
        string="Loại thay đổi",
        required=True,
        index=True,
    )
    version_label = fields.Char("Phiên bản", index=True)
    product_id = fields.Many2one("product.product", string="Thành phần liên quan")
    summary = fields.Char("Tóm tắt thay đổi", required=True)
    old_value = fields.Char("Giá trị cũ")
    new_value = fields.Char("Giá trị mới")
    detail = fields.Text("Chi tiết thay đổi")
    snapshot_json = fields.Text("Dữ liệu Snapshot (JSON)")
    user_id = fields.Many2one("res.users", string="Người thực hiện", default=lambda self: self.env.user, index=True)
    change_date = fields.Datetime("Thời gian", default=fields.Datetime.now, index=True)
