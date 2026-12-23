# Quy Tắc Hệ Thống, Migration DB (EE → CE) & Custom Addons Tây Cát

Tài liệu này tổng hợp toàn bộ quy tắc kỹ thuật, quy ước đặt tên `ngminhat_taycat_*`, cấu trúc custom addons, luồng tách kênh đơn hàng (Bán hàng / TikTok / Shopee), và quy trình tự động hóa chuyển đổi database từ bản Odoo 18 Enterprise (EE) sang Odoo 18 Community (CE).

---

## 1. Quy ước đặt tên & Kiến trúc thư mục

- **Quy tắc đặt tên bắt buộc**: Toàn bộ custom module, model nội bộ của Studio, XML ID, route HTTP, CSS prefix và config key (`ir.config_parameter`) mới thêm vào đều sử dụng tiền tố **`ngminhat_taycat_*`**.
- **Core Odoo 18 Community**: `/home/ngminhat/odoo/addons` và `/home/ngminhat/odoo/odoo/addons` (không chép code EE vào đây).
- **Custom Addons (Community)**: `/home/ngminhat/odoo/custom_addons` (hiện có **12 module**):
  - `ngminhat_taycat_studio`: Studio trực quan (Form / List / Search / Trang Home, bỏ PDF QWeb editor), Trang Home dạng lưới App, và giao diện Login kính mờ (glassmorphism) theo màu thương hiệu Tây Cát (`#0c7c3f`).
  - `ngminhat_taycat_tiktok`: Module quản lý đơn hàng, sản phẩm, vận hành, log API/Webhook/Queue và cấu hình TikTok Shop (giữ nguyên toàn bộ dữ liệu lịch sử từ DB cũ).
  - `ngminhat_taycat_shopee`: Module quản lý đơn hàng, sản phẩm Shopee, vận hành đồng bộ, log Queue/Webhook/Mismatch và cấu hình Shopee tách riêng khỏi Bán hàng (giữ nguyên toàn bộ dữ liệu lịch sử từ DB cũ).
  - `ngminhat_knowledge`: Module **Kiến thức** thay thế `knowledge` (EE) trên Community — tái sử dụng 100% dữ liệu bài viết, mẫu, phân quyền, yêu thích, ảnh bìa cũ từ DB và bổ sung Spotlight `Ctrl+K`, `/clipboard`, Thư viện mẫu, Mục lục tự động, Export Markdown/HTML.
  - `ngminhat_taycat_ai`: Module **Trợ lý AI** đa nhà cung cấp (Google Gemini, OpenAI, Claude, Custom API) với nút chat nổi Systray mọi màn hình + App toàn màn hình riêng, tra cứu dữ liệu Odoo & Kiến thức **chỉ đọc (read-only)** theo đúng phân quyền của từng user.
  - `ngminhat_taycat_production_plan`: Kế hoạch sản xuất nhanh theo mẻ Đòn, theo dõi công đoạn, trừ tồn NVL tức thì ngoài Odoo và trừ đơn đã giao.
  - `ngminhat_taycat_packing`: Giao diện đóng hàng mobile/tablet nhúng trong Odoo 18 với quy đổi BOM Sá và đợt Shipper.
  - `ngminhat_taycat_plm`: Quản lý phiên bản BoM, phiếu thay đổi (ECO), so sánh khác biệt và lịch sử chỉnh sửa BoM.
  - `ngminhat_taycat_rnd`: Quy trình Sale → R&D → QA cho công thức mẫu riêng theo khách hàng & đơn bán, bảo mật BoM với Sale và tạo BoM riêng (`sequence = 99`) khi chốt mẫu.
  - `ngminhat_taycat_mcp`: MCP Streamable HTTP Server kết nối Claude, Cursor, Antigravity & n8n vào Odoo 18.
  - `ngminhat_taycat_backup`: Sao lưu Database & Filestore tự động lên Google Drive và Microsoft OneDrive.
  - `ngminhat_taycat_forecast`: Báo cáo ma trận T1–T12, biểu đồ Chart.js, Pivot/Graph SQL view live, quản lý dịp Lễ/Tết & xuất Excel dự báo bán hàng (tích hợp dưới **Bán hàng → Báo cáo**).
