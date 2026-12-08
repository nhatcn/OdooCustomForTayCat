import { Component, markup, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

/** Share Permissions & Members Dialog */
export class KnowledgeShareDialog extends Component {
    static template = "ngminhat_knowledge.ShareDialog";
    static components = { Dialog };
    static props = {
        close: { type: Function },
        articleId: { type: Number },
        articleName: { type: String, optional: true },
        onChanged: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            loading: true,
            saving: false,
            internal_permission: "write",
            category: "workspace",
            members: [],
            candidates: [],
            selectedPartnerId: "",
            invitePermission: "read",
            inviteMessage: "",
            copiedLink: false,
        });

        onWillStart(async () => {
            await this.reload();
        });
    }

    async reload() {
        this.state.loading = true;
        try {
            const data = await this.orm.call(
                "knowledge.article",
                "get_share_data",
                [[this.props.articleId]]
            );
            this._applyData(data);
        } finally {
            this.state.loading = false;
        }
    }

    _applyData(data) {
        this.state.internal_permission = data.internal_permission || "write";
        this.state.category = data.category || "workspace";
        this.state.members = data.members || [];
        this.state.candidates = data.candidates || [];
    }

    async onChangeInternalPermission(ev) {
        const val = ev.target.value;
        this.state.saving = true;
        try {
            const data = await this.orm.call(
                "knowledge.article",
                "action_share_update",
                [[this.props.articleId]],
                { internal_permission: val }
            );
            this._applyData(data);
            this.props.onChanged?.();
        } finally {
            this.state.saving = false;
        }
    }

    async onInvitePartner() {
        if (!this.state.selectedPartnerId) {
            return;
        }
        this.state.saving = true;
        try {
            const data = await this.orm.call(
                "knowledge.article",
                "action_share_update",
                [[this.props.articleId]],
                {
                    invite_partner_ids: [parseInt(this.state.selectedPartnerId, 10)],
                    invite_permission: this.state.invitePermission,
                    message: this.state.inviteMessage || undefined,
                }
            );
            this.state.selectedPartnerId = "";
            this.state.inviteMessage = "";
            this._applyData(data);
            this.props.onChanged?.();
        } finally {
            this.state.saving = false;
        }
    }

    async onUpdateMemberPerm(memberId, ev) {
        const perm = ev.target.value;
        this.state.saving = true;
        try {
            const data = await this.orm.call(
                "knowledge.article",
                "action_share_update",
                [[this.props.articleId]],
                { member_updates: { [String(memberId)]: perm } }
            );
            this._applyData(data);
            this.props.onChanged?.();
        } finally {
            this.state.saving = false;
        }
    }

    async onRemoveMember(memberId) {
        this.state.saving = true;
        try {
            const data = await this.orm.call(
                "knowledge.article",
                "action_share_update",
                [[this.props.articleId]],
                { remove_member_id: memberId }
            );
            this._applyData(data);
            this.props.onChanged?.();
        } finally {
            this.state.saving = false;
        }
    }

    async onCopyLink() {
        const url = `${window.location.origin}/odoo/knowledge.article/${this.props.articleId}`;
        try {
            await navigator.clipboard?.writeText(url);
            this.state.copiedLink = true;
            this.notification.add("Đã sao chép liên kết bài viết.", { type: "success" });
            setTimeout(() => {
                this.state.copiedLink = false;
            }, 1500);
        } catch {
            this.notification.add(url, { type: "info" });
        }
    }
}

