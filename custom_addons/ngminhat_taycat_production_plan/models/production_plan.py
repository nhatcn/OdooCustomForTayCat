import json
import math
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class NgminhatTaycatProductionPlan(models.Model):
    """Daily production plan combining 3-level batch planning, worker journal, delivery tracking, and BOM materials."""

    _name = "ngminhat.taycat.production.plan"
    _description = "Kế hoạch sản xuất theo mẻ & cấp độ"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "plan_date desc, id desc"

    name = fields.Char(
        string="Mã kế hoạch",
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _("Mới"),
        tracking=True,
    )
    plan_date = fields.Date(
        string="Ngày lập kế hoạch",
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    delivery_cutoff_date = fields.Date(
        string="Mốc ngày trừ đã giao",
        required=True,
        default=fields.Date.context_today,
        tracking=True,
        help="Đơn ở trạng thái 'Đã giao' có Ngày giao >= ngày mốc này sẽ được tính vào cột 'Đã giao từ ngày...' để trừ tồn nhật ký.",
    )
    company_id = fields.Many2one(
        "res.company",
        string="Công ty",
        required=True,
        default=lambda self: self.env.company,
    )
    user_id = fields.Many2one(
        "res.users",
        string="Người lập",
        default=lambda self: self.env.user,
        tracking=True,
    )
    state = fields.Selection(
        [
            ("draft", "Nháp"),
            ("confirmed", "Đã chốt & Trừ tồn"),
            ("in_progress", "Đang sản xuất"),
            ("done", "Hoàn thành"),
            ("cancel", "Hủy"),
        ],
        string="Trạng thái",
        default="draft",
        tracking=True,
    )
    note = fields.Text(string="Ghi chú kế hoạch")

    order_ids = fields.One2many(
        "ngminhat.taycat.plan.order",
        "plan_id",
        string="Theo dõi đơn hàng",
    )
    demand_line_ids = fields.One2many(
        "ngminhat.taycat.plan.demand",
        "plan_id",
        string="Cấp 1 — Thành phẩm",
    )
    flavor_line_ids = fields.One2many(
        "ngminhat.taycat.plan.flavor.line",
        "plan_id",
        string="Cấp 2 — BTP theo vị",
    )
    base_line_ids = fields.One2many(
        "ngminhat.taycat.plan.base.line",
        "plan_id",
        string="Cấp 3 — Nhóm nền / Mẻ xào",
    )
    journal_ids = fields.One2many(
        "ngminhat.taycat.plan.journal",
        "plan_id",
        string="Nhật ký SX",
    )
    material_line_ids = fields.One2many(
        "ngminhat.taycat.plan.material",
        "plan_id",
        string="1. NVL & Bao bì",
    )
    tier_line_ids = fields.One2many(
        "ngminhat.taycat.plan.tier.line",
        "plan_id",
        string="Theo dõi công đoạn theo luồng",
    )
    sau_cat_line_ids = fields.One2many(
        "ngminhat.taycat.plan.tier.line",
        "plan_id",
        string="Sau cắt (Từ Đòn)",
        domain=[("stage_tier", "=", "sau_cat")],
    )
    oval_btp_line_ids = fields.One2many(
        "ngminhat.taycat.plan.tier.line",
        "plan_id",
        string="Hộp Oval BTP (*B200)",
        domain=[("stage_tier", "=", "oval_btp")],
    )
    oval_tp_line_ids = fields.One2many(
        "ngminhat.taycat.plan.tier.line",
        "plan_id",
        string="Oval Thành phẩm (Dán nhãn)",
        domain=[("stage_tier", "=", "oval_tp")],
    )
    sa_line_ids = fields.One2many(
        "ngminhat.taycat.plan.tier.line",
        "plan_id",
        string="Sá (Bán luôn & Đóng SP khác)",
        domain=[("stage_tier", "=", "sa")],
    )
    tp_from_sa_line_ids = fields.One2many(
        "ngminhat.taycat.plan.tier.line",
        "plan_id",
        string="Thành phẩm khác (Từ Sá)",
        domain=[("stage_tier", "=", "tp_from_sa")],
    )
    nvl_btp_line_ids = fields.One2many(
        "ngminhat.taycat.plan.tier.line",
        "plan_id",
        string="NVL BTP (Sơ chế NVL)",
        domain=[("stage_tier", "=", "nvl_btp")],
    )
    batch_line_ids = fields.One2many(
        "ngminhat.taycat.plan.batch",
        "plan_id",
        string="Mẻ Đòn & Chuối cá biệt",
    )
    don_batch_line_ids = fields.One2many(
        "ngminhat.taycat.plan.batch",
        "plan_id",
        string="4. Mẻ Đòn / Kẹp",
        domain=[("flow_type", "=", "don")],
    )
    chuoi_batch_line_ids = fields.One2many(
        "ngminhat.taycat.plan.batch",
        "plan_id",
        string="5b. Chuối cá biệt (Không có Đòn — Cán & Cắt trong ngày)",
        domain=[("flow_type", "=", "can_cat_ngay")],
    )
    codac_line_ids = fields.One2many(
        "ngminhat.taycat.plan.codac.line",
        "plan_id",
        string="3. Cô đặc (Gộp nồi)",
    )
    worker_log_ids = fields.One2many(
        "ngminhat.taycat.plan.worker.log",
        "plan_id",
        string="Nhật ký Công nhân",
    )
    stage_line_ids = fields.One2many(
        "ngminhat.taycat.plan.stage.line",
        "plan_id",
        string="BTP công đoạn (Legacy)",
    )
    mrp_production_ids = fields.One2many(
        "mrp.production",
        "ngminhat_taycat_plan_id",
        string="Lệnh sản xuất (MO)",
    )

    order_count = fields.Integer(string="Tổng số đơn", compute="_compute_kpis")
    pending_order_count = fields.Integer(string="Chưa giao", compute="_compute_kpis")
    preparing_order_count = fields.Integer(string="Đang soạn", compute="_compute_kpis")
    delivered_order_count = fields.Integer(string="Đã giao", compute="_compute_kpis")
    total_remaining_kg = fields.Float(
        string="KL còn phải giao (kg)",
        digits=(12, 2),
        compute="_compute_kpis",
    )
    total_mix8_kg = fields.Float(
        string="Tổng KL MIX 8 VỊ (kg)",
        digits=(12, 2),
        compute="_compute_kpis",
    )
    total_batches_order = fields.Integer(
        string="Tổng mẻ Đòn",
        compute="_compute_kpis",
    )
    total_batches_remaining = fields.Integer(
        string="Mẻ Đòn còn lại",
        compute="_compute_kpis",
    )
    total_chuoi_batches = fields.Integer(
        string="Mẻ Chuối cá biệt",
        compute="_compute_kpis",
    )
    total_codac_batches = fields.Integer(
        string="Tổng mẻ Cô đặc",
        compute="_compute_kpis",
    )
    total_codac_batches_remaining = fields.Integer(
        string="Mẻ Cô đặc còn lại",
        compute="_compute_kpis",
    )
    total_pan_hours_remaining = fields.Float(
        string="Giờ chảo còn lại",
        digits=(12, 1),
        compute="_compute_kpis",
    )
    mo_count = fields.Integer(string="Số MO", compute="_compute_kpis")

    @api.depends(
        "order_ids.delivery_state",
        "demand_line_ids.kg_remaining",
        "demand_line_ids.is_mix8",
        "batch_line_ids.batches_planned",
        "batch_line_ids.batches_done",
        "codac_line_ids.batches_planned",
        "codac_line_ids.batches_done",
        "base_line_ids.batches_total_order",
        "base_line_ids.batches_remaining",
        "base_line_ids.pan_hours_remaining",
        "mrp_production_ids",
    )
    def _compute_kpis(self):
        for plan in self:
            orders = plan.order_ids
            plan.order_count = len(orders)
            plan.pending_order_count = len(orders.filtered(lambda o: o.delivery_state == "pending"))
            plan.preparing_order_count = len(orders.filtered(lambda o: o.delivery_state == "preparing"))
            plan.delivered_order_count = len(orders.filtered(lambda o: o.delivery_state == "delivered"))
            plan.total_remaining_kg = sum(plan.demand_line_ids.mapped("kg_remaining"))
            plan.total_mix8_kg = sum(
                plan.demand_line_ids.filtered(lambda d: d.is_mix8).mapped("kg_remaining")
            )
            don_lines = plan.batch_line_ids.filtered(lambda b: b.flow_type == "don")
            chuoi_lines = plan.batch_line_ids.filtered(lambda b: b.flow_type == "can_cat_ngay")
            don_planned = int(sum(don_lines.mapped("batches_planned")))
            don_done = sum(don_lines.mapped("batches_done"))
            codac_planned = int(sum(plan.codac_line_ids.mapped("batches_planned")))
            codac_done = sum(plan.codac_line_ids.mapped("batches_done"))
            if plan.batch_line_ids or plan.codac_line_ids:
                plan.total_batches_order = don_planned
                plan.total_batches_remaining = max(0, math.ceil(don_planned - don_done))
                plan.total_chuoi_batches = int(sum(chuoi_lines.mapped("batches_planned")))
            else:
                plan.total_batches_order = sum(plan.base_line_ids.mapped("batches_total_order"))
                plan.total_batches_remaining = sum(plan.base_line_ids.mapped("batches_remaining"))
                plan.total_chuoi_batches = 0
            plan.total_codac_batches = codac_planned
            plan.total_codac_batches_remaining = max(0, math.ceil(codac_planned - codac_done))
            plan.total_pan_hours_remaining = sum(plan.base_line_ids.mapped("pan_hours_remaining"))
            plan.mo_count = len(plan.mrp_production_ids)

    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env["ir.sequence"]
        for vals in vals_list:
            if not vals.get("name") or vals.get("name") == _("Mới"):
                vals["name"] = seq.next_by_code("ngminhat.taycat.production.plan") or _("KHSX")
            if vals.get("plan_date") and not vals.get("delivery_cutoff_date"):
                vals["delivery_cutoff_date"] = vals["plan_date"]
        return super().create(vals_list)

    def write(self, vals):
        res = super().write(vals)
        if "delivery_cutoff_date" in vals:
            for plan in self:
                if plan.order_ids:
                    plan._refresh_demands_from_orders()
                    plan._recompute_levels_2_and_3()
        return res

    def action_open_select_orders(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Chọn đơn hàng cho kế hoạch",
            "res_model": "ngminhat.taycat.plan.select.orders.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_plan_id": self.id,
                "default_date_from": self.plan_date,
                "default_date_to": self.plan_date,
            },
        }

    def _find_active_boms(self, product):
        """Return active BOMs for product (variant BOMs prioritized, sorted largest batch first)."""
        Bom = self.env["mrp.bom"].sudo()
        boms = Bom.search(
            [
                "|",
                ("product_id", "=", product.id),
                "&",
                ("product_id", "=", False),
                ("product_tmpl_id", "=", product.product_tmpl_id.id),
                ("active", "=", True),
            ]
        )
        return boms.sorted(
            key=lambda b: (
                1 if b.product_id.id == product.id else 0,
                b._get_batch_kg(),
                b.product_qty or 0.0,
                -(b.sequence or 0),
                -(b.id or 0),
            ),
            reverse=True,
        )

    def _find_best_bom(self, product):
        """Select 'chuẩn lớn' active BOM by default (largest batch weight/qty)."""
        boms = self._find_active_boms(product)
        return boms[:1]

    def _uom_to_kg(self, qty, uom):
        if not qty:
            return 0.0
        kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)
        if kg_uom and uom and uom.category_id == kg_uom.category_id:
            return uom._compute_quantity(qty, kg_uom, round=False)
        return 0.0

    def _qty_to_kg(self, product, qty, uom=None):
        uom = uom or product.uom_id
        kg = self._uom_to_kg(qty, uom)
        if kg > 0:
            return kg
        if qty and product.weight:
            base_qty = uom._compute_quantity(qty, product.uom_id, round=False) if uom and product.uom_id and uom.category_id == product.uom_id.category_id else qty
            return base_qty * product.weight
        return qty

    def _kg_to_uom(self, kg, target_uom, fallback_product=None):
        kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)
        if kg_uom and target_uom and target_uom.category_id == kg_uom.category_id:
            return kg_uom._compute_quantity(kg, target_uom, round=False)
        if fallback_product and fallback_product.weight:
            return kg / fallback_product.weight
        return kg

    @api.model
    def _is_chuoi_btp(self, product):
        """Return True only for Chuối direct-cut items (cá biệt: không qua Đòn)."""
        name_l = (product.name or "").lower()
        code_u = (product.default_code or "").upper()
        if "kẹp" in name_l or "kep" in name_l or "kẹo" in name_l or "keo" in name_l:
            return False
        return "chuối" in name_l or "chuoi" in name_l or code_u.startswith(("CDP", "CHD", "CHM", "CSR", "CKH"))

    def _classify_tier_role(self, product, stage_map, bom_cache, visited=None):
        """Classify a product into 5-tier factory roles resiliently (by stage code + BOM topology)."""
        if visited is None:
            visited = set()
        if product.id in visited:
            return "raw"
        stage = stage_map.get(product.categ_id.id)
        code = stage.code if stage else False
        bom = bom_cache.get(product.id)
        if bom is None:
            bom = self._find_best_bom(product)
            bom_cache[product.id] = bom

        if code == "packaging" or (stage and stage.role == "packaging"):
            return "packaging"
        if code == "raw" or (stage and stage.role == "raw"):
            return "raw"
        if code == "co_dac" or (stage and stage.role == "co_dac"):
            return "co_dac" if bom else "raw"
        if code == "don" or (stage and stage.role == "batch"):
            return "don" if bom else "raw"
        if code == "oval_btp" or (stage and stage.role == "oval_btp"):
            return "oval_btp"
        if code == "sa":
            return "sa"
        if code == "finished_oval":
            return "finished_oval"
        if code == "sau_cat":
            return "sau_cat" if bom else "raw"
        if code == "nvl_btp":
            return "nvl_btp" if bom else "raw"

        # Generic All / BTP ONLY: inspect BOM topology (do NOT run on unmapped Thành phẩm categories!)
        if code == "btp_other":
            name_l = (product.name or "").lower()
            if "sơ chế" in name_l or "so che" in name_l:
                return "nvl_btp" if bom else "raw"
            if bom:
                next_vis = visited | {product.id}
                direct_stage_codes = set()
                child_roles = set()
                for bline in bom.bom_line_ids:
                    if (bline.product_qty or 0.0) <= 0 or not bline.product_id:
                        continue
                    c_stage = stage_map.get(bline.product_id.categ_id.id)
                    if c_stage and c_stage.code:
                        direct_stage_codes.add(c_stage.code)
                    child_roles.add(self._classify_tier_role(bline.product_id, stage_map, bom_cache, next_vis))
                if "don" in direct_stage_codes:
                    return "sau_cat"
                if "sau_cat" in child_roles and (
                    (product.default_code or "").upper().endswith("B200")
                    or "packaging" in child_roles
                ):
                    return "oval_btp"
                # Generic BTP without BTP-đòn child: Chuối -> sau_cat (cá biệt); còn Kẹp/Kẹo/Bánh gừng -> Đòn/Kẹp
                return "sau_cat" if self._is_chuoi_btp(product) else "don"
            return "raw"
        if not stage and bom:
            for bline in bom.bom_line_ids:
                if (bline.product_qty or 0.0) > 0 and bline.product_id:
                    c_stage = stage_map.get(bline.product_id.categ_id.id)
                    if c_stage and c_stage.code == "oval_btp":
                        return "finished_oval"
        return "finished"

    def _direct_btp_inputs(self, product, qty_produced, uom=None, bom=None, include_roles=None, stage_map=None):
        """Return {component_product: qty_in_component_uom} for direct BOM children matching include_roles."""
        if not product or qty_produced <= 0:
            return {}
        bom = bom or self._find_best_bom(product)
        if not bom or not bom.product_qty:
            return {}
        if stage_map is None:
            stage_map = self.env["ngminhat.taycat.plan.stage"].get_category_stage_map()
        uom = uom or product.uom_id
        if uom and bom.product_uom_id and uom.category_id == bom.product_uom_id.category_id:
            target_in_bom = uom._compute_quantity(qty_produced, bom.product_uom_id, round=False)
        else:
            target_in_bom = qty_produced
        ratio = target_in_bom / bom.product_qty
        bom_cache = {product.id: bom}
        inputs = defaultdict(float)
        for line in bom.bom_line_ids:
            comp = line.product_id
            if not comp or comp.type == "service" or (line.product_qty or 0.0) <= 0:
                continue
            role = self._classify_tier_role(comp, stage_map, bom_cache)
            if include_roles and role not in include_roles:
                continue
            comp_qty = line.product_qty * ratio
            if line.product_uom_id and comp.uom_id and line.product_uom_id.category_id == comp.uom_id.category_id:
                comp_qty = line.product_uom_id._compute_quantity(comp_qty, comp.uom_id, round=False)
            inputs[comp] += comp_qty
        return dict(inputs)

    def _refresh_demands_from_orders(self):
        """Aggregate Level 1 (Cấp 1) demand lines directly from plan.order_ids."""
        self.ensure_one()
        Flavor = self.env["ngminhat.taycat.plan.flavor"]
        flavors = Flavor.search([("active", "=", True)], order="sequence, id")
        cutoff = self.delivery_cutoff_date or self.plan_date or fields.Date.context_today(self)

        # Preserve any manual unit_weight_kg override keyed by (product_id, uom_id)
        existing_overrides = {}
        for d in self.demand_line_ids:
            if d.manual_weight_override:
                existing_overrides[(d.product_id.id, d.uom_id.id)] = d.unit_weight_kg

        buckets = {}
        for porder in self.order_ids:
            so = porder.order_id
            state = porder.delivery_state
            is_open = porder.include_in_calc and state in ("pending", "preparing")
            is_delivered_since = (
                state == "delivered"
                and bool(porder.delivery_date)
                and porder.delivery_date >= cutoff
            )
            for line in so.order_line:
                if line.display_type or not line.product_id or line.product_id.type == "service":
                    continue
                qty = line.product_uom_qty or 0.0
                if qty <= 0:
                    continue
                uom = line.product_uom or line.product_id.uom_id
                key = (line.product_id.id, uom.id)
                if key not in buckets:
                    info = Flavor.classify_product(line.product_id, uom=uom, flavors=flavors)
                    unit_w = existing_overrides.get(key, info["unit_weight_kg"])
                    buckets[key] = {
                        "product": line.product_id,
                        "uom": uom,
                        "prod_group": info["prod_group"],
                        "is_mix8": info["is_mix8"],
                        "flavor": info["flavor"],
                        "base_group": info["base_group"],
                        "unit_weight_kg": unit_w,
                        "is_sa_bulk": info["is_sa_bulk"],
                        "manual_weight_override": key in existing_overrides,
                        "qty_ordered": 0.0,
                        "qty_remaining": 0.0,
                        "qty_delivered_since": 0.0,
                        "order_ids_set": set(),
                    }
                b = buckets[key]
                b["qty_ordered"] += qty
                b["order_ids_set"].add(porder.id)
                if is_open:
                    b["qty_remaining"] += qty
                elif is_delivered_since:
                    b["qty_delivered_since"] += qty

        group_order = {"roll": 1, "sandwich": 2, "tyty": 3, "trade": 4}
        sorted_items = sorted(
            buckets.values(),
            key=lambda x: (
                group_order.get(x["prod_group"], 9),
                x["product"].default_code or "",
                x["product"].name or "",
            ),
        )

        # Rebuild demand_line_ids cleanly
        self.demand_line_ids.unlink()
        vals_list = []
        for idx, item in enumerate(sorted_items, start=1):
            uw = item["unit_weight_kg"]
            vals_list.append(
                {
                    "plan_id": self.id,
                    "sequence": idx * 10,
                    "prod_group": item["prod_group"],
                    "product_id": item["product"].id,
                    "uom_id": item["uom"].id,
                    "flavor_id": item["flavor"].id if item["flavor"] else False,
                    "base_group_id": item["base_group"].id if item["base_group"] else False,
                    "is_mix8": item["is_mix8"],
                    "is_sa_bulk": item["is_sa_bulk"],
                    "unit_weight_kg": uw,
                    "manual_weight_override": item["manual_weight_override"],
                    "qty_ordered": item["qty_ordered"],
                    "kg_ordered": item["qty_ordered"] * uw,
                    "qty_remaining": item["qty_remaining"],
                    "kg_remaining": item["qty_remaining"] * uw,
                    "qty_delivered": item["qty_delivered_since"],
                    "kg_delivered_since": item["qty_delivered_since"] * uw,
                    "order_count": len(item["order_ids_set"]),
                }
            )
        if vals_list:
            self.env["ngminhat.taycat.plan.demand"].create(vals_list)

    def _recompute_levels_2_and_3(self):
        """Recompute Cap 2 (BTP theo vị), Cap 3 (Mẻ xào), and NVL BOM explosion."""
        self.ensure_one()
        Flavor = self.env["ngminhat.taycat.plan.flavor"]
        BaseGroup = self.env["ngminhat.taycat.plan.base.group"]
        FlavorLine = self.env["ngminhat.taycat.plan.flavor.line"]
        BaseLine = self.env["ngminhat.taycat.plan.base.line"]

        flavors = Flavor.search([("active", "=", True)], order="sequence, id")
        base_groups = BaseGroup.search([("active", "=", True)], order="sequence, id")

        # 1) Ensure Cap 3 base lines exist (preserving manual kg_per_batch / minutes_per_batch)
        existing_base = {b.base_group_id.id: b for b in self.base_line_ids}
        for bg in base_groups:
            if bg.id not in existing_base:
                rec = BaseLine.create(
                    {
                        "plan_id": self.id,
                        "sequence": bg.sequence,
                        "base_group_id": bg.id,
                        "kg_per_batch": bg.kg_per_batch,
                        "minutes_per_batch": bg.minutes_per_batch,
                        "note": bg.note,
                    }
                )
                existing_base[bg.id] = rec

        # Refresh journal computed kg if base kg_per_batch changed
        if self.journal_ids:
            self.journal_ids.with_context(skip_journal_recompute=True)._compute_qty_computed_kg()

        # 2) Ensure Cap 2 flavor lines exist
        existing_fl = {fl.flavor_id.id: fl for fl in self.flavor_line_ids}
        for fl in flavors:
            if fl.id not in existing_fl:
                rec = FlavorLine.create(
                    {
                        "plan_id": self.id,
                        "sequence": fl.sequence,
                        "flavor_id": fl.id,
                        "base_group_id": fl.base_group_id.id,
                        "is_in_mix8": fl.is_in_mix8,
                    }
                )
                existing_fl[fl.id] = rec

        # 3) Aggregate MIX 8 VỊ totals & direct demands from Cap 1
        mix8_remaining_kg = 0.0
        mix8_delivered_since_kg = 0.0
        direct_kg_by_flavor = defaultdict(float)
        sa_kg_by_flavor = defaultdict(float)
        deliv_kg_by_flavor = defaultdict(float)
        sa_deliv_kg_by_flavor = defaultdict(float)

        for d in self.demand_line_ids:
            if d.is_mix8:
                mix8_remaining_kg += d.kg_remaining
                mix8_delivered_since_kg += d.kg_delivered_since
            elif d.flavor_id:
                fid = d.flavor_id.id
                direct_kg_by_flavor[fid] += d.kg_remaining
                deliv_kg_by_flavor[fid] += d.kg_delivered_since
                if d.is_sa_bulk:
                    sa_kg_by_flavor[fid] += d.kg_remaining
                    sa_deliv_kg_by_flavor[fid] += d.kg_delivered_since

        mix8_flavors = [fl for fl in existing_fl.values() if fl.is_in_mix8]
        mix8_divisor = float(len(mix8_flavors)) if mix8_flavors else 8.0

        # 4) Aggregate Nhật ký SX (only deduct_domestic == 'yes')
        cooked_kg_by_flavor = defaultdict(float)
        machined_kg_by_flavor = defaultdict(float)
        cooked_batches_by_base = defaultdict(float)
        for j in self.journal_ids:
            if j.deduct_domestic != "yes":
                continue
            if j.stage_type == "xao_can":
                if j.flavor_id:
                    cooked_kg_by_flavor[j.flavor_id.id] += j.qty_computed_kg
                if j.base_group_id:
                    cooked_batches_by_base[j.base_group_id.id] += j.batches
            elif j.stage_type in ("chay_may", "dong_hu"):
                if j.flavor_id:
                    machined_kg_by_flavor[j.flavor_id.id] += j.qty_computed_kg

        # 5) Write Cap 2 flavor lines using exact Excel formulas
        base_totals = defaultdict(
            lambda: {
                "kg_total_needed": 0.0,
                "kg_journal_stock": 0.0,
                "kg_remaining_to_cook": 0.0,
            }
        )
        for fl_line in self.flavor_line_ids:
            fid = fl_line.flavor_id.id
            kg_direct = direct_kg_by_flavor[fid]
            kg_from_mix = (mix8_remaining_kg / mix8_divisor) if fl_line.is_in_mix8 else 0.0
            kg_total_needed = kg_direct + kg_from_mix
            kg_sa_needed = sa_kg_by_flavor[fid]
            kg_small_pack = max(0.0, kg_total_needed - kg_sa_needed)

            kg_cooked = cooked_kg_by_flavor[fid]
            kg_machined = machined_kg_by_flavor[fid]
            kg_deliv = deliv_kg_by_flavor[fid] + (
                (mix8_delivered_since_kg / mix8_divisor) if fl_line.is_in_mix8 else 0.0
            )
            kg_sa_deliv = sa_deliv_kg_by_flavor[fid]

            kg_journal_stock = max(0.0, kg_cooked + kg_machined - kg_deliv)
            kg_remaining_to_cook = max(0.0, kg_total_needed - kg_journal_stock)
            kg_sa_remaining = max(0.0, kg_sa_needed - max(0.0, kg_machined - kg_sa_deliv))

            fl_line.write(
                {
                    "base_group_id": fl_line.flavor_id.base_group_id.id,
                    "is_in_mix8": fl_line.flavor_id.is_in_mix8,
                    "kg_direct": kg_direct,
                    "kg_from_mix": kg_from_mix,
                    "kg_total_needed": kg_total_needed,
                    "kg_sa_needed": kg_sa_needed,
                    "kg_small_pack": kg_small_pack,
                    "kg_cooked_rolled": kg_cooked,
                    "kg_machined_sa": kg_machined,
                    "kg_delivered_since": kg_deliv,
                    "kg_sa_delivered_since": kg_sa_deliv,
                    "kg_journal_stock": kg_journal_stock,
                    "kg_remaining_to_cook": kg_remaining_to_cook,
                    "kg_sa_remaining": kg_sa_remaining,
                }
            )
            bg_id = fl_line.flavor_id.base_group_id.id
            base_totals[bg_id]["kg_total_needed"] += kg_total_needed
            base_totals[bg_id]["kg_journal_stock"] += kg_journal_stock
            base_totals[bg_id]["kg_remaining_to_cook"] += kg_remaining_to_cook

        # 6) Write Cap 3 base lines using exact Excel formulas + ROUNDUP
        for b_line in self.base_line_ids:
            bg_id = b_line.base_group_id.id
            agg = base_totals[bg_id]
            kg_per_batch = b_line.kg_per_batch or 1.0
            min_per_batch = b_line.minutes_per_batch or 0.0

            kg_need = agg["kg_total_needed"]
            batches_theo = kg_need / kg_per_batch if kg_need > 1e-6 else 0.0
            batches_order = math.ceil(batches_theo) if kg_need > 1e-6 else 0
            pan_hours_order = batches_order * min_per_batch / 60.0

            kg_rem = agg["kg_remaining_to_cook"]
            batches_rem_theo = kg_rem / kg_per_batch if kg_rem > 1e-6 else 0.0
            batches_rem = math.ceil(batches_rem_theo) if kg_rem > 1e-6 else 0
            pan_hours_rem = batches_rem * min_per_batch / 60.0

            b_line.write(
                {
                    "kg_total_needed": kg_need,
                    "batches_theoretical": batches_theo,
                    "batches_total_order": batches_order,
                    "pan_hours_order": pan_hours_order,
                    "batches_cooked": cooked_batches_by_base[bg_id],
                    "kg_journal_stock": agg["kg_journal_stock"],
                    "kg_remaining_to_cook": kg_rem,
                    "batches_remaining": batches_rem,
                    "pan_hours_remaining": pan_hours_rem,
                }
            )

        # 7) Run 5-tier BOM workflow (Cô đặc -> Đòn/Cán-Cắt -> Sau cắt -> Oval BTP -> Dán nhãn -> NVL)
        self._recompute_5_tier_plan(preserve_selections=True)

    def _recompute_5_tier_plan(self, preserve_selections=True):
        """Compute full 5-tier production plan using active BOMs ('chuẩn lớn' default + user BOM overrides)."""
        self.ensure_one()
        Stage = self.env["ngminhat.taycat.plan.stage"]
        if not Stage.search([("code", "=", "co_dac")], limit=1):
            Stage.ensure_default_stages()
        stage_map = Stage.get_category_stage_map()
        Stock = self.env["ngminhat.taycat.plan.stock"]
        StockMove = self.env["ngminhat.taycat.plan.stock.move"]

        # Snapshot current standalone stock minus net in-plan 'produce' deltas so current plan stays stable
        company_stocks = Stock.search([("company_id", "=", self.company_id.id)])
        current_stock_uom = {s.product_id.id: max(0.0, s.qty_on_hand) for s in company_stocks}
        in_plan_moves = StockMove.search([("plan_id", "=", self.id), ("move_type", "=", "produce")])
        in_plan_delta = defaultdict(float)
        for mv in in_plan_moves:
            in_plan_delta[mv.product_id.id] += mv.qty_change

        avail_uom = {}
        for prod_id, qty in current_stock_uom.items():
            avail_uom[prod_id] = max(0.0, qty - in_plan_delta.get(prod_id, 0.0))

        def consume_prior_uom(product, needed_qty):
            avail = avail_uom.get(product.id, 0.0)
            used = min(needed_qty, avail)
            if used > 0:
                avail_uom[product.id] = avail - used
            return used

        def consume_prior_kg(product, needed_kg):
            avail_u = avail_uom.get(product.id, 0.0)
            avail_kg = self._qty_to_kg(product, avail_u, product.uom_id)
            used_kg = min(needed_kg, avail_kg)
            if used_kg > 1e-6 and avail_kg > 1e-6:
                ratio_used = used_kg / avail_kg
                avail_uom[product.id] = avail_u * max(0.0, 1.0 - ratio_used)
            return used_kg

        # Preserve user BOM choices, MO links, and worker progress
        preserved_batch_boms = {}
        preserved_batch_mos = {}
        if preserve_selections:
            for b in self.batch_line_ids:
                if b.bom_id and b.bom_id.active:
                    preserved_batch_boms[b.product_id.id] = b.bom_id
                if b.mrp_production_id:
                    preserved_batch_mos[b.product_id.id] = b.mrp_production_id.id

        preserved_codac_boms = {}
        preserved_codac_mos = {}
        if preserve_selections:
            for c in self.codac_line_ids:
                if c.bom_id and c.bom_id.active:
                    preserved_codac_boms[c.product_id.id] = c.bom_id
                if c.mrp_production_id:
                    preserved_codac_mos[c.product_id.id] = c.mrp_production_id.id

        worker_batches = defaultdict(float)
        worker_qty = defaultdict(float)
        for log in self.worker_log_ids:
            worker_batches[(log.stage_type, log.product_id.id)] += log.batches_done
            worker_qty[(log.stage_type, log.product_id.id)] += log.qty_produced

        bom_cache = {}
        sa_direct_demand = defaultdict(float)
        sa_indirect_demand = defaultdict(float)
        sa_sources = defaultdict(lambda: defaultdict(float))
        oval_tp_demand = defaultdict(float)
        oval_tp_sources = defaultdict(lambda: defaultdict(float))
        tp_from_sa_demand = defaultdict(float)
        tp_from_sa_sources = defaultdict(lambda: defaultdict(float))
        oval_btp_demand = defaultdict(float)
        oval_sources = defaultdict(lambda: defaultdict(float))
        sau_cat_demand_uom = defaultdict(float)
        sau_cat_sources = defaultdict(lambda: defaultdict(float))
        don_demand_kg = defaultdict(float)
        don_sources = defaultdict(lambda: defaultdict(float))
        codac_demand_kg = defaultdict(float)
        codac_sources = defaultdict(lambda: defaultdict(float))
        nvl_btp_demand_uom = defaultdict(float)
        nvl_btp_sources = defaultdict(lambda: defaultdict(float))
        mat_leaves = defaultdict(float)
        tier1_rows = []

        def fmt_sources(src_dict):
            parts = [f"{k} ({v:g})" for k, v in sorted(src_dict.items(), key=lambda x: -x[1])[:4]]
            return ", ".join(parts)

        def convert_line_qty(line, ratio):
            comp = line.product_id
            q = (line.product_qty or 0.0) * ratio
            if line.product_uom_id and comp.uom_id and line.product_uom_id.category_id == comp.uom_id.category_id:
                return line.product_uom_id._compute_quantity(q, comp.uom_id, round=False)
            return q

        def get_selected_bom(product, override_map=None):
            if override_map and product.id in override_map:
                return override_map[product.id]
            bom = bom_cache.get(product.id)
            if bom is None:
                bom = self._find_best_bom(product)
                bom_cache[product.id] = bom
            return bom

        def bom_ratio(bom, product, qty_in_prod_uom):
            if not bom or not bom.product_qty:
                return 0.0
            uom = product.uom_id
            if uom and bom.product_uom_id and uom.category_id == bom.product_uom_id.category_id:
                qty_in_bom = uom._compute_quantity(qty_in_prod_uom, bom.product_uom_id, round=False)
            else:
                qty_in_bom = qty_in_prod_uom
            return qty_in_bom / bom.product_qty

        def push_bom_children(prod, qty_uom, src_label, visited=None):
            if visited is None:
                visited = set()
            if prod.id in visited or qty_uom <= 1e-6:
                return
            bom = get_selected_bom(prod)
            if not bom:
                return
            ratio = bom_ratio(bom, prod, qty_uom)
            for bline in bom.bom_line_ids:
                comp = bline.product_id
                if not comp or comp.type == "service" or (bline.product_qty or 0.0) <= 0:
                    continue
                c_qty = convert_line_qty(bline, ratio)
                c_role = self._classify_tier_role(comp, stage_map, bom_cache)
                if c_role == "finished_oval":
                    oval_tp_demand[comp] += c_qty
                    oval_tp_sources[comp][src_label] += c_qty
                elif c_role == "finished":
                    tp_from_sa_demand[comp] += c_qty
                    tp_from_sa_sources[comp][src_label] += c_qty
                elif c_role == "oval_btp":
                    oval_btp_demand[comp] += c_qty
                    oval_sources[comp][src_label] += c_qty
                elif c_role == "sa":
                    sa_indirect_demand[comp] += c_qty
                    sa_sources[comp][src_label] += c_qty
                elif c_role == "sau_cat":
                    sau_cat_demand_uom[comp] += c_qty
                    sau_cat_sources[comp][src_label] += c_qty
                elif c_role == "don":
                    c_kg = self._qty_to_kg(comp, c_qty, comp.uom_id)
                    don_demand_kg[comp] += c_kg
                    don_sources[comp][src_label] += c_kg
                elif c_role == "co_dac":
                    c_kg = self._qty_to_kg(comp, c_qty, comp.uom_id)
                    codac_demand_kg[comp] += c_kg
                    codac_sources[comp][src_label] += c_kg
                elif c_role == "nvl_btp":
                    nvl_btp_demand_uom[comp] += c_qty
                    nvl_btp_sources[comp][src_label] += c_qty
                else:
                    mat_leaves[comp] += c_qty

        # 1) Walk Tier 1 demands (SKUs remaining from open orders)
        tp_direct_fallback = []
        for d in self.demand_line_ids:
            if d.qty_remaining <= 1e-6:
                continue
            prod = d.product_id
            qty_uom = (
                d.uom_id._compute_quantity(d.qty_remaining, prod.uom_id, round=False)
                if d.uom_id and prod.uom_id and d.uom_id.category_id == prod.uom_id.category_id
                else d.qty_remaining
            )
            role = self._classify_tier_role(prod, stage_map, bom_cache)
            lbl = prod.default_code or prod.name
            if role == "sa":
                sa_direct_demand[prod] += qty_uom
                sa_sources[prod]["Bán trực tiếp"] += qty_uom
            elif role == "oval_btp":
                oval_btp_demand[prod] += qty_uom
                oval_sources[prod]["Đơn hàng"] += qty_uom
            elif role == "finished_oval":
                oval_tp_demand[prod] += qty_uom
                oval_tp_sources[prod]["Đơn hàng"] += qty_uom
            elif role == "sau_cat":
                sau_cat_demand_uom[prod] += qty_uom
                sau_cat_sources[prod]["Đơn hàng"] += qty_uom
            elif role == "don":
                kg_q = d.kg_remaining or self._qty_to_kg(prod, qty_uom, prod.uom_id)
                don_demand_kg[prod] += kg_q
                don_sources[prod]["Đơn hàng"] += kg_q
            elif role == "co_dac":
                kg_q = d.kg_remaining or self._qty_to_kg(prod, qty_uom, prod.uom_id)
                codac_demand_kg[prod] += kg_q
                codac_sources[prod]["Đơn hàng"] += kg_q
            else:
                tp_from_sa_demand[prod] += qty_uom
                tp_from_sa_sources[prod]["Đơn hàng"] += qty_uom
                if not get_selected_bom(prod) and d.flavor_id and d.flavor_id.btp_don_product_id:
                    tp_direct_fallback.append((d.flavor_id.btp_don_product_id, d.kg_remaining, lbl))

        # 1a) Expand Thành phẩm khác (từ Sá / combo / đóng thùng) -> pushes nested Thành phẩm/Oval/Sá
        visited_tp_sa = set()
        while True:
            pending_tp = [p for p in tp_from_sa_demand if p.id not in visited_tp_sa]
            if not pending_tp:
                break
            for prod in sorted(pending_tp, key=lambda x: x.default_code or x.name or ""):
                visited_tp_sa.add(prod.id)
                qty_need = tp_from_sa_demand[prod]
                bom = get_selected_bom(prod)
                prior_used = consume_prior_uom(prod, qty_need)
                qty_to_prod = max(0.0, qty_need - prior_used)
                done_q = worker_qty[("tp_from_sa", prod.id)]
                if bom:
                    tier1_rows.append(
                        {
                            "plan_id": self.id,
                            "sequence": 15,
                            "stage_tier": "tp_from_sa",
                            "product_id": prod.id,
                            "bom_id": bom.id,
                            "qty_demand": qty_need,
                            "kg_demand": self._qty_to_kg(prod, qty_need, prod.uom_id),
                            "stock_on_hand": prior_used,
                            "qty_to_produce": qty_to_prod,
                            "qty_done": done_q,
                            "qty_remaining": max(0.0, qty_to_prod - done_q),
                            "source_summary": fmt_sources(tp_from_sa_sources[prod]),
                        }
                    )
                    if qty_to_prod > 1e-6:
                        push_bom_children(prod, qty_to_prod, prod.default_code or prod.name)

        for fb_prod, fb_kg, lbl in tp_direct_fallback:
            if fb_kg > 1e-6:
                don_demand_kg[fb_prod] += fb_kg
                don_sources[fb_prod][lbl] += fb_kg

        # 1b) Dán nhãn Oval Thành phẩm (chỉ lấy từ Hộp Oval BTP *B200)
        for prod, qty_need in sorted(oval_tp_demand.items(), key=lambda x: x[0].default_code or x[0].name or ""):
            bom = get_selected_bom(prod)
            prior_used = consume_prior_uom(prod, qty_need)
            qty_to_prod = max(0.0, qty_need - prior_used)
            done_q = worker_qty[("oval_tp", prod.id)]
            tier1_rows.append(
                {
                    "plan_id": self.id,
                    "sequence": 10,
                    "stage_tier": "oval_tp",
                    "product_id": prod.id,
                    "bom_id": bom.id if bom else False,
                    "qty_demand": qty_need,
                    "kg_demand": self._qty_to_kg(prod, qty_need, prod.uom_id),
                    "stock_on_hand": prior_used,
                    "qty_to_produce": qty_to_prod,
                    "qty_done": done_q,
                    "qty_remaining": max(0.0, qty_to_prod - done_q),
                    "source_summary": fmt_sources(oval_tp_sources[prod]),
                }
            )
            if bom and qty_to_prod > 1e-6:
                push_bom_children(prod, qty_to_prod, prod.default_code or prod.name)

        # 2a) Nhánh Sá (gồm Sá bán luôn + Sá chuyển đóng thành phẩm khác)
        all_sa_products = set(sa_direct_demand.keys()) | set(sa_indirect_demand.keys())
        for prod in sorted(all_sa_products, key=lambda x: x.default_code or x.name or ""):
            qty_direct = sa_direct_demand[prod]
            qty_indirect = sa_indirect_demand[prod]
            qty_need = qty_direct + qty_indirect
            bom = get_selected_bom(prod)
            prior_used = consume_prior_uom(prod, qty_need)
            qty_to_prod = max(0.0, qty_need - prior_used)
            done_q = worker_qty[("sa", prod.id)]
            tier1_rows.append(
                {
                    "plan_id": self.id,
                    "sequence": 20,
                    "stage_tier": "sa",
                    "product_id": prod.id,
                    "bom_id": bom.id if bom else False,
                    "qty_direct_sale": qty_direct,
                    "qty_for_other_tp": qty_indirect,
                    "qty_demand": qty_need,
                    "kg_demand": self._qty_to_kg(prod, qty_need, prod.uom_id),
                    "stock_on_hand": prior_used,
                    "qty_to_produce": qty_to_prod,
                    "qty_done": done_q,
                    "qty_remaining": max(0.0, qty_to_prod - done_q),
                    "source_summary": fmt_sources(sa_sources[prod]),
                }
            )
            if bom and qty_to_prod > 1e-6:
                push_bom_children(prod, qty_to_prod, prod.default_code or prod.name)

        # 2b) Nhánh Hộp Oval BTP *B200 (trước khi dán nhãn thành Oval TP)
        for prod, qty_need in sorted(oval_btp_demand.items(), key=lambda x: x[0].default_code or x[0].name or ""):
            bom = get_selected_bom(prod)
            prior_used = consume_prior_uom(prod, qty_need)
            qty_to_prod = max(0.0, qty_need - prior_used)
            done_q = worker_qty[("oval_btp", prod.id)]
            tier1_rows.append(
                {
                    "plan_id": self.id,
                    "sequence": 30,
                    "stage_tier": "oval_btp",
                    "product_id": prod.id,
                    "bom_id": bom.id if bom else False,
                    "qty_demand": qty_need,
                    "kg_demand": self._qty_to_kg(prod, qty_need, prod.uom_id),
                    "stock_on_hand": prior_used,
                    "qty_to_produce": qty_to_prod,
                    "qty_done": done_q,
                    "qty_remaining": max(0.0, qty_to_prod - done_q),
                    "source_summary": fmt_sources(oval_sources[prod]),
                }
            )
            if bom and qty_to_prod > 1e-6:
                push_bom_children(prod, qty_to_prod, prod.default_code or prod.name)

        # 4) Tier 2: Sau cắt (routes to Đòn if BOM has Đòn child, otherwise same-day Cán-Cắt batch)
        can_cat_ngay_kg = defaultdict(float)
        can_cat_sources = defaultdict(lambda: defaultdict(float))
        for prod, qty_need in sorted(sau_cat_demand_uom.items(), key=lambda x: x[0].default_code or x[0].name or ""):
            bom = get_selected_bom(prod, preserved_batch_boms)
            kg_need = self._qty_to_kg(prod, qty_need, prod.uom_id)
            has_don_child = False
            if bom:
                for bline in bom.bom_line_ids:
                    if (bline.product_qty or 0.0) > 0 and bline.product_id:
                        if self._classify_tier_role(bline.product_id, stage_map, bom_cache) == "don":
                            has_don_child = True
                            break
            if has_don_child:
                prior_used_u = consume_prior_uom(prod, qty_need)
                qty_to_prod = max(0.0, qty_need - prior_used_u)
                kg_to_prod = self._qty_to_kg(prod, qty_to_prod, prod.uom_id)
                done_q = worker_qty[("cat_don", prod.id)]
                tier1_rows.append(
                    {
                        "plan_id": self.id,
                        "sequence": 40,
                        "stage_tier": "sau_cat",
                        "product_id": prod.id,
                        "bom_id": bom.id if bom else False,
                        "qty_demand": qty_need,
                        "kg_demand": kg_need,
                        "stock_on_hand": prior_used_u,
                        "qty_to_produce": qty_to_prod,
                        "qty_done": done_q,
                        "qty_remaining": max(0.0, qty_to_prod - done_q),
                        "source_summary": fmt_sources(sau_cat_sources[prod]),
                    }
                )
                if qty_to_prod > 1e-6:
                    ratio = bom_ratio(bom, prod, qty_to_prod)
                    src_lbl = prod.default_code or prod.name
                    for bline in bom.bom_line_ids:
                        comp = bline.product_id
                        if not comp or comp.type == "service" or (bline.product_qty or 0.0) <= 0:
                            continue
                        c_qty = convert_line_qty(bline, ratio)
                        c_role = self._classify_tier_role(comp, stage_map, bom_cache)
                        if c_role == "don":
                            c_kg = self._qty_to_kg(comp, c_qty, comp.uom_id)
                            don_demand_kg[comp] += c_kg
                            don_sources[comp][src_lbl] += c_kg
                        elif c_role == "co_dac":
                            c_kg = self._qty_to_kg(comp, c_qty, comp.uom_id)
                            codac_demand_kg[comp] += c_kg
                            codac_sources[comp][src_lbl] += c_kg
                        elif c_role == "nvl_btp":
                            nvl_btp_demand_uom[comp] += c_qty
                            nvl_btp_sources[comp][src_lbl] += c_qty
                        else:
                            mat_leaves[comp] += c_qty
            else:
                if self._is_chuoi_btp(prod):
                    # Trường hợp cá biệt duy nhất: Chuối (không qua Đòn -> Cán & Cắt theo mẻ trong ngày ở bảng Chuối)
                    can_cat_ngay_kg[prod] += kg_need
                    for s_k, s_v in sau_cat_sources[prod].items():
                        can_cat_sources[prod][s_k] += s_v
                else:
                    # Kẹp / Kẹo chưa tách bước cắt: tính mẻ ở bảng Đòn / Kẹp
                    don_demand_kg[prod] += kg_need
                    for s_k, s_v in sau_cat_sources[prod].items():
                        don_sources[prod][s_k] += s_v

        # 5) Tier 3: Đòn / Kẹp / Cán-Cắt trong ngày (NO cross-flavor pooling, min 1 batch)
        tier3_items = []
        for prod, kg_need in don_demand_kg.items():
            tier3_items.append((prod, "don", kg_need, don_sources[prod]))
        for prod, kg_need in can_cat_ngay_kg.items():
            tier3_items.append((prod, "can_cat_ngay", kg_need, can_cat_sources[prod]))

        batch_vals_list = []
        seq_b = 10
        for prod, flow_type, kg_need, src_dict in sorted(
            tier3_items, key=lambda x: (0 if x[1] == "don" else 1, x[0].default_code or x[0].name or "")
        ):
            bom = get_selected_bom(prod, preserved_batch_boms)
            batch_kg = (bom._get_batch_kg() if bom else 0.0) or (bom.product_qty if bom else 0.0) or 1.0
            stock_used_kg = consume_prior_kg(prod, kg_need)
            kg_to_prod = max(0.0, kg_need - stock_used_kg)
            batches_theo = (kg_to_prod / batch_kg) if kg_to_prod > 1e-6 else 0.0
            batches_planned = max(1, math.ceil(batches_theo)) if kg_to_prod > 1e-6 else 0
            kg_batch_output = batches_planned * batch_kg
            kg_surplus = max(0.0, kg_batch_output - kg_to_prod)

            stage_key = "don" if flow_type == "don" else "can_cat_ngay"
            done_b = worker_batches[(stage_key, prod.id)]
            done_q = worker_qty[(stage_key, prod.id)]

            batch_vals_list.append(
                {
                    "plan_id": self.id,
                    "sequence": seq_b,
                    "flow_type": flow_type,
                    "product_id": prod.id,
                    "bom_id": bom.id if bom else False,
                    "batch_uom_id": bom.product_uom_id.id if bom else prod.uom_id.id,
                    "qty_needed": kg_need,
                    "kg_demand": kg_need,
                    "stock_on_hand_kg": stock_used_kg,
                    "kg_to_produce": kg_to_prod,
                    "batch_size": batch_kg,
                    "batches_theoretical": batches_theo,
                    "batches_planned": batches_planned,
                    "kg_batch_output": kg_batch_output,
                    "kg_surplus": kg_surplus,
                    "batches_done": done_b,
                    "qty_actual_produced": done_q,
                    "batches_remaining": max(0.0, batches_planned - done_b),
                    "source_summary": fmt_sources(src_dict),
                    "mrp_production_id": preserved_batch_mos.get(prod.id, False),
                }
            )
            seq_b += 10

            # Push full batch output downstream to Cô đặc (Tier 4) and NVL (Tier 5)
            if bom and kg_batch_output > 1e-6:
                qty_out_uom = self._kg_to_uom(kg_batch_output, prod.uom_id, prod)
                ratio = bom_ratio(bom, prod, qty_out_uom)
                src_lbl = f"{prod.default_code or prod.name} ({batches_planned} mẻ)"
                for bline in bom.bom_line_ids:
                    comp = bline.product_id
                    if not comp or comp.type == "service" or (bline.product_qty or 0.0) <= 0:
                        continue
                    c_qty = convert_line_qty(bline, ratio)
                    c_role = self._classify_tier_role(comp, stage_map, bom_cache)
                    if c_role == "co_dac":
                        c_kg = self._qty_to_kg(comp, c_qty, comp.uom_id)
                        codac_demand_kg[comp] += c_kg
                        codac_sources[comp][src_lbl] += c_kg
                    elif c_role == "nvl_btp":
                        nvl_btp_demand_uom[comp] += c_qty
                        nvl_btp_sources[comp][src_lbl] += c_qty
                    else:
                        mat_leaves[comp] += c_qty

        # 6) Tier 4: Cô đặc (Pooled by Cô đặc product, min 1 full pot if any Đòn uses it)
        codac_vals_list = []
        seq_c = 10
        for prod, kg_need in sorted(codac_demand_kg.items(), key=lambda x: x[0].default_code or x[0].name or ""):
            bom = get_selected_bom(prod, preserved_codac_boms)
            batch_kg = (bom._get_batch_kg() if bom else 0.0) or (bom.product_qty if bom else 0.0) or 1.0
            stock_used_kg = consume_prior_kg(prod, kg_need)
            kg_to_prod = max(0.0, kg_need - stock_used_kg)
            batches_theo = (kg_to_prod / batch_kg) if kg_to_prod > 1e-6 else 0.0
            batches_planned = max(1, math.ceil(batches_theo)) if kg_to_prod > 1e-6 else 0
            kg_batch_output = batches_planned * batch_kg
            kg_surplus = max(0.0, kg_batch_output - kg_to_prod)

            done_b = worker_batches[("co_dac", prod.id)]
            done_q = worker_qty[("co_dac", prod.id)]

            codac_vals_list.append(
                {
                    "plan_id": self.id,
                    "sequence": seq_c,
                    "product_id": prod.id,
                    "bom_id": bom.id if bom else False,
                    "batch_size": batch_kg,
                    "kg_demand": kg_need,
                    "stock_on_hand_kg": stock_used_kg,
                    "kg_to_produce": kg_to_prod,
                    "batches_theoretical": batches_theo,
                    "batches_planned": batches_planned,
                    "kg_batch_output": kg_batch_output,
                    "kg_surplus": kg_surplus,
                    "batches_done": done_b,
                    "qty_actual_produced": done_q,
                    "batches_remaining": max(0.0, batches_planned - done_b),
                    "source_summary": fmt_sources(codac_sources[prod]),
                    "mrp_production_id": preserved_codac_mos.get(prod.id, False),
                }
            )
            seq_c += 10

            if bom and kg_batch_output > 1e-6:
                qty_out_uom = self._kg_to_uom(kg_batch_output, prod.uom_id, prod)
                ratio = bom_ratio(bom, prod, qty_out_uom)
                src_lbl = f"{prod.default_code or prod.name} ({batches_planned} mẻ)"
                for bline in bom.bom_line_ids:
                    comp = bline.product_id
                    if not comp or comp.type == "service" or (bline.product_qty or 0.0) <= 0:
                        continue
                    c_qty = convert_line_qty(bline, ratio)
                    c_role = self._classify_tier_role(comp, stage_map, bom_cache)
                    if c_role == "nvl_btp":
                        nvl_btp_demand_uom[comp] += c_qty
                        nvl_btp_sources[comp][src_lbl] += c_qty
                    else:
                        mat_leaves[comp] += c_qty

        # 7) Expand NVL-BTP intermediates down to raw leaves
        visited_nvl = set()
        queue_nvl = list(nvl_btp_demand_uom.items())
        while queue_nvl:
            prod, qty_need = queue_nvl.pop(0)
            if prod.id in visited_nvl or qty_need <= 1e-6:
                continue
            visited_nvl.add(prod.id)
            bom = get_selected_bom(prod)
            prior_used = consume_prior_uom(prod, qty_need)
            qty_to_prod = max(0.0, qty_need - prior_used)
            done_nvl_q = worker_qty[("nvl_btp", prod.id)]
            tier1_rows.append(
                {
                    "plan_id": self.id,
                    "sequence": 60,
                    "stage_tier": "nvl_btp",
                    "product_id": prod.id,
                    "bom_id": bom.id if bom else False,
                    "qty_demand": qty_need,
                    "kg_demand": self._qty_to_kg(prod, qty_need, prod.uom_id),
                    "stock_on_hand": prior_used,
                    "qty_to_produce": qty_to_prod,
                    "qty_done": done_nvl_q,
                    "qty_remaining": max(0.0, qty_to_prod - done_nvl_q),
                    "source_summary": fmt_sources(nvl_btp_sources[prod]),
                }
            )
            if bom and qty_to_prod > 1e-6:
                ratio = bom_ratio(bom, prod, qty_to_prod)
                for bline in bom.bom_line_ids:
                    comp = bline.product_id
                    if not comp or comp.type == "service" or (bline.product_qty or 0.0) <= 0:
                        continue
                    c_qty = convert_line_qty(bline, ratio)
                    c_role = self._classify_tier_role(comp, stage_map, bom_cache)
                    if c_role == "nvl_btp":
                        nvl_btp_demand_uom[comp] += c_qty
                        queue_nvl.append((comp, c_qty))
                    else:
                        mat_leaves[comp] += c_qty

        # Commit lines in-place by key so existing row IDs remain intact during UI edits & buttons
        def sync_lines(existing_recs, vals_list, key_fn, model_name):
            Model = self.env[model_name].with_context(skip_plan_recompute=True)
            by_key = {}
            to_unlink = Model
            for rec in existing_recs:
                k = key_fn(rec)
                if k in by_key:
                    to_unlink |= rec
                else:
                    by_key[k] = rec
            seen = set()
            to_create = []
            for vals in vals_list:
                k = tuple(vals[f] for f in ("stage_tier", "flow_type", "product_id") if f in vals)
                if k in by_key:
                    write_vals = {f: v for f, v in vals.items() if f != "plan_id"}
                    by_key[k].with_context(skip_plan_recompute=True).write(write_vals)
                    seen.add(k)
                else:
                    to_create.append(vals)
            for k, rec in by_key.items():
                if k not in seen:
                    to_unlink |= rec
            if to_unlink:
                to_unlink.with_context(skip_plan_recompute=True).unlink()
            if to_create:
                Model.create(to_create)

        sync_lines(
            self.tier_line_ids,
            tier1_rows,
            lambda r: (r.stage_tier, r.product_id.id),
            "ngminhat.taycat.plan.tier.line",
        )
        sync_lines(
            self.batch_line_ids,
            batch_vals_list,
            lambda r: (r.flow_type, r.product_id.id),
            "ngminhat.taycat.plan.batch",
        )
        sync_lines(
            self.codac_line_ids,
            codac_vals_list,
            lambda r: (r.product_id.id,),
            "ngminhat.taycat.plan.codac.line",
        )

        # Update Tier 5 NVL & Packaging from exact 5-tier explosion
        prev_deducted = {m.product_id.id: m.qty_deducted for m in self.material_line_ids}
        mat_vals = []
        for comp in sorted(mat_leaves.keys(), key=lambda p: (Stock._infer_stock_role(p, stage_map), p.name or "")):
            qty = mat_leaves[comp]
            if qty <= 1e-6:
                continue
            role = Stock._infer_stock_role(comp, stage_map=stage_map)
            stock_role = "packaging" if role == "packaging" else "raw"
            mat_vals.append(
                {
                    "plan_id": self.id,
                    "product_id": comp.id,
                    "stock_role": stock_role,
                    "qty_required": qty,
                    "qty_remaining_need": qty,
                    "qty_deducted": prev_deducted.get(comp.id, 0.0),
                }
            )
        sync_lines(
            self.material_line_ids,
            mat_vals,
            lambda r: (r.product_id.id,),
            "ngminhat.taycat.plan.material",
        )

    def _explode_bom_leaves(self, bom, target_qty, target_uom, visited=None, role_filter=None):
        """Recursively explode BOM into leaf NVL/Packaging components without touching real Odoo stock."""
        if visited is None:
            visited = set()
        if not bom or bom.id in visited or target_qty <= 0:
            return defaultdict(float)
        visited = visited | {bom.id}

        bom_qty = bom.product_qty or 1.0
        if target_uom and bom.product_uom_id and target_uom.category_id == bom.product_uom_id.category_id:
            target_in_bom_uom = target_uom._compute_quantity(target_qty, bom.product_uom_id)
        else:
            target_in_bom_uom = target_qty
        ratio = target_in_bom_uom / bom_qty

        Stage = self.env["ngminhat.taycat.plan.stage"]
        stage_map = Stage.get_category_stage_map()
        Stock = self.env["ngminhat.taycat.plan.stock"]
        kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)

        leaves = defaultdict(float)
        for line in bom.bom_line_ids:
            comp = line.product_id
            if not comp or comp.type == "service":
                continue
            comp_qty = (line.product_qty or 0.0) * ratio
            if comp_qty <= 0:
                continue
            role = Stock._infer_stock_role(comp, stage_map=stage_map)
            sub_bom = self._find_best_bom(comp)
            # Explode intermediate BTP down to NVL leaves; keep Packaging & NVL at leaf level
            if sub_bom and role in ("batch", "stage", "finished"):
                sub_leaves = self._explode_bom_leaves(
                    sub_bom, comp_qty, line.product_uom_id, visited=visited, role_filter=role_filter
                )
                for p, q in sub_leaves.items():
                    leaves[p] += q
            else:
                if role_filter and role not in role_filter:
                    continue
                if line.product_uom_id and comp.uom_id and line.product_uom_id.category_id == comp.uom_id.category_id:
                    qty_std = line.product_uom_id._compute_quantity(comp_qty, comp.uom_id)
                elif kg_uom and line.product_uom_id and line.product_uom_id.category_id == kg_uom.category_id and comp.uom_id == kg_uom:
                    qty_std = line.product_uom_id._compute_quantity(comp_qty, kg_uom)
                else:
                    qty_std = comp_qty
                leaves[comp] += qty_std
        return leaves

    def _refresh_materials_from_levels(self):
        """Compute NVL (from BTP-đòn BOMs scaled to Cấp 2 kg) and Packaging (from Cấp 1 SKUs)."""
        self.ensure_one()
        kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)
        Stage = self.env["ngminhat.taycat.plan.stage"]
        stage_map = Stage.get_category_stage_map()
        Stock = self.env["ngminhat.taycat.plan.stock"]

        prev_deducted = {m.product_id.id: m.qty_deducted for m in self.material_line_ids}
        mat_total = defaultdict(float)
        mat_remaining = defaultdict(float)

        # A) Raw materials from Cap 2 Flavor BOMs (BTP-đòn recipes, or base_group fallback BOM)
        for fl_line in self.flavor_line_ids:
            if fl_line.kg_total_needed <= 1e-6 and fl_line.kg_remaining_to_cook <= 1e-6:
                continue
            fl = fl_line.flavor_id
            bom = fl.bom_id
            if not bom and fl.btp_don_product_id:
                bom = self._find_best_bom(fl.btp_don_product_id)
            if not bom and fl.base_group_id.bom_id:
                bom = fl.base_group_id.bom_id
            if not bom:
                continue
            target_uom = bom.product_uom_id or kg_uom
            if fl_line.kg_total_needed > 1e-6:
                for p, q in self._explode_bom_leaves(bom, fl_line.kg_total_needed, target_uom, role_filter={"raw"}).items():
                    mat_total[p] += q
            if fl_line.kg_remaining_to_cook > 1e-6:
                for p, q in self._explode_bom_leaves(bom, fl_line.kg_remaining_to_cook, target_uom, role_filter={"raw"}).items():
                    mat_remaining[p] += q

        # B) Packaging (and Sandwich/TyTy raw materials if they have direct BOMs) from Cap 1 SKUs
        for d in self.demand_line_ids:
            if d.qty_ordered <= 0 and d.qty_remaining <= 0:
                continue
            bom = self._find_best_bom(d.product_id)
            if not bom:
                continue
            roles = {"packaging"} if d.prod_group == "roll" else {"raw", "packaging"}
            if d.qty_ordered > 0:
                for p, q in self._explode_bom_leaves(bom, d.qty_ordered, d.uom_id, role_filter=roles).items():
                    mat_total[p] += q
            if d.qty_remaining > 0:
                for p, q in self._explode_bom_leaves(bom, d.qty_remaining, d.uom_id, role_filter=roles).items():
                    mat_remaining[p] += q

        all_products = set(mat_total.keys()) | set(mat_remaining.keys())
        self.material_line_ids.unlink()
        vals_list = []
        for comp in sorted(all_products, key=lambda p: (Stock._infer_stock_role(p, stage_map), p.name or "")):
            role = Stock._infer_stock_role(comp, stage_map=stage_map)
            stock_role = "packaging" if role == "packaging" else "raw"
            vals_list.append(
                {
                    "plan_id": self.id,
                    "product_id": comp.id,
                    "stock_role": stock_role,
                    "qty_required": mat_total[comp],
                    "qty_remaining_need": mat_remaining[comp],
                    "qty_deducted": prev_deducted.get(comp.id, 0.0),
                }
            )
        if vals_list:
            self.env["ngminhat.taycat.plan.material"].create(vals_list)

    def action_compute_plan(self, **kwargs):
        """Recompute all levels (Cap 1 -> Cap 2 -> Cap 3 -> NVL) from linked Sale Orders and Journal."""
        Flavor = self.env["ngminhat.taycat.plan.flavor"]
        if not self.env["ngminhat.taycat.plan.base.group"].search([], limit=1):
            Flavor.ensure_default_master_data()
        for plan in self:
            if not plan.order_ids:
                raise UserError(_("Vui lòng chọn ít nhất 1 đơn hàng trước khi tính toán kế hoạch."))
            plan._refresh_demands_from_orders()
            plan._recompute_levels_2_and_3()
        return True

    def action_confirm(self):
        """Confirm plan and immediately deduct raw materials & packaging from standalone Plan Stock."""
        Stock = self.env["ngminhat.taycat.plan.stock"]
        for plan in self:
            if not plan.demand_line_ids or (
                not plan.batch_line_ids and not plan.codac_line_ids and not plan.tier_line_ids
            ):
                plan.action_compute_plan()
            for mat in plan.material_line_ids:
                target_deduct = mat.qty_remaining_need or mat.qty_required
                delta = target_deduct - mat.qty_deducted
                if abs(delta) > 1e-6:
                    Stock.apply_move(
                        mat.product_id,
                        -delta,
                        move_type="consume" if delta > 0 else "revert",
                        plan=plan,
                        stock_role=mat.stock_role,
                        note=f"Trừ tồn tức thì khi chốt {plan.name}",
                    )
                    mat.qty_deducted = target_deduct
            if plan.state == "draft":
                plan.state = "confirmed"
        return True

    def action_start(self):
        self.write({"state": "in_progress"})

    def action_done(self):
        self.write({"state": "done"})

    def action_cancel(self):
        Stock = self.env["ngminhat.taycat.plan.stock"]
        for plan in self:
            for mat in plan.material_line_ids:
                if mat.qty_deducted > 1e-6:
                    Stock.apply_move(
                        mat.product_id,
                        mat.qty_deducted,
                        move_type="revert",
                        plan=plan,
                        stock_role=mat.stock_role,
                        note=f"Hoàn tác NVL khi hủy {plan.name}",
                    )
                    mat.qty_deducted = 0.0
            for order in plan.order_ids:
                if order.delivered_deducted:
                    order._reverse_delivery_stock()
            plan.state = "cancel"

    def action_reset_draft(self):
        self.write({"state": "draft"})

    def action_view_mos(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": f"Lệnh sản xuất truy xuất - {self.name}",
            "res_model": "mrp.production",
            "view_mode": "list,form",
            "domain": [("ngminhat_taycat_plan_id", "=", self.id)],
        }


