from odoo import http
from odoo.http import request


class NgminhatTaycatPackingController(http.Controller):
    """Redirect /dong-hang shortcut directly into the native Odoo 18 Packing Client Action."""

    @http.route("/dong-hang", type="http", auth="user", website=False)
    def packing_home(self, **kwargs):
        if not (
            request.env.user.has_group("base.group_system")
            or request.env.user.has_group("ngminhat_taycat_packing.group_packing_user")
        ):
            return request.redirect("/odoo")
        act = request.env.ref(
            "ngminhat_taycat_packing.action_ngminhat_taycat_packing_board",
            raise_if_not_found=False,
        )
        if act:
            return request.redirect(f"/odoo/action-{act.id}")
        return request.redirect("/odoo")
