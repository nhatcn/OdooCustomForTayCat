import json
import logging

from werkzeug.utils import redirect

from odoo import fields, http
from odoo.http import request

_logger = logging.getLogger(__name__)


class NgminhatTaycatTiktokController(http.Controller):
    @http.route("/ngminhat_taycat_tiktok/oauth/callback", type="http", auth="user", website=False)
    def tiktok_oauth_callback(self, code=None, state=None, **kwargs):
        """Handle OAuth authorization callback from TikTok Shop Partner Portal."""
        if not code:
            return request.make_response("Missing authorization code.", status=400)

        service = request.env["tiktok.service"].sudo().browse(int(state)) if state and str(state).isdigit() else False
        if not service or not service.exists():
            service = request.env["tiktok.service"].sudo().search([("active", "=", True)], limit=1)
        if not service:
            return request.make_response("No active TikTok Service found.", status=404)

        try:
            service._exchange_auth_code_and_sync_shops(code)
        except Exception as exc:
            _logger.exception("TikTok OAuth callback failed: %s", exc)
            return request.make_response(f"TikTok Authorization failed: {exc}", status=500)

        return redirect("/odoo/action-ngminhat_taycat_tiktok.action_tiktok_shop")

    @http.route(
        "/ngminhat_taycat_tiktok/webhook",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        website=False,
    )
    def tiktok_webhook_receiver(self, **kwargs):
        """Receive TikTok Shop webhook POST events and persist to tiktok.webhook."""
        raw_body = request.httprequest.get_data(as_text=True) or "{}"
        try:
            payload = json.loads(raw_body)
        except Exception:
            payload = {"raw": raw_body}

        webhook_type = str(payload.get("type") or "")
        ext_shop_id = str(payload.get("shop_id") or "")
        data_obj = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        ts_val = payload.get("timestamp")

        env = request.env
        shop = False
        if ext_shop_id:
            shop = env["tiktok.shop"].sudo().search([("tiktok_shop_id", "=", ext_shop_id)], limit=1)

        event_dt = fields.Datetime.now()
        if ts_val:
            try:
                from datetime import datetime, timezone

                event_dt = datetime.fromtimestamp(int(ts_val), tz=timezone.utc).replace(tzinfo=None)
            except Exception:
                pass

        env["tiktok.webhook"].sudo().create(
            {
                "tiktok_shop_id": shop.id if shop else False,
                "webhook_type": webhook_type,
                "state": "new",
                "data": json.dumps(data_obj, ensure_ascii=False),
                "timestamp": event_dt,
                "message": "Received via webhook",
            }
        )
        return request.make_json_response({"code": 0, "message": "success"})
