from odoo import fields, models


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
