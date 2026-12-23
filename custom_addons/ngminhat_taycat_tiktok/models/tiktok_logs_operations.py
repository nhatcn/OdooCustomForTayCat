import ast
from datetime import datetime, timedelta, timezone
import json
import logging

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .sale_order import (
    TIKTOK_ORDER_STATUS_SELECTION,
    normalize_tiktok_order_status,
)

_logger = logging.getLogger(__name__)


def _safe_parse_payload(raw_text):
    if not raw_text:
        return {}
    if isinstance(raw_text, dict):
        return raw_text
    text = raw_text.strip()
    try:
        return json.loads(text)
    except Exception:
        try:
            val = ast.literal_eval(text)
            return val if isinstance(val, dict) else {}
        except Exception:
            return {}


def _ts_to_dt(ts_val):
    if not ts_val:
        return False
    try:
        return datetime.fromtimestamp(int(ts_val), tz=timezone.utc).replace(tzinfo=None)
    except Exception:
        return False


def _to_float(val, default=0.0):
    try:
        return float(val) if val not in (None, "") else default
    except Exception:
        return default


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
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null", index=True)
    sale_id = fields.Many2one("sale.order", string="Sale Order", ondelete="set null", index=True)
    state_create = fields.Char("State", default="pending")
    order_id = fields.Char("TikTok Order ID", index=True)
    error = fields.Char("Error")
    message = fields.Char("Message")
    order_data = fields.Text("Order Data")

    def _find_or_create_partner(self, shop, addr, buyer_email=""):
        Partner = self.env["res.partner"].sudo()
        name = (addr.get("name") or "").strip() if isinstance(addr, dict) else ""
        phone = (addr.get("phone_number") or "").strip() if isinstance(addr, dict) else ""
        full_addr = (addr.get("full_address") or "").strip() if isinstance(addr, dict) else ""
        region_code = (addr.get("region_code") or "VN").strip() if isinstance(addr, dict) else "VN"

        if not name:
            return shop.partner_id or Partner.search([("customer_rank", ">", 0)], limit=1)

        domain = [("name", "=", name)]
        if phone:
            domain = [("name", "=", name), "|", ("phone", "=", phone), ("phone", "=", False)]
        partner = Partner.search(domain, limit=1)
        if partner:
            partner._mark_ecommerce_channel("tiktok")
            return partner

        country = self.env["res.country"].sudo().search([("code", "=", region_code.upper())], limit=1)
        partner = Partner.create(
            {
                "name": name,
                "phone": phone or False,
                "email": buyer_email or False,
                "street": full_addr or False,
                "country_id": country.id if country else False,
                "customer_rank": 1,
                "company_id": shop.company_id.id if shop.company_id else self.env.company.id,
            }
        )
        partner._mark_ecommerce_channel("tiktok")
        return partner

    def _resolve_odoo_product(self, shop, item):
        sku_id = str(item.get("sku_id") or "")
        seller_sku = (item.get("seller_sku") or "").strip()
        prod_name = item.get("product_name") or item.get("sku_name") or seller_sku or sku_id

        TikProd = self.env["tiktok.product.product"].sudo()
        mapped = False
        if sku_id:
            mapped = TikProd.search(
                [("tiktok_sku_id", "=", sku_id), ("tiktok_shop_id", "=", shop.id)],
                limit=1,
            ) or TikProd.search([("tiktok_sku_id", "=", sku_id)], limit=1)

        if mapped and mapped.odoo_product_id:
            return mapped.odoo_product_id, False, ""

        odoo_prod = False
        if seller_sku:
            odoo_prod = self.env["product.product"].sudo().search([("default_code", "=", seller_sku)], limit=1)
            if odoo_prod and mapped and not mapped.odoo_product_id:
                mapped.odoo_product_id = odoo_prod.id

        if odoo_prod:
            return odoo_prod, False, ""

        company = (shop.company_id if shop else False) or self.env.company
        fallback = company.block_product_not_connect_to_tiktok_id
        if not fallback:
            block_new = str(
                self.env["ir.config_parameter"].sudo().get_param("ngminhat_taycat_tiktok.block_new_product_creation") or ""
            ).strip().lower() in ("1", "true", "yes")
            if not block_new and prod_name:
                new_prod = self.env["product.product"].sudo().create(
                    {
                        "name": prod_name,
                        "default_code": seller_sku or False,
                        "list_price": _to_float(item.get("original_price")) or _to_float(item.get("sale_price")),
                        "type": "consu",
                    }
                )
                if mapped and not mapped.odoo_product_id:
                    mapped.odoo_product_id = new_prod.id
                return new_prod, False, ""
            fallback = self.env["product.product"].sudo().search([("type", "=", "service")], limit=1)
        msg = f"SKU '{seller_sku or sku_id}' ({prod_name}) chưa liên kết sản phẩm Odoo."
        return fallback, True, msg

    def action_create_sale_order(self):
        """Process selected queue rows into Odoo sale.order records."""
        SaleOrder = self.env["sale.order"].sudo()
        for queue in self:
            data = _safe_parse_payload(queue.order_data)
            if not data:
                queue.write({"state_create": "error", "error": "Empty or invalid order_data JSON"})
                continue

            shop = queue.tiktok_shop_id or self.env["tiktok.shop"].sudo().search([("active", "=", True)], limit=1)
            ext_order_id = str(data.get("id") or queue.order_id or "")
            if not ext_order_id:
                queue.write({"state_create": "error", "error": "Missing TikTok order ID"})
                continue

            ext_status = str(data.get("status") or "").strip()
            norm_status = normalize_tiktok_order_status(ext_status)
            payment = data.get("payment") or {}
            addr = data.get("recipient_address") or {}
            line_items = data.get("line_items") or []

            existing = queue.sale_id or SaleOrder.search(
                [("tiktok_id", "=", ext_order_id), ("order_type", "=", "tiktok")],
                limit=1,
            )

            order_vals = {
                "order_type": "tiktok",
                "order_number": ext_order_id,
                "client_order_ref": ext_order_id,
                "tiktok_shop_id": shop.id if shop else False,
                "tiktok_id": ext_order_id,
                "tiktok_order_status": norm_status or (normalize_tiktok_order_status(existing.tiktok_order_status) if existing else False),
                "tiktok_ext_status": ext_status or False,
                "tiktok_warehouse_id": str(data.get("warehouse_id") or ""),
                "tiktok_tracking_number": str(data.get("tracking_number") or (line_items[0].get("tracking_number") if line_items else "") or ""),
                "tiktok_buyer_message": data.get("buyer_message") or "",
                "tiktok_seller_note": data.get("seller_note") or "",
                "tiktok_cancel_reason": data.get("cancel_reason") or "",
                "tiktok_cancel_user": data.get("cancel_user") or "",
                "tiktok_fulfillment_type": data.get("fulfillment_type") or "",
                "tiktok_is_cod": "COD" if data.get("is_cod") else "PREPAID",
                "ecommerce_shipping_carrier": data.get("shipping_provider") or "",
                "tiktok_original_shipping_fee": _to_float(payment.get("original_shipping_fee")),
                "tiktok_shipping_fee": _to_float(payment.get("shipping_fee")),
                "tiktok_platform_discount": _to_float(payment.get("platform_discount")),
                "tiktok_seller_discount": _to_float(payment.get("seller_discount")),
                "tiktok_shipping_fee_platform_discount": _to_float(payment.get("shipping_fee_platform_discount")),
                "tiktok_shipping_fee_seller_discount": _to_float(payment.get("shipping_fee_seller_discount")),
                "tiktok_create_time": _ts_to_dt(data.get("create_time")),
                "tiktok_update_time": _ts_to_dt(data.get("update_time")),
            }

            if existing:
                existing.write(order_vals)
                if norm_status == "CANCELLED" and existing.state in ("draft", "sent"):
                    existing.action_cancel()
                queue.write(
                    {
                        "sale_id": existing.id,
                        "state_create": "done",
                        "error": False,
                        "message": f"Updated order {existing.name}",
                    }
                )
                continue

            partner = queue._find_or_create_partner(shop, addr, buyer_email=data.get("buyer_email") or "")
            if not partner:
                queue.write({"state_create": "error", "error": "Cannot resolve customer partner"})
                continue

            wh_id = False
            ext_wh = str(data.get("warehouse_id") or "")
            if ext_wh:
                tik_wh = self.env["tiktok.stock.warehouse"].sudo().search([("tiktok_id", "=", ext_wh)], limit=1)
                if tik_wh and tik_wh.warehouse_ids:
                    wh_id = tik_wh.warehouse_ids[0].id
            if not wh_id and shop and shop.warehouse_id:
                wh_id = shop.warehouse_id.id

            # Aggregate line items by product & price
            grouped_lines = {}
            unlinked_msgs = []
            has_unlinked = False
            for item in line_items:
                product, item_unlinked, u_msg = queue._resolve_odoo_product(shop, item)
                if item_unlinked:
                    has_unlinked = True
                    unlinked_msgs.append(u_msg)
                if not product:
                    continue
                orig_price = _to_float(item.get("original_price"))
                seller_disc = _to_float(item.get("seller_discount"))
                plat_disc = _to_float(item.get("platform_discount"))
                if orig_price > 0:
                    unit_price = max(0.0, orig_price - seller_disc - plat_disc)
                else:
                    unit_price = max(0.0, _to_float(item.get("sale_price")))
                sku_label = item.get("product_name") or product.display_name
                if item.get("sku_name") and item.get("sku_name") != "Mặc định":
                    sku_label = f"{sku_label} ({item.get('sku_name')})"
                key = (product.id, round(unit_price, 2))
                if key not in grouped_lines:
                    grouped_lines[key] = {
                        "product_id": product.id,
                        "name": sku_label,
                        "product_uom_qty": 0.0,
                        "price_unit": unit_price,
                        "tax_id": [(5, 0, 0)],
                    }
                grouped_lines[key]["product_uom_qty"] += _to_float(item.get("quantity"), default=1.0) or 1.0

            if not grouped_lines:
                queue.write({"state_create": "error", "error": "No order lines could be mapped."})
                continue

            order_lines = [(0, 0, vals) for vals in grouped_lines.values()]
            shipping_fee = _to_float(payment.get("shipping_fee"))
            shipfree_id = int(self.env["ir.config_parameter"].sudo().get_param("tiktok_shipfree_id") or 0)
            if shipping_fee > 0 and shipfree_id:
                ship_product = self.env["product.product"].sudo().browse(shipfree_id)
                if ship_product.exists():
                    order_lines.append(
                        (
                            0,
                            0,
                            {
                                "product_id": ship_product.id,
                                "name": "Ship",
                                "product_uom_qty": 1.0,
                                "price_unit": shipping_fee,
                                "tax_id": [(5, 0, 0)],
                            },
                        )
                    )

            order_vals.update(
                {
                    "partner_id": partner.id,
                    "warehouse_id": wh_id or False,
                    "team_id": shop.team_id.id if shop and shop.team_id else False,
                    "company_id": shop.company_id.id if shop and shop.company_id else self.env.company.id,
                    "date_order": _ts_to_dt(data.get("create_time")) or fields.Datetime.now(),
                    "tiktok_has_unlinked_product": has_unlinked,
                    "check_has_product_not_link": has_unlinked,
                    "error_has_product_not_link_msg": "\n".join(unlinked_msgs) if unlinked_msgs else False,
                    "order_line": order_lines,
                }
            )
            sale_order = SaleOrder.create(order_vals)
            auto_confirm = self.env["ir.config_parameter"].sudo().get_param("ngminhat_taycat_tiktok.auto_confirm")
            if auto_confirm and not has_unlinked and norm_status in ("AWAITING_SHIPMENT", "PARTIALLY_SHIPPING", "AWAITING_COLLECTION", "IN_TRANSIT", "DELIVERED", "COMPLETED"):
                sale_order.action_confirm()
            elif norm_status == "CANCELLED":
                sale_order.action_cancel()

            queue.write(
                {
                    "sale_id": sale_order.id,
                    "state_create": "done",
                    "error": False,
                    "message": f"Created order {sale_order.name}",
                }
            )

    @api.model
    def _cron_tiktok_run_create_orders(self):
        """Process queued TikTok orders into sale.order records."""
        queues = self.search([("state_create", "in", ("draft", "pending", "queue"))], order="id asc", limit=50)
        for q in queues:
            try:
                q.action_create_sale_order()
            except Exception as exc:
                q.write({"state_create": "error", "error": str(exc)[:250]})
        _logger.info("TikTok _cron_tiktok_run_create_orders processed %s row(s).", len(queues))
        return True

    @api.model
    def auto_delele_log(self):
        """Clean up processed queue records and old TikTok API/webhook logs."""
        return self._cron_cleanup_tiktok_logs(days=7)

    @api.model
    def _upsert_order_queue(self, shop, order_dict, default_name="Order data tiktok"):
        """Create or reuse queue row by (tiktok_shop_id, order_id) to prevent million-row duplication."""
        oid = str(order_dict.get("id") or "").strip()
        payload = json.dumps(order_dict, ensure_ascii=False)
        if oid:
            existing = self.search(
                [("order_id", "=", oid), ("tiktok_shop_id", "=", shop.id)],
                order="id desc",
                limit=1,
            )
            if existing:
                old_payload = existing.order_data or ""
                if existing.state_create == "done" and old_payload == payload:
                    return self.browse()
                existing.write({"order_data": payload, "state_create": "pending", "error": False})
                return existing
        return self.create(
            {
                "name": default_name,
                "tiktok_shop_id": shop.id,
                "order_id": oid,
                "state_create": "pending",
                "order_data": payload,
            }
        )

    @api.model
    def _cron_cleanup_tiktok_logs(self, days=7):
        """Prune old TikTok API logs, done webhooks, and processed/duplicate queue rows."""
        cutoff = fields.Datetime.now() - timedelta(days=max(1, int(days or 7)))
        queue_cutoff = fields.Datetime.now() - timedelta(days=max(7, int(days or 7) * 2))
        self.env.cr.execute("DELETE FROM tiktok_api_request WHERE create_date < %s", (cutoff,))
        api_del = self.env.cr.rowcount
        self.env.cr.execute(
            "DELETE FROM tiktok_webhook WHERE state = 'done' AND create_date < %s",
            (queue_cutoff,),
        )
        wh_del = self.env.cr.rowcount
        self.env.cr.execute(
            "DELETE FROM tiktok_queue_order WHERE state_create = 'done' AND write_date < %s",
            (queue_cutoff,),
        )
        q_del = self.env.cr.rowcount
        _logger.info(
            "TikTok log cleanup removed %s api_request, %s webhook, %s queue_order rows.",
            api_del,
            wh_del,
            q_del,
        )
        return True


