from datetime import datetime, timedelta, timezone
import json
import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .sale_order import SHOPEE_ORDER_STATUS_SELECTION, normalize_shopee_order_status

_logger = logging.getLogger(__name__)


class ShopeeQueueOrder(models.Model):
    _name = "shopee.queue.order"
    _inherit = ["mail.thread"]
    _description = "Shopee Queue Order"
    _order = "id desc"

    name = fields.Char("Queue Name", index=True)
    order_id = fields.Char("Shopee Order SN", index=True)
    shopee_shop_id = fields.Many2one("shopee.shop", string="Shopee Shop", ondelete="set null", index=True)
    sale_id = fields.Many2one("sale.order", string="Sale Order", ondelete="set null", index=True)
    state_create = fields.Selection(
        [
            ("waiting", "Waiting"),
            ("done", "Done"),
            ("error", "Error"),
            ("draft", "Draft"),
            ("pending", "Pending"),
            ("queue", "Queue"),
        ],
        string="State",
        default="waiting",
        tracking=True,
        index=True,
    )
    message = fields.Char("Message")
    error = fields.Char("Error")
    order_data = fields.Text("Order Payload")

    def _parse_payload(self):
        self.ensure_one()
        raw = self.order_data or "{}"
        try:
            data = json.loads(raw)
        except Exception:
            import ast
            try:
                data = ast.literal_eval(raw)
            except Exception:
                return {}
        if isinstance(data, dict) and "order_list" in data and data["order_list"]:
            return data["order_list"][0]
        return data if isinstance(data, dict) else {}

    def _find_or_create_partner(self, order_info):
        addr = order_info.get("recipient_address") or {}
        buyer_name = (addr.get("name") or order_info.get("buyer_username") or "Shopee Customer").strip()
        phone = (addr.get("phone") or "").strip()
        Partner = self.env["res.partner"].sudo()
        partner = False
        if phone:
            partner = Partner.search([("phone", "=", phone), ("customer_rank", ">", 0)], limit=1)
        if not partner:
            partner = Partner.search([("name", "=", buyer_name), ("customer_rank", ">", 0)], limit=1)
        if partner:
            partner._mark_ecommerce_channel("shopee")
            return partner
        country = self.env["res.country"].sudo().search([("code", "=", order_info.get("region") or "VN")], limit=1)
        partner = Partner.create(
            {
                "name": buyer_name,
                "phone": phone,
                "street": addr.get("full_address") or "",
                "city": addr.get("city") or addr.get("district") or "",
                "country_id": country.id if country else False,
                "customer_rank": 1,
            }
        )
        partner._mark_ecommerce_channel("shopee")
        return partner

    @api.model
    def _get_or_create_unmapped_shopee_product(self):
        Product = self.env["product.product"].sudo().with_context(active_test=False)
        prod = Product.search([("default_code", "=", "SHOPEE_UNMAPPED")], limit=1)
        if prod:
            if not prod.active:
                prod.write({"active": True})
            return prod
        return Product.create(
            {
                "name": "Sản phẩm Shopee chưa map",
                "default_code": "SHOPEE_UNMAPPED",
                "type": "service",
                "sale_ok": True,
                "purchase_ok": False,
                "list_price": 0.0,
                "invoice_policy": "order",
            }
        )

    @api.model
    def _resolve_shopee_product_parts(self, item_id, model_id, sku, display_label=""):
        EcomProd = self.env["ecommerce.product"].sudo()
        Product = self.env["product.product"].sudo()
        ep = False
        if model_id and model_id != "0":
            ep = EcomProd.search([("shopee_item_id", "=", item_id), ("shopee_variation_id", "=", model_id)], limit=1)
        if not ep and item_id and (not model_id or model_id == "0"):
            ep = EcomProd.search([("shopee_item_id", "=", item_id), ("shopee_variation_id", "=", False)], limit=1)
        if not ep and item_id and (not model_id or model_id == "0"):
            ep = EcomProd.search([("shopee_item_id", "=", item_id)], limit=1)

        variant = ep.odoo_variant_id if ep and ep.odoo_variant_id else False
        if not variant and ep and ep.odoo_tmpl_id:
            variant = ep.odoo_tmpl_id.product_variant_id
        if not variant and sku:
            variant = Product.search([("default_code", "=", sku)], limit=1)
            if variant and ep and not ep.odoo_variant_id:
                ep.with_context(skip_shopee_auto_remap=True).write(
                    {"odoo_variant_id": variant.id, "odoo_tmpl_id": variant.product_tmpl_id.id}
                )
        if variant:
            return variant, False, ""

        fallback = self._get_or_create_unmapped_shopee_product()
        label = display_label or sku or item_id or "Shopee Product"
        msg = f"- {label} (item_id: {item_id or 'trống'}, model_id: {model_id or '0'}, SKU: {sku or 'trống'})"
        return fallback, True, msg

    def _create_or_update_sale_order(self):
        """Convert queued Shopee order JSON into a Shopee sale.order."""
        SaleOrder = self.env["sale.order"].sudo()

        processed = 0
        for q in self:
            if not q.order_data:
                continue
            try:
                with self.env.cr.savepoint():
                    info = q._parse_payload()
                    order_sn = str(info.get("order_sn") or q.order_id or "").strip()
                    if not order_sn:
                        q.write({"state_create": "error", "error": "Missing order_sn"})
                        continue

                    existing = q.sale_id or SaleOrder.search([("order_number", "=", order_sn), ("order_type", "=", "shopee")], limit=1)
                    raw_status = str(info.get("order_status") or "").strip()
                    order_status = normalize_shopee_order_status(raw_status)
                    status_label = dict(SHOPEE_ORDER_STATUS_SELECTION).get(order_status, raw_status)
                    create_ts = info.get("create_time")
                    update_ts = info.get("update_time")
                    pay_ts = info.get("pay_time")
                    ship_by_ts = info.get("ship_by_date")

                    def _to_dt(ts):
                        return datetime.fromtimestamp(int(ts), tz=timezone.utc).replace(tzinfo=None) if ts else False

                    if existing:
                        existing.write(
                            {
                                "shopee_order_status": order_status,
                                "shopee_order_status_str": status_label,
                                "shopee_update_time": _to_dt(update_ts),
                                "shopee_tracking_no": info.get("tracking_no") or existing.shopee_tracking_no,
                            }
                        )
                        if existing.shopee_has_unlinked_product and existing.state in ("draft", "sent"):
                            existing.action_remap_shopee_products()
                        q.write({"sale_id": existing.id, "state_create": "done", "message": "OK", "error": False})
                        processed += 1
                        continue

                    partner = q._find_or_create_partner(info)
                    line_vals = []
                    has_unlinked = False
                    unlinked_msgs = []
                    for item in info.get("item_list") or []:
                        item_id = str(item.get("item_id") or "")
                        model_id = str(item.get("model_id") or "")
                        sku = (item.get("model_sku") or item.get("item_sku") or "").strip()
                        item_name = (item.get("item_name") or "").strip()
                        model_name = (item.get("model_name") or "").strip()
                        base_desc = (
                            f"{item_name} ({model_name})"
                            if item_name and model_name
                            else (item_name or model_name or sku or item_id or "Shopee Product")
                        )
                        variant, is_unlinked, u_msg = self._resolve_shopee_product_parts(item_id, model_id, sku, base_desc)
                        qty = float(item.get("model_quantity_purchased") or 1)
                        price = float(item.get("model_discounted_price") or item.get("model_original_price") or 0.0)
                        line_desc = f"[Chưa map] {base_desc}" if is_unlinked else (base_desc or variant.display_name)
                        if is_unlinked:
                            has_unlinked = True
                            unlinked_msgs.append(u_msg)
                        line_vals.append(
                            (
                                0,
                                0,
                                {
                                    "product_id": variant.id,
                                    "name": line_desc,
                                    "product_uom_qty": qty,
                                    "price_unit": price,
                                    "shopee_item_id": item_id,
                                    "shopee_variation_id": model_id,
                                    "shopee_sku": sku,
                                    "shopee_is_unlinked": is_unlinked,
                                },
                            )
                        )

                    if not line_vals:
                        q.write({"state_create": "error", "error": "Shopee order has no line items"})
                        continue

                    pkg_list = info.get("package_list") or []
                    carrier = pkg_list[0].get("shipping_carrier") if pkg_list else info.get("shipping_carrier")
                    so_vals = {
                        "partner_id": partner.id,
                        "order_type": "shopee",
                        "order_number": order_sn,
                        "client_order_ref": order_sn,
                        "shopee_id": q.shopee_shop_id.id if q.shopee_shop_id else False,
                        "shopee_region": info.get("region") or "",
                        "shopee_currency": info.get("currency") or "VND",
                        "shopee_order_status": order_status,
                        "shopee_order_status_str": status_label,
                        "shopee_payment_method": info.get("payment_method") or "",
                        "shopee_cod": bool(info.get("cod")),
                        "shopee_total_amount": float(info.get("total_amount") or 0.0),
                        "shopee_message_to_seller": info.get("message_to_seller") or "",
                        "shopee_note": info.get("note") or "",
                        "ecommerce_shipping_carrier": carrier or "",
                        "shopee_create_time": _to_dt(create_ts),
                        "shopee_update_time": _to_dt(update_ts),
                        "shopee_pay_time": _to_dt(pay_ts),
                        "shopee_ship_by_date": _to_dt(ship_by_ts),
                        "date_order": _to_dt(create_ts) or fields.Datetime.now(),
                        "shopee_has_unlinked_product": has_unlinked,
                        "shopee_unlinked_product_msg": "\n".join(unlinked_msgs) if unlinked_msgs else False,
                        "order_line": line_vals,
                    }
                    so = SaleOrder.create(so_vals)
                    q.write({"sale_id": so.id, "state_create": "done", "message": "OK", "error": False})
                    processed += 1
            except Exception as exc:
                q.write({"state_create": "error", "error": str(exc)[:250]})
        return processed

    @api.model
    def _reprocess_unmapped_error_queues(self):
        stuck = self.sudo().search(
            [
                ("state_create", "=", "error"),
                ("error", "=", "No matching Odoo product SKU mapped"),
                ("sale_id", "=", False),
            ]
        )
        if stuck:
            stuck.write({"state_create": "waiting", "error": False})
            stuck._create_or_update_sale_order()
        return len(stuck)

    @api.model
    def _cron_shopee_run_create_orders(self):
        """Scheduled hook for processing queued Shopee orders (fetching missing details if needed)."""
        pending = self.search(
            [("state_create", "in", ("waiting", "draft", "pending", "queue"))],
            limit=50,
        )
        if pending:
            pending.action_run()
        created_count = len(pending.filtered(lambda q: q.state_create == "done"))
        _logger.info("Shopee _cron_shopee_run_create_orders processed %s/%s queue rows.", created_count, len(pending))
        return True

    @api.model
    def _cron_delete_queue_orders(self, days=30):
        """Remove old completed Shopee queue rows and stale API/webhook logs."""
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=max(1, int(days or 30)))
        self.env.cr.execute(
            "DELETE FROM shopee_queue_order WHERE state_create = 'done' AND sale_id IS NOT NULL AND write_date < %s",
            (cutoff,),
        )
        q_count = self.env.cr.rowcount
        self.env.cr.execute("DELETE FROM log_history_shopee WHERE create_date < %s", (cutoff,))
        log_count = self.env.cr.rowcount
        self.env.cr.execute(
            "DELETE FROM ecommerce_webhook WHERE ecommerce_type = 'shopee' AND state = 'done' AND create_date < %s",
            (cutoff,),
        )
        wh_count = self.env.cr.rowcount
        _logger.info(
            "Shopee cleanup removed %s queue_order, %s log_history_shopee, %s webhook rows.",
            q_count,
            log_count,
            wh_count,
        )
        return True

    def _fetch_missing_order_data(self):
        """Fetch Shopee order detail JSON for queue rows whose order_data payload is empty."""
        opt_fields = "buyer_user_id,buyer_username,item_list,recipient_address,package_list,payment_method,total_amount,shipping_carrier,note,message_to_seller,pay_time"
        default_shop = self.env["shopee.shop"].sudo().search([], limit=1)
        by_shop = {}
        for q in self:
            if q.order_data and q._parse_payload():
                continue
            if not q.order_id:
                q.write({"state_create": "error", "error": "Missing Shopee Order SN"})
                continue
            shop = q.shopee_shop_id or default_shop
            if not shop:
                q.write({"state_create": "error", "error": "No active Shopee Shop configured"})
                continue
            by_shop.setdefault(shop, []).append(q)

        for shop, queues in by_shop.items():
            try:
                app = shop._ensure_app()
            except Exception as exc:
                for q in queues:
                    q.write({"state_create": "error", "error": str(exc)[:250]})
                continue
            for idx in range(0, len(queues), 50):
                batch = queues[idx : idx + 50]
                sns = [q.order_id.strip() for q in batch if q.order_id]
                try:
                    detail_res = app._call_shopee_api(
                        "GET",
                        "/api/v2/order/get_order_detail",
                        shop=shop,
                        params={
                            "order_sn_list": ",".join(sns),
                            "response_optional_fields": opt_fields,
                        },
                        activity="get_order_detail",
                        model_name="shopee.queue.order",
                    )
                except Exception as exc:
                    for q in batch:
                        q.write({"state_create": "error", "error": str(exc)[:250]})
                    continue
                by_sn = {
                    str(info.get("order_sn") or ""): info
                    for info in ((detail_res.get("response") or {}).get("order_list") or [])
                    if info.get("order_sn")
                }
                for q in batch:
                    info = by_sn.get((q.order_id or "").strip())
                    if info:
                        q.write(
                            {
                                "order_data": json.dumps({"order_list": [info]}, ensure_ascii=False),
                                "shopee_shop_id": shop.id,
                                "error": False,
                            }
                        )
                    else:
                        q.write({"state_create": "error", "error": "Order detail not returned by Shopee API"})

    def action_run(self):
        """Manually run selected Shopee queue rows: fetch detail if missing, then create/update sale.order."""
        self._fetch_missing_order_data()
        ready = self.filtered(lambda q: q.order_data and q._parse_payload())
        if ready:
            ready._create_or_update_sale_order()
        return True


