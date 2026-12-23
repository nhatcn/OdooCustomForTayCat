# AGENTS.md — Quy Tắc & Kiến Trúc Dự Án Odoo 18 CE Tây Cát

Tài liệu này là bộ quy tắc gốc tự động nạp cho các trợ lý AI khi mở repo `/home/ngminhat/odoo` trên bất kỳ máy nào.

## 1. Tổng quan dự án
- **Nền tảng**: Odoo 18 Community Edition (`addons/`, `odoo/addons/`), đã migrate dữ liệu từ Odoo 18 Enterprise (`scripts/migrate_ee_to_ce.py`) sang database chuẩn **`taycat_ce`**.
- **Nguyên tắc cốt lõi**:
  - Tuyệt đối **không** đưa mã nguồn Odoo Enterprise vào core `addons/` và không sửa core `addons/` cho tính năng riêng.
  - Toàn bộ tính năng mở rộng viết trong `custom_addons/` với tiền tố **`ngminhat_taycat_*`** (riêng module Kiến thức dùng `ngminhat_knowledge` để kế thừa/khớp dữ liệu bảng cũ).
  - Mọi custom model, XML ID, route HTTP, CSS class chính và `ir.config_parameter` mới phải dùng prefix `ngminhat_taycat_*`.
  - Khi làm giao diện OWL tùy biến, ưu tiên tái sử dụng tối đa component chuẩn của Odoo 18 (`Layout`, `ControlPanel`, `o_searchview`, `Dropdown`/`DropdownItem`, `Pager`, `CheckBox`, `web.chartjs_lib`, `o_list_table`, token Bootstrap 5) để đồng nhất với hệ thống.

## 2. Danh sách đầy đủ 12 Custom Modules (`custom_addons/`)
1. `ngminhat_taycat_studio` (`application=True`): Studio trực quan (Form / List / Search / Home, không có QWeb PDF report editor; **chỉ `base.group_system`**), Trang Home dạng lưới App, và trang Login glassmorphism màu thương hiệu **`#0c7c3f`** (ô đăng nhập `Email`, nút ẩn/hiện mật khẩu, đổi ảnh nền trực tiếp).
2. `ngminhat_taycat_tiktok` (`application=True`): Kênh TikTok Shop dùng chung bảng `sale.order` với `order_type = 'tiktok'`, tách menu/quyền riêng (`group_tiktok_user`, `group_tiktok_manager`).
3. `ngminhat_taycat_shopee` (`application=True`): Kênh Shopee dùng chung bảng `sale.order` với `order_type = 'shopee'`, tách menu/quyền riêng (`group_shopee_user`, `group_shopee_manager`). Đơn Bán hàng chuẩn chỉ hiển thị `order_type = 'odoo'` hoặc `False`.
4. `ngminhat_knowledge` (`application=True`): Module Kiến thức thay thế `knowledge` (EE) trên CE, giữ nguyên `knowledge_article`, `knowledge_cover`, `knowledge_article_member`, `knowledge_article_favorite` và URL `/web/image/`.
5. `ngminhat_taycat_ai` (`application=True`): Trợ lý AI đa provider (`gemini`, `openai`, `anthropic`, `openai_compatible`), nút bong bóng chat góc dưới phải + workspace toàn màn hình, **chỉ đọc (read-only)** theo đúng quyền user hiện tại (chặn `BLOCKED_MODELS` và `SECRET_FIELD_PATTERNS`), mặc định Gemini `gemini-3.5-flash-lite`.
6. `ngminhat_taycat_production_plan` (`application=True`): Kế hoạch sản xuất theo mẻ Đòn, theo dõi công đoạn, trừ tồn NVL tức thì ngoài Odoo và trừ đơn đã giao. Quyền: `group_plan_user` / `group_plan_manager`.
7. `ngminhat_taycat_packing` (`application=True`): Giao diện đóng hàng mobile/tablet nhúng trong Odoo 18, đọc trực tiếp từ `sale.order` (cron cũ đã tắt), quy đổi BOM Sá và đợt Shipper (`ngminhat.taycat.pack.*`). Quyền: `group_packing_user` / `group_packing_manager` / `group_packing_admin`.
8. `ngminhat_taycat_plm` (`application=True`): Quản lý phiên bản BoM, phiếu thay đổi (ECO), so sánh khác biệt và lịch sử chỉnh sửa BoM (`ngminhat.taycat.plm.*`). Quyền: `group_ngminhat_taycat_plm_user` (implied từ `mrp.group_mrp_user`) / `group_ngminhat_taycat_plm_manager` (implied từ `mrp.group_mrp_manager`, `base.group_system`).
9. `ngminhat_taycat_rnd` (`application=True`): Quy trình Sale → R&D → QA cho công thức mẫu riêng theo khách hàng & đơn bán (`ngminhat.taycat.rnd.*`, phụ thuộc `ngminhat_taycat_plm`). **Bảo mật tuyệt đối**: Sale (`group_ngminhat_taycat_rnd_sale`) bị chặn đọc BoM riêng & dòng NVL (`ir.rule` trên `mrp.bom`, `mrp.bom.line` qua `is_customer_rnd_bom`). Khi chốt mẫu tạo BoM riêng `sequence = 99`.
10. `ngminhat_taycat_mcp` (`application=True`): MCP Streamable HTTP Server (`/ngminhat_taycat_mcp/health`, `/ngminhat_taycat_mcp/mcp`) kết nối Claude, Cursor, Antigravity & n8n vào Odoo 18 (phụ thuộc `ngminhat_taycat_ai`). Quyền: `group_mcp_manager`.
11. `ngminhat_taycat_backup` (`application=False`): Sao lưu Database & Filestore tự động (`ir_cron_ngminhat_taycat_cloud_backup`) lên Google Drive và OneDrive (`/ngminhat_taycat_backup/oauth/{google,onedrive}/callback`). **Chỉ `base.group_system`**.
12. `ngminhat_taycat_forecast` (`application=False`): Dự báo bán hàng & phân tích dịp Lễ/Tết nằm dưới **Bán hàng → Báo cáo** (`sale.menu_sale_report`, `sales_team.group_sale_manager`). Nguồn: đơn Odoo ngoài sàn (loại trừ `tiktok`/`shopee` và `cancel`, **tính cả báo giá `draft`/`sent`**), mốc thời gian `create_date` giờ Việt Nam (`Asia/Ho_Chi_Minh`), gồm giao diện Ma trận & Chart.js OWL, Pivot/Graph SQL view live, quản lý Lễ/Tết (hệ số quy đổi theo tỷ lệ ngày trong tháng) và xuất `.xlsx` (`/ngminhat_taycat_forecast/export_xlsx`).

