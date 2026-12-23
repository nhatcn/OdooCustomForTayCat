# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import AccessError


class TaycatRndConfig(models.TransientModel):
    _name = "ngminhat.taycat.rnd.config"
    _description = "Cấu hình phân công mặc định Mẫu thử R&D"

    default_rnd_user_id = fields.Many2one(
        "res.users",
        string="Phụ trách R&D mặc định",
        domain="[('share', '=', False)]",
        help="Tự động gán làm người phụ trách R&D chính khi Sale tạo hoặc gửi phiếu yêu cầu.",
    )
    notify_rnd_user_ids = fields.Many2many(
        "res.users",
        "ngminhat_taycat_rnd_cfg_rnd_rel",
        "config_id",
        "user_id",
        string="Nhân sự R&D cùng nhận nhắc việc",
        domain="[('share', '=', False)]",
        help="Các nhân sự R&D phụ / trưởng nhóm sẽ cùng được theo dõi và nhận nhắc việc khi có phiếu mới hoặc QA trả mẫu.",
    )
    default_qa_user_id = fields.Many2one(
        "res.users",
        string="Phụ trách QA/QC mặc định",
        domain="[('share', '=', False)]",
        help="Tự động gán làm người phụ trách QA/QC chính khi tạo phiếu hoặc khi R&D gửi mẫu sang QA.",
    )
    notify_qa_user_ids = fields.Many2many(
        "res.users",
        "ngminhat_taycat_rnd_cfg_qa_rel",
        "config_id",
        "user_id",
        string="Nhân sự QA/QC cùng nhận nhắc việc",
        domain="[('share', '=', False)]",
        help="Các nhân sự QA/QC khác sẽ cùng nhận nhắc việc khi R&D gửi mẫu chờ đánh giá.",
    )
    default_deadline_days = fields.Integer(
        "Số ngày hạn gửi mẫu mặc định",
        default=3,
        help="Tự gợi ý 'Ngày cần gửi mẫu = Hôm nay + số ngày' khi Sale tạo phiếu (đặt 0 nếu không muốn tự điền).",
    )
    auto_grant_groups = fields.Boolean(
        "Tự động cấp quyền R&D / QA cho nhân sự được chọn",
        default=True,
        help="Đảm bảo các nhân sự được chọn ở trên có đủ quyền vào làm mẫu R&D hoặc đánh giá QA mà không bị lỗi thiếu quyền.",
    )

    @api.model
    def _parse_user_ids(self, raw):
        if not raw:
            return []
        ids = []
        for part in str(raw).split(","):
            part = part.strip()
            if part.isdigit():
                ids.append(int(part))
        if not ids:
            return []
        return self.env["res.users"].sudo().search([("id", "in", ids), ("active", "=", True)]).ids

    @api.model
    def get_assignment_defaults(self):
        ICP = self.env["ir.config_parameter"].sudo()
        Users = self.env["res.users"].sudo()

        def _valid_uid(key):
            raw = (ICP.get_param(key, "") or "").strip()
            if raw.isdigit():
                u = Users.search([("id", "=", int(raw)), ("active", "=", True)], limit=1)
                return u.id if u else False
            return False

        try:
            days = max(0, int(ICP.get_param("ngminhat_taycat_rnd.default_deadline_days", "3") or 0))
        except (TypeError, ValueError):
            days = 3

        rnd_uid = _valid_uid("ngminhat_taycat_rnd.default_rnd_user_id")
        qa_uid = _valid_uid("ngminhat_taycat_rnd.default_qa_user_id")
        rnd_extra = self._parse_user_ids(ICP.get_param("ngminhat_taycat_rnd.notify_rnd_user_ids", ""))
        qa_extra = self._parse_user_ids(ICP.get_param("ngminhat_taycat_rnd.notify_qa_user_ids", ""))

        if not rnd_uid and rnd_extra:
            rnd_uid = rnd_extra[0]
        if not qa_uid and qa_extra:
            qa_uid = qa_extra[0]

        return {
            "rnd_user_id": rnd_uid,
            "rnd_notify_ids": rnd_extra,
            "qa_user_id": qa_uid,
            "qa_notify_ids": qa_extra,
            "deadline_days": days,
        }

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        cfg = self.get_assignment_defaults()
        res.update(
            {
                "default_rnd_user_id": cfg["rnd_user_id"],
                "notify_rnd_user_ids": [(6, 0, cfg["rnd_notify_ids"])],
                "default_qa_user_id": cfg["qa_user_id"],
                "notify_qa_user_ids": [(6, 0, cfg["qa_notify_ids"])],
                "default_deadline_days": cfg["deadline_days"],
            }
        )
        return res

    def _persist_config(self):
        for rec in self:
            if not self.env.user.has_group("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_manager"):
                raise AccessError(_("Chỉ Quản lý R&D mới được phép thay đổi cấu hình."))

            ICP = self.env["ir.config_parameter"].sudo()
            ICP.set_param("ngminhat_taycat_rnd.default_rnd_user_id", str(rec.default_rnd_user_id.id or ""))
            ICP.set_param(
                "ngminhat_taycat_rnd.notify_rnd_user_ids",
                ",".join(str(uid) for uid in rec.notify_rnd_user_ids.ids),
            )
            ICP.set_param("ngminhat_taycat_rnd.default_qa_user_id", str(rec.default_qa_user_id.id or ""))
            ICP.set_param(
                "ngminhat_taycat_rnd.notify_qa_user_ids",
                ",".join(str(uid) for uid in rec.notify_qa_user_ids.ids),
            )
            ICP.set_param("ngminhat_taycat_rnd.default_deadline_days", str(max(0, int(rec.default_deadline_days or 0))))

            if rec.auto_grant_groups:
                rnd_group = self.env.ref("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_user").sudo()
                qa_group = self.env.ref("ngminhat_taycat_rnd.group_ngminhat_taycat_rnd_qa").sudo()
                rnd_users = (rec.default_rnd_user_id | rec.notify_rnd_user_ids).sudo()
                qa_users = (rec.default_qa_user_id | rec.notify_qa_user_ids).sudo()
                if rnd_users:
                    rnd_group.write({"users": [(4, u.id) for u in rnd_users]})
                if qa_users:
                    qa_group.write({"users": [(4, u.id) for u in qa_users]})

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._persist_config()
        return records

    def write(self, vals):
        res = super().write(vals)
        self._persist_config()
        return res

    def action_save_config(self):
        self.ensure_one()
        self._persist_config()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Mẫu thử R&D"),
                "message": _("Đã lưu cấu hình phân công mặc định cho R&D và QA/QC."),
                "type": "success",
                "sticky": False,
            },
        }
