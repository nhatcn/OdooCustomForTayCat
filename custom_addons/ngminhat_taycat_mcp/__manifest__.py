{
    "name": "MCP Server Tây Cát",
    "summary": "Model Context Protocol (MCP) Streamable HTTP Server kết nối Claude, Cursor, Antigravity & n8n vào Odoo 18",
    "version": "18.0.1.0.0",
    "category": "Productivity/AI",
    "license": "LGPL-3",
    "author": "ngminhat",
    "depends": ["base", "web", "ngminhat_taycat_ai"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "views/mcp_token_views.xml",
        "views/mcp_tool_views.xml",
        "views/mcp_log_views.xml",
        "views/mcp_guide_views.xml",
        "views/mcp_menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ngminhat_taycat_mcp/static/src/guide/**/*",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": True,
    "auto_install": False,
}
