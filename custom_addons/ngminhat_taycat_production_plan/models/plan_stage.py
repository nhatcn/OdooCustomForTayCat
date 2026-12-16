from odoo import api, fields, models


class MrpBomBatchDisplay(models.Model):
    """Show batch weight `(X kg/mẻ)` on BOM dropdowns inside production plan views."""

    _inherit = "mrp.bom"

    def _get_batch_kg(self):
        self.ensure_one()
        qty = self.product_qty or 0.0
        uom = self.product_uom_id
        kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)
        if kg_uom and uom and uom.category_id == kg_uom.category_id:
            return uom._compute_quantity(qty, kg_uom, round=False)
        g_uom = self.env.ref("uom.product_uom_gram", raise_if_not_found=False)
        if g_uom and kg_uom and uom and uom.category_id == g_uom.category_id:
            return uom._compute_quantity(qty, kg_uom, round=False)
        return 0.0

    def _compute_display_name(self):
        super()._compute_display_name()
        if not self.env.context.get("ngminhat_show_batch_kg"):
            return
        for bom in self:
            kg = bom._get_batch_kg()
            if kg > 0:
                uom_str = f"{kg:g} kg/mẻ"
            elif bom.product_qty and bom.product_uom_id:
                uom_str = f"{bom.product_qty:g} {bom.product_uom_id.name}/mẻ"
            else:
                continue
            base = bom.display_name or bom.code or bom.product_tmpl_id.display_name or ""
            bom.display_name = f"{base} ({uom_str})"