class NgminhatTaycatPlanOrder(models.Model):
    """Order delivery tracker (Theo dõi đơn): status changes auto-update Cap 1-3 and standalone stock."""

    _name = "ngminhat.taycat.plan.order"
    _description = "Theo dõi đơn hàng trong kế hoạch"
    _order = "date_order desc, id desc"

    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Kế hoạch",
        required=True,
        ondelete="cascade",
        index=True,
    )
    order_id = fields.Many2one(
        "sale.order",
        string="Đơn bán hàng",
        required=True,
        ondelete="restrict",
        index=True,
    )
    partner_id = fields.Many2one(
        "res.partner",
        related="order_id.partner_id",
        string="Khách hàng",
        store=True,
        readonly=True,
    )
    date_order = fields.Datetime(
        related="order_id.date_order",
        string="Ngày đặt",
        store=True,
        readonly=True,
    )
    include_in_calc = fields.Boolean(
        string="Tính vào KH",
        default=True,
    )
    delivery_state = fields.Selection(
        [
            ("pending", "Chưa giao"),
            ("preparing", "Đang soạn hàng"),
            ("delivered", "Đã giao"),
            ("cancel", "Hủy"),
        ],
        string="Trạng thái giao",
        default="pending",
        required=True,
    )
    delivery_date = fields.Date(string="Ngày giao")
    is_delivered = fields.Boolean(
        string="Đã giao",
        compute="_compute_is_delivered",
        inverse="_inverse_is_delivered",
        store=True,
    )
    delivered_deducted = fields.Boolean(
        string="Đã trừ tồn TP",
        default=False,
        readonly=True,
    )
    line_count = fields.Integer(string="Số dòng SP", compute="_compute_order_totals")
    total_ordered_kg = fields.Float(
        string="Tổng KL đặt (kg)",
        digits=(12, 2),
        compute="_compute_order_totals",
    )
    delivery_note = fields.Char(string="Ghi chú giao hàng")
    updated_by_id = fields.Many2one("res.users", string="Người cập nhật", readonly=True)

    _sql_constraints = [
        ("plan_order_uniq", "unique(plan_id, order_id)", "Đơn hàng đã nằm trong kế hoạch này."),
    ]

    @api.depends("delivery_state")
    def _compute_is_delivered(self):
        for rec in self:
            rec.is_delivered = rec.delivery_state == "delivered"

    def _inverse_is_delivered(self):
        for rec in self:
            if rec.is_delivered and rec.delivery_state != "delivered":
                rec.delivery_state = "delivered"
            elif not rec.is_delivered and rec.delivery_state == "delivered":
                rec.delivery_state = "pending"

    @api.depends("order_id", "order_id.order_line.product_uom_qty")
    def _compute_order_totals(self):
        Flavor = self.env["ngminhat.taycat.plan.flavor"]
        for rec in self:
            lines = rec.order_id.order_line.filtered(
                lambda l: not l.display_type and l.product_id and l.product_id.type != "service"
            )
            rec.line_count = len(lines)
            total_kg = 0.0
            for l in lines:
                uom = l.product_uom or l.product_id.uom_id
                uw = Flavor.resolve_unit_weight_kg(l.product_id, uom=uom)
                total_kg += (l.product_uom_qty or 0.0) * uw
            rec.total_ordered_kg = total_kg

    def _apply_delivery_stock(self):
        Stock = self.env["ngminhat.taycat.plan.stock"]
        for rec in self:
            if rec.delivered_deducted:
                continue
            for line in rec.order_id.order_line:
                if line.display_type or not line.product_id or line.product_id.type == "service":
                    continue
                qty = line.product_uom_qty or 0.0
                if qty <= 0:
                    continue
                uom = line.product_uom or line.product_id.uom_id
                if uom and line.product_id.uom_id and uom.category_id == line.product_id.uom_id.category_id:
                    qty = uom._compute_quantity(qty, line.product_id.uom_id)
                Stock.apply_move(
                    line.product_id,
                    -qty,
                    move_type="deliver",
                    plan=rec.plan_id,
                    plan_order=rec,
                    stock_role="finished",
                    note=f"Tự động trừ tồn khi giao đơn {rec.order_id.name}",
                )
            rec.with_context(skip_delivery_sync=True).write({"delivered_deducted": True})

    def _reverse_delivery_stock(self):
        Stock = self.env["ngminhat.taycat.plan.stock"]
        Move = self.env["ngminhat.taycat.plan.stock.move"]
        for rec in self:
            if not rec.delivered_deducted:
                continue
            moves = Move.search(
                [("plan_order_id", "=", rec.id), ("move_type", "=", "deliver")]
            )
            net_by_prod = defaultdict(float)
            for m in moves:
                net_by_prod[m.product_id] += m.qty_change
            reverts = Move.search(
                [("plan_order_id", "=", rec.id), ("move_type", "=", "revert")]
            )
            for m in reverts:
                net_by_prod[m.product_id] += m.qty_change
            for product, net_delta in net_by_prod.items():
                if net_delta < -1e-6:
                    Stock.apply_move(
                        product,
                        -net_delta,
                        move_type="revert",
                        plan=rec.plan_id,
                        plan_order=rec,
                        stock_role="finished",
                        note=f"Hoàn tác trạng thái giao đơn {rec.order_id.name}",
                    )
            rec.with_context(skip_delivery_sync=True).write({"delivered_deducted": False})

    def write(self, vals):
        if self.env.context.get("skip_delivery_sync"):
            return super().write(vals)
        vals = dict(vals)
        if "delivery_state" in vals:
            vals["updated_by_id"] = self.env.user.id
            if vals["delivery_state"] == "delivered":
                vals.setdefault("delivery_date", fields.Date.context_today(self))

        # Only transitions involving delivered/cancel, include_in_calc, or cutoff date affect plan demand.
        prev_open_map = {
            rec.id: (rec.delivery_state in ("pending", "preparing")) and bool(rec.include_in_calc)
            for rec in self
        }
        prev_deliv_map = {rec.id: rec.delivery_state for rec in self}
        res = super().write(vals)

        needs_recompute = (
            "delivery_date" in vals
            or "include_in_calc" in vals
            or "is_delivered" in vals
            or any(
                (prev_open_map.get(rec.id) != ((rec.delivery_state in ("pending", "preparing")) and bool(rec.include_in_calc)))
                or prev_deliv_map.get(rec.id) == "delivered"
                or rec.delivery_state == "delivered"
                for rec in self
            )
        )
        if needs_recompute:
            plans_to_refresh = self.mapped("plan_id")
            for rec in self:
                if rec.delivery_state == "delivered":
                    rec._apply_delivery_stock()
                elif rec.delivered_deducted:
                    rec._reverse_delivery_stock()
            for plan in plans_to_refresh:
                if plan.demand_line_ids or plan.base_line_ids:
                    plan._refresh_demands_from_orders()
                    plan._recompute_levels_2_and_3()
        return res

    def unlink(self):
        plans = self.mapped("plan_id")
        for rec in self:
            if rec.delivered_deducted:
                rec._reverse_delivery_stock()
        res = super().unlink()
        for plan in plans:
            if plan.exists() and (plan.demand_line_ids or plan.base_line_ids):
                plan._refresh_demands_from_orders()
                plan._recompute_levels_2_and_3()
        return res

    def action_mark_delivered(self):
        self.write(
            {
                "delivery_state": "delivered",
                "delivery_date": fields.Date.context_today(self),
            }
        )

    def action_unmark_delivered(self):
        self.write({"delivery_state": "pending"})


