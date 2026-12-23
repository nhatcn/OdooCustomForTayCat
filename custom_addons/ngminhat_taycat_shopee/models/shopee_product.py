import ast
import json
from markupsafe import escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class ShopeeProductCategory(models.Model):
    _name = "shopee.product.category"
    _description = "Shopee Category"
    _rec_name = "complete_name"
    _order = "id desc"

    name = fields.Char("Category Name", required=True)
    complete_name = fields.Char("Complete Name", index=True)
    parent_path = fields.Char("Parent Path", index=True)
    parent_id = fields.Many2one("shopee.product.category", string="Parent Category", ondelete="set null")
    shop_id = fields.Many2one("ecommerce.shop", string="App", ondelete="set null")
    shopee_id = fields.Many2one("shopee.shop", string="Shopee Shop", ondelete="set null")
    shopee_category_id = fields.Integer("Shopee Category ID", index=True)
    shopee_parent_id = fields.Integer("Shopee Parent ID")
    shopee_max_limit = fields.Integer("Max Limit")
    shopee_min_limit = fields.Integer("Min Limit")
    shopee_has_children = fields.Boolean("Has Children")


class EcommerceProductImage(models.Model):
    _name = "ecommerce.product.image"
    _description = "Shopee Product Image"
    _order = "sequence, id"

    sequence = fields.Integer("Sequence", default=10)
    product_id = fields.Many2one("ecommerce.product", string="Shopee Product", required=True, ondelete="cascade", index=True)
    image_id = fields.Char("Shopee Image ID")
    url_image = fields.Char("Url Image", required=True)
    image_html = fields.Html("Image", compute="_compute_image_html", sanitize=False)

    @api.depends("url_image")
    def _compute_image_html(self):
        for rec in self:
            url = (rec.url_image or "").strip()
            if url:
                safe = escape(url)
                rec.image_html = f'<img src="{safe}" alt="Shopee Image" style="max-height:76px;max-width:76px;object-fit:contain;border-radius:4px;"/>'
            else:
                rec.image_html = ""


class EcommerceProductLocationLine(models.Model):
    _name = "ecommerce.product.location.line"
    _description = "Shopee Product Warehouse Stock"
    _order = "id"

    product_id = fields.Many2one("ecommerce.product", string="Shopee Product", required=True, ondelete="cascade", index=True)
    shopee_location = fields.Char("Shopee location")
    shopee_location_name = fields.Char("Shopee location name")
    odoo_location_id = fields.Many2one("stock.location", string="Odoo location", ondelete="set null")
    qty = fields.Float("Kho hàng", digits="Product Unit of Measure")


class EcommerceProductWholesale(models.Model):
    _name = "ecommerce.product.wholesale"
    _description = "Shopee Product Wholesale Price"
    _order = "min_qty, id"

    product_id = fields.Many2one("ecommerce.product", string="Shopee Product", required=True, ondelete="cascade", index=True)
    min_qty = fields.Integer("Tối thiểu", default=1)
    max_qty = fields.Integer("Tối đa", default=1)
    unit_price = fields.Float("Đơn giá", digits="Product Price")


