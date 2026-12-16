from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import time
from urllib.parse import urlencode

import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class EcommerceShop(models.Model):
    _name = "ecommerce.shop"
    _description = "Shopee App Management"
    _order = "id desc"

    name = fields.Char("App Name", required=True)
    shop_type = fields.Char("Platform Type", default="shopee")
    url_api = fields.Char("API URL", default="https://partner.shopeemobile.com")
    client_key = fields.Char("Client Key")
    secret_key = fields.Char("Secret Key")
    redirect_url = fields.Char("Redirect URL")
    access_token = fields.Char("Access Token")
    expires_in = fields.Integer("Expires In (s)")
    shop_sandbox = fields.Selection(
        [
            ("live", "Live Environment"),
            ("sandbox", "Sandbox Mode"),
        ],
        string="Sandbox Environment",
        required=True,
        default="live",
    )
    authorization = fields.Boolean("Authorized")
    shopee_id = fields.Integer("Shopee External ID")
    temporary_company_id = fields.Integer("Company Ref ID")
    message = fields.Char("Status Message")
    shopee_shop_ids = fields.One2many("shopee.shop", "ecommerce_id", string="Shopee Shops")

    @api.onchange("shop_sandbox")
    def _onchange_shop_sandbox(self):
        for rec in self:
            if rec.shop_sandbox == "sandbox":
                rec.url_api = "https://partner.test-stable.shopeemobile.com"
            else:
                rec.url_api = "https://partner.shopeemobile.com"

    def _get_api_host(self):
        self.ensure_one()
        raw = (self.url_api or "").strip().rstrip("/")
        if self.shop_sandbox == "sandbox":
            if not raw or raw == "https://partner.shopeemobile.com":
                return "https://partner.test-stable.shopeemobile.com"
            return raw
        if not raw or raw == "https://partner.test-stable.shopeemobile.com":
            return "https://partner.shopeemobile.com"
        return raw

    def _get_partner_credentials(self):
        self.ensure_one()
        raw_id = (self.client_key or "").strip()
        raw_key = (self.secret_key or "").strip()
        if not raw_id or not raw_key:
            raise UserError(
                _("Please configure Client Key (Partner ID) and Secret Key before calling Shopee API.")
            )
        if not raw_id.isdigit():
            raise UserError(_("Client Key (Partner ID) must be numeric."))
        return int(raw_id), raw_key

    def _compute_sign(self, path, ts, access_token=None, shop_id=None):
        """Compute Shopee Open Platform v2 HMAC-SHA256 signature."""
        partner_id, partner_key = self._get_partner_credentials()
        base = f"{partner_id}{path}{ts}"
        if access_token:
            base += str(access_token)
        if shop_id:
            base += str(shop_id)
        return hmac.new(
            partner_key.encode("utf-8"),
            base.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _call_shopee_api(
        self,
        method,
        path,
        shop=None,
        params=None,
        payload=None,
        activity="api_call",
        model_name=None,
        require_shop_auth=True,
    ):
        """Execute Shopee Open API v2 request and record history in log.history.shopee."""
        self.ensure_one()
        partner_id, _partner_key = self._get_partner_credentials()
        clean_path = "/" + path.lstrip("/")
        host = self._get_api_host()
        url = f"{host}{clean_path}"
        ts = int(time.time())

        query = dict(params or {})
        query["partner_id"] = partner_id
        query["timestamp"] = ts

        token = None
        ext_shop_id = None
        if require_shop_auth and shop:
            if not shop.access_token:
                raise UserError(_("Shop '%s' has no Access Token. Please authorize again.") % shop.shop_name)
            if not shop.shop_id:
                raise UserError(_("Shop '%s' has no Shopee Shop ID.") % shop.shop_name)
            token = shop.access_token
            ext_shop_id = int(shop.shop_id)
            query["access_token"] = token
            query["shop_id"] = ext_shop_id

        query["sign"] = self._compute_sign(clean_path, ts, access_token=token, shop_id=ext_shop_id)

        body_str = json.dumps(payload, separators=(",", ":"), ensure_ascii=False) if payload is not None else ""
        headers = {"Content-Type": "application/json"}

        log_vals = {
            "shopee_shop_id": shop.id if shop else False,
            "activity_selection": activity or clean_path,
            "model": model_name or (shop._name if shop else self._name),
            "url": url,
            "payload": (json.dumps({"params": query, "body": payload}, ensure_ascii=False))[:50000],
            "date_sync": fields.Datetime.now(),
        }

        try:
            resp = requests.request(
                method=method.upper(),
                url=url,
                params=query,
                data=body_str.encode("utf-8") if body_str else None,
                headers=headers,
                timeout=30,
            )
            resp_text = resp.text or ""
            try:
                data = resp.json()
            except Exception:
                data = {"error": "invalid_json", "message": resp_text}

            err = data.get("error") if isinstance(data, dict) else "http_error"
            msg = data.get("message") if isinstance(data, dict) else resp.reason
            ok = resp.ok and not err
            log_vals["state"] = "done" if ok else "error"
            log_vals["error"] = "" if ok else f"{err}: {msg or resp_text[:300]}"
            log_vals["data"] = resp_text[:50000]
            self.env["log.history.shopee"].sudo().create(log_vals)

            if shop:
                shop.sudo().write({"last_call": fields.Datetime.now()})

            if not ok:
                raise UserError(_("Shopee API error (%s): %s") % (err or resp.status_code, msg or resp_text[:300]))
            return data
        except UserError:
            raise
        except Exception as exc:
            log_vals["state"] = "error"
            log_vals["error"] = str(exc)[:500]
            log_vals["data"] = str(exc)
            self.env["log.history.shopee"].sudo().create(log_vals)
            raise UserError(_("Shopee connection failed: %s") % exc)

    def action_authorize(self):
        """Generate Shopee Open Platform v2 authorization URL and redirect seller."""
        self.ensure_one()
        partner_id, _partner_key = self._get_partner_credentials()
        path = "/api/v2/shop/auth_partner"
        ts = int(time.time())
        sign = self._compute_sign(path, ts)
        web_base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        raw_redirect = (self.redirect_url or "").strip()
        if raw_redirect and "bizapps.vn" not in raw_redirect:
            redirect_uri = raw_redirect
        else:
            redirect_uri = f"{web_base}/ngminhat_taycat_shopee/oauth/callback" if web_base else ""
        if not redirect_uri:
            raise UserError(_("Please configure Redirect URL before authorizing."))

        self.env["ir.config_parameter"].sudo().set_param(
            "ngminhat_taycat_shopee.last_auth_app_id", str(self.id)
        )
        query = {
            "partner_id": partner_id,
            "timestamp": ts,
            "sign": sign,
            "redirect": redirect_uri,
        }
        auth_url = f"{self._get_api_host()}{path}?{urlencode(query)}"
        return {
            "type": "ir.actions.act_url",
            "url": auth_url,
            "target": "new",
        }

    def _exchange_auth_code_and_sync_shop(self, auth_code, ext_shop_id=False, main_account_id=None):
        """Exchange Shopee auth code for tokens and update/create shopee.shop."""
        self.ensure_one()
        partner_id, _partner_key = self._get_partner_credentials()
        body = {"code": auth_code, "partner_id": partner_id}
        if ext_shop_id:
            body["shop_id"] = int(ext_shop_id)
        elif main_account_id and str(main_account_id).isdigit():
            body["main_account_id"] = int(main_account_id)

        token_data = self._call_shopee_api(
            "POST",
            "/api/v2/auth/token/get",
            payload=body,
            activity="auth_token_get",
            require_shop_auth=False,
        )

        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        expire_in = int(token_data.get("expire_in") or 14400)
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        expire_dt = now_dt + timedelta(seconds=expire_in)

        shop_ids = []
        if ext_shop_id:
            shop_ids = [int(ext_shop_id)]
        elif token_data.get("shop_id_list"):
            shop_ids = [int(sid) for sid in token_data["shop_id_list"]]

        Shop = self.env["shopee.shop"].sudo()
        synced = Shop
        for sid in shop_ids:
            vals = {
                "shop_id": sid,
                "ecommerce_id": self.id,
                "code": auth_code,
                "access_token": access_token,
                "refresh_token": refresh_token,
                "auth_time": now_dt,
                "expire_time": expire_dt,
                "request_id": token_data.get("request_id") or "",
                "status": "NORMAL",
            }
            existing = Shop.search([("shop_id", "=", sid)], limit=1)
            if existing:
                existing.write(vals)
                shop_rec = existing
            else:
                vals["shop_name"] = f"Shopee {sid}"
                shop_rec = Shop.create(vals)
            shop_rec._sync_shop_info()
            synced |= shop_rec

        self.write({"authorization": True, "message": "Authorized"})
        return synced


class ShopeeShop(models.Model):
    _name = "shopee.shop"
    _description = "Shopee Shop"
    _rec_name = "shop_name"
    _order = "id desc"

    shop_name = fields.Char(
        "Shop Name",
        help="Display name of the Shopee shop.",
    )
    origin_shop_name = fields.Char("Origin Shop Name")
    shop_id = fields.Integer(
        "Shop ID",
        index=True,
        help="Shopee unique Shop ID returned by Shopee Open Platform.",
    )
    ecommerce_id = fields.Many2one("ecommerce.shop", string="App Management", ondelete="set null")
    company_id = fields.Many2one("res.company", string="Company", default=lambda self: self.env.company)
    country = fields.Char("Country")
    status = fields.Selection(
        [
            ("NORMAL", "NORMAL"),
            ("BANNED", "BANNED"),
            ("FROZEN", "FROZEN"),
        ],
        string="Status",
        default="NORMAL",
    )
    sync_inventory = fields.Selection(
        [
            ("first_sync", "Only sync Shopee stock for products first created in Odoo"),
            ("always", "Always sync Odoo stock to Shopee"),
            ("manual", "Manual sync"),
        ],
        string="Sync Shopee Inventory",
        required=True,
        default="first_sync",
    )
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
    is_cb = fields.Boolean(
        "Cross Border Shop",
        help="Whether this Shopee shop is a Cross-Border (CB) shop.",
    )
    is_cnsc = fields.Boolean(
        "CNSC",
        help="Whether this shop is a China Seller Center (CNSC) shop.",
    )
    is_sip = fields.Boolean(
        "SIP",
        help="Whether this shop belongs to Shopee International Platform (SIP).",
    )
    auth_time = fields.Datetime(
        "Auth Time",
        help="Timestamp when this shop was authorized with Shopee.",
    )
    expire_time = fields.Datetime(
        "Expire Time",
        help="Expiration timestamp of the current Shopee Access Token.",
    )
    last_call = fields.Datetime("Last API Call")
    expire_date = fields.Datetime("Expire Date")
    date_from_old = fields.Datetime("Date From Old Get Product")
    date_to_old = fields.Datetime("Date To Old Get Product")

    def _ensure_app(self):
        self.ensure_one()
        app = self.ecommerce_id or self.env["ecommerce.shop"].search(
            [("shop_type", "=", "shopee"), ("client_key", "!=", False)],
            order="id asc",
            limit=1,
        )
        if not app:
            raise UserError(_("Please configure a Shopee App Management record first."))
        return app

    def _sync_shop_info(self):
        """Fetch latest shop metadata from /api/v2/shop/get_shop_info."""
        for shop in self:
            app = shop._ensure_app()
            data = app._call_shopee_api(
                "GET",
                "/api/v2/shop/get_shop_info",
                shop=shop,
                activity="get_shop_info",
            )
            vals = {}
            if data.get("shop_name"):
                vals["shop_name"] = data["shop_name"]
                vals["origin_shop_name"] = data["shop_name"]
            if data.get("status") in ("NORMAL", "BANNED", "FROZEN"):
                vals["status"] = data["status"]
            if data.get("region"):
                vals["country"] = data["region"]
            if "is_cb" in data:
                vals["is_cb"] = bool(data.get("is_cb"))
            if "is_sip" in data:
                vals["is_sip"] = bool(data.get("is_sip"))
            if "is_cnsc" in data:
                vals["is_cnsc"] = bool(data.get("is_cnsc"))
            if data.get("auth_time"):
                vals["auth_time"] = datetime.fromtimestamp(int(data["auth_time"]), tz=timezone.utc).replace(tzinfo=None)
            if data.get("expire_time"):
                vals["expire_date"] = datetime.fromtimestamp(int(data["expire_time"]), tz=timezone.utc).replace(tzinfo=None)
            if vals:
                shop.sudo().write(vals)

    def action_refresh_token(self):
        """Refresh Shopee OAuth access & refresh token via /api/v2/auth/access_token/get."""
        for shop in self:
            app = shop._ensure_app()
            if not shop.refresh_token:
                raise UserError(_("Shop '%s' has no refresh token.") % shop.shop_name)
            if not shop.shop_id:
                raise UserError(_("Shop '%s' has no Shopee Shop ID.") % shop.shop_name)
            partner_id, _partner_key = app._get_partner_credentials()
            res = app._call_shopee_api(
                "POST",
                "/api/v2/auth/access_token/get",
                shop=shop,
                payload={
                    "shop_id": int(shop.shop_id),
                    "refresh_token": shop.refresh_token,
                    "partner_id": partner_id,
                },
                activity="refresh_token",
                require_shop_auth=False,
            )
            expire_in = int(res.get("expire_in") or 14400)
            now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
            vals = {"expire_time": now_dt + timedelta(seconds=expire_in)}
            if res.get("access_token"):
                vals["access_token"] = res["access_token"]
            if res.get("refresh_token"):
                vals["refresh_token"] = res["refresh_token"]
            if res.get("request_id"):
                vals["request_id"] = res["request_id"]
            shop.sudo().write(vals)
        return True

    def action_open_sync_wizard(self):
        """Open Đồng bộ Shopee modal prefilled with the current shop."""
        self.ensure_one()
        return {
            "name": _("Sync Shopee"),
            "type": "ir.actions.act_window",
            "res_model": "wizard.sync.ecommerce.shopee",
            "view_mode": "form",
            "view_id": self.env.ref("ngminhat_taycat_shopee.view_wizard_sync_ecommerce_shopee_form").id,
            "target": "new",
            "context": {
                "default_shop_id": self.ecommerce_id.id if self.ecommerce_id else False,
                "default_shopee_shop_ids": [(6, 0, [self.id])],
            },
        }

    @api.model
    def _is_inventory_sync_blocked(self):
        """Return True when Shopee Settings blocks pushing/notifying inventory updates."""
        val = self.env["ir.config_parameter"].sudo().get_param("biz_ecommerce_shopee.shopee_block_inventory_sync")
        return str(val).strip().lower() in ("1", "true", "yes")

    @api.model
    def cron_action_sync_all(self):
        """Scheduled hook for refreshing shop info, products, and Shopee orders since configured update time."""
        shops = self.search([("access_token", "!=", False)])
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        time_from_str = self.env["ir.config_parameter"].sudo().get_param("biz_ecommerce_shopee.time_get_order_from")
        dt_from = False
        if time_from_str:
            try:
                dt_from = fields.Datetime.from_string(time_from_str)
            except Exception:
                dt_from = False
        if not dt_from or dt_from >= now_dt:
            dt_from = now_dt - timedelta(days=2)

        for shop in shops:
            try:
                shop._sync_shop_info()
                wiz = self.env["wizard.sync.ecommerce.shopee"].create(
                    {
                        "name": f"Auto Sync All {shop.shop_name}",
                        "shop_id": shop.ecommerce_id.id if shop.ecommerce_id else False,
                        "shopee_shop_ids": [(6, 0, [shop.id])],
                        "check_order": True,
                        "check_product": True,
                        "order_time_range_field": "update_time",
                        "order_time_from": dt_from,
                        "order_time_to": now_dt,
                    }
                )
                wiz._sync_orders_for_shop(shop)
                wiz._sync_products_for_shop(shop)
            except Exception as exc:
                _logger.warning("Shopee cron_action_sync_all skipped/failed for %s: %s", shop.shop_name, exc)
        _logger.info("Shopee cron_action_sync_all executed for %s shop(s).", len(shops))
        return True

    @api.model
    def cron_get_daily_order_list(self):
        """Pull new and recently updated Shopee orders on a short schedule without scanning old history."""
        shops = self.search([("access_token", "!=", False)])
        if not shops:
            return True
        Params = self.env["ir.config_parameter"].sudo()
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        last_sync_str = Params.get_param("ngminhat_taycat_shopee.last_order_sync_at")
        dt_from = False
        if last_sync_str:
            try:
                dt_from = fields.Datetime.from_string(last_sync_str) - timedelta(minutes=15)
            except Exception:
                dt_from = False
        if not dt_from:
            time_from_str = Params.get_param("biz_ecommerce_shopee.time_get_order_from")
            if time_from_str:
                try:
                    dt_from = fields.Datetime.from_string(time_from_str)
                except Exception:
                    dt_from = False
        max_lookback = now_dt - timedelta(days=3)
        if not dt_from or dt_from >= now_dt:
            dt_from = now_dt - timedelta(hours=24)
        elif dt_from < max_lookback:
            dt_from = max_lookback

        all_ok = True
        for shop in shops:
            try:
                wiz = self.env["wizard.sync.ecommerce.shopee"].create(
                    {
                        "name": f"Daily Order Sync {shop.shop_name}",
                        "shop_id": shop.ecommerce_id.id if shop.ecommerce_id else False,
                        "shopee_shop_ids": [(6, 0, [shop.id])],
                        "check_order": True,
                        "order_time_range_field": "update_time",
                        "order_time_from": dt_from,
                        "order_time_to": now_dt,
                    }
                )
                wiz._sync_orders_for_shop(shop)
            except Exception as exc:
                all_ok = False
                _logger.warning("Shopee cron_get_daily_order_list failed for %s: %s", shop.shop_name, exc)
        if all_ok:
            Params.set_param("ngminhat_taycat_shopee.last_order_sync_at", fields.Datetime.to_string(now_dt))
        _logger.info("Shopee cron_get_daily_order_list executed for %s shop(s).", len(shops))
        return True

    @api.model
    def cron_action_sync_all_product(self):
        """Scheduled hook for pulling updated Shopee product data."""
        shops = self.search([("access_token", "!=", False)])
        for shop in shops:
            try:
                wiz = self.env["wizard.sync.ecommerce.shopee"].create(
                    {
                        "name": f"Auto Sync Products {shop.shop_name}",
                        "shop_id": shop.ecommerce_id.id if shop.ecommerce_id else False,
                        "shopee_shop_ids": [(6, 0, [shop.id])],
                        "check_product": True,
                    }
                )
                wiz._sync_products_for_shop(shop)
            except Exception as exc:
                _logger.warning("Shopee cron_action_sync_all_product skipped/failed for %s: %s", shop.shop_name, exc)
        _logger.info("Shopee cron_action_sync_all_product executed for %s shop(s).", len(shops))
        return True

    @api.model
    def _cron_resfresh_token_shopee(self):
        """Scheduled hook for refreshing Shopee OAuth tokens."""
        shops = self.search([("refresh_token", "!=", False), ("shop_id", "!=", False)])
        for shop in shops:
            try:
                shop.action_refresh_token()
            except Exception as exc:
                _logger.warning("Shopee _cron_resfresh_token_shopee failed for %s: %s", shop.shop_name, exc)
        _logger.info("Shopee _cron_resfresh_token_shopee executed for %s shop(s).", len(shops))
        return True
