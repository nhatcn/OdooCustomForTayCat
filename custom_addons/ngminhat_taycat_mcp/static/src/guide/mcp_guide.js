/** @odoo-module **/

import { Component, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class NgminhatTaycatMcpGuide extends Component {
    static template = "ngminhat_taycat_mcp.Guide";

    setup() {
        this.action = useService("action");
        this.notification = useService("notification");

        const origin = window.location.origin.replace(/\/$/, "");
        const endpointUrl = `${origin}/ngminhat_taycat_mcp/mcp`;
        const healthUrl = `${origin}/ngminhat_taycat_mcp/health`;

        this.state = useState({
            origin,
            endpointUrl,
            healthUrl,
            tokenPreview: "<DAN_TOKEN_CUA_BAN>",
        });
    }

    get antigravityJson() {
        return JSON.stringify(
            {
                mcpServers: {
                    "taycat-odoo": {
                        url: this.state.endpointUrl,
                        headers: {
                            Authorization: `Bearer ${this.state.tokenPreview}`,
                        },
                    },
                },
            },
            null,
            2
        );
    }

    get claudeJson() {
        return JSON.stringify(
            {
                mcpServers: {
                    "taycat-odoo": {
                        command: "npx",
                        args: [
                            "-y",
                            "mcp-remote",
                            this.state.endpointUrl,
                            "--header",
                            `Authorization: Bearer ${this.state.tokenPreview}`,
                        ],
                    },
                },
            },
            null,
            2
        );
    }

    get curlTestCmd() {
        return (
            `curl -sS -X POST '${this.state.endpointUrl}' \\\n` +
            `  -H 'Content-Type: application/json' \\\n` +
            `  -H 'Authorization: Bearer ${this.state.tokenPreview}' \\\n` +
            `  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'`
        );
    }

    async copyText(text, label) {
        try {
            await navigator.clipboard.writeText(text);
            this.notification.add(`Đã sao chép ${label}.`, { type: "success" });
        } catch {
            this.notification.add("Không tự copy được, vui lòng bôi đen và Ctrl+C.", { type: "warning" });
        }
    }

    openTokens() {
        this.action.doAction("ngminhat_taycat_mcp.action_ngminhat_taycat_mcp_tokens");
    }

    openTools() {
        this.action.doAction("ngminhat_taycat_mcp.action_ngminhat_taycat_mcp_tools");
    }

    openLogs() {
        this.action.doAction("ngminhat_taycat_mcp.action_ngminhat_taycat_mcp_logs");
    }
}

registry.category("actions").add("ngminhat_taycat_mcp.guide", NgminhatTaycatMcpGuide);
