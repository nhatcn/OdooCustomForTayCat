# -*- coding: utf-8 -*-
from odoo import api, fields, models

CHANNEL_TAG_SPECS = {
    "tiktok": ("TikTok Shop", 5),
    "shopee": ("Shopee", 2),
}


class ResPartner(models.Model):
    _inherit = "res.partner"

    ecommerce_channel = fields.Selection(
        [
            ("tiktok", "TikTok Shop"),
            ("shopee", "Shopee"),
            ("both", "TikTok & Shopee"),
        ],
        string="Kênh TMĐT",
        index=True,
    )

    @api.model
    def _get_or_create_channel_tag(self, channel):
        tag_name, default_color = CHANNEL_TAG_SPECS[channel]
        Category = self.env["res.partner.category"].sudo().with_context(active_test=False)
        tag = Category.search([("name", "=", tag_name)], limit=1)
        if tag:
            if not tag.active:
                tag.write({"active": True})
            return tag
        return Category.create({"name": tag_name, "color": default_color})

    def _mark_ecommerce_channel(self, channel):
        if not self or channel not in CHANNEL_TAG_SPECS:
            return
        tag = self._get_or_create_channel_tag(channel)
        for partner in self.sudo():
            vals = {}
            cur = partner.ecommerce_channel
            if cur == "both" or (cur and cur != channel):
                new_channel = "both"
            else:
                new_channel = channel
            if cur != new_channel:
                vals["ecommerce_channel"] = new_channel
            if tag.id not in partner.category_id.ids:
                vals["category_id"] = [(4, tag.id)]
            if vals:
                partner.write(vals)

    @api.model
    def _backfill_ecommerce_channel_partners(self):
        tt_tag = self._get_or_create_channel_tag("tiktok")
        sp_tag = self._get_or_create_channel_tag("shopee")
        cr = self.env.cr

        cr.execute(
            """
            WITH partner_channels AS (
                SELECT so.partner_id,
                       BOOL_OR(so.order_type = 'tiktok') AS has_tiktok,
                       BOOL_OR(so.order_type = 'shopee') AS has_shopee
                  FROM sale_order so
                 WHERE so.partner_id IS NOT NULL
                   AND so.order_type IN ('tiktok', 'shopee')
                 GROUP BY so.partner_id
                UNION
                SELECT rp.id AS partner_id,
                       (rp.ref = 'TAYCAT_TIKTOK_CUSTOMER') AS has_tiktok,
                       (rp.ref = 'TAYCAT_SHOPEE_CUSTOMER') AS has_shopee
                  FROM res_partner rp
                 WHERE rp.ref IN ('TAYCAT_TIKTOK_CUSTOMER', 'TAYCAT_SHOPEE_CUSTOMER')
            ),
            agg AS (
                SELECT partner_id,
                       BOOL_OR(has_tiktok) AS has_tiktok,
                       BOOL_OR(has_shopee) AS has_shopee
                  FROM partner_channels
                 GROUP BY partner_id
            ),
            resolved AS (
                SELECT partner_id,
                       CASE
                           WHEN has_tiktok AND has_shopee THEN 'both'
                           WHEN has_tiktok THEN 'tiktok'
                           ELSE 'shopee'
                       END AS channel,
                       has_tiktok,
                       has_shopee
                  FROM agg
            )
            UPDATE res_partner rp
               SET ecommerce_channel = r.channel
              FROM resolved r
             WHERE rp.id = r.partner_id
               AND rp.ecommerce_channel IS DISTINCT FROM r.channel
            """
        )

        rel_field = self._fields["category_id"]
        rel_table = rel_field.relation
        col_partner = rel_field.column1
        col_cat = rel_field.column2

        cr.execute(
            f"""
            INSERT INTO {rel_table} ({col_cat}, {col_partner})
            SELECT %s, rp.id
              FROM res_partner rp
             WHERE rp.ecommerce_channel IN ('tiktok', 'both')
            ON CONFLICT DO NOTHING
            """,
            (tt_tag.id,),
        )
        cr.execute(
            f"""
            INSERT INTO {rel_table} ({col_cat}, {col_partner})
            SELECT %s, rp.id
              FROM res_partner rp
             WHERE rp.ecommerce_channel IN ('shopee', 'both')
            ON CONFLICT DO NOTHING
            """,
            (sp_tag.id,),
        )
        self.env.invalidate_all()
        return True
