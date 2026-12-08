# Odoo 18 Community Edition — Tây Cát ERP

Hệ thống ERP nội bộ của **Tây Cát** chạy trên nền tảng **Odoo 18 Community Edition (CE)**, đã được chuyển đổi dữ liệu đầy đủ từ Odoo 18 Enterprise (EE) sang database chuẩn **`taycat_ce`**, đóng gói chạy đồng nhất qua **Docker Compose**.

---

## 1. Các Custom Modules (`custom_addons/`)

Toàn bộ tính năng mở rộng cho Tây Cát được phát triển độc lập trong [`custom_addons/`](custom_addons) (tuyệt đối không đưa mã nguồn EE vào core [`addons/`](addons)):

| Module | Mô tả chính |
| :--- | :--- |
| **`ngminhat_taycat_studio`** | Studio trực quan cho `base.group_system` (Form / List / Search / Trang Home), màn hình Home dạng lưới App, và giao diện Login/Signup/Reset Password glassmorphism theo màu thương hiệu Tây Cát (`#0c7c3f`). |
| **`ngminhat_taycat_tiktok`** | Quản lý kênh **TikTok Shop** dùng chung bảng `sale.order` (`order_type = 'tiktok'`), tách menu & phân quyền riêng (`group_tiktok_user`, `group_tiktok_manager`), đồng bộ đơn hàng, sản phẩm, API log & webhook. |
| **`ngminhat_taycat_shopee`** | Quản lý kênh **Shopee** dùng chung bảng `sale.order` (`order_type = 'shopee'`), tách menu & phân quyền riêng (`group_shopee_user`, `group_shopee_manager`), hỗ trợ OAuth v2, Webhook, Queue Order, sản phẩm & biến thể Shopee. |
| **`ngminhat_knowledge`** | Module **Kiến thức** thay thế hoàn toàn `knowledge` (EE) trên Community: tái sử dụng toàn bộ dữ liệu bài viết, mẫu, phân quyền, yêu thích, ảnh bìa cũ và bổ sung Spotlight `Ctrl+K`, Thư viện mẫu, Mục lục tự động, Export Markdown/HTML. |
| **`ngminhat_taycat_ai`** | **Trợ lý AI** đa nhà cung cấp (`gemini`, `openai`, `anthropic`, `openai_compatible`) dạng bong bóng chat + workspace toàn màn hình, tra cứu dữ liệu Odoo & Kiến thức **chỉ đọc (read-only)** theo đúng phân quyền của user hiện tại. |

---

## 2. Chạy nhanh trên máy mới với đầy đủ dữ liệu Tây Cát

Dự án hỗ trợ chạy trọn bộ bằng Docker Compose (`postgres:16-alpine` + `odoo` + `cloudflared` tùy chọn).

1. **Chuẩn bị gói dữ liệu `docker/seed/`** (thư mục này bị `.gitignore` bỏ qua, không lưu trên Git):
   - Đặt `taycat_ce.sql.gz` và `filestore/` vào `docker/seed/` (hoặc xuất mới từ máy đang chạy bằng `bash scripts/export_docker_seed.sh --pack`).
2. **Build và khởi chạy container:**
   ```bash
   docker compose up -d --build db odoo
   docker compose logs -f odoo
   ```
3. **Truy cập hệ thống:**
   - Mở trình duyệt tại `http://localhost:8070` (database `taycat_ce`).

> Xem hướng dẫn chi tiết từng bước (cả máy cũ lẫn máy mới, xử lý sự cố và cấu hình môi trường) tại **[SETUP_NEW_MACHINE_GUIDE.md](SETUP_NEW_MACHINE_GUIDE.md)**.

---

## 3. Cấu trúc thư mục chính

```text
.
├── addons/                     # Odoo 18 Community core addons
├── odoo/                       # Odoo 18 core engine
├── custom_addons/              # Các module mở rộng riêng của Tây Cát (ngminhat_*)
├── docker/
│   ├── entrypoint.sh           # Tự động restore DB/filestore lần đầu & auto-upgrade custom_addons
│   ├── odoo.conf               # Cấu hình Odoo trong container
│   └── seed/                   # Dữ liệu seed local (gitignored): taycat_ce.sql.gz + filestore/
├── scripts/
│   ├── export_docker_seed.sh   # Xuất DB + filestore hiện tại thành gói seed
│   ├── install_docker_ubuntu.sh# Cài nhanh Docker & Compose v2 trên Ubuntu/WSL2
│   ├── migrate_ee_to_ce.py     # Script migrate & làm sạch DB từ EE sang CE
│   └── restore_knowledge_from_dump.py
├── Dockerfile                  # Đóng gói Odoo 18 CE + custom_addons (nhatcn24/ngminhat-taycat-odoo:18.0)
└── docker-compose.yml          # Khai báo service db, odoo, cloudflared
```

---

## 4. Tài liệu trong repo

- **[SETUP_NEW_MACHINE_GUIDE.md](SETUP_NEW_MACHINE_GUIDE.md)** — Hướng dẫn clone repo về máy mới và chạy đầy đủ dữ liệu Tây Cát.
- **[DEPLOY_DOCKER_GUIDE.md](DEPLOY_DOCKER_GUIDE.md)** — Quy trình build, push Docker Hub và cập nhật lên Cloud Server.
- **[MIGRATION_AND_CUSTOM_RULES.md](MIGRATION_AND_CUSTOM_RULES.md)** — Chi tiết thiết kế các custom modules, phân quyền và quy tắc migration EE → CE.
- **[AGENTS.md](AGENTS.md)** — Quy tắc kiến trúc và các lưu ý kỹ thuật cốt lõi của dự án.
