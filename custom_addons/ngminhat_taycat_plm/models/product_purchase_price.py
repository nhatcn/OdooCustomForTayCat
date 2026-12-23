# -*- coding: utf-8 -*-
from collections import defaultdict
from datetime import date

from odoo import _, api, fields, models

VENDOR_COLORS = (
    "#0c7c3f",  # Tây Cát Green
    "#0d6efd",  # Blue
    "#d97706",  # Amber
    "#71639e",  # Odoo Purple
    "#dc2626",  # Red
    "#0891b2",  # Cyan
    "#db2777",  # Pink
    "#4b5563",  # Slate
)


def _line_unit_price_in_base_uom(pol, base_uom, target_currency, company, po_date):
    """Return effective unit price for 1 base_uom in target_currency (handles discounts & UoM conversion)."""
    qty = float(pol.product_qty or 0.0)
    subtotal = float(pol.price_subtotal or 0.0)
    if qty <= 0 or subtotal <= 0:
        return 0.0, 0.0
    if pol.product_uom and base_uom and pol.product_uom != base_uom:
        base_qty = pol.product_uom._compute_quantity(qty, base_uom, raise_if_failure=False) or qty
    else:
        base_qty = qty
    if base_qty <= 0:
        return 0.0, 0.0
    unit_price_po_curr = subtotal / base_qty
    po_curr = pol.order_id.currency_id
    if po_curr and target_currency and po_curr != target_currency:
        unit_price = po_curr._convert(unit_price_po_curr, target_currency, company, po_date or fields.Date.today())
    else:
        unit_price = unit_price_po_curr
    return unit_price, base_qty


class ProductSupplierinfoAutoPrice(models.Model):
    _inherit = "product.supplierinfo"

    last_po_unit_price = fields.Float(
        string="Giá mua gần nhất / 1 ĐVT",
        digits="Product Price",
        compute="_compute_po_price_stats",
        help="Tự động lấy từ đơn mua hàng đã xác nhận gần nhất (đã trừ chiết khấu, quy đổi về 1 ĐVT chuẩn của sản phẩm, bỏ qua dòng 0đ).",
    )
    avg_po_unit_price = fields.Float(
        string="Giá TB / 1 ĐVT",
        digits="Product Price",
        compute="_compute_po_price_stats",
        help="Giá trung bình gia quyền trên 1 ĐVT chuẩn từ các đơn mua hàng đã xác nhận.",
    )
    last_po_date = fields.Date(
        string="Ngày mua gần nhất",
        compute="_compute_po_price_stats",
    )
    last_po_id = fields.Many2one(
        "purchase.order",
        string="Đơn mua gần nhất",
        compute="_compute_po_price_stats",
    )
    po_buy_count = fields.Integer(
        string="Số lần mua",
        compute="_compute_po_price_stats",
    )

    def _compute_po_price_stats(self):
        for rec in self:
            rec.last_po_unit_price = 0.0
            rec.avg_po_unit_price = 0.0
            rec.last_po_date = False
            rec.last_po_id = False
            rec.po_buy_count = 0

        valid = self.filtered(lambda r: r.partner_id and (r.product_tmpl_id or r.product_id))
        if not valid:
            return

        tmpl_ids = list({r.product_tmpl_id.id or r.product_id.product_tmpl_id.id for r in valid})
        partner_ids = list({r.partner_id.id for r in valid})
        if not tmpl_ids or not partner_ids:
            return

        pols = self.env["purchase.order.line"].sudo().search(
            [
                ("order_id.state", "in", ("purchase", "done")),
                ("order_id.partner_id", "in", partner_ids),
                ("product_id.product_tmpl_id", "in", tmpl_ids),
                ("display_type", "=", False),
                ("product_qty", ">", 0),
                ("price_subtotal", ">", 0),
            ],
            order="id desc",
        )

        # Group by (partner_id, tmpl_id) and also (partner_id, product_id)
        by_tmpl = defaultdict(list)
        by_prod = defaultdict(list)
        for pol in pols:
            key_t = (pol.order_id.partner_id.id, pol.product_id.product_tmpl_id.id)
            key_p = (pol.order_id.partner_id.id, pol.product_id.id)
            by_tmpl[key_t].append(pol)
            by_prod[key_p].append(pol)

        for rec in valid:
            tmpl = rec.product_tmpl_id or rec.product_id.product_tmpl_id
            lines = by_prod.get((rec.partner_id.id, rec.product_id.id)) if rec.product_id else by_tmpl.get((rec.partner_id.id, tmpl.id))
            if not lines:
                continue

            # Sort strictly by PO confirmation/order date desc, id desc
            lines_sorted = sorted(
                lines,
                key=lambda l: (l.order_id.date_approve or l.order_id.date_order or l.create_date, l.id),
                reverse=True,
            )
            base_uom = tmpl.uom_id
            target_curr = rec.currency_id or rec.company_id.currency_id or self.env.company.currency_id

            latest = lines_sorted[0]
            latest_dt = latest.order_id.date_approve or latest.order_id.date_order
            latest_date = latest_dt.date() if latest_dt else fields.Date.today()
            company = latest.order_id.company_id or self.env.company
            latest_price, _ = _line_unit_price_in_base_uom(latest, base_uom, target_curr, company, latest_date)

            total_val = 0.0
            total_qty = 0.0
            for l in lines_sorted:
                dt = l.order_id.date_approve or l.order_id.date_order
                p_date = dt.date() if dt else fields.Date.today()
                u_price, b_qty = _line_unit_price_in_base_uom(l, base_uom, target_curr, l.order_id.company_id or company, p_date)
                if b_qty > 0 and u_price > 0:
                    total_val += u_price * b_qty
                    total_qty += b_qty

            rec.last_po_unit_price = round(latest_price, 2)
            rec.avg_po_unit_price = round(total_val / total_qty, 2) if total_qty > 0 else 0.0
            rec.last_po_date = latest_date
            rec.last_po_id = latest.order_id.id
            rec.po_buy_count = len(lines_sorted)


