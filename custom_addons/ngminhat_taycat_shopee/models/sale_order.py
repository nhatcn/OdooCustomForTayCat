from datetime import datetime, timedelta, timezone
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

SHOPEE_ORDER_STATUS_SELECTION = [
    ("UNPAID", "Chờ thanh toán"),
    ("READY_TO_SHIP", "Chờ lấy hàng"),
    ("PROCESSED", "Đã xử lý / Chờ giao"),
    ("RETRY_SHIP", "Lấy hàng lại"),
    ("SHIPPED", "Đang giao hàng"),
    ("TO_CONFIRM_RECEIVE", "Chờ xác nhận nhận hàng"),
    ("TO_RETURN", "Trả hàng / Hoàn tiền"),
    ("IN_CANCEL", "Đang yêu cầu hủy"),
    ("COMPLETED", "Hoàn thành"),
    ("CANCELLED", "Đã hủy"),
    ("INVOICE_PENDING", "Chờ xuất hóa đơn"),
]

VALID_SHOPEE_ORDER_STATUSES = {code for code, _label in SHOPEE_ORDER_STATUS_SELECTION}


def normalize_shopee_order_status(raw_status):
    """Normalize raw Shopee v2 order_status strings to valid Selection keys."""
    if not raw_status:
        return False
    key = str(raw_status).strip().upper()
    if key == "CANCEL":
        key = "CANCELLED"
    return key if key in VALID_SHOPEE_ORDER_STATUSES else False


class SaleOrder(models.Model):
    _inherit = "sale.order"

    shopee_id = fields.Many2one("shopee.shop", string="Shopee Shop", ondelete="set null")
    shopee_region = fields.Char("Shopee Region")
    shopee_currency = fields.Char("Shopee Currency")
    shopee_tracking_no = fields.Char("Shopee Tracking No.", index=True)
    shopee_days_to_ship = fields.Integer("Shopee Days To Ship")
    shopee_payment_method = fields.Char("Shopee Payment Method")
    shopee_message_to_seller = fields.Char("Shopee Buyer Message")
    shopee_note = fields.Char("Shopee Note")
    shopee_dropshipper = fields.Char("Shopee Dropshipper")
    shopee_cancel_by = fields.Char("Shopee Cancelled By")
    shopee_fm_tn = fields.Char("Shopee First-Mile Tracking")
    shopee_cancel_reason = fields.Char("Shopee Cancel Reason")
    shopee_buyer_cancel_reason = fields.Char("Shopee Buyer Cancel Reason")
    shopee_order_flag = fields.Char("Shopee Order Flag")
    shopee_service_code = fields.Char("Shopee Service Code")
    shopee_message = fields.Char("Shopee Message")
    shopee_order_status = fields.Selection(
        SHOPEE_ORDER_STATUS_SELECTION,
        string="Trạng thái Shopee",
        index=True,
    )
    shopee_order_status_str = fields.Char("Nhãn trạng thái Shopee")
    shopee_seller_order_status = fields.Char("Shopee Seller Status")
    shopee_waybill = fields.Text("Shopee Waybill")
    shopee_cod = fields.Boolean("Shopee COD")
    shopee_total_amount = fields.Float("Shopee Total Amount")
    shopee_escrow_amount = fields.Float("Shopee Escrow Amount")
    shopee_escrow_tax = fields.Float("Shopee Escrow Tax")
    shopee_shipping_fee_paid_by_buyer = fields.Float("Shopee Buyer Shipping Fee")
    shopee_create_time = fields.Datetime("Shopee Created At")
    shopee_update_time = fields.Datetime("Shopee Updated At")
    shopee_pay_time = fields.Datetime("Shopee Paid At")
    shopee_ship_by_date = fields.Datetime("Shopee Ship By Date")

    def init(self):
        super().init()
        valid_list = "', '".join(sorted(VALID_SHOPEE_ORDER_STATUSES))
        self.env.cr.execute(
            f"""
            UPDATE sale_order
               SET shopee_order_status = CASE
                   WHEN UPPER(TRIM(shopee_order_status)) = 'CANCEL' THEN 'CANCELLED'
                   WHEN UPPER(TRIM(shopee_order_status)) IN ('{valid_list}') THEN UPPER(TRIM(shopee_order_status))
                   ELSE NULL
               END
             WHERE shopee_order_status IS NOT NULL
               AND (
                   shopee_order_status <> UPPER(TRIM(shopee_order_status))
                   OR UPPER(TRIM(shopee_order_status)) NOT IN ('{valid_list}')
               )
            """
        )

    @api.model
    def _cron_update_shopee_order_revenue(self, days=30):
        """Sync escrow/revenue amounts for Shopee sale orders updated within the last N days."""
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=max(1, int(days or 30)))
        orders = self.sudo().search(
            [
                ("order_type", "=", "shopee"),
                ("order_number", "!=", False),
                ("shopee_id", "!=", False),
                "|",
                ("shopee_update_time", ">=", cutoff),
                ("date_order", ">=", cutoff),
            ],
            order="shopee_update_time desc, id desc",
            limit=30,
        )
        updated = 0
        for so in orders:
            shop = so.shopee_id
            if not shop or not shop.access_token:
                continue
            try:
                app = shop._ensure_app()
                res = app._call_shopee_api(
                    "GET",
                    "/api/v2/payment/get_escrow_detail",
                    shop=shop,
                    params={"order_sn": so.order_number},
                    activity="get_escrow_detail",
                    model_name="sale.order",
                )
                resp = res.get("response") or {}
                income = resp.get("order_income") or {}
                escrow_amt = float(income.get("escrow_amount") or 0.0)
                escrow_tax = float(income.get("escrow_tax") or 0.0)
                buyer_total = float(income.get("buyer_total_amount") or 0.0)
                vals = {}
                if escrow_amt or so.shopee_escrow_amount:
                    vals["shopee_escrow_amount"] = escrow_amt
                if escrow_tax or so.shopee_escrow_tax:
                    vals["shopee_escrow_tax"] = escrow_tax
                if buyer_total:
                    vals["shopee_total_amount"] = buyer_total
                if vals:
                    so.write(vals)
                    updated += 1
            except Exception as exc:
                _logger.warning("Shopee escrow sync skipped for %s: %s", so.order_number, exc)
        _logger.info("Shopee _cron_update_shopee_order_revenue updated %s/%s orders.", updated, len(orders))
        return True
