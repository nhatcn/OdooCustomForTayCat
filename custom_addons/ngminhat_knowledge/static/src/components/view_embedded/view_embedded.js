import { Component, onWillStart, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { getEmbeddedProps } from "@html_editor/others/embedded_component_utils";

export class EmbeddedViewComponent extends Component {
    static template = "ngminhat_knowledge.EmbeddedView";
    static props = {
        host: { type: Object },
        viewProps: { type: Object, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.state = useState({
            loading: false,
            items: [],
            stages: [],
        });

        const vp = this.props.viewProps || {};
        this.displayName = vp.displayName || "Chế độ xem nhúng";
        this.viewType = vp.viewType || "list";
        this.actionXmlId = vp.actionXmlId || "";
        this.viewContext = vp.context || {};
        this.parentArticleId =
            this.viewContext.default_parent_id ||
            (this.actionXmlId.startsWith("knowledge.") ? this.viewContext.active_id : null);

        onWillStart(async () => {
            if (this.parentArticleId) {
                this.state.loading = true;
                try {
                    const [stages, items] = await Promise.all([
                        this.orm.searchRead(
                            "knowledge.article.stage",
                            [["parent_id", "=", this.parentArticleId]],
                            ["id", "name", "sequence"],
                            { order: "sequence, id" }
                        ),
                        this.orm.searchRead(
                            "knowledge.article",
                            [["parent_id", "=", this.parentArticleId]],
                            ["id", "name", "icon", "stage_id", "is_article_item", "write_date"],
                            { limit: 50, order: "sequence, id" }
                        ),
                    ]);
                    this.state.stages = stages;
                    this.state.items = items;
                } catch {
                    this.state.items = [];
                } finally {
                    this.state.loading = false;
                }
            }
        });
    }

    get groupedColumns() {
        const columns = [];
        const byStage = new Map();
        for (const st of this.state.stages) {
            const col = { id: st.id, name: st.name, items: [] };
            byStage.set(st.id, col);
            columns.push(col);
        }
        const unassigned = { id: 0, name: "Khác", items: [] };
        for (const item of this.state.items) {
            const stId = item.stage_id ? item.stage_id[0] : 0;
            if (byStage.has(stId)) {
                byStage.get(stId).items.push(item);
            } else {
                unassigned.items.push(item);
            }
        }
        if (unassigned.items.length || !columns.length) {
            columns.push(unassigned);
        }
        return columns;
    }

    onOpenItem(articleId) {
        this.env.bus.trigger("KNOWLEDGE:OPEN_ARTICLE", { id: articleId });
    }

    async onOpenFullView() {
        if (this.parentArticleId) {
            await this.actionService.doAction("ngminhat_knowledge.action_knowledge_articles_search", {
                additionalContext: {
                    search_default_parent_id: this.parentArticleId,
                },
            });
            return;
        }
        const model = this.viewContext.active_model;
        const activeId = this.viewContext.active_id;
        if (model && activeId) {
            await this.actionService.doAction({
                type: "ir.actions.act_window",
                name: this.displayName,
                res_model: model,
                res_id: activeId,
                views: [[false, "form"]],
                target: "current",
            });
            return;
        }
        await this.actionService.doAction("ngminhat_knowledge.action_knowledge_articles_search");
    }
}

export const viewEmbedding = {
    name: "view",
    Component: EmbeddedViewComponent,
    getProps: (host) => ({
        host,
        ...getEmbeddedProps(host),
    }),
};
