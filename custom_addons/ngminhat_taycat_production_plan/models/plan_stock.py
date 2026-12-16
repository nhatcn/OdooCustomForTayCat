from odoo import api, fields, models


class NgminhatTaycatPlanStock(models.Model):
    """Standalone inventory ledger for production planning outside Odoo stock.quant."""

    _name = "ngminhat.taycat.plan.stock"
    _description = "Tồn kho kế hoạch (Ngoài Odoo)"
    _order = "stock_role, product_id"
    _rec_name = "product_id"

    product_id = fields.Many2one(
        "product.product",
        string="Sản phẩm / Vật tư",
        required=True,
        ondelete="cascade",
        index=True,
    )
    categ_id = fields.Many2one(
        "product.category",
        related="product_id.categ_id",
        string="Danh mục",
        store=True,
        readonly=True,
    )
    uom_id = fields.Many2one(
        "uom.uom",
        related="product_id.uom_id",
        string="Đơn vị",
        readonly=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Công ty",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    stock_role = fields.Selection(
        [
            ("raw", "Nguyên vật liệu"),
            ("packaging", "Bao bì"),
            ("co_dac", "BTP Cô đặc"),
            ("batch", "BTP Đòn / Kẹp"),
            ("stage", "BTP Sau cắt / Sá"),
            ("oval_btp", "Hộp Oval BTP (*B200)"),
            ("finished", "Thành phẩm"),
        ],
        string="Nhóm tồn",
        required=True,
        default="raw",
        index=True,
    )
    qty_on_hand = fields.Float(
        string="Tồn hiện có (Ngoài Odoo)",
        digits="Product Unit of Measure",
        default=0.0,
    )
    last_move_date = fields.Datetime(string="Cập nhật gần nhất", readonly=True)
    note = fields.Char(string="Ghi chú")
    move_ids = fields.One2many(
        "ngminhat.taycat.plan.stock.move",
        "stock_id",
        string="Lịch sử biến động",
    )
    move_count = fields.Integer(string="Số giao dịch", compute="_compute_move_count")

    _sql_constraints = [
        (
            "product_company_uniq",
            "unique(product_id, company_id)",
            "Mỗi sản phẩm chỉ có 1 dòng tồn kế hoạch trong cùng công ty.",
        )
    ]

    def _compute_move_count(self):
        for rec in self:
            rec.move_count = len(rec.move_ids)

    @api.model
    def _infer_stock_role(self, product, stage_map=None):
        """Infer stock role from stage config ID map, without relying on renamed category names."""
        if stage_map is None:
            stage_map = self.env["ngminhat.taycat.plan.stage"].get_category_stage_map()
        stage = stage_map.get(product.categ_id.id)
        if stage:
            if stage.code == "finished_oval":
                return "finished"
            if stage.role in ("raw", "packaging", "co_dac", "batch", "stage", "oval_btp"):
                return stage.role
        categ_name = (product.categ_id.complete_name or "").lower()
        if "bao bì" in categ_name:
            return "packaging"
        if "nvl" in categ_name:
            return "raw"
        return "finished"

    @api.model
    def get_or_create_stock(self, product, company_id=None, stock_role=None, stage_map=None):
        """Find or create a standalone stock row for product and company."""
        company_id = company_id or self.env.company.id
        stock = self.search(
            [("product_id", "=", product.id), ("company_id", "=", company_id)],
            limit=1,
        )
        if stock:
            return stock
        role = stock_role or self._infer_stock_role(product, stage_map=stage_map)
        return self.with_context(skip_manual_adjust_log=True).create(
            {
                "product_id": product.id,
                "company_id": company_id,
                "stock_role": role,
                "qty_on_hand": 0.0,
            }
        )

    @api.model
    def apply_move(
        self,
        product,
        qty_delta,
        move_type,
        plan=None,
        plan_order=None,
        note="",
        company_id=None,
        stock_role=None,
        stage_map=None,
    ):
        """Apply a stock delta and record an immutable audit move."""
        company_id = company_id or (plan.company_id.id if plan else self.env.company.id)
        stock = self.get_or_create_stock(
            product,
            company_id=company_id,
            stock_role=stock_role,
            stage_map=stage_map,
        )
        new_qty = stock.qty_on_hand + qty_delta
        now = fields.Datetime.now()
        stock.with_context(skip_manual_adjust_log=True).write(
            {
                "qty_on_hand": new_qty,
                "last_move_date": now,
            }
        )
        return self.env["ngminhat.taycat.plan.stock.move"].create(
            {
                "stock_id": stock.id,
                "product_id": product.id,
                "company_id": company_id,
                "plan_id": plan.id if plan else False,
                "plan_order_id": plan_order.id if plan_order else False,
                "move_type": move_type,
                "qty_change": qty_delta,
                "qty_after": new_qty,
                "date": now,
                "note": note,
            }
        )

    def write(self, vals):
        if "qty_on_hand" in vals and not self.env.context.get("skip_manual_adjust_log"):
            now = fields.Datetime.now()
            Move = self.env["ngminhat.taycat.plan.stock.move"]
            old_map = {rec.id: rec.qty_on_hand for rec in self}
            vals = dict(vals, last_move_date=now)
            res = super().write(vals)
            for rec in self:
                delta = rec.qty_on_hand - old_map.get(rec.id, 0.0)
                if abs(delta) > 1e-6:
                    Move.create(
                        {
                            "stock_id": rec.id,
                            "product_id": rec.product_id.id,
                            "company_id": rec.company_id.id,
                            "move_type": "in" if delta > 0 else "adjust",
                            "qty_change": delta,
                            "qty_after": rec.qty_on_hand,
                            "date": now,
                            "note": "Điều chỉnh tồn thủ công",
                        }
                    )
            return res
        return super().write(vals)

    def action_view_moves(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": f"Lịch sử tồn: {self.product_id.display_name}",
            "res_model": "ngminhat.taycat.plan.stock.move",
            "view_mode": "list,form",
            "domain": [("stock_id", "=", self.id)],
            "context": {"default_stock_id": self.id},
        }