class EcommerceProduct(models.Model):
    _name = "ecommerce.product"
    _description = "Shopee Product Listing"
    _order = "id desc"

    name = fields.Char("Product Name")
    variant_name = fields.Char("Variant Name")
    default_code = fields.Char("Internal Reference / SKU")
    ecommerce_id = fields.Char("Ecommerce Ref")
    description_sale = fields.Text("Sales Description", translate=True)

    odoo_tmpl_id = fields.Many2one("product.template", string="Odoo Product", ondelete="set null")
    odoo_variant_id = fields.Many2one("product.product", string="Odoo Variant", ondelete="set null")
    odoo_location_id = fields.Many2one("stock.location", string="Stock Location", ondelete="set null")
    company_id = fields.Many2one("res.company", string="Company", default=lambda self: self.env.company)
    shop_id = fields.Many2one("ecommerce.shop", string="App", ondelete="set null")
    shopee_id = fields.Many2one("shopee.shop", string="Shopee Shop", ondelete="set null")
    shopee_category_id = fields.Many2one("shopee.product.category", string="Shopee Category", ondelete="set null")

    shopee_item_id = fields.Char("Shopee Item ID", index=True)
    shopee_item_sku = fields.Char("Shopee Item SKU", index=True)
    shopee_variation_id = fields.Char("Shopee Variation ID", index=True)
    shopee_status = fields.Char("Shopee Status")
    shopee_status_note = fields.Char("Status Note")
    shopee_currency = fields.Char("Currency")
    shopee_condition = fields.Char("Condition")
    shopee_brand = fields.Char("Brand")
    shopee_location = fields.Char("Shopee Location")
    shopee_price_source = fields.Char("Price Source")
    shopee_tenures = fields.Char("Installment Tenures")
    shopee_images = fields.Char("Images")

    is_shopee = fields.Boolean("Is Shopee Product", default=True)
    shopee_is_2tier_item = fields.Boolean("2-Tier Item")
    shopee_is_pre_order = fields.Boolean("Pre-Order")
    shopee_has_model = fields.Boolean("Has Variants")

    list_price = fields.Float("Odoo List Price")
    shopee_current_price = fields.Float("Shopee Current Price")
    shopee_original_price = fields.Float("Shopee Original Price")
    shopee_inflated_price = fields.Float("Inflated Price")
    shopee_inflated_original_price = fields.Float("Inflated Original Price")
    shopee_sip_item_price = fields.Float("SIP Item Price")
    shopee_weight = fields.Float("Weight (kg)")
    shopee_rating_star = fields.Float("Rating Star")

    shopee_stock = fields.Integer("Shopee Stock")
    shopee_normal_stock = fields.Integer("Normal Stock")
    shopee_reserved_stock = fields.Integer("Reserved Stock")
    shopee_stock_type = fields.Integer("Stock Type")
    shopee_sales = fields.Integer("Sales Count")
    shopee_views = fields.Integer("Views")
    shopee_likes = fields.Integer("Likes")
    shopee_cmt_count = fields.Integer("Comments")
    shopee_days_to_ship = fields.Integer("Days To Ship")
    shopee_discount_id = fields.Integer("Discount ID")
    shopee_package_length = fields.Integer("Length (cm)")
    shopee_package_width = fields.Integer("Width (cm)")
    shopee_package_height = fields.Integer("Height (cm)")

    shopee_create_time = fields.Datetime("Shopee Created At")
    shopee_update_time = fields.Datetime("Shopee Updated At")
    shopee_modified_time = fields.Datetime("Shopee Modified At")
    last_date_update_stock = fields.Datetime("Last Stock Update")

    logistic_ids = fields.Many2many(
        "delivery.carrier",
        "ecommerce_product_delivery_carrier_rel",
        "ecommerce_product_id",
        "carrier_id",
        string="Kho vận",
    )
    location_line_ids = fields.One2many("ecommerce.product.location.line", "product_id", string="Kho hàng")
    image_line_ids = fields.One2many("ecommerce.product.image", "product_id", string="Image Product")
    wholesale_ids = fields.One2many("ecommerce.product.wholesale", "product_id", string="WHOLESALES")

    @api.depends("name", "variant_name")
    def _compute_display_name(self):
        for rec in self:
            if rec.variant_name and rec.name:
                rec.display_name = f"{rec.name} ({rec.variant_name})"
            else:
                rec.display_name = rec.name or rec.variant_name or ""

    @api.onchange("odoo_variant_id")
    def _onchange_odoo_variant_id(self):
        for rec in self:
            if rec.odoo_variant_id:
                rec.odoo_tmpl_id = rec.odoo_variant_id.product_tmpl_id
                if not rec.default_code and rec.odoo_variant_id.default_code:
                    rec.default_code = rec.odoo_variant_id.default_code

    @api.onchange("odoo_tmpl_id")
    def _onchange_odoo_tmpl_id(self):
        for rec in self:
            if rec.odoo_tmpl_id and (not rec.odoo_variant_id or rec.odoo_variant_id.product_tmpl_id != rec.odoo_tmpl_id):
                rec.odoo_variant_id = rec.odoo_tmpl_id.product_variant_id

    def write(self, vals):
        res = super().write(vals)
        if ("odoo_variant_id" in vals or "odoo_tmpl_id" in vals) and not self.env.context.get("skip_shopee_auto_remap"):
            mapped_item_ids = [
                str(x)
                for x in self.filtered(lambda r: r.is_shopee and r.shopee_item_id and (r.odoo_variant_id or r.odoo_tmpl_id)).mapped("shopee_item_id")
            ]
            if mapped_item_ids:
                orders = self.env["sale.order"].sudo().search(
                    [
                        ("order_type", "=", "shopee"),
                        ("shopee_has_unlinked_product", "=", True),
                        ("state", "in", ("draft", "sent")),
                        ("order_line.shopee_item_id", "in", mapped_item_ids),
                    ]
                )
                if orders:
                    orders.action_remap_shopee_products()
        return res

    @staticmethod
    def _parse_images_dict(raw_images):
        if not raw_images:
            return [], []
        if isinstance(raw_images, dict):
            data = raw_images
        else:
            text = str(raw_images).strip()
            try:
                data = json.loads(text)
            except Exception:
                try:
                    data = ast.literal_eval(text)
                except Exception:
                    return [], []
        if not isinstance(data, dict):
            return [], []
        id_list = data.get("image_id_list") or []
        url_list = data.get("image_url_list") or []
        return list(id_list), list(url_list)

    def _sync_lines_from_payload(self, force_images=False):
        Image = self.env["ecommerce.product.image"].sudo()
        LocLine = self.env["ecommerce.product.location.line"].sudo()
        for rec in self:
            if (force_images or not rec.image_line_ids) and rec.shopee_images:
                id_list, url_list = self._parse_images_dict(rec.shopee_images)
                if force_images and rec.image_line_ids:
                    rec.image_line_ids.unlink()
                pairs = []
                if url_list:
                    for idx, url in enumerate(url_list):
                        img_id = id_list[idx] if idx < len(id_list) else ""
                        if url:
                            pairs.append((img_id, url))
                elif id_list:
                    for img_id in id_list:
                        if img_id:
                            pairs.append((img_id, f"https://cf.shopee.vn/file/{img_id}"))
                for seq_idx, (img_id, url) in enumerate(pairs, start=1):
                    Image.create(
                        {
                            "sequence": seq_idx * 10,
                            "product_id": rec.id,
                            "image_id": img_id,
                            "url_image": url,
                        }
                    )
            if not rec.location_line_ids and (rec.shopee_location or rec.shopee_stock or rec.odoo_location_id):
                LocLine.create(
                    {
                        "product_id": rec.id,
                        "shopee_location": rec.shopee_location or "",
                        "shopee_location_name": rec.shopee_location or "",
                        "odoo_location_id": rec.odoo_location_id.id if rec.odoo_location_id else False,
                        "qty": float(rec.shopee_stock or 0.0),
                    }
                )

    def _sync_seller_stock_lines(self, seller_stock_list):
        """Sync warehouse stock lines from Shopee stock_info_v2.seller_stock while keeping Odoo location links."""
        LocLine = self.env["ecommerce.product.location.line"].sudo()
        StockLoc = self.env["stock.location"].sudo()
        for rec in self:
            if not seller_stock_list:
                continue
            existing_by_loc = {
                (line.shopee_location or ""): line for line in rec.location_line_ids
            }
            seen_locs = set()
            for entry in seller_stock_list:
                loc_code = str(entry.get("location_id") or "").strip()
                qty = float(entry.get("stock") or 0.0)
                seen_locs.add(loc_code)
                line = existing_by_loc.get(loc_code)
                if line:
                    line.write({"qty": qty})
                else:
                    odoo_loc = (
                        StockLoc.search([("name", "=", loc_code)], limit=1)
                        if loc_code
                        else False
                    )
                    LocLine.create(
                        {
                            "product_id": rec.id,
                            "shopee_location": loc_code,
                            "shopee_location_name": loc_code or "Shopee",
                            "odoo_location_id": odoo_loc.id if odoo_loc else False,
                            "qty": qty,
                        }
                    )
            for loc_code, line in existing_by_loc.items():
                if loc_code not in seen_locs:
                    line.unlink()

    def init(self):
        super().init()
        with self.env.cr.savepoint():
            self.env.cr.execute(
                "SELECT to_regclass('ecommerce_product_image'), to_regclass('ecommerce_product_location_line')"
            )
            img_tbl, loc_tbl = self.env.cr.fetchone()
            if img_tbl and loc_tbl:
                missing = self.sudo().search(
                    ["|", ("image_line_ids", "=", False), ("location_line_ids", "=", False)]
                )
                if missing:
                    missing._sync_lines_from_payload()

    def _get_shopee_shop_and_app(self):
        self.ensure_one()
        shop = self.shopee_id or self.env["shopee.shop"].sudo().search([], limit=1)
        if not shop:
            raise UserError(_("Vui lòng chọn Cửa hàng Shopee trước khi đồng bộ."))
        app = self.shop_id or shop._ensure_app()
        return shop, app

    def action_update_on_shopee(self):
        """Update item metadata on Shopee via /api/v2/product/update_item."""
        for rec in self:
            if not rec.shopee_item_id:
                raise UserError(_("Sản phẩm chưa có ID Sản phẩm Shopee."))
            shop, app = rec._get_shopee_shop_and_app()
            payload = {
                "item_id": int(rec.shopee_item_id),
                "item_name": rec.name or "",
            }
            if rec.shopee_item_sku or rec.default_code:
                payload["item_sku"] = (rec.shopee_item_sku or rec.default_code).strip()
            if rec.shopee_weight:
                payload["weight"] = float(rec.shopee_weight)
            if rec.shopee_category_id and rec.shopee_category_id.shopee_category_id:
                payload["category_id"] = int(rec.shopee_category_id.shopee_category_id)
            if rec.shopee_condition:
                payload["condition"] = rec.shopee_condition
            if rec.shopee_package_length or rec.shopee_package_width or rec.shopee_package_height:
                payload["dimension"] = {
                    "package_length": int(rec.shopee_package_length or 0),
                    "package_width": int(rec.shopee_package_width or 0),
                    "package_height": int(rec.shopee_package_height or 0),
                }
            if rec.shopee_days_to_ship:
                payload["pre_order"] = {
                    "is_pre_order": bool(rec.shopee_is_pre_order),
                    "days_to_ship": int(rec.shopee_days_to_ship),
                }
            app._call_shopee_api(
                "POST",
                "/api/v2/product/update_item",
                shop=shop,
                payload=payload,
                activity="update_item",
                model_name="ecommerce.product",
            )
            rec.shopee_update_time = fields.Datetime.now()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Shopee"),
                "message": _("Đã cập nhật thông tin sản phẩm lên Shopee."),
                "type": "success",
                "sticky": False,
            },
        }

    def action_delete_on_shopee(self):
        """Delete item on Shopee via /api/v2/product/delete_item."""
        for rec in self:
            if not rec.shopee_item_id:
                raise UserError(_("Sản phẩm chưa có ID Sản phẩm Shopee."))
            shop, app = rec._get_shopee_shop_and_app()
            app._call_shopee_api(
                "POST",
                "/api/v2/product/delete_item",
                shop=shop,
                payload={"item_id": int(rec.shopee_item_id)},
                activity="delete_item",
                model_name="ecommerce.product",
            )
            rec.shopee_status = "DELETED"
        return True

    def action_update_price_stock_shopee(self):
        """Push current price and stock to Shopee for this product/variant."""
        for rec in self:
            if not rec.shopee_item_id:
                raise UserError(_("Sản phẩm chưa có ID Sản phẩm Shopee."))
            shop, app = rec._get_shopee_shop_and_app()
            model_id = int(rec.shopee_variation_id) if (rec.shopee_variation_id and str(rec.shopee_variation_id).isdigit()) else 0
            if rec.shopee_current_price > 0:
                app._call_shopee_api(
                    "POST",
                    "/api/v2/product/update_price",
                    shop=shop,
                    payload={
                        "item_id": int(rec.shopee_item_id),
                        "price_list": [{"model_id": model_id, "original_price": float(rec.shopee_current_price)}],
                    },
                    activity="update_price",
                    model_name="ecommerce.product",
                )
            stock_entries = []
            if rec.location_line_ids:
                for line in rec.location_line_ids:
                    entry = {"seller_stock": int(line.qty or 0)}
                    if line.shopee_location:
                        entry["location_id"] = line.shopee_location
                    stock_entries.append(entry)
            else:
                entry = {"seller_stock": int(rec.shopee_stock or 0)}
                if rec.shopee_location:
                    entry["location_id"] = rec.shopee_location
                stock_entries.append(entry)

            app._call_shopee_api(
                "POST",
                "/api/v2/product/update_stock",
                shop=shop,
                payload={
                    "item_id": int(rec.shopee_item_id),
                    "stock_list": [{"model_id": model_id, "seller_stock": stock_entries}],
                },
                activity="update_stock",
                model_name="ecommerce.product",
            )
            rec.last_date_update_stock = fields.Datetime.now()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Shopee"),
                "message": _("Đã cập nhật giá và tồn kho lên Shopee."),
                "type": "success",
                "sticky": False,
            },
        }
