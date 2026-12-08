import { Component, useEffect, useRef, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { renderAiMarkdown } from "@ngminhat_taycat_ai/utils/markdown_renderer";

const QUICK_PROMPTS = [
    {
        icon: "fa-bar-chart",
        label: "Tổng quan hệ thống",
        prompt: "Hãy tổng hợp bức tranh kinh doanh & tồn kho hiện tại trong Odoo (số đơn Odoo/TikTok/Shopee, kho, sản xuất, Kiến thức).",
    },
    {
        icon: "fa-shopping-bag",
        label: "Đơn hàng gần đây",
        prompt: "Liệt kê 10 đơn hàng bán hàng gần nhất kèm khách hàng, kênh bán và tổng tiền.",
    },
    {
        icon: "fa-book",
        label: "Tra cứu Kiến thức",
        prompt: "Tìm các bài viết hướng dẫn hoặc quy trình quan trọng trong module Kiến thức.",
    },
    {
        icon: "fa-cubes",
        label: "Kiểm tra tồn kho",
        prompt: "Kiểm tra sản phẩm tồn kho hiện tại và các phiếu nhập/xuất kho đang chờ xử lý.",
    },
];

export class AiChatPanel extends Component {
    static template = "ngminhat_taycat_ai.ChatPanel";
    static props = {
        conversation: { type: [Object, { value: null }], optional: true },
        status: { type: Object },
        sending: { type: Boolean },
        compact: { type: Boolean, optional: true },
        activeContext: { type: [Object, { value: null }], optional: true },
        onSend: { type: Function },
        onToggleContext: { type: Function, optional: true },
        onOpenSettings: { type: Function, optional: true },
        onOpenRecord: { type: Function },
    };

    setup() {
        this.notification = useService("notification");
        this.feedRef = useRef("feed");
        this.inputRef = useRef("composerInput");
        this.state = useState({
            draft: "",
            expandedTraces: new Set(),
            fastMode: this.props.status?.fast_mode !== false,
        });
        this.quickPrompts = QUICK_PROMPTS;

        useEffect(
            () => {
                const el = this.feedRef.el;
                if (el) {
                    el.scrollTop = el.scrollHeight;
                }
            },
            () => [this.props.conversation?.messages?.length, this.props.sending]
        );
    }

    get messages() {
        return this.props.conversation?.messages || [];
    }

    renderMarkdown(text) {
        return renderAiMarkdown(text);
    }

    toggleTrace(msgId) {
        if (this.state.expandedTraces.has(msgId)) {
            this.state.expandedTraces.delete(msgId);
        } else {
            this.state.expandedTraces.add(msgId);
        }
    }

    async copyMessage(text) {
        try {
            await navigator.clipboard?.writeText(text || "");
            this.notification.add("Đã sao chép nội dung trả lời.", { type: "success" });
        } catch {
            this.notification.add("Không thể truy cập clipboard trình duyệt.", { type: "warning" });
        }
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.submitDraft();
        }
    }

    toggleFastMode() {
        this.state.fastMode = !this.state.fastMode;
    }

    async submitDraft() {
        const text = (this.state.draft || "").trim();
        if (!text || this.props.sending) {
            return;
        }
        this.state.draft = "";
        await this.props.onSend(text, { fastMode: this.state.fastMode });
        this.inputRef.el?.focus();
    }

    async submitQuickPrompt(promptText) {
        if (this.props.sending) {
            return;
        }
        await this.props.onSend(promptText, { fastMode: this.state.fastMode });
    }
}