class NgminhatTaycatPlanDemand(models.Model):
    """Level 1 (Cấp 1 — Thành phẩm theo SKU): shows ordered vs remaining-to-deliver quantities and weights."""

    _name = "ngminhat.taycat.plan.demand"
    _description = "Cấp 1 — Nhu cầu thành phẩm theo SKU"
    _order = "sequence, id"

    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Kế hoạch",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(string="Thứ tự", default=10)
    prod_group = fields.Selection(
        [
            ("roll", "Hàng cuộn"),
            ("sandwich", "Hàng kẹp"),
            ("tyty", "Kẹo Ty Ty"),
            ("trade", "Thương mại / Sẵn tồn"),
        ],
        string="Nhóm SX",
        required=True,
        default="roll",
    )
    product_id = fields.Many2one("product.product", string="Sản phẩm", required=True)
    default_code = fields.Char(
        related="product_id.default_code",
        string="Mã SP",
        readonly=True,
    )
    uom_id = fields.Many2one("uom.uom", string="ĐVT", required=True)
    flavor_id = fields.Many2one("ngminhat.taycat.plan.flavor", string="Vị (BTP)")
    base_group_id = fields.Many2one("ngminhat.taycat.plan.base.group", string="Nhóm nền")
    is_mix8 = fields.Boolean(string="MIX 8 VỊ", default=False)
    is_sa_bulk = fields.Boolean(string="Hàng sá/kg", default=False)
    unit_weight_kg = fields.Float(string="KL / ĐV (kg)", digits=(12, 4))
    manual_weight_override = fields.Boolean(string="Sửa KL thủ công", default=False)
    qty_ordered = fields.Float(string="Tổng SL đặt", digits="Product Unit of Measure")
    kg_ordered = fields.Float(string="Tổng KL đặt (kg)", digits=(12, 2))
    qty_delivered = fields.Float(string="SL đã giao từ mốc", digits="Product Unit of Measure")
    qty_net = fields.Float(
        string="SL cần (Legacy)",
        compute="_compute_qty_net",
        store=True,
        digits="Product Unit of Measure",
    )
    qty_remaining = fields.Float(string="SL còn phải giao", digits="Product Unit of Measure")
    kg_remaining = fields.Float(string="KL còn phải giao (kg)", digits=(12, 2))
    kg_delivered_since = fields.Float(string="Đã giao từ mốc (kg)", digits=(12, 2))
    order_count = fields.Integer(string="Số đơn")
    note = fields.Char(string="Ghi chú")

    @api.depends("qty_remaining")
    def _compute_qty_net(self):
        for rec in self:
            rec.qty_net = rec.qty_remaining

    def write(self, vals):
        if "unit_weight_kg" in vals and not self.env.context.get("skip_weight_recompute"):
            vals = dict(vals, manual_weight_override=True)
            res = super().write(vals)
            for rec in self:
                uw = rec.unit_weight_kg
                rec.with_context(skip_weight_recompute=True).write(
                    {
                        "kg_ordered": rec.qty_ordered * uw,
                        "kg_remaining": rec.qty_remaining * uw,
                        "kg_delivered_since": rec.qty_delivered * uw,
                    }
                )
            for plan in self.mapped("plan_id"):
                plan._recompute_levels_2_and_3()
            return res
        return super().write(vals)


