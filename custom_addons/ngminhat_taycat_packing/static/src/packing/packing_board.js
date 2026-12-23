/** @odoo-module **/

import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const SRC_LABELS = { odoo: "Odoo", shopee: "Shopee", tiktok: "TikTok" };
const LOT_HIST_KEY = "tc_lot_hist_v1";
const BOARD_CACHE_KEY = "tc_pack_board_v4";
const DEFAULT_EXCLUDED_SKU_TOKENS = ["0200", "0201"];

const FRUIT_8_KEYS = [
    { id: "dieu", name: "Chuối cuộn hạt điều sá", short: "điều", match: /hạt điều|chd/i },
    { id: "dau", name: "Chuối cuộn đậu phộng sá", short: "đậu", match: /đậu phộng|cdp/i },
    { id: "sr", name: "Chuối cuộn sầu riêng sá", short: "SR", match: /sầu riêng|csr/i },
    { id: "me_me", name: "Chuối cuộn hạt mè sá", short: "mè", match: /hạt mè|chm/i },
    { id: "khom", name: "Khóm cuộn sá", short: "khóm", match: /khóm cuộn|khc/i },
    { id: "me", name: "Me cuộn sá", short: "me", match: /me cuộn(?!.*hạt điều)|mep/i },
    { id: "mc", name: "Mãng cầu cuộn sá", short: "MC", match: /mãng cầu cuộn|mcc/i },
    { id: "xoai", name: "Xoài cuộn sá", short: "xoài", match: /xoài cuộn(?!.*(muối ớt|chanh dây|cam))|xoo/i },
];

function getTodayKey() {
    try {
        return new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Ho_Chi_Minh",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
        }).format(new Date());
    } catch {
        const d = new Date();
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    }
}

function getDateKeyFromMs(ts) {
    if (!ts) return "";
    try {
        return new Intl.DateTimeFormat("en-CA", {
            timeZone: "Asia/Ho_Chi_Minh",
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
        }).format(new Date(ts));
    } catch {
        return "";
    }
}

function fmtDateKey(dateKey) {
    if (!dateKey || !/^\d{4}-\d{2}-\d{2}$/.test(dateKey)) return dateKey || "";
    const [y, m, d] = dateKey.split("-");
    return `${d}/${m}/${y}`;
}

function timeAgo(ts) {
    if (!ts) return "";
    const diffMin = Math.floor((Date.now() - ts) / 60000);
    if (diffMin < 1) return "Vừa xong";
    if (diffMin < 60) return `${diffMin} phút trước`;
    const diffH = Math.floor(diffMin / 60);
    if (diffH < 24) return `${diffH} giờ trước`;
    const diffD = Math.floor(diffH / 24);
    if (diffD < 7) return `${diffD} ngày trước`;
    return new Date(ts).toLocaleDateString("vi-VN");
}

function fmtCreatedDate(ts) {
    if (!ts) return "";
    try {
        return new Intl.DateTimeFormat("vi-VN", {
            timeZone: "Asia/Ho_Chi_Minh",
            day: "2-digit",
            month: "2-digit",
            year: "numeric",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
        }).format(new Date(ts));
    } catch {
        return timeAgo(ts);
    }
}

function fmtCurrency(amount, curr) {
    if (!amount) return "";
    const num = Math.round(amount).toLocaleString("vi-VN");
    return `${num} ${curr === "VND" || !curr ? "đ" : curr}`;
}

function fmtQty(n) {
    const val = Number(n || 0);
    if (Number.isInteger(val)) return String(val);
    return val.toFixed(3).replace(/\.?0+$/, "");
}

function fmtAmountWithUom(qty, uom) {
    const q = fmtQty(qty);
    const u = String(uom || "").trim();
    return u ? `${q} ${u}` : q;
}

function matchExcludedSkuTokens(sku, tokens = DEFAULT_EXCLUDED_SKU_TOKENS) {
    const s = String(sku || "").trim().toUpperCase();
    if (!s || !Array.isArray(tokens)) return false;
    return tokens.some((raw) => {
        const tok = String(raw || "").trim().toUpperCase();
        if (!tok) return false;
        return (
            s === tok ||
            s.endsWith(tok) ||
            s.includes(`*${tok}`) ||
            s.includes(`-${tok}`) ||
            s.includes(`_${tok}`)
        );
    });
}

function skuPrefix(sku, tokens = DEFAULT_EXCLUDED_SKU_TOKENS) {
    if (matchExcludedSkuTokens(sku, tokens)) return null;
    const s = String(sku || "").trim().toUpperCase();
    return s ? s.slice(0, 3) : null;
}

function loadLotHist() {
    try {
        return JSON.parse(localStorage.getItem(LOT_HIST_KEY) || "{}");
    } catch {
        return {};
    }
}

function saveLotHistEntry(sku, lot, tokens = DEFAULT_EXCLUDED_SKU_TOKENS) {
    const p = skuPrefix(sku, tokens);
    const v = String(lot || "").trim();
    if (!p || !v) return;
    const h = loadLotHist();
    const arr = (h[p] || []).filter((x) => x !== v);
    arr.unshift(v);
    h[p] = arr.slice(0, 12);
    try {
        localStorage.setItem(LOT_HIST_KEY, JSON.stringify(h));
    } catch {
        // ignore storage quota errors
    }
}

function loadBoardCache() {
    try {
        const raw = localStorage.getItem(BOARD_CACHE_KEY);
        if (!raw) return null;
        const parsed = JSON.parse(raw);
        if (!parsed || !Array.isArray(parsed.orders)) return null;
        return parsed;
    } catch {
        return null;
    }
}

function saveBoardCache(res) {
    try {
        if (!res || !Array.isArray(res.orders)) return;
        const payload = {
            ts: Date.now(),
            user: res.user || null,
            today: res.today || "",
            sa_catalog: res.sa_catalog || {},
            pack_settings: res.pack_settings || null,
            orders: res.orders.slice(0, 300),
            pickups: Array.isArray(res.pickups) ? res.pickups.slice(0, 60) : [],
        };
        localStorage.setItem(BOARD_CACHE_KEY, JSON.stringify(payload));
    } catch {
        // ignore storage quota errors
    }
}

