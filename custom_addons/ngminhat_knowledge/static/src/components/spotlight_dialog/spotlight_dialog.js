import { Component, onMounted, useRef, useState } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";

export class SpotlightSearchDialog extends Component {
    static template = "ngminhat_knowledge.SpotlightSearchDialog";
    static components = { Dialog };
    static props = {
        close: { type: Function },
        onSelectArticle: { type: Function },
        onCreateArticle: { type: Function, optional: true },
        onOpenTemplates: { type: Function, optional: true },
        onOpenTrash: { type: Function, optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.inputRef = useRef("searchInput");
        this.state = useState({
            query: "",
            results: [],
            loading: true,
            activeIndex: 0,
        });
        this._timer = null;

        onMounted(async () => {
            this.inputRef.el?.focus();
            await this.runSearch("");
        });
    }

    async runSearch(query) {
        this.state.loading = true;
        try {
            const results = await this.orm.call(
                "knowledge.article",
                "search_articles_spotlight",
                [query || "", 20]
            );
            this.state.results = results || [];
            this.state.activeIndex = 0;
        } finally {
            this.state.loading = false;
        }
    }

    onInput(ev) {
        this.state.query = ev.target.value;
        clearTimeout(this._timer);
        this._timer = setTimeout(() => {
            this.runSearch(this.state.query);
        }, 160);
    }

    onKeydown(ev) {
        const len = this.state.results.length;
        if (ev.key === "ArrowDown") {
            ev.preventDefault();
            if (len) {
                this.state.activeIndex = (this.state.activeIndex + 1) % len;
            }
        } else if (ev.key === "ArrowUp") {
            ev.preventDefault();
            if (len) {
                this.state.activeIndex = (this.state.activeIndex - 1 + len) % len;
            }
        } else if (ev.key === "Enter" && len) {
            ev.preventDefault();
            const chosen = this.state.results[this.state.activeIndex];
            if (chosen) {
                this.selectArticle(chosen.id);
            }
        }
    }

    selectArticle(id) {
        this.props.close();
        this.props.onSelectArticle(id);
    }

    triggerCreate() {
        this.props.close();
        this.props.onCreateArticle?.();
    }

    triggerTemplates() {
        this.props.close();
        this.props.onOpenTemplates?.();
    }

    triggerTrash() {
        this.props.close();
        this.props.onOpenTrash?.();
    }
}