class NgminhatTaycatPlanFlavorLine(models.Model):
    """Level 2 (Cấp 2 — BTP theo vị): separates direct orders, MIX 8 VỊ share, Sá vs small-pack, and journal stock."""

    _name = "ngminhat.taycat.plan.flavor.line"
    _description = "Cấp 2 — Nhu cầu BTP theo vị"
    _order = "sequence, id"

    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Kế hoạch",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(string="Thứ tự", default=10)
    base_group_id = fields.Many2one(
        "ngminhat.taycat.plan.base.group",
        string="Nhóm nền (Cấp 3)",
        required=True,
    )
    flavor_id = fields.Many2one(
        "ngminhat.taycat.plan.flavor",
        string="Vị",
        required=True,
    )
    kg_direct = fields.Float(string="KL đơn lẻ (kg)", digits=(12, 2))
    is_in_mix8 = fields.Boolean(string="Thuộc MIX 8 vị?", default=False)
    kg_from_mix = fields.Float(string="Phần từ MIX (kg)", digits=(12, 2))
    kg_total_needed = fields.Float(string="Tổng KL cần (kg)", digits=(12, 2))
    kg_sa_needed = fields.Float(string="Trong đó sá/kg (kg)", digits=(12, 2))
    kg_small_pack = fields.Float(string="Đóng gói nhỏ (kg)", digits=(12, 2))
    kg_cooked_rolled = fields.Float(string="Đã xào-cán (kg)", digits=(12, 2))
    kg_machined_sa = fields.Float(string="Đã chạy máy (kg)", digits=(12, 2))
    kg_done_total = fields.Float(
        string="Đã làm (kg)",
        digits=(12, 2),
        compute="_compute_kg_done_total",
        store=True,
    )
    kg_delivered_since = fields.Float(string="Đã giao (kg)", digits=(12, 2))
    kg_sa_delivered_since = fields.Float(string="Sá đã giao (kg)", digits=(12, 2))
    kg_journal_stock = fields.Float(string="Tồn NK (kg)", digits=(12, 2))
    kg_remaining_to_cook = fields.Float(string="Còn phải xào (kg)", digits=(12, 2))
    kg_sa_remaining = fields.Float(string="Sá còn chạy máy (kg)", digits=(12, 2))

    @api.depends("kg_cooked_rolled", "kg_machined_sa")
    def _compute_kg_done_total(self):
        for rec in self:
            rec.kg_done_total = (rec.kg_cooked_rolled or 0.0) + (rec.kg_machined_sa or 0.0)


