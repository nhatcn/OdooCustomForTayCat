import { Component, useRef, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import {
    getEditableDescendants,
    useEditableDescendants,
} from "@html_editor/others/embedded_component_utils";

export class EmbeddedClipboardComponent extends Component {
    static template = "ngminhat_knowledge.EmbeddedClipboard";
    static props = {
        host: { type: Object },
        readonly: { type: Boolean, optional: true },
    };

    setup() {
        this.notification = useService("notification");
        this.editableDescendants = useEditableDescendants(this.props.host);
        this.rootRef = useRef("root");
        this.state = useState({ copied: false });
    }

    async onClickCopy() {
        const contentEl =
            this.editableDescendants.clipboardContent ||
            this.rootRef.el?.querySelector(".o_knowledge_clipboard_body");
        if (!contentEl) {
            return;
        }
        const html = contentEl.innerHTML;
        const text = (contentEl.innerText || contentEl.textContent || "").trim();
        let ok = false;
        try {
            if (navigator.clipboard && window.ClipboardItem) {
                await navigator.clipboard.write([
                    new ClipboardItem({
                        "text/html": new Blob([html], { type: "text/html" }),
                        "text/plain": new Blob([text], { type: "text/plain" }),
                    }),
                ]);
                ok = true;
            } else if (navigator.clipboard) {
                await navigator.clipboard.writeText(text);
                ok = true;
            }
        } catch {
            // Fallback to execCommand below when HTTPS clipboard permission is unavailable
        }
        if (!ok) {
            const ta = document.createElement("textarea");
            ta.value = text;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            try {
                ok = document.execCommand("copy");
            } finally {
                ta.remove();
            }
        }
        if (ok) {
            this.state.copied = true;
            this.notification.add(_t("Đã sao chép nội dung từ Bộ nhớ tạm."), {
                type: "success",
            });
            setTimeout(() => {
                this.state.copied = false;
            }, 1800);
        }
    }
}

export const clipboardEmbedding = {
    name: "clipboard",
    Component: EmbeddedClipboardComponent,
    getProps: (host) => ({ host, readonly: false }),
    getEditableDescendants,
};

export const readonlyClipboardEmbedding = {
    name: "clipboard",
    Component: EmbeddedClipboardComponent,
    getProps: (host) => ({ host, readonly: true }),
    getEditableDescendants,
};
