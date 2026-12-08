import json
import logging

from werkzeug.utils import redirect

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class NgminhatTaycatShopeeController(http.Controller):
    @http.route(
        ["/ngminhat_taycat_shopee/oauth/callback", "/shopee/redirect"],
        type="http",
        auth="user",
        website=False,
    )
    def shopee_oauth_callback(self, code=None, shop_id=None, main_account_id=None, **kwargs):
        """Handle Shopee Open Platform v2 OAuth callback and save shop tokens."""
        if not code:
            return request.make_response("Missing Shopee authorization code.", status=400)

        ext_shop_id = int(shop_id) if shop_id and str(shop_id).isdigit() else False
        app = request.env["ecommerce.shop"].sudo().search(
            [("shop_type", "=", "shopee"), ("client_key", "!=", False)],
            order="id asc",
            limit=1,
        )
        if not app:
            app = request.env["ecommerce.shop"].sudo().search([], limit=1)
        if not app:
            return request.make_response("No Shopee App Management record found.", status=404)

        try:
            app._exchange_auth_code_and_sync_shop(
                code,
                ext_shop_id=ext_shop_id,
                main_account_id=main_account_id,
            )
        except Exception as exc:
            _logger.exception("Shopee OAuth callback failed: %s", exc)
            return request.make_response(f"Shopee Authorization failed: {exc}", status=500)

        return redirect("/odoo/action-ngminhat_taycat_shopee.action_shopee_shop")

    @http.route(
        "/ngminhat_taycat_shopee/webhook",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        website=False,
    )
    def shopee_webhook_receiver(self, **kwargs):
        """Receive Shopee Open Platform webhook POST events."""
        raw_body = request.httprequest.get_data(as_text=True) or "{}"
        try:
            payload = json.loads(raw_body)
        except Exception:
            payload = {"raw": raw_body}

        hook_code = str(payload.get("code") or "")
        ext_shop_id = payload.get("shop_id")
        request.env["ecommerce.webhook"].sudo().create(
            {
                "name": f"Shopee Webhook {hook_code or ext_shop_id or ''}".strip(),
                "ecommerce_type": "shopee",
                "state": "new",
                "data_input": json.dumps(payload, ensure_ascii=False),
                "message": "Received via webhook",
            }
        )
        return request.make_json_response({"code": 0, "message": "success"})
