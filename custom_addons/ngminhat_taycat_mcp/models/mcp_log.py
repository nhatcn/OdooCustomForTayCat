import json

from odoo import api, fields, models


class NgminhatTaycatMcpLog(models.Model):
    _name = "ngminhat.taycat.mcp.log"
    _description = "Nhật ký gọi MCP Server"
    _order = "id desc"

    token_id = fields.Many2one("ngminhat.taycat.mcp.token", string="Token kết nối", ondelete="set null", index=True)
    token_name = fields.Char(string="Tên Token", readonly=True)
    user_id = fields.Many2one("res.users", string="User thực thi", ondelete="set null", index=True)
    method = fields.Char(string="MCP Method", default="tools/call", readonly=True)
    tool_name = fields.Char(string="Công cụ", index=True, readonly=True)
    arguments_json = fields.Text(string="Tham số đầu vào", readonly=True)
    status = fields.Selection(
        [
            ("ok", "Thành công"),
            ("error", "Lỗi"),
            ("denied", "Bị từ chối"),
        ],
        string="Trạng thái",
        default="ok",
        index=True,
        readonly=True,
    )
    duration_ms = fields.Integer(string="Thời gian (ms)", readonly=True)
    summary = fields.Char(string="Tóm tắt kết quả", readonly=True)
    error_message = fields.Text(string="Chi tiết lỗi", readonly=True)
    client_ip = fields.Char(string="IP Client", readonly=True)

    @api.model
    def record_call(
        self,
        token=None,
        method="tools/call",
        tool_name="",
        arguments=None,
        status="ok",
        duration_ms=0,
        summary="",
        error_message="",
        client_ip="",
    ):
        try:
            args_str = json.dumps(arguments or {}, ensure_ascii=False, indent=2)
        except Exception:
            args_str = str(arguments or "")
        return self.sudo().create(
            {
                "token_id": token.id if token else False,
                "token_name": token.name if token else "",
                "user_id": token.user_id.id if token and token.user_id else False,
                "method": method or "tools/call",
                "tool_name": tool_name or "",
                "arguments_json": args_str[:4000],
                "status": status,
                "duration_ms": int(duration_ms or 0),
                "summary": (summary or "")[:250],
                "error_message": (error_message or "")[:2000],
                "client_ip": (client_ip or "")[:64],
            }
        )
