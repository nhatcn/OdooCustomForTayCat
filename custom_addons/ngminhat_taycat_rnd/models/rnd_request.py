# -*- coding: utf-8 -*-
import re
from datetime import timedelta
from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError

FORMULA_GROUPS = (
    "ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_qa,"
    "ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user,"
    "ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"
)


class TaycatRndRequest(models.Model):
    _name = "ngminhat.taycat.rnd.request"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Phiếu yêu cầu Mẫu thử R&D"
    _order = "id desc"

    code = fields.Char("Mã phiếu", readonly=True, copy=False, default="Mới", index=True)
    name = fields.Char("Tiêu đề yêu cầu", required=True, tracking=True)
    active = fields.Boolean("Hoạt động", default=True)
    company_id = fields.Many2one("res.company", string="Công ty", default=lambda self: self.env.company)

    request_type = fields.Selection(
        [
            ("adjust", "Điều chỉnh từ SP có sẵn"),
            ("new", "Công thức sản phẩm mới"),
            ("packaging", "Đổi quy cách / bao bì"),
            ("market", "Điều chỉnh theo tiêu chuẩn thị trường"),
        ],
        string="Loại yêu cầu",
        default="adjust",
        required=True,
        tracking=True,
    )
    state = fields.Selection(
        [
            ("draft", "Mới (Sale)"),
            ("rnd_pending", "Chờ R&D tiếp nhận"),
            ("in_progress", "Đang làm mẫu"),
            ("waiting_qa", "Chờ QA đánh giá"),
            ("qa_passed", "QA Đạt"),
            ("waiting_customer", "Chờ khách duyệt"),
            ("approved", "Đã chốt công thức"),
            ("done", "Đã tạo BoM khách"),
            ("cancel", "Đã hủy"),
        ],
        string="Trạng thái",
        default="draft",
        tracking=True,
        index=True,
    )
    priority = fields.Selection(
        [
            ("0", "Bình thường"),
            ("1", "Ưu tiên"),
            ("2", "Gấp"),
        ],
        string="Độ ưu tiên",
        default="0",
        tracking=True,
    )

    # Links to Sale & Customer
    sale_order_id = fields.Many2one("sale.order", string="Đơn hàng gốc", tracking=True, index=True, ondelete="set null")
    partner_id = fields.Many2one("res.partner", string="Khách hàng", required=True, tracking=True, index=True)
    salesperson_id = fields.Many2one("res.users", string="Nhân viên Sale", default=lambda self: self.env.user, tracking=True)
    market_country_id = fields.Many2one("res.country", string="Thị trường xuất khẩu", tracking=True)
    market_note = fields.Char("Kênh / Thị trường", help="VD: Mỹ - TJX, Nhật Bản, EU, nội địa siêu thị...")
    deadline_date = fields.Date("Ngày cần gửi mẫu", tracking=True)

    # Product (Sale picks the finished product customer ordered)
    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Sản phẩm khách đặt (Thành phẩm)",
        tracking=True,
        index=True,
        help="Sale chọn Thành phẩm trên đơn bán; R&D sẽ tự được gợi ý BoM công thức BTP/Đòn tương ứng.",
    )
    new_product_name = fields.Char("Tên SP mới (nếu chưa có mã)")

    # Brief filled by Sale
    requirement_note = fields.Html("Yêu cầu thay đổi của khách (Brief)")
    customer_feedback = fields.Text("Phản hồi của khách hàng", tracking=True)

    # Assigned owners (auto-filled from Cấu hình Mẫu thử R&D so Sale doesn't need to pick)
    rnd_user_id = fields.Many2one(
        "res.users",
        string="Phụ trách R&D",
        tracking=True,
        domain="[('share', '=', False)]",
    )
    qa_user_id = fields.Many2one(
        "res.users",
        string="Phụ trách QA/QC",
        tracking=True,
        domain="[('share', '=', False)]",
    )

    # Restricted BoM links (HIDDEN & BLOCKED from Sale at backend level!)
    # Unlocked domain so R&D can pick ANY BTP / Đòn / Cô đặc / TP BoM regardless of finished product name!
    suggested_bom_ids = fields.Many2many(
        "mrp.bom",
        string="Chuỗi BoM của SP này",
        compute="_compute_suggested_bom_ids",
        groups=FORMULA_GROUPS,
    )
    source_bom_id = fields.Many2one(
        "mrp.bom",
        string="BoM công thức gốc (BTP / Đòn)",
        groups=FORMULA_GROUPS,
        domain="[('is_customer_rnd_bom', '=', False)]",
        help="R&D tự chọn BoM công thức thực tế (thường là BTP Đòn / Cô đặc), không bị khóa cứng theo mã Thành phẩm của Sale.",
    )
    target_bom_product_tmpl_id = fields.Many2one(
        "product.template",
        string="SP / BTP gắn BoM riêng khi chốt",
        groups=FORMULA_GROUPS,
        help="Mặc định lấy theo sản phẩm/BTP của BoM công thức gốc mà R&D chọn (VD: tạo BoM riêng ở tầng Đòn).",
    )
    result_bom_id = fields.Many2one(
        "mrp.bom",
        string="BoM riêng đã tạo cho khách",
        groups=FORMULA_GROUPS,
        readonly=True,
        copy=False,
    )
    has_result_bom = fields.Boolean("Đã có BoM riêng", compute="_compute_sample_summary", store=False)

    # Sample rounds & approved sample
    sample_ids = fields.One2many("ngminhat.taycat.rnd.sample", "request_id", string="Các vòng thử mẫu")
    sample_count = fields.Integer("Số vòng mẫu", compute="_compute_sample_summary")
    approved_sample_id = fields.Many2one(
        "ngminhat.taycat.rnd.sample",
        string="Mẫu đã chốt",
        readonly=True,
        copy=False,
        tracking=True,
    )
    latest_sample_name = fields.Char("Mẫu mới nhất", compute="_compute_sample_summary")
    latest_qa_result = fields.Selection(
        [
            ("pending", "Chưa đánh giá"),
            ("pass", "Đạt"),
            ("conditional", "Đạt có điều kiện"),
            ("fail", "Chưa đạt"),
        ],
        string="Kết quả QA gần nhất",
        compute="_compute_sample_summary",
    )
    approved_date = fields.Datetime("Ngày khách chốt", readonly=True, copy=False)
    is_rnd_or_qa = fields.Boolean(compute="_compute_role_flags")
    is_rnd_user = fields.Boolean(compute="_compute_role_flags")
    is_rnd_manager = fields.Boolean(compute="_compute_role_flags")

    def _compute_role_flags(self):
        u = self.env.user
        is_mgr = u.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager")
        is_rnd = is_mgr or u.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user")
        is_qa = is_mgr or u.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_qa")
        for rec in self:
            rec.is_rnd_manager = is_mgr
            rec.is_rnd_user = is_rnd
            rec.is_rnd_or_qa = is_rnd or is_qa

    @api.depends("sample_ids", "sample_ids.qa_result", "sample_ids.version_num")
    def _compute_sample_summary(self):
        # Use sudo() ONLY to expose non-formula status/count/label safely to Sale
        for rec in self:
            samples = rec.sudo().sample_ids.sorted(lambda s: (s.version_num, s.id))
            rec.sample_count = len(samples)
            rec.has_result_bom = bool(rec.sudo().result_bom_id)
            if samples:
                latest = samples[-1]
                rec.latest_sample_name = latest.name
                rec.latest_qa_result = latest.qa_result or "pending"
            else:
                rec.latest_sample_name = False
                rec.latest_qa_result = False

    @api.onchange("sale_order_id")
    def _onchange_sale_order_id(self):
        if self.sale_order_id:
            if not self.partner_id:
                self.partner_id = self.sale_order_id.partner_id
            if not self.salesperson_id:
                self.salesperson_id = self.sale_order_id.user_id

    @api.depends("product_tmpl_id")
    def _compute_suggested_bom_ids(self):
        for rec in self:
            chain = rec._collect_bom_chain(rec.product_tmpl_id)
            rec.suggested_bom_ids = [(6, 0, [b.id for _, b in chain])]

    @api.onchange("product_tmpl_id")
    def _onchange_product_tmpl_id(self):
        if (
            self.product_tmpl_id
            and (
                self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user")
                or self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager")
            )
            and not self.source_bom_id
        ):
            best = self._find_default_source_bom()
            if best:
                self.source_bom_id = best
                self.target_bom_product_tmpl_id = best.product_tmpl_id

    @api.onchange("source_bom_id")
    def _onchange_source_bom_id(self):
        if self.source_bom_id:
            self.target_bom_product_tmpl_id = self.source_bom_id.product_tmpl_id

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        cfg = self.env["ngminhat.taycat.rnd.config"].sudo().get_assignment_defaults()
        if "rnd_user_id" in fields_list and not res.get("rnd_user_id") and cfg["rnd_user_id"]:
            res["rnd_user_id"] = cfg["rnd_user_id"]
        if "qa_user_id" in fields_list and not res.get("qa_user_id") and cfg["qa_user_id"]:
            res["qa_user_id"] = cfg["qa_user_id"]
        if "deadline_date" in fields_list and not res.get("deadline_date") and cfg["deadline_days"] > 0:
            res["deadline_date"] = fields.Date.context_today(self) + timedelta(days=cfg["deadline_days"])
        return res

    @api.model_create_multi
    def create(self, vals_list):
        cfg = self.env["ngminhat.taycat.rnd.config"].sudo().get_assignment_defaults()
        for vals in vals_list:
            if not vals.get("code") or vals.get("code") == "Mới":
                vals["code"] = self.env["ir.sequence"].next_by_code("ngminhat.taycat.rnd.request") or "RND/NEW"
            if vals.get("sale_order_id") and not vals.get("partner_id"):
                so = self.env["sale.order"].sudo().browse(vals["sale_order_id"])
                vals["partner_id"] = so.partner_id.id
            if not vals.get("rnd_user_id") and cfg["rnd_user_id"]:
                vals["rnd_user_id"] = cfg["rnd_user_id"]
            if not vals.get("qa_user_id") and cfg["qa_user_id"]:
                vals["qa_user_id"] = cfg["qa_user_id"]
            if not vals.get("deadline_date") and cfg["deadline_days"] > 0:
                vals["deadline_date"] = fields.Date.context_today(self) + timedelta(days=cfg["deadline_days"])
        return super().create(vals_list)

    def _get_role_recipients(self, role):
        """Return deduplicated active users for 'rnd' or 'qa' (request assignee + configured extra watchers)."""
        self.ensure_one()
        cfg = self.env["ngminhat.taycat.rnd.config"].sudo().get_assignment_defaults()
        Users = self.env["res.users"].sudo()
        ids = []
        if role == "rnd":
            primary = self.rnd_user_id.id or cfg["rnd_user_id"]
            if primary:
                ids.append(primary)
            ids.extend(cfg["rnd_notify_ids"])
        elif role == "qa":
            primary = self.qa_user_id.id or cfg["qa_user_id"]
            if primary:
                ids.append(primary)
            ids.extend(cfg["qa_notify_ids"])
        # Preserve order & deduplicate
        seen = set()
        ordered = [uid for uid in ids if uid and not (uid in seen or seen.add(uid))]
        return Users.browse(ordered).filtered("active")

    def _schedule_role_activity(self, users, summary, note=""):
        self.ensure_one()
        if not users:
            return
        todo_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        if not todo_type:
            return
        active_users = users.sudo().filtered("active")
        partner_ids = active_users.mapped("partner_id").ids
        if partner_ids:
            self.sudo().message_subscribe(partner_ids=partner_ids)
        for u in active_users:
            self.sudo().activity_schedule(
                activity_type_id=todo_type.id,
                user_id=u.id,
                summary=summary,
                note=note or "",
                date_deadline=self.deadline_date or fields.Date.context_today(self),
            )

    def _collect_bom_chain(self, root_tmpl, max_depth=6):
        """Walk multi-level standard BoMs (TP -> Oval BTP/Sá -> Sau cắt -> Đòn -> Cô đặc)."""
        if not root_tmpl:
            return []
        Bom = self.env["mrp.bom"].sudo()
        queue = [(0, root_tmpl)]
        visited = set()
        results = []
        while queue:
            depth, tmpl = queue.pop(0)
            if not tmpl or tmpl.id in visited or depth > max_depth:
                continue
            visited.add(tmpl.id)
            bom = Bom.search(
                [
                    ("product_tmpl_id", "=", tmpl.id),
                    ("active", "=", True),
                    ("is_customer_rnd_bom", "=", False),
                ],
                order="sequence, id",
                limit=1,
            )
            if not bom:
                continue
            results.append((depth, bom))
            for ln in bom.bom_line_ids:
                child_tmpl = ln.product_id.product_tmpl_id
                if child_tmpl and child_tmpl.id not in visited:
                    queue.append((depth + 1, child_tmpl))
        return results

    def _score_recipe_bom(self, depth, bom):
        tmpl = bom.product_tmpl_id
        cat = (tmpl.categ_id.complete_name or "").lower()
        pname = (tmpl.display_name or "").lower()
        # Highest priority: BTP Đòn (core batch cooking/rolling recipe at Tây Cát)
        if "đòn" in cat or "don" in cat or " đòn" in pname:
            return 100 + depth
        # Next: BTP without a Đòn child (e.g. Chuối cán cắt trong ngày, Kẹp, Kẹo)
        if "btp" in cat and "cô đặc" not in cat and "nvl" not in cat and "oval" not in cat:
            has_don_child = any(
                "đòn" in (ln.product_id.categ_id.complete_name or "").lower()
                for ln in bom.bom_line_ids
            )
            if not has_don_child:
                return 80 + depth
            return 45 + depth
        if "cô đặc" in cat:
            return 60 + depth
        if "btp" in cat:
            return 40 + depth
        return 10 + depth

    def _find_default_source_bom(self):
        self.ensure_one()
        chain = self._collect_bom_chain(self.product_tmpl_id)
        if not chain:
            return self.env["mrp.bom"]
        best_depth, best_bom = max(chain, key=lambda item: self._score_recipe_bom(item[0], item[1]))
        return best_bom

    def action_submit_to_rnd(self):
        cfg = self.env["ngminhat.taycat.rnd.config"].sudo().get_assignment_defaults()
        for rec in self:
            if rec.state != "draft":
                continue
            vals = {"state": "rnd_pending"}
            if not rec.rnd_user_id and cfg["rnd_user_id"]:
                vals["rnd_user_id"] = cfg["rnd_user_id"]
            if not rec.qa_user_id and cfg["qa_user_id"]:
                vals["qa_user_id"] = cfg["qa_user_id"]
            if not rec.sudo().source_bom_id and rec.product_tmpl_id:
                src_bom = rec._find_default_source_bom()
                if src_bom:
                    vals["source_bom_id"] = src_bom.id
                    if not rec.sudo().target_bom_product_tmpl_id:
                        vals["target_bom_product_tmpl_id"] = src_bom.product_tmpl_id.id
            rec.sudo().write(vals)
            rec.message_post(body=_("Sale đã gửi yêu cầu sang bộ phận R&D."), subtype_xmlid="mail.mt_note")
            rec._schedule_role_activity(
                rec._get_role_recipients("rnd"),
                _("Tiếp nhận mẫu thử R&D: %s", rec.code),
                _("Khách hàng: %s — %s", rec.partner_id.display_name, rec.name),
            )
        return True

    def action_rnd_accept_and_create_sample(self):
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            raise UserError(_("Chỉ nhân viên R&D mới được tiếp nhận và tạo vòng mẫu."))
        self.ensure_one()
        if not self.rnd_user_id:
            self.rnd_user_id = self.env.user
        if self.state in ("draft", "rnd_pending", "qa_passed", "waiting_customer"):
            self.state = "in_progress"
        return self.action_create_next_sample()

    def action_create_next_sample(self):
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            raise UserError(_("Chỉ nhân viên R&D mới được tạo vòng thử mẫu mới."))
        self.ensure_one()
        existing = self.sample_ids.sorted(lambda s: (s.version_num, s.id))
        next_num = (existing[-1].version_num + 1) if existing else 1
        prev_sample = existing[-1] if existing else False

        formula_cmds = []
        batch_qty = 1.0
        batch_uom_id = self.product_tmpl_id.uom_id.id if self.product_tmpl_id else False
        source_bom = self.source_bom_id or self._find_default_source_bom()

        if prev_sample:
            batch_qty = prev_sample.batch_qty or 1.0
            batch_uom_id = prev_sample.batch_uom_id.id or batch_uom_id
            for ln in prev_sample.formula_line_ids:
                formula_cmds.append(
                    (
                        0,
                        0,
                        {
                            "product_id": ln.product_id.id,
                            "product_qty": ln.product_qty,
                            "product_uom_id": ln.product_uom_id.id,
                            "note": ln.note or "",
                        },
                    )
                )
        elif source_bom:
            batch_qty = source_bom.product_qty or 1.0
            batch_uom_id = source_bom.product_uom_id.id or batch_uom_id
            for ln in source_bom.bom_line_ids:
                formula_cmds.append(
                    (
                        0,
                        0,
                        {
                            "product_id": ln.product_id.id,
                            "product_qty": ln.product_qty,
                            "product_uom_id": ln.product_uom_id.id,
                        },
                    )
                )

        sample = self.env["ngminhat.taycat.rnd.sample"].create(
            {
                "request_id": self.id,
                "version_num": next_num,
                "name": f"Mẫu #{next_num}",
                "maker_id": self.env.user.id,
                "previous_sample_id": prev_sample.id if prev_sample else False,
                "source_bom_id": source_bom.id if source_bom else False,
                "batch_qty": batch_qty,
                "batch_uom_id": batch_uom_id,
                "formula_line_ids": formula_cmds,
            }
        )
        sample.action_compute_diff()
        if self.state in ("draft", "rnd_pending"):
            self.state = "in_progress"
        # Safe chatter message: NO ingredient quantities!
        self.message_post(body=_("R&D đã tạo vòng thử mới: %s.", sample.name), subtype_xmlid="mail.mt_note")
        return {
            "type": "ir.actions.act_window",
            "name": sample.name,
            "res_model": "ngminhat.taycat.rnd.sample",
            "res_id": sample.id,
            "view_mode": "form",
        }

    def action_mark_waiting_customer(self):
        for rec in self:
            if rec.state not in ("qa_passed", "in_progress"):
                continue
            rec.state = "waiting_customer"
            rec.message_post(body=_("Sale đã gửi mẫu cho khách hàng chờ duyệt."), subtype_xmlid="mail.mt_note")
        return True

    def action_create_customer_bom(self):
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            raise UserError(_("Chỉ Quản lý R&D mới được phép tạo BoM riêng cho khách hàng."))
        self.ensure_one()
        sample = self.approved_sample_id
        if not sample:
            raise UserError(_("Chưa có mẫu nào được khách duyệt chốt. Hãy đánh dấu 'Khách duyệt chốt mẫu' trên vòng mẫu đạt trước."))
        target_tmpl = (
            self.target_bom_product_tmpl_id
            or sample.source_bom_id.product_tmpl_id
            or self.source_bom_id.product_tmpl_id
            or self.product_tmpl_id
        )
        if not target_tmpl:
            raise UserError(_("Vui lòng chọn 'SP / BTP gắn BoM riêng khi chốt' (hoặc Sản phẩm khách đặt) trước khi sinh BoM riêng."))
        if self.result_bom_id:
            return {
                "type": "ir.actions.act_window",
                "name": _("BoM riêng của khách"),
                "res_model": "mrp.bom",
                "res_id": self.result_bom_id.id,
                "view_mode": "form",
            }
        if not sample.formula_line_ids:
            raise UserError(_("Vòng mẫu đã chốt chưa có dòng định lượng NVL nào để tạo BoM."))

        raw_partner = re.sub(r"[^A-Za-z0-9]+", "", (self.partner_id.name or "KH")).upper()[:8] or "KH"
        seq_part = (self.code or "RND").split("/")[-1]
        bom_code = f"RND-{raw_partner}-{seq_part}-M{sample.version_num}"

        Bom = self.env["mrp.bom"].sudo().with_context(active_test=False)
        latest = Bom.search([("product_tmpl_id", "=", target_tmpl.id)], order="version desc, id desc", limit=1)
        next_ver = (latest.version if latest and latest.version else 0) + 1

        bom_lines = [
            (
                0,
                0,
                {
                    "product_id": ln.product_id.id,
                    "product_qty": ln.product_qty,
                    "product_uom_id": ln.product_uom_id.id,
                },
            )
            for ln in sample.formula_line_ids
        ]

        new_bom = Bom.with_context(skip_plm_audit=True).create(
            {
                "product_tmpl_id": target_tmpl.id,
                "code": bom_code,
                "type": "normal",
                "product_qty": sample.batch_qty or 1.0,
                "product_uom_id": sample.batch_uom_id.id or target_tmpl.uom_id.id,
                # Higher sequence => lower priority so regular MOs never pick customer BoM accidentally
                "sequence": 99,
                "version": next_ver,
                "plm_state": "active",
                "is_customer_rnd_bom": True,
                "rnd_partner_id": self.partner_id.id,
                "rnd_sale_order_id": self.sale_order_id.id if self.sale_order_id else False,
                "rnd_request_id": self.id,
                "rnd_sample_id": sample.id,
                "last_change_user_id": self.env.user.id,
                "last_change_summary": _("Tạo BoM riêng cho khách %s từ %s (%s)", self.partner_id.display_name, self.code, sample.name),
                "bom_line_ids": bom_lines,
            }
        )

        # Log into PLM history so Phiên bản BoM keeps full traceability
        self.env["ngminhat.taycat.plm.bom.history"].sudo().create(
            {
                "bom_id": new_bom.id,
                "product_tmpl_id": target_tmpl.id,
                "source": "snapshot",
                "change_type": "snapshot",
                "version_label": new_bom.version_label,
                "summary": _("Khởi tạo BoM riêng khách %s từ %s / %s", self.partner_id.display_name, self.code, sample.name),
                "detail": _("Đơn hàng: %s\nKhách hàng: %s\nSP khách đặt: %s\nSP/BTP gắn BoM: %s\nPhiếu R&D: %s\nMẫu chốt: %s")
                % (
                    self.sale_order_id.name if self.sale_order_id else "—",
                    self.partner_id.display_name,
                    self.product_tmpl_id.display_name if self.product_tmpl_id else "—",
                    target_tmpl.display_name,
                    self.code,
                    sample.name,
                ),
                "user_id": self.env.user.id,
            }
        )

        self.write(
            {
                "result_bom_id": new_bom.id,
                "target_bom_product_tmpl_id": target_tmpl.id,
                "state": "done",
            }
        )
        sample.write({"result_bom_id": new_bom.id})
        # Safe chatter message: NO ingredient quantities!
        self.message_post(body=_("Đã tạo BoM riêng cho khách hàng từ mẫu chốt %s.", sample.name), subtype_xmlid="mail.mt_note")
        return {
            "type": "ir.actions.act_window",
            "name": _("BoM riêng của khách"),
            "res_model": "mrp.bom",
            "res_id": new_bom.id,
            "view_mode": "form",
        }

    def action_open_result_bom(self):
        self.ensure_one()
        if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_qa") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user") and not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
            raise UserError(_("Bạn không có quyền xem BoM."))
        if not self.result_bom_id:
            raise UserError(_("Chưa có BoM riêng nào được tạo."))
        return {
            "type": "ir.actions.act_window",
            "name": _("BoM riêng - %s", self.partner_id.display_name),
            "res_model": "mrp.bom",
            "res_id": self.result_bom_id.id,
            "view_mode": "form",
        }

    def action_view_samples(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Các vòng mẫu - %s", self.code),
            "res_model": "ngminhat.taycat.rnd.sample",
            "view_mode": "list,form",
            "domain": [("request_id", "=", self.id)],
            "context": {"default_request_id": self.id},
        }

    def action_cancel(self):
        for rec in self:
            if rec.state == "done":
                raise UserError(_("Không thể hủy phiếu đã tạo BoM riêng cho khách."))
            rec.state = "cancel"
            rec.message_post(body=_("Đã hủy phiếu yêu cầu R&D."), subtype_xmlid="mail.mt_note")
        return True

    def action_reset_draft(self):
        for rec in self:
            if rec.state == "cancel":
                rec.state = "draft"
                rec.message_post(body=_("Đã khôi phục phiếu về trạng thái Mới."), subtype_xmlid="mail.mt_note")
        return True
