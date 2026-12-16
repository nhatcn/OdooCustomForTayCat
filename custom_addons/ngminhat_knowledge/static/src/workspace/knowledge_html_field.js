import { registry } from "@web/core/registry";
import { HtmlField, htmlField } from "@html_editor/fields/html_field";
import { MAIN_EMBEDDINGS, READONLY_MAIN_EMBEDDINGS } from "@html_editor/others/embedded_components/embedding_sets";
import {
    clipboardEmbedding,
    readonlyClipboardEmbedding,
} from "@ngminhat_knowledge/components/clipboard_embedded/clipboard_embedded";
import { KnowledgeClipboardPlugin } from "@ngminhat_knowledge/components/clipboard_embedded/clipboard_plugin";
import { KnowledgeTableResizePlugin } from "@ngminhat_knowledge/workspace/knowledge_table_resize_plugin";
import { TableResizePlugin } from "@html_editor/main/table/table_resize_plugin";
import { viewEmbedding } from "@ngminhat_knowledge/components/view_embedded/view_embedded";

export class KnowledgeHtmlField extends HtmlField {
    static props = {
        ...HtmlField.props,
    };

    getConfig() {
        const config = super.getConfig();
        config.Plugins = config.Plugins.map((plugin) =>
            plugin === TableResizePlugin ? KnowledgeTableResizePlugin : plugin
        );
        if (!config.Plugins.includes(KnowledgeTableResizePlugin)) {
            config.Plugins.push(KnowledgeTableResizePlugin);
        }
        if (!config.Plugins.includes(KnowledgeClipboardPlugin)) {
            config.Plugins.push(KnowledgeClipboardPlugin);
        }
        config.resources = config.resources || {};
        config.resources.embedded_components = [
            ...(config.resources.embedded_components || MAIN_EMBEDDINGS),
            clipboardEmbedding,
            viewEmbedding,
        ];
        return config;
    }

    getReadonlyConfig() {
        const config = super.getReadonlyConfig();
        config.embeddedComponents = [
            ...(config.embeddedComponents || READONLY_MAIN_EMBEDDINGS),
            readonlyClipboardEmbedding,
            viewEmbedding,
        ];
        return config;
    }
}

export const knowledgeHtmlField = {
    ...htmlField,
    component: KnowledgeHtmlField,
};

registry.category("fields").add("knowledge_html", knowledgeHtmlField);
