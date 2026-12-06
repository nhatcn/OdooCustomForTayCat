from datetime import datetime, timedelta, timezone
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    order_type = fields.Selection(
        [
            ("odoo", "Odoo"),
            ("tiktok", "TikTok"),
            ("shopee", "Shopee"),
        ],
        string="Sales Channel",
        default="odoo",
        index=True,
    )
    order_number = fields.Char("Platform Order No.", index=True)
    ecommerce_shipping_carrier = fields.Char("Ecommerce Carrier")

    tiktok_shop_id = fields.Many2one("tiktok.shop", string="TikTok Shop", ondelete="set null")
    tiktok_payment_method_id = fields.Many2one("tiktok.payment.method", string="TikTok Payment Method", ondelete="set null")
    tiktok_service_id = fields.Many2one("tiktok.delivery.service", string="TikTok Delivery Service", ondelete="set null")
    tiktok_carrier_id = fields.Many2one("tiktok.delivery.carrier", string="TikTok Carrier", ondelete="set null")
    tiktok_fees_currency_id = fields.Many2one("res.currency", string="TikTok Fees Currency", ondelete="set null")

    tiktok_id = fields.Char("TikTok Order ID", index=True)
    tiktok_order_status = fields.Char("TikTok Status")
    tiktok_warehouse_id = fields.Char("TikTok Warehouse ID")
    tiktok_tracking_number = fields.Char("TikTok Tracking No.", index=True)
    tiktok_buyer_message = fields.Char("TikTok Buyer Message")
    tiktok_cancel_reason = fields.Char("TikTok Cancel Reason")
    tiktok_buyer_uid = fields.Char("Buyer UID")
    tiktok_cancel_order_sla = fields.Char("Cancel SLA")
    tiktok_cancel_user = fields.Char("Cancel User")
    tiktok_seller_note = fields.Char("Seller Note")
    tiktok_cod_risk_type = fields.Char("COD Risk Type")
    tiktok_ext_status = fields.Char("Ext Status")
    tiktok_fulfillment_type = fields.Char("Fulfillment Type")
    tiktok_is_cod = fields.Char("Is COD")
    tiktok_rts_sla = fields.Char("RTS SLA")
    tiktok_tts_sla = fields.Char("TTS SLA")
    check_message_tiktok = fields.Char("Check Message")
    error_message_tiktok = fields.Text("Error Message")
    error_has_product_not_link_msg = fields.Text("Unlinked Product Message")

    tiktok_original_shipping_fee = fields.Float("Original Shipping Fee")
    tiktok_shipping_fee = fields.Float("Shipping Fee")
    tiktok_platform_discount = fields.Float("Platform Discount")
    tiktok_seller_discount = fields.Float("Seller Discount")
    tiktok_shipping_fee_platform_discount = fields.Float("Shipping Platform Discount")
    tiktok_shipping_fee_seller_discount = fields.Float("Shipping Seller Discount")

    tiktok_has_unlinked_product = fields.Boolean("Has Unlinked Product")
    check_has_product_not_link = fields.Boolean("Check Product Not Link")
    tiktok_create_time = fields.Datetime("TikTok Create Time")
    tiktok_update_time = fields.Datetime("TikTok Update Time")

    @api.model
    def cron_get_daily_order_list(self):
        """Fetch updated TikTok orders over the last 48 hours for active connected shops."""
        shops = self.env["tiktok.shop"].sudo().search(
            [("active", "=", True), ("is_active", "=", True), ("state", "=", "connect"), ("access_token", "!=", False)]
        )
        since_dt = (datetime.now(timezone.utc) - timedelta(days=2)).replace(tzinfo=None)
        for shop in shops:
            try:
                op = self.env["tiktok.import.export.operation"].sudo().create(
                    {
                        "tiktok_shop_id": shop.id,
                        "operations": "import_order",
                        "order_page_size": 50,
                        "order_update_time_from": since_dt,
                    }
                )
                service = shop._ensure_service()
                op._op_import_orders(service, shop)
            except Exception as exc:
                _logger.warning("TikTok cron_get_daily_order_list skipped/failed for %s: %s", shop.name, exc)
        _logger.info("TikTok cron_get_daily_order_list executed for %s active shop(s).", len(shops))
        return True
