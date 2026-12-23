# -*- coding: utf-8 -*-
{
    "name": "Tây Cát - Mẫu thử R&D",
    "summary": "Quy trình Sale → R&D → QA cho yêu cầu công thức riêng theo khách hàng & đơn bán, bảo mật BoM với Sale và tạo BoM riêng khi chốt mẫu",
    "description": """
Tây Cát - Mẫu thử R&D
=====================

Quản lý trọn vẹn quy trình phát triển công thức mẫu thử theo từng khách hàng và đơn bán hàng:

* **Khởi tạo từ Đơn hàng (`sale.order`)**: Sale bấm *Tạo yêu cầu R&D* ngay trên đơn (không cần dùng dòng sản phẩm dịch vụ giả).
* **Quản lý nhiều vòng thử mẫu (`Mẫu #1, #2, #3...`)**: R&D ghi nhận công thức, quy trình, ảnh mẫu và tự động so sánh khác biệt NVL giữa các vòng.
* **Đánh giá QA gọn nhẹ**: QA xem được công thức để kiểm soát phụ gia/thị trường, chấm *Đạt / Đạt có điều kiện / Chưa đạt*, tự tạo nhắc việc trả về R&D hoặc báo Sale.
* **Bảo mật BoM tuyệt đối với Sale**: Chặn quyền đọc định lượng NVL, BoM, diff và ghi chú kỹ thuật ngay ở tầng dữ liệu backend.
* **Chốt thành BoM riêng cho khách**: Khi khách duyệt mẫu, tạo BoM riêng (`sequence = 99`) gắn khách hàng, đơn hàng và phiếu R&D — không ghi đè BoM chuẩn.
    """,
    "version": "18.0.1.0.0",
    "category": "Manufacturing",
    "license": "LGPL-3",
    "author": "Tay Cat",
    "depends": ["sale_management", "mrp", "mail", "ngminhat_taycat_plm"],
    "data": [
        "security/rnd_security.xml",
        "security/ir.model.access.csv",
        "data/rnd_data.xml",
        "views/rnd_request_views.xml",
        "views/rnd_sample_views.xml",
        "views/rnd_inherit_views.xml",
        "views/rnd_config_views.xml",
    ],
    "installable": True,
    "application": True,
    "auto_install": False,
}