class NgminhatTaycatPlanBaseLine(models.Model):
    """Level 3 (Cấp 3 — Nhóm nền / Mẻ xào): rounds remaining kg into ROUNDUP batches and pan hours."""

    _name = "ngminhat.taycat.plan.base.line"
    _description = "Cấp 3 — Lịch xào theo nhóm nền"
    _order = "sequence, id"

    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Kế hoạch",
        required=True,
        ondelete="cascade",
        index=True,
    )
    sequence = fields.Integer(string="Thứ tự", default=10)
    base_group_id = fields.Many2one(
        "ngminhat.taycat.plan.base.group",
        string="Nhóm nền",
        required=True,
    )
    kg_total_needed = fields.Float(string="Cần theo đơn (kg)", digits=(12, 2))
    kg_per_batch = fields.Float(
        string="Định mức (kg/mẻ)",
        digits=(12, 2),
        required=True,
        default=10.0,
    )
    batches_theoretical = fields.Float(string="Mẻ lý thuyết", digits=(12, 2))
    batches_total_order = fields.Integer(string="Mẻ theo đơn")
    minutes_per_batch = fields.Float(string="Phút/mẻ", digits=(12, 1), default=60.0)
    pan_hours_order = fields.Float(string="Giờ chảo đơn", digits=(12, 1))
    batches_cooked = fields.Float(string="Đã xào (mẻ)", digits=(12, 2))
    kg_journal_stock = fields.Float(string="Tồn NK (kg)", digits=(12, 2))
    kg_remaining_to_cook = fields.Float(string="Còn phải xào (kg)", digits=(12, 2))
    batches_remaining = fields.Integer(string="Mẻ còn lại")
    pan_hours_remaining = fields.Float(string="Giờ chảo còn", digits=(12, 1))
    note = fields.Char(string="Nguồn / Ghi chú")

    def write(self, vals):
        res = super().write(vals)
        if ("kg_per_batch" in vals or "minutes_per_batch" in vals) and not self.env.context.get("skip_base_recompute"):
            for plan in self.mapped("plan_id"):
                plan.with_context(skip_base_recompute=True)._recompute_levels_2_and_3()
        return res

    def action_create_mo(self):
        """Create optional draft mrp.production MOs for flavors needing cooking under this base group."""
        self.ensure_one()
        plan = self.plan_id
        Mo = self.env["mrp.production"]
        kg_uom = self.env.ref("uom.product_uom_kgm", raise_if_not_found=False)
        flavor_lines = plan.flavor_line_ids.filtered(
            lambda f: f.base_group_id == self.base_group_id and f.kg_remaining_to_cook > 1e-6
        )
        created = Mo
        for fl_line in flavor_lines:
            fl = fl_line.flavor_id
            bom = fl.bom_id or (plan._find_best_bom(fl.btp_don_product_id) if fl.btp_don_product_id else False)
            prod = fl.btp_don_product_id or (bom.product_id or bom.product_tmpl_id.product_variant_id if bom else False)
            if not prod or not bom:
                continue
            target_uom = bom.product_uom_id or prod.uom_id or kg_uom
            mo = Mo.create(
                {
                    "product_id": prod.id,
                    "bom_id": bom.id,
                    "product_qty": round(fl_line.kg_remaining_to_cook, 2),
                    "product_uom_id": target_uom.id,
                    "origin": f"{plan.name} / {self.base_group_id.name}",
                    "ngminhat_taycat_plan_id": plan.id,
                    "company_id": plan.company_id.id,
                }
            )
            created |= mo
        if not created:
            raise UserError(
                _("Không tìm thấy vị còn phải xào hoặc chưa cấu hình BOM BTP-đòn cho nhóm %s.")
                % self.base_group_id.name
            )
        return {
            "type": "ir.actions.act_window",
            "name": "Lệnh sản xuất truy xuất (Nháp)",
            "res_model": "mrp.production",
            "view_mode": "list,form",
            "domain": [("id", "in", created.ids)],
        }


