from odoo import api, fields, models


class TiktokProductCategory(models.Model):
    _name = "tiktok.product.category"
    _description = "Tiktok Product Category"
    _order = "id desc"

    name = fields.Char("Category Name", index=True)
    tiktok_id = fields.Char("Tiktok ID", index=True)
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    tiktok_parent_id = fields.Many2one("tiktok.product.category", string="Parent Category", ondelete="set null")
    is_leaf = fields.Boolean("Is Leaf")
    is_size_chart_mandatory = fields.Boolean("Size Chart Mandatory")


class TiktokProductBrand(models.Model):
    _name = "tiktok.product.brand"
    _description = "Tiktok Product Brand"

    name = fields.Char("Brand Name")
    tiktok_id = fields.Char("Tiktok ID", index=True)
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    tiktok_status = fields.Integer("Tiktok Status")


class TiktokProductTemplate(models.Model):
    _name = "tiktok.product.template"
    _description = "Tiktok Product Template"
    _order = "id desc"

    name = fields.Char("Product Name")
    tiktok_id = fields.Char("Tiktok ID", index=True)
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    odoo_product_template_id = fields.Many2one("product.template", string="Odoo Product Template", ondelete="set null")
    brand_id = fields.Many2one("tiktok.product.brand", string="Brand", ondelete="set null")
    warranty_period_id = fields.Integer("Warranty Period ID")
    tiktok_categ_id = fields.Many2one("tiktok.product.category", string="Tiktok Category", ondelete="set null")
    warranty_policy = fields.Char("Warranty Policy")
    description = fields.Text("Product Description")
    list_price = fields.Float("Retail Price")
    is_cod_open = fields.Boolean("Cash on Delivery")
    package_height = fields.Integer("Package Height")
    package_length = fields.Integer("Package Length")
    package_width = fields.Integer("Package Width")
    package_weight = fields.Float("Weight with Package")
    tiktok_create_time = fields.Datetime("Create Time")
    tiktok_update_time = fields.Datetime("Update Time")
    variant_ids = fields.One2many("tiktok.product.product", "tiktok_tmpl_id", string="Variants")
    variant_count = fields.Integer("Variant Count", compute="_compute_variant_count")

    @api.depends("variant_ids")
    def _compute_variant_count(self):
        for rec in self:
            rec.variant_count = len(rec.variant_ids)


class TiktokProductProduct(models.Model):
    _name = "tiktok.product.product"
    _description = "Tiktok Product"
    _order = "id desc"

    name = fields.Char("Product Name", translate=True)
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    tiktok_tmpl_id = fields.Many2one("tiktok.product.template", string="Tiktok Product Template", ondelete="cascade")
    odoo_product_id = fields.Many2one("product.product", string="Odoo Product", ondelete="set null")
    tiktok_id = fields.Char("Tiktok Product ID", index=True)
    seller_sku = fields.Char("Seller SKU", index=True)
    tiktok_sku_id = fields.Char("Tiktok SKU ID", index=True)
    tiktok_create_time = fields.Datetime("Create Time")
    tiktok_update_time = fields.Datetime("Update Time")
    is_mapped = fields.Boolean("Mapped", compute="_compute_is_mapped", store=True)

    @api.depends("odoo_product_id")
    def _compute_is_mapped(self):
        for rec in self:
            rec.is_mapped = bool(rec.odoo_product_id)
