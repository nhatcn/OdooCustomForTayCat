import { Component, onWillStart, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { CheckBox } from "@web/core/checkbox/checkbox";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { Pager } from "@web/core/pager/pager";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const EVENT_TYPE_BADGE = {
    tet: "Tết",
    holiday: "Lễ",
    special: "Đặc biệt",
};

const GROUP_LABELS = {
    partner_product: "Khách hàng × Sản phẩm",
    partner: "Khách hàng",
    product: "Sản phẩm",
    categ: "Nhóm sản phẩm",
    user: "Nhân viên KD",
};

const STATE_LABELS = {
    all: "Tất cả (gồm báo giá)",
    confirmed: "Chỉ đơn đã chốt",
    quotation: "Chỉ báo giá",
};

const METRIC_LABELS = {
    amount: "Doanh thu (chưa thuế)",
    qty: "Số lượng (ĐVT chuẩn)",
};

export class NgminhatTaycatForecastBoard extends Component {
    static template = "ngminhat_taycat_forecast.Board";
    static components = { Layout, Dropdown, DropdownItem, CheckBox, Pager };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");

        this.canvasRef = useRef("chartCanvas");
        this.chart = null;
        this.searchTimer = null;

        this.layoutDisplay = {
            controlPanel: {
                layoutActions: true,
            },
        };

        this.state = useState({
            loading: true,
            activeTab: "matrix", // matrix | chart | events
            heatmap: true,

            options: {
                years: [],
                default_year: new Date().getFullYear(),
                categories: [],
                salespersons: [],
                currency_symbol: "₫",
                currency_position: "after",
                currency_name: "VND",
            },

            filters: {
                year: new Date().getFullYear(),
                group_by: "partner_product",
                metric: "amount",
                state_filter: "all",
                method: "avg",
                growth_percent: 0,
                apply_events: true,
                horizon: 12,
                search_text: "",
                categ_id: "",
                user_id: "",
                sort_by: "total",
                sort_dir: "desc",
                limit: 50,
                offset: 0,
            },

            data: null,
        });

        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this.loadOptions();
            await this.loadData();
        });

        useEffect(
            () => {
                if (this.state.activeTab === "chart" && this.state.data && this.canvasRef.el) {
                    this.renderChart();
                } else if (this.chart) {
                    this.chart.destroy();
                    this.chart = null;
                }
            },
            () => [this.state.activeTab, this.state.data]
        );

        onWillUnmount(() => {
            if (this.chart) {
                this.chart.destroy();
                this.chart = null;
            }
            if (this.searchTimer) {
                clearTimeout(this.searchTimer);
            }
        });
    }

    async loadOptions() {
        try {
            const opts = await this.orm.call(
                "ngminhat.taycat.forecast.report",
                "get_filter_options",
                []
            );
            this.state.options = opts;
            this.state.filters.year = opts.default_year || new Date().getFullYear();
        } catch {
            this.notification.add("Không thể tải danh sách bộ lọc dự báo.", { type: "danger" });
        }
    }

    buildRpcParams() {
        const f = this.state.filters;
        return {
            year: Number(f.year),
            group_by: f.group_by,
            metric: f.metric,
            state_filter: f.state_filter,
            method: f.method,
            growth_percent: Number(f.growth_percent) || 0,
            apply_events: Boolean(f.apply_events),
            horizon: Number(f.horizon),
            search_text: f.search_text || "",
            categ_id: f.categ_id ? Number(f.categ_id) : false,
            user_id: f.user_id ? Number(f.user_id) : false,
            sort_by: f.sort_by,
            sort_dir: f.sort_dir,
            limit: Number(f.limit),
            offset: Number(f.offset) || 0,
        };
    }

    async loadData() {
        this.state.loading = true;
        try {
            const res = await this.orm.call(
                "ngminhat.taycat.forecast.report",
                "get_forecast_dashboard",
                [],
                this.buildRpcParams()
            );
            this.state.data = res;
        } catch {
            this.notification.add("Lỗi khi tải dữ liệu dự báo bán hàng.", { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    // ---------------- Chart.js (Odoo native web.chartjs_lib) ----------------
    renderChart() {
        const canvas = this.canvasRef.el;
        if (!canvas || typeof Chart === "undefined") {
            return;
        }
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }

        const series = (this.state.data && this.state.data.chart_series) || [];
        if (!series.length) {
            return;
        }

        const labels = series.map((s) => s.label);
        const actualValues = series.map((s) => (s.kind === "actual" ? s.value : null));
        const forecastValues = series.map((s) => (s.kind === "forecast" ? s.value : null));
        const prevValues = series.map((s) => (s.kind === "actual" && s.prev_value > 0 ? s.prev_value : null));
        const hasPrev = prevValues.some((v) => v !== null);

        const datasets = [
            {
                type: "bar",
                label: `Thực tế ${this.state.data.meta.year}`,
                data: actualValues,
                backgroundColor: series.map((s) =>
                    s.event_type === "tet"
                        ? "#dc3545"
                        : s.event_type === "holiday"
                        ? "#ffc107"
                        : "#0c7c3f"
                ),
                borderRadius: 4,
                maxBarThickness: 32,
                order: 2,
            },
            {
                type: "bar",
                label: `Dự báo (${this.state.data.meta.horizon}T tới)`,
                data: forecastValues,
                backgroundColor: "rgba(12, 124, 63, 0.25)",
                borderColor: "#0c7c3f",
                borderWidth: 1.5,
                borderRadius: 4,
                maxBarThickness: 32,
                order: 2,
            },
        ];

        if (hasPrev) {
            datasets.push({
                type: "line",
                label: `Cùng kỳ ${this.state.data.meta.prev_year}`,
                data: prevValues,
                borderColor: "#fd7e14",
                backgroundColor: "#fd7e14",
                borderWidth: 2,
                borderDash: [4, 3],
                tension: 0.25,
                pointRadius: 3.5,
                spanGaps: true,
                order: 1,
            });
        }

        const self = this;
        this.chart = new Chart(canvas, {
            type: "bar",
            data: { labels, datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: {
                        position: "top",
                        align: "end",
                        labels: {
                            boxWidth: 12,
                            usePointStyle: true,
                            font: { size: 12 },
                        },
                    },
                    tooltip: {
                        callbacks: {
                            title(items) {
                                if (!items.length) return "";
                                const s = series[items[0].dataIndex];
                                const evTag = s && s.event_name ? ` — ${s.event_name}` : "";
                                return `${s ? s.full_label : ""}${evTag}`;
                            },
                            label(ctx) {
                                const val = ctx.parsed.y;
                                if (val === null || val === undefined) return null;
                                return `${ctx.dataset.label}: ${self.formatCurrency(val, false)}`;
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        stacked: true,
                        grid: { display: false },
                        ticks: { font: { size: 11 } },
                    },
                    y: {
                        beginAtZero: true,
                        grid: { color: "rgba(0,0,0,0.06)" },
                        ticks: {
                            font: { size: 11 },
                            callback(val) {
                                return val === 0 ? "0" : self.formatValue(val, true);
                            },
                        },
                    },
                },
            },
        });
    }

    // ---------------- Handlers ----------------
    setTab(tab) {
        this.state.activeTab = tab;
    }

    async setFilter(field, value) {
        this.state.filters[field] = value;
        if (field !== "offset") {
            this.state.filters.offset = 0;
        }
        await this.loadData();
    }

    onToggleApplyEvents(checked) {
        this.setFilter("apply_events", checked);
    }

    onToggleHeatmap(checked) {
        this.state.heatmap = checked;
    }

    onGrowthInput(ev) {
        const raw = ev.target.value;
        this.state.filters.growth_percent = raw === "" ? 0 : Number(raw);
        if (this.searchTimer) clearTimeout(this.searchTimer);
        this.searchTimer = setTimeout(() => this.loadData(), 350);
    }

    onSearchInput(ev) {
        this.state.filters.search_text = ev.target.value;
        this.state.filters.offset = 0;
        if (this.searchTimer) clearTimeout(this.searchTimer);
        this.searchTimer = setTimeout(() => this.loadData(), 300);
    }

    async clearSearch() {
        this.state.filters.search_text = "";
        this.state.filters.offset = 0;
        await this.loadData();
    }

    async onPagerUpdate({ offset, limit }) {
        this.state.filters.offset = offset;
        this.state.filters.limit = limit;
        await this.loadData();
    }

    async sortBy(col) {
        if (this.state.filters.sort_by === col) {
            this.state.filters.sort_dir = this.state.filters.sort_dir === "desc" ? "asc" : "desc";
        } else {
            this.state.filters.sort_by = col;
            this.state.filters.sort_dir = col === "label" ? "asc" : "desc";
        }
        this.state.filters.offset = 0;
        await this.loadData();
    }

    sortIcon(col) {
        if (this.state.filters.sort_by !== col) {
            return "fa fa-sort text-muted opacity-50";
        }
        return this.state.filters.sort_dir === "asc" ? "fa fa-sort-asc" : "fa fa-sort-desc";
    }

    async openPivotView() {
        await this.actionService.doAction("ngminhat_taycat_forecast.action_ngminhat_taycat_forecast_pivot");
    }

    async openEventsView() {
        await this.actionService.doAction("ngminhat_taycat_forecast.action_ngminhat_taycat_forecast_event");
    }

    async openEventRecord(eventId) {
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "ngminhat.taycat.forecast.event",
            res_id: eventId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async openPartner(partnerId) {
        if (!partnerId) return;
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "res.partner",
            res_id: partnerId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async openProduct(productId) {
        if (!productId) return;
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: "product.product",
            res_id: productId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    exportExcel() {
        const params = encodeURIComponent(JSON.stringify({ ...this.buildRpcParams(), limit: 0, offset: 0 }));
        window.open(`/ngminhat_taycat_forecast/export_xlsx?params=${params}`, "_blank");
    }

    // ---------------- Search Facets ----------------
    get searchFacets() {
        const f = this.state.filters;
        const facets = [
            {
                key: "year",
                icon: "fa fa-calendar",
                label: "Năm",
                value: String(f.year),
                removable: false,
            },
            {
                key: "group_by",
                icon: "fa fa-list",
                label: "Nhóm",
                value: GROUP_LABELS[f.group_by] || f.group_by,
                removable: false,
            },
        ];
        if (f.state_filter !== "all") {
            facets.push({
                key: "state_filter",
                icon: "fa fa-filter",
                label: "Trạng thái",
                value: STATE_LABELS[f.state_filter],
                removable: true,
                onRemove: () => this.setFilter("state_filter", "all"),
            });
        }
        if (f.categ_id) {
            const c = this.state.options.categories.find((x) => x.id === Number(f.categ_id));
            facets.push({
                key: "categ_id",
                icon: "fa fa-filter",
                label: "Nhóm SP",
                value: c ? c.name : `#${f.categ_id}`,
                removable: true,
                onRemove: () => this.setFilter("categ_id", ""),
            });
        }
        if (f.user_id) {
            const u = this.state.options.salespersons.find((x) => x.id === Number(f.user_id));
            facets.push({
                key: "user_id",
                icon: "fa fa-user",
                label: "NVKD",
                value: u ? u.name : `#${f.user_id}`,
                removable: true,
                onRemove: () => this.setFilter("user_id", ""),
            });
        }
        return facets;
    }

    // ---------------- Formatters ----------------
    formatValue(val, compact = false) {
        const num = Number(val || 0);
        const isAmount = this.state.filters.metric === "amount";
        if (num === 0) return "-";
        if (compact) {
            const abs = Math.abs(num);
            if (abs >= 1e9) return `${(num / 1e9).toFixed(2).replace(/\.00$/, "")} tỷ`;
            if (abs >= 1e6) return `${(num / 1e6).toFixed(1).replace(/\.0$/, "")} tr`;
            if (abs >= 1e3) return `${(num / 1e3).toFixed(1).replace(/\.0$/, "")}k`;
        }
        return num.toLocaleString("vi-VN", {
            maximumFractionDigits: isAmount ? 0 : 2,
        });
    }

    formatAmount(val) {
        return Number(val || 0).toLocaleString("vi-VN", { maximumFractionDigits: 0 });
    }

    formatQty(val) {
        return Number(val || 0).toLocaleString("vi-VN", { maximumFractionDigits: 2 });
    }

    formatCurrency(val, compact = false) {
        const isAmount = this.state.filters.metric === "amount";
        const formatted = this.formatValue(val, compact);
        if (formatted === "-") return isAmount ? "0 ₫" : "0";
        if (!isAmount) return formatted;
        const sym = this.state.options.currency_symbol || "₫";
        return this.state.options.currency_position === "before"
            ? `${sym}${formatted}`
            : `${formatted} ${sym}`;
    }

    formatPct(val) {
        const num = Number(val || 0);
        return num > 0 ? `+${num.toFixed(1)}%` : `${num.toFixed(1)}%`;
    }

    formatDateVN(isoDate) {
        if (!isoDate) return "";
        const parts = isoDate.split("-");
        return parts.length === 3 ? `${parts[2]}/${parts[1]}/${parts[0]}` : isoDate;
    }

    eventBadgeShort(eventType) {
        return EVENT_TYPE_BADGE[eventType] || "";
    }

    eventBadgeClass(eventType) {
        if (eventType === "tet") return "text-bg-danger";
        if (eventType === "holiday") return "text-bg-warning";
        if (eventType === "special") return "text-bg-info";
        return "text-bg-secondary";
    }

    monthTooltip(mh) {
        if (!mh.events || !mh.events.length) {
            return `${mh.label}/${this.state.filters.year} · Ngày thường`;
        }
        const lines = mh.events.map((e) => {
            const up = e.uplift_percent ? ` (${e.uplift_percent > 0 ? "+" : ""}${e.uplift_percent}%)` : "";
            return `${e.name}: ${this.formatDateVN(e.date_start)} – ${this.formatDateVN(e.date_end)}${up}`;
        });
        if (mh.uplift_percent) {
            lines.push(`→ Quy đổi theo số ngày trong tháng: ${mh.uplift_percent > 0 ? "+" : ""}${mh.uplift_percent}%`);
        }
        return lines.join("\n");
    }

    cellBgStyle(val, isForecast = false) {
        if (!this.state.heatmap || !this.state.data || !val || val <= 0) {
            return "";
        }
        const maxVal = this.state.data.meta.max_cell || 1;
        const ratio = Math.min(1, Math.pow(val / maxVal, 0.55));
        const alpha = (0.05 + ratio * 0.25).toFixed(2);
        return isForecast
            ? `background-color: rgba(25, 135, 84, ${alpha});`
            : `background-color: rgba(12, 124, 63, ${alpha});`;
    }

    get top10Max() {
        const list = (this.state.data && this.state.data.top_10) || [];
        return list.reduce((acc, it) => Math.max(acc, it.total || 0), 0) || 1;
    }

    top10WidthStyle(val) {
        const pct = Math.max(2, Math.round(((val || 0) / this.top10Max) * 100));
        return `width: ${pct}%;`;
    }

    get groupLabel() {
        return GROUP_LABELS[this.state.filters.group_by] || "Khách hàng × Sản phẩm";
    }

    get metricLabel() {
        return METRIC_LABELS[this.state.filters.metric] || "Doanh thu (chưa thuế)";
    }

    get hasSubColumn() {
        return this.state.filters.group_by === "partner_product" || this.state.filters.group_by === "product";
    }

    get subColumnLabel() {
        return this.state.filters.group_by === "partner_product" ? "Sản phẩm" : "Nhóm sản phẩm";
    }

    get groupOptions() {
        return Object.entries(GROUP_LABELS).map(([key, label]) => ({ key, label }));
    }

    get stateOptions() {
        return Object.entries(STATE_LABELS).map(([key, label]) => ({ key, label }));
    }

    get metricOptions() {
        return Object.entries(METRIC_LABELS).map(([key, label]) => ({ key, label }));
    }
}

registry.category("actions").add("ngminhat_taycat_forecast.board", NgminhatTaycatForecastBoard);
