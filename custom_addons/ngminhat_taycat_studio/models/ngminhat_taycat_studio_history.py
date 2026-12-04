from odoo import fields, models


class NgminhatTaycatStudioHistory(models.Model):
    _name = "ngminhat.taycat.studio.history"
    _description = "Tay Cat Studio View Edit History"
    _order = "id desc"

    view_id = fields.Many2one("ir.ui.view", required=True, ondelete="cascade", index=True)
    studio_view_id = fields.Many2one("ir.ui.view", required=True, ondelete="cascade")
    arch_db = fields.Text(required=True)
