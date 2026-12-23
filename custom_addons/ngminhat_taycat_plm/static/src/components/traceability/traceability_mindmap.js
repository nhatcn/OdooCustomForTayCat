/** @odoo-module **/

import { useState, useRef } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { TraceabilityReport } from "@stock/client_actions/stock_traceability_report_backend";

const NODE_W = 204;
const NODE_H = 66;
const COL_GAP = 42;
const ROW_GAP = 10;
const PAD_X = 20;
const PAD_Y = 20;

const KIND_STROKE = {
    sale_order: "#71639e",
    delivery: "#0d6efd",
    mo: "#0c7c3f",
    mo_raw: "#15803d",
    receipt: "#0891b2",
    internal: "#64748b",
    adjustment: "#d97706",
    scrap: "#dc2626",
    lot: "#0c7c3f",
    move: "#6b7280",
};

function computeTreeLayout(root) {
    if (!root) {
        return { nodes: [], edges: [], width: 400, height: 240 };
    }

    const nodes = [];
    const edges = [];
    let nextLeafRow = 0;
    let maxCol = 0;

    function place(node, col, parentKey, ancestors) {
        if (col > maxCol) maxCol = col;
        const myAncestors = node.model === "stock.move.line" ? [...ancestors, node.model_id] : [...ancestors];
        const visibleChildren = node.is_expanded && Array.isArray(node.children) ? node.children : [];

        let centerY;
        const childCoords = [];
        if (visibleChildren.length === 0) {
            centerY = PAD_Y + nextLeafRow * (NODE_H + ROW_GAP) + NODE_H / 2;
            nextLeafRow += 1;
        } else {
            for (const ch of visibleChildren) {
                const coord = place(ch, col + 1, node.key, myAncestors);
                childCoords.push({ node: ch, ...coord });
            }
            centerY = (childCoords[0].cy + childCoords[childCoords.length - 1].cy) / 2;
        }

        const x = PAD_X + col * (NODE_W + COL_GAP);
        const y = centerY - NODE_H / 2;

        nodes.push({
            ...node,
            _x: x,
            _y: y,
            _cx: x + NODE_W / 2,
            _cy: centerY,
            _w: NODE_W,
            _h: NODE_H,
            _ancestors: ancestors,
            _ref: node,
            _parentKey: parentKey,
        });

        for (const ch of childCoords) {
            const x1 = x + NODE_W;
            const y1 = centerY;
            const x2 = ch.x;
            const y2 = ch.cy;
            const mx = (x1 + x2) / 2;
            edges.push({
                key: `${node.key}->${ch.node.key}`,
                d: `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`,
                stroke: KIND_STROKE[ch.node.kind] || "#94a3b8",
            });
        }

        return { x, y, cy: centerY };
    }

    place(root, 0, null, []);

    const width = PAD_X * 2 + (maxCol + 1) * NODE_W + maxCol * COL_GAP;
    const height = Math.max(260, PAD_Y * 2 + nextLeafRow * (NODE_H + ROW_GAP) - ROW_GAP);
    return { nodes, edges, width, height };
}