function playBeep(urgent = false) {
    try {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return;
        const ctx = new Ctx();
        const now = ctx.currentTime;
        const freqs = urgent ? [980, 740, 1080] : [880, 780];
        freqs.forEach((freq, idx) => {
            const offset = idx * 0.16;
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.type = urgent ? "triangle" : "sine";
            osc.frequency.value = freq;
            gain.gain.setValueAtTime(urgent ? 0.24 : 0.2, now + offset);
            gain.gain.exponentialRampToValueAtTime(0.01, now + offset + 0.13);
            osc.start(now + offset);
            osc.stop(now + offset + 0.14);
        });
    } catch {
        // ignore audio restriction errors
    }
}

const ALERT_PREFS_KEY = "taycat_pack_alert_prefs_v1";

function loadAlertPrefs() {
    try {
        const raw = localStorage.getItem(ALERT_PREFS_KEY);
        if (raw) {
            const parsed = JSON.parse(raw);
            return {
                pushEnabled: parsed.pushEnabled !== false,
                voiceEnabled: parsed.voiceEnabled !== false,
            };
        }
    } catch {
        // ignore storage errors
    }
    return { pushEnabled: true, voiceEnabled: true };
}

function saveAlertPrefs(prefs) {
    try {
        localStorage.setItem(ALERT_PREFS_KEY, JSON.stringify(prefs));
    } catch {
        // ignore storage errors
    }
}

function orderItemsSignature(order) {
    const items = Array.isArray(order?.items) ? order.items : [];
    return items
        .map((it) => `${it.product_id || it.id}:${Number(it.qty || 0).toFixed(4)}:${it.uom || ""}`)
        .sort()
        .join("|");
}

function buildOrderDiffSpeech(oldItems, newItems) {
    const mapItems = (list) => {
        const m = new Map();
        for (const it of list || []) {
            const key = it.product_id || it.id;
            const prev = m.get(key);
            if (prev) {
                prev.qty += Number(it.qty || 0);
            } else {
                m.set(key, { name: it.name || "", qty: Number(it.qty || 0), uom: it.uom || "" });
            }
        }
        return m;
    };
    const b = mapItems(oldItems);
    const a = mapItems(newItems);
    const parts = [];
    for (const [k, av] of a.entries()) {
        const bv = b.get(k);
        if (!bv) {
            parts.push(`Thêm ${av.qty} ${av.name}`);
        } else if (Math.abs(bv.qty - av.qty) > 1e-6) {
            parts.push(`Sửa ${av.name} từ ${bv.qty} thành ${av.qty}`);
        }
    }
    for (const [k, bv] of b.entries()) {
        if (!a.has(k)) {
            parts.push(`Bớt ${bv.qty} ${bv.name}`);
        }
    }
    if (!parts.length) return "";
    return parts.slice(0, 3).join(", ") + (parts.length > 3 ? ` và ${parts.length - 3} sản phẩm khác` : "");
}

function pickVietnameseVoice() {
    try {
        const voices = window.speechSynthesis?.getVoices?.() || [];
        return (
            voices.find((v) => /^vi([-_]|$)/i.test(v.lang)) ||
            voices.find((v) => /viet/i.test(v.name || "")) ||
            null
        );
    } catch {
        return null;
    }
}

export class NgminhatTaycatPackingBoard extends Component {
    static template = "ngminhat_taycat_packing.Board";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        this.packAlerts = useService("ngminhat_taycat_packing_alerts");

        this.state = useState({
            loading: true,
            refreshing: false,
            user: null,
            orders: [],
            saCatalog: {},
            packSettings: {
                excluded_sku_tokens: [...DEFAULT_EXCLUDED_SKU_TOKENS],
                excluded_product_ids: [],
                excluded_label: "0200, 0201",
            },
            pickups: [],
            today: getTodayKey(),
            tab: "open", // 'open' | 'done'
            filter: "all", // 'all' | 'odoo' | 'shopee' | 'tiktok'
            dateFilter: "all", // 'all' | 'today' | 'yesterday' | '7d'
            deliverTodayOnly: false,
            q: "",
            mobileSearchOpen: false,
            mobileView: "orders", // 'orders' | 'sum'
            prepMode: "sa", // 'sa' | 'product'
            selectedIds: [],
            openOrderId: null,
            packerNoteDraft: "",
            noteEditing: false,
            // Batch lot modal
            batchLotOpen: false,
            batchLotMap: {},
            // MIX 8 modal
            mixOpen: false,
            mixDate: getTodayKey(),
            mixLots: {},
            mixExact: false,
            mixHistory: [],
            // Shipper pickup modal
            pickupOpen: false,
            pickupTab: "create",
            pickupDate: getTodayKey(),
            pickupChannel: "all",
            pickupNote: "",
            pickupOrderIds: [],
            pickupFilterDate: "today",
        });

        this._pollTimer = null;

        useBus(this.env.bus, "TAYCAT_PACK:ALERT_REFRESH", () => {
            const activeTag = document.activeElement?.tagName;
            if (activeTag !== "INPUT" && activeTag !== "TEXTAREA") {
                this.loadData(true);
            }
        });

        onWillStart(() => {
            const cached = loadBoardCache();
            if (cached) {
                if (cached.user) this.state.user = cached.user;
                if (cached.today) this.state.today = cached.today;
                if (cached.sa_catalog) this.state.saCatalog = cached.sa_catalog;
                if (cached.pack_settings) this.state.packSettings = cached.pack_settings;
                this.state.orders = cached.orders;
                if (Array.isArray(cached.pickups)) this.state.pickups = cached.pickups;
                this.state.loading = false;
            }
        });

        onMounted(() => {
            document.body.classList.add("tc_in_packing_app");
            this.loadData(false);
            this._pollTimer = setInterval(() => {
                const activeTag = document.activeElement?.tagName;
                if (activeTag !== "INPUT" && activeTag !== "TEXTAREA" && !this.state.openOrderId) {
                    this.loadData(true);
                }
            }, 30000);
        });

