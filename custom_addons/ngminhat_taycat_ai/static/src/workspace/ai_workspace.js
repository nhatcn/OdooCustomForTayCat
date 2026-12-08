import { Component, onWillStart, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";
import { AiChatPanel } from "@ngminhat_taycat_ai/components/ai_chat_panel";

export class AiWorkspace extends Component {
    static template = "ngminhat_taycat_ai.Workspace";
    static components = { AiChatPanel };
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");

        this.state = useState({
            sidebarOpen: true,
            searchQuery: "",
            conversations: [],
            activeConversation: null,
            sending: false,
            renamingId: null,
            renameText: "",
            status: {
                configured: true,
                provider: "gemini",
                model: "",
                is_system: false,
                user_name: "",
                company_name: "",
            },
        });

        useBus(this.env.bus, "TAYCAT_AI:UPDATED", async () => {
            await this.reloadList();
        });

        onWillStart(async () => {
            await this.initLoad();
        });
    }

    async initLoad() {
        const [status, convs] = await Promise.all([
            this.orm.call("ngminhat.taycat.ai.conversation", "get_quick_status", []),
            this.orm.call("ngminhat.taycat.ai.conversation", "get_sidebar_conversations", [60]),
        ]);
        this.state.status = status;
        this.state.conversations = convs || [];
        if (this.state.conversations.length) {
            await this.selectConversation(this.state.conversations[0].id);
        } else {
            this.state.activeConversation = { id: false, name: "Cuộc trò chuyện mới", messages: [] };
        }
    }

    async reloadList() {
        const convs = await this.orm.call(
            "ngminhat.taycat.ai.conversation",
            "get_sidebar_conversations",
            [60]
        );
        this.state.conversations = convs || [];
    }

    get filteredConversations() {
        const q = (this.state.searchQuery || "").trim().toLowerCase();
        if (!q) {
            return this.state.conversations;
        }
        return this.state.conversations.filter((c) => (c.name || "").toLowerCase().includes(q));
    }

    async selectConversation(convId) {
        const detail = await this.orm.call(
            "ngminhat.taycat.ai.conversation",
            "get_conversation_detail",
            [[convId]]
        );
        this.state.activeConversation = detail;
    }

    createNewConversation() {
        this.state.activeConversation = { id: false, name: "Cuộc trò chuyện mới", messages: [] };
    }

    async togglePin(conv, ev) {
        ev.stopPropagation();
        await this.orm.call("ngminhat.taycat.ai.conversation", "action_toggle_pin", [[conv.id]]);
        await this.reloadList();
    }

    startRename(conv, ev) {
        ev.stopPropagation();
        this.state.renamingId = conv.id;
        this.state.renameText = conv.name || "";
    }

    async commitRename(conv) {
        const val = (this.state.renameText || "").trim();
        this.state.renamingId = null;
        if (!val) {
            return;
        }
        await this.orm.call("ngminhat.taycat.ai.conversation", "action_rename", [[conv.id], val]);
        await this.reloadList();
        if (this.state.activeConversation?.id === conv.id) {
            this.state.activeConversation.name = val;
        }
    }

    async deleteConversation(conv, ev) {
        ev.stopPropagation();
        await this.orm.unlink("ngminhat.taycat.ai.conversation", [conv.id]);
        await this.reloadList();
        if (this.state.activeConversation?.id === conv.id) {
            if (this.state.conversations.length) {
                await this.selectConversation(this.state.conversations[0].id);
            } else {
                this.createNewConversation();
            }
        }
    }

    async onSend(promptText, opts = {}) {
        if (this.state.sending) {
            return;
        }
        this.state.sending = true;
        try {
            if (!this.state.activeConversation?.id) {
                const created = await this.orm.call(
                    "ngminhat.taycat.ai.conversation",
                    "create_new_conversation",
                    []
                );
                this.state.activeConversation = created;
            }
            this.state.activeConversation.messages = [
                ...(this.state.activeConversation.messages || []),
                { id: `tmp_${Date.now()}`, role: "user", content: promptText },
            ];
            const updated = await this.orm.call(
                "ngminhat.taycat.ai.conversation",
                "send_user_message",
                [[this.state.activeConversation.id], promptText],
                { fast_mode: opts.fastMode !== undefined ? Boolean(opts.fastMode) : true }
            );
            this.state.activeConversation = updated;
            await this.reloadList();
        } finally {
            this.state.sending = false;
        }
    }

    exportConversationMarkdown() {
        const conv = this.state.activeConversation;
        if (!conv || !conv.messages?.length) {
            return;
        }
        const lines = [`# ${conv.name || "Cuộc trò chuyện AI"}\n`];
        for (const m of conv.messages) {
            lines.push(`## ${m.role === "user" ? "Người dùng" : "Trợ lý AI"}\n\n${m.content}\n`);
        }
        const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${(conv.name || "ai_chat").replace(/[^a-zA-Z0-9_-]+/g, "_")}.md`;
        a.click();
        URL.revokeObjectURL(url);
    }

    async openSettings() {
        await this.actionService.doAction("ngminhat_taycat_ai.action_ai_config_settings");
    }

    async openRecord(model, resId) {
        await this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: model,
            res_id: resId,
            views: [[false, "form"]],
            target: "current",
        });
    }
}

registry.category("actions").add("ngminhat_taycat_ai.workspace", AiWorkspace);
