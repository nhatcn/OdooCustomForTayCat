import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { useEmojiPicker } from "@web/core/emoji_picker/emoji_picker";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";
import { Chatter } from "@mail/chatter/web_portal/chatter";
import { SpotlightSearchDialog } from "@ngminhat_knowledge/components/spotlight_dialog/spotlight_dialog";
import { TemplateGalleryDialog } from "@ngminhat_knowledge/components/template_dialog/template_dialog";
import {
    KnowledgeCoverDialog,
    KnowledgeHistoryDialog,
    KnowledgeMoveDialog,
    KnowledgeShareDialog,
} from "@ngminhat_knowledge/components/dialogs/knowledge_dialogs";

/** Recursive Tree Row Component for Sidebar Hierarchy */
export class KnowledgeSidebarItem extends Component {
    static template = "ngminhat_knowledge.SidebarItem";
    static components = { KnowledgeSidebarItem };
    static props = {
        nodeId: { type: Number },
        nodes: { type: Object },
        expandedIds: { type: Object },
        activeId: { type: [Number, Boolean] },
        depth: { type: Number },
        filterQuery: { type: String },
        filterVisibleSet: { type: [Object, { value: null }], optional: true },
        onSelect: { type: Function },
        onToggle: { type: Function },
        onCreateChild: { type: Function },
    };

    get node() {
        return this.props.nodes[this.props.nodeId];
    }

    get visibleChildren() {
        const node = this.node;
        if (!node || !node.child_ids?.length) {
            return [];
        }
        if (!this.props.filterVisibleSet) {
            return node.child_ids;
        }
        return node.child_ids.filter((cid) => this.props.filterVisibleSet.has(cid));
    }

    get hasChildren() {
        return this.visibleChildren.length > 0;
    }

    get isExpanded() {
        if (this.props.filterQuery) {
            return true;
        }
        return this.props.expandedIds.has(this.props.nodeId);
    }

    get isActive() {
        return this.props.activeId === this.props.nodeId;
    }

    get indentStyle() {
        return `padding-left: ${10 + this.props.depth * 14}px;`;
    }
}

export class KnowledgeFormController extends FormController {
    static template = "ngminhat_knowledge.KnowledgeFormView";
    static components = {
        ...FormController.components,
        Chatter,
        Dropdown,
        DropdownItem,
        KnowledgeSidebarItem,
    };

    setup() {
        super.setup();
        this.notification = useService("notification");
        this.emojiBtnRef = useRef("emojiBtn");
        this.canvasScrollRef = useRef("canvasScroll");

        this.homeState = useState({
            loadingTree: true,
            sidebarOpen: true,
            sidebarQuery: "",
            nodes: {},
            roots: { workspace: [], shared: [], private: [] },
            favoriteIds: [],
            covers: [],
            trashCount: 0,
            templateCount: 0,
            defaultArticleId: false,
            expandedIds: new Set(),
            showChatter: false,
            showToc: false,
            tocHeadings: [],
            wordCount: 0,
            readingTimeMin: 1,
            bodyHasH1: false,
            navBack: [],
            navForward: [],
            sectionsOpen: {
                favorites: true,
                workspace: true,
                shared: true,
                private: true,
            },
        });

        this.emojiPicker = useEmojiPicker(this.emojiBtnRef, {
            onSelect: async (codepoints) => {
                await this.setArticleIcon(codepoints);
            },
        });

        useBus(this.env.bus, "KNOWLEDGE:OPEN_ARTICLE", (ev) => {
            const targetId = ev.detail?.id;
            if (targetId) {
                this.openArticle(targetId);
            }
        });

        this._scanTimer = null;
        this._domObserver = null;
        this._titleSyncing = false;
        this._onGlobalKeydown = (ev) => {
            if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") {
                ev.preventDefault();
                this.openSpotlight();
            }
        };

        onWillStart(async () => {
            await this.reloadHomeData(this.props.resId || false);
        });

        onMounted(async () => {
            window.addEventListener("keydown", this._onGlobalKeydown);
            if (!this.model.root.resId && this.homeState.defaultArticleId) {
                await this.model.load({ resId: this.homeState.defaultArticleId });
            }
            this._expandAncestors(this.model.root.resId);
            this._startCanvasObserver();
            this._scanDocumentMetrics();
        });

