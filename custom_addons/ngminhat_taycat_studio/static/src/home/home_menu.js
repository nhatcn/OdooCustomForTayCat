/** @odoo-module **/

import { Component, onMounted, onWillStart, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { useBus, useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { NavBar } from "@web/webclient/navbar/navbar";
import { WebClient } from "@web/webclient/webclient";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const PRESET_BG_STYLES = [
    { label: "Odoo Tím", value: "linear-gradient(135deg, #2b2640 0%, #4b3b6b 50%, #714b67 100%)" },
    { label: "Xanh Tây Cát", value: "linear-gradient(135deg, #063d20 0%, #0c7c3f 55%, #10b981 100%)" },
    { label: "Xanh Đại Dương", value: "linear-gradient(135deg, #0f2027 0%, #203a43 50%, #2c5364 100%)" },
    { label: "Xanh Ngọc", value: "linear-gradient(135deg, #134e5e 0%, #71b280 100%)" },
    { label: "Đêm Cực Bắc", value: "linear-gradient(135deg, #0f172a 0%, #1e293b 50%, #0f766e 100%)" },
    { label: "Indigo Hiện Đại", value: "linear-gradient(135deg, #1e1b4b 0%, #3730a3 55%, #0ea5e9 100%)" },
    { label: "Hoàng Hôn", value: "linear-gradient(135deg, #3a1c71 0%, #d76d77 55%, #ffaf7b 100%)" },
    { label: "San Hô Ấm", value: "linear-gradient(135deg, #4a154b 0%, #b83280 52%, #ed8936 100%)" },
    { label: "Rừng Mưa", value: "linear-gradient(135deg, #052e16 0%, #166534 55%, #0d9488 100%)" },
    { label: "Than Chì", value: "linear-gradient(135deg, #18181b 0%, #27272a 50%, #3f3f46 100%)" },
    { label: "Sáng Tối Giản", value: "linear-gradient(135deg, #eef2f7 0%, #d8e2ef 100%)" },
    { label: "Bạc Hà Dịu", value: "linear-gradient(135deg, #e6f4ef 0%, #cce7dc 100%)" },
];

const PRESET_WALLPAPERS = [
    { label: "Đồi Xanh Tây Cát", url: "/ngminhat_taycat_studio/static/src/img/wallpapers/wp_emerald_hills.jpg" },
    { label: "Cực Quang Đêm", url: "/ngminhat_taycat_studio/static/src/img/wallpapers/wp_aurora_night.jpg" },
    { label: "Sóng Đại Dương", url: "/ngminhat_taycat_studio/static/src/img/wallpapers/wp_ocean_waves.jpg" },
    { label: "Hoàng Hôn Cồn Cát", url: "/ngminhat_taycat_studio/static/src/img/wallpapers/wp_sunset_dunes.jpg" },
    { label: "Lá Nhiệt Đới", url: "/ngminhat_taycat_studio/static/src/img/wallpapers/wp_botanical_dark.jpg" },
    { label: "Dải Lụa Tím", url: "/ngminhat_taycat_studio/static/src/img/wallpapers/wp_purple_mesh.jpg" },
];

const ICON_CHOICES = [
    "fa fa-cubes",
    "fa fa-shopping-bag",
    "fa fa-shopping-cart",
    "fa fa-industry",
    "fa fa-truck",
    "fa fa-users",
    "fa fa-money",
    "fa fa-bar-chart",
    "fa fa-calendar",
    "fa fa-tasks",
    "fa fa-folder-open",
    "fa fa-cogs",
    "fa fa-star",
    "fa fa-tag",
    "fa fa-file-text",
    "fa fa-globe",
];

const COLOR_CHOICES = ["#714B67", "#017E84", "#2B6CB0", "#2F855A", "#C05621", "#B83280", "#4A5568", "#D69E2E"];

const ICON_STYLE_CHOICES = [
    { value: "liquid", label: "Liquid (Kính mờ)", desc: "Trong suốt, phản chiếu ánh sáng" },
    { value: "white", label: "Nền trắng", desc: "Ô trắng bo góc, rõ nét" },
];

export class NgminhatTaycatStudioHomeMenu extends Component {
    static template = "ngminhat_taycat_studio.HomeMenu";
    static props = { ...standardActionServiceProps };

    setup() {
        this.actionService = useService("action");
        this.menuService = useService("menu");
        this.notification = useService("notification");
        this.studio = useService("ngminhat_taycat_studio");
        this.searchRef = useRef("searchInput");

        this.state = useState({
            apps: [],
            search: "",
            isSystem: false,
            studioActive: this.studio.state.active && this.studio.state.mode === "home",
            bgStyle: PRESET_BG_STYLES[0].value,
            bgImage: "",
            iconStyle: "liquid",
            iconOpacity: 26,
            iconBlur: 12,
            iconGloss: 65,
            editingApp: null,
            draggingAppId: null,
            dropTargetAppId: null,
            creatingApp: false,
            showBgModal: false,
            newApp: {
                app_name: "",
                model_name: "",
                icon_class: "fa fa-cubes",
                icon_color: "#FFFFFF",
                bg_color: "#714B67",
                enable_multi_edit: true,
            },
            editAppForm: {
                id: null,
                name: "",
                sequence: 10,
                active: true,
                icon_class: "fa fa-cubes",
                icon_color: "#FFFFFF",
                bg_color: "#714B67",
            },
        });

        this.presetBgs = PRESET_BG_STYLES;
        this.presetWallpapers = PRESET_WALLPAPERS;
        this.iconChoices = ICON_CHOICES;
        this.colorChoices = COLOR_CHOICES;
        this.iconStyleChoices = ICON_STYLE_CHOICES;

        useBus(this.env.bus, "CE_STUDIO:HOME_TOGGLE", ({ detail }) => {
            this.state.studioActive = Boolean(detail.active);
            if (!detail.active) {
                this.state.editingApp = null;
                this.state.draggingAppId = null;
                this.state.dropTargetAppId = null;
                this.state.creatingApp = false;
                this.state.showBgModal = false;
            }
        });

        onWillStart(async () => {
            await this.loadHomeData();
        });

        onMounted(() => {
            if (this.searchRef.el && !this.state.studioActive) {
                this.searchRef.el.focus();
            }
        });
    }

    async loadHomeData() {
        const data = await rpc("/ngminhat_taycat_studio/get_home_data", {});
        this.state.apps = data.apps || [];
        this.state.isSystem = Boolean(data.is_system);
        this.state.bgStyle = data.bg_style || PRESET_BG_STYLES[0].value;
        this.state.bgImage = data.bg_image || "";
        this.state.iconStyle = data.icon_style === "white" ? "white" : "liquid";
        const defaultOp = this.state.iconStyle === "white" ? 100 : 26;
        const defaultBlur = this.state.iconStyle === "white" ? 0 : 12;
        this.state.iconOpacity = Number.isFinite(Number(data.icon_opacity)) ? Number(data.icon_opacity) : defaultOp;
        this.state.iconBlur = Number.isFinite(Number(data.icon_blur)) ? Number(data.icon_blur) : defaultBlur;
        this.state.iconGloss = Number.isFinite(Number(data.icon_gloss)) ? Number(data.icon_gloss) : 65;
    }

    parseIcon(app) {
        if (app.webIcon && app.webIcon.split(",").length === 3) {
            const [iconClass, iconColor, bgColor] = app.webIcon.split(",");
            return { isFontIcon: true, iconClass, iconColor, bgColor };
        }
        return { isFontIcon: false, src: app.webIconData };
    }

    get filteredApps() {
        const q = (this.state.search || "").trim().toLowerCase();
        return this.state.apps.filter((app) => {
            if (!this.state.studioActive && !app.active) {
                return false;
            }
            if (!this.state.studioActive && !app.has_action) {
                return false;
            }
            if (q && !(app.name || "").toLowerCase().includes(q)) {
                return false;
            }
            return true;
        });
    }

    get containerStyle() {
        const bgPart = this.state.bgImage
            ? `background-image: url('${this.state.bgImage}'); background-size: cover; background-position: center;`
            : `background: ${this.state.bgStyle};`;
        const op = Math.max(0, Math.min(100, Number(this.state.iconOpacity) || 0));
        const blur = Math.max(0, Math.min(30, Number(this.state.iconBlur) || 0));
        const gloss = Math.max(0, Math.min(100, Number(this.state.iconGloss) || 0));
        const g = gloss / 100;
        const opRatio = op / 100;
        const opTop = Math.min(1, opRatio * 1.15).toFixed(3);
        const opMid = Math.min(1, opRatio * 0.42).toFixed(3);
        const opBot = Math.min(1, opRatio * 0.72).toFixed(3);
        const opSolid = opRatio.toFixed(3);
        const borderAlpha = Math.min(0.95, 0.12 + g * 0.56).toFixed(3);
        const insetAlpha = Math.min(0.98, g * 0.92).toFixed(3);
        const curveAlpha = Math.min(0.60, g * 0.36).toFixed(3);
        const sweepAlpha = Math.min(0.85, g * 0.78).toFixed(3);
        const shadowAlpha = Math.min(0.42, 0.06 + g * 0.24).toFixed(3);
        return [
            bgPart,
            `--ce-icon-bg-top: rgba(255, 255, 255, ${opTop})`,
            `--ce-icon-bg-mid: rgba(255, 255, 255, ${opMid})`,
            `--ce-icon-bg-bot: rgba(255, 255, 255, ${opBot})`,
            `--ce-icon-bg-solid: rgba(255, 255, 255, ${opSolid})`,
            `--ce-icon-blur: ${blur}px`,
            `--ce-icon-border-alpha: ${borderAlpha}`,
            `--ce-icon-inset-alpha: ${insetAlpha}`,
            `--ce-icon-curve-alpha: ${curveAlpha}`,
            `--ce-icon-sweep-alpha: ${sweepAlpha}`,
            `--ce-icon-shadow-alpha: ${shadowAlpha}`,
        ].join("; ") + ";";
    }

    get isLightBg() {
        return !this.state.bgImage && (
            this.state.bgStyle.includes("#eef2f7") ||
            this.state.bgStyle.includes("#e6f4ef")
        );
    }

    onSearchKeydown(ev) {
        if (ev.key === "Enter" && !this.state.studioActive) {
            const first = this.filteredApps[0];
            if (first) {
                this.openApp(first);
            }
        }
    }

    async openApp(app) {
        if (this.state.studioActive) {
            this.selectEditApp(app);
            return;
        }
        if (app.actionID) {
            let menu = this.menuService.getMenu(app.id);
            if (!menu) {
                await this.menuService.reload();
                menu = this.menuService.getMenu(app.id);
            }
            if (menu && menu.actionID) {
                await this.menuService.selectMenu(menu);
            } else {
                await this.actionService.doAction(app.actionID, {
                    clearBreadcrumbs: true,
                });
            }
        }
    }

    selectEditApp(app) {
        const parsed = this.parseIcon(app);
        this.state.editingApp = app;
        this.state.creatingApp = false;
        this.state.editAppForm = {
            id: app.id,
            name: app.name,
            sequence: app.sequence,
            active: app.active,
            icon_class: parsed.isFontIcon ? parsed.iconClass : "fa fa-cubes",
            icon_color: parsed.isFontIcon ? parsed.iconColor : "#FFFFFF",
            bg_color: parsed.isFontIcon ? parsed.bgColor : "#714B67",
            use_custom_icon: parsed.isFontIcon,
        };
    }

    async saveEditApp() {
        const f = this.state.editAppForm;
        const payload = {
            menu_id: f.id,
            name: f.name,
            sequence: Number(f.sequence) || 10,
            active: f.active,
        };
        if (f.use_custom_icon) {
            payload.web_icon = `${f.icon_class},${f.icon_color},${f.bg_color}`;
        }
        const res = await rpc("/ngminhat_taycat_studio/update_app_menu", payload);
        if (res.error) {
            this.notification.add(res.error, { type: "danger" });
            return;
        }
        this.state.apps = res.apps || [];
        this.state.editingApp = null;
        await this.menuService.reload();
        this.notification.add("Đã cập nhật App trên Trang Home.", { type: "success" });
    }

    onAppDragStart(app, ev) {
        if (!this.state.studioActive) {
            ev.preventDefault();
            return;
        }
        this.state.draggingAppId = app.id;
        if (ev.dataTransfer) {
            ev.dataTransfer.effectAllowed = "move";
            ev.dataTransfer.setData("text/plain", String(app.id));
        }
    }

    onAppDragOver(app, ev) {
        if (!this.state.studioActive || !this.state.draggingAppId || this.state.draggingAppId === app.id) {
            return;
        }
        ev.preventDefault();
        if (ev.dataTransfer) {
            ev.dataTransfer.dropEffect = "move";
        }
        if (this.state.dropTargetAppId !== app.id) {
            this.state.dropTargetAppId = app.id;
        }
    }

    onAppDragLeave(app, ev) {
        if (this.state.dropTargetAppId === app.id && !ev.currentTarget.contains(ev.relatedTarget)) {
            this.state.dropTargetAppId = null;
        }
    }

    async onAppDrop(targetApp, ev) {
        ev.preventDefault();
        const sourceId = this.state.draggingAppId;
        this.state.draggingAppId = null;
        this.state.dropTargetAppId = null;
        if (!this.state.studioActive || !sourceId || sourceId === targetApp.id) {
            return;
        }
        const apps = [...this.state.apps];
        const fromIdx = apps.findIndex((a) => a.id === sourceId);
        const toIdx = apps.findIndex((a) => a.id === targetApp.id);
        if (fromIdx < 0 || toIdx < 0 || fromIdx === toIdx) {
            return;
        }
        const [moved] = apps.splice(fromIdx, 1);
        apps.splice(toIdx, 0, moved);
        apps.forEach((a, idx) => {
            a.sequence = (idx + 1) * 10;
        });
        this.state.apps = apps;

        const res = await rpc("/ngminhat_taycat_studio/reorder_app_menus", {
            menu_ids: apps.map((a) => a.id),
        });
        if (res.error) {
            this.notification.add(res.error, { type: "danger" });
            await this.loadHomeData();
            return;
        }
        this.state.apps = res.apps || apps;
        await this.menuService.reload();
        this.notification.add("Đã lưu thứ tự App mới.", { type: "success" });
    }

    onAppDragEnd() {
        this.state.draggingAppId = null;
        this.state.dropTargetAppId = null;
    }

    async toggleAppActive(app, ev) {
        ev.stopPropagation();
        const res = await rpc("/ngminhat_taycat_studio/update_app_menu", {
            menu_id: app.id,
            active: !app.active,
        });
        if (!res.error) {
            this.state.apps = res.apps || [];
            await this.menuService.reload();
        }
    }

    openCreateApp() {
        this.state.creatingApp = true;
        this.state.editingApp = null;
        this.state.newApp = {
            app_name: "",
            model_name: "",
            icon_class: "fa fa-cubes",
            icon_color: "#FFFFFF",
            bg_color: "#714B67",
            enable_multi_edit: true,
        };
    }

    async submitCreateApp() {
        const res = await rpc("/ngminhat_taycat_studio/create_app", this.state.newApp);
        if (res.error) {
            this.notification.add(res.error, { type: "danger" });
            return;
        }
        this.state.apps = res.apps || [];
        this.state.creatingApp = false;
        await this.menuService.reload();
        this.notification.add("Đã tạo App mới thành công!", { type: "success" });
    }

    get homeBgPayload() {
        return {
            bg_style: this.state.bgStyle,
            bg_image: this.state.bgImage,
            icon_style: this.state.iconStyle,
            icon_opacity: Number(this.state.iconOpacity),
            icon_blur: Number(this.state.iconBlur),
            icon_gloss: Number(this.state.iconGloss),
        };
    }

    async selectPresetBg(bg) {
        this.state.bgStyle = bg.value;
        this.state.bgImage = "";
        await rpc("/ngminhat_taycat_studio/save_home_bg", this.homeBgPayload);
    }

    async selectPresetWallpaper(wp) {
        this.state.bgImage = wp.url;
        await rpc("/ngminhat_taycat_studio/save_home_bg", this.homeBgPayload);
    }

    async selectIconStyle(style) {
        this.state.iconStyle = style;
        if (style === "white") {
            this.state.iconOpacity = 100;
            this.state.iconBlur = 0;
            this.state.iconGloss = 55;
        } else {
            this.state.iconOpacity = 26;
            this.state.iconBlur = 12;
            this.state.iconGloss = 65;
        }
        await rpc("/ngminhat_taycat_studio/save_home_bg", this.homeBgPayload);
    }

    async onIconSliderChange() {
        await rpc("/ngminhat_taycat_studio/save_home_bg", this.homeBgPayload);
    }

    async resetIconEffects() {
        await this.selectIconStyle(this.state.iconStyle);
    }

    async clearBgImage() {
        this.state.bgImage = "";
        await rpc("/ngminhat_taycat_studio/save_home_bg", this.homeBgPayload);
    }

    async saveBgImage() {
        await rpc("/ngminhat_taycat_studio/save_home_bg", this.homeBgPayload);
        this.state.showBgModal = false;
        this.notification.add("Đã lưu nền & kiểu icon Trang Home.", { type: "success" });
    }

    async closeHomeStudio() {
        await this.studio.closeStudio(true);
    }
}

registry.category("actions").add("ngminhat_taycat_studio.home", NgminhatTaycatStudioHomeMenu);

// Patch NavBar so clicking the 9-dots Apps icon opens Trang Home App Grid
// and hides the app menu bar while on Trang Home
patch(NavBar.prototype, {
    setup() {
        super.setup(...arguments);
        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => {
            this.render();
        });
    },
    get isHomeMenu() {
        return this.actionService.currentController?.action?.tag === "ngminhat_taycat_studio.home";
    },
    get currentApp() {
        if (this.isHomeMenu) {
            return undefined;
        }
        return super.currentApp;
    },
    get currentAppSections() {
        if (this.isHomeMenu) {
            return [];
        }
        return super.currentAppSections;
    },
    async openHomeMenu() {
        const current = this.actionService.currentController;
        if (current && current.action?.tag === "ngminhat_taycat_studio.home") {
            const studioSvc = this.env.services.ngminhat_taycat_studio;
            if (studioSvc?.state?.active) {
                await studioSvc.closeStudio(false);
            }
            window.history.back();
            return;
        }
        await this.actionService.doAction("ngminhat_taycat_studio.action_home_menu", {
            clearBreadcrumbs: true,
        });
    },
});

// Patch WebClient so opening /odoo without a target action lands on Trang Home
patch(WebClient.prototype, {
    async _loadDefaultApp() {
        try {
            return await this.actionService.doAction("ngminhat_taycat_studio.action_home_menu", {
                clearBreadcrumbs: true,
            });
        } catch {
            return super._loadDefaultApp(...arguments);
        }
    },
});
