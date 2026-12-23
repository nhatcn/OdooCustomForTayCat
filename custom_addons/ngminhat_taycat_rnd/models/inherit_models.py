# -*- coding: utf-8 -*-
from odoo import fields, models, _


class SaleOrderRnd(models.Model):
    _inherit = "sale.order"

    rnd_request_ids = fields.One2many("ngminhat.taycat.rnd.request", "sale_order_id", string="Yêu cầu mẫu thử R&D")
    rnd_request_count = fields.Integer("Số yêu cầu R&D", compute="_compute_rnd_request_count")

    def _compute_rnd_request_count(self):
        Request = self.env["ngminhat.taycat.rnd.request"].sudo()
        for order in self:
            order.rnd_request_count = Request.search_count([("sale_order_id", "=", order.id)])

    def action_create_rnd_request(self):
        self.ensure_one()
        first_product_tmpl = False
        for line in self.order_line:
            if line.product_id and line.product_id.type != "service":
                first_product_tmpl = line.product_id.product_tmpl_id.id
                break
        return {
            "type": "ir.actions.act_window",
            "name": _("Tạo yêu cầu Mẫu thử R&D"),
            "res_model": "ngminhat.taycat.rnd.request",
            "view_mode": "form",
            "context": {
                "default_sale_order_id": self.id,
                "default_partner_id": self.partner_id.id,
                "default_salesperson_id": self.user_id.id or self.env.user.id,
                "default_product_tmpl_id": first_product_tmpl,
                "default_name": _("Mẫu thử R&D - %s (%s)", self.partner_id.display_name, self.name),
            },
        }

    def action_view_rnd_requests(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Mẫu thử R&D - %s", self.name),
            "res_model": "ngminhat.taycat.rnd.request",
            "view_mode": "list,kanban,form",
            "domain": [("sale_order_id", "=", self.id)],
            "context": {
                "default_sale_order_id": self.id,
                "default_partner_id": self.partner_id.id,
            },
        }


class ResPartnerRnd(models.Model):
    _inherit = "res.partner"

    rnd_request_ids = fields.One2many("ngminhat.taycat.rnd.request", "partner_id", string="Lịch sử mẫu thử R&D")
    rnd_request_count = fields.Integer("Số mẫu thử R&D", compute="_compute_rnd_request_count")

    def _compute_rnd_request_count(self):
        Request = self.env["ngminhat.taycat.rnd.request"].sudo()
        for partner in self:
            partner.rnd_request_count = Request.search_count([("partner_id", "child_of", partner.id)])

    def action_view_rnd_requests(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Mẫu thử & Công thức - %s", self.display_name),
            "res_model": "ngminhat.taycat.rnd.request",
            "view_mode": "list,kanban,form",
            "domain": [("partner_id", "child_of", self.id)],
            "context": {"default_partner_id": self.id},
        }


class MrpBomRnd(models.Model):
    _inherit = "mrp.bom"

    is_customer_rnd_bom = fields.Boolean("BoM riêng khách hàng (R&D)", default=False, copy=False, index=True)
    rnd_partner_id = fields.Many2one("res.partner", string="Khách hàng áp dụng (R&D)", copy=False, index=True)
    rnd_sale_order_id = fields.Many2one("sale.order", string="Đơn hàng R&D nguồn", copy=False)
    rnd_request_id = fields.Many2one("ngminhat.taycat.rnd.request", string="Phiếu R&D nguồn", copy=False)
    rnd_sample_id = fields.Many2one("ngminhat.taycat.rnd.sample", string="Vòng mẫu chốt", copy=False)