## 3. Quy tắc kỹ thuật & các bẫy bắt buộc tránh
- **SCSS `libsass` trong Odoo 18**: Không dùng hàm CSS `min(...)`, `max(...)`, hay `clamp(...)` trong `.scss` vì `libsass` lỗi biên dịch bundle. Phải tách thành `height` + `max-height` (hoặc `width` + `max-width`).
- **Bảng dính (Sticky header + cột trái) trên `.o_list_table`**: Odoo 18 đặt `--sticky-header-zindex: 1` trên `.o_list_renderer`, tạo stacking context thấp khiến `tbody .col_sticky` dễ cuộn đè lên `thead`. Phải ghi đè `--sticky-header-zindex: 20` trên `.o_list_renderer`, đặt `thead { position: sticky; top: 0; z-index: 20; }` (giữ chung các hàng tiêu đề trong 1 khối) và đặt `z-index` thấp hơn (`2`) cho `tbody .col_sticky` với nền đặc.
- **JS trên trang Login (`web.assets_frontend_lazy`)**: `/web/login` nạp `web.assets_frontend` dạng lazy sau `window.load` (`DOMContentLoaded` đã bắn trước đó). Trong `ngminhat_taycat_studio/static/src/login/login.js`, luôn dùng event delegation trực tiếp trên `document`, không bọc trong `DOMContentLoaded`.
- **An toàn xóa trường trong Studio**: Gỡ thẻ `<field>` / `<xpath>` trong tất cả ngôn ngữ (`res.lang`) trước khi `unlink()` trường `x_studio_*`, và kích hoạt `env.bus.trigger("CLEAR-CACHES")` khi đóng Studio.
- **Bảo mật dữ liệu R&D & AI/MCP**:
  - Giữ nguyên rule chặn Sale đọc `mrp.bom` / `mrp.bom.line` có `is_customer_rnd_bom = True`.
  - Trợ lý AI / MCP tuân thủ quyền `self.env` của user và chặn `BLOCKED_MODELS` / `SECRET_FIELD_PATTERNS`.
- **Docker Dev vs Server**:
  - `Dockerfile` đóng gói `custom_addons/` vào image `nhatcn24/ngminhat-taycat-odoo:18.0`.
  - Ở máy dev, kiểm thử thay đổi qua `docker compose up -d --build odoo` (truy cập `http://localhost:8070`, DB `taycat_ce`).
  - Ở server (`103.110.129.147`, thư mục `~/taycat`), chỉ kéo image (`docker compose pull odoo && docker compose up -d odoo`), **tuyệt đối không** chạy `docker compose down -v` và **không** thêm `--build` trên server.
- **Thêm module mới vào `docker/entrypoint.sh`**:
  - Phải cập nhật `AUTO_UPGRADE_MODULES` trong `docker-compose.yml` ở **cả dev và server** (vì `docker compose pull` không cập nhật `docker-compose.yml` trên server).
  - Nếu server đã khởi động image mới trước khi cập nhật `AUTO_UPGRADE_MODULES`, cần xóa `/var/lib/odoo/.last_custom_addons_hash` trong `taycat_odoo_app` rồi chạy `docker compose up -d --force-recreate odoo` để entrypoint tự chạy `-i`.
- **Thông số riêng từng DB**: `ir.config_parameter` (như `ngminhat_taycat_ai.api_key`, `ngminhat_taycat_ai.provider`, cấu hình OAuth backup) tách biệt giữa DB dev và DB production trên server. Luôn giữ `report.url = http://127.0.0.1:8069`.
- **An toàn thao tác**: Không tự ý `git push` hoặc `docker push` khi chưa có yêu cầu trực tiếp từ người dùng. Không gửi dữ liệu nội bộ qua API LLM thật trong các script kiểm thử tự động nếu chưa được xác nhận.

## 4. Tài liệu tham chiếu chi tiết
- Quy tắc migration EE→CE, chi tiết đầy đủ 12 custom module & schema: [MIGRATION_AND_CUSTOM_RULES.md](MIGRATION_AND_CUSTOM_RULES.md)
- Quy trình build, push Docker Hub & deploy lên Cloud Server: [DEPLOY_DOCKER_GUIDE.md](DEPLOY_DOCKER_GUIDE.md)
