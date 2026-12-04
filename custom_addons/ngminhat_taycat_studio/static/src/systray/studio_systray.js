/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";

export class StudioSystray extends Component {
    static template = "ngminhat_taycat_studio.StudioSystray";
    static props = {};

    setup() {
        this.studio = useService("ngminhat_taycat_studio");
        this.state = useState(this.studio.state);
    }

    get isSystem() {
        return Boolean(user.isSystem);
    }

    onClick() {
        this.studio.toggleStudio();
    }
}

export const systrayItem = {
    Component: StudioSystray,
    isDisplayed: () => Boolean(user.isSystem),
};

registry.category("systray").add("ngminhat_taycat_studio.systray", systrayItem, { sequence: 90 });
