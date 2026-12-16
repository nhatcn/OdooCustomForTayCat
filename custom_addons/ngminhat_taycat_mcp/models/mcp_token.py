import hashlib
import json
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _generate_mcp_secret():
    raw_token = f"tc_mcp_{secrets.token_urlsafe(27)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    token_prefix = f"{raw_token[:14]}..."
    return raw_token, token_hash, token_prefix


def _build_client_configs(endpoint_url, token_value):
    url = endpoint_url or "http://localhost:8070/ngminhat_taycat_mcp/mcp"
    tok = token_value or "<DÁN_MCP_TOKEN_CỦA_BẠN>"
    cursor_cfg = {
        "mcpServers": {
            "taycat-odoo": {
                "url": url,
                "headers": {
                    "Authorization": f"Bearer {tok}",
                },
            }
        }
    }
    claude_cfg = {
        "mcpServers": {
            "taycat-odoo": {
                "command": "npx",
                "args": [
                    "-y",
                    "mcp-remote",
                    url,
                    "--header",
                    f"Authorization: Bearer {tok}",
                ],
            }
        }
    }
    curl_cmd = (
        f"curl -sS -X POST '{url}' \\\n"
        f"  -H 'Content-Type: application/json' \\\n"
        f"  -H 'Authorization: Bearer {tok}' \\\n"
        f"  -d '{{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/list\",\"params\":{{}}}}'"
    )
    return (
        json.dumps(cursor_cfg, ensure_ascii=False, indent=2),
        json.dumps(claude_cfg, ensure_ascii=False, indent=2),
        curl_cmd,
    )


