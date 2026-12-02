from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


def _money(value):
    return f"INR {Decimal(value or 0):,.2f}"


def _line_taxable_and_total(item):
    """Return (taxable_value, tax_amount, invoice_amount) for an order item."""
    line_total = Decimal(item.line_total or 0)
    tax_amount = Decimal(item.tax_amount or 0)

    if item.price_includes_tax:
        return line_total - tax_amount, tax_amount, line_total

    return line_total, tax_amount, line_total + tax_amount


def build_invoice_pdf(order):
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=15 * mm,
        leftMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
        title=f"Invoice {order.number}",
        author=settings.STORE_NAME,
    )

    styles = getSampleStyleSheet()
    small = ParagraphStyle(
        "InvoiceSmall", parent=styles["Normal"], fontSize=8, leading=10
    )
    tiny = ParagraphStyle(
        "InvoiceTiny", parent=styles["Normal"], fontSize=7, leading=9
    )
    right = ParagraphStyle(
        "InvoiceRight", parent=small, alignment=2
    )
    section = ParagraphStyle(
        "InvoiceSection",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        spaceBefore=4,
        spaceAfter=4,
    )

    story = []

    store = (
        f"<b>{escape(settings.STORE_NAME)}</b><br/>"
        f"{escape(settings.STORE_ADDRESS)}<br/>"
        f"Phone: {escape(settings.STORE_PHONE)}<br/>"
        f"Email: {escape(settings.STORE_EMAIL)}<br/>"
        f"GSTIN: {escape(settings.STORE_GSTIN or 'Not configured')}"
    )
    invoice_meta = (
        f"<b>TAX INVOICE</b><br/>"
        f"Invoice No: {escape(order.number)}<br/>"
        f"Order No: {escape(order.number)}<br/>"
        f"Date: {order.created_at:%d %b %Y}<br/>"
        f"Payment: {escape(order.get_payment_method_display())}<br/>"
        f"Status: {escape(order.get_payment_status_display())}"
    )

    header = Table(
        [
            [Paragraph(store, small), Paragraph(invoice_meta, right)],
        ],
        colWidths=[105 * mm, 75 * mm],
    )
    header.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(header)

    customer = order.customer
    customer_name = customer.full_name or customer.user.email
    bill_to = (
        f"<b>Bill to</b><br/>"
        f"{escape(customer_name)}<br/>"
        f"{escape(order.email or '')}<br/>"
        f"{escape(order.phone or '')}"
    )
    ship_to = (
        f"<b>Ship to</b><br/>"
        f"{escape(order.shipping_contact_name)}<br/>"
        f"{escape(order.shipping_line1)}"
        f"{', ' + escape(order.shipping_line2) if order.shipping_line2 else ''}<br/>"
        f"{escape(order.shipping_city)}, {escape(order.shipping_state)} "
        f"{escape(order.shipping_pincode)}<br/>"
        f"{escape(order.shipping_phone)}"
    )
    address_table = Table(
        [[Paragraph(bill_to, small), Paragraph(ship_to, small)]],
        colWidths=[90 * mm, 90 * mm],
    )
    address_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(address_table)
    story.append(Spacer(1, 6 * mm))

    rows = [["#", "Item", "HSN", "Qty", "Rate", "Taxable", "GST", "Amount"]]
    taxable_total = Decimal("0.00")
    tax_total = Decimal("0.00")
    invoice_total = Decimal("0.00")

    for index, item in enumerate(order.items.all(), start=1):
        taxable, tax, amount = _line_taxable_and_total(item)
        taxable_total += taxable
        tax_total += tax
        invoice_total += amount
        rows.append(
            [
                str(index),
                Paragraph(escape(item.product_name), tiny),
                escape(item.hsn_code or "-"),
                str(item.quantity),
                _money(item.unit_price),
                _money(taxable),
                f"{item.tax_rate}% / {_money(tax)}",
                _money(amount),
            ]
        )

    items_table = Table(
        rows,
        colWidths=[
            8 * mm,
            55 * mm,
            12 * mm,
            10 * mm,
            21 * mm,
            24 * mm,
            24 * mm,
            26 * mm,
        ],
        repeatRows=1,
    )
    items_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 7),
                ("FONTSIZE", (0, 1), (-1, -1), 7),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(items_table)
    story.append(Spacer(1, 4 * mm))

    totals = [
        ["Subtotal", _money(order.subtotal)],
        ["Discount", f"- {_money(order.discount_total)}"],
        ["Taxable value", _money(taxable_total)],
        ["GST", _money(tax_total)],
        ["Shipping", _money(order.shipping_total)],
        ["COD fee", _money(order.cod_fee)],
        ["Grand total", _money(order.grand_total)],
    ]
    totals_table = Table(totals, colWidths=[130 * mm, 50 * mm], hAlign="RIGHT")
    totals_table.setStyle(
        TableStyle(
            [
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("LINEABOVE", (0, -1), (-1, -1), 1, colors.HexColor("#0f172a")),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    story.append(totals_table)
    story.append(Spacer(1, 8 * mm))

    story.append(
        Paragraph(
            "This is a computer-generated invoice. Goods once sold are subject "
            "to the Yessare return and warranty policy.",
            tiny,
        )
    )

    doc.build(story)
    pdf = buffer.getvalue()
    buffer.close()
    return pdf
