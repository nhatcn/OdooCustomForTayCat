from odoo import models
from odoo.http import request

AUTH_PUBLIC_PATHS = ("/web/login", "/web/signup", "/web/reset_password")


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _get_taycat_system_lang(cls):
        if request.session.uid:
            user_lang = request.env["res.users"].sudo().browse(request.session.uid).lang
            if user_lang and request.env["res.lang"].sudo()._get_data(code=user_lang).code:
                return user_lang
        pub = request.env.ref("base.public_user", raise_if_not_found=False)
        comp = request.env["res.company"].sudo().search([], limit=1)
        lang = (
            request.env["ir.default"].sudo()._get("res.partner", "lang")
            or (pub.sudo().lang if pub else False)
            or (comp.partner_id.lang if comp else False)
        )
        if lang and request.env["res.lang"].sudo()._get_data(code=lang).code:
            return lang
        return False

    @classmethod
    def _match(cls, path):
        if path in AUTH_PUBLIC_PATHS and not request.httprequest.args.get("lang"):
            sys_lang = cls._get_taycat_system_lang()
            if sys_lang:
                request.update_context(lang=sys_lang)
        return super()._match(path)