- **Script migration tự động**: [`scripts/migrate_ee_to_ce.py`](file:///home/ngminhat/odoo/scripts/migrate_ee_to_ce.py) (và [`scripts/restore_knowledge_from_dump.py`](file:///home/ngminhat/odoo/scripts/restore_knowledge_from_dump.py) để trích/nạp riêng dữ liệu Knowledge khi cần).
- **Filestore chuẩn của Odoo**: `~/.local/share/Odoo/filestore/<ten_db>`

### Lệnh khởi động chuẩn
- **Môi trường Dev bằng Docker Compose (khuyên dùng để test đúng bản đóng gói `http://localhost:8070`)**:
```bash
docker compose up -d --build odoo
```
- **Chạy trực tiếp trên host với `odoo-venv`**:
```bash
./odoo-venv/bin/python3 ./odoo-bin --addons-path=addons,custom_addons -d taycat_ce --dev=all
```

---

## 2. Quy tắc Clean & Migrate Database (EE + 3rd-party → CE)

Khi chuyển từ file backup `.dump` (bản EE + các module `biz_*`, `saas_*`, `queue_job`,...) sang chạy trên mã nguồn CE hiện tại, [`scripts/migrate_ee_to_ce.py`](file:///home/ngminhat/odoo/scripts/migrate_ee_to_ce.py) tuân thủ các nguyên tắc sau:

### 2.1. Những gì được giữ nguyên (Bảo toàn dữ liệu 100%)
1. **Dữ liệu nghiệp vụ cốt lõi**: Toàn bộ đối tác (`res.partner`: 2,702), người dùng (`res.users`), sản phẩm (`product.template`, `product.product` — kể cả các sản phẩm phí sàn/vận chuyển), đơn bán (`sale.order`), đơn mua (`purchase.order`), hóa đơn (`account.move`), kho (`stock.picking`, `stock.quant`, `stock.lot`, `stock.location`), lệnh sản xuất (`mrp.production`: 11,082, `mrp.bom`), dự án (`project.task`), nhân sự (`hr.employee`), CRM (`crm.lead` — giữ nguyên namespace XMLID `TC.*`), file đính kèm (`ir.attachment` + `filestore`).
2. **Dữ liệu TikTok & Shopee cũ (trong `PRESERVED_EXTRA_TABLES`)**:
   - **TikTok**: `tiktok_service` (1), `tiktok_shop` (1), `tiktok_delivery_carrier` (11), `tiktok_delivery_service` (3), `tiktok_payment_method` (1), `tiktok_stock_warehouse` (1), `stock_warehouse_tiktok_stock_warehouse_rel` (1), `tiktok_product_category` (2,124), `tiktok_product_brand` (2), `tiktok_product_template` (32), `tiktok_product_product` (81), `tiktok_api_request` (3,338), `tiktok_queue_order` (22,324), `tiktok_webhook` (10,004), `tiktok_import_export_operation`.
   - **Shopee / Ecommerce**: `ecommerce_shop` (2), `shopee_shop` (1), `shopee_product_category` (2,115), `ecommerce_product` (12), `shopee_queue_order` (68), `log_history_shopee` (637), `ecommerce_webhook`, `ecommerce_transaction_log`, `wizard_sync_ecommerce_shopee` (2), `shopee_shop_wizard_sync_ecommerce_shopee_rel` (2).
   - **Kiến thức / Knowledge**: `knowledge_article` (172: 171 active gồm 31 bản mẫu, 1 thùng rác), `knowledge_article_favorite` (26), `knowledge_article_member` (80), `knowledge_article_stage` (6), `knowledge_article_template_category` (5), `knowledge_article_thread`, `knowledge_cover` (7), `knowledge_invite`, `knowledge_invite_res_partner_rel` — đồng thời bảo toàn các `ir_attachment` của `knowledge.cover` (`res_model = 'knowledge.cover'`) và chuẩn hóa URL `/web/image/` trong `knowledge_article.body`.
   - **Cột trên `sale_order` (`PRESERVED_EXTRA_COLUMNS`)**: `order_type`, `order_number`, `ecommerce_shipping_carrier`, `check_message_tiktok`, `error_message_tiktok`, `error_has_product_not_link_msg`, `check_has_product_not_link`, toàn bộ cột `tiktok_*` và `shopee_*`.
   - Gỡ bỏ metadata view/model/cron cũ của `biz_tiktok` / `biz_ecommerce_shopee` / `biz_sales_channel` / `knowledge` để các module CE (`ngminhat_taycat_tiktok`, `ngminhat_taycat_shopee`, `ngminhat_knowledge`) đăng ký lại model/view sạch trên chính dữ liệu cũ đó.
   - Hạ ràng buộc `NOT NULL` cũ trên `shopee_shop.sync_inventory`.
3. **Tùy biến Studio hợp lệ (`studio_customization`)**:
   - Bảo toàn các trường `x_studio_*` (`state = 'manual'`), `ir.default`, các view/menu/action hợp lệ bằng cách chuyển `ir_model_data.module` sang `'__custom__'`.
   - Tự động sửa các XPath không còn tương thích với CE:
     - View `3202` (`stock.picking.list`): bỏ `default_order="expected_start_date desc"`.
     - View `3219` (`product.template.product.form`): đổi `//field[@name='product_type']` → `//field[@name='type']`.
   - Xóa các view/action Studio phụ thuộc module đã gỡ (`3609`, `3743`, `1159..1161`).

### 2.2. Những gì bị gỡ/làm sạch
1. **Metadata của các module không có trên đĩa**: `ir_cron`, `ir_ui_view` (cùng `gantt`, `map`, `cohort`, `grid`), `ir_act_window` / `ir_act_window_view` / `ir_act_server` / `ir_act_client` / `ir_act_report_xml`, `ir_ui_menu` (và xóa `action` trỏ tới action đã mất), `ir_rule`, `ir_model_access` (khôi phục `access_hr_work_entry_system` về `base.group_system`), `res_groups`, `ir_filters` của model không tồn tại, `ir_attachment` của module thiếu (trừ các file đính kèm `knowledge.cover`), `ir_model_fields_selection`, `ir_model_fields`, `ir_model_constraint`, `ir_model_inherit`, `ir_model_relation`, `ir_model`, `ir_model_data` của module thiếu.
2. **Bảng & cột mở rộng không nằm trong danh sách giữ lại**: Drop bảng/view dư (kèm `CASCADE` để gỡ các FK `RESTRICT` chặn xóa bản ghi CE), drop cột thừa trên bảng CE (luôn kiểm tra `pg_class.relkind IN ('r', 'p')` để không `ALTER TABLE` lên SQL view như `hr_employee_public`).
3. **Cấu hình & Cache**:
   - Xóa các key `saas_client.*`, `biz_*`, `account_online_synchronization.*`, `stock_barcode.*`, `iap_extract*`, `mail_mobile.*` trong `ir_config_parameter` và OAuth provider `saas_client`.
   - Xóa asset cache `/web/assets/%` trong `ir_attachment`.
4. **Sửa `ir_act_window` bị module cũ ghi đè**:
   - `sale.action_orders` (`2307`), `sale.action_quotations` (`2400`), `sale.action_quotations_with_onboarding` (`2400`) → lọc `['|', ('order_type', '=', 'odoo'), ('order_type', '=', False)]`.
   - `mrp.mrp_bom_form_action`, `mrp.mrp_production_action`, `mrp.mrp_production_action_picking_deshboard`, `mrp.mrp_unbuild` → bỏ `taycat_type`.
5. **Làm sạch `ir_module_module`**: Xóa các dòng module không tồn tại trên đĩa và chạy `update_list()` để ngăn Odoo tự chuyển các module `auto_install=True` bị thiếu sang trạng thái `to install`.
6. **Tái tạo SQL View `_auto = False`**: Tự động gọi `model.init()` cho các SQL view CE bị PostgreSQL `CASCADE` drop khi dọn cột (`account_code_mapping`, `account_root`, `account_invoice_report`, `stock_lot_report`, `purchase_bill_line_match`, `purchase_report`, `sale_report`).

---

## 3. Quy tắc tách kênh Bán hàng / TikTok / Shopee & Cấu trúc Menu

- **Một bảng đơn hàng thống nhất (`sale.order`)**: Tất cả đơn hàng (Odoo thường, TikTok, Shopee) đều là bản ghi `sale.order` chuẩn để đảm bảo phiếu xuất kho (`stock.picking`), lệnh sản xuất (`mrp.production`), hóa đơn (`account.move`), và báo cáo kho/kế toán hoạt động đồng nhất.
- **Tách biệt hiển thị theo App**:
  - **Bán hàng (Sales)**: Chỉ hiển thị đơn có `order_type = 'odoo'` hoặc `order_type = False` (`2,400` đơn/báo giá; `2,307` đơn đã xác nhận).
  - **TikTok (`ngminhat_taycat_tiktok`)**: Hiển thị đơn `order_type = 'tiktok'` (`54` Orders, `440` Quotations; tổng `494`) với giao diện giống Bán hàng + tab **TikTok Shop**, cùng đầy đủ menu gốc:
    - `TikTok/Order Management`: `Orders`, `Quotations`, `Customers`
    - `TikTok/Product Management`: `Products`, `Product Variants`, `Product Categories`, `Product Brands`
    - `TikTok/Operations`
    - `TikTok/Logs`: `API Request`, `Queue Order`, `Webhook Event` (`group_tiktok_manager`)
    - `TikTok/Configuration`: `Shop`, `Service`, `Settings`, `Carriers`, `Payment Methods`, `Warehouses` (`group_tiktok_manager`)
  - **Shopee (`ngminhat_taycat_shopee`)**: Hiển thị đơn `order_type = 'shopee'` (`1` đơn) với giao diện giống Bán hàng + tab **Shopee**, cùng đầy đủ menu gốc:
    - `Shopee/Sales`: `Orders`, `Partners`
    - `Shopee/Products`: `Products`, `Products Shopee`, `Product variation`, `Shopee Categories`
    - `Shopee/Processes`: `Shopee operations`
    - `Shopee/Log Details`: `Queue Order`, `Webhook`, `Mismatch Details` (`group_shopee_manager`)
    - `Shopee/Configuration`: `Shop`, `App Management`, `Attributes`, `Locations`, `Log Shopee`, `Logistics`, `Settings` (`group_shopee_manager`)
- **Logo App**:
  - TikTok: `custom_addons/ngminhat_taycat_tiktok/static/description/icon.png` (từ `logo-tiktok.png`).
  - Shopee: `custom_addons/ngminhat_taycat_shopee/static/description/icon.png` (chuyển đổi từ `logo-shopee.jpg`).
- **Phân quyền TikTok & Shopee** (chọn riêng trong *Cài đặt → Người dùng → Quyền truy cập* dưới nhóm Bán hàng):
  - `ngminhat_taycat_tiktok`: `module_category_tiktok` với 2 cấp: **User: TikTok Orders & Products** (`ngminhat_taycat_tiktok.group_tiktok_user`) và **Administrator** (`ngminhat_taycat_tiktok.group_tiktok_manager`).
  - `ngminhat_taycat_shopee`: `module_category_shopee` với 2 cấp: **User: Shopee Orders & Products** (`ngminhat_taycat_shopee.group_shopee_user`) và **Administrator** (`ngminhat_taycat_shopee.group_shopee_manager`).
  - User thường (ví dụ `thaonguyen`, `banhang`) không được gán quyền sẽ không thấy App TikTok/Shopee và không đọc được các bảng `tiktok.*` / `shopee.*` / `ecommerce.*`. Tài khoản `admin` được gán sẵn quyền Quản trị cho cả TikTok và Shopee.

---

## 4. Quy tắc `ngminhat_taycat_studio` (Studio + Trang Home)

- **Phạm vi & Phân quyền**:
  - **Chỉ tài khoản có quyền Quản trị: Cài đặt (`base.group_system`)** mới thấy nút **Studio** trên Systray, mở được giao diện Studio (`ngminhat_taycat_studio.editor`), chỉnh được Trang Home, đọc/ghi `ngminhat.taycat.studio.history` và gọi được API `/ngminhat_taycat_studio/*`.
  - Tài khoản chỉ có quyền *Quản trị: Quyền truy cập* (`base.group_erp_manager`) hoặc user thường (`thaonguyen`, `banhang`) sẽ không thấy và không dùng được Studio.
  - Hỗ trợ System Admin chỉnh sửa trực quan **Form**, **List**, **Search** và **Trang Home** (không làm phần thiết kế Report PDF).
- **Tính năng chính**:
  - Tạo trường mới `x_studio_*` (`state = 'manual'`) hoặc chèn trường có sẵn.
  - Bật/tắt `readonly` (cho edit hoặc khóa), `required`, `invisible`, `column_invisible`, `optional` (`show`/`hide`), `widget`, `sum`, `force_save`, `groups`.
  - Cấu hình toàn List view: **Edit hàng loạt (`multi_edit`)**, **Sửa trực tiếp trên dòng (`editable`: `bottom`/`top`)**, `open_form_view`, `default_order`, `create`/`edit`/`delete`/`duplicate`.
  - Lưu mọi thay đổi dưới dạng inherited view (`key = 'ngminhat_taycat_studio.view_<id>'`, `priority = 999`) kèm lịch sử `ngminhat.taycat.studio.history` để **Hoàn tác (Undo)** và **Khôi phục gốc (Reset)**.
- **Quy tắc an toàn khi xóa trường / đóng Studio**:
  - `delete_custom_field`: Phải gỡ thẻ `<field>` / `<xpath>` trong tất cả ngôn ngữ (`res.lang`) trên view Studio/`__custom__` trước rồi mới gọi `fld.unlink()`, và validate trực tiếp bằng `get_view()` (tuyệt đối không ghi đè lại `studio_root` cũ).
  - `closeStudio`: Phải kích hoạt `env.bus.trigger("CLEAR-CACHES")` trước khi reload action để xóa cache `viewService` trên trình duyệt.
- **Trang Home**:
  - Bấm icon 9 chấm trên topbar (hoặc mới vào `/odoo`) sẽ mở lưới App; khi đang ở Trang Home, thanh menu app trên topbar tự ẩn.
  - Bật Studio tại Trang Home cho phép tạo App mới, đổi tên/icon/màu/thứ tự/ẩn-hiện App, và đổi nền Trang Home.

---

## 5. Quy tắc Trang Login (`ngminhat_taycat_studio`)

- **Thiết kế**: Giao diện kính mờ (glassmorphism) căn giữa, bỏ link `/web/database/manager` (`Manage Databases`), ô tài khoản dùng nhãn/icon/placeholder **`Email`** (`fa-envelope`, `Enter your email`, đồng bộ bản dịch tiếng Việt trong `i18n/vi.po`), giữ nút ẩn/hiện mật khẩu và hỗ trợ OAuth/Signup chuẩn Odoo.
- **Nạp JS (`web.assets_frontend_lazy`)**: Trang `/web/login` nạp `web.assets_frontend` dạng lazy qua `lazyloader.js` sau `window.load`. Mọi script trong `static/src/login/login.js` phải dùng event delegation trực tiếp trên `document` (không bọc trong `DOMContentLoaded`).
- **Màu chủ đạo**: Xanh lá thương hiệu Tây Cát **`#0c7c3f`** (hover `#096332`, link nhấn `#6ee7b7`).
- **Độ mờ & Autofill**:
  - Card dùng `background: rgba(255, 255, 255, 0.10)` và `backdrop-filter: blur(28px) saturate(140%)` để giảm tông xám và tăng độ mờ kính.
  - Sửa lỗi nền trắng khi trình duyệt tự điền bằng `:-webkit-autofill` / `:autofill` (`-webkit-text-fill-color: #ffffff`, `transition: background-color 999999s ...`).
- **Nơi đặt ảnh nền trang Login**:
  - Đặt file ảnh tại: `/home/ngminhat/odoo/custom_addons/ngminhat_taycat_studio/static/src/img/` (route `/ngminhat_taycat_studio/login_bg`).
  - Tên file hỗ trợ: `login_bg.jpg` (hoặc `login-bg.jpg`, `.jpeg`, `.png`, `.webp`).
  - Không cần restart Odoo hay update module khi đổi ảnh — chỉ cần tải lại `/web/login`.

---

## 6. Quy tắc `ngminhat_knowledge` & `ngminhat_taycat_ai`

- **Kiến thức (`ngminhat_knowledge`)**:
  - Tái sử dụng nguyên bảng dữ liệu Knowledge cũ (`knowledge_article`, `knowledge_cover`, `knowledge_article_member`, `knowledge_article_favorite`, `knowledge_article_stage`, `knowledge_article_template_category`) và ảnh đính kèm qua `/web/image/`.
  - Nếu cần trích xuất/nạp lại riêng dữ liệu Knowledge từ file dump cũ, dùng [`scripts/restore_knowledge_from_dump.py`](file:///home/ngminhat/odoo/scripts/restore_knowledge_from_dump.py); ngoài ra [`docker/entrypoint.sh`](file:///home/ngminhat/odoo/docker/entrypoint.sh) hỗ trợ tự nạp `/seed/knowledge_restore.sql.gz` nếu bảng `knowledge_article` chưa tồn tại.
- **Trợ lý AI (`ngminhat_taycat_ai`)**:
  - Hỗ trợ đa nhà cung cấp (`gemini`, `openai`, `anthropic`, `openai_compatible`) với thông số cấu hình lưu theo từng database trong `ir.config_parameter` (`ngminhat_taycat_ai.provider`, `ngminhat_taycat_ai.api_key`, `ngminhat_taycat_ai.model`, `ngminhat_taycat_ai.base_url`, `ngminhat_taycat_ai.fast_mode`, ...).
  - Model Gemini mặc định hiện tại là `gemini-3.5-flash-lite` (tránh dùng `gemini-2.5-flash` vì Google đã ngừng cấp cho user mới).
  - Giao diện gồm nút bong bóng chat nổi ở **góc dưới bên phải** (`.o_ai_bubble_launcher` + `.o_ai_floating_drawer`, tự ẩn khi mở màn hình workspace toàn phần `ngminhat_taycat_ai.workspace`) và phím tắt `Alt+A` / icon Systray.
  - **Bảo mật tra cứu**: Chỉ đọc (**read-only**) theo đúng phân quyền `self.env` của user đang đăng nhập, chặn toàn bộ `BLOCKED_MODELS` (`ir.config_parameter`, `ir.mail_server`, ...) và các trường khớp `SECRET_FIELD_PATTERNS` (`password`, `secret`, `token`, `api_key`, ...).
- **Lưu ý SCSS (`libsass`) & Sticky Table cho mọi custom module**:
  - Odoo 18 biên dịch SCSS bằng `libsass`, không dùng hàm CSS `min(...)`, `max(...)`, hay `clamp(...)` — phải tách thành `height` + `max-height` (hoặc `width` + `max-width`).
  - Khi làm bảng cuộn có cột cố định trên `.o_list_table`, Odoo đặt `--sticky-header-zindex: 1` trên `.o_list_renderer`. Phải ghi đè `--sticky-header-zindex: 20`, đặt `thead { position: sticky; top: 0; z-index: 20; }` và hạ `z-index` của `tbody .col_sticky` xuống thấp hơn (`2`, nền đặc) để không bị lỗi cuộn đè tiêu đề.

---

## 7. Quy tắc các Module Mở rộng Nghiệp vụ (Sản xuất, Đóng hàng, PLM, R&D, MCP, Backup, Dự báo)

### 7.1. `ngminhat_taycat_production_plan` (Kế hoạch Sản xuất theo Mẻ)
- **Phụ thuộc**: `sale_management`, `mrp`, `stock`, `mail` (`application=True`, có `post_init_hook`).
- **Models chính**: `ngminhat.taycat.production.plan`, `ngminhat.taycat.plan.order`, `ngminhat.taycat.plan.demand`, `ngminhat.taycat.plan.flavor` / `flavor.line`, `ngminhat.taycat.plan.base.group` / `base.line`, `ngminhat.taycat.plan.journal`, `ngminhat.taycat.plan.material`, `ngminhat.taycat.plan.batch`, `ngminhat.taycat.plan.codac.line`, `ngminhat.taycat.plan.tier.line`, `ngminhat.taycat.plan.worker.log`, `ngminhat.taycat.plan.stage` / `stage.line`, `ngminhat.taycat.plan.stock` / `stock.move`.
- **Phân quyền** (`module_category_taycat_production_plan`):
  - `group_plan_user` (*Nhân viên / Công nhân SX*, implied `mrp.group_mrp_user`, `sales_team.group_sale_salesman`).
  - `group_plan_manager` (*Quản lý Kế hoạch SX*, implied `group_plan_user`, `mrp.group_mrp_manager`).

### 7.2. `ngminhat_taycat_packing` (Đóng hàng Mobile/Tablet)
- **Phụ thuộc**: `sale_management`, `mail` (`application=True`).
- **Cơ chế dữ liệu**: Giao diện OWL (`ngminhat_taycat_packing.board`) đọc **trực tiếp từ `sale.order`** (cron cũ `ir_cron_sync_packing_orders` đã tắt `active=False`), quy đổi BOM Sá và quản lý đợt Shipper.
- **Models chính**: `ngminhat.taycat.pack.mix.lot`, `ngminhat.taycat.pack.pickup`, `ngminhat.taycat.pack.notification`, `ngminhat.taycat.pack.config`.
- **Phân quyền** (`module_category_packing`):
  - `group_packing_user` (*Nhân viên đóng hàng*) → `group_packing_manager` (*Quản lý đóng hàng*) → `group_packing_admin` (*Admin đóng hàng*).

### 7.3. `ngminhat_taycat_plm` (Quản lý Phiên bản BoM)
- **Phụ thuộc**: `mrp`, `mail` (`application=True`).
- **Models chính**: `ngminhat.taycat.plm.stage`, `ngminhat.taycat.plm.eco.type`, `ngminhat.taycat.plm.eco`, `ngminhat.taycat.plm.eco.change`, `ngminhat.taycat.plm.bom.history`.
- **Phân quyền** (`module_category_ngminhat_taycat_plm`):
  - `group_ngminhat_taycat_plm_user` (auto-implied cho `mrp.group_mrp_user`).
  - `group_ngminhat_taycat_plm_manager` (auto-implied cho `mrp.group_mrp_manager` và `base.group_system`).

### 7.4. `ngminhat_taycat_rnd` (Mẫu thử R&D)
- **Phụ thuộc**: `sale_management`, `mrp`, `mail`, `ngminhat_taycat_plm` (`application=True`).
- **Models chính**: `ngminhat.taycat.rnd.config`, `ngminhat.taycat.rnd.request`, `ngminhat.taycat.rnd.sample`, `ngminhat.taycat.rnd.formula.line`, `ngminhat.taycat.rnd.sample.diff`, `ngminhat.taycat.rnd.qa.eval`.
- **Quy tắc nghiệp vụ & Bảo mật cốt lõi**:
  - Phân quyền (`module_category_ngminhat_taycat_rnd`): `group_ngminhat_taycat_rnd_sale` (implied cho `sales_team.group_sale_salesman`), `group_ngminhat_taycat_rnd_qa`, `group_ngminhat_taycat_rnd_user`, `group_ngminhat_taycat_rnd_manager` (implied cho `mrp.group_mrp_manager`, `base.group_system`).
  - **Chặn tuyệt đối Sale đọc BoM riêng**: Global `ir.rule` (`rule_mrp_bom_hide_rnd_from_sale`, `rule_mrp_bom_line_hide_rnd_from_sale`) ẩn mọi `mrp.bom` / `mrp.bom.line` có `is_customer_rnd_bom = True` với user không thuộc QA/R&D/MRP.
  - Khi chốt mẫu, tạo BoM riêng cho khách hàng với **`sequence = 99`** (ưu tiên thấp hơn BoM chuẩn để lệnh SX thường không tự bốc nhầm).

### 7.5. `ngminhat_taycat_mcp` (MCP Server Tây Cát)
- **Phụ thuộc**: `base`, `web`, `ngminhat_taycat_ai` (`application=True`, có `post_init_hook`).
- **Models chính**: `ngminhat.taycat.mcp.token`, `ngminhat.taycat.mcp.token.wizard`, `ngminhat.taycat.mcp.tool`, `ngminhat.taycat.mcp.log`.
- **HTTP Routes**:
  - `GET /ngminhat_taycat_mcp/health` (`auth="none"`).
  - `POST/GET/OPTIONS /ngminhat_taycat_mcp/mcp` (`auth="public"`, xác thực bằng Bearer Token nội bộ, chạy theo quyền của user gắn với token).
- **Phân quyền**: `module_category_taycat_mcp` / `group_mcp_manager` (mặc định gán `base.user_root`, `base.user_admin`).

### 7.6. `ngminhat_taycat_backup` (Cloud Backup Google Drive & OneDrive)
- **Phụ thuộc**: `base`, `mail` (`application=False`).
- **Models chính**: `ngminhat.taycat.backup.config`, `ngminhat.taycat.backup.log`.
- **Cron & OAuth**:
  - Cron: `ir_cron_ngminhat_taycat_cloud_backup` (`model.cron_run_scheduled_backups()`).
  - OAuth callbacks (`auth="user"`): `/ngminhat_taycat_backup/oauth/google/callback`, `/ngminhat_taycat_backup/oauth/onedrive/callback`.
  - Dùng `web.base.url` và `database.secret` trong `ir.config_parameter` (tách biệt dev vs production).
- **Phân quyền**: **Chỉ `base.group_system`** có toàn quyền trên cấu hình và log backup.

### 7.7. `ngminhat_taycat_forecast` (Dự báo Bán hàng & Lễ/Tết)
- **Phụ thuộc**: `sale_management`, `ngminhat_taycat_tiktok` (`application=False`).
- **Vị trí menu**: Đặt dưới **Bán hàng → Báo cáo → Dự báo bán hàng** (`sale.menu_sale_report`, `sales_team.group_sale_manager`), gồm: *Ma trận & Dự báo T1–T12* (OWL `ngminhat_taycat_forecast.board`), *Phân tích Pivot / Biểu đồ*, *Dịp Lễ, Tết & Sự kiện*.
- **Models chính**: `ngminhat.taycat.forecast.event` (nạp sẵn 35 dịp Lễ/Tết 2025–2027, `noupdate="1"`), `ngminhat.taycat.forecast.report` (PostgreSQL SQL View live `_auto = False`).
- **Quy tắc dữ liệu & tính toán**:
  - Loại trừ `tiktok`, `shopee` (`COALESCE(order_type, 'odoo') = 'odoo'`), loại trừ đơn hủy (`state <> 'cancel'`), **bao gồm đơn báo giá (`draft`, `sent`)**.
  - Mốc thời gian theo **ngày tạo đơn (`create_date`, múi giờ `Asia/Ho_Chi_Minh`)**; quy đổi số lượng về ĐVT chuẩn của sản phẩm và doanh thu chưa thuế về tiền tệ công ty.
  - Hệ số Lễ/Tết được **quy đổi theo tỷ lệ số ngày trong tháng** (chọn dịp có `priority` cao nhất cho mỗi ngày để tránh nhân đôi dữ liệu); với phương pháp **YoY**, chỉ cộng phần chênh hệ số khi dịp âm lịch dịch tháng giữa 2 năm và giữ nguyên tháng `0` của cặp KH×SP mua không đều (không fallback sang TB năm).
  - Giao diện tái sử dụng component chuẩn Odoo 18 (`Layout`, `ControlPanel`, `o_searchview`, `Dropdown`/`DropdownItem`, `Pager`, `CheckBox`, `web.chartjs_lib`, `o_list_table`).
  - Route xuất Excel: `/ngminhat_taycat_forecast/export_xlsx` (2 sheet: `Du bao ban hang` & `Dip Le Tet & Dac biet`).

---

## 8. Cách chạy Script khi có Backup DB mới

Khi có bộ backup mới cùng định dạng (1 thư mục chứa 1 file `.dump` và 1 thư mục `filestore*`):

```bash
./odoo-venv/bin/python3 /home/ngminhat/odoo/scripts/migrate_ee_to_ce.py \
  --folder /duong/dan/thu_muc_backup \
  --db ten_db_moi \
  --force
```

Hoặc chỉ định rõ file dump và thư mục filestore:

```bash
./odoo-venv/bin/python3 /home/ngminhat/odoo/scripts/migrate_ee_to_ce.py \
  --dump /duong/dan/file.dump \
  --filestore /duong/dan/filestore_folder \
  --db ten_db_moi \
  --force
```

Script sẽ tự động:
1. Tạo mới (hoặc ghi đè khi có `--force`) database PostgreSQL và khôi phục `.dump`.
2. Copy thư mục filestore vào `~/.local/share/Odoo/filestore/<ten_db_moi>`.
3. Clean toàn bộ metadata EE/module thừa nhưng giữ nguyên dữ liệu nghiệp vụ, Studio tùy biến hợp lệ, và toàn bộ dữ liệu TikTok/Shopee/Knowledge.
4. Cài đặt mặc định 5 module nền tảng (`ngminhat_taycat_studio`, `ngminhat_taycat_tiktok`, `ngminhat_taycat_shopee`, `ngminhat_knowledge`, `ngminhat_taycat_ai`), tái tạo các SQL view còn thiếu, cập nhật danh sách module, và build sẵn asset bundles. Khi chạy bằng Docker (`docker/entrypoint.sh`), biến `AUTO_UPGRADE_MODULES` sẽ tự cài đặt/nâng cấp đủ **12 module** custom.