class NgminhatTaycatPlanJournal(models.Model):
    """Worker production log (Nhật ký SX): auto-computes weight from batches if left blank and updates Cap 2/3."""

    _name = "ngminhat.taycat.plan.journal"
    _description = "Nhật ký sản xuất hằng ngày"
    _order = "date desc, id desc"

    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Kế hoạch",
        required=True,
        ondelete="cascade",
        index=True,
    )
    date = fields.Date(
        string="Ngày",
        required=True,
        default=fields.Date.context_today,
    )
    stage_type = fields.Selection(
        [
            ("xao_can", "Xào-cán"),
            ("chay_may", "Chạy máy"),
            ("dong_hu", "Đóng hũ"),
        ],
        string="Công đoạn",
        required=True,
        default="xao_can",
    )
    base_group_id = fields.Many2one(
        "ngminhat.taycat.plan.base.group",
        string="Nhóm nền",
        required=True,
    )
    flavor_id = fields.Many2one(
        "ngminhat.taycat.plan.flavor",
        string="Vị",
        domain="[('base_group_id', '=', base_group_id)]",
    )
    batches = fields.Float(string="Số mẻ", digits=(12, 2))
    qty_recorded_kg = fields.Float(
        string="KL ghi nhận (kg)",
        digits=(12, 2),
        help="Nếu bỏ trống hoặc bằng 0, hệ thống tự tính = Số mẻ × KL TP/mẻ (Cấp 3).",
    )
    qty_computed_kg = fields.Float(
        string="KL tính (kg)",
        digits=(12, 2),
        compute="_compute_qty_computed_kg",
        store=True,
    )
    deduct_domestic = fields.Selection(
        [
            ("yes", "Có"),
            ("no", "Không"),
        ],
        string="Trừ đơn nội địa?",
        default="yes",
        required=True,
    )
    stock_synced_kg = fields.Float(
        string="KL đã đồng bộ tồn BTP",
        digits=(12, 2),
        default=0.0,
        readonly=True,
    )
    note = fields.Char(string="Ghi chú")
    user_id = fields.Many2one(
        "res.users",
        string="Người ghi",
        default=lambda self: self.env.user,
    )

    @api.onchange("flavor_id")
    def _onchange_flavor_id(self):
        if self.flavor_id and self.flavor_id.base_group_id:
            self.base_group_id = self.flavor_id.base_group_id

    @api.depends(
        "batches",
        "qty_recorded_kg",
        "base_group_id",
        "base_group_id.kg_per_batch",
        "plan_id.base_line_ids.kg_per_batch",
    )
    def _compute_qty_computed_kg(self):
        for rec in self:
            if rec.qty_recorded_kg and rec.qty_recorded_kg > 0:
                rec.qty_computed_kg = rec.qty_recorded_kg
            elif rec.batches and rec.batches > 0 and rec.base_group_id:
                cap3 = rec.plan_id.base_line_ids.filtered(
                    lambda b: b.base_group_id == rec.base_group_id
                )[:1]
                kg_per_batch = cap3.kg_per_batch if cap3 else rec.base_group_id.kg_per_batch
                rec.qty_computed_kg = rec.batches * (kg_per_batch or 0.0)
            else:
                rec.qty_computed_kg = 0.0

    def _sync_btp_plan_stock(self):
        """Optionally mirror Xào-cán production into standalone Plan Stock if BTP-đòn product is mapped."""
        Stock = self.env["ngminhat.taycat.plan.stock"]
        for rec in self:
            btp_prod = rec.flavor_id.btp_don_product_id if rec.flavor_id else False
            if not btp_prod:
                continue
            target_sync = (
                rec.qty_computed_kg
                if (rec.stage_type == "xao_can" and rec.deduct_domestic == "yes")
                else 0.0
            )
            delta = target_sync - rec.stock_synced_kg
            if abs(delta) > 1e-6:
                Stock.apply_move(
                    btp_prod,
                    delta,
                    move_type="produce" if delta > 0 else "revert",
                    plan=rec.plan_id,
                    stock_role="batch",
                    note=f"Nhật ký SX ({rec.date}): {rec.flavor_id.name}",
                )
                rec.with_context(skip_journal_recompute=True).write({"stock_synced_kg": target_sync})

    @api.model_create_multi
    def create(self, vals_list):
        Flavor = self.env["ngminhat.taycat.plan.flavor"]
        for vals in vals_list:
            if vals.get("flavor_id") and not vals.get("base_group_id"):
                fl = Flavor.browse(vals["flavor_id"])
                vals["base_group_id"] = fl.base_group_id.id
        recs = super().create(vals_list)
        if not self.env.context.get("skip_journal_recompute"):
            recs._sync_btp_plan_stock()
            for plan in recs.mapped("plan_id"):
                plan._recompute_levels_2_and_3()
        return recs

    def write(self, vals):
        if self.env.context.get("skip_journal_recompute") or set(vals).issubset({"stock_synced_kg", "qty_computed_kg"}):
            return super().write(vals)
        res = super().write(vals)
        self._sync_btp_plan_stock()
        for plan in self.mapped("plan_id"):
            plan._recompute_levels_2_and_3()
        return res

    def unlink(self):
        Stock = self.env["ngminhat.taycat.plan.stock"]
        plans = self.mapped("plan_id")
        for rec in self:
            btp_prod = rec.flavor_id.btp_don_product_id if rec.flavor_id else False
            if btp_prod and rec.stock_synced_kg > 1e-6:
                Stock.apply_move(
                    btp_prod,
                    -rec.stock_synced_kg,
                    move_type="revert",
                    plan=rec.plan_id,
                    stock_role="batch",
                    note=f"Xóa dòng Nhật ký SX ({rec.date}): {rec.flavor_id.name}",
                )
        res = super().unlink()
        for plan in plans:
            if plan.exists():
                plan._recompute_levels_2_and_3()
        return res


