/** @odoo-module **/

import { Component, onWillStart, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

function hexToRgba(hex, alpha) {
    const clean = String(hex || "#0c7c3f").replace("#", "");
    const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean;
    const n = parseInt(full, 16);
    if (!Number.isFinite(n)) return `rgba(12, 124, 63, ${alpha})`;
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

export class PurchasePriceChartWidget extends Component {
    static template = "ngminhat_taycat_plm.PurchasePriceChart";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.canvasRef = useRef("priceCanvas");
        this.chart = null;
        this._loadedKey = null;

        this.state = useState({
            loading: true,
            months: 0, // 0 = All, 3, 6, 12
            hiddenVendors: {},
            data: { vendors: [], all_dates: [], kpis: {}, base_uom_name: "", currency_symbol: "₫" },
        });

        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this.loadHistory();
        });

        useEffect(
            () => {
                const key = `${this.props.record.resModel}:${this.props.record.resId}`;
                if (this._loadedKey !== key) {
                    this.loadHistory();
                }
            },
            () => [this.props.record.resModel, this.props.record.resId]
        );

        useEffect(
            () => {
                if (this.canvasRef.el && this.state.data.vendors.length) {
                    this.renderChart();
                } else if (this.chart) {
                    this.chart.destroy();
                    this.chart = null;
                }
            },
            () => [this.state.data, this.canvasRef.el, this.state.hiddenVendors]
        );

        onWillUnmount(() => {
            if (this.chart) {
                this.chart.destroy();
                this.chart = null;
            }
        });
    }

    async setRange(months) {
        this.state.months = months;
        await this.loadHistory(true);
    }

    toggleVendor(partnerId) {
        this.state.hiddenVendors = {
            ...this.state.hiddenVendors,
            [partnerId]: !this.state.hiddenVendors[partnerId],
        };
    }

    showAllVendors() {
        this.state.hiddenVendors = {};
    }

    get hasHiddenVendors() {
        return Object.values(this.state.hiddenVendors).some(Boolean);
    }

    async loadHistory(force = false) {
        const rec = this.props.record;
        const key = `${rec?.resModel || ""}:${rec?.resId || ""}`;
        if (!rec || !rec.resId) {
            this._loadedKey = key;
            this.state.loading = false;
            this.state.data = { vendors: [], all_dates: [], kpis: {}, base_uom_name: "", currency_symbol: "₫" };
            return;
        }
        if (!force && this._loadedKey === key) {
            return;
        }
        this._loadedKey = key;
        this.state.loading = true;
        try {
            const res = await this.orm.call(
                "product.template",
                "get_purchase_price_history",
                [rec.resModel, rec.resId, this.state.months]
            );
            this.state.data = res || { vendors: [], all_dates: [], kpis: {}, base_uom_name: "", currency_symbol: "₫" };
        } catch {
            this.state.data = { vendors: [], all_dates: [], kpis: {}, base_uom_name: "", currency_symbol: "₫" };
        } finally {
            this.state.loading = false;
        }
    }

    formatMoney(val) {
        const num = Number(val || 0);
        const sym = this.state.data.currency_symbol || "₫";
        const s = num.toLocaleString("vi-VN", { maximumFractionDigits: 0 });
        return this.state.data.currency_position === "before" ? `${sym}${s}` : `${s} ${sym}`;
    }

    formatCompactAxis(val) {
        const num = Number(val || 0);
        const abs = Math.abs(num);
        if (abs >= 1e6) return `${(num / 1e6).toFixed(1).replace(/\.0$/, "")} tr`;
        if (abs >= 1e3) return `${(num / 1e3).toFixed(0)}k`;
        return String(Math.round(num));
    }

    formatPct(val) {
        const num = Number(val || 0);
        if (num > 0) return `+${num.toFixed(1)}%`;
        return `${num.toFixed(1)}%`;
    }

    chipStyle(vendor) {
        if (this.state.hiddenVendors[vendor.partner_id]) {
            return "opacity: 0.45;";
        }
        return `border-color: ${hexToRgba(vendor.color, 0.45)}; background-color: ${hexToRgba(vendor.color, 0.08)};`;
    }

    dotStyle(vendor) {
        return `background-color: ${vendor.color};`;
    }

    renderChart() {
        const canvas = this.canvasRef.el;
        if (!canvas || typeof Chart === "undefined") {
            return;
        }
        if (this.chart) {
            this.chart.destroy();
            this.chart = null;
        }

        const dates = this.state.data.all_dates || [];
        const allVendors = this.state.data.vendors || [];
        const visibleVendors = allVendors.filter((v) => !this.state.hiddenVendors[v.partner_id]);
        if (!dates.length || !allVendors.length) {
            return;
        }

        const ctx2d = canvas.getContext("2d");
        const chartH = canvas.parentElement?.clientHeight || 300;
        const labels = dates.map((iso) => {
            const p = iso.split("-");
            return p.length === 3 ? `${p[2]}/${p[1]}/${p[0].slice(2)}` : iso;
        });

        const visiblePrices = [];
        const datasets = visibleVendors.map((v) => {
            const byDate = {};
            for (const pt of v.points) {
                byDate[pt.date] = pt;
                visiblePrices.push(pt.unit_price);
            }
            const grad = ctx2d.createLinearGradient(0, 0, 0, chartH);
            grad.addColorStop(0, hexToRgba(v.color, 0.2));
            grad.addColorStop(1, hexToRgba(v.color, 0.0));

            return {
                label: v.partner_name,
                data: dates.map((d) => (byDate[d] ? byDate[d].unit_price : null)),
                _metaPoints: dates.map((d) => byDate[d] || null),
                borderColor: v.color,
                backgroundColor: grad,
                borderWidth: 2.4,
                tension: 0.32,
                pointRadius: 4.5,
                pointHoverRadius: 7,
                pointBackgroundColor: v.color,
                pointBorderColor: "#ffffff",
                pointBorderWidth: 2,
                pointHoverBackgroundColor: v.color,
                pointHoverBorderColor: "#ffffff",
                pointHoverBorderWidth: 2.5,
                spanGaps: true,
                fill: visibleVendors.length <= 3,
                order: 1,
            };
        });

        // Subtle dashed average reference line
        const avgPrice = Number(this.state.data.kpis?.avg_price || 0);
        if (avgPrice > 0 && dates.length >= 2) {
            visiblePrices.push(avgPrice);
            datasets.push({
                label: `Giá TB (${this.formatMoney(avgPrice)})`,
                data: dates.map(() => avgPrice),
                _metaPoints: [],
                _isAvgLine: true,
                borderColor: "rgba(107, 114, 128, 0.65)",
                borderWidth: 1.4,
                borderDash: [6, 5],
                pointRadius: 0,
                pointHoverRadius: 0,
                fill: false,
                order: 10,
            });
        }

        const minV = visiblePrices.length ? Math.min(...visiblePrices) : 0;
        const maxV = visiblePrices.length ? Math.max(...visiblePrices) : 100;
        const span = Math.max(maxV - minV, maxV * 0.15, 1);
        const suggestedMin = Math.max(0, Math.floor((minV - span * 0.18) / 100) * 100);
        const suggestedMax = Math.ceil((maxV + span * 0.18) / 100) * 100;

        const self = this;
        this.chart = new Chart(canvas, {
            type: "line",
            data: { labels, datasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: { duration: 350 },
                interaction: { mode: "nearest", intersect: true },
                onClick(_ev, elements) {
                    if (!elements.length) return;
                    const el = elements[0];
                    const ds = datasets[el.datasetIndex];
                    if (ds?._isAvgLine) return;
                    const pt = ds?._metaPoints?.[el.index];
                    if (pt?.po_id) {
                        self.actionService.doAction({
                            type: "ir.actions.act_window",
                            res_model: "purchase.order",
                            res_id: pt.po_id,
                            views: [[false, "form"]],
                            target: "current",
                        });
                    }
                },
                plugins: {
                    legend: {
                        display: true,
                        position: "top",
                        align: "start",
                        labels: { boxWidth: 12, usePointStyle: true, font: { size: 11.5 } },
                    },
                    tooltip: {
                        backgroundColor: "rgba(17, 24, 39, 0.94)",
                        titleColor: "#f9fafb",
                        bodyColor: "#e5e7eb",
                        borderColor: "rgba(255, 255, 255, 0.12)",
                        borderWidth: 1,
                        cornerRadius: 8,
                        padding: 12,
                        displayColors: false,
                        titleFont: { size: 12, weight: "bold" },
                        bodyFont: { size: 11.5 },
                        filter(item) {
                            return !datasets[item.datasetIndex]?._isAvgLine;
                        },
                        callbacks: {
                            title(items) {
                                if (!items.length) return "";
                                const ds = datasets[items[0].datasetIndex];
                                const pt = ds?._metaPoints?.[items[0].dataIndex];
                                return pt ? `${pt.vendor_name}` : items[0].label;
                            },
                            label(ctx) {
                                const pt = datasets[ctx.datasetIndex]?._metaPoints?.[ctx.dataIndex];
                                if (!pt) return "";
                                const disc = pt.discount ? ` (CK ${pt.discount}%)` : "";
                                return [
                                    `Đơn: ${pt.po_name} · ${pt.date_label}`,
                                    `Giá / 1 ${pt.base_uom}: ${self.formatMoney(pt.unit_price)}`,
                                    `Gốc: ${pt.orig_price.toLocaleString("vi-VN")} ${pt.currency_symbol} / ${pt.orig_uom}${disc} × ${pt.orig_qty}`,
                                    `↗ Bấm điểm này để mở đơn mua`,
                                ];
                            },
                        },
                    },
                },
                scales: {
                    x: {
                        grid: { display: false },
                        border: { color: "rgba(148, 163, 184, 0.35)" },
                        ticks: {
                            color: "#64748b",
                            font: { size: 11 },
                            maxRotation: 30,
                            autoSkip: true,
                        },
                    },
                    y: {
                        suggestedMin,
                        suggestedMax,
                        border: { display: false },
                        grid: {
                            color: "rgba(148, 163, 184, 0.22)",
                            borderDash: [4, 4],
                        },
                        ticks: {
                            color: "#64748b",
                            font: { size: 11 },
                            padding: 8,
                            callback(val) {
                                return self.formatCompactAxis(val);
                            },
                        },
                    },
                },
            },
        });
    }
}

registry.category("view_widgets").add("ngminhat_taycat_purchase_price_chart", {
    component: PurchasePriceChartWidget,
});
