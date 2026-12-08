# Hướng Dẫn Cài Đặt & Chạy Đầy Đủ Dữ Liệu Tây Cát Trên Máy Mới

Tài liệu này hướng dẫn chi tiết cách clone repository **Odoo 18 CE — Tây Cát** về một máy mới và khởi chạy bằng Docker với **đầy đủ dữ liệu nghiệp vụ, đơn hàng, sản phẩm, TikTok, Shopee, Kiến thức và filestore Tây Cát**.

---

## Tổng quan cơ chế nạp dữ liệu (`docker/seed/`)

- Mã nguồn dự án (`addons/`, `custom_addons/`, `docker/`, `scripts/`) nằm trên Git.
- Toàn bộ dữ liệu database và ảnh/tệp đính kèm (`docker/seed/`) được khai báo trong `.gitignore` nên **không đẩy lên GitHub**.
- Khi khởi chạy container `taycat_odoo_app` lần đầu tiên (khi volume database `taycat_pgdata` và `taycat_filestore` còn trống), [`docker/entrypoint.sh`](docker/entrypoint.sh) sẽ tự động:
  1. Tạo database `taycat_ce`.
  2. Khôi phục dữ liệu từ `/seed/taycat_ce.sql.gz` (hoặc `/seed/taycat_ce.dump`).
  3. Chép toàn bộ thư mục `/seed/filestore` vào `/var/lib/odoo/filestore/taycat_ce`.
  4. Kiểm tra và tự động cài/nâng cấp (`-i` / `-u`) các module trong `AUTO_UPGRADE_MODULES`:
     `ngminhat_taycat_studio,ngminhat_taycat_tiktok,ngminhat_taycat_shopee,ngminhat_knowledge,ngminhat_taycat_ai`.
  5. Xóa cache assets cũ và khởi động Odoo tại cổng `8070` (`http://localhost:8070`).

---

## Bước 1: Xuất gói dữ liệu mới nhất từ máy cũ

Trên máy đang chạy ổn định, chạy script [`scripts/export_docker_seed.sh`](scripts/export_docker_seed.sh) để xuất bản snapshot mới nhất của database `taycat_ce` và thư mục `filestore`:

```bash
cd /home/ngminhat/odoo

# Xuất vào thư mục docker/seed/ (tự động lấy từ Docker taycat_odoo_db & taycat_odoo_app)
bash scripts/export_docker_seed.sh
```

Nếu muốn nén thành 1 file `.tar.gz` để dễ chép qua USB, SCP, Rsync hoặc Drive sang máy mới, thêm cờ `--pack`:

```bash
bash scripts/export_docker_seed.sh --pack
# Tạo ra file: taycat_seed_YYYY-MM-DD.tar.gz (đã được .gitignore bỏ qua)
```

> **Ghi chú:** Nếu máy cũ đang chạy PostgreSQL trực tiếp trên host (không dùng Docker), dùng cờ `--local`:
> `bash scripts/export_docker_seed.sh --local --pack`

---

## Bước 2: Chuẩn bị môi trường trên máy mới

Máy mới cần cài sẵn **Git**, **Docker Engine** và **Docker Compose v2**.

- **Trên Ubuntu / Debian / WSL2:** có thể dùng script cài nhanh có sẵn trong repo:
  ```bash
  bash scripts/install_docker_ubuntu.sh
  ```
- **Trên Windows / macOS:** cài **Docker Desktop** (Windows nhớ bật tích hợp WSL2) và đảm bảo lệnh `docker compose version` hoạt động.

---

## Bước 3: Clone repo & chép dữ liệu `docker/seed/` sang máy mới

```bash
git clone <URL_REPO_GITHUB>
cd odoo
```

Sau đó chép dữ liệu từ máy cũ vào thư mục `docker/seed/` **trước khi chạy `docker compose up` lần đầu**:

- **Nếu dùng file nén `.tar.gz` từ `--pack`:**
  ```bash
  tar -xzf /duong/dan/taycat_seed_YYYY-MM-DD.tar.gz -C .
  ```