        onWillUnmount(() => {
            window.removeEventListener("keydown", this._onGlobalKeydown);
            clearTimeout(this._scanTimer);
            this._domObserver?.disconnect();
        });
    }

    async onWillLoadRoot(nextConfiguration) {
        super.onWillLoadRoot(nextConfiguration);
        this._expandAncestors(nextConfiguration.resId);
    }

    async onRecordSaved(record, changes) {
        await super.onRecordSaved(record, changes);
        // If user edited body H1 while name was blank/default, sync name cleanly
        if (changes.body !== undefined) {
            const curName = (record.data.name || "").trim();
            if (!curName || curName === "Untitled" || curName === "Không có tiêu đề") {
                const h1Text = this._extractFirstH1Text();
                if (h1Text) {
                    await this.orm.write("knowledge.article", [record.resId], { name: h1Text });
                    await record.load();
                }
            }
        }
        await this.reloadHomeData(record.resId);
        this._scheduleMetricsScan();
    }

    async reloadHomeData(activeId = false) {
        this.homeState.loadingTree = true;
        try {
            const data = await this.orm.call(
                "knowledge.article",
                "get_knowledge_home_data",
                [activeId || this.model.root?.resId || false]
            );
            this.homeState.nodes = data.nodes || {};
            this.homeState.roots = data.roots || { workspace: [], shared: [], private: [] };
            this.homeState.favoriteIds = data.favorite_ids || [];
            this.homeState.covers = data.covers || [];
            this.homeState.trashCount = data.trash_count || 0;
            this.homeState.templateCount = data.template_count || 0;
            this.homeState.defaultArticleId = data.default_article_id || false;
            this._expandAncestors(this.model.root?.resId);
        } finally {
            this.homeState.loadingTree = false;
        }
    }

    _expandAncestors(articleId) {
        let curId = articleId;
        const seen = new Set();
        while (curId && this.homeState.nodes[curId] && !seen.has(curId)) {
            seen.add(curId);
            const pid = this.homeState.nodes[curId].parent_id;
            if (pid) {
                this.homeState.expandedIds.add(pid);
            }
            curId = pid;
        }
    }

    _startCanvasObserver() {
        const container = this.canvasScrollRef.el;
        if (!container) {
            return;
        }
        this._domObserver = new MutationObserver(() => {
            this._scheduleMetricsScan();
        });
        this._domObserver.observe(container, {
            childList: true,
            subtree: true,
            characterData: true,
        });
    }

    _scheduleMetricsScan() {
        clearTimeout(this._scanTimer);
        this._scanTimer = setTimeout(() => this._scanDocumentMetrics(), 250);
    }

    _getEditableOrReadonlyRoot() {
        const container = this.canvasScrollRef.el;
        if (!container) {
            return null;
        }
        return (
            container.querySelector(".o_knowledge_form_body .note-editable") ||
            container.querySelector(".o_knowledge_form_body .o_readonly") ||
            container.querySelector(".o_knowledge_form_body")
        );
    }

    _extractFirstH1Text() {
        const root = this._getEditableOrReadonlyRoot();
        const h1 = root?.querySelector("h1");
        return h1 ? (h1.textContent || "").trim().slice(0, 120) : "";
    }

    _scanDocumentMetrics() {
        const root = this._getEditableOrReadonlyRoot();
        if (!root) {
            return;
        }
        const headings = [];
        const hEls = root.querySelectorAll("h1, h2, h3, h4");
        hEls.forEach((el, idx) => {
            const text = (el.textContent || "").trim();
            if (text) {
                headings.push({
                    idx,
                    level: parseInt(el.tagName.substring(1), 10) || 1,
                    text,
                });
            }
        });
        this.homeState.tocHeadings = headings;
        this.homeState.bodyHasH1 = Boolean(
            Array.from(root.querySelectorAll("h1")).some((el) => (el.textContent || "").trim().length > 0)
        );
        const fullText = (root.innerText || root.textContent || "").trim();
        const words = fullText ? fullText.split(/\s+/).filter(Boolean).length : 0;
        this.homeState.wordCount = words;
        this.homeState.readingTimeMin = Math.max(1, Math.round(words / 200));
    }

    scrollToHeading(headingIdx) {
        const root = this._getEditableOrReadonlyRoot();
        if (!root) {
            return;
        }
        const hEls = root.querySelectorAll("h1, h2, h3, h4");
        const target = hEls[headingIdx];
        if (target) {
            target.scrollIntoView({ behavior: "smooth", block: "start" });
        }
    }

    get currentId() {
        return this.model.root?.resId || false;
    }

    get currentRecord() {
        return this.model.root?.data || {};
    }

    get breadcrumbs() {
        const res = [];
        let curId = this.currentId;
        const seen = new Set();
        while (curId && this.homeState.nodes[curId] && !seen.has(curId)) {
            seen.add(curId);
            const n = this.homeState.nodes[curId];
            res.unshift({ id: n.id, name: n.name, icon: n.icon });
            curId = n.parent_id;
        }
        if (!res.length && this.currentId) {
            res.push({
                id: this.currentId,
                name: this.currentRecord.name || "Không có tiêu đề",
                icon: this.currentRecord.icon || "",
            });
        }
        return res;
    }

    get activeChildNodes() {
        const cur = this.homeState.nodes[this.currentId];
        if (!cur || !cur.child_ids?.length) {
            return [];
        }
        return cur.child_ids
            .map((cid) => this.homeState.nodes[cid])
            .filter(Boolean);
    }

    get filterVisibleSet() {
        const q = (this.homeState.sidebarQuery || "").trim().toLowerCase();
        if (!q) {
            return null;
        }
        const visible = new Set();
        for (const node of Object.values(this.homeState.nodes)) {
            if ((node.name || "").toLowerCase().includes(q)) {
                let cur = node;
                const seen = new Set();
                while (cur && !seen.has(cur.id)) {
                    seen.add(cur.id);
                    visible.add(cur.id);
                    cur = cur.parent_id ? this.homeState.nodes[cur.parent_id] : null;
                }
            }
        }
        return visible;
    }

    filteredRootIds(sectionKey) {
        const ids = this.homeState.roots[sectionKey] || [];
        const vset = this.filterVisibleSet;
        if (!vset) {
            return ids;
        }
        return ids.filter((id) => vset.has(id));
    }

    get filteredFavoriteNodes() {
        const q = (this.homeState.sidebarQuery || "").trim().toLowerCase();
        return this.homeState.favoriteIds
            .map((id) => this.homeState.nodes[id])
            .filter(Boolean)
            .filter((n) => !q || (n.name || "").toLowerCase().includes(q));
    }

    toggleSidebar() {
        this.homeState.sidebarOpen = !this.homeState.sidebarOpen;
    }

    toggleSection(key) {
        this.homeState.sectionsOpen[key] = !this.homeState.sectionsOpen[key];
    }

    toggleNodeExpand(nodeId) {
        if (this.homeState.expandedIds.has(nodeId)) {
            this.homeState.expandedIds.delete(nodeId);
        } else {
            this.homeState.expandedIds.add(nodeId);
        }
    }

    async openArticle(articleId, { recordHistory = true } = {}) {
        if (!articleId || articleId === this.currentId) {
            return;
        }
        const prevId = this.currentId;
        if (await this.model.root.isDirty()) {
            await this.model.root.save({ onError: this.onSaveError.bind(this) });
        }
        if (recordHistory && prevId) {
            this.homeState.navBack.push(prevId);
            if (this.homeState.navBack.length > 30) {
                this.homeState.navBack.shift();
            }
            this.homeState.navForward = [];
        }
        await this.model.load({ resId: articleId });
        this._expandAncestors(articleId);
        this.canvasScrollRef.el?.scrollTo({ top: 0 });
        this._scheduleMetricsScan();
    }

    async goBack() {
        const prevId = this.homeState.navBack.pop();
        if (!prevId) {
            return;
        }
        if (this.currentId) {
            this.homeState.navForward.push(this.currentId);
        }
        await this.openArticle(prevId, { recordHistory: false });
    }

    async goForward() {
        const nextId = this.homeState.navForward.pop();
        if (!nextId) {
            return;
        }
        if (this.currentId) {
            this.homeState.navBack.push(this.currentId);
        }
        await this.openArticle(nextId, { recordHistory: false });
    }

    async createArticle(category = "workspace", parentId = false) {
        if (await this.model.root.isDirty()) {
            await this.model.root.save({ onError: this.onSaveError.bind(this) });
        }
        const newId = await this.orm.call(
            "knowledge.article",
            "action_create_article",
            [],
            {
                category,
                parent_id: parentId || false,
                title: "Bài viết mới",
            }
        );
        if (parentId) {
            this.homeState.expandedIds.add(parentId);
        }
        await this.reloadHomeData(newId);
        await this.openArticle(newId);
    }

    async onTitleInput(ev) {
        const val = ev.target.value;
        if (this.currentId && this.homeState.nodes[this.currentId]) {
            this.homeState.nodes[this.currentId].name = val || "Không có tiêu đề";
        }
        clearTimeout(this._titleTimer);
        this._titleTimer = setTimeout(async () => {
            await this.model.root.update({ name: val });
        }, 250);
    }

    async onTitleChange(ev) {
        clearTimeout(this._titleTimer);
        await this.model.root.update({ name: ev.target.value });
    }

    async toggleFavorite() {
        if (!this.currentId) {
            return;
        }
        await this.orm.call("knowledge.article", "action_toggle_favorite", [[this.currentId]]);
        await this.model.root.load();
        await this.reloadHomeData(this.currentId);
    }

    toggleChatter() {
        this.homeState.showChatter = !this.homeState.showChatter;
        if (this.homeState.showChatter) {
            this.homeState.showToc = false;
        }
    }

    toggleToc() {
        this._scanDocumentMetrics();
        this.homeState.showToc = !this.homeState.showToc;
        if (this.homeState.showToc) {
            this.homeState.showChatter = false;
        }
    }

    async toggleFullWidth() {
        const cur = Boolean(this.currentRecord.full_width);
        await this.model.root.update({ full_width: !cur });
        await this.save();
    }

    async toggleLock() {
        const cur = Boolean(this.currentRecord.is_locked);
        await this.model.root.update({ is_locked: !cur });
        await this.save();
        this.notification.add(
            !cur ? "Đã khóa chỉnh sửa nội dung bài viết." : "Đã mở khóa chỉnh sửa bài viết.",
            { type: "info" }
        );
    }

    async setArticleIcon(iconChar) {
        if (!this.currentId) {
            return;
        }
        await this.model.root.update({ icon: iconChar || false });
        await this.save();
        await this.reloadHomeData(this.currentId);
    }

    openSpotlight() {
        this.dialogService.add(SpotlightSearchDialog, {
            onSelectArticle: (id) => this.openArticle(id),
            onCreateArticle: () => this.createArticle("workspace", false),
            onOpenTemplates: () => this.openTemplateGallery(),
            onOpenTrash: () => this.openTrash(),
        });
    }

    openTemplateGallery(parentId = false) {
        this.dialogService.add(TemplateGalleryDialog, {
            parentId,
            targetCategory: this.currentRecord.category === "private" ? "private" : "workspace",
            onUseTemplate: async (newId) => {
                await this.reloadHomeData(newId);
                await this.openArticle(newId);
            },
        });
    }

    openShareDialog() {
        if (!this.currentId) {
            return;
        }
        this.dialogService.add(KnowledgeShareDialog, {
            articleId: this.currentId,
            articleName: this.currentRecord.name || "",
            onChanged: async () => {
                await this.model.root.load();
                await this.reloadHomeData(this.currentId);
            },
        });
    }

    openHistoryDialog() {
        if (!this.currentId) {
            return;
        }
        this.dialogService.add(KnowledgeHistoryDialog, {
            articleId: this.currentId,
            onRestored: async () => {
                await this.model.root.load();
                this._scheduleMetricsScan();
                this.notification.add("Đã khôi phục nội dung phiên bản đã chọn.", { type: "success" });
            },
        });
    }

    openMoveDialog() {
        if (!this.currentId) {
            return;
        }
        this.dialogService.add(KnowledgeMoveDialog, {
            articleId: this.currentId,
            nodes: this.homeState.nodes,
            roots: this.homeState.roots,
            onMoved: async () => {
                await this.model.root.load();
                await this.reloadHomeData(this.currentId);
                this.notification.add("Đã di chuyển bài viết.", { type: "success" });
            },
        });
    }

    openCoverDialog() {
        if (!this.currentId) {
            return;
        }
        this.dialogService.add(KnowledgeCoverDialog, {
            articleId: this.currentId,
            covers: this.homeState.covers,
            currentCoverUrl: this.currentRecord.cover_image_url || "",
            onCoverUpdated: async () => {
                await this.model.root.load();
            },
        });
    }

    async duplicateCurrentArticle() {
        if (!this.currentId) {
            return;
        }
        if (await this.model.root.isDirty()) {
            await this.model.root.save({ onError: this.onSaveError.bind(this) });
        }
        const newId = await this.orm.call(
            "knowledge.article",
            "action_duplicate_article",
            [[this.currentId]]
        );
        await this.reloadHomeData(newId);
        await this.openArticle(newId);
        this.notification.add("Đã nhân bản bài viết.", { type: "success" });
    }

    exportArticle(fmt) {
        if (!this.currentId) {
            return;
        }
        window.open(`/ngminhat_knowledge/export/${this.currentId}?fmt=${fmt}`, "_blank");
    }

    async sendCurrentToTrash() {
        if (!this.currentId) {
            return;
        }
        const idToTrash = this.currentId;
        await this.orm.call("knowledge.article", "action_send_to_trash", [[idToTrash]]);
        await this.reloadHomeData(false);
        this.notification.add("Đã chuyển bài viết vào Thùng rác.", { type: "warning" });
        if (this.homeState.defaultArticleId) {
            await this.model.load({ resId: this.homeState.defaultArticleId });
            this._scheduleMetricsScan();
        } else {
            await this.openSearchList();
        }
    }

    async openSearchList() {
        await this.actionService.doAction("ngminhat_knowledge.action_knowledge_articles_search");
    }

    async openTrash() {
        await this.actionService.doAction("ngminhat_knowledge.action_knowledge_trash");
    }
}

export const knowledgeFormView = {
    ...formView,
    Controller: KnowledgeFormController,
};

registry.category("views").add("knowledge_article_form", knowledgeFormView);