class NgminhatTaycatMcpToken(models.Model):
    _name = "ngminhat.taycat.mcp.token"
    _description = "MCP API Token theo User Odoo"
    _order = "id desc"

    name = fields.Char(string="Tên kết nối AI", required=True, help="VD: Cursor - Minh Nhật, Claude Desktop, n8n...")
    user_id = fields.Many2one(
        "res.users",
        string="Chạy theo quyền User",
        required=True,
        domain=[("share", "=", False), ("active", "=", True)],
        default=lambda self: self.env.user,
        help="Mọi truy vấn qua Token này chỉ đọc được dữ liệu mà User này có quyền xem trong Odoo.",
    )
    active = fields.Boolean(string="Đang hoạt động", default=True)
    token_prefix = fields.Char(string="Mã Token (ẩn)", readonly=True, copy=False)
    token_hash = fields.Char(string="SHA-256 Hash", readonly=True, index=True, copy=False)
    expires_at = fields.Datetime(string="Hết hạn lúc", help="Để trống nếu không giới hạn thời gian.")
    is_expired = fields.Boolean(string="Đã hết hạn", compute="_compute_is_expired")
    rate_limit_per_min = fields.Integer(
        string="Giới hạn gọi / phút",
        default=60,
        help="Số lần gọi tools/call tối đa trong 60 giây (0 = không giới hạn).",
    )
    allowed_tool_ids = fields.Many2many(
        "ngminhat.taycat.mcp.tool",
        "ngminhat_taycat_mcp_token_tool_rel",
        "token_id",
        "tool_id",
        string="Công cụ được phép",
        help="Để trống để cho phép tất cả công cụ đang bật trên MCP Server.",
    )
    last_used_at = fields.Datetime(string="Dùng gần nhất", readonly=True, copy=False)
    call_count = fields.Integer(string="Tổng lượt gọi", readonly=True, default=0, copy=False)
    note = fields.Text(string="Ghi chú")

    endpoint_url = fields.Char(string="MCP Endpoint URL", compute="_compute_client_configs")
    config_cursor_json = fields.Text(string="JSON cho Cursor / Antigravity", compute="_compute_client_configs")
    config_claude_json = fields.Text(string="JSON cho Claude Desktop (mcp-remote)", compute="_compute_client_configs")
    config_curl_cmd = fields.Text(string="Lệnh Curl kiểm thử", compute="_compute_client_configs")

    @api.depends("expires_at")
    def _compute_is_expired(self):
        now = fields.Datetime.now()
        for rec in self:
            rec.is_expired = bool(rec.expires_at and rec.expires_at < now)

    def _get_base_endpoint_url(self):
        base_url = (self.env["ir.config_parameter"].sudo().get_param("web.base.url") or "http://localhost:8070").rstrip("/")
        return f"{base_url}/ngminhat_taycat_mcp/mcp"

    def _compute_client_configs(self):
        endpoint = self._get_base_endpoint_url()
        cursor_json, claude_json, curl_cmd = _build_client_configs(endpoint, None)
        for rec in self:
            rec.endpoint_url = endpoint
            rec.config_cursor_json = cursor_json
            rec.config_claude_json = claude_json
            rec.config_curl_cmd = curl_cmd

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("token_hash"):
                _raw, thash, tprefix = _generate_mcp_secret()
                vals["token_hash"] = thash
                vals["token_prefix"] = tprefix
        return super().create(vals_list)

    def action_rotate_and_reveal(self):
        """Generate a fresh secret Bearer token, store SHA-256 hash, and show it once in wizard."""
        self.ensure_one()
        if not self.user_id.active or self.user_id.share:
            raise UserError(_("User gắn với Token phải là người dùng nội bộ đang hoạt động."))
        raw_token, token_hash, token_prefix = _generate_mcp_secret()
        self.sudo().write(
            {
                "token_hash": token_hash,
                "token_prefix": token_prefix,
                "active": True,
            }
        )
        endpoint = self._get_base_endpoint_url()
        cursor_json, claude_json, curl_cmd = _build_client_configs(endpoint, raw_token)
        wiz = self.env["ngminhat.taycat.mcp.token.wizard"].create(
            {
                "token_id": self.id,
                "user_name": self.user_id.name,
                "endpoint_url": endpoint,
                "plain_token": raw_token,
                "config_cursor_json": cursor_json,
                "config_claude_json": claude_json,
                "config_curl_cmd": curl_cmd,
            }
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Token MCP & Cấu hình kết nối"),
            "res_model": "ngminhat.taycat.mcp.token.wizard",
            "res_id": wiz.id,
            "view_mode": "form",
            "target": "new",
        }

    def get_allowed_tools(self):
        self.ensure_one()
        all_enabled = self.env["ngminhat.taycat.mcp.tool"].sudo().search([("enabled", "=", True)])
        if self.allowed_tool_ids:
            allowed_names = set(self.allowed_tool_ids.filtered("enabled").mapped("name"))
            return all_enabled.filtered(lambda t: t.name in allowed_names)
        return all_enabled

    @api.model
    def authenticate_bearer(self, raw_token):
        """Validate Bearer token via SHA-256 hash. Returns (token_rec_or_False, error_code, error_msg)."""
        tok = (raw_token or "").strip()
        if not tok:
            return False, "unauthorized", "Missing Bearer token."
        thash = hashlib.sha256(tok.encode("utf-8")).hexdigest()
        rec = self.sudo().with_context(active_test=False).search([("token_hash", "=", thash)], limit=1)
        if not rec:
            return False, "unauthorized", "Invalid MCP token."
        if not rec.active:
            return False, "unauthorized", "MCP token has been revoked or deactivated."
        if rec.is_expired:
            return False, "unauthorized", "MCP token has expired."
        if not rec.user_id or not rec.user_id.active or rec.user_id.share:
            return False, "unauthorized", "Bound Odoo user is inactive or external."
        if rec.rate_limit_per_min and rec.rate_limit_per_min > 0:
            cutoff = fields.Datetime.now() - timedelta(seconds=60)
            recent = self.env["ngminhat.taycat.mcp.log"].sudo().search_count(
                [
                    ("token_id", "=", rec.id),
                    ("method", "=", "tools/call"),
                    ("create_date", ">=", cutoff),
                ]
            )
            if recent >= rec.rate_limit_per_min:
                return False, "rate_limited", f"Rate limit exceeded ({rec.rate_limit_per_min} tool calls/min)."
        return rec, None, None


class NgminhatTaycatMcpTokenWizard(models.TransientModel):
    _name = "ngminhat.taycat.mcp.token.wizard"
    _description = "Hiển thị MCP Token & JSON kết nối (1 lần)"

    token_id = fields.Many2one("ngminhat.taycat.mcp.token", string="Token", readonly=True)
    user_name = fields.Char(string="Chạy theo quyền User", readonly=True)
    endpoint_url = fields.Char(string="MCP Streamable HTTP URL", readonly=True)
    plain_token = fields.Char(string="Bearer Token (chỉ hiện 1 lần)", readonly=True)
    config_cursor_json = fields.Text(string="Cấu hình Cursor / Antigravity (.mcp.json)", readonly=True)
    config_claude_json = fields.Text(string="Cấu hình Claude Desktop (claude_desktop_config.json)", readonly=True)
    config_curl_cmd = fields.Text(string="Lệnh Curl kiểm thử", readonly=True)
