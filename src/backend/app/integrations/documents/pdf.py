"""PDF vé và hoá đơn bằng fpdf2.

Tiếng Việt cần font TrueType có đủ chữ: dùng DejaVu Sans (gói `fonts-dejavu-core` trong Docker)
hoặc Arial của Windows khi chạy local. Không tìm thấy font nào thì dùng Helvetica có sẵn của PDF
và bỏ dấu, để PDF vẫn tạo được (ví dụ trên máy CI tối giản).
"""

from __future__ import annotations

import io
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import cache
from pathlib import Path

from fpdf import FPDF

from app.core.constants import LOCAL_TZ
from app.integrations.documents.qr import qr_png


_FONT_CANDIDATES = (
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
)


@cache
def _font_files() -> tuple[str, str] | None:
    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).is_file():
            return regular, bold if Path(bold).is_file() else regular
    return None


def _strip_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


class _Document(FPDF):
    def __init__(self, *, landscape: bool = False) -> None:
        # A5 dọc cho vé/hoá đơn; A4 ngang cho bảng báo cáo (mm).
        super().__init__(format=(297, 210) if landscape else (148, 210))
        self.set_auto_page_break(auto=True, margin=12)
        fonts = _font_files()
        self.unicode = fonts is not None
        if fonts is not None:
            self.add_font("Body", "", fonts[0])
            self.add_font("Body", "B", fonts[1])
            self.family = "Body"
        else:
            self.family = "Helvetica"

    def text(self, value: str) -> str:  # type: ignore[override]
        return value if self.unicode else _strip_accents(value)

    def write_line(
        self, value: str, *, size: int = 10, bold: bool = False, height: float = 6
    ) -> None:
        self.set_font(self.family, "B" if bold else "", size)
        self.multi_cell(0, height, self.text(value), new_x="LMARGIN", new_y="NEXT")

    def row(self, left: str, right: str, *, bold: bool = False) -> None:
        self.set_font(self.family, "B" if bold else "", 10)
        width = self.w - self.l_margin - self.r_margin
        self.cell(width * 0.65, 6, self.text(left))
        self.cell(width * 0.35, 6, self.text(right), align="R", new_x="LMARGIN", new_y="NEXT")

    def rule(self) -> None:
        self.ln(1)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(2)

    def output_bytes(self) -> bytes:
        return bytes(self.output())


def money(amount: Decimal) -> str:
    return f"{int(amount):,}".replace(",", ".") + " đ"


def local_time(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).strftime("%H:%M %d/%m/%Y")


@dataclass(frozen=True)
class TicketDoc:
    qr_payload: str
    seat_label: str
    seat_type: str
    price: Decimal


@dataclass(frozen=True)
class BookingDoc:
    reservation_code: str
    movie_title: str
    age_rating: str
    cinema_name: str
    auditorium_name: str
    starts_at: datetime
    format: str
    customer: str | None


def tickets_pdf(booking: BookingDoc, tickets: Sequence[TicketDoc]) -> bytes:
    """Mỗi vé một trang: thông tin suất, ghế, giá và mã QR để soát vé."""
    pdf = _Document()
    for ticket in tickets:
        pdf.add_page()
        pdf.write_line("VÉ XEM PHIM - CINEMA BOOKING", size=14, bold=True, height=8)
        pdf.write_line(f"Mã đơn: {booking.reservation_code}", size=9)
        pdf.rule()
        pdf.write_line(booking.movie_title, size=13, bold=True, height=7)
        pdf.write_line(f"Phân loại: {booking.age_rating} · Định dạng: {booking.format}", size=9)
        pdf.ln(1)
        pdf.row("Rạp", booking.cinema_name)
        pdf.row("Phòng", booking.auditorium_name)
        pdf.row("Suất chiếu", local_time(booking.starts_at), bold=True)
        pdf.row("Ghế", f"{ticket.seat_label} ({ticket.seat_type})", bold=True)
        pdf.row("Giá vé", money(ticket.price))
        pdf.ln(3)
        size = 55
        pdf.image(io.BytesIO(qr_png(ticket.qr_payload)), x=(pdf.w - size) / 2, w=size, h=size)
        pdf.ln(2)
        pdf.write_line(
            "Xuất trình mã QR tại cửa phòng chiếu, từ 30 phút trước đến 15 phút sau giờ chiếu.",
            size=8,
            height=4.5,
        )
    return pdf.output_bytes()


@dataclass(frozen=True)
class InvoiceLine:
    description: str
    quantity: int
    unit_price: Decimal

    @property
    def amount(self) -> Decimal:
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class InvoiceDoc:
    number: str
    issued_at: datetime
    booking: BookingDoc
    lines: Sequence[InvoiceLine]
    subtotal: Decimal
    discount: Decimal
    vat: Decimal
    total: Decimal
    vat_rate_percent: int


def invoice_pdf(invoice: InvoiceDoc) -> bytes:
    pdf = _Document()
    pdf.add_page()
    pdf.write_line("HOÁ ĐƠN BÁN HÀNG", size=14, bold=True, height=8)
    pdf.write_line(f"Số: {invoice.number}   Ngày: {local_time(invoice.issued_at)}", size=9)
    pdf.write_line(f"Mã đơn: {invoice.booking.reservation_code}", size=9)
    if invoice.booking.customer:
        pdf.write_line(f"Khách hàng: {invoice.booking.customer}", size=9)
    pdf.rule()
    pdf.write_line(
        f"{invoice.booking.movie_title} - {invoice.booking.cinema_name}, "
        f"{invoice.booking.auditorium_name}, {local_time(invoice.booking.starts_at)}",
        size=9,
        height=5,
    )
    pdf.ln(1)
    for line in invoice.lines:
        pdf.row(f"{line.description} x {line.quantity}", money(line.amount))
    pdf.rule()
    pdf.row("Tạm tính", money(invoice.subtotal))
    if invoice.discount:
        pdf.row("Giảm giá", "-" + money(invoice.discount))
    pdf.row(f"Trong đó VAT {invoice.vat_rate_percent}%", money(invoice.vat))
    pdf.row("TỔNG THANH TOÁN", money(invoice.total), bold=True)
    pdf.ln(3)
    pdf.write_line("Giá đã gồm thuế GTGT. Cảm ơn quý khách!", size=8, height=4.5)
    return pdf.output_bytes()


def table_pdf(
    *,
    title: str,
    subtitle: str,
    header: Sequence[str],
    rows: Sequence[Sequence[str]],
    footer: Sequence[str] | None = None,
) -> bytes:
    """Bảng báo cáo (A4 ngang): cột đầu rộng, các cột số căn phải."""
    doc = _Document(landscape=True)
    doc.add_page()
    doc.write_line(title, size=14, bold=True, height=8)
    doc.write_line(subtitle, size=9)
    doc.ln(2)
    width = doc.w - doc.l_margin - doc.r_margin
    first = width * 0.4
    other = (width - first) / max(1, len(header) - 1)

    def line(cells: Sequence[str], *, bold: bool = False) -> None:
        doc.set_font(doc.family, "B" if bold else "", 9)
        for i, cell in enumerate(cells):
            text = doc.text(cell)
            if i == 0:
                doc.cell(first, 7, text[:70], border="B")
            else:
                last = i == len(cells) - 1
                doc.cell(
                    other,
                    7,
                    text,
                    border="B",
                    align="R",
                    new_x="LMARGIN" if last else "RIGHT",
                    new_y="NEXT" if last else "TOP",
                )

    line(header, bold=True)
    for row in rows:
        line(row)
    if footer:
        line(footer, bold=True)
    return doc.output_bytes()
