import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class TiktokService(models.Model):
    _name = "tiktok.service"
    _description = "Tiktok Service"

    name = fields.Char("Service Name", required=True)
    app_key = fields.Char("App Key", required=True)
    app_secret = fields.Char("App Secret", required=True)
    app_id = fields.Char("App ID", required=True)
    authorization_link = fields.Char("Authorization Link", required=True)
    redirect_url = fields.Char("Redirect URL")
    url_get_access_token = fields.Char("Token URL", required=True)
    api_url = fields.Char("API URL", required=True)
    webhook_url = fields.Char("Webhook URL")
    shop_cipher = fields.Char("Shop Cipher")
    version = fields.Char("API Version")
    active = fields.Boolean("Active", default=True)


class TiktokShop(models.Model):
    _name = "tiktok.shop"
    _description = "Tiktok Shop"

    name = fields.Char("Name", required=True)
    tiktok_shop_id = fields.Char("Shop ID")
    region = fields.Char("Region")
    open_id = fields.Char("Open ID")
    seller_name = fields.Char("Seller Name")
    seller_base_region = fields.Char("Seller Base Region")
    state = fields.Char("State")
    shop_cipher = fields.Char("Shop Cipher")
    access_token = fields.Text("Access Token")
    refresh_token = fields.Text("Refresh Token")
    access_token_expire_in = fields.Datetime("Access Token Expire In")
    refresh_token_expire_in = fields.Datetime("Refresh Token Expire In")
    partner_id = fields.Many2one("res.partner", string="Contact")
    type = fields.Integer("Type")
    user_type = fields.Integer("User Type")
    service_id = fields.Many2one("tiktok.service", string="Service", ondelete="set null")
    is_active = fields.Boolean("Active?", default=True)
    active = fields.Boolean("Active", default=True)
    warehouse_id = fields.Many2one("stock.warehouse", string="Default Warehouse")
    team_id = fields.Many2one("crm.team", string="Sales Team")
    company_id = fields.Many2one("res.company", string="Company", default=lambda self: self.env.company)

    @api.model
    def cron_token_refesh(self):
        """Scheduled hook for refreshing TikTok Shop OAuth tokens."""
        shops = self.search([("active", "=", True)])
        _logger.info("TikTok cron_token_refesh executed for %s active shop(s).", len(shops))
        return True


class TiktokDeliveryCarrier(models.Model):
    _name = "tiktok.delivery.carrier"
    _description = "Tiktok Delivery Carrier"

    name = fields.Char("Name")
    tiktok_id = fields.Char("Tiktok ID")
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")


class TiktokDeliveryService(models.Model):
    _name = "tiktok.delivery.service"
    _description = "Tiktok Delivery Services"
    _rec_name = "description"

    tiktok_id = fields.Char("Tiktok ID")
    code = fields.Char("Code")
    service_type = fields.Char("Delivery Option Type")
    description = fields.Char("Delivery Option Description")
    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")


class TiktokPaymentMethod(models.Model):
    _name = "tiktok.payment.method"
    _description = "Tiktok Payment Method"
    _rec_name = "payment_method_name"

    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    payment_term_id = fields.Many2one("account.payment.term", string="Payment Term")
    payment_method_code = fields.Char("Payments Method Code")
    payment_method_name = fields.Char("Payments Method Name")
    payment_method_type = fields.Char("Payments Method Type")
    active = fields.Boolean("Status", default=True)


class TiktokStockWarehouse(models.Model):
    _name = "tiktok.stock.warehouse"
    _description = "Tiktok Stock Warehouse"

    tiktok_shop_id = fields.Many2one("tiktok.shop", string="Shop", ondelete="set null")
    tiktok_id = fields.Char("Tiktok ID")
    name = fields.Char("Name")
    warehouse_effect_status = fields.Char("Warehouse Effect Status")
    warehouse_status = fields.Char("Warehouse Status")
    warehouse_sub_type = fields.Char("Warehouse Sub Type")
    warehouse_type = fields.Char("Warehouse Type")
    warehouse_address = fields.Text("Warehouse Address")
    is_default = fields.Boolean("Is Default")