class TiktokWebhook(models.Model):
    _name = "tiktok.webhook"
    _description = "Tiktok Webhook Event"
    _order = "id desc"
    _rec_name = "webhook_type"

    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    webhook_type = fields.Char("Webhook Type")
    state = fields.Char("State", default="new")
    data = fields.Text("Data")
    message = fields.Text("Message")
    timestamp = fields.Datetime("Timestamp")

    def tiktok_webhook_action_runs(self):
        """Process selected TikTok webhook events."""
        SaleOrder = self.env["sale.order"].sudo()
        recent_cutoff = fields.Datetime.now() - timedelta(days=7)

        for ev in self:
            payload = _safe_parse_payload(ev.data)
            ext_order_id = str(payload.get("order_id") or "")
            if not ext_order_id and isinstance(payload.get("package_list"), list) and payload["package_list"]:
                oid_list = payload["package_list"][0].get("order_id_list") or []
                ext_order_id = str(oid_list[0]) if oid_list else ""

            if not ext_order_id:
                ev.write({"state": "done", "message": "No order_id in payload"})
                continue

            existing_order = SaleOrder.search(
                [("tiktok_id", "=", ext_order_id), ("order_type", "=", "tiktok")],
                limit=1,
            )
            ext_status = str(payload.get("order_status") or "").strip()
            norm_status = normalize_tiktok_order_status(ext_status)
            if existing_order:
                upd = {}
                if ext_status:
                    upd["tiktok_ext_status"] = ext_status
                    if norm_status:
                        upd["tiktok_order_status"] = norm_status
                if upd:
                    existing_order.write(upd)
                if norm_status == "CANCELLED" and existing_order.state in ("draft", "sent"):
                    existing_order.action_cancel()
                ev.write({"state": "done", "message": f"Updated order {existing_order.name}"})
                continue

            # Only query live TikTok API for recent events or explicit manual triggers
            is_manual = self.env.context.get("manual_webhook_run")
            if not is_manual and ev.create_date and ev.create_date < recent_cutoff:
                ev.write({"state": "done", "message": "Historical webhook archived"})
                continue

            shop = ev.tiktok_shop_id or self.env["tiktok.shop"].sudo().search(
                [("state", "=", "connect"), ("is_active", "=", True)], limit=1
            )
            if not shop or not shop.access_token:
                ev.write({"state": "error", "message": "Shop not connected"})
                continue

            try:
                service = shop._ensure_service()
                ver = service._get_api_version()
                res = service._call_tiktok_api(
                    "GET",
                    f"/order/{ver}/orders",
                    shop=shop,
                    params={"ids": ext_order_id},
                    log_name="TikTok Webhook Get Order Detail",
                )
                orders = (res.get("data") or {}).get("orders") or []
                Queue = self.env["tiktok.queue.order"].sudo()
                for od in orders:
                    q = Queue._upsert_order_queue(shop, od, default_name="Webhook Order")
                    if q:
                        q.action_create_sale_order()
                ev.write({"state": "done", "message": f"Synced order {ext_order_id}"})
            except Exception as exc:
                ev.write({"state": "error", "message": str(exc)[:500]})

    @api.model
    def _cron_tiktok_run_webhook(self):
        """Process queued TikTok webhook events in bounded batches."""
        events = self.search([("state", "in", ("new", "draft", "pending"))], order="id desc", limit=50)
        if events:
            events.tiktok_webhook_action_runs()
        _logger.info("TikTok _cron_tiktok_run_webhook executed (%s event(s) processed).", len(events))
        return True


