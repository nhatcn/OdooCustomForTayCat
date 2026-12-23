# -*- coding: utf-8 -*-
from collections import defaultdict
from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .rnd_request import FORMULA_GROUPS


class TaycatRndSample(models.Model):
    _name = "ngminhat.taycat.rnd.sample"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Vòng thử mẫu R&D"
    _order = "request_id desc, version_num desc, id desc"

    request_id = fields.Many2one("ngminhat.taycat.rnd.request", string="Phiếu yêu cầu R&D", required=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", related="request_id.partner_id", store=True, string="Khách hàng")
    sale_order_id = fields.Many2one("sale.order", related="request_id.sale_order_id", store=True, string="Đơn hàng gốc")
    product_tmpl_id = fields.Many2one("product.template", related="request_id.product_tmpl_id", store=True, string="Sản phẩm")

    version_num = fields.Integer("Số vòng", default=1, required=True)
    name = fields.Char("Tên vòng mẫu", required=True, default="Mẫu #1")
    sample_date = fields.Date("Ngày làm mẫu", default=fields.Date.context_today, required=True)
    maker_id = fields.Many2one("res.users", string="Người làm mẫu (R&D)", default=lambda self: self.env.user)
    image = fields.Image("Ảnh mẫu thành phẩm", max_width=1280, max_height=1280)

    state = fields.Selection(
        [
            ("draft", "Đang làm mẫu"),
            ("waiting_qa", "Chờ QA đánh giá"),
            ("qa_pass", "QA Đạt"),
            ("qa_conditional", "QA Đạt có điều kiện"),
            ("qa_fail", "QA Chưa đạt"),
            ("approved", "Khách đã chốt"),
        ],
        string="Trạng thái vòng mẫu",
        default="draft",
        tracking=True,
        index=True,
    )
    is_approved_sample = fields.Boolean("Mẫu đã chốt", default=False, copy=False)

    # ---- Formula & internal R&D/QA fields (BLOCKED from Sale!) ----
    previous_sample_id = fields.Many2one("ngminhat.taycat.rnd.sample", string="Vòng mẫu trước", groups=FORMULA_GROUPS, ondelete="set null")
    source_bom_id = fields.Many2one(
        "mrp.bom",
        string="BoM công thức gốc (BTP / Đòn)",
        groups=FORMULA_GROUPS,
        domain="[('is_customer_rnd_bom', '=', False)]",
        ondelete="set null",
    )
    result_bom_id = fields.Many2one("mrp.bom", string="BoM riêng đã tạo", groups=FORMULA_GROUPS, readonly=True, copy=False)
    batch_qty = fields.Float("Sản lượng mẻ thử", digits="Product Unit of Measure", default=1.0, groups=FORMULA_GROUPS)
    batch_uom_id = fields.Many2one("uom.uom", string="ĐVT mẻ thử", groups=FORMULA_GROUPS)
    change_summary = fields.Text("Tóm tắt thay đổi (nội bộ R&D/QA)", groups=FORMULA_GROUPS)
    process_note = fields.Html("Ghi chú quy trình / thông số kỹ thuật", groups=FORMULA_GROUPS)
    formula_line_ids = fields.One2many("ngminhat.taycat.rnd.formula.line", "sample_id", string="Định lượng NVL thử nghiệm", groups=FORMULA_GROUPS)
    diff_line_ids = fields.One2many("ngminhat.taycat.rnd.sample.diff", "sample_id", string="So sánh khác biệt", groups=FORMULA_GROUPS)
    diff_count = fields.Integer("Số điểm khác biệt", compute="_compute_diff_count", groups=FORMULA_GROUPS)

    # ---- QA summary fields (safe subset visible to Sale) ----
    qa_eval_ids = fields.One2many("ngminhat.taycat.rnd.qa.eval", "sample_id", string="Lịch sử đánh giá QA")
    qa_eval_count = fields.Integer("Số lượt QA", compute="_compute_qa_summary")
    qa_result = fields.Selection(
        [
            ("pending", "Chưa đánh giá"),
            ("pass", "Đạt"),
            ("conditional", "Đạt có điều kiện"),
            ("fail", "Chưa đạt"),
        ],
        string="Kết quả QA",
        default="pending",
        tracking=True,
    )
    qa_user_id = fields.Many2one("res.users", string="Người đánh giá QA", readonly=True)
    qa_date = fields.Datetime("Ngày đánh giá QA", readonly=True)
    qa_customer_note = fields.Text("Nhận xét QA gửi khách / Sale", readonly=True)

    is_rnd_user = fields.Boolean(compute="_compute_role_flags")
    is_qa_user = fields.Boolean(compute="_compute_role_flags")

    def _compute_role_flags(self):
        u = self.env.user
        is_mgr = u.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager")
        is_rnd = is_mgr or u.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user")
        is_qa = is_mgr or u.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_qa")
        for rec in self:
            rec.is_rnd_user = is_rnd
            rec.is_qa_user = is_qa

    @api.depends("diff_line_ids")
    def _compute_diff_count(self):
        for rec in self:
            rec.diff_count = len(rec.diff_line_ids)

    @api.depends("qa_eval_ids")
    def _compute_qa_summary(self):
        for rec in self:
            rec.qa_eval_count = len(rec.sudo().qa_eval_ids)

    def _agg_formula_map(self, lines, qty_attr="product_qty"):
        res = defaultdict(lambda: {"qty": 0.0, "uom": "", "uom_id": False, "product": False})
        for ln in lines:
            pid = ln.product_id.id
            res[pid]["product"] = ln.product_id
            res[pid]["qty"] += getattr(ln, qty_attr)
            res[pid]["uom"] = ln.product_uom_id.name if ln.product_uom_id else ""
            res[pid]["uom_id"] = ln.product_uom_id.id if ln.product_uom_id else False
        return res

    def action_reload_from_source_bom(self):
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            raise UserError(_("Chỉ nhân viên R&D mới được nạp lại công thức từ BoM gốc."))
        for rec in self:
            if rec.state not in ("draft", "qa_fail"):
                raise UserError(_("Chỉ nạp lại công thức khi vòng mẫu đang ở trạng thái Đang làm mẫu hoặc QA Chưa đạt."))
            src = rec.source_bom_id or rec.request_id.source_bom_id
            if not src:
                raise UserError(_("Vui lòng chọn 'BoM công thức gốc (BTP / Đòn)' trước khi nạp."))
            cmds = [(5, 0, 0)] + [
                (
                    0,
                    0,
                    {
                        "product_id": ln.product_id.id,
                        "product_qty": ln.product_qty,
                        "product_uom_id": ln.product_uom_id.id,
                    },
                )
                for ln in src.bom_line_ids
            ]
            rec.write(
                {
                    "source_bom_id": src.id,
                    "batch_qty": src.product_qty or 1.0,
                    "batch_uom_id": src.product_uom_id.id or False,
                    "formula_line_ids": cmds,
                }
            )
            rec.request_id.sudo().write(
                {
                    "source_bom_id": src.id,
                    "target_bom_product_tmpl_id": src.product_tmpl_id.id,
                }
            )
            rec.action_compute_diff()
        return True

    def action_compute_diff(self):
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_qa") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            return True
        for rec in self:
            base_lines = None
            base_label = ""
            if rec.previous_sample_id:
                base_lines = rec.previous_sample_id.formula_line_ids
                base_label = rec.previous_sample_id.name
            elif rec.source_bom_id:
                base_lines = rec.source_bom_id.bom_line_ids
                base_label = f"BoM gốc ({rec.source_bom_id.version_label})"
            else:
                rec.write({"diff_line_ids": [(5, 0, 0)]})
                continue

            old_map = rec._agg_formula_map(base_lines)
            new_map = rec._agg_formula_map(rec.formula_line_ids)
            cmds = [(5, 0, 0)]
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
                                "change_type": "add",
                                "compared_with": base_label,
                                "product_id": pid,
                                "item_label": n["product"].display_name,
                                "old_value": "—",
                                "new_value": f"{n['qty']:g} {n['uom']}".strip(),
                                "delta_qty": n["qty"],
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
                                "change_type": "remove",
                                "compared_with": base_label,
                                "product_id": pid,
                                "item_label": o["product"].display_name,
                                "old_value": f"{o['qty']:g} {o['uom']}".strip(),
                                "new_value": "Đã xóa",
                                "delta_qty": -o["qty"],
                            },
                        )
                    )
                else:
                    o = old_map[pid]
                    n = new_map[pid]
                    if float_compare(o["qty"], n["qty"], precision_digits=4) != 0 or o["uom_id"] != n["uom_id"]:
                        cmds.append(
                            (
                                0,
                                0,
                                {
                                    "change_type": "update",
                                    "compared_with": base_label,
                                    "product_id": pid,
                                    "item_label": n["product"].display_name,
                                    "old_value": f"{o['qty']:g} {o['uom']}".strip(),
                                    "new_value": f"{n['qty']:g} {n['uom']}".strip(),
                                    "delta_qty": n["qty"] - o["qty"],
                                },
                            )
                        )
            rec.write({"diff_line_ids": cmds})
        return True

    def action_submit_to_qa(self):
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            raise UserError(_("Chỉ nhân viên R&D mới được gửi mẫu sang QA."))
        cfg = self.env["ngminhat.taycat.rnd.config"].sudo().get_assignment_defaults()
        for rec in self:
            rec.action_compute_diff()
            rec.write({"state": "waiting_qa", "qa_result": "pending"})
            req_vals = {"state": "waiting_qa"}
            if not rec.request_id.qa_user_id and cfg["qa_user_id"]:
                req_vals["qa_user_id"] = cfg["qa_user_id"]
            rec.request_id.sudo().write(req_vals)
            rec.request_id.message_post(body=_("R&D đã gửi %s sang bộ phận QA đánh giá.", rec.name), subtype_xmlid="mail.mt_note")
            rec.request_id._schedule_role_activity(
                rec.request_id._get_role_recipients("qa"),
                _("Đánh giá QA mẫu thử: %s / %s", rec.request_id.code, rec.name),
                _("Khách hàng: %s", rec.partner_id.display_name),
            )
        return True

    def action_open_qa_eval(self):
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_qa") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            raise UserError(_("Chỉ bộ phận QA hoặc Quản lý R&D mới được tạo phiếu đánh giá QA."))
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Đánh giá QA - %s", self.name),
            "res_model": "ngminhat.taycat.rnd.qa.eval",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_sample_id": self.id,
                "default_user_id": self.env.user.id,
            },
        }

    def action_approve_sample_for_customer(self):
        for rec in self:
            if rec.qa_result not in ("pass", "conditional"):
                raise UserError(_("Chỉ chốt được vòng mẫu đã đạt đánh giá QA (Đạt hoặc Đạt có điều kiện)."))
            req = rec.request_id.sudo()
            req.sample_ids.sudo().write({"is_approved_sample": False})
            rec.sudo().write({"is_approved_sample": True, "state": "approved"})
            req.write(
                {
                    "approved_sample_id": rec.id,
                    "approved_date": fields.Datetime.now(),
                    "state": "approved",
                }
            )
            req.message_post(
                body=Markup("Khách hàng đã duyệt chốt <b>%s</b>.") % escape(rec.name),
                subtype_xmlid="mail.mt_note",
            )
        return True


