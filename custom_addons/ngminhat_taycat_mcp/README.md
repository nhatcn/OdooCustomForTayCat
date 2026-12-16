# `ngminhat_taycat_mcp` — Odoo 18 MCP Server (Streamable HTTP)

Module cung cấp **Model Context Protocol (MCP) Server** chuẩn **Streamable HTTP (`2025-03-26`)** chạy trực tiếp bên trong Odoo 18 CE Tây Cát, cho phép các AI client (**Antigravity**, **Cursor**, **Claude Desktop**, **n8n**) truy vấn dữ liệu Odoo **chỉ đọc (Read-only)** theo đúng quyền User Odoo.

## Endpoints
- `POST /ngminhat_taycat_mcp/mcp` — Endpoint MCP JSON-RPC 2.0 (`Authorization: Bearer <token>`)
- `GET /ngminhat_taycat_mcp/health` — Kiểm tra trạng thái hoạt động (`200 OK`)

## Các bước kết nối nhanh
1. Vào app **MCP Server** trên Odoo → **Token kết nối AI** → **Mới**.
2. Nhập tên kết nối, chọn **Chạy theo quyền User**, bấm **Lưu**, rồi bấm **Cấp & Xem Token / JSON kết nối**.
3. Sao chép Token (`tc_mcp_...`) hoặc JSON cấu hình dán vào AI client:

### Antigravity / Cursor (`mcp_config.json` / `mcp.json`)
```json
{
  "mcpServers": {
    "taycat-odoo": {
      "url": "http://localhost:8070/ngminhat_taycat_mcp/mcp",
      "headers": {
        "Authorization": "Bearer tc_mcp_xxx"
      }
    }
  }
}
```
*(Khi kết nối qua Internet/VPS, thay `http://localhost:8070` bằng `https://<domain-odoo-cua-ban>`.)*

### Claude Desktop (`claude_desktop_config.json`)
```json
{
  "mcpServers": {
    "taycat-odoo": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://localhost:8070/ngminhat_taycat_mcp/mcp",
        "--header",
        "Authorization: Bearer tc_mcp_xxx"
      ]
    }
  }
}
```

### n8n (AI Agent → MCP Client Tool)
- **Transport**: `HTTP Streamable`
- **Endpoint**: `https://<domain>/ngminhat_taycat_mcp/mcp`
- **Header Auth**: `Authorization: Bearer tc_mcp_xxx`
