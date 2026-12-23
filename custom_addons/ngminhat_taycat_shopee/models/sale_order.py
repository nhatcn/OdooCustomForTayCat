from datetime import datetime, timedelta, timezone
import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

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
    shopee_has_unlinked_product = fields.Boolean("Đơn có SP chưa map", default=False, index=True, copy=False)
    shopee_unlinked_product_msg = fields.Text("Chi tiết SP chưa map", copy=False)

    def action_remap_shopee_products(self):
        """Re-resolve unmapped Shopee lines against ecommerce.product / SKU while preserving Shopee prices."""
        Queue = self.env["shopee.queue.order"].sudo()
        for order in self:
            if order.order_type != "shopee":
                continue
            unlinked_lines = order.order_line.filtered(
                lambda l: not l.display_type and (l.shopee_is_unlinked or l.product_id.default_code == "SHOPEE_UNMAPPED")
            )
            if not unlinked_lines:
                if order.shopee_has_unlinked_product or order.shopee_unlinked_product_msg:
                    order.write({"shopee_has_unlinked_product": False, "shopee_unlinked_product_msg": False})
                continue
            if order.state not in ("draft", "sent"):
                if len(self) == 1:
                    raise UserError(_("Chỉ có thể cập nhật lại sản phẩm khi đơn hàng Shopee còn ở trạng thái Nháp/Báo giá."))
                continue

            remaining_msgs = []
            for line in unlinked_lines:
                item_id = (line.shopee_item_id or "").strip()
                model_id = (line.shopee_variation_id or "").strip()
                sku = (line.shopee_sku or "").strip()
                variant, is_unlinked, u_msg = Queue._resolve_shopee_product_parts(item_id, model_id, sku, line.name)
                if not is_unlinked and variant:
                    orig_price = line.price_unit
                    clean_name = line.name or variant.display_name
                    if clean_name.startswith("[Chưa map] "):
                        clean_name = clean_name[len("[Chưa map] "):]
                    line.write(
                        {
                            "product_id": variant.id,
                            "name": clean_name,
                            "price_unit": orig_price,
                            "shopee_is_unlinked": False,
                        }
                    )
                else:
                    remaining_msgs.append(u_msg or line.name)

            still_unlinked = any(
                not l.display_type and (l.shopee_is_unlinked or l.product_id.default_code == "SHOPEE_UNMAPPED")
                for l in order.order_line
            )
            order.write(
                {
                    "shopee_has_unlinked_product": still_unlinked,
                    "shopee_unlinked_product_msg": "\n".join(remaining_msgs) if still_unlinked and remaining_msgs else False,
                }
            )
        return True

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


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    shopee_item_id = fields.Char("Shopee Item ID", index=True, copy=False)
    shopee_variation_id = fields.Char("Shopee Model ID", copy=False)
    shopee_sku = fields.Char("Shopee SKU", copy=False)
    shopee_is_unlinked = fields.Boolean("Chưa map SP Shopee", default=False, copy=False)
