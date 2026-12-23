/** @odoo-module **/

import { useBus, useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { BomOverviewComponent } from "@mrp/components/bom_overview/mrp_bom_overview";
import { BomOverviewLine } from "@mrp/components/bom_overview_line/mrp_bom_overview_line";

function parseFlexibleNumber(raw) {
    if (raw === null || raw === undefined) {
        return NaN;
    }
    const cleaned = String(raw).trim().replace(/\s+/g, "").replace(",", ".");
    if (!cleaned) {
        return NaN;
    }
    return Number(cleaned);
}

patch(BomOverviewComponent.prototype, {
    setup() {
        super.setup(...arguments);
        this.ngminhatPlmNotification = useService("notification");
        useBus(this.env.overviewBus, "scale-from-component", (ev) => {
            this.onScaleFromComponent(ev.detail || {});
        });
    },

    async onScaleFromComponent({ oldQty, newQty, name, uom }) {
        const curBomQty = Number(this.state.bomQuantity || 0);
        if (!curBomQty || !oldQty || oldQty <= 0 || !newQty || newQty <= 0) {
            return;
        }
        const rawNewBomQty = curBomQty * (newQty / oldQty);
        const digits = Math.max(this.state.precision || 2, 4);
        const newBomQty = parseFloat(rawNewBomQty.toFixed(digits));
        if (!Number.isFinite(newBomQty) || newBomQty <= 0) {
            return;
        }
        if (Math.abs(newBomQty - curBomQty) <= 1e-6) {
            return;
        }
        this.state.bomQuantity = newBomQty;
        await this.getBomData();

        const fmt = (v) =>
            Number(v).toLocaleString("vi-VN", {
                maximumFractionDigits: Math.max(this.state.precision || 2, 2),
            });
        const uomSuffix = uom ? ` ${uom}` : "";
        const bomUomSuffix = this.uomName ? ` ${this.uomName}` : "";
        this.ngminhatPlmNotification.add(
            `Đã tính lại định mức theo ${name || "nguyên liệu"}: ${fmt(oldQty)} → ${fmt(newQty)}${uomSuffix} (SL cần SX: ${fmt(newBomQty)}${bomUomSuffix})`,
            { type: "info" }
        );
    },
});

patch(BomOverviewLine.prototype, {
    get isScalableComponent() {
        return (
            Boolean(this.data) &&
            this.data.level > 0 &&
            ["component", "bom"].includes(this.data.type) &&
            Number(this.data.quantity) > 0
        );
    },

    get editableQtyValue() {
        const digits = Math.max(this.precision || 2, 4);
        return parseFloat(Number(this.data.quantity || 0).toFixed(digits));
    },

    onComponentQtyKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.target.blur();
        } else if (ev.key === "Escape") {
            ev.preventDefault();
            ev.target.value = this.editableQtyValue;
            ev.target.blur();
        }
    },

    onComponentQtyChange(ev) {
        const oldQty = Number(this.data.quantity || 0);
        const newQty = parseFlexibleNumber(ev.target.value);
        if (!Number.isFinite(newQty) || newQty <= 0) {
            ev.target.value = this.editableQtyValue;
            return;
        }
        if (Math.abs(newQty - oldQty) <= 1e-6) {
            ev.target.value = this.editableQtyValue;
            return;
        }
        this.env.overviewBus.trigger("scale-from-component", {
            oldQty,
            newQty,
            name: this.data.name || "",
            uom: this.data.uom_name || "",
        });
    },
});
