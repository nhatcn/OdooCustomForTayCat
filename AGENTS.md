# AGENTS.md — Quy Tắc & Kiến Trúc Dự Án Odoo 18 CE Tây Cát

Tài liệu này là bộ quy tắc gốc tự động nạp cho các trợ lý AI khi mở repo `/home/ngminhat/odoo` trên bất kỳ máy nào.

## 1. Tổng quan dự án
- **Nền tảng**: Odoo 18 Community Edition (`addons/`, `odoo/addons/`), đã migrate dữ liệu từ Odoo 18 Enterprise (`scripts/migrate_ee_to_ce.py`) sang database chuẩn **`taycat_ce`**.
- **Nguyên tắc cốt lõi**:
  - Tuyệt đối **không** đưa mã nguồn Odoo Enterprise vào core `addons/`.
  - Toàn bộ tính năng mở rộng viết trong `custom_addons/` với tiền tố **`ngminhat_taycat_*`** (riêng module Kiến thức dùng `ngminhat_knowledge` để kế thừa/khớp dữ liệu bảng cũ).
  - Mọi custom model, XML ID, route HTTP, CSS class chính và `ir.config_parameter` mới phải dùng prefix `ngminhat_taycat_*`.

## 2. Các Custom Modules hiện tại (`custom_addons/`)
1. `ngminhat_taycat_studio`: Studio trực quan (Form / List / Search / Home, không có QWeb PDF report editor; chỉ `base.group_system`), Trang Home dạng lưới App, và trang Login glassmorphism màu thương hiệu **`#0c7c3f`** (ô đăng nhập `Email`, nút ẩn/hiện mật khẩu).
2. `ngminhat_taycat_tiktok`: Kênh TikTok Shop dùng chung bảng `sale.order` với `order_type = 'tiktok'`, tách menu/quyền riêng (`group_tiktok_user`, `group_tiktok_manager`).
3. `ngminhat_taycat_shopee`: Kênh Shopee dùng chung bảng `sale.order` với `order_type = 'shopee'`, tách menu/quyền riêng (`group_shopee_user`, `group_shopee_manager`). Đơn Bán hàng chuẩn chỉ hiển thị `order_type = 'odoo'` hoặc `False`.
4. `ngminhat_knowledge`: Module Kiến thức thay thế `knowledge` (EE) trên CE, giữ nguyên `knowledge_article`, `knowledge_cover`, `knowledge_article_member`, `knowledge_article_favorite` và URL `/web/image/`.
5. `ngminhat_taycat_ai`: Trợ lý AI đa provider (`gemini`, `openai`, `anthropic`, `openai_compatible`), nút bong bóng chat góc dưới bên phải + workspace toàn màn hình, chỉ đọc dữ liệu (**read-only**) theo đúng quyền user hiện tại (chặn `BLOCKED_MODELS` và `SECRET_FIELD_PATTERNS`), mặc định Gemini `gemini-3.5-flash-lite`.

## 3. Quy tắc kỹ thuật & các bẫy bắt buộc tránh
- **SCSS `libsass` trong Odoo 18**: Không dùng hàm CSS `min(px, calc(...))` hay `max(px, calc(...))` trong `.scss` vì `libsass` lỗi biên dịch bundle. Phải tách thành `height` + `max-height` (hoặc `width` + `max-width`).
- **JS trên trang Login (`web.assets_frontend_lazy`)**: `/web/login` nạp `web.assets_frontend` dạng lazy sau `window.load` (`DOMContentLoaded` đã bắn trước đó). Trong `ngminhat_taycat_studio/static/src/login/login.js`, luôn dùng event delegation trực tiếp trên `document`, không bọc trong `DOMContentLoaded`.
- **Docker Dev vs Server**:
  - `Dockerfile` đóng gói `custom_addons/` vào image `nhatcn24/ngminhat-taycat-odoo:18.0`.
  - Ở máy dev, kiểm thử thay đổi qua `docker compose up -d --build odoo` (truy cập `http://localhost:8070`, DB `taycat_ce`).
  - Ở server (`103.110.129.147`, thư mục `~/taycat`), chỉ kéo image (`docker compose pull odoo && docker compose up -d odoo`), **tuyệt đối không** chạy `docker compose down -v` và **không** thêm `--build` trên server.
- **Thêm module mới vào `docker/entrypoint.sh`**:
  - Phải cập nhật `AUTO_UPGRADE_MODULES` trong `docker-compose.yml` ở **cả dev và server** (vì `docker compose pull` không cập nhật `docker-compose.yml` trên server).
  - Nếu server đã khởi động image mới trước khi cập nhật `AUTO_UPGRADE_MODULES`, cần xóa `/var/lib/odoo/.last_custom_addons_hash` trong `taycat_odoo_app` rồi chạy `docker compose up -d --force-recreate odoo` để entrypoint tự chạy `-i`.
- **Thông số riêng từng DB**: `ir.config_parameter` (như `ngminhat_taycat_ai.api_key`, `ngminhat_taycat_ai.provider`) tách biệt giữa DB dev và DB production trên server.
- **An toàn thao tác**: Không tự ý `git push` hoặc `docker push` khi chưa có yêu cầu trực tiếp từ người dùng. Không gửi dữ liệu nội bộ qua API LLM thật trong các script kiểm thử tự động nếu chưa được xác nhận.

## 4. Tài liệu tham chiếu chi tiết
- Quy tắc migration EE→CE, chi tiết các custom module & schema: [MIGRATION_AND_CUSTOM_RULES.md](MIGRATION_AND_CUSTOM_RULES.md)
- Quy trình build, push Docker Hub & deploy lên Cloud Server: [DEPLOY_DOCKER_GUIDE.md](DEPLOY_DOCKER_GUIDE.md)
