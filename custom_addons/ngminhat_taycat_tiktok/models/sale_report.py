# -*- coding: utf-8 -*-
import logging
import re

from odoo import models

_logger = logging.getLogger(__name__)

_CHANNEL_REPORT_SPECS = (
    ("TAYCAT_TIKTOK_CUSTOMER", "Khách hàng TikTok Shop"),
    ("TAYCAT_SHOPEE_CUSTOMER", "Khách hàng Shopee"),
)


class SaleReport(models.Model):
    _inherit = "sale.report"

    def _get_channel_report_partner_ids(self):
        """Return (tiktok_partner_id, shopee_partner_id) used solely for grouping sale.report."""
        SaleOrder = self.env["sale.order"]
        if "order_type" not in SaleOrder._fields:
            return None, None

        refs = tuple(ref for ref, _ in _CHANNEL_REPORT_SPECS)
        self.env.cr.execute(
            """
            SELECT ref, MIN(id)
              FROM res_partner
             WHERE ref IN %s
               AND active IS TRUE
             GROUP BY ref
            """,
            (refs,),
        )
        found = dict(self.env.cr.fetchall())

        if len(found) < len(_CHANNEL_REPORT_SPECS):
            for ref_code, display_name in _CHANNEL_REPORT_SPECS:
                if ref_code in found:
                    continue
                try:
                    partner = SaleOrder._get_or_create_channel_partner(ref_code, display_name)
                    if partner:
                        found[ref_code] = partner.id
                except Exception as exc:
                    _logger.warning("Cannot ensure report partner anchor %s: %s", ref_code, exc)

        return found.get("TAYCAT_TIKTOK_CUSTOMER"), found.get("TAYCAT_SHOPEE_CUSTOMER")

    def _get_partner_id_case_expr(self):
        tt_id, sp_id = self._get_channel_report_partner_ids()
        when_clauses = []
        if tt_id:
            when_clauses.append(f"WHEN s.order_type = 'tiktok' THEN {int(tt_id)}")
        if sp_id:
            when_clauses.append(f"WHEN s.order_type = 'shopee' THEN {int(sp_id)}")
        if not when_clauses:
            return None
        return f"(CASE {' '.join(when_clauses)} ELSE s.partner_id END)"

    def _select_sale(self):
        select_ = super()._select_sale()
        if not self._get_partner_id_case_expr():
            return select_
        return re.sub(
            r"\bs\.partner_id\s+AS\s+partner_id\b",
            "partner.id AS partner_id",
            select_,
        )

    def _from_sale(self):
        from_ = super()._from_sale()
        case_expr = self._get_partner_id_case_expr()
        if not case_expr:
            return from_
        return re.sub(
            r"JOIN\s+res_partner\s+partner\s+ON\s+s\.partner_id\s*=\s*partner\.id",
            f"JOIN res_partner partner ON partner.id = {case_expr}",
            from_,
        )

    def _group_by_sale(self):
        group_by_ = super()._group_by_sale()
        if not self._get_partner_id_case_expr():
            return group_by_
        return re.sub(
            r"\bs\.partner_id\b",
            "partner.id",
            group_by_,
        )
