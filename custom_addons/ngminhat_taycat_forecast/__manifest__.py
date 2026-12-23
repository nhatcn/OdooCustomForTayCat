# -*- coding: utf-8 -*-
{
    "name": "Tây Cát - Dự báo Bán hàng",
    "summary": "Báo cáo ma trận, dự báo bán hàng theo Khách hàng/Sản phẩm, phân tích dịp Lễ Tết & sự kiện đặc biệt (trừ TikTok/Shopee, trừ đơn hủy)",
    "description": """
Tây Cát - Dự báo Bán hàng
=========================

Tích hợp ngay trong **Bán hàng → Báo cáo**:

* **Nguồn dữ liệu**: Đơn bán hàng Odoo chuẩn (`order_type` là `odoo` hoặc trống), loại trừ TikTok/Shopee và đơn đã hủy, tính cả đơn báo giá (`draft`/`sent`) và gom theo **ngày tạo đơn (`create_date`, múi giờ Việt Nam)**.
* **Báo cáo ma trận & Dự báo (OWL)**: Bảng T1→T12, tổng năm, bình quân, dự báo 3/6/12 tháng tới theo nhiều phương pháp (*TB tháng*, *TB có trọng số*, *Cùng kỳ năm trước*), biểu đồ trực quan, phân tích tác động từng dịp Lễ/Tết và xuất Excel `.xlsx`.
* **Phân tích Pivot / Biểu đồ chuẩn Odoo**: Kéo-thả linh hoạt Thực tế & Dự báo theo Khách hàng, Sản phẩm, Nhóm sản phẩm, NVKD, Dịp lễ/Tết.
* **Quản lý dịp Lễ, Tết & Sự kiện đặc biệt**: Cấu hình khoảng ngày, loại dịp và hệ số tăng/giảm (%).
    """,
    "version": "18.0.1.0.0",
    "category": "Sales/Reporting",
    "license": "LGPL-3",
    "author": "Tay Cat",
    "depends": ["sale_management", "ngminhat_taycat_tiktok"],
    "data": [
        "security/ir.model.access.csv",
        "data/forecast_event_data.xml",
        "views/forecast_event_views.xml",
        "views/forecast_report_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "ngminhat_taycat_forecast/static/src/forecast/forecast_board.scss",
            "ngminhat_taycat_forecast/static/src/forecast/forecast_board.xml",
            "ngminhat_taycat_forecast/static/src/forecast/forecast_board.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
