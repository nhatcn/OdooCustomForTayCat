# -*- coding: utf-8 -*-
{
    "name": "Tây Cát - Quản lý Phiên bản BoM",
    "summary": "Quản lý phiên bản định mức (BoM), phiếu thay đổi (ECO), so sánh khác biệt và lịch sử chỉnh sửa BoM",
    "description": """
Tây Cát - Quản lý Phiên bản BoM
===============================

Ứng dụng **Phiên bản BoM** giúp quản lý vòng đời và lịch sử thay đổi của định mức nguyên vật liệu (BoM) ngay trên Odoo 18 Community:

* **Quản lý phiên bản BoM (v1, v2, v3...)**: Tự động đánh số phiên bản, lưu trữ bản cũ và giữ duy nhất một phiên bản đang áp dụng cho sản xuất.
* **Phiếu thay đổi (ECO)**: Nhân bản BoM thành bản nháp riêng để điều chỉnh định lượng/nguyên vật liệu mà không ảnh hưởng lệnh sản xuất đang chạy.
* **So sánh khác biệt tự động**: Tổng hợp rõ phần thêm mới, đã xóa, thay đổi và chênh lệch số lượng trước khi duyệt áp dụng.
* **Lịch sử thay đổi & Chụp mốc (Snapshot)**: Tự động ghi vết người sửa, thời điểm và nội dung khi áp dụng qua ECO, sửa trực tiếp trên BoM hoặc chụp mốc lưu trữ JSON.
* **Phân quyền rõ ràng**: Tách quyền *Nhân viên (Xem & Đề xuất ECO)* và *Quản lý (Duyệt & Áp dụng phiên bản)*.
    """,
    "version": "18.0.1.1.0",
    "category": "Manufacturing",
    "license": "LGPL-3",
    "author": "Tay Cat",
    "depends": ["mrp", "mail", "sale_stock", "purchase"],
    "data": [
        "security/plm_security.xml",
        "security/ir.model.access.csv",
        "data/plm_data.xml",
        "views/mrp_bom_views.xml",
        "views/plm_eco_views.xml",
        "views/sale_order_views.xml",
        "views/product_purchase_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ngminhat_taycat_plm/static/src/components/bom_overview/bom_overview_scale.scss",
            "ngminhat_taycat_plm/static/src/components/bom_overview/bom_overview_scale.xml",
            "ngminhat_taycat_plm/static/src/components/bom_overview/bom_overview_scale.js",
            "ngminhat_taycat_plm/static/src/components/traceability/traceability_mindmap.scss",
            "ngminhat_taycat_plm/static/src/components/traceability/traceability_mindmap.xml",
            "ngminhat_taycat_plm/static/src/components/traceability/traceability_mindmap.js",
            "ngminhat_taycat_plm/static/src/components/purchase_price_chart/purchase_price_chart.scss",
            "ngminhat_taycat_plm/static/src/components/purchase_price_chart/purchase_price_chart.xml",
            "ngminhat_taycat_plm/static/src/components/purchase_price_chart/purchase_price_chart.js",
        ],
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}
