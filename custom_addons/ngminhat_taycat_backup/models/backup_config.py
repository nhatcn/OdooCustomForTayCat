# -*- coding: utf-8 -*-
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import logging
import os
import subprocess
import tarfile
import tempfile
import time
import urllib.parse
import zipfile

import requests

import odoo
from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import config as odoo_config

_logger = logging.getLogger(__name__)

# 10 MiB = exact multiple of both 256 KiB (Google Drive) and 320 KiB (Microsoft OneDrive)
UPLOAD_CHUNK_SIZE = 10 * 1024 * 1024
OAUTH_TIMEOUT = 30
UPLOAD_TIMEOUT = 120


def _format_size(num_bytes):
    size = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return "0 B"


class TaycatCloudBackupConfig(models.Model):
    _name = "ngminhat.taycat.backup.config"
    _inherit = ["mail.thread"]
    _description = "Cấu hình Sao lưu Đám mây (Google Drive / OneDrive)"
    _order = "id desc"

    name = fields.Char("Tên cấu hình", required=True, default="Sao lưu Cloud hằng ngày", tracking=True)
    active = fields.Boolean("Đang hoạt động", default=True)
    provider = fields.Selection(
        [
            ("google_drive", "Google Drive"),
            ("onedrive", "Microsoft OneDrive"),
        ],
        string="Nền tảng lưu trữ",
        required=True,
        default="google_drive",
        tracking=True,
    )
    backup_format = fields.Selection(
        [
            ("odoo_zip", "Odoo Standard (.zip: SQL + Filestore)"),
            ("pg_dump_tar", "PG Custom Dump (.dump + filestore.tar.gz)"),
        ],
        string="Định dạng sao lưu",
        required=True,
        default="odoo_zip",
    )
    include_filestore = fields.Boolean("Bao gồm Filestore (ảnh/tệp đính kèm)", default=True)
    db_name = fields.Char("Database", compute="_compute_db_info", readonly=True)

    # Auto schedule & retention
    auto_backup = fields.Boolean("Tự động sao lưu định kỳ", default=True, tracking=True)
    interval_days = fields.Integer("Chu kỳ (ngày)", default=1, help="Số ngày giữa các lần tự động sao lưu.")
    keep_count = fields.Integer(
        "Số bản gần nhất giữ lại",
        default=3,
        help="Sau khi upload thành công bản mới, các bản cũ vượt quá số lượng này sẽ tự động xóa trên Cloud. Đặt 0 để giữ tất cả.",
    )

    # Connection state
    state = fields.Selection(
        [
            ("draft", "Chưa kết nối"),
            ("connected", "Đã kết nối"),
            ("error", "Lỗi kết nối"),
        ],
        string="Trạng thái kết nối",
        default="draft",
        readonly=True,
        tracking=True,
    )
    account_label = fields.Char("Tài khoản đã kết nối", readonly=True)
    last_error = fields.Text("Lỗi gần nhất", readonly=True)
    last_backup_date = fields.Datetime("Sao lưu thành công gần nhất", readonly=True)

    # Google Drive credentials & target
    google_client_id = fields.Char("Google Client ID")
    google_client_secret = fields.Char("Google Client Secret")
    google_folder_id = fields.Char(
        "Google Drive Folder ID",
        help="ID thư mục trên Google Drive (ví dụ phần cuối URL drive.google.com/drive/folders/<ID>). Để trống để lưu tại My Drive gốc.",
    )
    google_redirect_uri = fields.Char("Google Redirect URI", compute="_compute_redirect_uris")

    # OneDrive credentials & target
    onedrive_client_id = fields.Char("OneDrive Application (Client) ID")
    onedrive_client_secret = fields.Char("OneDrive Client Secret")
    onedrive_tenant_id = fields.Char(
        "OneDrive Tenant ID",
        default="common",
        help="Để 'common' cho tài khoản Microsoft cá nhân hoặc đa tổ chức; hoặc nhập Directory (tenant) ID riêng.",
    )
    onedrive_folder_path = fields.Char(
        "Thư mục trên OneDrive",
        default="/TayCat_Backups",
        help="Đường dẫn thư mục trong OneDrive (tự động tạo nếu chưa có), ví dụ: /TayCat_Backups",
    )
    onedrive_redirect_uri = fields.Char("OneDrive Redirect URI", compute="_compute_redirect_uris")

    # OAuth tokens (stored server-side, restricted to base.group_system)
    access_token = fields.Char("Access Token", copy=False)
    refresh_token = fields.Char("Refresh Token", copy=False)
    token_expiry = fields.Datetime("Token Expiry", copy=False)

    log_ids = fields.One2many("ngminhat.taycat.backup.log", "config_id", string="Lịch sử sao lưu")
    log_count = fields.Integer("Số lượt sao lưu", compute="_compute_log_count")

    def _compute_db_info(self):
        dbname = self.env.cr.dbname
        for rec in self:
            rec.db_name = dbname

    def _get_base_url(self):
        base_url = (self.env["ir.config_parameter"].sudo().get_param("web.base.url") or "").strip().rstrip("/")
        if not base_url:
            base_url = "http://localhost:8070"
        return base_url

    def _compute_redirect_uris(self):
        base_url = self._get_base_url()
        for rec in self:
            rec.google_redirect_uri = f"{base_url}/ngminhat_taycat_backup/oauth/google/callback"
            rec.onedrive_redirect_uri = f"{base_url}/ngminhat_taycat_backup/oauth/onedrive/callback"

    def _compute_log_count(self):
        for rec in self:
            rec.log_count = len(rec.log_ids)

    @api.model
    def _sign_oauth_state(self, config_id, provider):
        secret = self.env["ir.config_parameter"].sudo().get_param("database.secret") or "taycat-backup-secret"
        ts = str(int(time.time()))
        raw = f"{config_id}:{provider}:{ts}"
        sig = hmac.new(secret.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{raw}:{sig}"

    @api.model
    def _verify_oauth_state(self, state_str, expected_provider, max_age=900):
        parts = (state_str or "").split(":")
        if len(parts) != 4:
            return False
        cfg_id_str, provider, ts_str, sig = parts
        if provider != expected_provider or not cfg_id_str.isdigit() or not ts_str.isdigit():
            return False
        if abs(int(time.time()) - int(ts_str)) > max_age:
            return False
        secret = self.env["ir.config_parameter"].sudo().get_param("database.secret") or "taycat-backup-secret"
        raw = f"{cfg_id_str}:{provider}:{ts_str}"
        expected_sig = hmac.new(secret.encode("utf-8"), raw.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return False
        cfg = self.sudo().browse(int(cfg_id_str)).exists()
        return cfg if cfg and cfg.provider == expected_provider else False

    def action_connect_oauth(self):
        self.ensure_one()
        state_token = self._sign_oauth_state(self.id, self.provider)
        if self.provider == "google_drive":
            if not (self.google_client_id or "").strip() or not (self.google_client_secret or "").strip():
                raise UserError(_("Vui lòng nhập đầy đủ Google Client ID và Google Client Secret rồi lưu trước khi kết nối."))
            params = {
                "client_id": self.google_client_id.strip(),
                "redirect_uri": self.google_redirect_uri,
                "response_type": "code",
                "scope": "https://www.googleapis.com/auth/drive https://www.googleapis.com/auth/userinfo.email",
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "true",
                "state": state_token,
            }
            url = f"https://accounts.google.com/o/oauth2/v2/auth?{urllib.parse.urlencode(params)}"
        else:
            if not (self.onedrive_client_id or "").strip() or not (self.onedrive_client_secret or "").strip():
                raise UserError(_("Vui lòng nhập đầy đủ OneDrive Client ID và Client Secret rồi lưu trước khi kết nối."))
            tenant = (self.onedrive_tenant_id or "common").strip()
            params = {
                "client_id": self.onedrive_client_id.strip(),
                "redirect_uri": self.onedrive_redirect_uri,
                "response_type": "code",
                "response_mode": "query",
                "scope": "offline_access Files.ReadWrite User.Read",
                "prompt": "consent",
                "state": state_token,
            }
            url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{urllib.parse.urlencode(params)}"

        return {"type": "ir.actions.act_url", "url": url, "target": "self"}

    def action_disconnect_oauth(self):
        self.write(
            {
                "access_token": False,
                "refresh_token": False,
                "token_expiry": False,
                "account_label": False,
                "state": "draft",
            }
        )
        return True

    def _exchange_oauth_code(self, code):
        self.ensure_one()
        if self.provider == "google_drive":
            resp = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": (self.google_client_id or "").strip(),
                    "client_secret": (self.google_client_secret or "").strip(),
                    "redirect_uri": self.google_redirect_uri,
                    "grant_type": "authorization_code",
                },
                timeout=OAUTH_TIMEOUT,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400 or "access_token" not in data:
                err = data.get("error_description") or data.get("error") or resp.text[:300]
                self.write({"state": "error", "last_error": err})
                raise UserError(_("Kết nối Google Drive thất bại: %s", err))

            access_token = data["access_token"]
            refresh_token = data.get("refresh_token") or self.refresh_token
            expires_in = int(data.get("expires_in") or 3600)
            email = self._fetch_google_account_email(access_token)
            self.write(
                {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "token_expiry": fields.Datetime.now() + timedelta(seconds=max(60, expires_in - 60)),
                    "account_label": email or "Google Drive Account",
                    "state": "connected",
                    "last_error": False,
                }
            )
        else:
            tenant = (self.onedrive_tenant_id or "common").strip()
            resp = requests.post(
                f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                data={
                    "code": code,
                    "client_id": (self.onedrive_client_id or "").strip(),
                    "client_secret": (self.onedrive_client_secret or "").strip(),
                    "redirect_uri": self.onedrive_redirect_uri,
                    "grant_type": "authorization_code",
                    "scope": "offline_access Files.ReadWrite User.Read",
                },
                timeout=OAUTH_TIMEOUT,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400 or "access_token" not in data:
                err = data.get("error_description") or data.get("error") or resp.text[:300]
                self.write({"state": "error", "last_error": err})
                raise UserError(_("Kết nối OneDrive thất bại: %s", err))

            access_token = data["access_token"]
            refresh_token = data.get("refresh_token") or self.refresh_token
            expires_in = int(data.get("expires_in") or 3600)
            account = self._fetch_onedrive_account_label(access_token)
            self.write(
                {
                    "access_token": access_token,
                    "refresh_token": refresh_token,
                    "token_expiry": fields.Datetime.now() + timedelta(seconds=max(60, expires_in - 60)),
                    "account_label": account or "OneDrive Account",
                    "state": "connected",
                    "last_error": False,
                }
            )
        return True

    def _fetch_google_account_email(self, token):
        try:
            r = requests.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
            if r.ok:
                return (r.json() or {}).get("email") or ""
        except Exception:
            pass
        return ""

    def _fetch_onedrive_account_label(self, token):
        try:
            r = requests.get(
                "https://graph.microsoft.com/v1.0/me",
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
            if r.ok:
                info = r.json() or {}
                return info.get("userPrincipalName") or info.get("mail") or info.get("displayName") or ""
        except Exception:
            pass
        return ""

    def _ensure_valid_access_token(self):
        self.ensure_one()
        now = fields.Datetime.now()
        if self.access_token and self.token_expiry and self.token_expiry > now:
            return self.access_token
        if not self.refresh_token:
            raise UserError(_("Chưa có Refresh Token. Vui lòng bấm kết nối lại %s.", self.provider))

        if self.provider == "google_drive":
            resp = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": (self.google_client_id or "").strip(),
                    "client_secret": (self.google_client_secret or "").strip(),
                    "refresh_token": self.refresh_token,
                    "grant_type": "refresh_token",
                },
                timeout=OAUTH_TIMEOUT,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400 or "access_token" not in data:
                err = data.get("error_description") or data.get("error") or resp.text[:300]
                self.write({"state": "error", "last_error": err})
                raise UserError(_("Không làm mới được token Google Drive: %s", err))
        else:
            tenant = (self.onedrive_tenant_id or "common").strip()
            resp = requests.post(
                f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                data={
                    "client_id": (self.onedrive_client_id or "").strip(),
                    "client_secret": (self.onedrive_client_secret or "").strip(),
                    "refresh_token": self.refresh_token,
                    "grant_type": "refresh_token",
                    "scope": "offline_access Files.ReadWrite User.Read",
                },
                timeout=OAUTH_TIMEOUT,
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400 or "access_token" not in data:
                err = data.get("error_description") or data.get("error") or resp.text[:300]
                self.write({"state": "error", "last_error": err})
                raise UserError(_("Không làm mới được token OneDrive: %s", err))

        new_token = data["access_token"]
        expires_in = int(data.get("expires_in") or 3600)
        vals = {
            "access_token": new_token,
            "token_expiry": fields.Datetime.now() + timedelta(seconds=max(60, expires_in - 60)),
            "state": "connected",
            "last_error": False,
        }
        if data.get("refresh_token"):
            vals["refresh_token"] = data["refresh_token"]
        self.write(vals)
        return new_token

    def action_test_connection(self):
        self.ensure_one()
        token = self._ensure_valid_access_token()
        if self.provider == "google_drive":
            folder_id = (self.google_folder_id or "").strip()
            if folder_id:
                r = requests.get(
                    f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(folder_id)}",
                    params={"fields": "id,name,mimeType", "supportsAllDrives": "true"},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=OAUTH_TIMEOUT,
                )
                if not r.ok:
                    raise UserError(_("Không truy cập được Google Drive Folder ID '%s': %s", folder_id, r.text[:300]))
                folder_name = (r.json() or {}).get("name") or folder_id
                msg = _("Kết nối Google Drive thành công! Thư mục đích: %s", folder_name)
            else:
                r = requests.get(
                    "https://www.googleapis.com/drive/v3/about",
                    params={"fields": "user(emailAddress,displayName)"},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=OAUTH_TIMEOUT,
                )
                if not r.ok:
                    raise UserError(_("Kiểm tra Google Drive thất bại: %s", r.text[:300]))
                user_info = (r.json() or {}).get("user") or {}
                msg = _("Kết nối Google Drive thành công (%s).", user_info.get("emailAddress") or self.account_label)
        else:
            r = requests.get(
                "https://graph.microsoft.com/v1.0/me/drive",
                headers={"Authorization": f"Bearer {token}"},
                timeout=OAUTH_TIMEOUT,
            )
            if not r.ok:
                raise UserError(_("Kiểm tra OneDrive thất bại: %s", r.text[:300]))
            drive_info = r.json() or {}
            msg = _("Kết nối OneDrive thành công (Loại: %s).", drive_info.get("driveType") or "OneDrive")

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Kiểm tra kết nối"), "message": msg, "type": "success", "sticky": False},
        }

    def _get_pg_env_and_args(self):
        host = odoo_config.get("db_host") or os.environ.get("HOST") or "db"
        port = str(odoo_config.get("db_port") or os.environ.get("PORT") or "5432")
        user = odoo_config.get("db_user") or os.environ.get("USER") or "odoo"
        password = odoo_config.get("db_password") or os.environ.get("PASSWORD") or ""
        env = os.environ.copy()
        if password:
            env["PGPASSWORD"] = str(password)
        conn_args = ["-h", str(host), "-p", port, "-U", str(user)]
        return env, conn_args

    def _build_odoo_manifest(self, db_name):
        pg_env, conn_args = self._get_pg_env_and_args()
        pg_ver = ""
        try:
            out = subprocess.check_output(
                ["psql", *conn_args, "-d", db_name, "-tAc", "SHOW server_version;"],
                env=pg_env,
                text=True,
                timeout=15,
            )
            pg_ver = (out or "").strip()
        except Exception:
            pass
        modules = dict(
            self.env["ir.module.module"]
            .sudo()
            .search([("state", "=", "installed")])
            .mapped(lambda m: (m.name, m.latest_version or ""))
        )
        return {
            "odoo_dump": "1",
            "db_name": db_name,
            "version": odoo.release.version,
            "version_info": odoo.release.version_info,
            "major_version": odoo.release.major_version,
            "pg_version": pg_ver,
            "timestamp": fields.Datetime.to_string(fields.Datetime.now()),
            "modules": modules,
        }

    def _build_backup_files(self, tmpdir):
        """Build backup archive(s) inside tmpdir and return list of (file_path, mime_type)."""
        self.ensure_one()
        db_name = self.env.cr.dbname
        tag = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
        pg_env, conn_args = self._get_pg_env_and_args()
        filestore_dir = odoo_config.filestore(db_name)

        if self.backup_format == "odoo_zip":
            dump_sql = os.path.join(tmpdir, "dump.sql")
            cmd = ["pg_dump", *conn_args, "--no-owner", "-Fp", "-f", dump_sql, db_name]
            proc = subprocess.run(cmd, env=pg_env, capture_output=True, text=True)
            if proc.returncode != 0:
                raise UserError(_("pg_dump lỗi: %s", (proc.stderr or proc.stdout or "").strip()[:500]))

            manifest_path = os.path.join(tmpdir, "manifest.json")
            with open(manifest_path, "w", encoding="utf-8") as mf:
                json.dump(self._build_odoo_manifest(db_name), mf, indent=2)

            zip_path = os.path.join(tmpdir, f"{db_name}_{tag}.zip")
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
                zf.write(dump_sql, arcname="dump.sql")
                zf.write(manifest_path, arcname="manifest.json")
                if self.include_filestore and os.path.isdir(filestore_dir):
                    for root, _dirs, files in os.walk(filestore_dir):
                        for fname in files:
                            full = os.path.join(root, fname)
                            rel = os.path.relpath(full, filestore_dir)
                            zf.write(full, arcname=os.path.join("filestore", rel))
            return [(zip_path, "application/zip")]

        # pg_dump_tar: .dump (-Fc) + optional _filestore.tar.gz
        outputs = []
        dump_file = os.path.join(tmpdir, f"{db_name}_{tag}.dump")
        cmd = ["pg_dump", *conn_args, "--no-owner", "-Fc", "-f", dump_file, db_name]
        proc = subprocess.run(cmd, env=pg_env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise UserError(_("pg_dump lỗi: %s", (proc.stderr or proc.stdout or "").strip()[:500]))
        outputs.append((dump_file, "application/octet-stream"))

        if self.include_filestore and os.path.isdir(filestore_dir):
            fs_tar = os.path.join(tmpdir, f"{db_name}_{tag}_filestore.tar.gz")
            with tarfile.open(fs_tar, "w:gz") as tf:
                tf.add(filestore_dir, arcname="filestore")
            outputs.append((fs_tar, "application/gzip"))
        return outputs

    def _upload_to_google_drive(self, token, file_path, mime_type):
        self.ensure_one()
        filename = os.path.basename(file_path)
        total_size = os.path.getsize(file_path)
        meta = {"name": filename}
        folder_id = (self.google_folder_id or "").strip()
        if folder_id:
            meta["parents"] = [folder_id]

        init_resp = requests.post(
            "https://www.googleapis.com/upload/drive/v3/files",
            params={"uploadType": "resumable", "supportsAllDrives": "true", "fields": "id,name,webViewLink,size"},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Type": mime_type,
                "X-Upload-Content-Length": str(total_size),
            },
            data=json.dumps(meta),
            timeout=OAUTH_TIMEOUT,
        )
        if init_resp.status_code not in (200, 201) or not init_resp.headers.get("Location"):
            raise UserError(_("Khởi tạo upload Google Drive lỗi: %s", init_resp.text[:400]))

        upload_url = init_resp.headers["Location"]
        if total_size == 0:
            fin = requests.put(upload_url, headers={"Content-Length": "0"}, timeout=UPLOAD_TIMEOUT)
            if fin.status_code not in (200, 201):
                raise UserError(_("Upload Google Drive lỗi: %s", fin.text[:400]))
            return fin.json()

        offset = 0
        result = {}
        with open(file_path, "rb") as fh:
            while offset < total_size:
                chunk = fh.read(UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                end = offset + len(chunk) - 1
                resp = requests.put(
                    upload_url,
                    headers={
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {offset}-{end}/{total_size}",
                    },
                    data=chunk,
                    timeout=UPLOAD_TIMEOUT,
                )
                if resp.status_code in (200, 201):
                    result = resp.json() if resp.content else {}
                    break
                if resp.status_code != 308:
                    raise UserError(_("Upload Google Drive lỗi (%s): %s", resp.status_code, resp.text[:400]))
                offset += len(chunk)
        return result

    def _upload_to_onedrive(self, token, file_path):
        self.ensure_one()
        filename = os.path.basename(file_path)
        total_size = os.path.getsize(file_path)
        folder = (self.onedrive_folder_path or "").strip().strip("/")
        remote_rel = f"{folder}/{filename}" if folder else filename
        encoded_rel = urllib.parse.quote(remote_rel, safe="/")

        sess_resp = requests.post(
            f"https://graph.microsoft.com/v1.0/me/drive/root:/{encoded_rel}:/createUploadSession",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"item": {"@microsoft.graph.conflictBehavior": "replace", "name": filename}},
            timeout=OAUTH_TIMEOUT,
        )
        if not sess_resp.ok or "uploadUrl" not in (sess_resp.json() or {}):
            raise UserError(_("Khởi tạo upload OneDrive lỗi: %s", sess_resp.text[:400]))

        upload_url = sess_resp.json()["uploadUrl"]
        offset = 0
        result = {}
        with open(file_path, "rb") as fh:
            while offset < total_size:
                chunk = fh.read(UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                end = offset + len(chunk) - 1
                resp = requests.put(
                    upload_url,
                    headers={
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {offset}-{end}/{total_size}",
                    },
                    data=chunk,
                    timeout=UPLOAD_TIMEOUT,
                )
                if resp.status_code in (200, 201):
                    result = resp.json() if resp.content else {}
                    break
                if resp.status_code not in (202,):
                    raise UserError(_("Upload OneDrive lỗi (%s): %s", resp.status_code, resp.text[:400]))
                offset += len(chunk)
        return result

    def _cleanup_old_remote_backups(self, token):
        self.ensure_one()
        keep = int(self.keep_count or 0)
        if keep <= 0:
            return
        # Group by backup_batch_tag so .dump + _filestore.tar.gz belonging to 1 run count as 1 backup
        logs = self.env["ngminhat.taycat.backup.log"].sudo().search(
            [
                ("config_id", "=", self.id),
                ("state", "=", "success"),
                ("remote_deleted", "=", False),
                ("remote_file_id", "!=", False),
            ],
            order="id desc",
        )
        batches = []
        seen = set()
        for log in logs:
            key = log.batch_key or f"log-{log.id}"
            if key not in seen:
                seen.add(key)
                batches.append(key)

        stale_keys = set(batches[keep:])
        if not stale_keys:
            return

        for log in logs:
            key = log.batch_key or f"log-{log.id}"
            if key not in stale_keys:
                continue
            try:
                if self.provider == "google_drive":
                    r = requests.delete(
                        f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(log.remote_file_id)}",
                        params={"supportsAllDrives": "true"},
                        headers={"Authorization": f"Bearer {token}"},
                        timeout=OAUTH_TIMEOUT,
                    )
                    if r.status_code in (200, 204, 404):
                        log.write({"remote_deleted": True})
                else:
                    r = requests.delete(
                        f"https://graph.microsoft.com/v1.0/me/drive/items/{urllib.parse.quote(log.remote_file_id)}",
                        headers={"Authorization": f"Bearer {token}"},
                        timeout=OAUTH_TIMEOUT,
                    )
                    if r.status_code in (200, 204, 404):
                        log.write({"remote_deleted": True})
            except Exception as exc:
                _logger.warning("Cleanup old cloud backup %s failed: %s", log.remote_file_id, exc)

    def action_run_backup(self):
        Log = self.env["ngminhat.taycat.backup.log"].sudo()
        ran = 0
        for rec in self:
            batch_key = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            start_ts = time.time()
            try:
                token = rec._ensure_valid_access_token()
                with tempfile.TemporaryDirectory(prefix="taycat_cloud_backup_") as tmpdir:
                    files = rec._build_backup_files(tmpdir)
                    for fpath, mime in files:
                        fsize = os.path.getsize(fpath)
                        fname = os.path.basename(fpath)
                        if rec.provider == "google_drive":
                            res = rec._upload_to_google_drive(token, fpath, mime)
                            remote_id = res.get("id") or ""
                            remote_url = res.get("webViewLink") or ""
                        else:
                            res = rec._upload_to_onedrive(token, fpath)
                            remote_id = res.get("id") or ""
                            remote_url = res.get("webUrl") or ""
                        Log.create(
                            {
                                "config_id": rec.id,
                                "provider": rec.provider,
                                "batch_key": batch_key,
                                "file_name": fname,
                                "file_size": fsize,
                                "file_size_display": _format_size(fsize),
                                "remote_file_id": remote_id,
                                "remote_url": remote_url,
                                "duration_seconds": round(time.time() - start_ts, 1),
                                "state": "success",
                            }
                        )
                rec.write({"last_backup_date": fields.Datetime.now(), "last_error": False, "state": "connected"})
                rec._cleanup_old_remote_backups(token)
                ran += 1
            except Exception as exc:
                err_msg = str(exc)
                _logger.exception("Cloud backup failed for config %s: %s", rec.name, err_msg)
                rec.write({"last_error": err_msg, "state": "error"})
                Log.create(
                    {
                        "config_id": rec.id,
                        "provider": rec.provider,
                        "batch_key": batch_key,
                        "file_name": rec.db_name,
                        "duration_seconds": round(time.time() - start_ts, 1),
                        "state": "error",
                        "error_message": err_msg,
                    }
                )
                if len(self) == 1 and not self.env.context.get("from_backup_cron"):
                    raise UserError(_("Sao lưu thất bại: %s", err_msg))

        if len(self) == 1 and not self.env.context.get("from_backup_cron"):
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Sao lưu thành công"),
                    "message": _("Đã tạo và tải bản sao lưu lên %s.", dict(self._fields["provider"].selection).get(self.provider)),
                    "type": "success",
                    "sticky": False,
                },
            }
        return ran

    @api.model
    def cron_run_scheduled_backups(self):
        """Scheduled backup runner for active connected cloud backup configurations."""
        self.env.cr.execute("SELECT pg_try_advisory_lock(9842107)")
        if not self.env.cr.fetchone()[0]:
            _logger.info("Skipping scheduled cloud backup because another backup run is active.")
            return True
        try:
            now = fields.Datetime.now()
            configs = self.sudo().search(
                [("active", "=", True), ("auto_backup", "=", True), ("state", "=", "connected")]
            )
            for cfg in configs:
                interval = max(1, int(cfg.interval_days or 1))
                if cfg.last_backup_date:
                    next_due = cfg.last_backup_date + timedelta(days=interval) - timedelta(minutes=30)
                    if now < next_due:
                        continue
                cfg.with_context(from_backup_cron=True).action_run_backup()
        finally:
            self.env.cr.execute("SELECT pg_advisory_unlock(9842107)")
        return True


