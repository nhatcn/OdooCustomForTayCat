import re
import unicodedata

from odoo import api, fields, models

_WEIGHT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|gr|g)\b", re.IGNORECASE)


def _strip_accents(text):
    """Normalize Vietnamese text to lowercase ASCII for reliable matching."""
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.lower().split())


class NgminhatTaycatPlanBaseGroup(models.Model):
    """Level 3 master group (Nhóm nền / Mẻ xào), e.g., Chuối, Xoài, Khóm, Mãng cầu, Me."""

    _name = "ngminhat.taycat.plan.base.group"
    _description = "Nhóm nền sản xuất (Cấp 3)"
    _order = "sequence, id"

    sequence = fields.Integer(string="Thứ tự", default=10)
    name = fields.Char(string="Tên nhóm nền", required=True)
    code = fields.Char(string="Mã nhóm", required=True, index=True)
    kg_per_batch = fields.Float(
        string="KL TP/mẻ (kg)",
        digits=(12, 2),
        default=10.0,
        required=True,
        help="Khối lượng thành phẩm/sau cán trung bình cho 1 mẻ xào.",
    )
    minutes_per_batch = fields.Float(
        string="Phút/mẻ (định mức)",
        digits=(12, 1),
        default=60.0,
        required=True,
        help="Thời gian xào chuẩn mỗi mẻ (phút) dùng để tính giờ chảo.",
    )
    bom_id = fields.Many2one(
        "mrp.bom",
        string="Định mức BOM đại diện (tùy chọn)",
        help="Dùng làm fallback bung NVL khi vị cụ thể không có BOM BTP-đòn riêng.",
    )
    note = fields.Char(string="Nguồn / Ghi chú định mức")
    active = fields.Boolean(string="Hoạt động", default=True)
    flavor_ids = fields.One2many(
        "ngminhat.taycat.plan.flavor",
        "base_group_id",
        string="Danh sách vị (Cấp 2)",
    )

    _sql_constraints = [
        ("code_uniq", "unique(code)", "Mã nhóm nền phải là duy nhất."),
    ]


