{
    "name": "Tay Cat Studio",
    "summary": "Visual Form, List, Field, Mass-Edit & Home App Studio for Odoo 18 Community",
    "version": "18.0.1.0.0",
    "category": "Technical",
    "license": "LGPL-3",
    "author": "Custom",
    "depends": ["web", "base_setup", "auth_signup", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "views/studio_actions.xml",
        "views/login_templates.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ngminhat_taycat_studio/static/src/studio_service.js",
            "ngminhat_taycat_studio/static/src/systray/**/*",
            "ngminhat_taycat_studio/static/src/home/**/*",
            "ngminhat_taycat_studio/static/src/studio/**/*",
        ],
        "web.assets_frontend": [
            "ngminhat_taycat_studio/static/src/login/login.scss",
            "ngminhat_taycat_studio/static/src/login/login.js",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
