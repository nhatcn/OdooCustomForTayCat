import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class ShopeeQueueOrder(models.Model):
    _name = "shopee.queue.order"
    _description = "Shopee Queue Order"
    _order = "id desc"

    name = fields.Char("Queue Name", index=True)
    order_id = fields.Char("Shopee Order SN", index=True)
    shopee_shop_id = fields.Many2one("shopee.shop", string="Shopee Shop", ondelete="set null")
    sale_id = fields.Many2one("sale.order", string="Sale Order", ondelete="set null")
    state_create = fields.Char("State", index=True)
    message = fields.Char("Message")
    error = fields.Char("Error")
    order_data = fields.Text("Order Payload")

    @api.model
    def _cron_shopee_run_create_orders(self):
        """Scheduled hook for processing queued Shopee orders."""
        pending = self.search_count([("state_create", "in", ("draft", "pending", "queue"))])
        _logger.info("Shopee _cron_shopee_run_create_orders executed (%s pending queue rows).", pending)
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
    _description = "Shopee Operations"
    _order = "id desc"

    name = fields.Char("Operation")
    shop_id = fields.Many2one("ecommerce.shop", string="App", ondelete="set null")
    shopee_shop_ids = fields.Many2many(
        "shopee.shop",
        "shopee_shop_wizard_sync_ecommerce_shopee_rel",
        "wizard_sync_ecommerce_shopee_id",
        "shopee_shop_id",
        string="Shopee Shops",
    )
    order_code = fields.Char("Order SN")
    order_status = fields.Char("Order Status")
    order_time_range_field = fields.Char("Time Range Field")
    categories_language = fields.Char("Categories Language")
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
    check_categorys = fields.Boolean("Sync Categories")
    check_categorys_item = fields.Boolean("Sync Category Items")
    check_categories = fields.Boolean("Categories")
    check_discount = fields.Boolean("Sync Discounts")
    check_logistics = fields.Boolean("Sync Logistics")
    check_product = fields.Boolean("Sync Products")
    check_sync_category = fields.Boolean("Sync Category Tree")
    check_get_order_code = fields.Boolean("Get By Order SN")
    check_order = fields.Boolean("Sync Orders")

    def action_run_operation(self):
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Shopee Operations",
                "message": "Operation record saved.",
                "type": "info",
                "sticky": False,
            },
        }


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ngminhat_taycat_shopee_auto_sync = fields.Boolean(
        string="Auto Sync Shopee Orders",
        config_parameter="ngminhat_taycat_shopee.auto_sync",
    )
    ngminhat_taycat_shopee_sync_inventory = fields.Boolean(
        string="Auto Sync Shopee Inventory",
        config_parameter="ngminhat_taycat_shopee.sync_inventory",
    )
    ngminhat_taycat_shopee_default_warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Default Shopee Warehouse",
        config_parameter="ngminhat_taycat_shopee.default_warehouse_id",
    )