class TaycatCloudBackupLog(models.Model):
    _name = "ngminhat.taycat.backup.log"
    _description = "Nhật ký Sao lưu Đám mây"
    _order = "id desc"

    config_id = fields.Many2one("ngminhat.taycat.backup.config", string="Cấu hình", required=True, ondelete="cascade")
    provider = fields.Selection(
        [("google_drive", "Google Drive"), ("onedrive", "Microsoft OneDrive")],
        string="Nền tảng",
        readonly=True,
    )
    batch_key = fields.Char("Batch", readonly=True, index=True)
    file_name = fields.Char("Tên file", readonly=True)
    file_size = fields.Float("Dung lượng (bytes)", digits=(16, 0), readonly=True)
    file_size_display = fields.Char("Dung lượng", readonly=True)
    remote_file_id = fields.Char("Cloud File ID", readonly=True)
    remote_url = fields.Char("Link trên Cloud", readonly=True)
    remote_deleted = fields.Boolean("Đã tự xóa bản cũ", default=False, readonly=True)
    duration_seconds = fields.Float("Thời gian (giây)", digits=(10, 1), readonly=True)
    state = fields.Selection(
        [("success", "Thành công"), ("error", "Thất bại")],
        string="Trạng thái",
        readonly=True,
    )
    error_message = fields.Text("Chi tiết lỗi", readonly=True)