/** Revision History Dialog */
export class KnowledgeHistoryDialog extends Component {
    static template = "ngminhat_knowledge.HistoryDialog";
    static components = { Dialog };
    static props = {
        close: { type: Function },
        articleId: { type: Number },
        onRestored: { type: Function },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            loading: true,
            revisions: [],
            selectedIdx: 0,
            lastUser: "",
            lastDate: "",
            legacyCount: 0,
            restoring: false,
        });

        onWillStart(async () => {
            try {
                const data = await this.orm.call(
                    "knowledge.article",
                    "get_article_history",
                    [[this.props.articleId]]
                );
                this.state.revisions = data?.revisions || [];
                this.state.lastUser = data?.last_edition_user || "";
                this.state.lastDate = data?.last_edition_date || "";
                this.state.legacyCount = data?.legacy_patch_count || 0;
            } finally {
                this.state.loading = false;
            }
        });
    }

    get selectedRevision() {
        return this.state.revisions[this.state.selectedIdx] || null;
    }

    get selectedPreview() {
        return markup(this.selectedRevision?.body || "<p>Không có nội dung xem trước.</p>");
    }

    async restoreSelected() {
        if (!this.selectedRevision || this.state.restoring) {
            return;
        }
        this.state.restoring = true;
        try {
            const ok = await this.orm.call(
                "knowledge.article",
                "action_restore_revision",
                [[this.props.articleId], this.state.selectedIdx]
            );
            if (ok) {
                this.props.close();
                this.props.onRestored();
            }
        } finally {
            this.state.restoring = false;
        }
    }
}

/** Move Article Dialog */
export class KnowledgeMoveDialog extends Component {
    static template = "ngminhat_knowledge.MoveDialog";
    static components = { Dialog };
    static props = {
        close: { type: Function },
        articleId: { type: Number },
        nodes: { type: Object },
        roots: { type: Object },
        onMoved: { type: Function },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            search: "",
            mode: "workspace", // 'workspace' | 'private' | 'parent'
            selectedParentId: false,
            moving: false,
        });
    }

    get selectableArticles() {
        const q = (this.state.search || "").trim().toLowerCase();
        const excluded = new Set([this.props.articleId]);
        // Exclude descendants of current article
        const walk = (id) => {
            excluded.add(id);
            for (const cid of this.props.nodes[id]?.child_ids || []) {
                walk(cid);
            }
        };
        walk(this.props.articleId);

        return Object.values(this.props.nodes)
            .filter((n) => !excluded.has(n.id))
            .filter((n) => !q || (n.name || "").toLowerCase().includes(q))
            .slice(0, 60);
    }

    async confirmMove() {
        this.state.moving = true;
        try {
            const parentId = this.state.mode === "parent" ? this.state.selectedParentId : false;
            const category = this.state.mode === "private" ? "private" : "workspace";
            await this.orm.call(
                "knowledge.article",
                "action_move_article",
                [[this.props.articleId], parentId, category]
            );
            this.props.close();
            this.props.onMoved();
        } finally {
            this.state.moving = false;
        }
    }
}

/** Cover Picker & Upload Dialog */
export class KnowledgeCoverDialog extends Component {
    static template = "ngminhat_knowledge.CoverDialog";
    static components = { Dialog };
    static props = {
        close: { type: Function },
        articleId: { type: Number },
        covers: { type: Array },
        currentCoverUrl: { type: String, optional: true },
        onCoverUpdated: { type: Function },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({ uploading: false });
    }

    async selectCover(coverId) {
        await this.orm.write("knowledge.article", [this.props.articleId], {
            cover_image_id: coverId,
        });
        this.props.close();
        this.props.onCoverUpdated();
    }

    async removeCover() {
        await this.orm.write("knowledge.article", [this.props.articleId], {
            cover_image_id: false,
        });
        this.props.close();
        this.props.onCoverUpdated();
    }

    async onFileChange(ev) {
        const file = ev.target.files?.[0];
        if (!file) {
            return;
        }
        this.state.uploading = true;
        try {
            const b64 = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => {
                    const res = String(reader.result || "");
                    resolve(res.includes(",") ? res.split(",")[1] : res);
                };
                reader.onerror = reject;
                reader.readAsDataURL(file);
            });
            const attId = await this.orm.create("ir.attachment", [
                {
                    name: file.name,
                    datas: b64,
                    res_model: "knowledge.cover",
                },
            ]);
            await this.orm.call(
                "knowledge.article",
                "action_set_cover_from_attachment",
                [[this.props.articleId], Array.isArray(attId) ? attId[0] : attId]
            );
            this.props.close();
            this.props.onCoverUpdated();
        } finally {
            this.state.uploading = false;
        }
    }
}
