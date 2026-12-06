from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import time
from urllib.parse import urlencode, urlparse

import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class TiktokService(models.Model):
    _name = "tiktok.service"
    _description = "Tiktok Service"

    name = fields.Char("Service Name", required=True)
    app_key = fields.Char("App Key", required=True)
    app_secret = fields.Char("App Secret", required=True)
    app_id = fields.Char("App ID", required=True)
    authorization_link = fields.Char(
        "Authorization Link",
        required=True,
        default="https://services.tiktokshop.com/open/authorize",
    )
    redirect_url = fields.Char("Redirect URL")
    url_get_access_token = fields.Char(
        "Token URL",
        required=True,
        default="https://auth.tiktok-shops.com",
    )
    api_url = fields.Char(
        "API URL",
        required=True,
        default="https://open-api.tiktokglobalshop.com",
    )
    webhook_url = fields.Char("Webhook URL")
    shop_cipher = fields.Char("Shop Cipher")
    version = fields.Char("API Version", default="202309")
    active = fields.Boolean("Active", default=True)
    shop_ids = fields.One2many("tiktok.shop", "service_id", string="Shops")
    shop_count = fields.Integer("Shop Count", compute="_compute_shop_count")

    @api.depends("shop_ids")
    def _compute_shop_count(self):
        for rec in self:
            rec.shop_count = len(rec.shop_ids)

    def _get_api_version(self):
        self.ensure_one()
        ver = (self.version or "202309").strip()
        return ver if ver else "202309"

    def _compute_sign(self, path, params, body_str=""):
        """Compute TikTok Shop Partner API v2 HMAC-SHA256 signature."""
        self.ensure_one()
        filtered = sorted(
            (str(k), str(v))
            for k, v in (params or {}).items()
            if k not in ("sign", "access_token") and v is not None
        )
        base = path + "".join(f"{k}{v}" for k, v in filtered) + (body_str or "")
        wrapped = f"{self.app_secret}{base}{self.app_secret}"
        return hmac.new(
            self.app_secret.encode("utf-8"),
            wrapped.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _call_tiktok_api(
        self,
        method,
        path,
        shop=None,
        params=None,
        payload=None,
        res_model=None,
        res_id=None,
        log_name=None,
        sign_request=True,
        base_url=None,
    ):
        """Send an HTTP request to TikTok Open API v2 and record it in tiktok.api.request."""
        self.ensure_one()
        host = (base_url or self.api_url or "https://open-api.tiktokglobalshop.com").rstrip("/")
        clean_path = "/" + path.lstrip("/")
        url = f"{host}{clean_path}"

        query = dict(params or {})
        if sign_request:
            query.setdefault("app_key", self.app_key)
            query.setdefault("timestamp", str(int(time.time())))
            if shop and shop.shop_cipher and "shop_cipher" not in query:
                query["shop_cipher"] = shop.shop_cipher
        body_str = json.dumps(payload, separators=(",", ":"), ensure_ascii=False) if payload is not None else ""
        if sign_request:
            query["sign"] = self._compute_sign(clean_path, query, body_str=body_str)

        headers = {"Content-Type": "application/json"}
        if shop and shop.access_token:
            headers["x-tts-access-token"] = shop.access_token

        log_vals = {
            "name": log_name or clean_path,
            "user_id": self.env.uid,
            "tiktok_shop_id": shop.id if shop else False,
            "url": url,
            "method": method.upper(),
            "res_model": res_model or (shop._name if shop else self._name),
            "res_id": str(res_id or (shop.id if shop else self.id)),
            "headers": json.dumps(headers, ensure_ascii=False),
            "params": json.dumps(query, ensure_ascii=False),
            "payload": body_str,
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
                data = {"code": -1, "message": resp_text}

            code = data.get("code") if isinstance(data, dict) else -1
            ok = resp.ok and code == 0
            log_vals["state"] = "success" if ok else "error"
            log_vals["message"] = (data.get("message") if isinstance(data, dict) else resp.reason) or ""
            log_vals["response"] = resp_text[:50000]
            self.env["tiktok.api.request"].sudo().create(log_vals)

            if not ok:
                raise UserError(_("TikTok API error (%s): %s") % (code, log_vals["message"] or resp_text[:300]))
            return data
        except UserError:
            raise
        except Exception as exc:
            log_vals["state"] = "error"
            log_vals["message"] = str(exc)[:250]
            log_vals["response"] = str(exc)
            self.env["tiktok.api.request"].sudo().create(log_vals)
            raise UserError(_("TikTok connection failed: %s") % exc)

    def action_view_shops(self):
        self.ensure_one()
        return {
            "name": _("Shop"),
            "type": "ir.actions.act_window",
            "res_model": "tiktok.shop",
            "view_mode": "list,form",
            "domain": [("service_id", "=", self.id)],
            "context": {"default_service_id": self.id},
        }

    def action_authorize(self):
        """Open TikTok Shop OAuth authorization page."""
        self.ensure_one()
        base_auth = (self.authorization_link or "https://services.tiktokshop.com/open/authorize").rstrip("/")
        web_base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        redirect_uri = self.redirect_url or (f"{web_base}/ngminhat_taycat_tiktok/oauth/callback" if web_base else "")
        query = {"app_key": self.app_key, "state": str(self.id)}
        if redirect_uri:
            query["redirect_uri"] = redirect_uri
        return {
            "type": "ir.actions.act_url",
            "url": f"{base_auth}?{urlencode(query)}",
            "target": "new",
        }

    def _exchange_auth_code_and_sync_shops(self, auth_code):
        """Exchange TikTok OAuth auth_code for access/refresh tokens and sync shops."""
        self.ensure_one()
        auth_base = (self.url_get_access_token or "https://auth.tiktok-shops.com").rstrip("/")
        token_data = self._call_tiktok_api(
            "GET",
            "/api/v2/token/get",
            params={
                "app_key": self.app_key,
                "app_secret": self.app_secret,
                "auth_code": auth_code,
                "grant_type": "authorized_code",
            },
            sign_request=False,
            base_url=auth_base,
            log_name="TikTok Get Access Token",
        )
        tinfo = token_data.get("data") or {}
        access_token = tinfo.get("access_token")
        refresh_token = tinfo.get("refresh_token")
        open_id = tinfo.get("open_id")
        seller_name = tinfo.get("seller_name")
        seller_base_region = tinfo.get("seller_base_region")
        user_type = tinfo.get("user_type") or 0

        now_utc = datetime.now(timezone.utc)
        acc_exp = self._ts_to_dt(tinfo.get("access_token_expire_in"), default_dt=now_utc + timedelta(days=7))
        ref_exp = self._ts_to_dt(tinfo.get("refresh_token_expire_in"), default_dt=now_utc + timedelta(days=365))

        # Fetch authorized shops using temporary header
        ver = self._get_api_version()
        tmp_path = f"/authorization/{ver}/shops"
        query = {"app_key": self.app_key, "timestamp": str(int(time.time()))}
        query["sign"] = self._compute_sign(tmp_path, query)
        resp = requests.get(
            f"{(self.api_url or 'https://open-api.tiktokglobalshop.com').rstrip('/')}{tmp_path}",
            params=query,
            headers={"Content-Type": "application/json", "x-tts-access-token": access_token},
            timeout=30,
        )
        shops_json = resp.json() if resp.ok else {}
        shops = (shops_json.get("data") or {}).get("shops") or []

        Shop = self.env["tiktok.shop"].sudo()
        synced = Shop
        for item in shops:
            ext_id = str(item.get("id") or "")
            vals = {
                "name": item.get("name") or seller_name or ext_id,
                "tiktok_shop_id": ext_id,
                "region": item.get("region") or seller_base_region,
                "shop_cipher": item.get("cipher") or "",
                "service_id": self.id,
                "access_token": access_token,
                "refresh_token": refresh_token,
                "access_token_expire_in": acc_exp,
                "refresh_token_expire_in": ref_exp,
                "open_id": open_id,
                "seller_name": seller_name,
                "seller_base_region": seller_base_region,
                "user_type": user_type,
                "state": "connect",
                "is_active": True,
                "active": True,
            }
            existing = Shop.search([("tiktok_shop_id", "=", ext_id)], limit=1)
            if existing:
                existing.write(vals)
                synced |= existing
            else:
                synced |= Shop.create(vals)
        return synced

    @staticmethod
    def _ts_to_dt(ts_value, default_dt=None):
        if ts_value:
            try:
                return datetime.fromtimestamp(int(ts_value), tz=timezone.utc).replace(tzinfo=None)
            except Exception:
                pass
        if default_dt:
            return default_dt.replace(tzinfo=None)
        return False


class TiktokShop(models.Model):
    _name = "tiktok.shop"
    _description = "Tiktok Shop"

    name = fields.Char("Name", required=True)
    tiktok_shop_id = fields.Char("Shop ID")
    region = fields.Char("Region")
    open_id = fields.Char("Open ID")
    seller_name = fields.Char("Seller Name")
    seller_base_region = fields.Char("Seller Base Region")
    state = fields.Selection(
        [
            ("new", "New"),
            ("error", "Error"),
            ("connect", "Connected"),
        ],
        string="State",
        default="new",
    )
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
    warehouse_ids = fields.One2many("tiktok.stock.warehouse", "tiktok_shop_id", string="TikTok Warehouses")
    team_id = fields.Many2one("crm.team", string="Sales Team")
    company_id = fields.Many2one("res.company", string="Company", default=lambda self: self.env.company)

    def _ensure_service(self):
        self.ensure_one()
        service = self.service_id or self.env["tiktok.service"].search([("active", "=", True)], limit=1)
        if not service:
            raise UserError(_("Please configure a TikTok Service before connecting."))
        return service

    def action_refresh_token(self):
        """Refresh TikTok Shop OAuth access & refresh tokens via Auth v2."""
        for shop in self:
            service = shop._ensure_service()
            if not shop.refresh_token:
                raise UserError(_("Shop '%s' has no refresh token.") % shop.name)
            auth_base = (service.url_get_access_token or "https://auth.tiktok-shops.com").rstrip("/")
            try:
                res = service._call_tiktok_api(
                    "GET",
                    "/api/v2/token/refresh",
                    shop=shop,
                    params={
                        "app_key": service.app_key,
                        "app_secret": service.app_secret,
                        "refresh_token": shop.refresh_token,
                        "grant_type": "refresh_token",
                    },
                    sign_request=False,
                    base_url=auth_base,
                    log_name="TikTok Refresh Token",
                )
                tdata = res.get("data") or {}
                vals = {"state": "connect"}
                if tdata.get("access_token"):
                    vals["access_token"] = tdata["access_token"]
                if tdata.get("refresh_token"):
                    vals["refresh_token"] = tdata["refresh_token"]
                if tdata.get("access_token_expire_in"):
                    vals["access_token_expire_in"] = service._ts_to_dt(tdata["access_token_expire_in"])
                if tdata.get("refresh_token_expire_in"):
                    vals["refresh_token_expire_in"] = service._ts_to_dt(tdata["refresh_token_expire_in"])
                if tdata.get("open_id"):
                    vals["open_id"] = tdata["open_id"]
                if tdata.get("seller_name"):
                    vals["seller_name"] = tdata["seller_name"]
                if tdata.get("seller_base_region"):
                    vals["seller_base_region"] = tdata["seller_base_region"]
                shop.write(vals)
            except Exception as exc:
                shop.write({"state": "error"})
                raise exc

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("TikTok Shop"),
                "message": _("Refreshed token successfully."),
                "type": "success",
                "sticky": False,
            },
        }

    def action_open_operation_wizard(self):
        """Open TikTok Operation modal prefilled with this shop."""
        self.ensure_one()
        return {
            "name": _("TikTok Operation"),
            "type": "ir.actions.act_window",
            "res_model": "tiktok.import.export.operation",
            "view_mode": "form",
            "view_id": self.env.ref("ngminhat_taycat_tiktok.view_tiktok_operation_form").id,
            "target": "new",
            "context": {"default_tiktok_shop_id": self.id},
        }

    def action_disconnect(self):
        self.write({"state": "new", "is_active": False})

    def action_connect_state(self):
        self.write({"state": "connect", "is_active": True})

    @api.model
    def cron_token_refesh(self):
        """Scheduled hook for refreshing TikTok Shop OAuth tokens."""
        shops = self.search([("active", "=", True), ("is_active", "=", True), ("refresh_token", "!=", False)])
        for shop in shops:
            try:
                shop.action_refresh_token()
            except Exception as exc:
                _logger.warning("TikTok cron_token_refesh failed for shop %s: %s", shop.name, exc)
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
    tiktok_id = fields.Char("Tiktok ID", index=True)
    name = fields.Char("Name")
    warehouse_effect_status = fields.Char("Warehouse Effect Status")
    warehouse_status = fields.Char("Warehouse Status")
    warehouse_sub_type = fields.Char("Warehouse Sub Type")
    warehouse_type = fields.Char("Warehouse Type")
    warehouse_address = fields.Text("Warehouse Address")
    is_default = fields.Boolean("Is Default")
    warehouse_ids = fields.Many2many(
        "stock.warehouse",
        "stock_warehouse_tiktok_stock_warehouse_rel",
        "tiktok_stock_warehouse_id",
        "stock_warehouse_id",
        string="Warehouses",
    )
