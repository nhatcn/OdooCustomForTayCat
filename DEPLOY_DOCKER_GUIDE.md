# Hướng Dẫn Cập Nhật Code (Dev → Docker Hub → Server)

Tài liệu tóm tắt quy trình nhanh khi thay đổi code trên máy dev và cập nhật lên Cloud Server (`103.110.129.147` / `https://odoo.taycat.com.vn`) bằng Docker, **giữ nguyên toàn bộ database và filestore đang chạy**.

---

## 1. Trên máy DEV (`/home/ngminhat/odoo`)

Sau khi sửa code trong `custom_addons/` (hoặc `addons/`, `docker/`):

```bash
cd /home/ngminhat/odoo

# 1. Lưu & đẩy code lên GitHub (nên làm để quản lý phiên bản)
git status -s
git add -A
git commit -m "mo ta ngan gon thay doi"
git push origin main

# 2. Build lại Docker image mới và push lên Docker Hub
docker compose build odoo
docker push nhatcn24/ngminhat-taycat-odoo:18.0
```

> **Ghi chú:** Nếu cần kiểm tra thử trên máy dev trước khi push, chạy thêm `docker compose up -d odoo` rồi xem log `docker compose logs -f odoo`.

---

## 2. Trên máy SERVER (`root@103.110.129.147`, thư mục `~/taycat`)

Mỗi lần máy dev vừa `docker push` bản mới xong, trên server chỉ cần chạy đúng **2 lệnh**:

```bash
cd ~/taycat

# 1. Kéo image Odoo mới nhất từ Docker Hub
docker compose pull odoo

# 2. Thay container Odoo bằng image mới (KHÔNG đụng tới DB & filestore)
docker compose up -d odoo
```

Theo dõi tiến trình tự nâng cấp module (khoảng 10–30 giây):

```bash
docker compose logs -f odoo
```

Khi thấy dòng:
- `[entrypoint] Detected custom_addons update (...), upgrading modules...`
- `[entrypoint] Starting Odoo 18 CE...`

là hoàn tất (`Ctrl + C` để thoát xem log), sau đó tải lại trình duyệt (`Ctrl + Shift + R`) tại `https://odoo.taycat.com.vn`.

*(Khuyến nghị: trước những lần sửa code lớn, nên backup nhanh DB trên server trước khi chạy `up -d`:)*
```bash
docker exec taycat_odoo_db pg_dump -U odoo -Fc taycat_ce > /root/backup_taycat_$(date +%F_%H%M).dump
```

---

## 3. LƯU Ý ĐẶC BIỆT (TRÁNH MẤT DỮ LIỆU / LỖI HỆ THỐNG)

1. **TUYỆT ĐỐI KHÔNG chạy `docker compose down -v` trên server**
   - Cờ `-v` sẽ **xóa sạch volume `taycat_pgdata` (PostgreSQL) và `taycat_filestore` (file/ảnh đính kèm)**.
   - Chỉ dùng `docker compose pull odoo && docker compose up -d odoo` (hoặc `docker compose restart odoo`).

2. **KHÔNG chạy `--build` trên server**
   - Server chỉ chạy image từ Docker Hub, không chứa source code/`Dockerfile`, nên không thêm `--build`.

3. **DB sẽ KHÔNG BAO GIỜ bị ghi đè khi cập nhật code**
   - `docker/entrypoint.sh` kiểm tra: nếu database `taycat_ce` và thư mục filestore đã tồn tại trong volume thì **bỏ qua hoàn toàn bước restore `/seed`**, chỉ tự chạy `-u` nâng cấp code các module `ngminhat_taycat_*` trên chính dữ liệu đang chạy.
   - Đảm bảo thư mục `~/taycat/docker/seed/` trên server luôn **trống** sau lần cài đầu tiên.

4. **Nếu thêm một module custom hoàn toàn mới (`custom_addons/<ten_module_moi>`)**
   - Cần bổ sung tên module vào biến `AUTO_UPGRADE_MODULES` trong `docker-compose.yml` (cả ở dev lẫn server) nếu muốn tự nâng cấp mỗi lần build, và bấm **Cập nhật danh sách ứng dụng → Cài đặt** lần đầu trong Odoo.

5. **Không sửa `report.url` khi xuất PDF**
   - Trong *Cài đặt → Kỹ thuật → Thông số hệ thống*:
     - `web.base.url` = `https://odoo.taycat.com.vn` (nên thêm `web.base.url.freeze` = `True` để không bị đổi nhầm nếu truy cập bằng IP).
     - `report.url` luôn giữ nguyên **`http://127.0.0.1:8069`** (entrypoint tự động giữ giá trị này) để `wkhtmltopdf` in báo giá/phiếu giao hàng nhanh và không lỗi.

6. **Kiểm tra nhanh khi có sự cố trên server**
   ```bash
   cd ~/taycat
   docker compose ps                  # Kiểm tra db & odoo đều Up
   docker compose logs --tail=80 odoo # Xem lỗi Odoo nếu có
   systemctl status nginx             # Kiểm tra proxy HTTPS port 80/443
   ```