patch(TraceabilityReport.prototype, {
    setup() {
        super.setup(...arguments);
        this.mmNotification = useService("notification");
        this.mmViewportRef = useRef("mmViewport");

        const initialMode = this.props.action.context?.default_view === "mindmap" ? "mindmap" : "table";
        this.mmState = useState({
            viewMode: initialMode, // 'mindmap' | 'table'
            loading: false,
            depth: 3, // default 3 levels; 0 = all
            customDepth: "3",
            root: null,
            stats: { total_nodes: 0, max_depth_seen: 0, truncated: false, applied_depth: 3 },
            zoom: 1,
            panX: 0,
            panY: 0,
            dragging: false,
        });
        this._dragStart = null;
    },

    async onWillStart() {
        await super.onWillStart(...arguments);
        if (this.mmState.viewMode === "mindmap") {
            await this.loadMindmap(this.mmState.depth);
        }
    },

    async setTraceViewMode(mode) {
        this.mmState.viewMode = mode;
        if (mode === "mindmap" && !this.mmState.root) {
            await this.loadMindmap(this.mmState.depth);
        }
    },

    async loadMindmap(depth = 3) {
        this.mmState.loading = true;
        this.mmState.depth = depth;
        if (depth > 0) {
            this.mmState.customDepth = String(depth);
        }
        try {
            const res = await this.orm.call(
                "stock.traceability.report",
                "get_mindmap_tree",
                [this.context, depth]
            );
            this.mmState.root = res?.root || null;
            this.mmState.stats = res?.stats || {
                total_nodes: 0,
                max_depth_seen: 0,
                truncated: false,
                applied_depth: depth,
            };
            this.resetMmView();
            if (this.mmState.stats.max_depth_seen >= 4 || this.mmState.stats.total_nodes > 16) {
                setTimeout(() => this.fitMmToView(0.58), 40);
            }
        } catch (err) {
            this.mmNotification.add(err.message || "Không tải được cây Mind Map truy xuất.", { type: "danger" });
        } finally {
            this.mmState.loading = false;
        }
    },

    async applyCustomDepth() {
        const raw = parseInt(this.mmState.customDepth, 10);
        if (!Number.isFinite(raw) || raw < 1) {
            this.mmNotification.add("Vui lòng nhập số cấp >= 1.", { type: "warning" });
            return;
        }
        const capped = Math.min(raw, 12);
        this.mmState.customDepth = String(capped);
        await this.loadMindmap(capped);
    },

    onCustomDepthKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.applyCustomDepth();
        }
    },

    collapseAllMm() {
        if (!this.mmState.root) return;
        const walk = (n, isRoot = false) => {
            if (!isRoot) n.is_expanded = false;
            if (Array.isArray(n.children)) {
                for (const c of n.children) walk(c, false);
            }
        };
        walk(this.mmState.root, true);
        if (this.mmState.root.children?.length) {
            this.mmState.root.is_expanded = true;
        }
    },

    async toggleMmNode(layoutNode) {
        const node = layoutNode._ref;
        if (!node) return;
        if (node.is_expanded) {
            node.is_expanded = false;
            return;
        }
        if (Array.isArray(node.children) && node.children.length > 0) {
            node.is_expanded = true;
            return;
        }
        if (!node.has_more || node.model !== "stock.move.line") {
            return;
        }
        this.mmState.loading = true;
        try {
            const kids = await this.orm.call(
                "stock.traceability.report",
                "get_mindmap_children",
                [node.model, node.model_id, node.depth, layoutNode._ancestors || []]
            );
            node.children = kids || [];
            node.has_more = false;
            node.is_expanded = node.children.length > 0;
        } catch (err) {
            this.mmNotification.add(err.message || "Không mở rộng được nhánh này.", { type: "danger" });
        } finally {
            this.mmState.loading = false;
        }
    },

    openMmRecord(node) {
        if (!node?.res_model || !node?.res_id) return;
        this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: node.res_model,
            res_id: node.res_id,
            views: [[false, "form"]],
            target: "current",
        });
    },

    openMmLotTrace(node) {
        if (!node?.lot_id) return;
        this.actionService.doAction({
            type: "ir.actions.client",
            tag: "stock_report_generic",
            name: node.lot_name || "Truy xuất Lô",
            context: {
                active_id: node.lot_id,
                active_model: "stock.lot",
                default_view: "mindmap",
                url: "/stock/output_format/stock?active_id=:active_id&active_model=:active_model",
            },
        });
    },

    get mmLayout() {
        return computeTreeLayout(this.mmState.root);
    },

    get mmTransformStyle() {
        return `transform: translate(${this.mmState.panX}px, ${this.mmState.panY}px) scale(${this.mmState.zoom}); transform-origin: 0 0; width: ${this.mmLayout.width}px; height: ${this.mmLayout.height}px;`;
    },

    get mmZoomLabel() {
        return `${Math.round(this.mmState.zoom * 100)}%`;
    },

    zoomMm(delta) {
        const next = Math.min(1.8, Math.max(0.35, Number((this.mmState.zoom + delta).toFixed(2))));
        this.mmState.zoom = next;
    },

    fitMmToView(minZoom = 0.35) {
        const vp = this.mmViewportRef.el;
        if (!vp || !this.mmState.root) return;
        const lay = this.mmLayout;
        const scaleX = (vp.clientWidth - 24) / Math.max(1, lay.width);
        const scaleY = (vp.clientHeight - 24) / Math.max(1, lay.height);
        const zoom = Math.min(1.0, Math.max(minZoom, Number(Math.min(scaleX, scaleY).toFixed(2))));
        this.mmState.zoom = zoom;
        this.mmState.panX = 12;
        this.mmState.panY = 12;
    },

    mmNodeTooltip(n) {
        const parts = [`${n.badge}: ${n.title}`];
        if (n.subtitle) parts.push(`SP: ${n.subtitle}`);
        if (n.qty) parts.push(`SL: ${n.qty}`);
        if (n.lot_name) parts.push(`Lô: ${n.lot_name}`);
        if (n.partner) parts.push(`Đối tác: ${n.partner}`);
        if (n.route) parts.push(`Luồng: ${n.route}`);
        if (n.date) parts.push(`Thời gian: ${n.date}`);
        return parts.join("\n");
    },

    resetMmView() {
        this.mmState.zoom = 1;
        this.mmState.panX = 0;
        this.mmState.panY = 0;
    },

    onMmWheel(ev) {
        if (ev.ctrlKey || ev.metaKey) {
            ev.preventDefault();
            this.zoomMm(ev.deltaY < 0 ? 0.1 : -0.1);
        }
    },

    onMmPointerDown(ev) {
        if (ev.target.closest(".ngminhat_taycat_mm_node") || ev.button !== 0) {
            return;
        }
        this.mmState.dragging = true;
        this._dragStart = {
            x: ev.clientX,
            y: ev.clientY,
            panX: this.mmState.panX,
            panY: this.mmState.panY,
        };
    },

    onMmPointerMove(ev) {
        if (!this.mmState.dragging || !this._dragStart) return;
        this.mmState.panX = this._dragStart.panX + (ev.clientX - this._dragStart.x);
        this.mmState.panY = this._dragStart.panY + (ev.clientY - this._dragStart.y);
    },

    onMmPointerUp() {
        this.mmState.dragging = false;
        this._dragStart = null;
    },

    mmNodeStyle(node) {
        return `left: ${node._x}px; top: ${node._y}px; width: ${node._w}px; height: ${node._h}px;`;
    },

    mmNodeHasToggle(node) {
        return (Array.isArray(node.children) && node.children.length > 0) || Boolean(node.has_more);
    },
});
