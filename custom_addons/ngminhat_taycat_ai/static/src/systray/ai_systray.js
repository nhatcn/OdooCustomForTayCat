import { Component, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useBus, useService } from "@web/core/utils/hooks";
import { AiChatPanel } from "@ngminhat_taycat_ai/components/ai_chat_panel";

export class AiSystray extends Component {
    static template = "ngminhat_taycat_ai.Systray";
    static components = { AiChatPanel };
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");

        this.state = useState({
            open: false,
            wide: false,
            sending: false,
            status: {
                configured: true,
                provider: "gemini",
                model: "",
                is_system: false,
                user_name: "",
                company_name: "",
            },
            conversation: null,
            activeContext: {
                model: "",
                resId: 0,
                label: "",
                enabled: true,
            },
        });

        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => {
            this.render();
            if (this.state.open) {
                this.refreshScreenContext();
            }
        });

        useBus(this.env.bus, "TAYCAT_AI:UPDATED", async (ev) => {
            const convId = ev.detail?.conversationId;
            if (this.state.open && convId && this.state.conversation?.id === convId) {
                await this.loadConversation(convId);
            }
        });

        this._onKeydown = (ev) => {
            if (ev.altKey && ev.key.toLowerCase() === "a") {
                ev.preventDefault();
                this.toggleDrawer();
            }
        };
        window.addEventListener("keydown", this._onKeydown);
        onWillUnmount(() => window.removeEventListener("keydown", this._onKeydown));
    }

    get isFullWorkspace() {
        const tag = this.actionService.currentController?.action?.tag;
        return tag === "ngminhat_taycat_ai.workspace" || tag === "ngminhat_taycat_packing.board";
    }

    async refreshScreenContext() {
        const current = this.actionService.currentController;
        const model = current?.props?.resModel || current?.action?.res_model || "";
        const resId = current?.props?.resId || 0;
        if (!model || model.startsWith("ngminhat.taycat.ai.")) {
            this.state.activeContext.model = "";
            this.state.activeContext.resId = 0;
            this.state.activeContext.label = "";
            return;
        }
        this.state.activeContext.model = model;
        this.state.activeContext.resId = resId;
        try {
            const label = await this.orm.call(
                "ngminhat.taycat.ai.conversation",
                "resolve_active_record_label",
                [model, resId || false]
            );
            this.state.activeContext.label = label || model;
        } catch {
            this.state.activeContext.label = model;
        }
    }

    async ensureLoaded() {
        const status = await this.orm.call("ngminhat.taycat.ai.conversation", "get_quick_status", []);
        this.state.status = status;
        if (!this.state.conversation) {
            const list = await this.orm.call(
                "ngminhat.taycat.ai.conversation",
                "get_sidebar_conversations",
                [1]
            );
            if (list.length) {
                await this.loadConversation(list[0].id);
            } else {
                this.state.conversation = { id: false, name: "Cuộc trò chuyện mới", messages: [] };
            }
        }
    }

    async loadConversation(convId) {
        const detail = await this.orm.call(
            "ngminhat.taycat.ai.conversation",
            "get_conversation_detail",
            [[convId]]
        );
        this.state.conversation = detail;
    }

    async toggleDrawer() {
        this.state.open = !this.state.open;
        if (this.state.open) {
            await Promise.all([this.ensureLoaded(), this.refreshScreenContext()]);
        }
    }

    startNewChat() {
        this.state.conversation = { id: false, name: "Cuộc trò chuyện mới", messages: [] };
    }

    toggleContext() {
        this.state.activeContext.enabled = !this.state.activeContext.enabled;
    }

    async onSend(promptText, opts = {}) {
        if (this.state.sending) {
            return;
        }
        this.state.sending = true;
        try {
            const useCtx = this.state.activeContext.enabled && this.state.activeContext.model;
            const cModel = useCtx ? this.state.activeContext.model : false;
            const cResId = useCtx ? this.state.activeContext.resId || false : false;
            const cLabel = useCtx ? this.state.activeContext.label || false : false;

            if (!this.state.conversation?.id) {
                const created = await this.orm.call(
                    "ngminhat.taycat.ai.conversation",
                    "create_new_conversation",
                    [],
                    { context_model: cModel, context_res_id: cResId, context_label: cLabel }
                );
                this.state.conversation = created;
            }

            // Optimistically show user message right away while waiting for LLM
            this.state.conversation.messages = [
                ...(this.state.conversation.messages || []),
                { id: `tmp_${Date.now()}`, role: "user", content: promptText },
            ];

            const updated = await this.orm.call(
                "ngminhat.taycat.ai.conversation",
                "send_user_message",
                [[this.state.conversation.id], promptText],
                {
                    context_model: cModel,
                    context_res_id: cResId,
                    context_label: cLabel,
                    fast_mode: opts.fastMode !== undefined ? Boolean(opts.fastMode) : true,
                }
            );
            this.state.conversation = updated;
            this.env.bus.trigger("TAYCAT_AI:UPDATED", { conversationId: updated.id });
        } finally {
            this.state.sending = false;
        }
    }

    async openFullWorkspace() {
        this.state.open = false;
        await this.actionService.doAction("ngminhat_taycat_ai.action_ai_workspace");
    }

    async openSettings() {
        this.state.open = false;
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

export const aiSystrayItem = {
    Component: AiSystray,
    isDisplayed: () => true,
};

registry.category("systray").add("ngminhat_taycat_ai.systray", aiSystrayItem, { sequence: 85 });