class NgminhatTaycatPlanFlavor(models.Model):
    """Level 2 flavor definition (Vị BTP cuộn) mapped to a Base Group."""

    _name = "ngminhat.taycat.plan.flavor"
    _description = "Vị bán thành phẩm (Cấp 2)"
    _order = "sequence, id"

    sequence = fields.Integer(string="Thứ tự", default=10)
    name = fields.Char(string="Tên vị (BTP)", required=True)
    code = fields.Char(string="Mã vị", required=True, index=True)
    base_group_id = fields.Many2one(
        "ngminhat.taycat.plan.base.group",
        string="Nhóm nền (Cấp 3)",
        required=True,
        ondelete="restrict",
        index=True,
    )
    is_in_mix8 = fields.Boolean(
        string="Thuộc MIX 8 vị",
        default=False,
        help="Đánh dấu nếu vị này tham gia chia phần từ các SKU MIX 8 VỊ (TCC8...).",
    )
    btp_don_product_id = fields.Many2one(
        "product.product",
        string="Sản phẩm BTP-đòn",
        help="BTP-đòn dùng để bung định mức nguyên vật liệu theo mẻ/kg.",
    )
    bom_id = fields.Many2one(
        "mrp.bom",
        string="BOM BTP-đòn",
        help="Định mức NVL chuẩn cho vị này (tự tìm theo BTP-đòn nếu bỏ trống).",
    )
    code_prefixes = fields.Char(
        string="Tiền tố mã SKU",
        help="Các tiền tố mã nội bộ (phân cách dấu phẩy), VD: CDP, CHD.",
    )
    keywords = fields.Char(
        string="Từ khóa tên SP",
        help="Các cụm từ nhận diện trong tên sản phẩm (không dấu, phân cách dấu phẩy).",
    )
    category_ids = fields.Many2many(
        "product.category",
        "ngminhat_taycat_plan_flavor_categ_rel",
        "flavor_id",
        "categ_id",
        string="Danh mục ưu tiên",
    )
    product_ids = fields.Many2many(
        "product.product",
        "ngminhat_taycat_plan_flavor_prod_rel",
        "flavor_id",
        "product_id",
        string="Sản phẩm chỉ định",
    )
    active = fields.Boolean(string="Hoạt động", default=True)

    _sql_constraints = [
        ("code_uniq", "unique(code)", "Mã vị BTP phải là duy nhất."),
    ]

    @api.model
    def ensure_default_master_data(self):
        """Seed standard Tây Cát Level 3 base groups and Level 2 flavors idempotently."""
        BaseGroup = self.env["ngminhat.taycat.plan.base.group"].sudo()
        Product = self.env["product.product"].sudo()
        Bom = self.env["mrp.bom"].sudo()

        base_defs = [
            {
                "sequence": 10,
                "code": "chuoi",
                "name": "Chuối",
                "kg_per_batch": 12.7,
                "minutes_per_batch": 60.0,
                "note": "Công thức Chuối ~12.5-12.9 kg TP/mẻ; định mức xào 60 phút",
            },
            {
                "sequence": 20,
                "code": "xoai",
                "name": "Xoài",
                "kg_per_batch": 10.8,
                "minutes_per_batch": 60.0,
                "note": "Thực tế sau cán ~10.8 kg/mẻ; định mức xào 60 phút",
            },
            {
                "sequence": 30,
                "code": "khom",
                "name": "Khóm",
                "kg_per_batch": 9.0,
                "minutes_per_batch": 85.0,
                "note": "Ước tính ~9.0 kg TP/mẻ; định mức xào 85 phút",
            },
            {
                "sequence": 40,
                "code": "mang_cau",
                "name": "Mãng cầu",
                "kg_per_batch": 10.0,
                "minutes_per_batch": 85.0,
                "note": "Ước tính ~10.0 kg TP/mẻ; định mức xào 85 phút",
            },
            {
                "sequence": 50,
                "code": "me",
                "name": "Me",
                "kg_per_batch": 14.5,
                "minutes_per_batch": 90.0,
                "note": "Thực tế me sau cán ~14.5 kg/mẻ; định mức xào 90 phút",
            },
        ]
        base_by_code = {}
        for item in base_defs:
            rec = BaseGroup.search([("code", "=", item["code"])], limit=1)
            if not rec:
                rec = BaseGroup.create(item)
            base_by_code[item["code"]] = rec

        flavor_defs = [
            ("chuoi_dau_phong", "Chuối đậu phộng", "chuoi", True, "CDP", "chuoi cuon dau phong, chuoi dau phong", "Chuối cuộn đậu phộng", 10),
            ("chuoi_hat_dieu", "Chuối hạt điều", "chuoi", True, "CHD", "chuoi cuon hat dieu, chuoi hat dieu", "Chuối cuộn hạt điều", 20),
            ("chuoi_hat_me", "Chuối hạt mè", "chuoi", True, "CHM", "chuoi cuon hat me, chuoi hat me", "Chuối cuộn hạt mè", 30),
            ("chuoi_sau_rieng", "Chuối sầu riêng", "chuoi", True, "CSR, 4B-4", "chuoi cuon sau rieng, chuoi phong sau rieng, chuoi sau rieng", "Chuối cuộn sầu riêng", 40),
            ("xoai", "Xoài", "xoai", True, "XOO, XOB", "xoai cuon, xoai khong so2", "Xoài cuộn đòn", 50),
            ("xoai_cam", "Xoài cam", "xoai", False, "XMC", "xoai cuon cam, xoai cam", "Xoài cuộn cam đòn", 60),
            ("xoai_chanh_day", "Xoài chanh dây", "xoai", False, "XCD", "xoai cuon chanh day, xoai chanh day", "Xoài cuộn chanh dây đòn", 70),
            ("xoai_muoi_ot", "Xoài muối ớt", "xoai", False, "XMO", "xoai cuon muoi ot, xoai muoi ot", "Xoài cuộn muối ớt đòn", 80),
            ("xoai_hoa_hong", "Xoài hoa hồng", "xoai", False, "XHH", "xoai hoa hong", "Xoài hoa hồng", 90),
            ("khom", "Khóm", "khom", True, "KHC", "khom cuon", "Khóm cuộn đòn", 100),
            ("khom_hat_dieu", "Khóm hạt điều", "khom", False, "KHD", "khom cuon hat dieu, khom hat dieu", "Khóm cuộn hạt điều đòn", 110),
            ("khom_gung", "Khóm gừng", "khom", False, "KHG", "khom cuon gung, khom gung", "Khóm cuộn gừng đòn", 120),
            ("mang_cau", "Mãng cầu", "mang_cau", True, "MCC", "mang cau cuon, mang cau", "Mãng cầu cuộn đòn", 130),
            ("me", "Me", "me", True, "MEP", "me cuon", "Me cuộn đòn", 140),
            ("me_hat_dieu", "Me hạt điều", "me", False, "MED, MCD", "me cuon hat dieu, me hat dieu", "Me cuộn hạt điều đòn", 150),
        ]

        # Preload active BTP-đòn products + BOMs for automatic linking
        btp_products = Product.search(
            [("active", "=", True), ("categ_id.complete_name", "ilike", "BTP- đòn")]
        )
        for code, name, base_code, is_mix8, prefixes, keywords, btp_hint, seq in flavor_defs:
            existing = self.sudo().search([("code", "=", code)], limit=1)
            if existing:
                continue
            btp_prod = False
            bom = False
            hint_norm = _strip_accents(btp_hint)
            for prod in btp_products:
                pname = _strip_accents(prod.name)
                if "phu pham" in pname or "vun banh" in pname:
                    continue
                if hint_norm in pname:
                    btp_prod = prod
                    break
            if btp_prod:
                bom = Bom.search(
                    [("product_tmpl_id", "=", btp_prod.product_tmpl_id.id), ("active", "=", True)],
                    order="sequence, id",
                    limit=1,
                )
            self.sudo().create(
                {
                    "sequence": seq,
                    "code": code,
                    "name": name,
                    "base_group_id": base_by_code[base_code].id,
                    "is_in_mix8": is_mix8,
                    "code_prefixes": prefixes,
                    "keywords": keywords,
                    "btp_don_product_id": btp_prod.id if btp_prod else False,
                    "bom_id": bom.id if bom else False,
                }
            )
        return True

    @api.model
    def resolve_unit_weight_kg(self, product, uom=None):
        """Resolve unit weight in kg prioritizing UoM packaging size, then product weight/name."""
        target_uom = uom or product.uom_id
        uom_name = (target_uom.name or "").strip() if target_uom else ""
        uom_norm = _strip_accents(uom_name)

        # 1) Exact kg / g UoMs
        if uom_norm in ("kg",):
            return 1.0
        if uom_norm in ("g", "gr"):
            return 0.001

        # 2) Packaging UoM names like "Hũ 80g", "Túi 1kg", "Hộp 120g", "Thanh 20g"
        if uom_name:
            matches = _WEIGHT_RE.findall(uom_name)
            if matches:
                num_str, unit = matches[-1]
                val = float(num_str.replace(",", "."))
                return val if unit.lower() == "kg" else round(val / 1000.0, 4)

        # 3) Standard Odoo kg category conversion if explicitly filled
        kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)
        if (
            target_uom
            and kg_uom
            and target_uom.category_id == kg_uom.category_id
            and uom_norm not in ("trai", "thung", "cai", "hop", "hu", "tui", "goi", "cuon", "chai", "binh")
        ):
            try:
                converted = target_uom._compute_quantity(1.0, kg_uom, raise_if_failure=False)
                if converted and converted > 0 and abs(converted - 1.0) > 1e-6:
                    return round(converted, 4)
            except Exception:
                pass

        # 4) Product master weight
        if product.weight and product.weight > 0:
            return round(product.weight, 4)

        # 5) Fallback: extract weight from product name/code (e.g. "[XCD1200A] ... 200G")
        full_name = f"{product.default_code or ''} {product.name or ''}"
        matches = _WEIGHT_RE.findall(full_name)
        if matches:
            num_str, unit = matches[-1]
            val = float(num_str.replace(",", "."))
            return val if unit.lower() == "kg" else round(val / 1000.0, 4)

        return 0.0

    @api.model
    def classify_product(self, product, uom=None, flavors=None):
        """Classify a product into prod_group, flavor, MIX 8 VỊ flag, Sá bulk flag, and unit_weight_kg."""
        if flavors is None:
            flavors = self.search([("active", "=", True)], order="sequence, id")

        target_uom = uom or product.uom_id
        uom_name = (target_uom.name or "").strip() if target_uom else ""
        uom_norm = _strip_accents(uom_name)
        code = (product.default_code or "").strip()
        code_upper = code.upper()
        name_norm = _strip_accents(product.name or "")
        categ_norm = _strip_accents(product.categ_id.complete_name or "")

        unit_weight_kg = self.resolve_unit_weight_kg(product, uom=target_uom)
        is_sa_bulk = uom_norm in ("kg", "tui 1kg", "tui 1 kg")

        # Detect MIX 8 VỊ
        is_mix8 = (
            code_upper.startswith("TCC8")
            or "8 vi" in name_norm
            or "mix 8" in name_norm
        )

        # Detect Flavor if not MIX 8 VỊ
        matched_flavor = False
        if not is_mix8:
            # 1) Explicit product override
            for fl in flavors:
                if product.id in fl.product_ids.ids:
                    matched_flavor = fl
                    break
            # 2) Explicit category override
            if not matched_flavor:
                for fl in flavors:
                    if product.categ_id.id in fl.category_ids.ids:
                        matched_flavor = fl
                        break
            # 3) SKU code prefix match (sorted longest prefix first)
            if not matched_flavor and code_upper:
                prefix_candidates = []
                for fl in flavors:
                    for raw_pref in (fl.code_prefixes or "").split(","):
                        pref = raw_pref.strip().upper()
                        if pref:
                            prefix_candidates.append((len(pref), pref, fl))
                prefix_candidates.sort(key=lambda x: x[0], reverse=True)
                for _, pref, fl in prefix_candidates:
                    if code_upper.startswith(pref):
                        matched_flavor = fl
                        break
            # 4) Keyword match in normalized product name (longest keyword first so specific flavors win)
            if not matched_flavor and "kep" not in name_norm and "tyty" not in name_norm and "ty ty" not in name_norm:
                kw_candidates = []
                for fl in flavors:
                    for raw_kw in (fl.keywords or "").split(","):
                        kw = _strip_accents(raw_kw)
                        if kw:
                            kw_candidates.append((len(kw), kw, fl))
                kw_candidates.sort(key=lambda x: x[0], reverse=True)
                for _, kw, fl in kw_candidates:
                    if kw in name_norm:
                        matched_flavor = fl
                        break

        # Determine prod_group ("Hàng cuộn", "Hàng kẹp", "Kẹo Ty Ty", "Thương mại/sẵn tồn")
        if (
            "keo" in name_norm
            or "ty ty" in name_norm
            or "tyty" in name_norm
            or "ty ty" in code_upper.lower()
            or code_upper.startswith(("KKH", "KMC", "TY"))
        ):
            prod_group = "tyty"
        elif (
            "kep" in name_norm
            or "gao lut" in name_norm
            or "banh phong" in name_norm
            or code_upper.startswith(("GLT", "CSK", "BPK"))
            or "gao lut" in categ_norm
            or "phong kep" in categ_norm
            or "cu sen" in categ_norm
        ):
            prod_group = "sandwich"
        elif is_mix8 or matched_flavor or "cuon" in name_norm or "chuoi phong" in name_norm:
            # Exclude dried mango trade products ("xoài sấy dẻo") if mistakenly caught
            if "say deo" in name_norm or "thuong mai" in categ_norm:
                prod_group = "trade"
                matched_flavor = False
            else:
                prod_group = "roll"
        else:
            prod_group = "trade"

        if prod_group != "roll":
            matched_flavor = False

        return {
            "prod_group": prod_group,
            "is_mix8": is_mix8,
            "flavor": matched_flavor,
            "base_group": matched_flavor.base_group_id if matched_flavor else False,
            "unit_weight_kg": unit_weight_kg,
            "is_sa_bulk": is_sa_bulk,
        }