class NgminhatTaycatPlanStockMove(models.Model):
    """Audit ledger of all standalone inventory movements outside Odoo stock."""

    _name = "ngminhat.taycat.plan.stock.move"
    _description = "Nhật ký xuất/nhập tồn kế hoạch"
    _order = "date desc, id desc"

    stock_id = fields.Many2one(
        "ngminhat.taycat.plan.stock",
        string="Dòng tồn kho",
        required=True,
        ondelete="cascade",
        index=True,
    )
    product_id = fields.Many2one(
        "product.product",
        string="Sản phẩm / Vật tư",
        required=True,
        index=True,
    )
    uom_id = fields.Many2one(
        "uom.uom",
        related="product_id.uom_id",
        string="Đơn vị",
        readonly=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Công ty",
        required=True,
        default=lambda self: self.env.company,
    )
    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Phiếu kế hoạch",
        ondelete="set null",
        index=True,
    )
    plan_order_id = fields.Many2one(
        "ngminhat.taycat.plan.order",
        string="Đơn trong kế hoạch",
        ondelete="set null",
        index=True,
    )
    move_type = fields.Selection(
        [
            ("in", "Nhập tồn"),
            ("adjust", "Điều chỉnh tồn"),
            ("consume", "Trừ NVL theo kế hoạch"),
            ("produce", "Nhập sản lượng SX"),
            ("deliver", "Trừ thành phẩm (Đơn đã giao)"),
            ("revert", "Hoàn tác"),
        ],
        string="Loại biến động",
        required=True,
        index=True,
    )
    qty_change = fields.Float(string="Thay đổi (+/-)", digits="Product Unit of Measure")
    qty_after = fields.Float(string="Tồn sau GD", digits="Product Unit of Measure")
    date = fields.Datetime(string="Thời gian", default=fields.Datetime.now, required=True)
    user_id = fields.Many2one("res.users", string="Người thực hiện", default=lambda self: self.env.user)
    note = fields.Char(string="Ghi chú")
