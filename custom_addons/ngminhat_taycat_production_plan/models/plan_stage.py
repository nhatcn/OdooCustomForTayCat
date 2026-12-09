from odoo import api, fields, models


class NgminhatTaycatPlanStage(models.Model):
    """Map product categories to production plan stages and batch-calculation roles."""

    _name = "ngminhat.taycat.plan.stage"
    _description = "Cấu hình công đoạn kế hoạch SX"
    _order = "sequence, id"

    name = fields.Char(string="Tên công đoạn / nhóm", required=True)
    sequence = fields.Integer(string="Thứ tự", default=10)
    active = fields.Boolean(default=True)
    role = fields.Selection(
        [
            ("batch", "Cấp tính mẻ (Đòn)"),
            ("stage", "Công đoạn theo dõi sản lượng"),
            ("raw", "Nguyên vật liệu"),
            ("packaging", "Bao bì / Đóng gói"),
        ],
        string="Vai trò",
        required=True,
        default="stage",
    )
    category_ids = fields.Many2many(
        "product.category",
        "ngminhat_taycat_plan_stage_categ_rel",
        "stage_id",
        "category_id",
        string="Danh mục sản phẩm áp dụng",
    )
    auto_explode_children = fields.Boolean(
        string="Bung tiếp định mức cấp dưới",
        default=True,
        help="Bật nếu tiếp tục bung BOM con bên dưới (áp dụng cho Đòn, Sau cắt, Sá, Cô đặc). Tắt cho NVL / Bao bì.",
    )
    note = fields.Char(string="Ghi chú")

    @api.model
    def get_category_stage_map(self):
        """Return {category_id: stage_record} including descendant categories."""
        stages = self.search([("active", "=", True)], order="sequence, id")
        Category = self.env["product.category"]
        direct_map = {}
        for stage in stages:
            for categ in stage.category_ids:
                direct_map.setdefault(categ.id, stage)

        resolved_map = dict(direct_map)
        for stage in stages:
            if not stage.category_ids:
                continue
            descendants = Category.search([("id", "child_of", stage.category_ids.ids)])
            for categ in descendants:
                resolved_map.setdefault(categ.id, stage)
        return resolved_map

    @api.model
    def ensure_default_stages(self):
        """Seed or refresh default Tây Cát stage rules from existing product categories."""
        Category = self.env["product.category"]

        def find_cats(patterns):
            cats = Category
            for pat in patterns:
                cats |= Category.search(["|", ("complete_name", "ilike", pat), ("name", "ilike", pat)])
            return cats

        specs = [
            {
                "name": "Đòn (Tính theo mẻ)",
                "sequence": 10,
                "role": "batch",
                "auto_explode_children": True,
                "cats": find_cats(["BTP- đòn", "BTP - đòn"]),
                "note": "Định mức BOM cấp Đòn quy định khối lượng 1 mẻ.",
            },
            {
                "name": "Sau cắt / BTP",
                "sequence": 20,
                "role": "stage",
                "auto_explode_children": True,
                "cats": Category.search([
                    "|",
                    "|",
                    ("complete_name", "=", "All / BTP"),
                    ("complete_name", "ilike", "BTP/ Sau cắt"),
                    ("complete_name", "ilike", "BTP/ Oval"),
                ]),
                "note": "Theo dõi sản lượng công đoạn sau cán/cắt.",
            },
            {
                "name": "Sá",
                "sequence": 30,
                "role": "stage",
                "auto_explode_children": True,
                "cats": find_cats(["Thành phẩm/ Sá"]),
                "note": "Theo dõi sản lượng công đoạn Sá.",
            },
            {
                "name": "Cô đặc",
                "sequence": 40,
                "role": "stage",
                "auto_explode_children": True,
                "cats": find_cats(["BTP - Cô đặc"]),
                "note": "Theo dõi sản lượng công đoạn Cô đặc.",
            },
            {
                "name": "Sơ chế NVL (BTP - NVL)",
                "sequence": 50,
                "role": "stage",
                "auto_explode_children": True,
                "cats": find_cats(["BTP - NVL"]),
                "note": "Theo dõi sản lượng bán thành phẩm sơ chế.",
            },
            {
                "name": "Bao bì",
                "sequence": 60,
                "role": "packaging",
                "auto_explode_children": False,
                "cats": find_cats(["Bao Bì"]),
                "note": "Dừng bung BOM tại vật tư bao bì để trừ tồn.",
            },
            {
                "name": "Nguyên vật liệu",
                "sequence": 70,
                "role": "raw",
                "auto_explode_children": False,
                "cats": Category.search([
                    "&",
                    ("complete_name", "ilike", "NVL"),
                    "!",
                    ("complete_name", "ilike", "BTP - NVL"),
                ]),
                "note": "Nguyên liệu thô/phụ gia phục vụ trừ tồn tức thì.",
            },
        ]

        for spec in specs:
            existing = self.search([("name", "=", spec["name"])], limit=1)
            if existing:
                if not existing.category_ids and spec["cats"]:
                    existing.write({"category_ids": [(6, 0, spec["cats"].ids)]})
                continue
            self.create(
                {
                    "name": spec["name"],
                    "sequence": spec["sequence"],
                    "role": spec["role"],
                    "auto_explode_children": spec["auto_explode_children"],
                    "category_ids": [(6, 0, spec["cats"].ids)],
                    "note": spec["note"],
                }
            )
        return True