class NgminhatTaycatPlanStage(models.Model):
    """Map product categories to production plan stages and batch-calculation roles."""

    _name = "ngminhat.taycat.plan.stage"
    _description = "Cấu hình công đoạn kế hoạch SX"
    _order = "sequence, id"

    name = fields.Char(string="Tên công đoạn / nhóm", required=True)
    code = fields.Selection(
        [
            ("raw", "1. Nguyên vật liệu (NVL)"),
            ("packaging", "1b. Bao bì / Nhãn"),
            ("nvl_btp", "2. NVL BTP (Sơ chế NVL)"),
            ("co_dac", "3. Cô đặc (Gộp nồi)"),
            ("don", "4. Đòn / Kẹp (Tính mẻ)"),
            ("sau_cat", "5. Sau cắt (Từ Đòn & Chuối cá biệt)"),
            ("oval_btp", "6a. Hộp Oval BTP (*B200)"),
            ("sa", "6b. Sá (Thành phẩm)"),
            ("finished_oval", "7a. Oval Thành phẩm (Dán nhãn)"),
            ("btp_other", "BTP chung (Tự dò theo BOM)"),
        ],
        string="Mã công đoạn chuẩn",
        index=True,
        help="Khóa định danh cố định để không bị lỗi khi người dùng đổi tên danh mục sản phẩm.",
    )
    sequence = fields.Integer(string="Thứ tự", default=10)
    active = fields.Boolean(default=True)
    role = fields.Selection(
        [
            ("co_dac", "Cô đặc (Gộp theo mẻ nồi)"),
            ("batch", "Đòn / Kẹp (Tính theo mẻ)"),
            ("stage", "Công đoạn theo dõi sản lượng"),
            ("oval_btp", "Hộp Oval BTP (*B200)"),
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
        """Seed or migrate default Tây Cát stage rules keyed by immutable stage code."""
        Category = self.env["product.category"]

        def find_cats(patterns):
            cats = Category
            for pat in patterns:
                cats |= Category.search(["|", ("complete_name", "ilike", pat), ("name", "ilike", pat)])
            return cats

        oval_btp_cats = find_cats(["BTP/ Oval", "BTP / Oval"])
        sau_cat_cats = find_cats(["BTP/ Sau cắt", "BTP / Sau cắt"])
        btp_generic_cats = Category.search([("complete_name", "=", "All / BTP")])
        oval_tp_cats = find_cats(["Thành phẩm/ Oval", "Thành phẩm / Oval"])

        specs = [
            {
                "code": "raw",
                "legacy_names": ["Nguyên vật liệu"],
                "name": "1. Nguyên vật liệu (NVL)",
                "sequence": 10,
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
            {
                "code": "packaging",
                "legacy_names": ["Bao bì"],
                "name": "1b. Bao bì / Nhãn",
                "sequence": 15,
                "role": "packaging",
                "auto_explode_children": False,
                "cats": find_cats(["Bao Bì"]),
                "note": "Dừng bung BOM tại vật tư bao bì/nhãn để trừ tồn kế hoạch.",
            },
            {
                "code": "nvl_btp",
                "legacy_names": ["Sơ chế NVL (BTP - NVL)"],
                "name": "2. NVL BTP (Sơ chế NVL)",
                "sequence": 20,
                "role": "stage",
                "auto_explode_children": True,
                "cats": find_cats(["BTP - NVL"]),
                "note": "Sơ chế nguyên vật liệu trước khi Cô đặc / Cán Đòn.",
            },
            {
                "code": "co_dac",
                "legacy_names": ["Cô đặc", "Cô đặc (Tầng 4)"],
                "name": "3. Cô đặc (Gộp nồi)",
                "sequence": 30,
                "role": "co_dac",
                "auto_explode_children": True,
                "cats": find_cats(["BTP - Cô đặc"]),
                "note": "Gộp nhu cầu theo từng vị Cô đặc, tối thiểu 1 mẻ nồi.",
            },
            {
                "code": "don",
                "legacy_names": ["Đòn (Tính theo mẻ)", "Đòn / Kẹp (Tầng 3)"],
                "name": "4. Đòn / Kẹp (Tính mẻ)",
                "sequence": 40,
                "role": "batch",
                "auto_explode_children": True,
                "cats": find_cats(["BTP- đòn", "BTP - đòn"]),
                "note": "Tính mẻ Đòn / Kẹp (tối thiểu 1 mẻ), không gộp chéo giữa các vị.",
            },
            {
                "code": "sau_cat",
                "legacy_names": ["Sau cắt / BTP", "Sau cắt / Cán-cắt (Tầng 2)"],
                "name": "5. Sau cắt",
                "sequence": 50,
                "role": "stage",
                "auto_explode_children": True,
                "cats": sau_cat_cats,
                "note": "Cắt từ Đòn (riêng Chuối cá biệt cán-cắt trong ngày không qua Đòn).",
            },
            {
                "code": "oval_btp",
                "legacy_names": ["Hộp Oval BTP *B200 (Tầng 1)"],
                "name": "6a. Hộp Oval BTP (*B200)",
                "sequence": 60,
                "role": "oval_btp",
                "auto_explode_children": True,
                "cats": oval_btp_cats,
                "note": "Đóng gói từ Sau cắt thành hộp Oval chưa dán nhãn (*B200).",
            },
            {
                "code": "sa",
                "legacy_names": ["Sá", "Sá (Tầng 1)"],
                "name": "6b. Sá (Thành phẩm)",
                "sequence": 65,
                "role": "stage",
                "auto_explode_children": True,
                "cats": find_cats(["Thành phẩm/ Sá", "Thành phẩm / Sá"]),
                "note": "Đóng từ Sau cắt thành Sá (có thể bán luôn hoặc đóng SP khác).",
            },
            {
                "code": "finished_oval",
                "legacy_names": ["Thành phẩm Oval dán nhãn (Tầng 1)"],
                "name": "7a. Oval Thành phẩm (Dán nhãn)",
                "sequence": 70,
                "role": "stage",
                "auto_explode_children": True,
                "cats": oval_tp_cats,
                "note": "Dán nhãn hộp Oval BTP (*B200) thành Oval Thành phẩm.",
            },
            {
                "code": "btp_other",
                "legacy_names": [],
                "name": "BTP chung (Tự dò theo BOM)",
                "sequence": 80,
                "role": "stage",
                "auto_explode_children": True,
                "cats": btp_generic_cats,
                "note": "Nhóm BTP chưa phân danh mục con: hệ thống tự dò cấp theo cấu trúc BOM.",
            },
        ]

        for spec in specs:
            existing = self.search([("code", "=", spec["code"])], limit=1)
            migrated_from_legacy = False
            if not existing and spec["legacy_names"]:
                existing = self.search(
                    [("name", "in", spec["legacy_names"]), ("code", "=", False)],
                    limit=1,
                )
                migrated_from_legacy = bool(existing)

            if existing:
                vals_to_write = {}
                if not existing.code:
                    vals_to_write["code"] = spec["code"]
                if migrated_from_legacy:
                    # Upgrade legacy stage ordering/naming once on first migration without clobbering user edits later
                    vals_to_write["name"] = spec["name"]
                    vals_to_write["sequence"] = spec["sequence"]
                    vals_to_write["role"] = spec["role"]
                    if spec["code"] == "sau_cat" and spec["cats"]:
                        vals_to_write["category_ids"] = [(6, 0, spec["cats"].ids)]
                if not existing.category_ids and spec["cats"]:
                    vals_to_write["category_ids"] = [(6, 0, spec["cats"].ids)]
                if vals_to_write:
                    existing.write(vals_to_write)
                continue

            self.create(
                {
                    "name": spec["name"],
                    "code": spec["code"],
                    "sequence": spec["sequence"],
                    "role": spec["role"],
                    "auto_explode_children": spec["auto_explode_children"],
                    "category_ids": [(6, 0, spec["cats"].ids)],
                    "note": spec["note"],
                }
            )
        return True