class NgminhatTaycatPlanMaterial(models.Model):
    """Exploded raw materials and packaging for instant deduction in standalone Plan Stock."""

    _name = "ngminhat.taycat.plan.material"
    _description = "Nguyên vật liệu & Bao bì cần theo kế hoạch"
    _order = "stock_role, product_id"

    plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Kế hoạch",
        required=True,
        ondelete="cascade",
        index=True,
    )
    product_id = fields.Many2one("product.product", string="NVL / Bao bì", required=True)
    uom_id = fields.Many2one("uom.uom", related="product_id.uom_id", string="ĐVT", readonly=True)
    stock_role = fields.Selection(
        [("raw", "Nguyên vật liệu"), ("packaging", "Bao bì")],
        string="Loại",
        required=True,
        default="raw",
    )
    qty_required = fields.Float(string="Nhu cầu tổng đơn", digits="Product Unit of Measure")
    qty_remaining_need = fields.Float(string="Cần theo mẻ còn lại", digits="Product Unit of Measure")
    qty_deducted = fields.Float(string="Đã trừ tồn KH", digits="Product Unit of Measure", readonly=True)
    plan_stock_qty = fields.Float(
        string="Tồn KH hiện có",
        digits="Product Unit of Measure",
        compute="_compute_plan_stock",
    )
    shortage_qty = fields.Float(
        string="Thiếu so với tồn KH",
        digits="Product Unit of Measure",
        compute="_compute_plan_stock",
    )

    @api.depends("product_id", "qty_remaining_need", "plan_id.company_id")
    def _compute_plan_stock(self):
        Stock = self.env["ngminhat.taycat.plan.stock"]
        prod_ids = self.mapped("product_id").ids
        stock_map = {}
        if prod_ids:
            stocks = Stock.search([("product_id", "in", prod_ids)])
            stock_map = {(s.product_id.id, s.company_id.id): s.qty_on_hand for s in stocks}
        for rec in self:
            cid = rec.plan_id.company_id.id or self.env.company.id
            on_hand = stock_map.get((rec.product_id.id, cid), 0.0)
            rec.plan_stock_qty = on_hand
            rec.shortage_qty = max(0.0, rec.qty_remaining_need - on_hand)