        onWillUnmount(() => {
            document.body.classList.remove("tc_in_packing_app");
            if (this._pollTimer) {
                clearInterval(this._pollTimer);
                this._pollTimer = null;
            }
        });
    }

    async loadData(silent = false) {
        if (!silent) this.state.refreshing = true;
        try {
            const res = await this.orm.call("sale.order", "get_packing_board_data", []);
            if (res?.user) this.state.user = res.user;
            if (res?.today) this.state.today = res.today;
            if (res?.sa_catalog) this.state.saCatalog = res.sa_catalog;
            if (res?.pack_settings) this.state.packSettings = res.pack_settings;
            if (Array.isArray(res?.orders)) {
                this.state.orders = res.orders;
                if (this.state.openOrderId && !res.orders.find((o) => o.id === this.state.openOrderId)) {
                    this.state.openOrderId = null;
                }
            }
            if (Array.isArray(res?.pickups)) {
                this.state.pickups = res.pickups;
            }
            saveBoardCache(res);
        } catch (err) {
            if (!silent) {
                this.notification.add(err.message || "Không tải được dữ liệu đơn hàng từ Odoo.", { type: "danger" });
            }
        } finally {
            this.state.loading = false;
            if (!silent) this.state.refreshing = false;
        }
    }

    // ---- Alert controls (delegated to global ngminhat_taycat_packing_alerts service) ----
    async togglePushAlerts() {
        await this.packAlerts.togglePush();
    }

    toggleVoiceAlerts() {
        this.packAlerts.toggleVoice();
    }

    async sendTestNotification() {
        try {
            const res = await this.orm.call(
                "ngminhat.taycat.pack.notification",
                "send_test_notification",
                []
            );
            this.notification.add(
                "Đã phát thông báo test tới tất cả thiết bị đang mở Odoo (có quyền Đóng hàng).",
                { type: "success" }
            );
            if (res?.id) {
                setTimeout(() => this.packAlerts.triggerPollSoon(), 600);
            }
        } catch (err) {
            this.notification.add(err.message || "Không gửi được thông báo test.", { type: "danger" });
        }
    }

    async ackOrderUpdate(order, ev) {
        if (ev) ev.stopPropagation();
        try {
            await this.orm.call("sale.order", "packing_ack_update", [[order.id]]);
            order.updated_at = null;
            order.update_summary = "";
            this.notification.add("Đã đánh dấu đã xem cập nhật đơn.", { type: "success" });
        } catch (err) {
            this.notification.add(err.message || "Không thể xóa cảnh báo cập nhật.", { type: "danger" });
        }
    }

    // ---- Computed getters ----
    get isAdmin() {
        return this.state.user?.role === "admin";
    }
    get isManagerOrAdmin() {
        return this.state.user?.role === "admin" || this.state.user?.role === "manager";
    }
    get todayKey() {
        return this.state.today || getTodayKey();
    }
    get openCount() {
        return this.state.orders.filter((o) => o.status === "open").length;
    }
    get doneCount() {
        return this.state.orders.filter((o) => o.status === "done").length;
    }
    get todayPickupCount() {
        const tk = this.todayKey;
        return this.state.pickups.filter((p) => p.pickup_date === tk).length;
    }

    _matchDateFilter(ts, mode) {
        if (mode === "all" || !ts) return true;
        const today = this.todayKey;
        const k = getDateKeyFromMs(ts);
        if (mode === "today") return k === today;
        if (mode === "yesterday") {
            const d = new Date();
            d.setDate(d.getDate() - 1);
            return k === getDateKeyFromMs(d.getTime());
        }
        if (mode === "7d") {
            return Date.now() - ts <= 7 * 86400000;
        }
        return true;
    }

    _matchSourceFilter(o, filter) {
        if (filter === "all") return true;
        return o.source === filter;
    }

    _matchQueryFilter(o, q) {
        if (!q) return true;
        const hay = [
            o.label,
            o.customer,
            o.phone,
            o.note,
            o.packer_note,
            ...(o.items || []).map((i) => `${i.sku} ${i.name} ${i.lot}`),
        ]
            .join(" ")
            .toLowerCase();
        return hay.includes(q);
    }

    isDeliverToday(o) {
        return Boolean(o?.deliver_today_date && o.deliver_today_date === this.todayKey);
    }

    isOverdueDeliverDate(o) {
        return Boolean(
            o?.deliver_today_date &&
            o.deliver_today_date < this.todayKey &&
            o.status === "open" &&
            !o.is_cancelled
        );
    }

    get deliverTodayCount() {
        return this.state.orders.filter(
            (o) => o.status === this.state.tab && !o.is_cancelled && this.isDeliverToday(o)
        ).length;
    }

    get filteredOrders() {
        const q = this.state.q.trim().toLowerCase();
        return this.state.orders
            .filter((o) => o.status === this.state.tab)
            .filter((o) => !this.state.deliverTodayOnly || this.isDeliverToday(o))
            .filter((o) => this._matchSourceFilter(o, this.state.filter))
            .filter((o) => this._matchDateFilter(o.created_at, this.state.dateFilter))
            .filter((o) => this._matchQueryFilter(o, q))
            .sort((a, b) => {
                if (this.state.tab === "open") {
                    if (Boolean(b.is_cancelled) !== Boolean(a.is_cancelled)) return b.is_cancelled ? 1 : -1;
                    if (Boolean(b.reminded_at) !== Boolean(a.reminded_at)) return b.reminded_at ? 1 : -1;
                    const bToday = this.isDeliverToday(b);
                    const aToday = this.isDeliverToday(a);
                    if (bToday !== aToday) return bToday ? 1 : -1;
                    if (Boolean(b.priority) !== Boolean(a.priority)) return b.priority ? 1 : -1;
                    return (b.created_at || 0) - (a.created_at || 0);
                }
                return (b.done_at || b.created_at || 0) - (a.done_at || a.created_at || 0);
            });
    }

    get visibleCancelledOrders() {
        return this.filteredOrders.filter((o) => o.is_cancelled);
    }

    get selectedCancelledOrders() {
        const sel = new Set(this.state.selectedIds);
        return this.state.orders.filter((o) => sel.has(o.id) && o.is_cancelled);
    }

    get selectedPackableCount() {
        const sel = new Set(this.state.selectedIds);
        return this.state.orders.filter((o) => sel.has(o.id) && !o.is_cancelled && o.status === "open").length;
    }

    get activeFilterLabel() {
        return SRC_LABELS[this.state.filter] || "Tất cả";
    }

    get sourceCounts() {
        const base = this.state.orders
            .filter((o) => o.status === this.state.tab)
            .filter((o) => this._matchDateFilter(o.created_at, this.state.dateFilter));
        return {
            all: base.length,
            odoo: base.filter((o) => o.source === "odoo").length,
            shopee: base.filter((o) => o.source === "shopee").length,
            tiktok: base.filter((o) => o.source === "tiktok").length,
        };
    }

    isItemSaExcluded(item) {
        if (!item) return false;
        if (typeof item.sa_excluded === "boolean") {
            return item.sa_excluded;
        }
        const catalogInfo = item.sa_key ? this.state.saCatalog?.[item.sa_key] : null;
        if (catalogInfo && typeof catalogInfo.excluded === "boolean") {
            return catalogInfo.excluded;
        }
        const excPids = this.state.packSettings?.excluded_product_ids || [];
        if (item.product_id && excPids.includes(item.product_id)) {
            return true;
        }
        const tokens = this.state.packSettings?.excluded_sku_tokens ?? DEFAULT_EXCLUDED_SKU_TOKENS;
        return matchExcludedSkuTokens(item.sku, tokens);
    }

    openPackConfig() {
        this.actionService.doAction("ngminhat_taycat_packing.action_ngminhat_taycat_pack_config");
    }

    /**
     * "Cần chuẩn bị" strictly resolves from configured BoMs in "Thành phẩm / Sá",
     * while separating configured excluded SKUs/products (e.g. 0200/0201) and non-Sá items.
     */
    get prepSummary() {
        const selSet = new Set(this.state.selectedIds);
        const hasSelection = selSet.size > 0;
        const q = this.state.q.trim().toLowerCase();
        const prepOrders = hasSelection
            ? this.state.orders.filter((o) => selSet.has(o.id) && o.status === "open" && !o.is_cancelled)
            : this.state.orders
                  .filter((o) => o.status === "open" && !o.is_cancelled)
                  .filter((o) => this._matchSourceFilter(o, this.state.filter))
                  .filter((o) => this._matchDateFilter(o.created_at, this.state.dateFilter))
                  .filter((o) => this._matchQueryFilter(o, q));

        const saMap = new Map();
        const prodMap = new Map();
        const excludedMap = new Map();
        const nonSaMap = new Map();

        for (const o of prepOrders) {
            for (const i of o.items || []) {
                if (i.done) continue;
                const qty = Number(i.qty || 0);
                if (qty <= 0) continue;
                const sku = String(i.sku || "").trim().toUpperCase();
                const uom = String(i.uom || "").trim();
                const pKey = `${sku ? `SKU:${sku}` : `NAME:${String(i.name || "").trim().toLowerCase()}`}|UOM:${uom.toLowerCase()}`;

                if (this.isItemSaExcluded(i)) {
                    const ex = excludedMap.get(pKey) || { name: i.name, sku: i.sku || "", uom, qty: 0, orders: new Set() };
                    ex.qty += qty;
                    ex.orders.add(o.id);
                    excludedMap.set(pKey, ex);
                    continue;
                }

                const pEntry = prodMap.get(pKey) || { name: i.name, sku: i.sku || "", uom, qty: 0, orders: new Set() };
                pEntry.qty += qty;
                pEntry.orders.add(o.id);
                prodMap.set(pKey, pEntry);

                const saParts = Array.isArray(i.sa_parts)
                    ? i.sa_parts
                    : i.sa_key
                      ? this.state.saCatalog?.[i.sa_key]?.parts
                      : null;

                if (Array.isArray(saParts) && saParts.length > 0) {
                    for (const part of saParts) {
                        const partUom = String(part.uom || "").trim();
                        const sKey = `${part.sku ? `SKU:${part.sku}` : `NAME:${part.name}`}|UOM:${partUom.toLowerCase()}`;
                        let row = saMap.get(sKey);
                        if (!row) {
                            row = {
                                id: sKey,
                                sku: part.sku || "",
                                name: part.name,
                                short: part.short || "",
                                qty: 0,
                                uom: partUom,
                                isWeight: Boolean(part.is_weight),
                                orders: new Set(),
                            };
                            saMap.set(sKey, row);
                        }
                        row.qty += Number(part.qty || 0) * qty;
                        row.orders.add(o.id);
                    }
                } else {
                    const ns = nonSaMap.get(pKey) || { name: i.name, sku: i.sku || "", uom, qty: 0, orders: new Set() };
                    ns.qty += qty;
                    ns.orders.add(o.id);
                    nonSaMap.set(pKey, ns);
                }
            }
        }

        const saRows = [...saMap.values()]
            .filter((x) => x.qty > 0)
            .sort((a, b) => Number(b.isWeight) - Number(a.isWeight) || b.qty - a.qty || a.name.localeCompare(b.name, "vi"))
            .map((r) => ({
                id: r.id,
                sku: r.sku,
                name: r.name,
                short: r.short || "",
                uom: r.uom,
                orderCount: r.orders.size,
                amountText: fmtAmountWithUom(r.qty, r.uom),
            }));

        const prodRows = [...prodMap.values()]
            .filter((x) => x.qty > 0)
            .sort((a, b) => b.qty - a.qty || a.name.localeCompare(b.name, "vi"))
            .map((r) => ({
                id: `${r.sku || r.name}|${r.uom}`,
                name: r.name,
                sku: r.sku,
                uom: r.uom,
                orderCount: r.orders.size,
                amountText: fmtAmountWithUom(r.qty, r.uom),
            }));

        const excludedRows = [...excludedMap.values()]
            .sort((a, b) => b.qty - a.qty || a.name.localeCompare(b.name, "vi"))
            .map((r) => ({
                id: `${r.sku || r.name}|${r.uom}`,
                name: r.name,
                sku: r.sku,
                uom: r.uom,
                orderCount: r.orders.size,
                amountText: fmtAmountWithUom(r.qty, r.uom),
            }));

        const nonSaRows = [...nonSaMap.values()]
            .sort((a, b) => b.qty - a.qty || a.name.localeCompare(b.name, "vi"))
            .map((r) => ({
                id: `${r.sku || r.name}|${r.uom}`,
                name: r.name,
                sku: r.sku,
                uom: r.uom,
                orderCount: r.orders.size,
                amountText: fmtAmountWithUom(r.qty, r.uom),
            }));

        const mainRows = this.state.prepMode === "product" ? prodRows : saRows;
        const extraNonSaRows = this.state.prepMode === "product" ? [] : nonSaRows;
        return {
            hasSelection,
            prepOrderCount: prepOrders.length,
            mainRows,
            otherRows: excludedRows,
            nonSaRows: extraNonSaRows,
            excludedLabel: this.state.packSettings?.excluded_label || "ngoại lệ",
            totalTypes: mainRows.length + excludedRows.length + extraNonSaRows.length,
        };
    }

    get allVisibleSelected() {
        const vis = this.filteredOrders;
        if (!vis.length) return false;
        const sel = new Set(this.state.selectedIds);
        return vis.every((o) => sel.has(o.id));
    }

    toggleSelectAllVisible() {
        if (this.allVisibleSelected) {
            this.state.selectedIds = [];
        } else {
            this.state.selectedIds = this.filteredOrders.map((o) => o.id);
        }
    }

    get openOrder() {
        if (!this.state.openOrderId) return null;
        return this.state.orders.find((o) => o.id === this.state.openOrderId) || null;
    }

    getItemSaBadges(item) {
        const parts = Array.isArray(item?.sa_parts)
            ? item.sa_parts
            : item?.sa_key
              ? this.state.saCatalog?.[item.sa_key]?.parts
              : null;
        if (!Array.isArray(parts) || !parts.length) return [];
        const qty = Number(item.qty || 1);
        return parts.map((p) => ({
            key: `${p.sku || p.name}|${p.uom || ""}`,
            label: p.name,
            amount: fmtAmountWithUom(Number(p.qty || 0) * qty, p.uom),
        }));
    }

    getOrderProgress(o) {
        const items = o.items || [];
        const total = items.length;
        const done = items.filter((i) => i.done).length;
        const pct = total ? Math.round((done / total) * 100) : 0;
        return { done, total, pct };
    }

    getOrderSourceTag(o) {
        if (o.source === "tiktok") return { label: "TikTok", cls: "text-bg-dark" };
        if (o.source === "shopee") return { label: "Shopee", cls: "tc_badge_shopee" };
        return { label: SRC_LABELS[o.source] || "Odoo", cls: "text-bg-success" };
    }

    getLotSuggestions(sku, currentLot) {
        const tokens = this.state.packSettings?.excluded_sku_tokens ?? DEFAULT_EXCLUDED_SKU_TOKENS;
        const p = skuPrefix(sku, tokens);
        if (!p) return [];
        const h = loadLotHist();
        const fromHist = h[p] || [];
        const fromOrders = [];
        for (const o of this.state.orders) {
            for (const i of o.items || []) {
                if (i.lot && skuPrefix(i.sku, tokens) === p && !fromOrders.includes(i.lot)) {
                    fromOrders.push(i.lot);
                }
            }
        }
        const merged = [...fromHist];
        for (const x of fromOrders) {
            if (!merged.includes(x)) merged.push(x);
        }
        return merged.filter((x) => x !== currentLot).slice(0, 5);
    }

    isMix8Item(item) {
        const sku = String(item.sku || "").toUpperCase();
        return /^TCC8/i.test(sku) || /8\s*VỊ/i.test(item.name || "");
    }

    fmtCurrencyText(o) {
        return fmtCurrency(o.amount_total, o.currency);
    }
    fmtTimeAgo(ts) {
        return timeAgo(ts);
    }
    fmtCreatedDateText(ts) {
        return fmtCreatedDate(ts);
    }
    fmtDateKeyText(k) {
        return fmtDateKey(k);
    }
    fmtQtyText(n) {
        return fmtQty(n);
    }
    isEligibleLot(itemOrSku) {
        if (itemOrSku && typeof itemOrSku === "object") {
            return !this.isItemSaExcluded(itemOrSku);
        }
        const tokens = this.state.packSettings?.excluded_sku_tokens ?? DEFAULT_EXCLUDED_SKU_TOKENS;
        return !matchExcludedSkuTokens(itemOrSku, tokens);
    }

    // ---- Selection & Batch actions ----
    isSelected(orderId) {
        return this.state.selectedIds.includes(orderId);
    }

    toggleSelect(orderId, ev) {
        if (ev) ev.stopPropagation();
        const idx = this.state.selectedIds.indexOf(orderId);
        if (idx >= 0) this.state.selectedIds.splice(idx, 1);
        else this.state.selectedIds.push(orderId);
    }

    clearSelection() {
        this.state.selectedIds = [];
    }

    selectAllVisible() {
        this.state.selectedIds = this.filteredOrders.map((o) => o.id);
    }

    _syncBoardCache() {
        saveBoardCache({
            user: this.state.user,
            today: this.state.today,
            sa_catalog: this.state.saCatalog,
            pack_settings: this.state.packSettings,
            orders: this.state.orders,
            pickups: this.state.pickups,
        });
    }

    async batchCompleteSelected() {
        const ids = [...this.state.selectedIds];
        if (!ids.length) return;
        const targets = this.state.orders.filter((o) => ids.includes(o.id) && !o.is_cancelled);
        if (!targets.length) {
            this.notification.add("Các đơn đã chọn đều đã bị hủy — vui lòng bấm Xác nhận bỏ đơn.", { type: "warning" });
            return;
        }
        const targetIds = targets.map((o) => o.id);
        const snapshot = targets.map((o) => ({
            order: o,
            status: o.status,
            done_at: o.done_at,
            confirmed_by_name: o.confirmed_by_name,
            doneFlags: (o.items || []).map((i) => i.done),
        }));
        const nowMs = Date.now();
        const me = this.state.user?.display_name || "";
        targets.forEach((o) => {
            o.status = "done";
            o.done_at = nowMs;
            o.confirmed_by_name = me;
            (o.items || []).forEach((i) => {
                i.done = 1;
            });
        });
        this.state.selectedIds = [];
        try {
            const res = await this.orm.call("sale.order", "packing_complete_orders", [targetIds]);
            targets.forEach((o) => {
                if (res?.done_at) o.done_at = res.done_at;
                if (res?.confirmed_by_name) o.confirmed_by_name = res.confirmed_by_name;
            });
            this._syncBoardCache();
            this.notification.add(`Đã hoàn tất ${res.count || targetIds.length} đơn hàng!`, { type: "success" });
        } catch (err) {
            snapshot.forEach((s) => {
                s.order.status = s.status;
                s.order.done_at = s.done_at;
                s.order.confirmed_by_name = s.confirmed_by_name;
                (s.order.items || []).forEach((i, idx) => {
                    i.done = s.doneFlags[idx];
                });
            });
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async dismissCancelledOrder(order, ev) {
        if (ev) ev.stopPropagation();
        await this._dismissCancelledOrders([order], false);
    }

    // ---- Native Odoo ConfirmationDialog helper ----
    askConfirm({
        title = "Xác nhận",
        message = "",
        detail = "",
        note = "",
        confirmText = "Xác nhận",
        cancelText = "Hủy",
        variant = "primary",
    }) {
        const classMap = {
            primary: "btn-primary",
            info: "btn-primary",
            success: "btn-success",
            warning: "btn-warning",
            danger: "btn-danger",
        };
        const body = [message, detail, note].filter(Boolean).join("\n");
        return new Promise((resolve) => {
            let settled = false;
            const done = (val) => {
                if (!settled) {
                    settled = true;
                    resolve(Boolean(val));
                }
            };
            this.dialog.add(
                ConfirmationDialog,
                {
                    title,
                    body,
                    confirmLabel: confirmText,
                    confirmClass: classMap[variant] || "btn-primary",
                    cancelLabel: cancelText,
                    confirm: () => done(true),
                    cancel: () => done(false),
                    dismiss: () => done(false),
                },
                { onClose: () => done(false) }
            );
        });
    }

    async batchDismissCancelled(ordersList = null) {
        const targets = Array.isArray(ordersList) ? ordersList : this.selectedCancelledOrders;
        if (!targets.length) return;
        if (targets.length > 1) {
            const ok = await this.askConfirm({
                title: "Xác nhận bỏ đơn đã hủy",
                message: `Bạn muốn bỏ ${targets.length} đơn hàng đã hủy khỏi bảng Đóng hàng?`,
                detail: `${targets.length} đơn hủy sẽ được ẩn`,
                note: "Đơn gốc trong hệ thống Odoo vẫn được giữ nguyên.",
                confirmText: `Bỏ ${targets.length} đơn hủy`,
                variant: "danger",
                icon: "fa-trash",
            });
            if (!ok) return;
        }
        await this._dismissCancelledOrders(targets, true);
    }

    async _dismissCancelledOrders(targets, isBatch = false) {
        const ids = targets.map((o) => o.id);
        const idSet = new Set(ids);
        const prevOrders = [...this.state.orders];
        this.state.orders = this.state.orders.filter((o) => !idSet.has(o.id));
        this.state.selectedIds = this.state.selectedIds.filter((id) => !idSet.has(id));
        if (this.state.openOrderId && idSet.has(this.state.openOrderId)) {
            this.state.openOrderId = null;
        }
        try {
            const res = await this.orm.call("sale.order", "packing_dismiss_cancelled", [ids]);
            this._syncBoardCache();
            const msg = isBatch
                ? `Đã xác nhận bỏ ${res?.count || ids.length} đơn đã hủy.`
                : `Đã xác nhận bỏ đơn hủy ${targets[0]?.label || ""}.`;
            this.notification.add(msg, { type: "info" });
        } catch (err) {
            this.state.orders = prevOrders;
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async batchHideSelected() {
        const ids = [...this.state.selectedIds];
        if (!ids.length) return;
        const ok = await this.askConfirm({
            title: "Ẩn đơn khỏi Đóng hàng",
            message: `Bạn muốn ẩn ${ids.length} đơn đã chọn khỏi màn hình Đóng hàng?`,
            detail: `${ids.length} đơn đang chọn`,
            note: "Đơn gốc trong Bán hàng Odoo vẫn được giữ nguyên, không bị xóa.",
            confirmText: `Ẩn ${ids.length} đơn`,
            variant: "warning",
            icon: "fa-eye-slash",
        });
        if (!ok) return;
        try {
            const res = await this.orm.call("sale.order", "packing_hide_orders", [ids]);
            this.state.selectedIds = [];
            await this.loadData(true);
            this.notification.add(`Đã ẩn ${res.count || ids.length} đơn khỏi Đóng hàng.`, { type: "info" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    // ---- Order Actions ----
    openOrderDetail(order) {
        this.state.openOrderId = order.id;
        this.state.packerNoteDraft = order.packer_note || "";
        this.state.noteEditing = false;
    }

    closeOrderDetail() {
        this.state.openOrderId = null;
        this.state.noteEditing = false;
    }

    openNoteEditor(order) {
        this.state.packerNoteDraft = order?.packer_note || "";
        this.state.noteEditing = true;
    }

    cancelNoteEditor(order) {
        this.state.packerNoteDraft = order?.packer_note || "";
        this.state.noteEditing = false;
    }

    applyNotePreset(preset) {
        this.state.packerNoteDraft = preset;
    }

    async togglePriority(order, ev) {
        if (ev) ev.stopPropagation();
        const next = !order.priority;
        order.priority = next ? 1 : 0;
        try {
            await this.orm.call("sale.order", "packing_set_priority", [[order.id], next]);
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async toggleDeliverToday(order, ev) {
        if (ev) ev.stopPropagation();
        if (order?.is_cancelled) {
            this.notification.add("Đơn hàng đã bị hủy — không thể đánh dấu giao hôm nay.", { type: "warning" });
            return;
        }
        const currentlyToday = this.isDeliverToday(order);
        const next = !currentlyToday;
        const ok = await this.askConfirm(
            next
                ? {
                      title: "Giao trong hôm nay",
                      message: "Đánh dấu đơn này cần ưu tiên giao trong ngày hôm nay?",
                      detail: `${order.label} · ${order.customer || "Khách lẻ"}`,
                      note: `Ngày hẹn giao: ${fmtDateKey(this.todayKey)}`,
                      confirmText: "Xác nhận giao hôm nay",
                      variant: "info",
                      icon: "fa-bolt",
                  }
                : {
                      title: "Bỏ hẹn giao hôm nay",
                      message: "Bạn muốn bỏ đánh dấu giao trong hôm nay cho đơn này?",
                      detail: `${order.label} · ${order.customer || "Khách lẻ"}`,
                      confirmText: "Bỏ đánh dấu",
                      variant: "warning",
                      icon: "fa-undo",
                  }
        );
        if (!ok) return;

        const prevDate = order.deliver_today_date || "";
        const prevBy = order.deliver_today_by || "";
        order.deliver_today_date = next ? this.todayKey : "";
        order.deliver_today_by = next ? (this.state.user?.display_name || "") : "";
        try {
            const res = await this.orm.call("sale.order", "packing_set_deliver_today", [[order.id], next]);
            order.deliver_today_date = res?.deliver_today_date || "";
            order.deliver_today_by = res?.deliver_today_by || "";
            this._syncBoardCache();
            this.notification.add(
                next ? `Đã đánh dấu đơn ${order.label} giao trong hôm nay!` : `Đã bỏ đánh dấu giao hôm nay cho ${order.label}.`,
                { type: next ? "info" : "warning" }
            );
        } catch (err) {
            order.deliver_today_date = prevDate;
            order.deliver_today_by = prevBy;
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async batchDeliverTodaySelected() {
        const ids = [...this.state.selectedIds];
        const targets = this.state.orders.filter((o) => ids.includes(o.id) && !o.is_cancelled && o.status === "open");
        if (!targets.length) {
            this.notification.add("Không có đơn đang làm hợp lệ để đánh dấu giao hôm nay.", { type: "warning" });
            return;
        }
        const ok = await this.askConfirm({
            title: "Giao trong hôm nay (hàng loạt)",
            message: `Đánh dấu ${targets.length} đơn đã chọn cần ưu tiên giao trong hôm nay?`,
            detail: `${targets.length} đơn đang chọn`,
            note: `Ngày hẹn giao: ${fmtDateKey(this.todayKey)}`,
            confirmText: `Xác nhận (${targets.length} đơn)`,
            variant: "info",
            icon: "fa-bolt",
        });
        if (!ok) return;
        const targetIds = targets.map((o) => o.id);
        const snapshot = targets.map((o) => ({ o, d: o.deliver_today_date || "", b: o.deliver_today_by || "" }));
        targets.forEach((o) => {
            o.deliver_today_date = this.todayKey;
            o.deliver_today_by = this.state.user?.display_name || "";
        });
        this.state.selectedIds = [];
        try {
            const res = await this.orm.call("sale.order", "packing_set_deliver_today", [targetIds, true]);
            targets.forEach((o) => {
                o.deliver_today_date = res?.deliver_today_date || this.todayKey;
                o.deliver_today_by = res?.deliver_today_by || "";
            });
            this._syncBoardCache();
            this.notification.add(`Đã đánh dấu ${res?.count || targetIds.length} đơn giao trong hôm nay!`, { type: "info" });
        } catch (err) {
            snapshot.forEach((s) => {
                s.o.deliver_today_date = s.d;
                s.o.deliver_today_by = s.b;
            });
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async remindOrder(order, ev) {
        if (ev) ev.stopPropagation();
        try {
            const res = await this.orm.call("sale.order", "packing_remind", [[order.id], false]);
            order.reminded_at = res.reminded_at;
            order.reminded_by = res.reminded_by;
            this.notification.add("Đã ghim nhắc nhở đơn hàng.", { type: "warning" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async unremindOrder(order, ev) {
        if (ev) ev.stopPropagation();
        try {
            await this.orm.call("sale.order", "packing_remind", [[order.id], true]);
            order.reminded_at = null;
            order.reminded_by = "";
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async hideSingleOrder(order, ev) {
        if (ev) ev.stopPropagation();
        const ok = await this.askConfirm({
            title: "Ẩn đơn khỏi Đóng hàng",
            message: "Bạn muốn ẩn đơn hàng này khỏi danh sách Đóng hàng?",
            detail: `${order.label} · ${order.customer || "Khách lẻ"}`,
            note: "Không ảnh hưởng đến đơn gốc trong Bán hàng Odoo.",
            confirmText: "Ẩn đơn",
            variant: "warning",
            icon: "fa-eye-slash",
        });
        if (!ok) return;
        try {
            await this.orm.call("sale.order", "packing_hide_orders", [[order.id]]);
            if (this.state.openOrderId === order.id) this.state.openOrderId = null;
            await this.loadData(true);
            this.notification.add(`Đã ẩn đơn ${order.label}`, { type: "info" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async savePackerNote(order, customText = null) {
        const val = customText !== null ? customText : this.state.packerNoteDraft;
        this.state.packerNoteDraft = val;
        try {
            const res = await this.orm.call("sale.order", "packing_save_note", [[order.id], val]);
            order.packer_note = res.packer_note;
            order.packer_note_by = res.packer_note_by;
            order.packer_note_at = res.packer_note_at;
            this.state.noteEditing = false;
            this._syncBoardCache();
            this.notification.add(res.packer_note ? "Đã lưu ghi chú kho." : "Đã xóa ghi chú kho.", { type: "success" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async toggleItemDone(order, item) {
        if (order?.is_cancelled) {
            this.notification.add("Đơn hàng đã bị hủy — vui lòng bấm Xác nhận bỏ đơn.", { type: "warning" });
            return;
        }
        const next = !item.done;
        item.done = next ? 1 : 0;
        try {
            await this.orm.call("sale.order", "packing_toggle_item", [[order.id], item.id, next]);
            if (!next && order.status === "done") {
                order.status = "open";
            }
        } catch (err) {
            item.done = next ? 0 : 1;
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async toggleAllItems(order) {
        if (order?.is_cancelled) {
            this.notification.add("Đơn hàng đã bị hủy — vui lòng bấm Xác nhận bỏ đơn.", { type: "warning" });
            return;
        }
        const allDone = (order.items || []).every((i) => i.done);
        const next = !allDone;
        (order.items || []).forEach((i) => {
            i.done = next ? 1 : 0;
        });
        try {
            await this.orm.call("sale.order", "packing_check_all", [[order.id], next]);
            if (!next && order.status === "done") order.status = "open";
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async updateItemLot(item, newLot) {
        const clean = String(newLot || "").trim();
        item.lot = clean;
        const tokens = this.state.packSettings?.excluded_sku_tokens ?? DEFAULT_EXCLUDED_SKU_TOKENS;
        saveLotHistEntry(item.sku, clean, tokens);
        try {
            await this.orm.call("sale.order", "packing_set_item_lot", [[item.order_id], item.id, clean]);
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async fillMixLotIntoItem(item) {
        try {
            const res = await this.orm.call("ngminhat.taycat.pack.mix.lot", "get_mix_lot_data", []);
            const lots = res?.lots || {};
            const parts = [];
            FRUIT_8_KEYS.forEach((f) => {
                if (lots[f.id]) parts.push(`${f.short}: ${lots[f.id]}`);
            });
            if (!parts.length) {
                this.notification.add("Chưa nhập bảng mã lô MIX 8 vị hôm nay.", { type: "warning" });
                return;
            }
            await this.updateItemLot(item, parts.join(", "));
            this.notification.add("Đã điền mã lô MIX 8 vị.", { type: "success" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async completeOpenOrder(order) {
        if (order?.is_cancelled) {
            await this.dismissCancelledOrder(order);
            return;
        }
        const prevStatus = order.status;
        const prevDoneAt = order.done_at;
        const prevByName = order.confirmed_by_name;
        const prevDoneFlags = (order.items || []).map((i) => i.done);

        // Optimistic UI update so modal closes and card moves to Done instantly
        order.status = "done";
        order.done_at = Date.now();
        order.confirmed_by_name = this.state.user?.display_name || "";
        (order.items || []).forEach((i) => {
            i.done = 1;
        });
        if (this.state.openOrderId === order.id) {
            this.state.openOrderId = null;
        }
        try {
            const res = await this.orm.call("sale.order", "packing_complete_orders", [[order.id]]);
            if (res?.done_at) order.done_at = res.done_at;
            if (res?.confirmed_by_name) order.confirmed_by_name = res.confirmed_by_name;
            this.notification.add(`Đã hoàn tất đơn ${order.label}!`, { type: "success" });
        } catch (err) {
            order.status = prevStatus;
            order.done_at = prevDoneAt;
            order.confirmed_by_name = prevByName;
            (order.items || []).forEach((i, idx) => {
                i.done = prevDoneFlags[idx];
            });
            this.notification.add(err.message, { type: "danger" });
        }
    }

    // ---- Batch Lot Modal ----
    get batchLotItems() {
        const sel = new Set(this.state.selectedIds);
        const items = [];
        for (const o of this.state.orders) {
            if (!sel.has(o.id)) continue;
            for (const i of o.items || []) {
                if (!this.isItemSaExcluded(i)) {
                    items.push({ ...i, orderLabel: o.label, customer: o.customer });
                }
            }
        }
        return items;
    }

    openBatchLotModal() {
        const map = {};
        for (const it of this.batchLotItems) {
            map[it.id] = it.lot || "";
        }
        this.state.batchLotMap = map;
        this.state.batchLotOpen = true;
    }

    applySameBatchLot(val) {
        const next = { ...this.state.batchLotMap };
        Object.keys(next).forEach((k) => {
            next[k] = val;
        });
        this.state.batchLotMap = next;
    }

    async saveBatchLotModal() {
        const updates = Object.entries(this.state.batchLotMap).map(([id, lot]) => ({
            id: Number(id),
            lot: String(lot || "").trim(),
        }));
        try {
            await this.orm.call("sale.order", "packing_batch_set_lots", [updates]);
            this.state.batchLotOpen = false;
            await this.loadData(true);
            this.notification.add(`Đã cập nhật mã lô cho ${updates.length} dòng.`, { type: "success" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    // ---- MIX 8 VỊ Modal ----
    get mixFlavors() {
        return FRUIT_8_KEYS;
    }

    get mixPreviewStr() {
        const parts = [];
        FRUIT_8_KEYS.forEach((f) => {
            const v = (this.state.mixLots[f.id] || "").trim();
            if (v) parts.push(`${f.short}: ${v}`);
        });
        return parts.length ? parts.join(", ") : "(Chưa có mã lô)";
    }

    formatMixHistoryStr(lots) {
        const parts = [];
        FRUIT_8_KEYS.forEach((f) => {
            if (lots && lots[f.id]) parts.push(`${f.short}: ${lots[f.id]}`);
        });
        return parts.join(", ");
    }

    async openMixModal(dateKey = null) {
        this.state.mixDate = dateKey || this.todayKey;
        this.state.mixOpen = true;
        try {
            const res = await this.orm.call("ngminhat.taycat.pack.mix.lot", "get_mix_lot_data", [this.state.mixDate]);
            this.state.mixLots = { ...(res.lots || {}) };
            this.state.mixExact = Boolean(res.exact);
            this.state.mixHistory = Array.isArray(res.history) ? res.history : [];
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    copyMixHistoryIntoForm(histEntry) {
        this.state.mixLots = { ...(histEntry.lots || {}) };
    }

    async saveMixLots() {
        try {
            const res = await this.orm.call(
                "ngminhat.taycat.pack.mix.lot",
                "save_mix_lot_data",
                [this.state.mixDate, this.state.mixLots]
            );
            this.state.mixExact = true;
            this.state.mixHistory = Array.isArray(res.history) ? res.history : [];
            this.notification.add(`Đã lưu mã lô MIX ngày ${fmtDateKey(this.state.mixDate)}.`, { type: "success" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    // ---- Shipper Pickup Modal ----
    get pickupCandidates() {
        return this.state.orders
            .filter((o) => o.status === "done" && !o.picked_up_at)
            .filter((o) => this._matchSourceFilter(o, this.state.pickupChannel))
            .sort((a, b) => (b.done_at || 0) - (a.done_at || 0));
    }

    get filteredPickups() {
        if (this.state.pickupFilterDate === "all") return this.state.pickups;
        if (this.state.pickupFilterDate === "today") {
            return this.state.pickups.filter((p) => p.pickup_date === this.todayKey);
        }
        return this.state.pickups.filter((p) => p.pickup_date === this.state.pickupFilterDate);
    }

    openPickupModal() {
        this.state.pickupDate = this.todayKey;
        this.state.pickupChannel = "all";
        this.state.pickupNote = "";
        this.state.pickupTab = "create";
        this.state.pickupOrderIds = this.pickupCandidates.map((o) => o.id);
        this.state.pickupOpen = true;
    }

    togglePickupOrder(orderId) {
        const idx = this.state.pickupOrderIds.indexOf(orderId);
        if (idx >= 0) this.state.pickupOrderIds.splice(idx, 1);
        else this.state.pickupOrderIds.push(orderId);
    }

    selectAllPickupCandidates() {
        this.state.pickupOrderIds = this.pickupCandidates.map((o) => o.id);
    }

    async createPickup() {
        if (!this.state.pickupOrderIds.length) {
            this.notification.add("Vui lòng chọn ít nhất 1 đơn hàng đã đóng.", { type: "warning" });
            return;
        }
        try {
            await this.orm.call("ngminhat.taycat.pack.pickup", "create_pickup_batch", [
                this.state.pickupDate,
                this.state.pickupChannel,
                this.state.pickupNote,
                this.state.pickupOrderIds,
            ]);
            await this.loadData(true);
            this.state.pickupTab = "history";
            this.state.pickupOrderIds = [];
            this.notification.add("Đã lưu đợt Shipper lấy hàng & cập nhật Đã giao!", { type: "success" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    async deletePickup(pickupId) {
        const ok = await this.askConfirm({
            title: "Xóa đợt Shipper lấy hàng",
            message: "Bạn chắc chắn muốn xóa lịch sử đợt lấy hàng này?",
            note: "Các đơn thuộc đợt sẽ quay về trạng thái Đã đóng xong chưa giao.",
            confirmText: "Xóa đợt",
            variant: "danger",
            icon: "fa-trash",
        });
        if (!ok) return;
        try {
            await this.orm.call("ngminhat.taycat.pack.pickup", "delete_pickup_batch", [[pickupId]]);
            await this.loadData(true);
            this.notification.add("Đã xóa đợt lấy hàng.", { type: "info" });
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }
}

registry.category("actions").add("ngminhat_taycat_packing.board", NgminhatTaycatPackingBoard);
