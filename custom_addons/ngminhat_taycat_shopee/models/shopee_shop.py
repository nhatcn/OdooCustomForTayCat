import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class EcommerceShop(models.Model):
    _name = "ecommerce.shop"
    _description = "Shopee App Management"
    _order = "id desc"

    name = fields.Char("App Name", required=True)
    shop_type = fields.Char("Platform Type", default="shopee")
    url_api = fields.Char("API URL")
    client_key = fields.Char("Partner ID / Client Key")
    secret_key = fields.Char("Partner Key / Secret Key")
    redirect_url = fields.Char("Redirect URL")
    access_token = fields.Char("Access Token")
    expires_in = fields.Integer("Expires In (s)")
    shop_sandbox = fields.Char("Environment")
    authorization = fields.Boolean("Authorized")
    use_bizapp_account = fields.Boolean("Use BizApps Account")
    shopee_id = fields.Integer("Shopee External ID")
    temporary_company_id = fields.Integer("Company Ref ID")
    message = fields.Char("Status Message")
    shopee_shop_ids = fields.One2many("shopee.shop", "ecommerce_id", string="Shopee Shops")


class ShopeeShop(models.Model):
    _name = "shopee.shop"
    _description = "Shopee Shop"
    _rec_name = "shop_name"
    _order = "id desc"

    shop_name = fields.Char("Shop Name")
    origin_shop_name = fields.Char("Origin Shop Name")
    shop_id = fields.Integer("Shopee Shop ID", index=True)
    ecommerce_id = fields.Many2one("ecommerce.shop", string="App Management", ondelete="set null")
    company_id = fields.Many2one("res.company", string="Company", default=lambda self: self.env.company)
    country = fields.Char("Country")
    status = fields.Char("Status")
    sync_inventory = fields.Char("Sync Inventory", default="manual")
    shop_description = fields.Char("Description")
    item_limit = fields.Integer("Item Limit")
    non_pre_order_dts = fields.Integer("Days To Ship Limit")
    disable_make_offer = fields.Char("Disable Make Offer")
    installment_status = fields.Char("Installment Status")
    sip_a_shops = fields.Char("SIP Affiliate Shops")
    request_id = fields.Char("Request ID")
    code = fields.Char("Auth Code")
    message = fields.Char("Message")
    access_token = fields.Char("Access Token")
    refresh_token = fields.Char("Refresh Token")
    enable_display_unitno = fields.Boolean("Display Unit No.")
    is_cb = fields.Boolean("Cross Border (CB)")
    is_cnsc = fields.Boolean("CNSC")
    is_sip = fields.Boolean("SIP Shop")
    auth_time = fields.Datetime("Auth Time")
    expire_time = fields.Datetime("Token Expire Time")
    last_call = fields.Datetime("Last API Call")
    expire_date = fields.Datetime("License Expire Date")
    date_from_old = fields.Datetime("Last Sync From")

    @api.model
    def cron_action_sync_all(self):
        """Scheduled hook for pulling all Shopee shop data."""
        shops = self.search([])
        _logger.info("Shopee cron_action_sync_all executed for %s shop(s).", len(shops))
        return True

    @api.model
    def cron_action_sync_all_product(self):
        """Scheduled hook for pulling all Shopee product data."""
        shops = self.search([])
        _logger.info("Shopee cron_action_sync_all_product executed for %s shop(s).", len(shops))
        return True

    @api.model
    def _cron_resfresh_token_shopee(self):
        """Scheduled hook for refreshing Shopee OAuth tokens."""
        shops = self.search([])
        _logger.info("Shopee _cron_resfresh_token_shopee executed for %s shop(s).", len(shops))
        return True
