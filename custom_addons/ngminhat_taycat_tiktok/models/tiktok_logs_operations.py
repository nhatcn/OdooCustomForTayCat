import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class TiktokApiRequest(models.Model):
    _name = "tiktok.api.request"
    _description = "Tiktok API Request Log"
    _order = "id desc"

    name = fields.Char("Name")
    user_id = fields.Many2one("res.users", string="User")
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    url = fields.Char("URL")
    method = fields.Char("Method")
    state = fields.Char("State")
    message = fields.Char("Message")
    res_model = fields.Char("Resource Model")
    res_id = fields.Char("Resource ID")
    headers = fields.Text("Headers")
    payload = fields.Text("Payload")
    params = fields.Text("Params")
    response = fields.Text("Response")


class TiktokQueueOrder(models.Model):
    _name = "tiktok.queue.order"
    _description = "Tiktok Queue Order"
    _order = "id desc"

    name = fields.Char("Name")
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    sale_id = fields.Many2one("sale.order", string="Sale Order", ondelete="set null")
    state_create = fields.Char("State")
    order_id = fields.Char("TikTok Order ID", index=True)
    error = fields.Char("Error")
    message = fields.Char("Message")
    order_data = fields.Text("Order Data")

    @api.model
    def _cron_tiktok_run_create_orders(self):
        """Scheduled hook for processing queued TikTok orders."""
        pending = self.search_count([("state_create", "in", ("draft", "pending", "queue"))])
        _logger.info("TikTok _cron_tiktok_run_create_orders executed (%s pending queue rows).", pending)
        return True


class TiktokWebhook(models.Model):
    _name = "tiktok.webhook"
    _description = "Tiktok Webhook Event"
    _order = "id desc"
    _rec_name = "webhook_type"

    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    webhook_type = fields.Char("Webhook Type")
    state = fields.Char("State")
    data = fields.Text("Data")
    message = fields.Text("Message")
    timestamp = fields.Datetime("Timestamp")

    @api.model
    def _cron_tiktok_run_webhook(self):
        """Scheduled hook for processing queued TikTok webhook events."""
        pending = self.search_count([("state", "in", ("draft", "pending", "new"))])
        _logger.info("TikTok _cron_tiktok_run_webhook executed (%s pending webhook events).", pending)
        return True


class TiktokImportExportOperation(models.Model):
    _name = "tiktok.import.export.operation"
    _description = "Tiktok Operations"
    _order = "id desc"

    tiktok_shop_id = fields.Many2one("tiktok.shop", string="TikTok Shop")
    operations = fields.Selection(
        [
            ("import_order", "Import Orders"),
            ("import_product", "Import Products"),
            ("import_category", "Import Categories"),
            ("import_brand", "Import Brands"),
            ("export_stock", "Update Stock to TikTok"),
        ],
        string="Operation",
        default="import_order",
    )
    product_page_size = fields.Integer("Product Page Size", required=True, default=20)
    order_page_size = fields.Integer("Order Page Size", required=True, default=20)
    product_status = fields.Char("Product Status")
    import_specific_product = fields.Char("Specific Product IDs")
    order_status = fields.Char("Order Status")
    import_specific_order = fields.Char("Specific Order IDs")
    order_create_time_from = fields.Datetime("Order Create From")
    order_create_time_to = fields.Datetime("Order Create To")
    product_create_time_from = fields.Datetime("Product Create From")
    product_create_time_to = fields.Datetime("Product Create To")

    def action_execute(self):
        raise UserError(_("Chức năng đồng bộ API TikTok chưa gắn App Key/Webhook mới; dữ liệu lịch sử và mapping sản phẩm hiện tại đang hoạt động bình thường."))


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ngminhat_taycat_tiktok_auto_confirm = fields.Boolean(
        string="Tự động xác nhận đơn TikTok",
        config_parameter="ngminhat_taycat_tiktok.auto_confirm",
    )
    ngminhat_taycat_tiktok_default_warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Kho mặc định TikTok",
        config_parameter="ngminhat_taycat_tiktok.default_warehouse_id",
    )
