from datetime import datetime, timedelta, timezone
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

TIKTOK_ORDER_STATUS_SELECTION = [
    ("UNPAID", "Unpaid"),
    ("ON_HOLD", "On Hold"),
    ("AWAITING_SHIPMENT", "Awaiting Shipment"),
    ("PARTIALLY_SHIPPING", "Partially Shipping"),
    ("AWAITING_COLLECTION", "Awaiting Collection"),
    ("IN_TRANSIT", "In Transit"),
    ("DELIVERED", "Delivered"),
    ("COMPLETED", "Completed"),
    ("CANCELLED", "Cancelled"),
]

TIKTOK_LEGACY_ORDER_STATUS_MAP = {
    "100": "UNPAID",
    "105": "ON_HOLD",
    "111": "AWAITING_SHIPMENT",
    "112": "AWAITING_COLLECTION",
    "114": "PARTIALLY_SHIPPING",
    "121": "IN_TRANSIT",
    "122": "DELIVERED",
    "130": "COMPLETED",
    "140": "CANCELLED",
    "CANCEL": "CANCELLED",
}

VALID_TIKTOK_ORDER_STATUSES = {code for code, _label in TIKTOK_ORDER_STATUS_SELECTION}

TIKTOK_CRON_TIME_TYPES = [
    ("minute", "Minutes"),
    ("hour", "Hours"),
    ("day", "Days"),
    ("month", "Month"),
]

TIKTOK_PRODUCT_SYNC_STATUS_SELECTION = [
    ("ALL", "All"),
    ("DRAFT", "Draft"),
    ("PENDING", "Pending"),
    ("FAILED", "Failed"),
    ("ACTIVATE", "Live"),
    ("SELLER_DEACTIVATED", "Seller deactivated"),
    ("PLATFORM_DEACTIVATED", "Platform Deactivated"),
    ("FREEZE", "Freeze"),
    ("DELETED", "DELETED"),
]


def normalize_tiktok_order_status(raw_status):
    """Normalize legacy TikTok numeric status codes or API v2 strings to Selection keys."""
    if raw_status is None:
        return False
    key = str(raw_status).strip().upper()
    if not key or key == "0":
        return False
    mapped = TIKTOK_LEGACY_ORDER_STATUS_MAP.get(key, key)
    return mapped if mapped in VALID_TIKTOK_ORDER_STATUSES else False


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
    tiktok_order_status = fields.Selection(
        TIKTOK_ORDER_STATUS_SELECTION,
        string="TikTok Status",
        index=True,
    )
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

    def _auto_init(self):
        """Migrate legacy numeric TikTok order status codes to readable Selection keys."""
        res = super()._auto_init()
        self.env.cr.execute(
            """
            UPDATE sale_order
               SET tiktok_order_status = CASE UPPER(TRIM(tiktok_order_status))
                   WHEN '100' THEN 'UNPAID'
                   WHEN '105' THEN 'ON_HOLD'
                   WHEN '111' THEN 'AWAITING_SHIPMENT'
                   WHEN '112' THEN 'AWAITING_COLLECTION'
                   WHEN '114' THEN 'PARTIALLY_SHIPPING'
                   WHEN '121' THEN 'IN_TRANSIT'
                   WHEN '122' THEN 'DELIVERED'
                   WHEN '130' THEN 'COMPLETED'
                   WHEN '140' THEN 'CANCELLED'
                   WHEN 'CANCEL' THEN 'CANCELLED'
                   ELSE UPPER(TRIM(tiktok_order_status))
               END
             WHERE tiktok_order_status IS NOT NULL
               AND (
                   UPPER(TRIM(tiktok_order_status)) IN (
                       '100', '105', '111', '112', '114', '121', '122', '130', '140', 'CANCEL'
                   )
                   OR tiktok_order_status <> UPPER(TRIM(tiktok_order_status))
               )
            """
        )
        self.env.cr.execute(
            """
            UPDATE sale_order
               SET tiktok_ext_status = NULL
             WHERE TRIM(tiktok_ext_status) = '0'
            """
        )
        return res

    @api.model
    def cron_get_daily_order_list(self):
        """Fetch updated TikTok orders within the configured company time range for active connected shops."""
        shops = self.env["tiktok.shop"].sudo().search(
            [("active", "=", True), ("is_active", "=", True), ("state", "=", "connect"), ("access_token", "!=", False)]
        )
        now_utc = datetime.now(timezone.utc)
        for shop in shops:
            try:
                company = shop.company_id or self.env.company
                amount = company.tiktok_cron_orders_day if company.tiktok_cron_orders_day and company.tiktok_cron_orders_day > 0 else 6
                unit = company.tiktok_cron_time_type or "day"
                if unit == "minute":
                    delta = timedelta(minutes=amount)
                elif unit == "hour":
                    delta = timedelta(hours=amount)
                elif unit == "month":
                    delta = timedelta(days=30 * amount)
                else:
                    delta = timedelta(days=amount)
                since_dt = (now_utc - delta).replace(tzinfo=None)
                retrieve_count = company.number_tikTok_orders_retrieve or 50
                page_size = max(1, min(retrieve_count, 100))

                op = self.env["tiktok.import.export.operation"].sudo().create(
                    {
                        "tiktok_shop_id": shop.id,
                        "operations": "import_order",
                        "order_page_size": page_size,
                        "order_update_time_from": since_dt,
                    }
                )
                service = shop._ensure_service()
                op._op_import_orders(service, shop)
            except Exception as exc:
                _logger.warning("TikTok cron_get_daily_order_list skipped/failed for %s: %s", shop.name, exc)
        _logger.info("TikTok cron_get_daily_order_list executed for %s active shop(s).", len(shops))
        return True


class ResCompany(models.Model):
    _inherit = "res.company"

    tiktok_cron_orders_day = fields.Integer("Days", default=6)
    tiktok_cron_time_type = fields.Selection(TIKTOK_CRON_TIME_TYPES, string="Time type", default="day")
    number_tikTok_orders_retrieve = fields.Integer("Number of TikTok orders to retrieve", default=50)
    check_get_by_status_index = fields.Boolean("Get the status as specified", default=True)
    status_tiktok = fields.Selection(TIKTOK_PRODUCT_SYNC_STATUS_SELECTION, string="Status Tiktok", default="ALL")
    block_product_not_connect_to_tiktok_id = fields.Many2one(
        "product.product",
        string="Block product not connect to Tiktok",
        ondelete="set null",
    )
