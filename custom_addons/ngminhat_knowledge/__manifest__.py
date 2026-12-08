{
    "name": "Kiến thức",
    "summary": "Modern Knowledge Base, Collaborative Workspace & Documentation for Odoo 18 CE",
    "version": "18.0.1.0.0",
    "category": "Productivity/Knowledge",
    "license": "LGPL-3",
    "author": "ngminhat",
    "depends": ["mail", "html_editor", "web"],
    "data": [
        "security/ir.model.access.csv",
        "security/knowledge_security.xml",
        "data/ir_cron_data.xml",
        "views/knowledge_article_views.xml",
        "views/knowledge_menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ngminhat_knowledge/static/src/components/**/*",
            "ngminhat_knowledge/static/src/workspace/**/*",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
