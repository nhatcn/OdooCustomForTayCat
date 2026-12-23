/** @odoo-module **/

import { reactive } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";

export const studioState = reactive({
    active: false,
    mode: null, // 'view' | 'home'
    target: null, // { resModel, viewId, viewType, actionId, resId }
});

export const studioService = {
    dependencies: ["action", "menu", "notification"],
    start(env) {
        return {
            state: studioState,
            get isSystem() {
                return Boolean(user.isSystem);
            },
            async toggleStudio() {
                if (!user.isSystem) {
                    return;
                }
                const actionService = env.services.action;
                const current = actionService.currentController;
                if (studioState.active) {
                    await this.closeStudio();
                    return;
                }
                if (current && current.action?.tag === "ngminhat_taycat_studio.home") {
                    studioState.active = true;
                    studioState.mode = "home";
                    env.bus.trigger("CE_STUDIO:HOME_TOGGLE", { active: true });
                    return;
                }
                if (current && current.action?.type === "ir.actions.act_window") {
                    const viewType = current.view?.type;
                    if (!["form", "list", "search"].includes(viewType)) {
                        env.services.notification.add(
                            "Tay Cat Studio hiện hỗ trợ màn hình Form, List và Trang Home.",
                            { type: "warning" }
                        );
                        return;
                    }
                    const actionViewPair = current.action?.views?.find(
                        (v) => Array.isArray(v) && v[1] === viewType
                    );
                    const viewId =
                        current.props?.viewId ||
                        (actionViewPair && actionViewPair[0]) ||
                        current.views?.find((v) => v.type === viewType)?.viewId ||
                        false;
                    studioState.active = true;
                    studioState.mode = "view";
                    studioState.target = {
                        resModel: current.props?.resModel || current.action.res_model,
                        viewId,
                        viewType,
                        actionId: current.action.id,
                        resId: current.props?.resId || false,
                    };
                    await actionService.doAction({
                        type: "ir.actions.client",
                        tag: "ngminhat_taycat_studio.editor",
                        name: "Tay Cat Studio",
                        params: { ...studioState.target },
                    });
                } else {
                    // Fallback: open Home Studio
                    studioState.active = true;
                    studioState.mode = "home";
                    await actionService.doAction("ngminhat_taycat_studio.action_home_menu", {
                        clearBreadcrumbs: true,
                    });
                    env.bus.trigger("CE_STUDIO:HOME_TOGGLE", { active: true });
                }
            },
            async closeStudio(reloadView = true) {
                const prevTarget = studioState.target;
                const prevMode = studioState.mode;
                studioState.active = false;
                studioState.mode = null;
                studioState.target = null;

                env.bus.trigger("CLEAR-CACHES");

                if (prevMode === "home") {
                    env.bus.trigger("CE_STUDIO:HOME_TOGGLE", { active: false });
                    if (reloadView) {
                        await env.services.menu.reload();
                    }
                    return;
                }

                const actionService = env.services.action;
                if (reloadView && prevTarget?.actionId) {
                    const opts = { clearBreadcrumbs: false };
                    if (prevTarget.viewType) {
                        opts.viewType = prevTarget.viewType;
                    }
                    if (prevTarget.resId && prevTarget.viewType === "form") {
                        opts.props = { resId: prevTarget.resId };
                    }
                    await actionService.doAction(prevTarget.actionId, opts);
                } else {
                    env.bus.trigger("ACTION_MANAGER:UI-UPDATED");
                    window.history.back();
                }
            },
        };
    },
};

registry.category("services").add("ngminhat_taycat_studio", studioService);