class LogHistoryShopee(models.Model):
    _name = "log.history.shopee"
    _description = "Log Shopee"
    _rec_name = "activity_selection"
    _order = "id desc"

    shopee_shop_id = fields.Many2one("shopee.shop", string="Shopee Shop", ondelete="set null")
    activity_selection = fields.Char("Activity")
    state = fields.Char("State")
    model = fields.Char("Model")
    url = fields.Char("URL")
    payload = fields.Char("Payload")
    data = fields.Char("Response Data")
    error = fields.Char("Error")
    date_sync = fields.Datetime("Sync Date")


class EcommerceWebhook(models.Model):
    _name = "ecommerce.webhook"
    _description = "Shopee Webhook Log"
    _order = "id desc"

    name = fields.Char("Webhook Name")
    state = fields.Char("State")
    ecommerce_type = fields.Char("Platform", default="shopee")
    data_input = fields.Text("Data Input")
    message = fields.Text("Message")
    error = fields.Text("Error")

    @api.model
    def _cron_process_shopee_webhooks(self):
        """Convert incoming Shopee webhook events containing order_sn into queue rows and sync them."""
        hooks = self.search([("ecommerce_type", "=", "shopee"), ("state", "=", "new")], limit=100)
        Queue = self.env["shopee.queue.order"].sudo()
        Shop = self.env["shopee.shop"].sudo()
        queued = Queue
        for hook in hooks:
            try:
                payload = json.loads(hook.data_input or "{}")
            except Exception as exc:
                hook.write({"state": "error", "error": str(exc)[:250]})
                continue
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            order_sn = str(data.get("ordersn") or payload.get("ordersn") or payload.get("order_sn") or "").strip()
            ext_shop_id = payload.get("shop_id")
            if not order_sn:
                hook.write({"state": "done", "message": "Ignored non-order webhook"})
                continue
            shop = False
            if ext_shop_id and str(ext_shop_id).isdigit():
                shop = Shop.search([("shop_id", "=", int(ext_shop_id))], limit=1)
            if not shop:
                shop = Shop.search([("access_token", "!=", False)], limit=1)
            q = Queue.search([("order_id", "=", order_sn)], limit=1)
            if q:
                q.write({"state_create": "waiting", "order_data": False})
            else:
                q = Queue.create(
                    {
                        "name": "Order data shopee",
                        "order_id": order_sn,
                        "shopee_shop_id": shop.id if shop else False,
                        "state_create": "waiting",
                    }
                )
            queued |= q
            hook.write({"state": "done", "message": f"Queued {order_sn}", "error": False})
        if queued:
            queued.action_run()
        return True


