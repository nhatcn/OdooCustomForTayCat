{
    "name": "Trợ lý AI",
    "summary": "Multi-Provider AI Assistant for Odoo 18 CE (Gemini, OpenAI, Claude, Custom API) with Read-Only Live Data Q&A",
    "version": "18.0.1.0.0",
    "category": "Productivity/Discuss",
    "license": "LGPL-3",
    "author": "ngminhat",
    "depends": ["web", "mail", "base_setup"],
    "data": [
        "security/ir.model.access.csv",
        "security/ai_security.xml",
        "views/res_config_settings_views.xml",
        "views/ai_menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ngminhat_taycat_ai/static/src/utils/**/*",
            "ngminhat_taycat_ai/static/src/components/**/*",
            "ngminhat_taycat_ai/static/src/systray/**/*",
            "ngminhat_taycat_ai/static/src/workspace/**/*",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
