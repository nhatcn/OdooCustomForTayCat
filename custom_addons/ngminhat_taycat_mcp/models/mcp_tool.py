import json

from odoo import _, api, fields, models

_TOOL_TITLES = {
    "get_current_context": "Ngữ cảnh hệ thống & Công ty",
    "get_business_snapshot": "Tổng quan nhanh số liệu Odoo",
    "list_models": "Tìm danh sách Model Odoo",
    "describe_model": "Xem cấu trúc Field của Model",
    "search_records": "Tìm kiếm & Đọc bản ghi (Read-Only)",
    "aggregate_records": "Thống kê / Tổng hợp số liệu (read_group)",
    "search_knowledge": "Tìm kiếm bài viết Kiến thức",
    "read_knowledge_article": "Đọc chi tiết bài viết Kiến thức",
}


class NgminhatTaycatMcpTool(models.Model):
    _name = "ngminhat.taycat.mcp.tool"
    _description = "MCP Server Tool Registry"
    _order = "sequence asc, name asc"

    sequence = fields.Integer(string="Thứ tự", default=10)
    name = fields.Char(string="Mã công cụ", required=True, readonly=True, index=True)
    title = fields.Char(string="Tên hiển thị", readonly=True)
    description = fields.Text(string="Mô tả cho AI", readonly=True)
    schema_json = fields.Text(string="JSON Schema tham số", readonly=True)
    enabled = fields.Boolean(string="Đang bật", default=True)
    read_only = fields.Boolean(string="Chỉ đọc (Read-only)", default=True, readonly=True)
    call_count = fields.Integer(string="Số lần gọi", compute="_compute_call_count")

    _sql_constraints = [
        ("mcp_tool_name_uniq", "unique(name)", "Mã công cụ MCP không được trùng."),
    ]

    def _compute_call_count(self):
        grouped = self.env["ngminhat.taycat.mcp.log"].sudo()._read_group(
            [("tool_name", "in", self.mapped("name"))],
            ["tool_name"],
            ["__count"],
        )
        counts = {name: count for name, count in grouped}
        for rec in self:
            rec.call_count = counts.get(rec.name, 0)

    def to_mcp_schema(self):
        self.ensure_one()
        try:
            params = json.loads(self.schema_json or "{}")
        except Exception:
            params = {"type": "object", "properties": {}}
        return {
            "name": self.name,
            "description": self.description or self.title or self.name,
            "inputSchema": params,
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        }

    @api.model
    def sync_tools(self):
        """Sync read-only tool definitions from ngminhat.taycat.ai.engine without altering enabled toggles."""
        defs = self.env["ngminhat.taycat.ai.engine"].sudo().get_tool_definitions()
        existing = {rec.name: rec for rec in self.sudo().search([])}
        synced = 0
        for idx, td in enumerate(defs, start=1):
            tname = td.get("name")
            if not tname:
                continue
            vals = {
                "sequence": idx * 10,
                "title": _TOOL_TITLES.get(tname, tname),
                "description": td.get("description") or "",
                "schema_json": json.dumps(td.get("parameters") or {"type": "object", "properties": {}}, ensure_ascii=False, indent=2),
                "read_only": True,
            }
            if tname in existing:
                existing[tname].write(vals)
            else:
                vals["name"] = tname
                vals["enabled"] = True
                self.sudo().create(vals)
            synced += 1
        return synced

    def action_sync_tools(self):
        count = self.sync_tools()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("MCP Tools"),
                "message": _("Đã đồng bộ %s công cụ chỉ đọc từ AI Engine.") % count,
                "type": "success",
                "sticky": False,
            },
        }
