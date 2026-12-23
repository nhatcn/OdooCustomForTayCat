# -*- coding: utf-8 -*-
import logging

from werkzeug.utils import redirect

from odoo import http, _
from odoo.exceptions import AccessError
from odoo.http import request

_logger = logging.getLogger(__name__)


class TaycatCloudBackupOAuthController(http.Controller):
    def _handle_callback(self, provider, **kwargs):
        if not request.env.user.has_group("base.group_system"):
            raise AccessError(_("Chỉ quản trị hệ thống mới có quyền kết nối Sao lưu Đám mây."))

        err = kwargs.get("error") or kwargs.get("error_description")
        state = kwargs.get("state") or ""
        code = kwargs.get("code") or ""

        cfg = request.env["ngminhat.taycat.backup.config"].sudo()._verify_oauth_state(state, provider)
        if not cfg:
            return request.make_response(
                "<h3>Phiên xác thực OAuth không hợp lệ hoặc đã hết hạn. Vui lòng quay lại Odoo thử lại.</h3>",
                headers=[("Content-Type", "text/html; charset=utf-8")],
                status=400,
            )

        if err:
            cfg.write({"state": "error", "last_error": str(err)})
            return redirect(f"/web#id={cfg.id}&model=ngminhat.taycat.backup.config&view_type=form")

        if not code:
            cfg.write({"state": "error", "last_error": "Missing authorization code"})
            return redirect(f"/web#id={cfg.id}&model=ngminhat.taycat.backup.config&view_type=form")

        try:
            cfg._exchange_oauth_code(code)
        except Exception as exc:
            _logger.exception("OAuth exchange failed for %s config %s", provider, cfg.id)
            cfg.write({"state": "error", "last_error": str(exc)})

        return redirect(f"/web#id={cfg.id}&model=ngminhat.taycat.backup.config&view_type=form")

    @http.route("/ngminhat_taycat_backup/oauth/google/callback", type="http", auth="user", website=False)
    def google_callback(self, **kwargs):
        return self._handle_callback("google_drive", **kwargs)

    @http.route("/ngminhat_taycat_backup/oauth/onedrive/callback", type="http", auth="user", website=False)
    def onedrive_callback(self, **kwargs):
        return self._handle_callback("onedrive", **kwargs)