class TaycatRndFormulaLine(models.Model):
    _name = "ngminhat.taycat.rnd.formula.line"
    _description = "Dòng định lượng NVL mẫu thử R&D"
    _order = "sequence, id"

    sequence = fields.Integer("Thứ tự", default=10)
    sample_id = fields.Many2one("ngminhat.taycat.rnd.sample", string="Vòng mẫu", required=True, ondelete="cascade", index=True)
    product_id = fields.Many2one("product.product", string="Nguyên vật liệu", required=True)
    product_qty = fields.Float("Số lượng", digits="Product Unit of Measure", default=1.0, required=True)
    product_uom_id = fields.Many2one("uom.uom", string="ĐVT", required=True)
    note = fields.Char("Ghi chú NVL")

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if self.product_id and not self.product_uom_id:
            self.product_uom_id = self.product_id.uom_id


class TaycatRndSampleDiff(models.Model):
    _name = "ngminhat.taycat.rnd.sample.diff"
    _description = "Khác biệt NVL giữa các vòng mẫu R&D"
    _order = "change_type, id"

    sample_id = fields.Many2one("ngminhat.taycat.rnd.sample", string="Vòng mẫu", required=True, ondelete="cascade")
    compared_with = fields.Char("So với", readonly=True)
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
    product_id = fields.Many2one("product.product", string="NVL", readonly=True)
    item_label = fields.Char("Nguyên vật liệu", readonly=True)
    old_value = fields.Char("Cũ", readonly=True)
    new_value = fields.Char("Mới", readonly=True)
    delta_qty = fields.Float("Chênh lệch", digits="Product Unit of Measure", readonly=True)


