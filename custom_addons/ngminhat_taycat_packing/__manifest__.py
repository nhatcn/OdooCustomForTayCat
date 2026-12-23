{
    "name": "Tây Cát - Đóng hàng",
    "summary": "Giao diện đóng hàng mobile/tablet nhúng trực tiếp trong Odoo 18 với quy đổi BOM Sá và đợt Shipper",
    "version": "18.0.1.2.0",
    "category": "Inventory/Delivery",
    "license": "LGPL-3",
    "author": "Tay Cat",
    "depends": ["sale_management", "mail"],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/ir_cron_data.xml",
        "views/pack_order_views.xml",
        "views/pack_config_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ngminhat_taycat_packing/static/src/packing/packing_board.scss",
            "ngminhat_taycat_packing/static/src/packing/packing_board.xml",
            "ngminhat_taycat_packing/static/src/packing/packing_alert_service.js",
            "ngminhat_taycat_packing/static/src/packing/packing_board.js",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