- **Hoặc chép trực tiếp thư mục `docker/seed/` qua `scp` / `rsync`:**
  ```bash
  rsync -avP <user>@<ip_may_cu>:/home/ngminhat/odoo/docker/seed/ ./docker/seed/
  ```

Kiểm tra nhanh cấu trúc thư mục `docker/seed/` trước khi khởi chạy:

```text
docker/seed/
├── taycat_ce.sql.gz    # File dump PostgreSQL của DB taycat_ce
└── filestore/          # Thư mục chứa toàn bộ ảnh & tệp đính kèm (00..ff)
```

---

## Bước 4: Build image và khởi chạy hệ thống

Chạy Odoo cùng PostgreSQL ở local (không bật `cloudflared`):

```bash
docker compose up -d --build db odoo
```

*(Nếu cần tạo link public tạm `https://*.trycloudflare.com` để test webhook Shopee/TikTok từ bên ngoài, chạy `docker compose up -d --build` rồi xem link bằng `docker compose logs -f cloudflared`.)*

Theo dõi quá trình nạp dữ liệu và nâng cấp module ở lần khởi động đầu tiên (mất khoảng 1–3 phút tùy cấu hình máy):

```bash
docker compose logs -f odoo
```

Khi thấy các dòng log sau là hoàn tất (`Ctrl + C` để thoát xem log):
- `[entrypoint] Restoring /seed/taycat_ce.sql.gz into 'taycat_ce'...`
- `[entrypoint] Copying /seed/filestore to /var/lib/odoo/filestore/taycat_ce...`
- `[entrypoint] Starting Odoo 18 CE...`

---

## Bước 5: Truy cập & kiểm tra cấu hình môi trường

Mở trình duyệt và truy cập:

- **URL mặc định:** `http://localhost:8070`
- **Database:** `taycat_ce` (đã cấu hình sẵn `dbfilter = ^taycat_ce$` trong [`docker/odoo.conf`](docker/odoo.conf))

Sau khi đăng nhập bằng tài khoản quản trị, kiểm tra nhanh trong **Cài đặt → Kỹ thuật → Thông số hệ thống** (`ir.config_parameter`):
- `web.base.url`: đảm bảo là `http://localhost:8070` khi chạy dev local (nếu bản seed xuất từ server production `https://odoo.taycat.com.vn`, nên đổi lại thành `http://localhost:8070` để tránh chuyển hướng OAuth/link nhầm sang server thật).
- `report.url`: luôn giữ `http://127.0.0.1:8069` (entrypoint tự giữ cố định để `wkhtmltopdf` xuất PDF nhanh).
- `ngminhat_taycat_ai.*`: các khóa API Trợ lý AI lưu độc lập theo từng database — kiểm tra lại nếu bạn test AI ở máy mới.

---

## Các lệnh thường dùng & xử lý sự cố

- **Tắt / bật lại container hằng ngày (giữ nguyên dữ liệu trong Docker volume):**
  ```bash
  docker compose stop
  docker compose start
  ```
- **Cập nhật code mới sau khi `git pull`:**
  ```bash
  git pull
  docker compose up -d --build odoo
  ```
  `entrypoint.sh` sẽ tự phát hiện thay đổi trong `custom_addons/` và chạy `-u` các module custom mà không đụng tới dữ liệu.
- **Đổi cổng truy cập nếu cổng `8070` trên máy mới đang bận:**
  ```bash
  ODOO_HOST_PORT=8071 docker compose up -d odoo
  ```
- **Reset sạch dữ liệu Docker trên máy mới để nạp lại từ đầu từ `docker/seed/`:**
  > **Cảnh báo:** Chỉ chạy trên máy dev/cá nhân, **tuyệt đối không chạy trên server production** vì `-v` sẽ xóa toàn bộ database và filestore đang chạy trong volume.
  ```bash
  docker compose down -v
  docker compose up -d --build db odoo
  ```
- **Kiểm tra nhanh trạng thái container:**
  ```bash
  docker compose ps
  docker compose logs --tail=100 odoo
  ```