class TaycatRndQaEval(models.Model):
    _name = "ngminhat.taycat.rnd.qa.eval"
    _description = "Phiếu đánh giá QA cho vòng mẫu R&D"
    _order = "eval_date desc, id desc"

    sample_id = fields.Many2one("ngminhat.taycat.rnd.sample", string="Vòng mẫu", required=True, ondelete="cascade", index=True)
    request_id = fields.Many2one("ngminhat.taycat.rnd.request", related="sample_id.request_id", store=True, string="Phiếu R&D")
    result = fields.Selection(
        [
            ("pass", "Đạt"),
            ("conditional", "Đạt có điều kiện"),
            ("fail", "Chưa đạt (Làm lại)"),
        ],
        string="Kết luận QA",
        required=True,
        default="pass",
    )
    user_id = fields.Many2one("res.users", string="Người đánh giá", default=lambda self: self.env.user, required=True)
    eval_date = fields.Datetime("Thời gian đánh giá", default=fields.Datetime.now, required=True)

    # Safe summary visible to Sale
    customer_note = fields.Text("Tóm tắt gửi khách / Sale")

    # Internal QA/R&D fields (HIDDEN & BLOCKED from Sale!)
    internal_note = fields.Text("Ghi chú QA nội bộ (gửi R&D)", groups=FORMULA_GROUPS)
    attachment_ids = fields.Many2many(
        "ir.attachment",
        "ngminhat_taycat_rnd_qa_attachment_rel",
        "eval_id",
        "attachment_id",
        string="Ảnh / Báo cáo QA nội bộ",
        groups=FORMULA_GROUPS,
    )

    def action_confirm(self):
        self.ensure_one()
        sample = self.sample_id.sudo()
        req = sample.request_id.sudo()
        state_map = {
            "pass": "qa_pass",
            "conditional": "qa_conditional",
            "fail": "qa_fail",
        }
        sample.write(
            {
                "state": state_map[self.result],
                "qa_result": self.result,
                "qa_user_id": self.user_id.id,
                "qa_date": self.eval_date,
                "qa_customer_note": self.customer_note or "",
            }
        )
        result_label = dict(self._fields["result"].selection).get(self.result, self.result)

        if self.result == "fail":
            req.write({"state": "in_progress"})
            # Safe message on request chatter (NO internal formula/BoM details!)
            req.message_post(
                body=Markup("QA đánh giá <b>%s</b>: <span class='text-danger'><b>%s</b></span> — Đã trả lại R&D điều chỉnh.")
                % (escape(sample.name), escape(result_label)),
                subtype_xmlid="mail.mt_note",
            )
            req._schedule_role_activity(
                req._get_role_recipients("rnd"),
                _("QA trả lại %s / %s — Cần làm vòng mới", req.code, sample.name),
                self.internal_note or self.customer_note or "",
            )
        else:
            req.write({"state": "qa_passed"})
            body_html = Markup("QA đánh giá <b>%s</b>: <span class='text-success'><b>%s</b></span>.") % (
                escape(sample.name),
                escape(result_label),
            )
            if self.customer_note:
                body_html += Markup("<br/>Nhận xét: %s") % escape(self.customer_note)
            req.message_post(body=body_html, subtype_xmlid="mail.mt_note")
            req._schedule_role_activity(
                req.salesperson_id,
                _("QA Đạt %s / %s — Gửi mẫu khách duyệt", req.code, sample.name),
                self.customer_note or "",
            )
        return {"type": "ir.actions.act_window_close"}
