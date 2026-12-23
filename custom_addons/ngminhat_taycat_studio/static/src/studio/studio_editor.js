/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const NEW_FIELD_TYPES = [
    { ttype: "char", label: "Văn bản", icon: "fa-font" },
    { ttype: "text", label: "Đoạn văn", icon: "fa-align-left" },
    { ttype: "html", label: "HTML", icon: "fa-code" },
    { ttype: "integer", label: "Số nguyên", icon: "fa-hashtag" },
    { ttype: "float", label: "Số thập phân", icon: "fa-calculator" },
    { ttype: "monetary", label: "Tiền tệ", icon: "fa-money" },
    { ttype: "boolean", label: "Hộp kiểm", icon: "fa-check-square-o" },
    { ttype: "date", label: "Ngày", icon: "fa-calendar" },
    { ttype: "datetime", label: "Ngày & Giờ", icon: "fa-clock-o" },
    { ttype: "selection", label: "Lựa chọn", icon: "fa-list-ul" },
    { ttype: "many2one", label: "Many2one", icon: "fa-link" },
    { ttype: "many2many", label: "Many2many Tags", icon: "fa-tags" },
    { ttype: "one2many", label: "Bảng con (O2M)", icon: "fa-table" },
    { ttype: "related", label: "Liên quan", icon: "fa-share-alt" },
];

const WIDGET_OPTIONS = [
    { value: "", label: "Mặc định hệ thống" },
    { value: "char", label: "Văn bản (char)" },
    { value: "datetime", label: "Ngày & giờ (datetime)" },
    { value: "date", label: "Ngày (date)" },
    { value: "remaining_days", label: "Số ngày còn lại (remaining_days)" },
    { value: "many2one", label: "Many2one (many2one)" },
    { value: "many2one_avatar", label: "Many2one Avatar (many2one_avatar)" },
    { value: "many2one_avatar_user", label: "Many2one (many2one_avatar_user)" },
    { value: "many2many_tags", label: "Thẻ Many2many (many2many_tags)" },
    { value: "badge", label: "Thẻ trạng thái (badge)" },
    { value: "boolean_toggle", label: "Công tắc (boolean_toggle)" },
    { value: "monetary", label: "Tiền tệ (monetary)" },
    { value: "selection", label: "Lựa chọn (selection)" },
    { value: "radio", label: "Nút chọn (radio)" },
    { value: "statusbar", label: "Thanh trạng thái (statusbar)" },
    { value: "progressbar", label: "Tiến trình (progressbar)" },
    { value: "handle", label: "Kéo sắp xếp (handle)" },
    { value: "image", label: "Hình ảnh (image)" },
    { value: "email", label: "Email (email)" },
    { value: "phone", label: "Điện thoại (phone)" },
    { value: "url", label: "Liên kết (url)" },
    { value: "contact", label: "Địa chỉ liên hệ (contact)" },
    { value: "sol_product_many2one", label: "Sản phẩm dòng đơn hàng" },
];

function classifyModifier(val) {
    if (val === undefined || val === null || val === "") {
        return { mode: "default", expr: "" };
    }
    const v = String(val).trim();
    if (v === "1" || v.toLowerCase() === "true") {
        return { mode: "true", expr: "" };
    }
    if (v === "0" || v.toLowerCase() === "false") {
        return { mode: "false", expr: "" };
    }
    return { mode: "expr", expr: v };
}