# Legacy models kept to preserve backward-compatible DB schema during module upgrades
class NgminhatTaycatPlanBatch(models.Model):
    """Tier 3: BTP-đòn / Kẹp / Cán-Cắt trong ngày with selectable BOM ('chuẩn lớn' default)."""

    _name = "ngminhat.taycat.plan.batch"
    _description = "Mẻ Đòn / Cán-Cắt trong ngày"
    _order = "sequence, id"

    plan_id = fields.Many2one("ngminhat.taycat.production.plan", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(string="Thứ tự", default=10)
    flow_type = fields.Selection(
        [
            ("don", "Đòn / Kẹp"),
            ("can_cat_ngay", "Chuối cá biệt (Cán-Cắt ngày)"),
        ],
        string="Luồng SX",
        default="don",
        required=True,
    )
    product_id = fields.Many2one("product.product", string="Sản phẩm BTP", required=True)
    product_tmpl_id = fields.Many2one(related="product_id.product_tmpl_id", readonly=True)
    bom_id = fields.Many2one(
        "mrp.bom",
        string="Định mức BOM",
        domain="['|', ('product_id', '=', product_id), '&', ('product_id', '=', False), ('product_tmpl_id', '=', product_tmpl_id)]",
    )
    batch_uom_id = fields.Many2one("uom.uom", string="ĐVT mẻ")
    qty_needed = fields.Float(string="KL cần (Legacy)", digits="Product Unit of Measure")
    kg_demand = fields.Float(string="Nhu cầu đơn (kg)", digits=(12, 2))
    stock_on_hand_kg = fields.Float(string="Tồn sẵn (kg)", digits=(12, 2))
    kg_to_produce = fields.Float(string="Cần làm mới (kg)", digits=(12, 2))
    batch_size = fields.Float(string="Chuẩn 1 mẻ (kg)", digits=(12, 2))
    batches_theoretical = fields.Float(string="Mẻ lý thuyết", digits=(12, 2))
    batches_planned = fields.Float(string="Số mẻ kế hoạch", digits=(12, 0))
    kg_batch_output = fields.Float(string="Tổng thu (kg)", digits=(12, 2))
    kg_surplus = fields.Float(string="Dư dự kiến -> Tồn (kg)", digits=(12, 2))
    batches_done = fields.Float(string="Đã làm (mẻ)", digits=(12, 2), default=0.0)
    qty_actual_produced = fields.Float(string="Sản lượng thực thu (kg)", digits=(12, 2), default=0.0)
    batches_remaining = fields.Float(string="Mẻ còn lại", digits=(12, 2))
    output_recorded = fields.Boolean(default=False)
    mrp_production_id = fields.Many2one("mrp.production", string="Lệnh SX (MO)", readonly=True)
    source_summary = fields.Char(string="Nguồn kéo từ tầng trên")
    worker_note = fields.Char(string="Ghi chú")

    def _preview_batch_math(self):
        for rec in self:
            bkg = (rec.bom_id._get_batch_kg() if rec.bom_id else 0.0) or (rec.bom_id.product_qty if rec.bom_id else 0.0) or 1.0
            rec.batch_size = bkg
            rec.batch_uom_id = rec.bom_id.product_uom_id.id if rec.bom_id else rec.product_id.uom_id.id
            kg_p = rec.kg_to_produce or 0.0
            rec.batches_theoretical = (kg_p / bkg) if kg_p > 1e-6 else 0.0
            rec.batches_planned = max(1, math.ceil(rec.batches_theoretical)) if kg_p > 1e-6 else 0
            rec.kg_batch_output = rec.batches_planned * bkg
            rec.kg_surplus = max(0.0, rec.kg_batch_output - kg_p)
            rec.batches_remaining = max(0.0, rec.batches_planned - (rec.batches_done or 0.0))

    @api.onchange("bom_id")
    def _onchange_bom_id(self):
        self._preview_batch_math()

    def write(self, vals):
        res = super().write(vals)
        if "bom_id" in vals and not self.env.context.get("skip_plan_recompute"):
            for plan in self.mapped("plan_id"):
                plan._recompute_5_tier_plan(preserve_selections=True)
        return res

    def action_record_done(self):
        """Quick 1-click record remaining batches (or 1 batch) into Worker Log + Plan Stock."""
        WorkerLog = self.env["ngminhat.taycat.plan.worker.log"]
        for rec in self:
            rem_b = max(0.0, (rec.batches_planned or 0.0) - (rec.batches_done or 0.0))
            if rem_b <= 1e-6:
                raise UserError(_("Dòng này đã ghi nhận đủ số mẻ kế hoạch. Nếu làm thêm, hãy thêm dòng ở tab Nhật ký Công nhân."))
            qty_out = rec.plan_id._kg_to_uom(rem_b * (rec.batch_size or 1.0), rec.product_id.uom_id, rec.product_id)
            WorkerLog.create(
                {
                    "plan_id": rec.plan_id.id,
                    "stage_type": "don" if rec.flow_type == "don" else "can_cat_ngay",
                    "product_id": rec.product_id.id,
                    "bom_id": rec.bom_id.id if rec.bom_id else False,
                    "batches_done": rem_b,
                    "qty_produced": qty_out,
                    "sync_stock": True,
                    "note": f"Ghi nhận nhanh {rem_b:g} mẻ",
                }
            )
        return True

    def action_create_mo(self):
        self.ensure_one()
        if self.mrp_production_id:
            return {
                "type": "ir.actions.act_window",
                "res_model": "mrp.production",
                "res_id": self.mrp_production_id.id,
                "view_mode": "form",
            }
        qty_uom = self.plan_id._kg_to_uom(
            self.kg_batch_output or self.kg_to_produce or self.kg_demand,
            self.product_id.uom_id,
            self.product_id,
        )
        if qty_uom <= 0:
            raise UserError(_("Khối lượng dự kiến phải lớn hơn 0 để tạo Lệnh SX (MO)."))
        mo_vals = {
            "product_id": self.product_id.id,
            "product_qty": qty_uom,
            "product_uom_id": self.product_id.uom_id.id,
            "bom_id": self.bom_id.id if self.bom_id else False,
            "origin": self.plan_id.name,
            "ngminhat_taycat_plan_id": self.plan_id.id,
            "company_id": self.plan_id.company_id.id,
        }
        mo = self.env["mrp.production"].create(mo_vals)
        self.with_context(skip_plan_recompute=True).write({"mrp_production_id": mo.id})
        return {
            "type": "ir.actions.act_window",
            "res_model": "mrp.production",
            "res_id": mo.id,
            "view_mode": "form",
        }


class NgminhatTaycatPlanCodacLine(models.Model):
    """Step 3: Pooled Cô đặc pot planning (min 1 batch if any Đòn uses it, 'chuẩn lớn' default)."""

    _name = "ngminhat.taycat.plan.codac.line"
    _description = "Mẻ Cô đặc (Gộp nồi)"
    _order = "sequence, id"

    plan_id = fields.Many2one("ngminhat.taycat.production.plan", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(string="Thứ tự", default=10)
    product_id = fields.Many2one("product.product", string="BTP Cô đặc", required=True)
    product_tmpl_id = fields.Many2one(related="product_id.product_tmpl_id", readonly=True)
    bom_id = fields.Many2one(
        "mrp.bom",
        string="Định mức BOM",
        domain="['|', ('product_id', '=', product_id), '&', ('product_id', '=', False), ('product_tmpl_id', '=', product_tmpl_id)]",
    )
    batch_size = fields.Float(string="Chuẩn 1 mẻ (kg)", digits=(12, 2))
    kg_demand = fields.Float(string="Tổng nhu cầu Đòn (kg)", digits=(12, 2))
    stock_on_hand_kg = fields.Float(string="Tồn sẵn (kg)", digits=(12, 2))
    kg_to_produce = fields.Float(string="Cần cô mới (kg)", digits=(12, 2))
    batches_theoretical = fields.Float(string="Mẻ lý thuyết", digits=(12, 2))
    batches_planned = fields.Float(string="Số mẻ kế hoạch", digits=(12, 0))
    kg_batch_output = fields.Float(string="Tổng thu (kg)", digits=(12, 2))
    kg_surplus = fields.Float(string="Dư dự kiến -> Tồn (kg)", digits=(12, 2))
    batches_done = fields.Float(string="Đã cô (mẻ)", digits=(12, 2), default=0.0)
    qty_actual_produced = fields.Float(string="Thực thu (kg)", digits=(12, 2), default=0.0)
    batches_remaining = fields.Float(string="Mẻ còn lại", digits=(12, 2))
    mrp_production_id = fields.Many2one("mrp.production", string="Lệnh SX (MO)", readonly=True)
    source_summary = fields.Char(string="Kéo từ các mẻ Đòn")
    note = fields.Char(string="Ghi chú")

    @api.onchange("bom_id")
    def _onchange_bom_id(self):
        for rec in self:
            bkg = (rec.bom_id._get_batch_kg() if rec.bom_id else 0.0) or (rec.bom_id.product_qty if rec.bom_id else 0.0) or 1.0
            rec.batch_size = bkg
            kg_p = rec.kg_to_produce or 0.0
            rec.batches_theoretical = (kg_p / bkg) if kg_p > 1e-6 else 0.0
            rec.batches_planned = max(1, math.ceil(rec.batches_theoretical)) if kg_p > 1e-6 else 0
            rec.kg_batch_output = rec.batches_planned * bkg
            rec.kg_surplus = max(0.0, rec.kg_batch_output - kg_p)
            rec.batches_remaining = max(0.0, rec.batches_planned - (rec.batches_done or 0.0))

    def write(self, vals):
        res = super().write(vals)
        if "bom_id" in vals and not self.env.context.get("skip_plan_recompute"):
            for plan in self.mapped("plan_id"):
                plan._recompute_5_tier_plan(preserve_selections=True)
        return res

    def action_record_done(self):
        WorkerLog = self.env["ngminhat.taycat.plan.worker.log"]
        for rec in self:
            rem_b = max(0.0, (rec.batches_planned or 0.0) - (rec.batches_done or 0.0))
            if rem_b <= 1e-6:
                raise UserError(_("Nồi Cô đặc này đã ghi nhận đủ số mẻ kế hoạch."))
            qty_out = rec.plan_id._kg_to_uom(rem_b * (rec.batch_size or 1.0), rec.product_id.uom_id, rec.product_id)
            WorkerLog.create(
                {
                    "plan_id": rec.plan_id.id,
                    "stage_type": "co_dac",
                    "product_id": rec.product_id.id,
                    "bom_id": rec.bom_id.id if rec.bom_id else False,
                    "batches_done": rem_b,
                    "qty_produced": qty_out,
                    "sync_stock": True,
                    "note": f"Ghi nhận nhanh {rem_b:g} mẻ Cô đặc",
                }
            )
        return True

    def action_create_mo(self):
        self.ensure_one()
        if self.mrp_production_id:
            return {
                "type": "ir.actions.act_window",
                "res_model": "mrp.production",
                "res_id": self.mrp_production_id.id,
                "view_mode": "form",
            }
        qty_uom = self.plan_id._kg_to_uom(
            self.kg_batch_output or self.kg_to_produce or self.kg_demand,
            self.product_id.uom_id,
            self.product_id,
        )
        if qty_uom <= 0:
            raise UserError(_("Khối lượng dự kiến phải lớn hơn 0 để tạo Lệnh SX (MO)."))
        mo = self.env["mrp.production"].create(
            {
                "product_id": self.product_id.id,
                "product_qty": qty_uom,
                "product_uom_id": self.product_id.uom_id.id,
                "bom_id": self.bom_id.id if self.bom_id else False,
                "origin": self.plan_id.name,
                "ngminhat_taycat_plan_id": self.plan_id.id,
                "company_id": self.plan_id.company_id.id,
            }
        )
        self.with_context(skip_plan_recompute=True).write({"mrp_production_id": mo.id})
        return {
            "type": "ir.actions.act_window",
            "res_model": "mrp.production",
            "res_id": mo.id,
            "view_mode": "form",
        }


class NgminhatTaycatPlanTierLine(models.Model):
    """Stage tracking along exact factory branches: NVL BTP, Sau cắt, Oval BTP (*B200), Oval TP, Sá, TP từ Sá."""

    _name = "ngminhat.taycat.plan.tier.line"
    _description = "Theo dõi công đoạn theo luồng"
    _order = "sequence, id"

    plan_id = fields.Many2one("ngminhat.taycat.production.plan", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(string="Thứ tự", default=10)
    stage_tier = fields.Selection(
        [
            ("sau_cat", "Sau cắt (Từ Đòn)"),
            ("oval_btp", "Hộp Oval BTP (*B200)"),
            ("oval_tp", "Oval Thành phẩm (Dán nhãn)"),
            ("sa", "Sá (Thành phẩm)"),
            ("tp_from_sa", "Thành phẩm khác (từ Sá)"),
            ("nvl_btp", "NVL BTP (Sơ chế NVL)"),
        ],
        string="Công đoạn",
        required=True,
    )
    product_id = fields.Many2one("product.product", string="Sản phẩm / BTP", required=True)
    uom_id = fields.Many2one("uom.uom", related="product_id.uom_id", string="ĐVT", readonly=True)
    bom_id = fields.Many2one("mrp.bom", string="BOM")
    qty_direct_sale = fields.Float(string="Bán trực tiếp", digits="Product Unit of Measure")
    qty_for_other_tp = fields.Float(string="Đóng SP khác", digits="Product Unit of Measure")
    qty_demand = fields.Float(string="Tổng nhu cầu", digits="Product Unit of Measure")
    kg_demand = fields.Float(string="Quy đổi (kg)", digits=(12, 2))
    stock_on_hand = fields.Float(string="Tồn sẵn", digits="Product Unit of Measure")
    qty_to_produce = fields.Float(string="Cần làm mới", digits="Product Unit of Measure")
    qty_done = fields.Float(string="Đã hoàn thành", digits="Product Unit of Measure", default=0.0)
    qty_remaining = fields.Float(string="Còn lại", digits="Product Unit of Measure")
    source_summary = fields.Char(string="Nguồn nhu cầu")
    note = fields.Char(string="Ghi chú")

    def action_record_done(self):
        WorkerLog = self.env["ngminhat.taycat.plan.worker.log"]
        stage_map = {
            "nvl_btp": "nvl_btp",
            "sau_cat": "cat_don",
            "oval_btp": "oval_btp",
            "oval_tp": "oval_tp",
            "sa": "sa",
            "tp_from_sa": "tp_from_sa",
        }
        for rec in self:
            rem_q = max(0.0, (rec.qty_to_produce or 0.0) - (rec.qty_done or 0.0))
            if rem_q <= 1e-6:
                raise UserError(_("Công đoạn này đã ghi nhận đủ sản lượng kế hoạch."))
            WorkerLog.create(
                {
                    "plan_id": rec.plan_id.id,
                    "stage_type": stage_map.get(rec.stage_tier, "cat_don"),
                    "product_id": rec.product_id.id,
                    "bom_id": rec.bom_id.id if rec.bom_id else False,
                    "batches_done": 0.0,
                    "qty_produced": rem_q,
                    "sync_stock": True,
                    "note": "Ghi nhận nhanh công đoạn",
                }
            )
        return True


class NgminhatTaycatPlanWorkerLog(models.Model):
    """Factory worker execution log matching exact NVL BTP -> Cô đặc -> Đòn -> Sau cắt -> Oval/Sá flow."""

    _name = "ngminhat.taycat.plan.worker.log"
    _description = "Nhật ký sản xuất Công nhân"
    _order = "date desc, id desc"

    plan_id = fields.Many2one("ngminhat.taycat.production.plan", required=True, ondelete="cascade", index=True)
    date = fields.Date(string="Ngày thực hiện", default=fields.Date.context_today, required=True)
    user_id = fields.Many2one("res.users", string="Công nhân / Tổ", default=lambda self: self.env.user)
    stage_type = fields.Selection(
        [
            ("nvl_btp", "2. NVL BTP (Sơ chế)"),
            ("co_dac", "3. Cô đặc"),
            ("don", "4. Đòn / Kẹp"),
            ("can_cat_ngay", "5b. Cán-Cắt Chuối (Cá biệt)"),
            ("cat_don", "5a. Sau cắt (Từ Đòn)"),
            ("oval_btp", "6a. Đóng Hộp Oval BTP (*B200)"),
            ("sa", "6b. Đóng / Cân hàng Sá"),
            ("oval_tp", "7a. Dán nhãn Oval Thành phẩm"),
            ("tp_from_sa", "7b. Đóng Thành phẩm từ Sá"),
        ],
        string="Công đoạn",
        required=True,
        default="don",
    )
    product_id = fields.Many2one("product.product", string="Sản phẩm / BTP", required=True)
    uom_id = fields.Many2one("uom.uom", related="product_id.uom_id", string="ĐVT", readonly=True)
    bom_id = fields.Many2one("mrp.bom", string="BOM áp dụng")
    batches_done = fields.Float(string="Số mẻ đã làm", digits=(12, 2), default=0.0)
    qty_produced = fields.Float(string="Sản lượng thực thu", digits="Product Unit of Measure", default=0.0)
    sync_stock = fields.Boolean(string="Cập nhật tồn KH", default=True)
    stock_synced_qty = fields.Float(string="Đã đồng bộ tồn", digits="Product Unit of Measure", readonly=True, default=0.0)
    consumed_moves_json = fields.Text(string="BTP đã trừ kèm", readonly=True, default="[]")
    note = fields.Char(string="Ghi chú")

    @api.onchange("stage_type", "product_id")
    def _onchange_product_bom(self):
        for rec in self:
            if rec.product_id and not rec.bom_id and rec.plan_id:
                rec.bom_id = rec.plan_id._find_best_bom(rec.product_id)

    @api.onchange("batches_done", "bom_id")
    def _onchange_batches_done(self):
        for rec in self:
            if rec.batches_done and rec.product_id:
                bom = rec.bom_id or (rec.plan_id._find_best_bom(rec.product_id) if rec.plan_id else False)
                batch_kg = (bom._get_batch_kg() if bom else 0.0) or (bom.product_qty if bom else 1.0) or 1.0
                if rec.plan_id:
                    rec.qty_produced = rec.plan_id._kg_to_uom(rec.batches_done * batch_kg, rec.product_id.uom_id, rec.product_id)
                else:
                    rec.qty_produced = rec.batches_done * batch_kg

    def _reverse_stock_sync(self):
        Stock = self.env["ngminhat.taycat.plan.stock"]
        Product = self.env["product.product"]
        for rec in self:
            if abs(rec.stock_synced_qty) > 1e-6:
                Stock.apply_move(
                    rec.product_id,
                    -rec.stock_synced_qty,
                    move_type="produce",
                    plan=rec.plan_id,
                    note=f"Hoàn tác NK CN ({rec.product_id.default_code or rec.product_id.name})",
                )
            try:
                consumed = json.loads(rec.consumed_moves_json or "[]")
            except (TypeError, ValueError):
                consumed = []
            for pid, qty in consumed:
                if abs(qty) > 1e-6:
                    comp = Product.browse(pid).exists()
                    if comp:
                        Stock.apply_move(
                            comp,
                            +qty,
                            move_type="produce",
                            plan=rec.plan_id,
                            note=f"Hoàn tác tiêu hao BTP từ NK CN ({rec.product_id.default_code or rec.product_id.name})",
                        )
            rec.with_context(skip_worker_log_sync=True).write(
                {"stock_synced_qty": 0.0, "consumed_moves_json": "[]"}
            )

    def _apply_stock_sync(self):
        Stock = self.env["ngminhat.taycat.plan.stock"]
        Stage = self.env["ngminhat.taycat.plan.stage"]
        stage_map = Stage.get_category_stage_map()
        parent_roles_map = {
            "nvl_btp": set(),
            "co_dac": {"nvl_btp"},
            "don": {"co_dac", "nvl_btp"},
            "can_cat_ngay": {"co_dac", "nvl_btp"},
            "cat_don": {"don"},
            "oval_btp": {"sau_cat"},
            "oval_tp": {"oval_btp"},
            "sa": {"sau_cat", "don"},
            "tp_from_sa": {"sa", "sau_cat", "don", "finished_oval", "finished"},
        }
        for rec in self:
            rec._reverse_stock_sync()
            if not rec.sync_stock or (rec.qty_produced or 0.0) <= 1e-6:
                continue
            qty_out = rec.qty_produced
            Stock.apply_move(
                rec.product_id,
                qty_out,
                move_type="produce",
                plan=rec.plan_id,
                note=f"NK CN [{rec.stage_type}]: {rec.product_id.default_code or rec.product_id.name}",
            )
            parent_roles = parent_roles_map.get(rec.stage_type, set())
            consumed_list = []
            if parent_roles:
                inputs = rec.plan_id._direct_btp_inputs(
                    rec.product_id,
                    qty_out,
                    uom=rec.product_id.uom_id,
                    bom=rec.bom_id or None,
                    include_roles=parent_roles,
                    stage_map=stage_map,
                )
                for comp, comp_qty in inputs.items():
                    if comp_qty > 1e-6:
                        Stock.apply_move(
                            comp,
                            -comp_qty,
                            move_type="produce",
                            plan=rec.plan_id,
                            note=f"Tiêu hao làm {rec.product_id.default_code or rec.product_id.name}",
                        )
                        consumed_list.append([comp.id, comp_qty])
            rec.with_context(skip_worker_log_sync=True).write(
                {"stock_synced_qty": qty_out, "consumed_moves_json": json.dumps(consumed_list)}
            )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._apply_stock_sync()
        if not self.env.context.get("skip_plan_recompute"):
            for plan in records.mapped("plan_id"):
                plan._recompute_5_tier_plan(preserve_selections=True)
        return records

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("skip_worker_log_sync"):
            return res
        if any(k in vals for k in ("stage_type", "product_id", "bom_id", "batches_done", "qty_produced", "sync_stock")):
            self._apply_stock_sync()
            if not self.env.context.get("skip_plan_recompute"):
                for plan in self.mapped("plan_id"):
                    plan._recompute_5_tier_plan(preserve_selections=True)
        return res

    def unlink(self):
        plans = self.mapped("plan_id")
        self._reverse_stock_sync()
        res = super().unlink()
        if not self.env.context.get("skip_plan_recompute"):
            for plan in plans.exists():
                plan._recompute_5_tier_plan(preserve_selections=True)
        return res


class NgminhatTaycatPlanStageLine(models.Model):
    _name = "ngminhat.taycat.plan.stage.line"
    _description = "Theo dõi BTP các công đoạn (Legacy)"
    _order = "id"

    plan_id = fields.Many2one("ngminhat.taycat.production.plan", required=True, ondelete="cascade", index=True)
    stage_id = fields.Many2one("ngminhat.taycat.plan.stage", string="Công đoạn")
    stage_sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.product", string="BTP / Công đoạn", required=True)
    uom_id = fields.Many2one("uom.uom", related="product_id.uom_id", string="ĐVT", readonly=True)
    qty_planned = fields.Float(string="Nhu cầu kế hoạch", digits="Product Unit of Measure")
    qty_actual = fields.Float(string="Sản lượng thu được thực tế", digits="Product Unit of Measure", default=0.0)
    output_recorded = fields.Boolean(default=False)
    note = fields.Char(string="Ghi chú")


class MrpProductionPlanLink(models.Model):
    _inherit = "mrp.production"

    ngminhat_taycat_plan_id = fields.Many2one(
        "ngminhat.taycat.production.plan",
        string="Từ kế hoạch SX",
        ondelete="set null",
        index=True,
    )
