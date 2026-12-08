import { Plugin } from "@html_editor/plugin";
import { _t } from "@web/core/l10n/translation";
import { renderToElement } from "@web/core/utils/render";

export class KnowledgeClipboardPlugin extends Plugin {
    static id = "knowledgeClipboard";
    static dependencies = ["dom", "selection", "embeddedComponents", "history"];
    resources = {
        user_commands: [
            {
                id: "insertKnowledgeClipboard",
                title: _t("Bộ nhớ tạm (Clipboard)"),
                description: _t("Chèn khối văn bản có nút sao chép nhanh"),
                icon: "fa-clipboard",
                run: this.insertClipboard.bind(this),
            },
        ],
        powerbox_items: [
            {
                categoryId: "widget",
                commandId: "insertKnowledgeClipboard",
                keywords: [_t("clipboard"), _t("bo nho tam"), _t("copy")],
            },
        ],
    };

    insertClipboard() {
        const clipboardBlock = renderToElement("ngminhat_knowledge.ClipboardBlueprint");
        this.dependencies.dom.insert(clipboardBlock);
        this.dependencies.history.addStep();
    }
}