class PurchaseOrderSyncSupplierPrice(models.Model):
    _inherit = "purchase.order"

    def button_confirm(self):
        res = super().button_confirm()
        for po in self:
            if po.state not in ("purchase", "done"):
                continue
            po._ngminhat_sync_supplier_prices()
        return res

    def _ngminhat_sync_supplier_prices(self):
        self.ensure_one()
        SupplierInfo = self.env["product.supplierinfo"].sudo()
        po_dt = self.date_approve or self.date_order
        po_date = po_dt.date() if po_dt else fields.Date.today()
        for pol in self.order_line:
            if pol.display_type or not pol.product_id or pol.product_qty <= 0 or pol.price_subtotal <= 0:
                continue
            tmpl = pol.product_id.product_tmpl_id
            seller = SupplierInfo.search(
                [
                    ("partner_id", "=", self.partner_id.id),
                    ("product_tmpl_id", "=", tmpl.id),
                    "|",
                    ("product_id", "=", pol.product_id.id),
                    ("product_id", "=", False),
                    ("company_id", "in", (self.company_id.id, False)),
                ],
                limit=1,
            )
            target_curr = (seller.currency_id if seller else None) or self.company_id.currency_id or self.currency_id
            unit_price_base, _ = _line_unit_price_in_base_uom(pol, tmpl.uom_id, target_curr, self.company_id, po_date)
            if unit_price_base <= 0:
                continue
            if seller:
                # product.supplierinfo.price in Odoo is per seller.product_uom (or tmpl.uom_id)
                seller_uom = seller.product_uom or tmpl.uom_id
                if seller_uom and tmpl.uom_id and seller_uom != tmpl.uom_id:
                    factor = seller_uom._compute_quantity(1.0, tmpl.uom_id, raise_if_failure=False) or 1.0
                    seller_price = unit_price_base * factor
                else:
                    seller_price = unit_price_base
                seller.write({"price": round(seller_price, 4)})
            else:
                SupplierInfo.create(
                    {
                        "partner_id": self.partner_id.id,
                        "product_tmpl_id": tmpl.id,
                        "product_id": pol.product_id.id if tmpl.product_variant_count > 1 else False,
                        "currency_id": target_curr.id,
                        "price": round(unit_price_base, 4),
                        "min_qty": 1.0,
                        "company_id": self.company_id.id,
                    }
                )


