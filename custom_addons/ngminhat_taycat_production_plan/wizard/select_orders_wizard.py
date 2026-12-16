from datetime import datetime, time

from odoo import api, fields, models


class NgminhatTaycatPlanSelectOrdersWizard(models.TransientModel):
    """Filter and select daily sale orders to add into a production plan."""

    _name = "ngminhat.taycat.plan.select.orders.wizard"
    _description = "Chọn đơn hàng vào kế hoạch SX"

    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Phiếu kế hoạch",
        required=True,
        readonly=True,
    )
    date_from = fields.Date(string="Từ ngày", default=fields.Date.context_today)
    date_to = fields.Date(string="Đến ngày", default=fields.Date.context_today)
    channel = fields.Selection(
        [
            ("all", "Tất cả kênh"),
            ("odoo", "Odoo thường"),
            ("tiktok", "TikTok Shop"),
            ("shopee", "Shopee"),
        ],
        string="Kênh bán",
        default="all",
        required=True,
    )
    state_filter = fields.Selection(
        [
            ("sale_draft", "Đơn đã xác nhận & Báo giá"),
            ("sale", "Chỉ đơn đã xác nhận"),
        ],
        string="Trạng thái đơn",
        default="sale_draft",
        required=True,
    )
    search_query = fields.Char(
        string="Tìm kiếm (Đơn / Khách / SP)",
        help="Nhập mã đơn, mã sàn, tên/SĐT khách hàng hoặc tên/mã sản phẩm để lọc nhanh.",
    )
    exclude_planned = fields.Boolean(
        string="Ẩn đơn đã lập kế hoạch",
        default=True,
    )
    available_order_ids = fields.Many2many(
        "sale.order",
        "ngminhat_plan_wiz_avail_order_rel",
        "wizard_id",
        "order_id",
        compute="_compute_available_orders",
        string="Đơn khả dụng",
    )
    available_count = fields.Integer(
        string="Số đơn lọc được",
        compute="_compute_available_orders",
    )
    order_ids = fields.Many2many(
        "sale.order",
        "ngminhat_plan_wiz_selected_order_rel",
        "wizard_id",
        "order_id",
        string="Đơn hàng được chọn",
    )

    @api.depends("date_from", "date_to", "channel", "state_filter", "exclude_planned", "search_query", "plan_id")
    def _compute_available_orders(self):
        SaleOrder = self.env["sale.order"]
        has_order_type = "order_type" in SaleOrder._fields
        for wiz in self:
            domain = []
            if wiz.state_filter == "sale":
                domain.append(("state", "=", "sale"))
            else:
                domain.append(("state", "in", ["draft", "sent", "sale"]))

            if wiz.date_from:
                dt_from = datetime.combine(wiz.date_from, time.min)
                domain.append(("date_order", ">=", fields.Datetime.to_string(dt_from)))
            if wiz.date_to:
                dt_to = datetime.combine(wiz.date_to, time.max)
                domain.append(("date_order", "<=", fields.Datetime.to_string(dt_to)))

            if has_order_type and wiz.channel != "all":
                if wiz.channel == "odoo":
                    domain.extend(["|", ("order_type", "=", "odoo"), ("order_type", "=", False)])
                else:
                    domain.append(("order_type", "=", wiz.channel))

            q = (wiz.search_query or "").strip()
            if q:
                search_terms = [
                    ("name", "ilike", q),
                    ("partner_id.name", "ilike", q),
                    ("partner_id.phone", "ilike", q),
                    ("client_order_ref", "ilike", q),
                    ("order_line.product_id.name", "ilike", q),
                    ("order_line.product_id.default_code", "ilike", q),
                ]
                for extra_f in ("shopee_ordersn", "tiktok_order_id", "tiktok_ordersn"):
                    if extra_f in SaleOrder._fields:
                        search_terms.append((extra_f, "ilike", q))
                for _ in range(len(search_terms) - 1):
                    domain.append("|")
                domain.extend(search_terms)

            existing_ids = wiz.plan_id.order_ids.mapped("order_id").ids
            if wiz.exclude_planned:
                other_planned = (
                    self.env["ngminhat.taycat.plan.order"]
                    .search([("plan_id.state", "!=", "cancel")])
                    .mapped("order_id")
                    .ids
                )
                excluded = list(set(existing_ids) | set(other_planned))
            else:
                excluded = existing_ids

            if excluded:
                domain.append(("id", "not in", excluded))

            orders = SaleOrder.search(domain, order="date_order desc, id desc", limit=200)
            wiz.available_order_ids = orders
            wiz.available_count = len(orders)

    def _reopen_wizard(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_select_all_available(self):
        """Append all orders matching the current filter & search into selection."""
        self.ensure_one()
        self.order_ids = [(4, oid) for oid in self.available_order_ids.ids]
        return self._reopen_wizard()

    def action_clear_selection(self):
        """Clear all currently selected orders in the wizard."""
        self.ensure_one()
        self.order_ids = [(5, 0, 0)]
        return self._reopen_wizard()

    def action_refresh_search(self):
        """Force UI refresh for the current search query."""
        self.ensure_one()
        return self._reopen_wizard()

    def action_add_orders(self):
        """Add selected orders into the plan and recalculate batches & materials."""
        self.ensure_one()
        PlanOrder = self.env["ngminhat.taycat.plan.order"]
        existing_ids = set(self.plan_id.order_ids.mapped("order_id").ids)
        for order in self.order_ids:
            if order.id not in existing_ids:
                PlanOrder.create(
                    {
                        "plan_id": self.plan_id.id,
                        "order_id": order.id,
                        "include_in_calc": True,
                    }
                )
        if self.plan_id.state == "draft":
            self.plan_id.action_compute_plan()
        return {"type": "ir.actions.act_window_close"}
