# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class NgminhatTaycatForecastEvent(models.Model):
    _name = "ngminhat.taycat.forecast.event"
    _description = "Dịp Lễ, Tết & Sự kiện đặc biệt (Dự báo bán hàng)"
    _order = "date_start desc, priority desc, id desc"

    name = fields.Char(string="Tên dịp / Sự kiện", required=True)
    code = fields.Char(string="Mã", index=True)
    event_type = fields.Selection(
        [
            ("tet", "Tết Nguyên Đán"),
            ("holiday", "Lễ lớn"),
            ("special", "Dịp đặc biệt / Mùa vụ"),
        ],
        string="Phân loại",
        required=True,
        default="special",
        index=True,
    )
    date_start = fields.Date(string="Từ ngày", required=True, index=True)
    date_end = fields.Date(string="Đến ngày", required=True, index=True)
    year = fields.Integer(
        string="Năm",
        compute="_compute_meta",
        store=True,
        index=True,
    )
    duration_days = fields.Integer(
        string="Số ngày",
        compute="_compute_meta",
        store=True,
    )
    uplift_percent = fields.Float(
        string="Hệ số tăng/giảm (%)",
        default=0.0,
        help="Tỷ lệ điều chỉnh dự báo khi áp dụng hệ số Lễ/Tết (ví dụ: 30 nghĩa là +30%, -10 nghĩa là -10%).",
    )
    priority = fields.Integer(
        string="Độ ưu tiên",
        default=10,
        help="Khi hai dịp có ngày trùng nhau, dịp có độ ưu tiên cao hơn sẽ được chọn để gắn nhãn báo cáo (không nhân đôi dữ liệu).",
    )
    color = fields.Integer(string="Màu nhãn", default=1)
    active = fields.Boolean(string="Hoạt động", default=True)
    notes = fields.Text(string="Ghi chú")

    @api.depends("date_start", "date_end")
    def _compute_meta(self):
        for rec in self:
            if rec.date_start:
                rec.year = rec.date_start.year
            else:
                rec.year = 0
            if rec.date_start and rec.date_end and rec.date_end >= rec.date_start:
                rec.duration_days = (rec.date_end - rec.date_start).days + 1
            else:
                rec.duration_days = 0

    @api.constrains("date_start", "date_end")
    def _check_dates(self):
        for rec in self:
            if rec.date_start and rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError(_("Ngày kết thúc phải lớn hơn hoặc bằng ngày bắt đầu."))
