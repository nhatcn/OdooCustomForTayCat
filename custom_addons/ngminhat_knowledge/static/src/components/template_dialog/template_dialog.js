import { Component, markup, onWillStart, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

export class TemplateGalleryDialog extends Component {
    static template = "ngminhat_knowledge.TemplateGalleryDialog";
    static components = { Dialog };
    static props = {
        close: { type: Function },
        parentId: { type: [Number, Boolean], optional: true },
        targetCategory: { type: String, optional: true },
        onUseTemplate: { type: Function },
    };

    setup() {
        this.orm = useService("orm");
        this.state = useState({
            loading: true,
            applying: false,
            groups: [],
            selectedTemplate: null,
            search: "",
            targetCategory: this.props.targetCategory || "workspace",
        });

        onWillStart(async () => {
            try {
                const data = await this.orm.call(
                    "knowledge.article",
                    "get_templates_gallery",
                    []
                );
                const categories = data?.categories || [];
                const templates = data?.templates || [];
                const catMap = new Map();
                const groups = [];
                for (const c of categories) {
                    const grp = { id: c.id, name: c.name, templates: [] };
                    catMap.set(c.id, grp);
                    groups.push(grp);
                }
                const otherGrp = { id: 0, name: "Khác", templates: [] };
                for (const tpl of templates) {
                    const target = (tpl.category_id && catMap.get(tpl.category_id)) || otherGrp;
                    target.templates.push(tpl);
                }
                if (otherGrp.templates.length) {
                    groups.push(otherGrp);
                }
                this.state.groups = groups.filter((g) => g.templates.length > 0);
                if (this.state.groups.length && this.state.groups[0].templates.length) {
                    this.state.selectedTemplate = this.state.groups[0].templates[0];
                }
            } finally {
                this.state.loading = false;
            }
        });
    }

    get filteredGroups() {
        const q = (this.state.search || "").trim().toLowerCase();
        if (!q) {
            return this.state.groups;
        }
        return this.state.groups
            .map((g) => ({
                ...g,
                templates: (g.templates || []).filter(
                    (t) =>
                        (t.name || "").toLowerCase().includes(q) ||
                        (t.description || "").toLowerCase().includes(q)
                ),
            }))
            .filter((g) => g.templates.length > 0);
    }

    get previewHtml() {
        return markup(this.state.selectedTemplate?.body || "<p>Bản mẫu trống</p>");
    }

    selectTemplate(tpl) {
        this.state.selectedTemplate = tpl;
    }

    async applyTemplate() {
        if (!this.state.selectedTemplate || this.state.applying) {
            return;
        }
        this.state.applying = true;
        try {
            const newId = await this.orm.call(
                "knowledge.article",
                "action_use_template",
                [[this.state.selectedTemplate.id], this.state.targetCategory, this.props.parentId || false]
            );
            this.props.close();
            if (newId) {
                this.props.onUseTemplate(newId);
            }
        } finally {
            this.state.applying = false;
        }
    }
}