class TiktokImportExportOperation(models.Model):
    _name = "tiktok.import.export.operation"
    _description = "Tiktok Operations"
    _order = "id desc"

    tiktok_shop_id = fields.Many2one("tiktok.shop", string="TikTok Shop", required=True)
    operations = fields.Selection(
        [
            ("import_category", "Import Categories"),
            ("import_product", "Import Products"),
            ("import_specific_product", "Import Specific Products"),
            ("import_order", "Import Orders"),
            ("import_specific_order", "Import Specific Orders"),
            ("import_warehouse", "Import Warehouses"),
            ("import_brand", "Import Brands"),
            ("import_category_rule", "Import Category Rule"),
            ("export_stock", "Update Stock to TikTok"),
        ],
        string="Operation",
        required=True,
        default="import_order",
    )
    product_page_size = fields.Integer("Product Page Size", required=True, default=20)
    order_page_size = fields.Integer("Order Page Size", required=True, default=20)
    brand_page_number = fields.Integer("Brand Page Number", default=1)
    brand_page_size = fields.Integer("Brand Page Size", default=50)
    category_id = fields.Many2one("tiktok.product.category", string="Category")
    product_status = fields.Char("Product Status")
    import_specific_product = fields.Char("Specific Product IDs")
    order_status = fields.Selection(TIKTOK_ORDER_STATUS_SELECTION, string="Order Status")
    order_sort_type = fields.Char("Sort Type")
    order_sort_by = fields.Char("Sort By")
    order_delivery_option_type = fields.Char("Delivery Option")
    import_specific_order = fields.Char("Specific Order IDs")
    brand_suggest = fields.Char("Brand Keyword")
    only_authorized = fields.Char("Only Authorized")
    order_use_sort_by = fields.Boolean("Use Sort By")
    order_start_time = fields.Datetime("Order Start Time")
    order_end_time = fields.Datetime("Order End Time")
    order_create_time_from = fields.Datetime("Order Create From")
    order_create_time_to = fields.Datetime("Order Create To")
    order_update_time_from = fields.Datetime("Order Update From")
    order_update_time_to = fields.Datetime("Order Update To")
    product_create_time_from = fields.Datetime("Product Create From")
    product_create_time_to = fields.Datetime("Product Create To")
    product_update_time_from = fields.Datetime("Product Update From")
    product_update_time_to = fields.Datetime("Product Update To")

    def _op_import_categories(self, service, shop):
        ver = service._get_api_version()
        res = service._call_tiktok_api(
            "GET",
            f"/product/{ver}/categories",
            shop=shop,
            log_name="TikTok Import Categories",
        )
        cats = (res.get("data") or {}).get("categories") or []
        Cat = self.env["tiktok.product.category"].sudo()
        id_map = {c.tiktok_id: c.id for c in Cat.search([])}
        for c in cats:
            cid = str(c.get("id") or "")
            vals = {
                "tiktok_id": cid,
                "name": c.get("local_name") or c.get("name") or cid,
                "tiktok_shop_id": shop.id,
                "is_leaf": bool(c.get("is_leaf")),
            }
            if cid in id_map:
                Cat.browse(id_map[cid]).write(vals)
            else:
                rec = Cat.create(vals)
                id_map[cid] = rec.id
        # Second pass for parent links
        for c in cats:
            cid = str(c.get("id") or "")
            pid = str(c.get("parent_id") or "")
            if cid in id_map and pid and pid in id_map:
                Cat.browse(id_map[cid]).tiktok_parent_id = id_map[pid]
        return len(cats)

    def _op_import_warehouses(self, service, shop):
        ver = service._get_api_version()
        res = service._call_tiktok_api(
            "GET",
            f"/logistics/{ver}/warehouses",
            shop=shop,
            log_name="TikTok Import Warehouses",
        )
        whs = (res.get("data") or {}).get("warehouses") or []
        WH = self.env["tiktok.stock.warehouse"].sudo()
        for w in whs:
            wid = str(w.get("id") or "")
            addr = w.get("address") or {}
            vals = {
                "tiktok_shop_id": shop.id,
                "tiktok_id": wid,
                "name": w.get("name") or wid,
                "warehouse_effect_status": w.get("effect_status") or "",
                "warehouse_status": w.get("status") or "",
                "warehouse_sub_type": w.get("sub_type") or "",
                "warehouse_type": w.get("type") or "",
                "warehouse_address": addr.get("full_address") or json.dumps(addr, ensure_ascii=False),
                "is_default": bool(w.get("is_default")),
            }
            existing = WH.search([("tiktok_id", "=", wid), ("tiktok_shop_id", "=", shop.id)], limit=1)
            if existing:
                existing.write(vals)
            else:
                WH.create(vals)
        return len(whs)

    def _op_import_brands(self, service, shop):
        ver = service._get_api_version()
        params = {"page_size": max(1, min(self.brand_page_size or 50, 100))}
        if self.brand_suggest:
            params["brand_name"] = self.brand_suggest
        if self.category_id and self.category_id.tiktok_id:
            params["category_id"] = self.category_id.tiktok_id
        res = service._call_tiktok_api(
            "GET",
            f"/product/{ver}/brands",
            shop=shop,
            params=params,
            log_name="TikTok Import Brands",
        )
        brands = (res.get("data") or {}).get("brands") or []
        Brand = self.env["tiktok.product.brand"].sudo()
        for b in brands:
            bid = str(b.get("id") or "")
            vals = {
                "name": b.get("name") or bid,
                "tiktok_id": bid,
                "tiktok_shop_id": shop.id,
                "tiktok_status": b.get("brand_status") or 0,
            }
            existing = Brand.search([("tiktok_id", "=", bid), ("tiktok_shop_id", "=", shop.id)], limit=1)
            if existing:
                existing.write(vals)
            else:
                Brand.create(vals)
        return len(brands)

    def _upsert_product_detail(self, shop, pd):
        Tmpl = self.env["tiktok.product.template"].sudo()
        Prod = self.env["tiktok.product.product"].sudo()
        OdooProd = self.env["product.product"].sudo()

        pid = str(pd.get("id") or "")
        skus = pd.get("skus") or []
        first_price = 0.0
        if skus and isinstance(skus[0].get("price"), dict):
            first_price = _to_float(skus[0]["price"].get("tax_exclusive_price") or skus[0]["price"].get("sale_price"))

        vals = {
            "name": pd.get("title") or pid,
            "tiktok_id": pid,
            "tiktok_shop_id": shop.id,
            "description": pd.get("description") or "",
            "list_price": first_price,
            "is_cod_open": bool(pd.get("is_cod_allowed")),
            "tiktok_create_time": _ts_to_dt(pd.get("create_time")),
            "tiktok_update_time": _ts_to_dt(pd.get("update_time")),
        }
        tmpl = Tmpl.search([("tiktok_id", "=", pid), ("tiktok_shop_id", "=", shop.id)], limit=1)
        if tmpl:
            tmpl.write(vals)
        else:
            tmpl = Tmpl.create(vals)

        for sku in skus:
            sid = str(sku.get("id") or "")
            seller_sku = (sku.get("seller_sku") or "").strip()
            existing_sku = Prod.search(
                [("tiktok_sku_id", "=", sid), ("tiktok_shop_id", "=", shop.id)],
                limit=1,
            )
            odoo_var = existing_sku.odoo_product_id
            if not odoo_var and seller_sku:
                odoo_var = OdooProd.search([("default_code", "=", seller_sku)], limit=1)
            if not odoo_var:
                block_new = str(
                    self.env["ir.config_parameter"].sudo().get_param("ngminhat_taycat_tiktok.block_new_product_creation") or ""
                ).strip().lower() in ("1", "true", "yes")
                if not block_new and (pd.get("title") or seller_sku):
                    odoo_var = OdooProd.create(
                        {
                            "name": pd.get("title") or seller_sku or sid,
                            "default_code": seller_sku or False,
                            "list_price": first_price,
                            "type": "consu",
                        }
                    )
            sku_vals = {
                "name": pd.get("title") or pid,
                "tiktok_shop_id": shop.id,
                "tiktok_tmpl_id": tmpl.id,
                "tiktok_id": pid,
                "tiktok_sku_id": sid,
                "seller_sku": seller_sku,
                "odoo_product_id": odoo_var.id if odoo_var else False,
                "tiktok_create_time": _ts_to_dt(pd.get("create_time")),
                "tiktok_update_time": _ts_to_dt(pd.get("update_time")),
            }
            if existing_sku:
                existing_sku.write(sku_vals)
            else:
                Prod.create(sku_vals)
        if not tmpl.odoo_product_template_id and tmpl.variant_ids.filtered("odoo_product_id"):
            tmpl.odoo_product_template_id = tmpl.variant_ids.filtered("odoo_product_id")[0].odoo_product_id.product_tmpl_id.id

    def _op_import_products(self, service, shop, specific_ids=None):
        ver = service._get_api_version()
        product_ids = list(specific_ids or [])
        if not product_ids:
            page_token = ""
            page_size = max(1, min(self.product_page_size or 20, 100))
            payload = {}
            company = shop.company_id or self.env.company
            if self.product_status:
                payload["status"] = self.product_status
            elif company.check_get_by_status_index and company.status_tiktok and company.status_tiktok != "ALL":
                payload["status"] = company.status_tiktok
            if self.product_create_time_from:
                payload["create_time_ge"] = int(self.product_create_time_from.replace(tzinfo=timezone.utc).timestamp())
            if self.product_create_time_to:
                payload["create_time_le"] = int(self.product_create_time_to.replace(tzinfo=timezone.utc).timestamp())
            while True:
                params = {"page_size": page_size}
                if page_token:
                    params["page_token"] = page_token
                res = service._call_tiktok_api(
                    "POST",
                    f"/product/{ver}/products/search",
                    shop=shop,
                    params=params,
                    payload=payload,
                    log_name="TikTok Search Products",
                )
                pdata = res.get("data") or {}
                for item in pdata.get("products") or []:
                    if item.get("id"):
                        product_ids.append(str(item["id"]))
                page_token = pdata.get("next_page_token") or ""
                if not page_token or len(product_ids) >= 500:
                    break

        count = 0
        for pid in product_ids:
            res = service._call_tiktok_api(
                "GET",
                f"/product/{ver}/products/{pid}",
                shop=shop,
                log_name="TikTok Get Product Detail",
            )
            pd = res.get("data") or {}
            if pd:
                self._upsert_product_detail(shop, pd)
                count += 1
        return count

    def _enqueue_and_process_orders(self, service, shop, order_ids):
        ver = service._get_api_version()
        Queue = self.env["tiktok.queue.order"].sudo()
        created_queues = Queue
        for i in range(0, len(order_ids), 50):
            chunk = order_ids[i : i + 50]
            res = service._call_tiktok_api(
                "GET",
                f"/order/{ver}/orders",
                shop=shop,
                params={"ids": ",".join(chunk)},
                log_name="TikTok Get Orders Detail",
            )
            orders = (res.get("data") or {}).get("orders") or []
            for od in orders:
                q = Queue._upsert_order_queue(shop, od, default_name="Order data tiktok")
                if q:
                    created_queues |= q
        if created_queues:
            created_queues.action_create_sale_order()
        return len(created_queues)

    def _op_import_orders(self, service, shop, specific_ids=None):
        if specific_ids:
            return self._enqueue_and_process_orders(service, shop, specific_ids)

        ver = service._get_api_version()
        page_token = ""
        page_size = max(1, min(self.order_page_size or 20, 100))
        payload = {}
        if self.order_status:
            payload["order_status"] = self.order_status
        c_from = self.order_create_time_from or self.order_start_time
        c_to = self.order_create_time_to or self.order_end_time
        if c_from:
            payload["create_time_ge"] = int(c_from.replace(tzinfo=timezone.utc).timestamp())
        if c_to:
            payload["create_time_le"] = int(c_to.replace(tzinfo=timezone.utc).timestamp())
        if self.order_update_time_from:
            payload["update_time_ge"] = int(self.order_update_time_from.replace(tzinfo=timezone.utc).timestamp())
        if self.order_update_time_to:
            payload["update_time_le"] = int(self.order_update_time_to.replace(tzinfo=timezone.utc).timestamp())

        order_ids = []
        while True:
            params = {"page_size": page_size}
            if page_token:
                params["page_token"] = page_token
            if self.order_sort_by:
                params["sort_field"] = self.order_sort_by
            if self.order_sort_type:
                params["sort_order"] = self.order_sort_type
            res = service._call_tiktok_api(
                "POST",
                f"/order/{ver}/orders/search",
                shop=shop,
                params=params,
                payload=payload,
                log_name="TikTok Search Orders",
            )
            odata = res.get("data") or {}
            for o in odata.get("orders") or []:
                if o.get("id"):
                    order_ids.append(str(o["id"]))
            page_token = odata.get("next_page_token") or ""
            max_orders = max(500, (shop.company_id or self.env.company).number_tikTok_orders_retrieve or 500)
            if not page_token or len(order_ids) >= max_orders:
                break

        return self._enqueue_and_process_orders(service, shop, order_ids) if order_ids else 0

    def _op_export_stock(self, service, shop):
        ver = service._get_api_version()
        mapped_skus = self.env["tiktok.product.product"].sudo().search(
            [("tiktok_shop_id", "=", shop.id), ("odoo_product_id", "!=", False), ("tiktok_id", "!=", False), ("tiktok_sku_id", "!=", False)]
        )
        default_wh = shop.warehouse_ids[:1]
        tik_wh_id = default_wh.tiktok_id if default_wh else ""
        if not tik_wh_id:
            raise UserError(_("Shop '%s' has no TikTok Warehouse configured.") % shop.name)

        by_tmpl = {}
        for sku in mapped_skus:
            qty = max(0, int(sku.odoo_product_id.qty_available))
            by_tmpl.setdefault(sku.tiktok_id, []).append(
                {"id": sku.tiktok_sku_id, "inventory": [{"warehouse_id": tik_wh_id, "quantity": qty}]}
            )

        updated = 0
        for pid, sku_payload in by_tmpl.items():
            service._call_tiktok_api(
                "POST",
                f"/product/{ver}/products/{pid}/inventory/update",
                shop=shop,
                payload={"skus": sku_payload},
                log_name="TikTok Update Inventory",
            )
            updated += 1
        return updated

    def action_execute(self):
        """Execute selected TikTok import/export operation."""
        self.ensure_one()
        shop = self.tiktok_shop_id
        if not shop or not shop.access_token:
            raise UserError(_("Shop '%s' is not connected (missing access token).") % (shop.name if shop else ""))
        service = shop._ensure_service()

        count = 0
        if self.operations == "import_category":
            count = self._op_import_categories(service, shop)
        elif self.operations == "import_warehouse":
            count = self._op_import_warehouses(service, shop)
        elif self.operations == "import_brand":
            count = self._op_import_brands(service, shop)
        elif self.operations == "import_product":
            count = self._op_import_products(service, shop)
        elif self.operations == "import_specific_product":
            ids = [x.strip() for x in (self.import_specific_product or "").replace("\n", ",").split(",") if x.strip()]
            if not ids:
                raise UserError(_("Please enter at least one Specific Product ID."))
            count = self._op_import_products(service, shop, specific_ids=ids)
        elif self.operations == "import_order":
            count = self._op_import_orders(service, shop)
        elif self.operations == "import_specific_order":
            ids = [x.strip() for x in (self.import_specific_order or "").replace("\n", ",").split(",") if x.strip()]
            if not ids:
                raise UserError(_("Please enter at least one Specific Order ID."))
            count = self._op_import_orders(service, shop, specific_ids=ids)
        elif self.operations == "import_category_rule":
            ver = service._get_api_version()
            if not self.category_id or not self.category_id.tiktok_id:
                raise UserError(_("Please select a TikTok Category first."))
            service._call_tiktok_api(
                "GET",
                f"/product/{ver}/categories/{self.category_id.tiktok_id}/rules",
                shop=shop,
                log_name="TikTok Import Category Rules",
            )
            count = 1
        elif self.operations == "export_stock":
            count = self._op_export_stock(service, shop)

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("TikTok Operation"),
                "message": _("Completed '%s' (%s record(s)).") % (self.operations, count),
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    tiktok_shipfree_id = fields.Many2one(
        "product.product",
        string="Tiktok Shipfree",
        config_parameter="tiktok_shipfree_id",
    )
    tiktok_cron_orders_day = fields.Integer(
        related="company_id.tiktok_cron_orders_day",
        readonly=False,
    )
    tiktok_cron_time_type = fields.Selection(
        related="company_id.tiktok_cron_time_type",
        readonly=False,
    )
    number_tikTok_orders_retrieve = fields.Integer(
        related="company_id.number_tikTok_orders_retrieve",
        readonly=False,
    )
    check_get_by_status_index = fields.Boolean(
        related="company_id.check_get_by_status_index",
        readonly=False,
    )
    status_tiktok = fields.Selection(
        related="company_id.status_tiktok",
        readonly=False,
    )
    block_new_product_creation_tiktok = fields.Boolean(
        string="Block new product creation Tiktok",
        config_parameter="ngminhat_taycat_tiktok.block_new_product_creation",
    )
    block_product_not_connect_to_tiktok_id = fields.Many2one(
        related="company_id.block_product_not_connect_to_tiktok_id",
        readonly=False,
    )
