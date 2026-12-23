import collections
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import float_compare, float_round


class MrpProductionUnbuildDisplay(models.Model):
    _inherit = "mrp.production"

    ngminhat_taycat_unbuild_qty = fields.Float(
        string="SL tháo gỡ",
        digits="Product Unit of Measure",
        compute="_compute_ngminhat_taycat_unbuild_metrics",
        store=True,
        help="Tổng số lượng đã tháo gỡ (trạng thái Hoàn tất) gắn với lệnh sản xuất này.",
    )
    ngminhat_taycat_has_unbuild = fields.Boolean(
        string="Đã tháo gỡ",
        compute="_compute_ngminhat_taycat_unbuild_metrics",
        store=True,
    )
    ngminhat_taycat_net_qty = fields.Float(
        string="SL thực tế",
        digits="Product Unit of Measure",
        compute="_compute_ngminhat_taycat_unbuild_metrics",
        store=True,
        help="Số lượng đã sản xuất thực tế sau khi trừ phần đã tháo gỡ. Lệnh chưa hoàn tất tính là 0.",
    )

    @api.depends(
        "state",
        "product_id",
        "product_uom_id",
        "move_finished_ids.state",
        "move_finished_ids.quantity",
        "move_finished_ids.picked",
        "move_finished_ids.product_id",
        "move_finished_ids.product_uom",
        "unbuild_ids.state",
        "unbuild_ids.product_qty",
        "unbuild_ids.product_uom_id",
    )
    def _compute_ngminhat_taycat_unbuild_metrics(self):
        for production in self:
            uom = production.product_uom_id or production.product_id.uom_id
            rounding = uom.rounding if uom else 0.001

            unbuild_qty = 0.0
            for ub in production.unbuild_ids:
                if ub.state != "done":
                    continue
                qty = ub.product_qty
                if ub.product_uom_id and uom and ub.product_uom_id != uom:
                    qty = ub.product_uom_id._compute_quantity(qty, uom)
                unbuild_qty += qty
            unbuild_qty = float_round(unbuild_qty, precision_rounding=rounding)

            has_unbuild = float_compare(unbuild_qty, 0.0, precision_rounding=rounding) > 0

            produced_qty = 0.0
            if production.state == "done":
                done_moves = production.move_finished_ids.filtered(
                    lambda m: m.state != "cancel" and m.picked and m.product_id == production.product_id
                )
                for move in done_moves:
                    mqty = move.quantity
                    if move.product_uom and uom and move.product_uom != uom:
                        mqty = move.product_uom._compute_quantity(mqty, uom)
                    produced_qty += mqty

            net_qty = max(0.0, produced_qty - unbuild_qty) if production.state == "done" else 0.0
            net_qty = float_round(net_qty, precision_rounding=rounding)

            production.ngminhat_taycat_unbuild_qty = unbuild_qty
            production.ngminhat_taycat_has_unbuild = has_unbuild
            production.ngminhat_taycat_net_qty = net_qty


class ProductProductUnbuildQty(models.Model):
    _inherit = "product.product"

    def _compute_mrp_product_qty(self):
        super()._compute_mrp_product_qty()
        if not self.ids:
            return
        date_from = fields.Datetime.to_string(fields.datetime.now() - timedelta(days=365))
        ub_domain = [
            ("state", "=", "done"),
            ("product_id", "in", self.ids),
            ("mo_id", "!=", False),
            ("mo_id.state", "=", "done"),
            ("mo_id.date_start", ">", date_from),
        ]
        read_group_res = self.env["mrp.unbuild"]._read_group(
            ub_domain,
            ["product_id", "product_uom_id"],
            ["product_qty:sum"],
        )
        unbuilt_map = collections.defaultdict(float)
        for product, uom, qty in read_group_res:
            if uom and uom != product.uom_id:
                qty = uom._compute_quantity(qty, product.uom_id)
            unbuilt_map[product.id] += qty
        for product in self:
            if not product.id or not unbuilt_map.get(product.id):
                continue
            net = max(0.0, product.mrp_product_qty - unbuilt_map[product.id])
            product.mrp_product_qty = float_round(net, precision_rounding=product.uom_id.rounding)
