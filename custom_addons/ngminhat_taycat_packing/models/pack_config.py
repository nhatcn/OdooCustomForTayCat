# -*- coding: utf-8 -*-
import re
from odoo import api, fields, models, _
from odoo.exceptions import AccessError


class NgminhatTaycatPackConfig(models.TransientModel):
    _name = "ngminhat.taycat.pack.config"
    _description = "Cài đặt Cần chuẩn bị từ Sá & Ngoại lệ Đóng hàng"

    sa_category_ids = fields.Many2many(
        "product.category",
        "ngminhat_taycat_pack_cfg_cat_rel",
        "cfg_id",
        "categ_id",
        string="Danh mục sản phẩm Sá",
        help="Mặc định: All / Thành phẩm/ Sá. Các BoM thuộc danh mục này được dùng làm đích quy đổi phần 'Cần chuẩn bị từ Sá'.",
    )
    sa_bom_mode = fields.Selection(
        [
            ("all_in_categ", "Tự động lấy tất cả BoM trong danh mục Sá"),
            ("selected_only", "Chỉ lấy các BoM Sá được tích chọn bên dưới"),
        ],
        string="Cách chọn BoM Sá",
        default="all_in_categ",
        required=True,
    )
    selected_sa_bom_ids = fields.Many2many(
        "mrp.bom",
        "ngminhat_taycat_pack_cfg_sel_bom_rel",
        "cfg_id",
        "bom_id",
        string="Các BoM trong danh mục Sá được chọn",
        domain="[('active', '=', True), ('product_tmpl_id.categ_id', 'child_of', sa_category_ids)]",
    )
    excluded_sa_bom_ids = fields.Many2many(
        "mrp.bom",
        "ngminhat_taycat_pack_cfg_exc_bom_rel",
        "cfg_id",
        "bom_id",
        string="BoM trong danh mục Sá muốn bỏ qua (nếu có)",
        domain="[('active', '=', True), ('product_tmpl_id.categ_id', 'child_of', sa_category_ids)]",
    )
    excluded_sku_codes = fields.Char(
        string="Các mã / đuôi SKU ngoại lệ Sá",
        default="0200, 0201",
        help="Các sản phẩm có mã tham chiếu kết thúc bằng (hoặc chứa *mã / -mã / _mã) các giá trị này sẽ NGOẠI LỆ không tính quy đổi Sá và không yêu cầu nhập lô. Ngăn cách bằng dấu phẩy (VD: 0200, 0201).",
    )
    excluded_product_ids = fields.Many2many(
        "product.product",
        "ngminhat_taycat_pack_cfg_exc_prod_rel",
        "cfg_id",
        "product_id",
        string="Sản phẩm ngoại lệ Sá cụ thể",
        help="Chọn thêm các sản phẩm cụ thể muốn ngoại lệ khỏi phần chuẩn bị từ Sá.",
    )

    @api.model
    def _parse_int_list(self, raw):
        if not raw:
            return []
        return [int(x.strip()) for x in str(raw).split(",") if x.strip().isdigit()]

    @api.model
    def parse_sku_tokens(self, raw_codes):
        if raw_codes is None:
            raw_codes = "0200, 0201"
        tokens = []
        seen = set()
        for part in re.split(r"[,;\n]+", str(raw_codes)):
            tok = part.strip().upper()
            if tok and tok not in seen:
                seen.add(tok)
                tokens.append(tok)
        return tokens

    @api.model
    def match_excluded_sku(self, sku, tokens):
        s = (sku or "").strip().upper()
        if not s or not tokens:
            return False
        for tok in tokens:
            if s == tok or s.endswith(tok) or f"*{tok}" in s or f"-{tok}" in s or f"_{tok}" in s:
                return True
        return False

    @api.model
    def _find_default_sa_categories(self):
        Categ = self.env["product.category"].sudo()
        cats = Categ.search([("complete_name", "ilike", "Thành phẩm/ Sá")])
        if not cats:
            cats = Categ.search([("complete_name", "ilike", "Thành phẩm / Sá")])
        if not cats:
            cats = Categ.search([("name", "=", "Sá")])
        return cats

    @api.model
    def _get_categ_standard_boms(self, categ_ids):
        if not categ_ids:
            return self.env["mrp.bom"].sudo()
        Bom = self.env["mrp.bom"].sudo()
        dom = [("active", "=", True), ("product_tmpl_id.categ_id", "child_of", list(categ_ids))]
        if "is_customer_rnd_bom" in Bom._fields:
            dom.append(("is_customer_rnd_bom", "=", False))
        return Bom.search(dom, order="sequence, id")

    @api.model
    def get_sa_prep_settings(self):
        ICP = self.env["ir.config_parameter"].sudo()
        Categ = self.env["product.category"].sudo()
        Bom = self.env["mrp.bom"].sudo()
        Product = self.env["product.product"].sudo()

        has_saved_cats = ICP.search_count([("key", "=", "ngminhat_taycat_packing.sa_category_ids")]) > 0
        raw_cat_ids = self._parse_int_list(ICP.get_param("ngminhat_taycat_packing.sa_category_ids", ""))
        if has_saved_cats:
            cats = Categ.browse(raw_cat_ids).exists()
        else:
            cats = self._find_default_sa_categories()

        mode = ICP.get_param("ngminhat_taycat_packing.sa_bom_mode", "all_in_categ") or "all_in_categ"
        if mode not in ("all_in_categ", "selected_only"):
            mode = "all_in_categ"

        sel_boms = Bom.browse(self._parse_int_list(ICP.get_param("ngminhat_taycat_packing.selected_sa_bom_ids", ""))).exists().filtered("active")
        exc_boms = Bom.browse(self._parse_int_list(ICP.get_param("ngminhat_taycat_packing.excluded_sa_bom_ids", ""))).exists()

        categ_boms = self._get_categ_standard_boms(cats.ids)
        if mode == "selected_only":
            active_sa_boms = sel_boms
        else:
            active_sa_boms = categ_boms - exc_boms

        allowed_prod_ids = set()
        for b in active_sa_boms:
            if b.product_id:
                allowed_prod_ids.add(b.product_id.id)
            elif b.product_tmpl_id:
                allowed_prod_ids.update(b.product_tmpl_id.product_variant_ids.ids)

        has_saved_codes = ICP.search_count([("key", "=", "ngminhat_taycat_packing.excluded_sku_codes")]) > 0
        raw_codes = ICP.get_param("ngminhat_taycat_packing.excluded_sku_codes", "") if has_saved_codes else "0200, 0201"
        tokens = self.parse_sku_tokens(raw_codes)

        exc_prods = Product.browse(self._parse_int_list(ICP.get_param("ngminhat_taycat_packing.excluded_product_ids", ""))).exists()

        return {
            "sa_category_ids": cats.ids,
            "sa_bom_mode": mode,
            "selected_sa_bom_ids": sel_boms.ids or categ_boms.ids,
            "excluded_sa_bom_ids": exc_boms.ids,
            "allowed_sa_bom_ids": set(active_sa_boms.ids),
            "allowed_sa_product_ids": allowed_prod_ids,
            "excluded_sku_codes": raw_codes,
            "excluded_sku_tokens": tokens,
            "excluded_product_ids": set(exc_prods.ids),
        }

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        cfg = self.get_sa_prep_settings()
        res.update(
            {
                "sa_category_ids": [(6, 0, cfg["sa_category_ids"])],
                "sa_bom_mode": cfg["sa_bom_mode"],
                "selected_sa_bom_ids": [(6, 0, cfg["selected_sa_bom_ids"])],
                "excluded_sa_bom_ids": [(6, 0, cfg["excluded_sa_bom_ids"])],
                "excluded_sku_codes": cfg["excluded_sku_codes"],
                "excluded_product_ids": [(6, 0, list(cfg["excluded_product_ids"]))],
            }
        )
        return res

    @api.onchange("sa_category_ids", "sa_bom_mode")
    def _onchange_sa_category_ids(self):
        if self.sa_bom_mode == "selected_only" and not self.selected_sa_bom_ids and self.sa_category_ids:
            boms = self._get_categ_standard_boms(self.sa_category_ids.ids)
            self.selected_sa_bom_ids = [(6, 0, boms.ids)]

    def action_select_all_categ_boms(self):
        self.ensure_one()
        boms = self._get_categ_standard_boms(self.sa_category_ids.ids)
        self.write({"selected_sa_bom_ids": [(6, 0, boms.ids)]})
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "current",
        }

    def _persist_config(self):
        for rec in self:
            user = self.env.user
            if not (
                user.has_group("base.group_system")
                or user.has_group("ngminhat_taycat_packing.group_packing_manager")
                or user.has_group("ngminhat_taycat_packing.group_packing_admin")
            ):
                raise AccessError(_("Chỉ Quản lý hoặc Admin Đóng hàng mới có quyền lưu cài đặt."))

            ICP = self.env["ir.config_parameter"].sudo()
            ICP.set_param(
                "ngminhat_taycat_packing.sa_category_ids",
                ",".join(str(cid) for cid in rec.sa_category_ids.ids),
            )
            ICP.set_param("ngminhat_taycat_packing.sa_bom_mode", rec.sa_bom_mode)
            ICP.set_param(
                "ngminhat_taycat_packing.selected_sa_bom_ids",
                ",".join(str(bid) for bid in rec.selected_sa_bom_ids.ids),
            )
            ICP.set_param(
                "ngminhat_taycat_packing.excluded_sa_bom_ids",
                ",".join(str(bid) for bid in rec.excluded_sa_bom_ids.ids),
            )
            clean_tokens = self.parse_sku_tokens(rec.excluded_sku_codes or "")
            ICP.set_param("ngminhat_taycat_packing.excluded_sku_codes", ", ".join(clean_tokens))
            ICP.set_param(
                "ngminhat_taycat_packing.excluded_product_ids",
                ",".join(str(pid) for pid in rec.excluded_product_ids.ids),
            )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._persist_config()
        return records

    def write(self, vals):
        res = super().write(vals)
        self._persist_config()
        return res

    def action_save_config(self):
        self.ensure_one()
        self._persist_config()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Cài đặt Đóng hàng"),
                "message": _("Đã lưu cấu hình BoM Sá & mã ngoại lệ thành công."),
                "type": "success",
                "sticky": False,
            },
        }
