# -*- coding: utf-8 -*-
import io
import json
from urllib.parse import quote

from odoo import http
from odoo.http import request
from odoo.tools.misc import xlsxwriter

GROUP_LABELS = {
    "partner": "Khách hàng",
    "product": "Sản phẩm",
    "partner_product": "Khách hàng × Sản phẩm",
    "categ": "Nhóm sản phẩm",
    "user": "Nhân viên kinh doanh",
}

METHOD_LABELS = {
    "avg": "Trung bình tháng",
    "weighted": "Trung bình có trọng số",
    "yoy": "Cùng kỳ năm trước (YoY)",
}

STATE_LABELS = {
    "all": "Tất cả (gồm báo giá, trừ đơn hủy)",
    "confirmed": "Chỉ đơn đã chốt (sale/done)",
    "quotation": "Chỉ báo giá (draft/sent)",
}


class NgminhatTaycatForecastExportController(http.Controller):
    @http.route("/ngminhat_taycat_forecast/export_xlsx", type="http", auth="user")
    def export_xlsx(self, params="{}", **kw):
        if not xlsxwriter:
            return request.make_response(
                "Máy chủ chưa cài thư viện xlsxwriter.",
                headers=[("Content-Type", "text/plain; charset=utf-8")],
                status=500,
            )

        if not (
            request.env.user.has_group("sales_team.group_sale_manager")
            or request.env.user.has_group("sales_team.group_sale_salesman")
        ):
            return request.not_found()

        try:
            opts = json.loads(params or "{}")
        except Exception:
            opts = {}

        opts["limit"] = 0  # export all rows
        data = request.env["ngminhat.taycat.forecast.report"].get_forecast_dashboard(**opts)
        meta = data["meta"]
        actual_months = data["actual_months"]
        forecast_months = data["forecast_months"]
        rows = data["rows"]
        totals = data["totals"]
        event_impact = data["event_impact"]

        output = io.BytesIO()
        wb = xlsxwriter.Workbook(output, {"in_memory": True})

        # Formats (Tây Cát green #0c7c3f)
        title_fmt = wb.add_format({"bold": True, "font_size": 15, "font_color": "#0c7c3f"})
        subtitle_fmt = wb.add_format({"italic": True, "font_size": 10, "font_color": "#4b5563"})
        hdr_main_fmt = wb.add_format({
            "bold": True, "font_size": 10, "font_color": "#ffffff", "bg_color": "#0c7c3f",
            "align": "center", "valign": "vcenter", "border": 1, "text_wrap": True,
        })
        hdr_fc_fmt = wb.add_format({
            "bold": True, "font_size": 10, "font_color": "#0c5a30", "bg_color": "#d1fae5",
            "align": "center", "valign": "vcenter", "border": 1, "text_wrap": True,
        })
        hdr_sum_fmt = wb.add_format({
            "bold": True, "font_size": 10, "font_color": "#ffffff", "bg_color": "#065f46",
            "align": "center", "valign": "vcenter", "border": 1, "text_wrap": True,
        })
        txt_fmt = wb.add_format({"font_size": 10, "border": 1, "valign": "vcenter"})
        txt_center_fmt = wb.add_format({"font_size": 10, "border": 1, "align": "center", "valign": "vcenter"})
        num_pattern = "#,##0" if meta["metric"] == "amount" else "#,##0.##"
        num_fmt = wb.add_format({"font_size": 10, "border": 1, "num_format": num_pattern, "align": "right", "valign": "vcenter"})
        num_fc_fmt = wb.add_format({
            "font_size": 10, "border": 1, "num_format": num_pattern,
            "align": "right", "valign": "vcenter", "bg_color": "#f0fdf4",
        })
        num_bold_fmt = wb.add_format({
            "bold": True, "font_size": 10, "border": 1, "num_format": num_pattern,
            "align": "right", "valign": "vcenter", "bg_color": "#ecfdf5",
        })
        pct_fmt = wb.add_format({"font_size": 10, "border": 1, "num_format": '0.0"%"', "align": "right", "valign": "vcenter"})
        total_lbl_fmt = wb.add_format({
            "bold": True, "font_size": 10, "border": 1, "bg_color": "#e5e7eb", "valign": "vcenter",
        })
        total_num_fmt = wb.add_format({
            "bold": True, "font_size": 10, "border": 1, "num_format": num_pattern,
            "align": "right", "valign": "vcenter", "bg_color": "#e5e7eb",
        })
        total_fc_fmt = wb.add_format({
            "bold": True, "font_size": 10, "border": 1, "num_format": num_pattern,
            "align": "right", "valign": "vcenter", "bg_color": "#bbf7d0",
        })
        total_pct_fmt = wb.add_format({
            "bold": True, "font_size": 10, "border": 1, "num_format": '0.0"%"',
            "align": "right", "valign": "vcenter", "bg_color": "#bbf7d0",
        })

        # ---------------- Sheet 1: Ma trận dự báo ----------------
        ws = wb.add_worksheet("Du bao ban hang")
        ws.freeze_panes(6, 2)

        metric_label = "Doanh thu chưa thuế" if meta["metric"] == "amount" else "Số lượng (quy ĐVT chuẩn)"
        ws.write(0, 0, f"BÁO CÁO & DỰ BÁO BÁN HÀNG TÂY CÁT - NĂM {meta['year']}", title_fmt)
        ws.write(
            1, 0,
            f"Nguồn: Đơn Odoo ngoài sàn (trừ TikTok/Shopee, trừ đơn hủy) | Mốc: Ngày tạo đơn (VN) | "
            f"Trạng thái: {STATE_LABELS.get(meta['state_filter'], '')} | "
            f"Chiều: {GROUP_LABELS.get(meta['group_by'], '')} | Chỉ tiêu: {metric_label}",
            subtitle_fmt,
        )
        ws.write(
            2, 0,
            f"Phương pháp: {METHOD_LABELS.get(meta['method'], '')} | "
            f"Tăng trưởng chung: {meta['growth_percent']:+.1f}% | "
            f"Hệ số Lễ/Tết: {'Có áp dụng' if meta['apply_events'] else 'Không áp dụng'} | "
            f"Kỳ dự báo: {meta['horizon']} tháng tới",
            subtitle_fmt,
        )

        header_row = 4
        event_row = 5
        col = 0
        ws.merge_range(header_row, col, event_row, col, GROUP_LABELS.get(meta["group_by"], "Đối tượng"), hdr_main_fmt)
        ws.set_column(col, col, 34)
        col += 1

        has_sub = meta["group_by"] in ("partner_product", "product")
        if has_sub:
            sub_title = "Sản phẩm" if meta["group_by"] == "partner_product" else "Nhóm sản phẩm"
            ws.merge_range(header_row, col, event_row, col, sub_title, hdr_main_fmt)
            ws.set_column(col, col, 32)
            col += 1
        if meta["group_by"] in ("partner_product", "product"):
            ws.merge_range(header_row, col, event_row, col, "ĐVT", hdr_main_fmt)
            ws.set_column(col, col, 9)
            col += 1

        ws.merge_range(header_row, col, event_row, col, "Số đơn", hdr_main_fmt)
        ws.set_column(col, col, 9)
        col += 1

        first_data_col = col
        for mh in actual_months:
            ws.write(header_row, col, f"{mh['label']}/{meta['year']}", hdr_main_fmt)
            ws.write(event_row, col, mh["primary_event_name"] or "-", hdr_fc_fmt if mh["primary_event_name"] else hdr_main_fmt)
            ws.set_column(col, col, 14)
            col += 1

        ws.merge_range(header_row, col, event_row, col, f"Tổng {meta['year']}", hdr_sum_fmt)
        ws.set_column(col, col, 16)
        col += 1
        ws.merge_range(header_row, col, event_row, col, "TB / tháng", hdr_sum_fmt)
        ws.set_column(col, col, 15)
        col += 1

        for fh in forecast_months:
            ev_txt = ""
            if fh["primary_event_name"]:
                ev_txt = f"{fh['primary_event_name']} ({fh['uplift_percent']:+.0f}%)"
            ws.write(header_row, col, f"DB {fh['label']}", hdr_fc_fmt)
            ws.write(event_row, col, ev_txt or "-", hdr_fc_fmt)
            ws.set_column(col, col, 15)
            col += 1

        ws.merge_range(header_row, col, event_row, col, f"Tổng DB ({meta['horizon']}T)", hdr_sum_fmt)
        ws.set_column(col, col, 17)
        col += 1
        ws.merge_range(header_row, col, event_row, col, "Lệch vs TB (%)", hdr_sum_fmt)
        ws.set_column(col, col, 13)

        ws.set_row(header_row, 22)
        ws.set_row(event_row, 28)

        # Grand total row at row 6
        r_idx = 6
        c = 0
        ws.write(r_idx, c, "TỔNG CỘNG", total_lbl_fmt)
        c += 1
        if has_sub:
            ws.write(r_idx, c, "", total_lbl_fmt)
            c += 1
        if meta["group_by"] in ("partner_product", "product"):
            ws.write(r_idx, c, "", total_lbl_fmt)
            c += 1
        ws.write(r_idx, c, data["kpis"]["order_count"], total_num_fmt)
        c += 1
        for v in totals["months"]:
            ws.write(r_idx, c, v, total_num_fmt)
            c += 1
        ws.write(r_idx, c, totals["total"], total_num_fmt)
        c += 1
        ws.write(r_idx, c, totals["avg"], total_num_fmt)
        c += 1
        for v in totals["forecast"]:
            ws.write(r_idx, c, v, total_fc_fmt)
            c += 1
        ws.write(r_idx, c, totals["forecast_total"], total_fc_fmt)
        c += 1
        ws.write(r_idx, c, totals["vs_pct"], total_pct_fmt)
        r_idx += 1

        for row in rows:
            c = 0
            ws.write(r_idx, c, row["label"], txt_fmt)
            c += 1
            if has_sub:
                ws.write(r_idx, c, row["sublabel"], txt_fmt)
                c += 1
            if meta["group_by"] in ("partner_product", "product"):
                ws.write(r_idx, c, row["uom"], txt_center_fmt)
                c += 1
            ws.write(r_idx, c, row["order_count"], num_fmt)
            c += 1
            for v in row["months"]:
                ws.write(r_idx, c, v, num_fmt)
                c += 1
            ws.write(r_idx, c, row["total"], num_bold_fmt)
            c += 1
            ws.write(r_idx, c, row["avg"], num_fmt)
            c += 1
            for v in row["forecast"]:
                ws.write(r_idx, c, v, num_fc_fmt)
                c += 1
            ws.write(r_idx, c, row["forecast_total"], num_bold_fmt)
            c += 1
            ws.write(r_idx, c, row["vs_pct"], pct_fmt)
            r_idx += 1

        # ---------------- Sheet 2: Tác động Lễ / Tết ----------------
        ws2 = wb.add_worksheet("Dip Le Tet & Dac biet")
        ws2.write(0, 0, f"PHÂN TÍCH TÁC ĐỘNG DỊP LỄ, TẾT & SỰ KIỆN ĐẶC BIỆT - NĂM {meta['year']}", title_fmt)
        headers2 = [
            "Tên dịp / Sự kiện", "Phân loại", "Từ ngày", "Đến ngày", "Số ngày",
            "Số đơn", "Số lượng", "Doanh thu (chưa thuế)", "TB/ngày trong dịp",
            "TB/ngày thường", "Tác động thực tế (%)", "Hệ số cấu hình (%)",
        ]
        widths2 = [34, 20, 12, 12, 10, 10, 14, 20, 18, 18, 18, 18]
        for i, (h, w) in enumerate(zip(headers2, widths2)):
            ws2.write(2, i, h, hdr_main_fmt)
            ws2.set_column(i, i, w)
        ws2.set_row(2, 26)

        r2 = 3
        for ev in event_impact:
            ws2.write(r2, 0, ev["name"], txt_fmt)
            ws2.write(r2, 1, ev["event_type_label"], txt_center_fmt)
            ws2.write(r2, 2, ev["date_start"], txt_center_fmt)
            ws2.write(r2, 3, ev["date_end"], txt_center_fmt)
            ws2.write(r2, 4, ev["duration_days"], num_fmt)
            ws2.write(r2, 5, ev["order_count"], num_fmt)
            ws2.write(r2, 6, ev["qty"], num_fmt)
            ws2.write(r2, 7, ev["amount"], num_fmt)
            ws2.write(r2, 8, ev["daily_avg"], num_fmt)
            ws2.write(r2, 9, ev["normal_daily_avg"], num_fmt)
            ws2.write(r2, 10, ev["actual_impact_pct"], pct_fmt)
            ws2.write(r2, 11, ev["uplift_percent"], pct_fmt)
            r2 += 1

        wb.close()
        xlsx_bytes = output.getvalue()
        filename = f"Du_bao_ban_hang_TayCat_{meta['year']}_{meta['group_by']}.xlsx"
        return request.make_response(
            xlsx_bytes,
            headers=[
                ("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
                ("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename)}"),
            ],
        )