class ProductTemplatePurchaseHistory(models.Model):
    _inherit = "product.template"

    def action_sync_supplier_prices_from_po(self):
        self.ensure_one()
        pols = self.env["purchase.order.line"].sudo().search(
            [
                ("order_id.state", "in", ("purchase", "done")),
                ("product_id.product_tmpl_id", "=", self.id),
                ("display_type", "=", False),
                ("product_qty", ">", 0),
                ("price_subtotal", ">", 0),
            ],
            order="id asc",
        )
        seen_orders = pols.mapped("order_id").sorted(
            key=lambda o: (o.date_approve or o.date_order or o.create_date, o.id)
        )
        for po in seen_orders:
            po._ngminhat_sync_supplier_prices()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Đồng bộ giá mua thành công"),
                "message": _("Đã cập nhật giá trên 1 %s từ %s đơn mua đã xác nhận.") % (self.uom_id.name or "ĐVT", len(seen_orders)),
                "type": "success",
                "sticky": False,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    @api.model
    def get_purchase_price_history(self, res_model, res_id, months=0):
        if not res_id:
            return {"vendors": [], "all_dates": [], "kpis": {}}

        if res_model == "product.product":
            product = self.env["product.product"].browse(int(res_id)).exists()
            if not product:
                return {"vendors": [], "all_dates": [], "kpis": {}}
            tmpl = product.product_tmpl_id
            pol_domain = [("product_id", "=", product.id)]
        else:
            tmpl = self.env["product.template"].browse(int(res_id)).exists()
            if not tmpl:
                return {"vendors": [], "all_dates": [], "kpis": {}}
            pol_domain = [("product_id.product_tmpl_id", "=", tmpl.id)]

        domain = pol_domain + [
            ("order_id.state", "in", ("purchase", "done")),
            ("display_type", "=", False),
            ("product_qty", ">", 0),
            ("price_subtotal", ">", 0),
        ]

        months = int(months or 0)
        if months > 0:
            today = fields.Date.today()
            total_m = today.year * 12 + (today.month - 1) - months
            cutoff = date(total_m // 12, (total_m % 12) + 1, 1)
            domain.append(("order_id.date_order", ">=", fields.Datetime.to_datetime(cutoff)))

        pols = self.env["purchase.order.line"].sudo().search(domain)
        pols = pols.sorted(key=lambda l: (l.order_id.date_approve or l.order_id.date_order or l.create_date, l.id))

        base_uom = tmpl.uom_id
        company = tmpl.company_id or self.env.company
        currency = company.currency_id

        vendor_map = {}
        all_points = []
        all_dates_set = set()

        for pol in pols:
            po = pol.order_id
            dt = po.date_approve or po.date_order or pol.create_date
            p_date = dt.date() if dt else fields.Date.today()
            iso_date = p_date.isoformat()
            unit_price, base_qty = _line_unit_price_in_base_uom(pol, base_uom, currency, po.company_id or company, p_date)
            if unit_price <= 0:
                continue

            partner = po.partner_id
            if partner.id not in vendor_map:
                color = VENDOR_COLORS[len(vendor_map) % len(VENDOR_COLORS)]
                vendor_map[partner.id] = {
                    "partner_id": partner.id,
                    "partner_name": partner.name or "NCC không tên",
                    "color": color,
                    "points": [],
                }

            pt = {
                "date": iso_date,
                "date_label": p_date.strftime("%d/%m/%Y"),
                "po_id": po.id,
                "po_name": po.name,
                "unit_price": round(unit_price, 2),
                "orig_price": round(float(pol.price_unit or 0.0), 2),
                "discount": round(float(pol.discount or 0.0), 2),
                "orig_qty": round(float(pol.product_qty or 0.0), 3),
                "orig_uom": pol.product_uom.name or "",
                "base_qty": round(base_qty, 3),
                "base_uom": base_uom.name or "",
                "currency_symbol": po.currency_id.symbol or currency.symbol or "₫",
                "vendor_name": partner.name or "NCC không tên",
            }
            vendor_map[partner.id]["points"].append(pt)
            all_dates_set.add(iso_date)
            all_points.append(pt)

        min_pt = min(all_points, key=lambda p: p["unit_price"]) if all_points else None
        max_pt = max(all_points, key=lambda p: p["unit_price"]) if all_points else None
        latest_pt = all_points[-1] if all_points else None
        avg_price = (sum(p["unit_price"] for p in all_points) / len(all_points)) if all_points else 0.0
        latest_vs_avg_pct = (
            round(((latest_pt["unit_price"] - avg_price) / avg_price) * 100.0, 1)
            if latest_pt and avg_price > 0
            else 0.0
        )

        kpis = {
            "min_price": min_pt["unit_price"] if min_pt else 0.0,
            "min_vendor": min_pt["vendor_name"] if min_pt else "",
            "min_date": min_pt["date_label"] if min_pt else "",
            "max_price": max_pt["unit_price"] if max_pt else 0.0,
            "max_vendor": max_pt["vendor_name"] if max_pt else "",
            "max_date": max_pt["date_label"] if max_pt else "",
            "latest_price": latest_pt["unit_price"] if latest_pt else 0.0,
            "latest_vendor": latest_pt["vendor_name"] if latest_pt else "",
            "latest_date": latest_pt["date_label"] if latest_pt else "",
            "avg_price": round(avg_price, 2),
            "latest_vs_avg_pct": latest_vs_avg_pct,
            "buy_count": len(all_points),
            "vendor_count": len(vendor_map),
        }

        return {
            "product_name": tmpl.name,
            "base_uom_name": base_uom.name or "",
            "currency_symbol": currency.symbol or "₫",
            "currency_position": currency.position or "after",
            "all_dates": sorted(all_dates_set),
            "vendors": list(vendor_map.values()),
            "kpis": kpis,
        }


class ProductProductPurchaseHistory(models.Model):
    _inherit = "product.product"

    def action_sync_supplier_prices_from_po(self):
        self.ensure_one()
        return self.product_tmpl_id.action_sync_supplier_prices_from_po()
