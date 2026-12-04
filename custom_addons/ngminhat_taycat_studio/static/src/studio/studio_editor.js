/** @odoo-module **/

import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const NEW_FIELD_TYPES = [
    { ttype: "char", label: "Văn bản ngắn", icon: "fa-font" },
    { ttype: "text", label: "Văn bản dài", icon: "fa-align-left" },
    { ttype: "html", label: "HTML", icon: "fa-code" },
    { ttype: "integer", label: "Số nguyên", icon: "fa-hashtag" },
    { ttype: "float", label: "Số thập phân", icon: "fa-calculator" },
    { ttype: "monetary", label: "Tiền tệ", icon: "fa-money" },
    { ttype: "boolean", label: "Checkbox", icon: "fa-check-square-o" },
    { ttype: "date", label: "Ngày", icon: "fa-calendar" },
    { ttype: "datetime", label: "Ngày & Giờ", icon: "fa-clock-o" },
    { ttype: "selection", label: "Lựa chọn", icon: "fa-list-ul" },
    { ttype: "many2one", label: "Liên kết (M2O)", icon: "fa-link" },
    { ttype: "many2many", label: "Nhiều thẻ (M2M)", icon: "fa-tags" },
    { ttype: "one2many", label: "Bảng con (O2M)", icon: "fa-table" },
    { ttype: "related", label: "Liên quan (Related)", icon: "fa-share-alt" },
];

const WIDGET_CHOICES = [
    "",
    "many2many_tags",
    "badge",
    "boolean_toggle",
    "monetary",
    "datetime",
    "date",
    "remaining_days",
    "handle",
    "image",
    "email",
    "phone",
    "url",
    "selection",
    "radio",
    "statusbar",
    "progressbar",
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
            archTree: null,
            allFields: [],
            targetModels: [],
            groups: [],
            hasStudioView: false,
            historyCount: 0,
            activeTab: "add", // 'add' | 'props' | 'view'
            fieldSearch: "",
            modelSearch: "",
            selectedNode: null,
            activeNotebookPages: {},
            dragPayload: null,
            moveModeSourceXpath: null,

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

            // Quick properties form bound to selectedNode
            propForm: {
                string: "",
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
            },

            // View-level settings form
            viewForm: {
                multi_edit: "default",
                editable: "default",
                open_form_view: "default",
                default_order: "",
                create: "default",
                edit: "default",
                delete: "default",
                duplicate: "default",
            },
        });

        this.newFieldTypes = NEW_FIELD_TYPES;
        this.widgetChoices = WIDGET_CHOICES;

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
        this.state.viewForm = {
            multi_edit: toTri(attrs.multi_edit),
            editable: attrs.editable || "default",
            open_form_view: toTri(attrs.open_form_view),
            default_order: attrs.default_order || "",
            create: toTri(attrs.create),
            edit: toTri(attrs.edit),
            delete: toTri(attrs.delete),
            duplicate: toTri(attrs.duplicate),
        };
    }

    async switchStudioViewType(newType) {
        if (newType === this.state.viewType) return;
        this.state.viewType = newType;
        this.state.viewId = false;
        this.state.selectedNode = null;
        this.state.moveModeSourceXpath = null;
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

    get selectedFieldMeta() {
        const node = this.state.selectedNode;
        if (!node || node.tag !== "field") return null;
        return this.state.allFields.find((f) => f.name === node.attrs?.name) || null;
    }

    get listColumns() {
        if (!this.state.archTree || this.state.viewType !== "list") return [];
        return (this.state.archTree.children || []).filter(
            (n) => ["field", "button", "widget"].includes(n.tag)
        );
    }

    get searchItems() {
        if (!this.state.archTree || this.state.viewType !== "search") return [];
        return this.state.archTree.children || [];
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

        this.state.propForm = {
            string: attrs.string || node.field_info?.string || "",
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

    async runEdit(operation, payload = {}) {
        this.state.saving = true;
        try {
            const data = await rpc("/ngminhat_taycat_studio/apply_edit", {
                model: this.state.model,
                view_id: this.state.viewId,
                view_type: this.state.viewType,
                operation,
                payload,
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
        if (this.state.viewType === "list") {
            attrs.column_invisible = this._resolveModifierValue(p.colInvisibleMode, p.colInvisibleExpr);
            attrs.optional = p.optional ? p.optional : "__reset__";
            attrs.sum = p.sum ? p.sum : "__reset__";
        }
        attrs.widget = p.widget ? p.widget : "__reset__";
        attrs.force_save = p.forceSave ? "1" : "__reset__";
        attrs.groups = p.groups ? p.groups : "__reset__";

        const ok = await this.runEdit("set_attributes", { xpath: node.xpath, attrs });
        if (ok) {
            this.notification.add("Đã lưu thuộc tính.", { type: "success" });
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
            attrs.editable = vf.editable === "default" ? "__remove__" : vf.editable;
            attrs.default_order = vf.default_order.trim() ? vf.default_order.trim() : "__reset__";
        }
        const ok = await this.runEdit("set_attributes", { xpath: rootXpath, attrs });
        if (ok) {
            this.notification.add("Đã lưu cài đặt View.", { type: "success" });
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
        // Form fallback: first group inside sheet, or sheet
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
        const placement = this.getDefaultPlacement();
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

    // Drag & drop support from Sidebar or Canvas nodes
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