function safeParseJsonObj(str) {
    if (!str || typeof str !== "string") return {};
    try {
        const normalized = str.trim().replace(/'/g, '"').replace(/\bTrue\b/g, "true").replace(/\bFalse\b/g, "false");
        const parsed = JSON.parse(normalized);
        return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch {
        return {};
    }
}

export class NgminhatTaycatStudioEditor extends Component {
    static template = "ngminhat_taycat_studio.StudioEditor";
    static props = { ...standardActionServiceProps };

    setup() {
        this.rpc = rpc;
        this.notification = useService("notification");
        this.studio = useService("ngminhat_taycat_studio");
        this.actionService = useService("action");

        const params = this.props.action?.params || this.studio.state.target || {};
        this.state = useState({
            loading: true,
            saving: false,
            model: params.resModel || "",
            modelLabel: "",
            viewId: params.viewId || false,
            viewType: params.viewType || "form",
            resId: params.resId || false,
            archTree: null,
            allFields: [],
            targetModels: [],
            groups: [],
            sampleRecords: [],
            sampleRecord: null,
            subViews: {},
            hasStudioView: false,
            historyCount: 0,
            activeTab: "view", // 'add' | 'view' | 'props'
            showInvisible: false,
            fieldSearch: "",
            modelSearch: "",
            selectedNode: null,
            activeNotebookPages: {},
            dragPayload: null,
            moveModeSourceXpath: null,

            // Condition toggles in Properties tab
            showCond: {
                invisible: false,
                required: false,
                readonly: false,
                colInvisible: false,
            },

            // Modal / sub-form for adding a new field
            showNewFieldForm: false,
            newFieldPlacement: { target_xpath: "", position: "after", target_label: "" },
            newFieldSpec: {
                label: "",
                ttype: "char",
                relation: "",
                relation_field: "",
                selection_options: "",
                related: "",
                store: false,
                field_readonly: false,
                field_required: false,
                readonly: "",
                required: "",
                invisible: "",
                optional: "show",
                widget: "",
            },

            // Modal for adding a button ("Thêm một nút")
            showAddButtonModal: false,
            newButtonForm: {
                string: "",
                name: "",
                btn_type: "object",
                class: "btn-secondary",
            },

            // Quick properties form bound to selectedNode
            propForm: {
                string: "",
                help: "",
                cssClass: "",
                readonlyMode: "default",
                readonlyExpr: "",
                requiredMode: "default",
                requiredExpr: "",
                invisibleMode: "default",
                invisibleExpr: "",
                colInvisibleMode: "default",
                colInvisibleExpr: "",
                optional: "",
                widget: "",
                sum: "",
                forceSave: false,
                groups: "",
                domain: "",
                context: "",
                placeholder: "",
                // Widget-specific options JSON
                optMinPrecision: "",
                optMaxPrecision: "",
                optWarnFuture: false,
                optShowDate: false,
                optShowSeconds: false,
                optShowTime: false,
                optRounding: "",
                optNoOpen: false,
                optNoCreate: false,
                optNoQuickCreate: false,
                optNoCreateEdit: false,
                rawExtraOptions: {},
            },

            // View-level settings form (matches EE View tab)
            viewForm: {
                multi_edit: "default",
                editable: "default",
                open_form_view: "default",
                sort_field: "",
                sort_dir: "desc",
                default_order: "",
                default_group_by: "",
                create: "default",
                edit: "default",
                delete: "default",
                duplicate: "default",
            },
        });

        this.newFieldTypes = NEW_FIELD_TYPES;
        this.widgetOptions = WIDGET_OPTIONS;

        onWillStart(async () => {
            const hasSettings = await user.hasGroup("base.group_system");
            if (!hasSettings) {
                this.notification.add("Chỉ tài khoản có quyền Quản trị: Cài đặt mới được sử dụng Studio.", { type: "danger" });
                await this.studio.closeStudio(false);
                return;
            }
            await this.loadViewData();
        });
    }

    async loadViewData() {
        this.state.loading = true;
        try {
            const data = await rpc("/ngminhat_taycat_studio/get_view_data", {
                model: this.state.model,
                view_id: this.state.viewId,
                view_type: this.state.viewType,
                res_id: this.state.resId,
            });
            this._applyPayload(data);
        } catch (e) {
            this.notification.add(e.message || "Không thể tải dữ liệu view.", { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    _applyPayload(data) {
        if (data.error) {
            this.notification.add(data.error, { type: "danger" });
            return false;
        }
        this.state.modelLabel = data.model_label || data.model;
        this.state.viewId = data.view_id;
        this.state.viewType = data.view_type;
        this.state.archTree = data.arch_tree;
        this.state.allFields = data.all_fields || [];
        this.state.targetModels = data.target_models || [];
        this.state.groups = data.groups || [];
        this.state.sampleRecords = data.sample_records || [];
        this.state.sampleRecord = data.sample_record || null;
        this.state.subViews = data.sub_views || {};
        this.state.hasStudioView = Boolean(data.has_studio_view);
        this.state.historyCount = data.history_count || 0;
        this._syncViewForm();

        if (this.state.selectedNode) {
            const found = this._findNodeByXpath(this.state.archTree, this.state.selectedNode.xpath);
            if (found) {
                this.selectNode(found, true);
            } else {
                this.state.selectedNode = null;
            }
        }
        return true;
    }

    _findNodeByXpath(node, xpath) {
        if (!node) return null;
        if (node.xpath === xpath) return node;
        for (const ch of node.children || []) {
            const f = this._findNodeByXpath(ch, xpath);
            if (f) return f;
        }
        return null;
    }

    _syncViewForm() {
        const root = this.state.archTree;
        if (!root) return;
        const attrs = root.attrs || {};
        const toTri = (val) => {
            if (val === undefined || val === null || val === "") return "default";
            const s = String(val).toLowerCase();
            return s === "1" || s === "true" ? "1" : "0";
        };
        const rawOrder = (attrs.default_order || "").trim();
        let sortField = "";
        let sortDir = "desc";
        if (rawOrder) {
            const firstClause = rawOrder.split(",")[0].trim().split(/\s+/);
            sortField = firstClause[0] || "";
            sortDir = (firstClause[1] || "asc").toLowerCase() === "desc" ? "desc" : "asc";
        }
        this.state.viewForm = {
            multi_edit: toTri(attrs.multi_edit),
            editable: attrs.editable || "default",
            open_form_view: toTri(attrs.open_form_view),
            sort_field: sortField,
            sort_dir: sortDir,
            default_order: rawOrder,
            default_group_by: attrs.default_group_by || "",
            create: toTri(attrs.create),
            edit: toTri(attrs.edit),
            delete: toTri(attrs.delete),
            duplicate: toTri(attrs.duplicate),
        };
    }

    async onSortChange() {
        const sf = this.state.viewForm.sort_field;
        const sd = this.state.viewForm.sort_dir || "asc";
        this.state.viewForm.default_order = sf ? `${sf} ${sd}` : "";
        if (this.state.viewType === "list") {
            await this.applyViewSettings();
        }
    }

    get viewBreadcrumbLabel() {
        if (this.state.viewType === "list") return "DANH SÁCH";
        if (this.state.viewType === "form") return "BIỂU MẪU";
        if (this.state.viewType === "search") return "TÌM KIẾM";
        return String(this.state.viewType || "").toUpperCase();
    }

    get sortableFields() {
        return this.state.allFields.filter((f) => f.sortable);
    }

    get groupableFields() {
        return this.state.allFields.filter((f) => f.groupable);
    }

    get selectedFieldMeta() {
        const node = this.state.selectedNode;
        if (!node || node.tag !== "field") return null;
        return this.state.allFields.find((f) => f.name === node.attrs?.name) || null;
    }

    get selectedEffectiveWidget() {
        const node = this.state.selectedNode;
        if (!node || node.tag !== "field") return "";
        const w = (this.state.propForm.widget || "").trim();
        if (w) return w;
        const ftype = this.selectedFieldMeta?.type || node.field_info?.type || "";
        return ftype;
    }

    get isSelectedDatetime() {
        const w = this.selectedEffectiveWidget;
        const ftype = this.selectedFieldMeta?.type || this.state.selectedNode?.field_info?.type || "";
        return ["datetime", "date", "remaining_days"].includes(w) || ["datetime", "date"].includes(ftype);
    }

    get isSelectedMany2one() {
        const w = this.selectedEffectiveWidget;
        const ftype = this.selectedFieldMeta?.type || this.state.selectedNode?.field_info?.type || "";
        return (
            ["many2one", "many2one_avatar", "many2one_avatar_user"].includes(w) ||
            ftype === "many2one"
        );
    }

    get listHeaderButtons() {
        if (!this.state.archTree || this.state.viewType !== "list") return [];
        const hdr = (this.state.archTree.children || []).find((n) => n.tag === "header");
        if (!hdr) return [];
        return (hdr.children || []).filter((n) => n.tag === "button");
    }

    get listColumns() {
        if (!this.state.archTree || this.state.viewType !== "list") return [];
        const cols = (this.state.archTree.children || []).filter((n) =>
            ["field", "button", "widget"].includes(n.tag)
        );
        if (this.state.showInvisible) {
            return cols;
        }
        return cols.filter((col) => !this.isNodeHiddenInPreview(col));
    }

    get searchItems() {
        if (!this.state.archTree || this.state.viewType !== "search") return [];
        return this.state.archTree.children || [];
    }

    get formHeaderNode() {
        if (!this.state.archTree || this.state.viewType !== "form") return null;
        return (this.state.archTree.children || []).find((n) => n.tag === "header") || null;
    }

    get formSheetNode() {
        if (!this.state.archTree || this.state.viewType !== "form") return null;
        return (this.state.archTree.children || []).find((n) => n.tag === "sheet") || null;
    }

    get formChatterNode() {
        if (!this.state.archTree || this.state.viewType !== "form") return null;
        return (this.state.archTree.children || []).find((n) => n.tag === "chatter") || null;
    }

    getFormHeaderButtons(headerNode) {
        if (!headerNode) return [];
        return (headerNode.children || []).filter((n) => n.tag === "button");
    }

    getFormStatusbarNode(headerNode) {
        if (!headerNode) return null;
        return (headerNode.children || []).find(
            (n) => n.tag === "field" && n.attrs?.widget === "statusbar"
        ) || null;
    }

    getStatusbarStages(sbNode) {
        if (!sbNode) return [];
        const sel = sbNode.field_info?.selection || [];
        if (sel.length) return sel;
        return [
            ["draft", "Quotation"],
            ["sent", "Quotation Sent"],
            ["sale", "Sales Order"],
        ];
    }

    isNodeHiddenInPreview(node) {
        const a = node?.attrs || {};
        const inv = String(a.invisible || "").toLowerCase();
        const cinv = String(a.column_invisible || "").toLowerCase();
        if (["1", "true"].includes(inv) || ["1", "true"].includes(cinv)) return true;
        if (this.state.viewType === "list" && a.optional === "hide") return true;
        return false;
    }

    getCellData(rec, col) {
        const fname = col.attrs?.name;
        if (!fname || !rec?.values?.[fname]) {
            return { display: "", raw: null, tags: [] };
        }
        return rec.values[fname];
    }

    getFormFieldValue(node) {
        const fname = node.attrs?.name;
        if (!fname || !this.state.sampleRecord?.values?.[fname]) {
            return { display: "", raw: null, tags: [] };
        }
        return this.state.sampleRecord.values[fname];
    }

    getSubView(node) {
        const fname = node.attrs?.name;
        return (fname && this.state.subViews?.[fname]) || null;
    }

    getGroupChildPairs(groupNode) {
        const chs = groupNode?.children || [];
        return chs.filter((c) => {
            if (!this.state.showInvisible && this.isNodeHiddenInPreview(c)) {
                return false;
            }
            return true;
        });
    }

    getSheetDirectGroups(sheetNode) {
        if (!sheetNode) return [];
        return sheetNode.children || [];
    }

    isNumericField(col) {
        const t = col.field_info?.type;
        return ["integer", "float", "monetary"].includes(t);
    }

    hasChildGroup(node) {
        return (node?.children || []).some((c) => c.tag === "group");
    }

    getVisibleSubColumns(subView) {
        if (!subView?.columns) return [];
        const cols = this.state.showInvisible
            ? subView.columns
            : subView.columns.filter((c) => {
                  const a = c?.attrs || {};
                  if (a.widget === "handle") return false;
                  if (a.optional === "hide") return false;
                  return !this.isNodeHiddenInPreview(c);
              });
        return cols.slice(0, 12);
    }

    isPrimaryButton(btn) {
        const cls = btn?.attrs?.class || "";
        return cls.includes("btn-primary") || cls.includes("oe_highlight");
    }

    isDarkSelected(node) {
        return this.state.selectedNode?.xpath === node?.xpath;
    }

    getActivePageIndex(notebookNode) {
        const idx = this.state.activeNotebookPages[notebookNode.xpath] || 0;
        const pages = (notebookNode.children || []).filter((c) => c.tag === "page");
        return idx < pages.length ? idx : 0;
    }

    setActivePage(notebookNode, idx, ev) {
        ev?.stopPropagation();
        this.state.activeNotebookPages[notebookNode.xpath] = idx;
    }

    onClickNotebookPage(notebookNode, pageNode, idx, ev) {
        this.setActivePage(notebookNode, idx, ev);
        this.onNodeClick(pageNode, ev);
    }

    async switchStudioViewType(newType) {
        if (newType === this.state.viewType) return;
        this.state.viewType = newType;
        this.state.viewId = false;
        this.state.selectedNode = null;
        this.state.moveModeSourceXpath = null;
        this.state.activeTab = "view";
        await this.loadViewData();
    }

    get filteredExistingFields() {
        const q = (this.state.fieldSearch || "").trim().toLowerCase();
        return this.state.allFields.filter((f) => {
            if (!q) return true;
            return (
                (f.string || "").toLowerCase().includes(q) ||
                (f.name || "").toLowerCase().includes(q)
            );
        });
    }

    get filteredTargetModels() {
        const q = (this.state.modelSearch || "").trim().toLowerCase();
        return this.state.targetModels
            .filter((m) => !q || m.name.toLowerCase().includes(q) || m.model.toLowerCase().includes(q))
            .slice(0, 80);
    }

    selectNode(node, keepTab = false) {
        this.state.selectedNode = node;
        if (!keepTab) {
            this.state.activeTab = "props";
        }
        const attrs = node.attrs || {};
        const ro = classifyModifier(attrs.readonly);
        const rq = classifyModifier(attrs.required);
        const inv = classifyModifier(attrs.invisible);
        const cinv = classifyModifier(attrs.column_invisible);

        this.state.showCond = {
            invisible: inv.mode === "expr",
            required: rq.mode === "expr",
            readonly: ro.mode === "expr",
            colInvisible: cinv.mode === "expr",
        };

        const parsedOpts = safeParseJsonObj(attrs.options);
        const knownKeys = new Set([
            "min_precision", "max_precision", "warn_future", "show_date",
            "show_seconds", "show_time", "rounding",
            "no_open", "no_create", "no_quick_create", "no_create_edit",
        ]);
        const extraOpts = {};
        for (const [k, v] of Object.entries(parsedOpts)) {
            if (!knownKeys.has(k)) {
                extraOpts[k] = v;
            }
        }

        this.state.propForm = {
            string: attrs.string || node.field_info?.string || "",
            help: attrs.help || node.field_info?.help || "",
            cssClass: attrs.class || "",
            readonlyMode: ro.mode,
            readonlyExpr: ro.expr,
            requiredMode: rq.mode,
            requiredExpr: rq.expr,
            invisibleMode: inv.mode,
            invisibleExpr: inv.expr,
            colInvisibleMode: cinv.mode,
            colInvisibleExpr: cinv.expr,
            optional: attrs.optional || "",
            widget: attrs.widget || "",
            sum: attrs.sum || "",
            forceSave: attrs.force_save === "1" || String(attrs.force_save).toLowerCase() === "true",
            groups: attrs.groups || "",
            domain: attrs.domain || "",
            context: attrs.context || "",
            placeholder: attrs.placeholder || "",
            optMinPrecision: parsedOpts.min_precision || "",
            optMaxPrecision: parsedOpts.max_precision || "",
            optWarnFuture: Boolean(parsedOpts.warn_future),
            optShowDate: Boolean(parsedOpts.show_date),
            optShowSeconds: Boolean(parsedOpts.show_seconds),
            optShowTime: parsedOpts.show_time === undefined ? false : Boolean(parsedOpts.show_time),
            optRounding: parsedOpts.rounding !== undefined && parsedOpts.rounding !== null ? String(parsedOpts.rounding) : "",
            optNoOpen: Boolean(parsedOpts.no_open),
            optNoCreate: Boolean(parsedOpts.no_create),
            optNoQuickCreate: Boolean(parsedOpts.no_quick_create),
            optNoCreateEdit: Boolean(parsedOpts.no_create_edit),
            rawExtraOptions: extraOpts,
        };
    }

    onNodeClick(node, ev) {
        ev?.stopPropagation();
        if (this.state.moveModeSourceXpath) {
            this.finishMoveTo(node, "after");
            return;
        }
        this.selectNode(node);
    }

    onTogglePropFlag(key, ev) {
        const checked = ev.target.checked;
        const modeKey = `${key}Mode`;
        this.state.propForm[modeKey] = checked ? "true" : "default";
        if (!checked) {
            this.state.propForm[`${key}Expr`] = "";
        }
    }

    toggleConditionInput(key) {
        this.state.showCond[key] = !this.state.showCond[key];
        const modeKey = `${key}Mode`;
        if (this.state.showCond[key] && this.state.propForm[modeKey] !== "expr") {
            this.state.propForm[modeKey] = "expr";
        }
    }

    async runEdit(operation, payload = {}) {
        this.state.saving = true;
        try {
            const data = await rpc("/ngminhat_taycat_studio/apply_edit", {
                model: this.state.model,
                view_id: this.state.viewId,
                view_type: this.state.viewType,
                operation,
                payload,
                res_id: this.state.resId,
            });
            return this._applyPayload(data);
        } catch (e) {
            this.notification.add(e.message || "Lỗi cập nhật Studio.", { type: "danger" });
            return false;
        } finally {
            this.state.saving = false;
        }
    }

    _resolveModifierValue(mode, expr) {
        if (mode === "default") return "__reset__";
        if (mode === "true") return "1";
        if (mode === "false") return "0";
        return expr || "1";
    }

    _buildSerializedOptions() {
        const p = this.state.propForm;
        const opts = { ...(p.rawExtraOptions || {}) };
        if (this.isSelectedDatetime) {
            if (p.optMinPrecision) opts.min_precision = p.optMinPrecision;
            if (p.optMaxPrecision) opts.max_precision = p.optMaxPrecision;
            if (p.optWarnFuture) opts.warn_future = true;
            if (p.optShowDate) opts.show_date = true;
            if (p.optShowSeconds) opts.show_seconds = true;
            else if (this.state.selectedNode?.attrs?.options?.includes("show_seconds")) opts.show_seconds = false;
            if (p.optShowTime) opts.show_time = true;
            else if (this.state.selectedNode?.attrs?.options?.includes("show_time")) opts.show_time = false;
            if (p.optRounding !== "" && !Number.isNaN(Number(p.optRounding))) {
                opts.rounding = Number(p.optRounding);
            }
        }
        if (this.isSelectedMany2one) {
            if (p.optNoOpen) opts.no_open = true;
            if (p.optNoCreate) opts.no_create = true;
            if (p.optNoQuickCreate) opts.no_quick_create = true;
            if (p.optNoCreateEdit) opts.no_create_edit = true;
        }
        if (Object.keys(opts).length === 0) {
            return "__reset__";
        }
        return JSON.stringify(opts);
    }

    async applySelectedProps() {
        const node = this.state.selectedNode;
        if (!node) return;
        const p = this.state.propForm;
        const attrs = {
            readonly: this._resolveModifierValue(p.readonlyMode, p.readonlyExpr),
            required: this._resolveModifierValue(p.requiredMode, p.requiredExpr),
            invisible: this._resolveModifierValue(p.invisibleMode, p.invisibleExpr),
        };
        if (p.string !== undefined && p.string !== (node.field_info?.string || "")) {
            attrs.string = p.string || "__reset__";
        } else if (node.attrs?.string && p.string === (node.field_info?.string || "")) {
            attrs.string = "__reset__";
        }
        if (node.tag === "field") {
            if (p.help && p.help !== (node.field_info?.help || "")) {
                attrs.help = p.help;
            } else if (node.attrs?.help && (!p.help || p.help === (node.field_info?.help || ""))) {
                attrs.help = "__reset__";
            }
            attrs.class = p.cssClass.trim() ? p.cssClass.trim() : "__reset__";
            if (this.state.viewType === "list") {
                attrs.column_invisible = this._resolveModifierValue(p.colInvisibleMode, p.colInvisibleExpr);
                attrs.optional = p.optional ? p.optional : "__reset__";
                attrs.sum = p.sum ? p.sum : "__reset__";
            }
            attrs.widget = p.widget ? p.widget : "__reset__";
            attrs.force_save = p.forceSave ? "1" : "__reset__";
            attrs.groups = p.groups.trim() ? p.groups.trim() : "__reset__";
            if (this.isSelectedMany2one) {
                attrs.domain = p.domain.trim() ? p.domain.trim() : "__reset__";
                attrs.context = p.context.trim() ? p.context.trim() : "__reset__";
                attrs.placeholder = p.placeholder.trim() ? p.placeholder.trim() : "__reset__";
            }
            if (this.isSelectedDatetime || this.isSelectedMany2one || node.attrs?.options) {
                attrs.options = this._buildSerializedOptions();
            }
        } else {
            attrs.class = p.cssClass.trim() ? p.cssClass.trim() : "__reset__";
            attrs.groups = p.groups.trim() ? p.groups.trim() : "__reset__";
        }

        const ok = await this.runEdit("set_attributes", { xpath: node.xpath, attrs });
        if (ok) {
            this.notification.add("Đã lưu thuộc tính thành công.", { type: "success" });
        }
    }

    async applyViewSettings() {
        const vf = this.state.viewForm;
        const rootXpath = this.state.archTree?.xpath || `//${this.state.viewType}[1]`;
        const attrs = {};
        for (const k of ["create", "edit", "delete", "duplicate"]) {
            attrs[k] = vf[k] === "default" ? "__reset__" : vf[k];
        }
        if (this.state.viewType === "list") {
            attrs.multi_edit = vf.multi_edit === "default" ? "__reset__" : vf.multi_edit;
            attrs.open_form_view = vf.open_form_view === "default" ? "__reset__" : vf.open_form_view;
            attrs.editable = vf.editable === "default" ? "__reset__" : vf.editable;
            attrs.default_order = vf.default_order.trim() ? vf.default_order.trim() : "__reset__";
            attrs.default_group_by = vf.default_group_by.trim() ? vf.default_group_by.trim() : "__reset__";
        }
        const ok = await this.runEdit("set_attributes", { xpath: rootXpath, attrs });
        if (ok) {
            this.notification.add("Đã lưu cài đặt chế độ xem.", { type: "success" });
        }
    }

    onToggleViewCheckbox(key, ev) {
        this.state.viewForm[key] = ev.target.checked ? "1" : "0";
    }

    openAddButtonModal() {
        this.state.newButtonForm = {
            string: "",
            name: "",
            btn_type: "object",
            class: "btn-secondary",
        };
        this.state.showAddButtonModal = true;
    }

    async submitNewButton() {
        const f = this.state.newButtonForm;
        if (!f.string.trim() || !f.name.trim()) {
            this.notification.add("Vui lòng nhập nhãn nút và tên hàm/action.", { type: "warning" });
            return;
        }
        const ok = await this.runEdit("add_button", {
            string: f.string.trim(),
            name: f.name.trim(),
            btn_type: f.btn_type,
            class: f.class,
        });
        if (ok) {
            this.state.showAddButtonModal = false;
            this.notification.add("Đã thêm nút mới.", { type: "success" });
        }
    }

    getDefaultPlacement() {
        if (this.state.selectedNode && this.state.selectedNode.xpath !== this.state.archTree?.xpath) {
            const tag = this.state.selectedNode.tag;
            const pos = ["group", "page", "sheet", "list", "search"].includes(tag) ? "inside" : "after";
            return {
                target_xpath: this.state.selectedNode.xpath,
                position: pos,
                target_label: this.state.selectedNode.attrs?.string || this.state.selectedNode.attrs?.name || tag,
            };
        }
        if (this.state.viewType === "list") {
            const cols = this.listColumns;
            if (cols.length) {
                const last = cols[cols.length - 1];
                return { target_xpath: last.xpath, position: "after", target_label: last.attrs?.name || "cuối bảng" };
            }
            return { target_xpath: "//list[1]", position: "inside", target_label: "Danh sách" };
        }
        if (this.state.viewType === "search") {
            return { target_xpath: "//search[1]", position: "inside", target_label: "Tìm kiếm" };
        }
        const findFirstGroup = (node) => {
            if (!node) return null;
            if (node.tag === "group") return node;
            for (const ch of node.children || []) {
                const g = findFirstGroup(ch);
                if (g) return g;
            }
            return null;
        };
        const grp = findFirstGroup(this.state.archTree);
        if (grp) {
            return { target_xpath: grp.xpath, position: "inside", target_label: grp.attrs?.string || grp.attrs?.name || "Nhóm chính" };
        }
        return { target_xpath: "//sheet[1]", position: "inside", target_label: "Sheet" };
    }

    openNewFieldForm(ttype, customPlacement = null) {
        const placement = customPlacement || this.getDefaultPlacement();
        this.state.newFieldPlacement = placement;
        this.state.newFieldSpec = {
            label: "",
            ttype,
            relation: "",
            relation_field: "",
            selection_options: "moi:Mới\ndang_xu_ly:Đang xử lý\nhoan_tat:Hoàn tất",
            related: "",
            store: false,
            field_readonly: false,
            field_required: false,
            readonly: "",
            required: "",
            invisible: "",
            optional: "show",
            widget: ttype === "many2many" ? "many2many_tags" : "",
        };
        this.state.modelSearch = "";
        this.state.showNewFieldForm = true;
    }

    async submitNewField() {
        if (!this.state.newFieldSpec.label.trim()) {
            this.notification.add("Vui lòng nhập tên nhãn trường.", { type: "warning" });
            return;
        }
        const ok = await this.runEdit("add_new_field", {
            target_xpath: this.state.newFieldPlacement.target_xpath,
            position: this.state.newFieldPlacement.position,
            field_spec: this.state.newFieldSpec,
        });
        if (ok) {
            this.state.showNewFieldForm = false;
            this.notification.add("Đã tạo và thêm trường mới vào view.", { type: "success" });
        }
    }

    async addExistingField(field) {
        const placement = this.getDefaultPlacement();
        const attrs = {};
        if (field.type === "many2many") {
            attrs.widget = "many2many_tags";
        }
        const ok = await this.runEdit("add_existing_field", {
            target_xpath: placement.target_xpath,
            position: placement.position,
            field_name: field.name,
            attrs,
        });
        if (ok) {
            this.notification.add(`Đã thêm trường '${field.string}' vào view.`, { type: "success" });
        }
    }

    async addNotebookPage(notebookNode) {
        const title = window.prompt("Nhập tên Tab mới:", "Thông tin bổ sung");
        if (!title) return;
        await this.runEdit("add_page", {
            target_xpath: notebookNode.xpath,
            position: "inside",
            string: title,
        });
    }

    async addGroupBlock() {
        const title = window.prompt("Nhập tiêu đề Nhóm mới (hoặc để trống):", "Thông tin thêm");
        if (title === null) return;
        await this.runEdit("add_group", {
            target_xpath: "//sheet[1]",
            position: "inside",
            string: title,
        });
    }

    startMoveSelected() {
        if (!this.state.selectedNode) return;
        this.state.moveModeSourceXpath = this.state.selectedNode.xpath;
        this.notification.add("Hãy click vào vị trí/trường đích trên màn hình để di chuyển tới.", { type: "info" });
    }

    async finishMoveTo(targetNode, position = "after") {
        const src = this.state.moveModeSourceXpath;
        this.state.moveModeSourceXpath = null;
        if (!src || src === targetNode.xpath) return;
        const ok = await this.runEdit("move_node", {
            source_xpath: src,
            target_xpath: targetNode.xpath,
            position,
        });
        if (ok) {
            this.notification.add("Đã di chuyển vị trí.", { type: "success" });
        }
    }

    onDragStartNewField(ttype, ev) {
        this.state.dragPayload = { kind: "new_field", ttype };
        ev.dataTransfer?.setData("text/plain", ttype);
    }

    onDragStartExistingField(field, ev) {
        this.state.dragPayload = { kind: "existing_field", field };
        ev.dataTransfer?.setData("text/plain", field.name);
    }

    onDragStartNode(node, ev) {
        ev.stopPropagation();
        this.state.dragPayload = { kind: "move_node", node };
        ev.dataTransfer?.setData("text/plain", node.xpath);
    }

    onDragOver(ev) {
        ev.preventDefault();
    }

    async onDropOnNode(targetNode, position, ev) {
        ev.preventDefault();
        ev.stopPropagation();
        const payload = this.state.dragPayload;
        this.state.dragPayload = null;
        if (!payload) return;
        if (payload.kind === "new_field") {
            this.openNewFieldForm(payload.ttype, {
                target_xpath: targetNode.xpath,
                position,
                target_label: targetNode.attrs?.string || targetNode.attrs?.name || targetNode.tag,
            });
        } else if (payload.kind === "existing_field") {
            const attrs = payload.field.type === "many2many" ? { widget: "many2many_tags" } : {};
            await this.runEdit("add_existing_field", {
                target_xpath: targetNode.xpath,
                position,
                field_name: payload.field.name,
                attrs,
            });
        } else if (payload.kind === "move_node" && payload.node.xpath !== targetNode.xpath) {
            await this.runEdit("move_node", {
                source_xpath: payload.node.xpath,
                target_xpath: targetNode.xpath,
                position,
            });
        }
    }

    async removeSelectedNode() {
        const node = this.state.selectedNode;
        if (!node) return;
        if (!window.confirm("Ẩn / gỡ phần tử này khỏi view?")) return;
        const ok = await this.runEdit("remove_node", { xpath: node.xpath });
        if (ok) {
            this.state.selectedNode = null;
            this.notification.add("Đã gỡ phần tử khỏi view.", { type: "success" });
        }
    }

    async deleteCustomField() {
        const meta = this.selectedFieldMeta;
        if (!meta || !meta.manual || !meta.ir_field_id) return;
        if (!window.confirm(`Xóa vĩnh viễn trường '${meta.string}' (${meta.name}) khỏi database? Dữ liệu của cột này sẽ bị mất.`)) {
            return;
        }
        const ok = await this.runEdit("delete_custom_field", { field_id: meta.ir_field_id });
        if (ok) {
            this.state.selectedNode = null;
            this.notification.add("Đã xóa trường tùy chỉnh.", { type: "success" });
        }
    }

    async undoEdit() {
        const ok = await this.runEdit("undo");
        if (ok) {
            this.notification.add("Đã hoàn tác thao tác vừa rồi.", { type: "info" });
        }
    }

    async resetView() {
        if (!window.confirm("Khôi phục view này về mặc định gốc (xóa toàn bộ chỉnh sửa của Tay Cat Studio trên view này)?")) {
            return;
        }
        const ok = await this.runEdit("reset_view");
        if (ok) {
            this.state.selectedNode = null;
            this.notification.add("Đã khôi phục view về mặc định.", { type: "success" });
        }
    }

    async closeStudio() {
        await this.studio.closeStudio(true);
    }

    nodeBadgeFlags(node) {
        const a = node.attrs || {};
        return {
            readonly: a.readonly && !["0", "false"].includes(String(a.readonly).toLowerCase()),
            required: a.required && !["0", "false"].includes(String(a.required).toLowerCase()),
            invisible:
                (a.invisible && !["0", "false"].includes(String(a.invisible).toLowerCase())) ||
                (a.column_invisible && !["0", "false"].includes(String(a.column_invisible).toLowerCase())),
            optional: a.optional,
            manual: node.field_info?.manual,
        };
    }
}

registry.category("actions").add("ngminhat_taycat_studio.editor", NgminhatTaycatStudioEditor);
