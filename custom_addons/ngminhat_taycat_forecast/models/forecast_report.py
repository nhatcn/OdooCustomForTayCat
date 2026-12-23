# -*- coding: utf-8 -*-
import calendar
from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

from odoo import api, fields, models, tools

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
VN_TZ_SQL = "Asia/Ho_Chi_Minh"

EVENT_TYPE_LABELS = {
    "normal": "Ngày thường",
    "tet": "Tết Nguyên Đán",
    "holiday": "Lễ lớn",
    "special": "Dịp đặc biệt / Mùa vụ",
}


class NgminhatTaycatForecastReport(models.Model):
    _name = "ngminhat.taycat.forecast.report"
    _description = "Phân tích & Dự báo bán hàng (Odoo ngoài sàn)"
    _auto = False
    _rec_name = "product_id"
    _order = "year desc, month desc, actual_amount desc, forecast_amount desc"

    record_kind = fields.Selection(
        [
            ("actual", "Thực tế"),
            ("forecast", "Dự báo"),
        ],
        string="Loại số liệu",
        readonly=True,
    )
    create_date_vn = fields.Date(string="Ngày tạo đơn (VN)", readonly=True)
    year = fields.Integer(string="Năm", readonly=True, aggregator=None)
    month = fields.Selection(
        [(f"{m:02d}", f"Tháng {m:02d}") for m in range(1, 13)],
        string="Tháng",
        readonly=True,
    )
    year_month = fields.Char(string="Tháng/Năm", readonly=True)
    quarter = fields.Selection(
        [
            ("Q1", "Quý 1"),
            ("Q2", "Quý 2"),
            ("Q3", "Quý 3"),
            ("Q4", "Quý 4"),
        ],
        string="Quý",
        readonly=True,
    )

    order_id = fields.Many2one("sale.order", string="Đơn hàng", readonly=True)
    state = fields.Selection(
        [
            ("draft", "Báo giá"),
            ("sent", "Đã gửi báo giá"),
            ("sale", "Đơn bán hàng"),
            ("done", "Hoàn thành"),
            ("forecast", "Dự báo"),
        ],
        string="Trạng thái",
        readonly=True,
    )
    order_group = fields.Selection(
        [
            ("confirmed", "Đã chốt (Đơn bán)"),
            ("quotation", "Báo giá (Chưa chốt)"),
            ("forecast", "Dự báo"),
        ],
        string="Nhóm trạng thái",
        readonly=True,
    )

    partner_id = fields.Many2one("res.partner", string="Khách hàng", readonly=True)
    commercial_partner_id = fields.Many2one("res.partner", string="Khách hàng gốc", readonly=True)
    user_id = fields.Many2one("res.users", string="Nhân viên KD", readonly=True)
    team_id = fields.Many2one("crm.team", string="Đội kinh doanh", readonly=True)
    product_id = fields.Many2one("product.product", string="Sản phẩm", readonly=True)
    product_tmpl_id = fields.Many2one("product.template", string="Mẫu sản phẩm", readonly=True)
    categ_id = fields.Many2one("product.category", string="Nhóm sản phẩm", readonly=True)
    product_uom = fields.Many2one("uom.uom", string="ĐVT chuẩn", readonly=True)
    company_id = fields.Many2one("res.company", string="Công ty", readonly=True)
    currency_id = fields.Many2one("res.currency", string="Tiền tệ", readonly=True)

    event_id = fields.Many2one("ngminhat.taycat.forecast.event", string="Dịp Lễ / Tết / Đặc biệt", readonly=True)
    event_type = fields.Selection(
        [
            ("normal", "Ngày thường"),
            ("tet", "Tết Nguyên Đán"),
            ("holiday", "Lễ lớn"),
            ("special", "Dịp đặc biệt / Mùa vụ"),
        ],
        string="Loại dịp",
        readonly=True,
    )
    is_event = fields.Boolean(string="Thuộc dịp Lễ/Tết", readonly=True)
    uplift_percent = fields.Float(string="Hệ số Lễ/Tết (%)", readonly=True, aggregator="avg")

    actual_qty = fields.Float(string="SL Thực tế", readonly=True)
    actual_amount = fields.Monetary(string="DT Thực tế (chưa thuế)", currency_field="currency_id", readonly=True)
    forecast_qty = fields.Float(string="SL Dự báo", readonly=True)
    forecast_amount = fields.Monetary(string="DT Dự báo (chưa thuế)", currency_field="currency_id", readonly=True)
    combined_qty = fields.Float(string="SL (Gộp TT+DB)", readonly=True)
    combined_amount = fields.Monetary(string="DT (Gộp TT+DB)", currency_field="currency_id", readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        has_order_type = "order_type" in self.env["sale.order"]._fields
        channel_cond = "COALESCE(so.order_type, 'odoo') = 'odoo'" if has_order_type else "TRUE"

        query = f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                WITH actual_base AS (
                    SELECT
                        sol.id AS line_id,
                        so.id AS order_id,
                        so.state AS state,
                        CASE
                            WHEN so.state IN ('sale', 'done') THEN 'confirmed'
                            ELSE 'quotation'
                        END AS order_group,
                        (so.create_date AT TIME ZONE 'UTC' AT TIME ZONE '{VN_TZ_SQL}')::date AS create_date_vn,
                        so.partner_id AS partner_id,
                        COALESCE(rp.commercial_partner_id, so.partner_id) AS commercial_partner_id,
                        so.user_id AS user_id,
                        so.team_id AS team_id,
                        sol.product_id AS product_id,
                        pt.id AS product_tmpl_id,
                        pt.categ_id AS categ_id,
                        pt.uom_id AS product_uom,
                        so.company_id AS company_id,
                        rc.currency_id AS currency_id,
                        CASE
                            WHEN COALESCE(u.factor, 0) <> 0 AND COALESCE(u2.factor, 0) <> 0
                                THEN (sol.product_uom_qty / u.factor * u2.factor)
                            ELSE sol.product_uom_qty
                        END AS qty_base,
                        (
                            sol.price_subtotal
                            / CASE WHEN COALESCE(so.currency_rate, 0) = 0 THEN 1.0 ELSE so.currency_rate END
                        ) AS amount_untaxed,
                        ev.id AS event_id,
                        COALESCE(ev.event_type, 'normal') AS event_type,
                        (ev.id IS NOT NULL) AS is_event,
                        COALESCE(ev.uplift_percent, 0.0) AS uplift_percent
                    FROM sale_order_line sol
                    JOIN sale_order so ON so.id = sol.order_id
                    JOIN res_company rc ON rc.id = so.company_id
                    LEFT JOIN res_partner rp ON rp.id = so.partner_id
                    JOIN product_product pp ON pp.id = sol.product_id
                    JOIN product_template pt ON pt.id = pp.product_tmpl_id
                    LEFT JOIN uom_uom u ON u.id = sol.product_uom
                    LEFT JOIN uom_uom u2 ON u2.id = pt.uom_id
                    LEFT JOIN LATERAL (
                        SELECT e.id, e.event_type, e.uplift_percent
                        FROM ngminhat_taycat_forecast_event e
                        WHERE e.active IS TRUE
                          AND (so.create_date AT TIME ZONE 'UTC' AT TIME ZONE '{VN_TZ_SQL}')::date
                              BETWEEN e.date_start AND e.date_end
                        ORDER BY e.priority DESC, e.id ASC
                        LIMIT 1
                    ) ev ON TRUE
                    WHERE sol.display_type IS NULL
                      AND sol.product_id IS NOT NULL
                      AND so.state <> 'cancel'
                      AND {channel_cond}
                ),
                month_window AS (
                    SELECT
                        DATE_TRUNC('month', (NOW() AT TIME ZONE '{VN_TZ_SQL}')::date)::date AS current_month_start,
                        (DATE_TRUNC('month', (NOW() AT TIME ZONE '{VN_TZ_SQL}')::date) - INTERVAL '11 months')::date AS start_12m
                ),
                active_months AS (
                    SELECT
                        GREATEST(
                            1.0,
                            LEAST(
                                12.0,
                                (
                                    (EXTRACT(YEAR FROM mw.current_month_start)::int - EXTRACT(YEAR FROM MIN(DATE_TRUNC('month', ab.create_date_vn)::date))::int) * 12
                                    + (EXTRACT(MONTH FROM mw.current_month_start)::int - EXTRACT(MONTH FROM MIN(DATE_TRUNC('month', ab.create_date_vn)::date))::int)
                                    + 1
                                )::numeric
                            )
                        ) AS month_divisor
                    FROM actual_base ab
                    CROSS JOIN month_window mw
                    WHERE ab.create_date_vn >= mw.start_12m
                      AND ab.create_date_vn < (mw.current_month_start + INTERVAL '1 month')::date
                    GROUP BY mw.current_month_start
                ),
                trailing_pairs AS (
                    SELECT
                        ab.company_id,
                        ab.currency_id,
                        ab.partner_id,
                        ab.commercial_partner_id,
                        ab.user_id,
                        ab.team_id,
                        ab.product_id,
                        ab.product_tmpl_id,
                        ab.categ_id,
                        ab.product_uom,
                        SUM(ab.qty_base) / COALESCE(MAX(am.month_divisor), 12.0) AS avg_qty,
                        SUM(ab.amount_untaxed) / COALESCE(MAX(am.month_divisor), 12.0) AS avg_amount
                    FROM actual_base ab
                    CROSS JOIN month_window mw
                    LEFT JOIN active_months am ON TRUE
                    WHERE ab.create_date_vn >= mw.start_12m
                      AND ab.create_date_vn < (mw.current_month_start + INTERVAL '1 month')::date
                    GROUP BY
                        ab.company_id,
                        ab.currency_id,
                        ab.partner_id,
                        ab.commercial_partner_id,
                        ab.user_id,
                        ab.team_id,
                        ab.product_id,
                        ab.product_tmpl_id,
                        ab.categ_id,
                        ab.product_uom
                ),
                future_months AS (
                    SELECT
                        gs.m_idx,
                        (mw.current_month_start + make_interval(months => gs.m_idx))::date AS m_start,
                        (mw.current_month_start + make_interval(months => gs.m_idx + 1) - INTERVAL '1 day')::date AS m_end
                    FROM month_window mw
                    CROSS JOIN generate_series(1, 12) AS gs(m_idx)
                ),
                future_months_daily AS (
                    SELECT
                        fm.m_idx,
                        fm.m_start,
                        fm.m_end,
                        d.day_dt::date AS day_dt,
                        ev.id AS event_id,
                        ev.event_type,
                        ev.priority,
                        COALESCE(ev.uplift_percent, 0.0) AS day_uplift
                    FROM future_months fm
                    CROSS JOIN LATERAL generate_series(fm.m_start, fm.m_end, INTERVAL '1 day') AS d(day_dt)
                    LEFT JOIN LATERAL (
                        SELECT e.id, e.event_type, e.priority, e.uplift_percent
                        FROM ngminhat_taycat_forecast_event e
                        WHERE e.active IS TRUE
                          AND d.day_dt::date BETWEEN e.date_start AND e.date_end
                        ORDER BY e.priority DESC, e.id ASC
                        LIMIT 1
                    ) ev ON TRUE
                ),
                future_months_event AS (
                    SELECT
                        fmd.m_idx,
                        fmd.m_start,
                        fmd.m_end,
                        (ARRAY_AGG(fmd.event_id ORDER BY fmd.priority DESC NULLS LAST, fmd.day_dt ASC) FILTER (WHERE fmd.event_id IS NOT NULL))[1] AS event_id,
                        COALESCE((ARRAY_AGG(fmd.event_type ORDER BY fmd.priority DESC NULLS LAST, fmd.day_dt ASC) FILTER (WHERE fmd.event_id IS NOT NULL))[1], 'normal') AS event_type,
                        BOOL_OR(fmd.event_id IS NOT NULL) AS is_event,
                        ROUND(AVG(fmd.day_uplift)::numeric, 2)::double precision AS uplift_percent
                    FROM future_months_daily fmd
                    GROUP BY fmd.m_idx, fmd.m_start, fmd.m_end
                ),
                actual_rows AS (
                    SELECT
                        ab.line_id::integer AS id,
                        'actual'::varchar AS record_kind,
                        ab.create_date_vn,
                        EXTRACT(YEAR FROM ab.create_date_vn)::integer AS year,
                        LPAD(EXTRACT(MONTH FROM ab.create_date_vn)::integer::text, 2, '0')::varchar AS month,
                        TO_CHAR(ab.create_date_vn, 'YYYY-MM')::varchar AS year_month,
                        ('Q' || EXTRACT(QUARTER FROM ab.create_date_vn)::integer::text)::varchar AS quarter,
                        ab.order_id,
                        ab.state::varchar AS state,
                        ab.order_group::varchar AS order_group,
                        ab.partner_id,
                        ab.commercial_partner_id,
                        ab.user_id,
                        ab.team_id,
                        ab.product_id,
                        ab.product_tmpl_id,
                        ab.categ_id,
                        ab.product_uom,
                        ab.company_id,
                        ab.currency_id,
                        ab.event_id,
                        ab.event_type::varchar AS event_type,
                        ab.is_event,
                        ab.uplift_percent::double precision AS uplift_percent,
                        ab.qty_base::double precision AS actual_qty,
                        ab.amount_untaxed::numeric AS actual_amount,
                        0.0::double precision AS forecast_qty,
                        0.0::numeric AS forecast_amount,
                        ab.qty_base::double precision AS combined_qty,
                        ab.amount_untaxed::numeric AS combined_amount
                    FROM actual_base ab
                ),
                forecast_rows AS (
                    SELECT
                        (1000000000 + ROW_NUMBER() OVER (
                            ORDER BY tp.company_id, tp.partner_id, tp.product_id, tp.user_id, tp.team_id, fme.m_idx
                        ))::integer AS id,
                        'forecast'::varchar AS record_kind,
                        fme.m_start AS create_date_vn,
                        EXTRACT(YEAR FROM fme.m_start)::integer AS year,
                        LPAD(EXTRACT(MONTH FROM fme.m_start)::integer::text, 2, '0')::varchar AS month,
                        TO_CHAR(fme.m_start, 'YYYY-MM')::varchar AS year_month,
                        ('Q' || EXTRACT(QUARTER FROM fme.m_start)::integer::text)::varchar AS quarter,
                        NULL::integer AS order_id,
                        'forecast'::varchar AS state,
                        'forecast'::varchar AS order_group,
                        tp.partner_id,
                        tp.commercial_partner_id,
                        tp.user_id,
                        tp.team_id,
                        tp.product_id,
                        tp.product_tmpl_id,
                        tp.categ_id,
                        tp.product_uom,
                        tp.company_id,
                        tp.currency_id,
                        fme.event_id,
                        fme.event_type::varchar AS event_type,
                        fme.is_event,
                        fme.uplift_percent::double precision AS uplift_percent,
                        0.0::double precision AS actual_qty,
                        0.0::numeric AS actual_amount,
                        ROUND((tp.avg_qty * (1.0 + fme.uplift_percent / 100.0))::numeric, 2)::double precision AS forecast_qty,
                        ROUND((tp.avg_amount * (1.0 + fme.uplift_percent / 100.0))::numeric, 2)::numeric AS forecast_amount,
                        ROUND((tp.avg_qty * (1.0 + fme.uplift_percent / 100.0))::numeric, 2)::double precision AS combined_qty,
                        ROUND((tp.avg_amount * (1.0 + fme.uplift_percent / 100.0))::numeric, 2)::numeric AS combined_amount
                    FROM trailing_pairs tp
                    CROSS JOIN future_months_event fme
                )
                SELECT * FROM actual_rows
                UNION ALL
                SELECT * FROM forecast_rows
            )
        """
        self.env.cr.execute(query)

    # ------------------------------------------------------------------
    # Helper methods for OWL Matrix Dashboard & Excel Export
    # ------------------------------------------------------------------
    @api.model
    def _today_vn(self):
        return datetime.now(VN_TZ).date()

    @api.model
    def _add_months(self, year, month, delta):
        total = (year * 12 + (month - 1)) + delta
        return total // 12, (total % 12) + 1

    @api.model
    def _month_bounds(self, year, month):
        last_day = calendar.monthrange(year, month)[1]
        return date(year, month, 1), date(year, month, last_day)

    @api.model
    def _load_events_map(self, date_from, date_to):
        """Return list of active events overlapping [date_from, date_to], sorted by priority desc."""
        events = self.env["ngminhat.taycat.forecast.event"].search(
            [
                ("active", "=", True),
                ("date_start", "<=", date_to),
                ("date_end", ">=", date_from),
            ],
            order="priority desc, date_start asc, id asc",
        )
        return events

    @api.model
    def _events_for_month(self, events, year, month):
        m_start, m_end = self._month_bounds(year, month)
        matched = [ev for ev in events if ev.date_start <= m_end and ev.date_end >= m_start]
        primary = matched[0] if matched else None
        # Compute day-weighted effective monthly uplift (prevents inflating a full month for a 2-day holiday
        # and avoids double-counting overlapping holiday dates).
        total_days = (m_end - m_start).days + 1
        sum_uplift = 0.0
        for offset in range(total_days):
            cur = date.fromordinal(m_start.toordinal() + offset)
            for ev in matched:
                if ev.date_start <= cur <= ev.date_end:
                    sum_uplift += float(ev.uplift_percent or 0.0)
                    break
        effective_uplift = round(sum_uplift / total_days, 2) if total_days > 0 else 0.0
        return {
            "primary_event_id": primary.id if primary else False,
            "primary_event_name": primary.name if primary else "",
            "primary_event_type": primary.event_type if primary else "normal",
            "uplift_percent": effective_uplift,
            "events": [
                {
                    "id": ev.id,
                    "name": ev.name,
                    "event_type": ev.event_type,
                    "date_start": ev.date_start.isoformat(),
                    "date_end": ev.date_end.isoformat(),
                    "uplift_percent": float(ev.uplift_percent),
                    "priority": ev.priority,
                    "color": ev.color,
                }
                for ev in matched
            ],
        }

    @api.model
    def _match_event_for_date(self, events_sorted, d):
        for ev in events_sorted:
            if ev.date_start <= d <= ev.date_end:
                return ev
        return None

    @api.model
    def _get_available_years(self, company_ids):
        has_order_type = "order_type" in self.env["sale.order"]._fields
        channel_cond = "COALESCE(so.order_type, 'odoo') = 'odoo'" if has_order_type else "TRUE"
        self.env.cr.execute(
            f"""
            SELECT DISTINCT EXTRACT(YEAR FROM (so.create_date AT TIME ZONE 'UTC' AT TIME ZONE %s))::int AS y
            FROM sale_order so
            WHERE so.state <> 'cancel'
              AND {channel_cond}
              AND so.company_id = ANY(%s)
            ORDER BY y DESC
            """,
            (VN_TZ_SQL, company_ids),
        )
        years = [row[0] for row in self.env.cr.fetchall() if row[0]]
        cur_year = self._today_vn().year
        if cur_year not in years:
            years.insert(0, cur_year)
        years = sorted(set(years), reverse=True)
        return years

    @api.model
    def get_filter_options(self):
        company_ids = self.env.companies.ids or [self.env.company.id]
        years = self._get_available_years(company_ids)
        categs = self.env["product.category"].search_read([], ["id", "complete_name"], order="complete_name asc", limit=300)
        users = self.env["res.users"].search_read([("share", "=", False)], ["id", "name"], order="name asc", limit=200)
        return {
            "years": years,
            "default_year": self._today_vn().year,
            "categories": [{"id": c["id"], "name": c["complete_name"]} for c in categs],
            "salespersons": [{"id": u["id"], "name": u["name"]} for u in users],
            "currency_symbol": self.env.company.currency_id.symbol or "₫",
            "currency_position": self.env.company.currency_id.position or "after",
            "currency_name": self.env.company.currency_id.name or "VND",
        }

    @api.model
    def _compute_weighted_monthly_avg(self, values_by_month, active_months):
        """Compute linearly weighted average over active months (more recent month gets higher weight)."""
        if not active_months:
            return 0.0
        total_w = 0.0
        weighted_sum = 0.0
        for idx, m in enumerate(active_months, start=1):
            w = float(idx)
            weighted_sum += values_by_month.get(m, 0.0) * w
            total_w += w
        return weighted_sum / total_w if total_w > 0 else 0.0

    @api.model
    def get_forecast_dashboard(
        self,
        year=None,
        group_by="partner_product",
        metric="amount",
        state_filter="all",
        method="avg",
        growth_percent=0.0,
        apply_events=True,
        horizon=12,
        search_text="",
        categ_id=False,
        user_id=False,
        sort_by="total",
        sort_dir="desc",
        limit=50,
        offset=0,
    ):
        today_vn = self._today_vn()
        year = int(year or today_vn.year)
        prev_year = year - 1
        horizon = int(horizon or 12)
        if horizon not in (3, 6, 12):
            horizon = 12
        growth_percent = float(growth_percent or 0.0)
        growth_factor = 1.0 + growth_percent / 100.0
        apply_events = bool(apply_events)
        metric = "qty" if metric == "qty" else "amount"
        group_by = group_by if group_by in ("partner", "product", "partner_product", "categ", "user") else "partner_product"
        state_filter = state_filter if state_filter in ("all", "confirmed", "quotation") else "all"
        method = method if method in ("avg", "weighted", "yoy") else "avg"
        search_text = (search_text or "").strip().lower()
        limit = int(limit) if limit is not None else 50
        offset = max(0, int(offset or 0))

        company_ids = self.env.companies.ids or [self.env.company.id]
        has_order_type = "order_type" in self.env["sale.order"]._fields
        channel_cond = "COALESCE(so.order_type, 'odoo') = 'odoo'" if has_order_type else "TRUE"

        # Determine forecast starting month:
        # - For current year: next calendar month after today_vn
        # - For past or future selected year: January of year + 1
        if year == today_vn.year:
            fc_start_year, fc_start_month = self._add_months(today_vn.year, today_vn.month, 1)
            elapsed_months = list(range(1, today_vn.month + 1))
        elif year < today_vn.year:
            fc_start_year, fc_start_month = year + 1, 1
            elapsed_months = list(range(1, 13))
        else:
            fc_start_year, fc_start_month = year + 1, 1
            elapsed_months = list(range(1, 13))

        forecast_months_spec = []
        for i in range(horizon):
            fy, fm = self._add_months(fc_start_year, fc_start_month, i)
            forecast_months_spec.append({"year": fy, "month": fm, "key": f"{fy}-{fm:02d}", "label": f"T{fm}/{str(fy)[-2:]}"})

        # Load events covering [prev_year-01-01, last forecast month end]
        last_fc = forecast_months_spec[-1]
        ev_start = date(prev_year, 1, 1)
        ev_end = self._month_bounds(last_fc["year"], last_fc["month"])[1]
        year_end = date(year, 12, 31)
        if ev_end < year_end:
            ev_end = year_end
        events = self._load_events_map(ev_start, ev_end)

        # Build event metadata for selected year T1..T12 and forecast months
        actual_month_headers = []
        for m in range(1, 13):
            meta = self._events_for_month(events, year, m)
            actual_month_headers.append(
                {
                    "month": m,
                    "key": f"{year}-{m:02d}",
                    "label": f"T{m}",
                    "is_current": (year == today_vn.year and m == today_vn.month),
                    "is_future": (year > today_vn.year or (year == today_vn.year and m > today_vn.month)),
                    **meta,
                }
            )

        prev_month_events = {m: self._events_for_month(events, prev_year, m) for m in range(1, 13)}
        # Map of forecast month metadata + whether same solar month in selected year had the same event_type
        forecast_month_headers = []
        for spec in forecast_months_spec:
            meta = self._events_for_month(events, spec["year"], spec["month"])
            # Also compare with selected year's same solar month (for YoY lunar-shift check)
            base_same_meta = actual_month_headers[spec["month"] - 1]
            forecast_month_headers.append(
                {
                    **spec,
                    **meta,
                    "base_same_event_type": base_same_meta["primary_event_type"],
                    "base_same_uplift": base_same_meta["uplift_percent"],
                }
            )

        # Build SQL filter conditions
        conditions = [
            "sol.display_type IS NULL",
            "sol.product_id IS NOT NULL",
            "so.state <> 'cancel'",
            channel_cond,
            "so.company_id = ANY(%s)",
            f"EXTRACT(YEAR FROM (so.create_date AT TIME ZONE 'UTC' AT TIME ZONE '{VN_TZ_SQL}'))::int IN (%s, %s)",
        ]
        params = [company_ids, prev_year, year]

        if state_filter == "confirmed":
            conditions.append("so.state IN ('sale', 'done')")
        elif state_filter == "quotation":
            conditions.append("so.state IN ('draft', 'sent')")

        if categ_id:
            conditions.append("pt.categ_id = %s")
            params.append(int(categ_id))
        if user_id:
            conditions.append("so.user_id = %s")
            params.append(int(user_id))

        where_sql = " AND ".join(conditions)

        # Fetch daily-aggregated lines for both prev_year and year (fast & exact for event analysis)
        self.env.cr.execute(
            f"""
            SELECT
                (so.create_date AT TIME ZONE 'UTC' AT TIME ZONE '{VN_TZ_SQL}')::date AS create_date_vn,
                so.id AS order_id,
                so.state AS state,
                so.partner_id AS partner_id,
                COALESCE(rp.name, 'Không rõ KH') AS partner_name,
                sol.product_id AS product_id,
                COALESCE(pp.default_code, '') AS product_code,
                COALESCE(pt.name->>'vi_VN', pt.name->>'en_US', '') AS product_name,
                pt.categ_id AS categ_id,
                COALESCE(pc.complete_name, 'Không phân nhóm') AS categ_name,
                so.user_id AS user_id,
                COALESCE(ur.name, 'Chưa gán NVKD') AS user_name,
                COALESCE(u2.name->>'vi_VN', u2.name->>'en_US', '') AS uom_name,
                CASE
                    WHEN COALESCE(u.factor, 0) <> 0 AND COALESCE(u2.factor, 0) <> 0
                        THEN (sol.product_uom_qty / u.factor * u2.factor)
                    ELSE sol.product_uom_qty
                END AS qty_base,
                (
                    sol.price_subtotal
                    / CASE WHEN COALESCE(so.currency_rate, 0) = 0 THEN 1.0 ELSE so.currency_rate END
                ) AS amount_untaxed
            FROM sale_order_line sol
            JOIN sale_order so ON so.id = sol.order_id
            LEFT JOIN res_partner rp ON rp.id = so.partner_id
            JOIN product_product pp ON pp.id = sol.product_id
            JOIN product_template pt ON pt.id = pp.product_tmpl_id
            LEFT JOIN product_category pc ON pc.id = pt.categ_id
            LEFT JOIN res_users ru ON ru.id = so.user_id
            LEFT JOIN res_partner ur ON ur.id = ru.partner_id
            LEFT JOIN uom_uom u ON u.id = sol.product_uom
            LEFT JOIN uom_uom u2 ON u2.id = pt.uom_id
            WHERE {where_sql}
            """,
            params,
        )
        raw_rows = self.env.cr.dictfetchall()

        # Pre-index events by priority desc for fast Python matching
        events_year = [ev for ev in events if ev.date_start <= date(year, 12, 31) and ev.date_end >= date(year, 1, 1)]
        events_year_sorted = sorted(events_year, key=lambda e: (-e.priority, e.date_start, e.id))

        # Group accumulators
        groups = {}
        order_ids_year = set()
        order_ids_quotation = set()
        order_ids_confirmed = set()
        monthly_totals = {m: 0.0 for m in range(1, 13)}
        monthly_totals_prev = {m: 0.0 for m in range(1, 13)}
        monthly_totals_qty = {m: 0.0 for m in range(1, 13)}
        monthly_totals_amt = {m: 0.0 for m in range(1, 13)}

        # Event impact tracking for selected year
        event_stats = {}
        for ev in events_year:
            event_stats[ev.id] = {
                "id": ev.id,
                "name": ev.name,
                "event_type": ev.event_type,
                "event_type_label": EVENT_TYPE_LABELS.get(ev.event_type, ev.event_type),
                "date_start": ev.date_start.isoformat(),
                "date_end": ev.date_end.isoformat(),
                "duration_days": ev.duration_days,
                "uplift_percent": float(ev.uplift_percent),
                "color": ev.color,
                "order_ids": set(),
                "qty": 0.0,
                "amount": 0.0,
            }
        normal_days_order_ids = set()
        normal_qty = 0.0
        normal_amount = 0.0
        event_total_qty = 0.0
        event_total_amount = 0.0

        # Track unique event days in selected year (clipped to year bounds)
        event_day_set = set()
        for ev in events_year:
            ds = max(ev.date_start, date(year, 1, 1))
            de = min(ev.date_end, date(year, 12, 31))
            cur = ds
            while cur <= de:
                if year < today_vn.year or cur <= today_vn:
                    event_day_set.add(cur)
                cur = date.fromordinal(cur.toordinal() + 1)

        elapsed_end = today_vn if year == today_vn.year else date(year, 12, 31)
        total_elapsed_days = max(1, (elapsed_end - date(year, 1, 1)).days + 1) if year <= today_vn.year else 365
        normal_elapsed_days = max(1, total_elapsed_days - len(event_day_set))

        def make_group_key_label(r):
            if group_by == "partner":
                return (r["partner_id"] or 0,), r["partner_name"], "", ""
            if group_by == "product":
                code = f"[{r['product_code']}] " if r["product_code"] else ""
                return (r["product_id"] or 0,), f"{code}{r['product_name']}", r["categ_name"], r["uom_name"]
            if group_by == "categ":
                return (r["categ_id"] or 0,), r["categ_name"], "", ""
            if group_by == "user":
                return (r["user_id"] or 0,), r["user_name"], "", ""
            # partner_product
            code = f"[{r['product_code']}] " if r["product_code"] else ""
            return (
                (r["partner_id"] or 0, r["product_id"] or 0),
                r["partner_name"],
                f"{code}{r['product_name']}",
                r["uom_name"],
            )

        for r in raw_rows:
            d = r["create_date_vn"]
            if not d:
                continue
            r_year = d.year
            r_month = d.month
            qty = float(r["qty_base"] or 0.0)
            amt = float(r["amount_untaxed"] or 0.0)
            val = qty if metric == "qty" else amt

            gkey, primary_label, secondary_label, uom_label = make_group_key_label(r)
            if search_text:
                haystack = f"{primary_label} {secondary_label} {r['partner_name']} {r['product_name']} {r['product_code']} {r['categ_name']} {r['user_name']}".lower()
                if search_text not in haystack:
                    continue

            if gkey not in groups:
                groups[gkey] = {
                    "key": "_".join(str(x) for x in gkey),
                    "label": primary_label,
                    "sublabel": secondary_label,
                    "uom": uom_label,
                    "partner_id": r["partner_id"] if group_by in ("partner", "partner_product") else False,
                    "product_id": r["product_id"] if group_by in ("product", "partner_product") else False,
                    "months": {m: 0.0 for m in range(1, 13)},
                    "prev_months": {m: 0.0 for m in range(1, 13)},
                    "months_qty": {m: 0.0 for m in range(1, 13)},
                    "months_amt": {m: 0.0 for m in range(1, 13)},
                    "order_ids": set(),
                }

            g = groups[gkey]
            if r_year == year:
                g["months"][r_month] += val
                g["months_qty"][r_month] += qty
                g["months_amt"][r_month] += amt
                g["order_ids"].add(r["order_id"])

                monthly_totals[r_month] += val
                monthly_totals_qty[r_month] += qty
                monthly_totals_amt[r_month] += amt
                order_ids_year.add(r["order_id"])
                if r["state"] in ("sale", "done"):
                    order_ids_confirmed.add(r["order_id"])
                else:
                    order_ids_quotation.add(r["order_id"])

                ev = self._match_event_for_date(events_year_sorted, d)
                if ev and ev.id in event_stats:
                    st = event_stats[ev.id]
                    st["order_ids"].add(r["order_id"])
                    st["qty"] += qty
                    st["amount"] += amt
                    event_total_qty += qty
                    event_total_amount += amt
                else:
                    normal_days_order_ids.add(r["order_id"])
                    normal_qty += qty
                    normal_amount += amt
            elif r_year == prev_year:
                g["prev_months"][r_month] += val
                monthly_totals_prev[r_month] += val

        # Determine active denominator months (avoid dividing by empty future months in current year)
        active_denom_months = elapsed_months if elapsed_months else list(range(1, 13))
        if year == today_vn.year:
            # Count up to current month (or at least 1)
            divisor = max(1, len(active_denom_months))
        else:
            # For past year: count months up to 12
            divisor = 12

        # Compute rows & forecast per group
        rows = []
        forecast_col_totals = [0.0] * len(forecast_month_headers)
        grand_actual_total = 0.0
        grand_avg_monthly = 0.0
        grand_forecast_total = 0.0

        for g in groups.values():
            total_year = sum(g["months"].values())
            prev_total_year = sum(g["prev_months"].values())
            avg_simple = total_year / divisor if divisor else 0.0
            avg_weighted = self._compute_weighted_monthly_avg(g["months"], active_denom_months)
            base_avg = avg_weighted if method == "weighted" else avg_simple

            # If a group only had orders in prev_year and zero in current year, fall back to prev_year avg for YoY
            prev_avg = prev_total_year / 12.0 if prev_total_year else 0.0

            fc_values = []
            for idx, fm_info in enumerate(forecast_month_headers):
                m_num = fm_info["month"]
                uplift = fm_info["uplift_percent"] if apply_events else 0.0

                if method == "yoy":
                    # Use the exact same solar month from the reference year (including 0 for intermittent SKU/customers)
                    # so totals stay 100% consistent across all group_by dimensions (no artificial inflation).
                    if fm_info["year"] == year + 1 and total_year > 0:
                        base_val = g["months"][m_num]
                        delta_uplift = (fm_info["uplift_percent"] - fm_info["base_same_uplift"]) if apply_events else 0.0
                        f_val = base_val * growth_factor * max(0.0, 1.0 + delta_uplift / 100.0)
                    elif prev_total_year > 0:
                        base_val = g["prev_months"][m_num]
                        prev_uplift = prev_month_events[m_num]["uplift_percent"]
                        delta_uplift = (fm_info["uplift_percent"] - prev_uplift) if apply_events else 0.0
                        f_val = base_val * growth_factor * max(0.0, 1.0 + delta_uplift / 100.0)
                    else:
                        fallback_base = base_avg if base_avg > 0 else prev_avg
                        f_val = fallback_base * growth_factor * max(0.0, 1.0 + uplift / 100.0)
                else:
                    fallback_base = base_avg if base_avg > 0 else prev_avg
                    f_val = fallback_base * growth_factor * max(0.0, 1.0 + uplift / 100.0)

                f_val = max(0.0, round(f_val, 2))
                fc_values.append(f_val)
                forecast_col_totals[idx] += f_val

            fc_total = round(sum(fc_values), 2)
            # Compare forecast total vs annualized actual baseline for same horizon
            baseline_for_horizon = avg_simple * horizon if avg_simple > 0 else (prev_avg * horizon)
            vs_pct = round(((fc_total - baseline_for_horizon) / baseline_for_horizon) * 100.0, 1) if baseline_for_horizon > 0 else 0.0

            # Skip completely empty rows (only prev_year data with zero forecast)
            if total_year == 0 and fc_total == 0:
                continue

            grand_actual_total += total_year
            grand_avg_monthly += avg_simple
            grand_forecast_total += fc_total

            rows.append(
                {
                    "key": g["key"],
                    "label": g["label"],
                    "sublabel": g["sublabel"],
                    "uom": g["uom"],
                    "partner_id": g["partner_id"],
                    "product_id": g["product_id"],
                    "order_count": len(g["order_ids"]),
                    "months": [round(g["months"][m], 2) for m in range(1, 13)],
                    "total": round(total_year, 2),
                    "avg": round(avg_simple, 2),
                    "avg_weighted": round(avg_weighted, 2),
                    "forecast": fc_values,
                    "forecast_total": fc_total,
                    "vs_pct": vs_pct,
                }
            )

        # Sorting
        reverse = sort_dir != "asc"
        if sort_by == "label":
            rows.sort(key=lambda x: (x["label"] or "").lower(), reverse=reverse)
        elif sort_by == "avg":
            rows.sort(key=lambda x: x["avg"], reverse=reverse)
        elif sort_by == "forecast_total":
            rows.sort(key=lambda x: x["forecast_total"], reverse=reverse)
        elif sort_by == "vs_pct":
            rows.sort(key=lambda x: x["vs_pct"], reverse=reverse)
        elif sort_by == "order_count":
            rows.sort(key=lambda x: x["order_count"], reverse=reverse)
        elif sort_by.startswith("m") and sort_by[1:].isdigit():
            mi = int(sort_by[1:]) - 1
            if 0 <= mi < 12:
                rows.sort(key=lambda x: x["months"][mi], reverse=reverse)
            else:
                rows.sort(key=lambda x: x["total"], reverse=True)
        elif sort_by.startswith("f") and sort_by[1:].isdigit():
            fi = int(sort_by[1:])
            if 0 <= fi < len(forecast_month_headers):
                rows.sort(key=lambda x: x["forecast"][fi], reverse=reverse)
            else:
                rows.sort(key=lambda x: x["forecast_total"], reverse=True)
        else:
            rows.sort(key=lambda x: x["total"], reverse=reverse)

        total_rows_count = len(rows)
        top_10 = [
            {
                "label": r["label"] if not r["sublabel"] else f"{r['label']} · {r['sublabel']}",
                "total": r["total"],
                "forecast_total": r["forecast_total"],
                "uom": r["uom"],
            }
            for r in sorted(rows, key=lambda x: x["total"], reverse=True)[:10]
        ]

        display_rows = rows[offset : offset + limit] if limit and limit > 0 else rows

        # Compute max cell value for heatmap shading
        max_cell = 0.0
        for r in display_rows:
            for v in r["months"]:
                if v > max_cell:
                    max_cell = v
            for v in r["forecast"]:
                if v > max_cell:
                    max_cell = v

        # Event impact summary table
        normal_daily_avg = (normal_qty if metric == "qty" else normal_amount) / normal_elapsed_days
        event_impact_rows = []
        for st in sorted(event_stats.values(), key=lambda e: e["date_start"]):
            ev_val = st["qty"] if metric == "qty" else st["amount"]
            days_in_ev = max(1, st["duration_days"])
            daily_avg = ev_val / days_in_ev
            actual_impact_pct = (
                round(((daily_avg - normal_daily_avg) / normal_daily_avg) * 100.0, 1)
                if normal_daily_avg > 0 and ev_val > 0
                else 0.0
            )
            event_impact_rows.append(
                {
                    "id": st["id"],
                    "name": st["name"],
                    "event_type": st["event_type"],
                    "event_type_label": st["event_type_label"],
                    "date_start": st["date_start"],
                    "date_end": st["date_end"],
                    "duration_days": st["duration_days"],
                    "order_count": len(st["order_ids"]),
                    "qty": round(st["qty"], 2),
                    "amount": round(st["amount"], 2),
                    "daily_avg": round(daily_avg, 2),
                    "normal_daily_avg": round(normal_daily_avg, 2),
                    "actual_impact_pct": actual_impact_pct,
                    "uplift_percent": st["uplift_percent"],
                    "color": st["color"],
                }
            )

        event_share_val = event_total_qty if metric == "qty" else event_total_amount
        event_share_pct = round((event_share_val / grand_actual_total) * 100.0, 1) if grand_actual_total > 0 else 0.0

        grand_baseline_horizon = grand_avg_monthly * horizon
        grand_vs_pct = (
            round(((grand_forecast_total - grand_baseline_horizon) / grand_baseline_horizon) * 100.0, 1)
            if grand_baseline_horizon > 0
            else 0.0
        )

        # Build chart series (12 actual months + horizon forecast months)
        chart_series = []
        for idx, mh in enumerate(actual_month_headers):
            m = mh["month"]
            chart_series.append(
                {
                    "label": f"T{m}",
                    "full_label": f"Tháng {m:02d}/{year}",
                    "kind": "actual",
                    "value": round(monthly_totals[m], 2),
                    "prev_value": round(monthly_totals_prev[m], 2),
                    "event_name": mh["primary_event_name"],
                    "event_type": mh["primary_event_type"],
                    "uplift_percent": mh["uplift_percent"],
                }
            )
        for idx, fh in enumerate(forecast_month_headers):
            chart_series.append(
                {
                    "label": fh["label"],
                    "full_label": f"Dự báo T{fh['month']:02d}/{fh['year']}",
                    "kind": "forecast",
                    "value": round(forecast_col_totals[idx], 2),
                    "prev_value": 0.0,
                    "event_name": fh["primary_event_name"],
                    "event_type": fh["primary_event_type"],
                    "uplift_percent": fh["uplift_percent"],
                }
            )

        return {
            "meta": {
                "year": year,
                "prev_year": prev_year,
                "today_vn": today_vn.isoformat(),
                "divisor": divisor,
                "group_by": group_by,
                "metric": metric,
                "state_filter": state_filter,
                "method": method,
                "growth_percent": growth_percent,
                "apply_events": apply_events,
                "horizon": horizon,
                "total_rows_count": total_rows_count,
                "displayed_rows_count": len(display_rows),
                "max_cell": round(max_cell, 2),
                "currency_symbol": self.env.company.currency_id.symbol or "₫",
                "currency_position": self.env.company.currency_id.position or "after",
            },
            "kpis": {
                "actual_total": round(grand_actual_total, 2),
                "avg_monthly": round(grand_avg_monthly, 2),
                "forecast_total": round(grand_forecast_total, 2),
                "forecast_vs_pct": grand_vs_pct,
                "order_count": len(order_ids_year),
                "confirmed_order_count": len(order_ids_confirmed),
                "quotation_order_count": len(order_ids_quotation),
                "event_share_pct": event_share_pct,
                "event_total": round(event_share_val, 2),
                "normal_daily_avg": round(normal_daily_avg, 2),
                "normal_days": normal_elapsed_days,
                "event_days": len(event_day_set),
                "row_count": total_rows_count,
            },
            "actual_months": actual_month_headers,
            "forecast_months": forecast_month_headers,
            "totals": {
                "months": [round(monthly_totals[m], 2) for m in range(1, 13)],
                "total": round(grand_actual_total, 2),
                "avg": round(grand_avg_monthly, 2),
                "forecast": [round(v, 2) for v in forecast_col_totals],
                "forecast_total": round(grand_forecast_total, 2),
                "vs_pct": grand_vs_pct,
            },
            "rows": display_rows,
            "top_10": top_10,
            "chart_series": chart_series,
            "event_impact": event_impact_rows,
        }