class EcommerceTransactionLog(models.Model):
    _name = "ecommerce.transaction.log"
    _description = "Shopee Mismatch & Transaction Log"
    _rec_name = "model_name"
    _order = "id desc"

    ecommerce_type = fields.Char("Platform", default="shopee")
    type = fields.Char("Log Type")
    shop_id = fields.Char("Shop Reference")
    model_name = fields.Char("Model Name")
    mismatch_details = fields.Boolean("Mismatch Details")
    message = fields.Text("Message")


class WizardSyncEcommerceShopee(models.Model):
    _name = "wizard.sync.ecommerce.shopee"
    _description = "Sync Shopee"
    _order = "id desc"

    name = fields.Char("Operation", default="Sync Shopee")
    shop_id = fields.Many2one("ecommerce.shop", string="App", ondelete="set null")
    shopee_shop_ids = fields.Many2many(
        "shopee.shop",
        "shopee_shop_wizard_sync_ecommerce_shopee_rel",
        "wizard_sync_ecommerce_shopee_id",
        "shopee_shop_id",
        string="Shopee Shops",
        required=True,
        help="Select the Shopee shop(s) you want to synchronize.",
    )
    order_code = fields.Char("Order SN")
    order_status = fields.Selection(
        SHOPEE_ORDER_STATUS_SELECTION,
        string="Trạng thái đơn hàng",
    )
    order_time_range_field = fields.Selection(
        [
            ("create_time", "Create Time"),
            ("update_time", "Update Time"),
        ],
        string="Time Range Field",
        default="create_time",
    )
    categories_language = fields.Char("Categories Language", default="vi")
    discount_status = fields.Char("Discount Status")
    quantity_pro = fields.Integer("Product Quantity")
    check_company_id = fields.Integer("Company ID")

    date_from = fields.Date("Date From")
    date_to = fields.Date("Date To")
    order_time_from = fields.Datetime("Order Time From")
    order_time_to = fields.Datetime("Order Time To")
    product_update_time_from = fields.Datetime("Product Update From")
    product_update_time_to = fields.Datetime("Product Update To")
    discount_update_time_from = fields.Datetime("Discount Update From")
    discount_update_time_to = fields.Datetime("Discount Update To")

    synced_shop = fields.Boolean("Synced Shop")
    check_shop = fields.Boolean("Sync Shop")
    check_categorys = fields.Boolean("Sync Categories Legacy")
    check_categorys_item = fields.Boolean("Sync Category Items")
    check_categories = fields.Boolean("Categories")
    check_discount = fields.Boolean("Sync Discounts")
    check_logistics = fields.Boolean("Sync Logistics")
    check_product = fields.Boolean("Products")
    check_sync_category = fields.Boolean("Sync Categories")
    check_get_order_code = fields.Boolean("Get By Order SN")
    check_order = fields.Boolean("Orders")

    def _sync_categories_for_shop(self, shop):
        app = self.shop_id or shop._ensure_app()
        res = app._call_shopee_api(
            "GET",
            "/api/v2/product/get_category",
            shop=shop,
            params={"language": self.categories_language or "vi"},
            activity="get_category",
            model_name="shopee.product.category",
        )
        cat_list = (res.get("response") or {}).get("category_list") or []
        Cat = self.env["shopee.product.category"].sudo()
        count = 0
        id_map = {}
        for item in cat_list:
            cid = int(item.get("category_id") or 0)
            if not cid:
                continue
            vals = {
                "name": item.get("display_category_name") or item.get("original_category_name") or str(cid),
                "complete_name": item.get("display_category_name") or item.get("original_category_name") or str(cid),
                "shopee_category_id": cid,
                "shopee_parent_id": int(item.get("parent_category_id") or 0),
                "shopee_has_children": bool(item.get("has_children")),
                "shopee_id": shop.id,
                "shop_id": app.id,
            }
            existing = Cat.search([("shopee_category_id", "=", cid)], limit=1)
            if existing:
                existing.write(vals)
                id_map[cid] = existing.id
            else:
                id_map[cid] = Cat.create(vals).id
            count += 1
        return count

    @staticmethod
    def _extract_stock_info(payload):
        """Return (available_stock, reserved_stock, seller_stock_list) from v2 or legacy v1 payload."""
        v2 = payload.get("stock_info_v2") or {}
        summary = v2.get("summary_info") or {}
        seller_stock = v2.get("seller_stock") or []
        if summary or seller_stock:
            avail = int(summary.get("total_available_stock") or 0)
            reserved = int(summary.get("total_reserved_stock") or 0)
            if not avail and seller_stock:
                avail = sum(int(s.get("stock") or 0) for s in seller_stock)
            return avail, reserved, seller_stock
        v1_list = payload.get("stock_info") or []
        if v1_list:
            v1 = v1_list[0] or {}
            return int(v1.get("normal_stock") or 0), int(v1.get("reserved_stock") or 0), []
        return 0, 0, []

    @staticmethod
    def _resolve_model_variant_name(model, tier_variation):
        """Build human-readable variant name from model_name or tier_variation[i].option_list[tier_index[i]]."""
        explicit = (model.get("model_name") or "").strip()
        parts = []
        opt_img = None
        for idx, opt_idx in enumerate(model.get("tier_index") or []):
            if idx >= len(tier_variation):
                continue
            tier = tier_variation[idx] or {}
            opts = tier.get("option_list") or []
            if 0 <= int(opt_idx) < len(opts):
                opt = opts[int(opt_idx)] or {}
                label = (opt.get("option") or "").strip()
                if label:
                    parts.append(label)
                if not opt_img and isinstance(opt.get("image"), dict) and (
                    opt["image"].get("image_id") or opt["image"].get("image_url")
                ):
                    opt_img = opt["image"]
        return explicit or " - ".join(parts), opt_img

    def _sync_item_models(self, app, shop, item, base_vals):
        """Pull variation models via /api/v2/product/get_model_list for a Shopee item with has_model=True."""
        item_id = str(item.get("item_id") or "")
        if not item_id or not item_id.isdigit():
            return 0
        res = app._call_shopee_api(
            "GET",
            "/api/v2/product/get_model_list",
            shop=shop,
            params={"item_id": int(item_id)},
            activity="get_model_list",
            model_name="ecommerce.product",
        )
        resp = res.get("response") or {}
        tier_variation = resp.get("tier_variation") or []
        models_list = resp.get("model") or resp.get("model_list") or []
        is_2tier = len(tier_variation) >= 2

        EcomProd = self.env["ecommerce.product"].sudo()
        Product = self.env["product.product"].sudo()
        count = 0
        for model in models_list:
            model_id = str(model.get("model_id") or "").strip()
            if not model_id or model_id == "0":
                continue
            model_sku = (model.get("model_sku") or "").strip()
            variant_name, opt_img = self._resolve_model_variant_name(model, tier_variation)
            price_info = (model.get("price_info") or [{}])[0]
            avail_stock, reserved_stock, seller_stock = self._extract_stock_info(model)
            first_loc = str(seller_stock[0].get("location_id") or "") if seller_stock else ""

            vals = dict(base_vals)
            vals.update(
                {
                    "variant_name": variant_name or model_sku or model_id,
                    "default_code": model_sku,
                    "shopee_item_sku": model_sku,
                    "shopee_variation_id": model_id,
                    "shopee_has_model": True,
                    "shopee_is_2tier_item": is_2tier,
                    "shopee_currency": price_info.get("currency") or base_vals.get("shopee_currency") or "VND",
                    "shopee_current_price": float(price_info.get("current_price") or base_vals.get("shopee_current_price") or 0.0),
                    "shopee_original_price": float(price_info.get("original_price") or base_vals.get("shopee_original_price") or 0.0),
                    "shopee_normal_stock": avail_stock,
                    "shopee_reserved_stock": reserved_stock,
                    "shopee_stock": avail_stock,
                    "shopee_location": first_loc or base_vals.get("shopee_location") or "",
                }
            )
            if opt_img:
                img_payload = {
                    "image_id_list": [opt_img["image_id"]] if opt_img.get("image_id") else [],
                    "image_url_list": [opt_img["image_url"]] if opt_img.get("image_url") else [],
                }
                vals["shopee_images"] = json.dumps(img_payload, ensure_ascii=False)

            odoo_variant = Product.search([("default_code", "=", model_sku)], limit=1) if model_sku else False
            if odoo_variant:
                vals["odoo_variant_id"] = odoo_variant.id
                vals["odoo_tmpl_id"] = odoo_variant.product_tmpl_id.id
            else:
                vals.pop("odoo_variant_id", None)
                vals.pop("odoo_tmpl_id", None)

            existing = EcomProd.search(
                [("shopee_item_id", "=", item_id), ("shopee_variation_id", "=", model_id)],
                limit=1,
            )
            if existing:
                existing.write(vals)
                rec = existing
            else:
                rec = EcomProd.create(vals)
            if vals.get("shopee_images"):
                rec._sync_lines_from_payload(force_images=True)
            if seller_stock:
                rec._sync_seller_stock_lines(seller_stock)
            count += 1
        return count

    def _sync_products_for_shop(self, shop):
        app = self.shop_id or shop._ensure_app()
        offset = 0
        page_size = 50
        item_ids = []
        base_params = {"offset": offset, "page_size": page_size, "item_status": "NORMAL"}
        if self.product_update_time_from:
            base_params["update_time_from"] = int(self.product_update_time_from.replace(tzinfo=timezone.utc).timestamp())
        if self.product_update_time_to:
            base_params["update_time_to"] = int(self.product_update_time_to.replace(tzinfo=timezone.utc).timestamp())

        while True:
            base_params["offset"] = offset
            res = app._call_shopee_api(
                "GET",
                "/api/v2/product/get_item_list",
                shop=shop,
                params=base_params,
                activity="get_item_list",
                model_name="ecommerce.product",
            )
            resp = res.get("response") or {}
            items = resp.get("item") or []
            item_ids.extend(int(i["item_id"]) for i in items if i.get("item_id"))
            if not resp.get("has_next_page") or not items:
                break
            offset = int(resp.get("next_offset") or (offset + page_size))

        EcomProd = self.env["ecommerce.product"].sudo()
        Product = self.env["product.product"].sudo()
        Cat = self.env["shopee.product.category"].sudo()
        synced = 0
        for idx in range(0, len(item_ids), 50):
            batch = item_ids[idx : idx + 50]
            info_res = app._call_shopee_api(
                "GET",
                "/api/v2/product/get_item_base_info",
                shop=shop,
                params={"item_id_list": ",".join(str(x) for x in batch)},
                activity="get_item_base_info",
                model_name="ecommerce.product",
            )
            for item in (info_res.get("response") or {}).get("item_list") or []:
                item_id = str(item.get("item_id") or "")
                sku = (item.get("item_sku") or "").strip()
                price_info = (item.get("price_info") or [{}])[0]
                avail_stock, reserved_stock, seller_stock = self._extract_stock_info(item)
                first_loc = str(seller_stock[0].get("location_id") or "") if seller_stock else ""
                variant = Product.search([("default_code", "=", sku)], limit=1) if sku else False
                dim = item.get("dimension") or {}
                pre_order = item.get("pre_order") or {}
                img_data = item.get("image") or {}
                cat_id_ext = item.get("category_id")
                cat_rec = Cat.search([("shopee_category_id", "=", int(cat_id_ext))], limit=1) if cat_id_ext else False
                has_model = bool(item.get("has_model"))
                vals = {
                    "name": item.get("item_name") or sku or item_id,
                    "default_code": sku,
                    "shopee_item_id": item_id,
                    "shopee_item_sku": sku,
                    "shopee_variation_id": False,
                    "shopee_status": item.get("item_status") or "NORMAL",
                    "shopee_condition": item.get("condition") or "",
                    "shopee_currency": price_info.get("currency") or "VND",
                    "shopee_current_price": float(price_info.get("current_price") or 0.0),
                    "shopee_original_price": float(price_info.get("original_price") or 0.0),
                    "shopee_normal_stock": avail_stock,
                    "shopee_reserved_stock": reserved_stock,
                    "shopee_stock": avail_stock,
                    "shopee_location": first_loc,
                    "shopee_weight": float(item.get("weight") or 0.0),
                    "shopee_package_length": int(dim.get("package_length") or 0),
                    "shopee_package_width": int(dim.get("package_width") or 0),
                    "shopee_package_height": int(dim.get("package_height") or 0),
                    "shopee_is_pre_order": bool(pre_order.get("is_pre_order")),
                    "shopee_days_to_ship": int(pre_order.get("days_to_ship") or 0),
                    "shopee_images": json.dumps(img_data, ensure_ascii=False) if img_data else False,
                    "shopee_has_model": has_model,
                    "shopee_category_id": cat_rec.id if cat_rec else False,
                    "shopee_id": shop.id,
                    "shop_id": app.id,
                    "is_shopee": True,
                }
                if variant:
                    vals["odoo_variant_id"] = variant.id
                    vals["odoo_tmpl_id"] = variant.product_tmpl_id.id
                existing = EcomProd.search([("shopee_item_id", "=", item_id), ("shopee_variation_id", "=", False)], limit=1)
                if existing:
                    existing.write(vals)
                    rec = existing
                else:
                    rec = EcomProd.create(vals)
                if img_data:
                    rec._sync_lines_from_payload(force_images=True)
                if seller_stock:
                    rec._sync_seller_stock_lines(seller_stock)
                synced += 1
                if has_model:
                    synced += self._sync_item_models(app, shop, item, vals)
        return synced

    def _sync_orders_for_shop(self, shop):
        app = self.shop_id or shop._ensure_app()
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        dt_from = self.order_time_from or (now_dt - timedelta(days=7))
        dt_to = self.order_time_to or now_dt
        if dt_from >= dt_to:
            dt_from = dt_to - timedelta(hours=1)

        order_sns = []
        if self.check_get_order_code and self.order_code:
            order_sns = [s.strip() for s in self.order_code.split(",") if s.strip()]
        else:
            seen_sns = set()
            win_start = dt_from
            max_window = timedelta(days=14)
            while win_start < dt_to:
                win_end = min(win_start + max_window, dt_to)
                cursor = ""
                while True:
                    params = {
                        "time_range_field": self.order_time_range_field or "create_time",
                        "time_from": int(win_start.replace(tzinfo=timezone.utc).timestamp()),
                        "time_to": int(win_end.replace(tzinfo=timezone.utc).timestamp()),
                        "page_size": 50,
                    }
                    if self.order_status:
                        params["order_status"] = self.order_status
                    if cursor:
                        params["cursor"] = cursor
                    res = app._call_shopee_api(
                        "GET",
                        "/api/v2/order/get_order_list",
                        shop=shop,
                        params=params,
                        activity="get_order_list",
                        model_name="shopee.queue.order",
                    )
                    resp = res.get("response") or {}
                    items = resp.get("order_list") or []
                    for o in items:
                        sn = str(o.get("order_sn") or "")
                        if sn and sn not in seen_sns:
                            seen_sns.add(sn)
                            order_sns.append(sn)
                    if not resp.get("more") or not resp.get("next_cursor"):
                        break
                    cursor = resp["next_cursor"]
                win_start = win_end

        Queue = self.env["shopee.queue.order"].sudo()
        queued = Queue
        opt_fields = "buyer_user_id,buyer_username,item_list,recipient_address,package_list,payment_method,total_amount,shipping_carrier,note,message_to_seller,pay_time"
        for idx in range(0, len(order_sns), 50):
            batch = order_sns[idx : idx + 50]
            detail_res = app._call_shopee_api(
                "GET",
                "/api/v2/order/get_order_detail",
                shop=shop,
                params={
                    "order_sn_list": ",".join(batch),
                    "response_optional_fields": opt_fields,
                },
                activity="get_order_detail",
                model_name="shopee.queue.order",
            )
            for info in (detail_res.get("response") or {}).get("order_list") or []:
                sn = str(info.get("order_sn") or "")
                if not sn:
                    continue
                payload_str = json.dumps({"order_list": [info]}, ensure_ascii=False)
                existing_q = Queue.search([("order_id", "=", sn), ("shopee_shop_id", "=", shop.id)], limit=1)
                if existing_q:
                    existing_q.write({"order_data": payload_str, "state_create": "waiting"})
                    queued |= existing_q
                else:
                    queued |= Queue.create(
                        {
                            "name": f"Order data shopee",
                            "order_id": sn,
                            "shopee_shop_id": shop.id,
                            "state_create": "waiting",
                            "order_data": payload_str,
                        }
                    )
        if queued:
            queued._create_or_update_sale_order()
        return len(queued)

    def action_run_operation(self):
        """Execute selected Shopee synchronization operations."""
        self.ensure_one()
        if not self.shopee_shop_ids:
            raise UserError(_("Please select at least one Shopee shop."))
        if not (self.check_sync_category or self.check_categorys or self.check_product or self.check_order):
            raise UserError(_("Please select at least one synchronization option (Sync Categories, Products, or Orders)."))

        summary = []
        for shop in self.shopee_shop_ids:
            if self.check_sync_category or self.check_categorys:
                n_cat = self._sync_categories_for_shop(shop)
                summary.append(_("%s: %s category(ies)") % (shop.shop_name, n_cat))
            if self.check_product:
                n_prod = self._sync_products_for_shop(shop)
                summary.append(_("%s: %s product(s)") % (shop.shop_name, n_prod))
            if self.check_order:
                n_ord = self._sync_orders_for_shop(shop)
                summary.append(_("%s: %s order(s)") % (shop.shop_name, n_ord))

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Sync Shopee"),
                "message": " | ".join(summary) if summary else _("Sync completed."),
                "type": "success",
                "sticky": False,
            },
        }


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    shopee_order_auto_pull = fields.Boolean(string="Auto Data Pull?")
    shopee_order_pull_interval_number = fields.Integer(
        string="Pull Data Interval Number",
        default=2,
        help="Repeat every x.",
    )
    shopee_order_pull_interval_type = fields.Selection(
        [
            ("minutes", "Minutes"),
            ("hours", "Hours"),
            ("work_days", "Work Days"),
            ("days", "Days"),
            ("weeks", "Weeks"),
            ("months", "Months"),
        ],
        string="Pull Data Interval Unit",
        default="days",
    )
    shopee_order_pull_next_execution = fields.Datetime(
        string="Next Execution Time",
        help="Next execution time",
    )
    time_get_order_from = fields.Datetime(
        string="Only take orders after update time",
        config_parameter="biz_ecommerce_shopee.time_get_order_from",
    )
    shopee_block_inventory_sync = fields.Boolean(
        string="Block Inventory Sync To Shopee",
        config_parameter="biz_ecommerce_shopee.shopee_block_inventory_sync",
    )

    def get_values(self):
        res = super().get_values()
        cron = self.env.ref("ngminhat_taycat_shopee.ir_cron_ngminhat_taycat_shopee_pull_all_data", raise_if_not_found=False)
        if cron:
            cron_sudo = cron.sudo()
            res.update(
                {
                    "shopee_order_auto_pull": bool(cron_sudo.active),
                    "shopee_order_pull_interval_number": cron_sudo.interval_number or 2,
                    "shopee_order_pull_interval_type": cron_sudo.interval_type or "days",
                    "shopee_order_pull_next_execution": cron_sudo.nextcall,
                }
            )
        return res

    def set_values(self):
        super().set_values()
        cron = self.env.ref("ngminhat_taycat_shopee.ir_cron_ngminhat_taycat_shopee_pull_all_data", raise_if_not_found=False)
        if cron:
            cron_sudo = cron.sudo()
            interval_type = (
                "days"
                if self.shopee_order_pull_interval_type == "work_days"
                else (self.shopee_order_pull_interval_type or "days")
            )
            interval_number = max(1, self.shopee_order_pull_interval_number or 1)
            vals = {}
            if bool(cron_sudo.active) != bool(self.shopee_order_auto_pull):
                vals["active"] = bool(self.shopee_order_auto_pull)
            if self.shopee_order_auto_pull:
                if cron_sudo.interval_number != interval_number:
                    vals["interval_number"] = interval_number
                if cron_sudo.interval_type != interval_type:
                    vals["interval_type"] = interval_type
                if self.shopee_order_pull_next_execution and cron_sudo.nextcall != self.shopee_order_pull_next_execution:
                    vals["nextcall"] = self.shopee_order_pull_next_execution
            if vals:
                cron_sudo.write(vals)
