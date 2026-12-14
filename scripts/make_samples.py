"""Генерирует файлы-шаблоны в static/samples (xlsx, csv, docx, pdf).

Запуск: python scripts/make_samples.py
"""
import csv
import os
import zipfile
from xml.sax.saxutils import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "static", "samples")

QUESTIONS = [
    ("Что такое информационная безопасность?",
     ["Защита информации от несанкционированного доступа", "Увеличение скорости интернета", "Создание веб-сайтов", "Установка операционной системы"], [0],
     "ИБ — состояние защищённости информации и инфраструктуры."),
    ("Какой порт по умолчанию использует HTTPS?", ["80", "443", "21", "8080"], [1], ""),
    ("Какие из перечисленных протоколов шифруют трафик?", ["HTTPS", "HTTP", "SSH", "Telnet"], [0, 2], "Выберите все верные варианты."),
    ("Что такое фишинг?",
     ["Вид рыбалки", "Мошенничество с целью получения конфиденциальных данных", "Метод сжатия файлов", "Тип вируса-шифровальщика"], [1], ""),
    ("Какой пароль самый надёжный?", ["123456", "qwerty", "Tr0ub4dor&3!xZ", "password"], [2], ""),
    ("Что обеспечивает двухфакторная аутентификация?",
     ["Ускорение входа", "Дополнительный уровень защиты учётной записи", "Шифрование жёсткого диска", "Резервное копирование"], [1], ""),
    ("Что из перечисленного является вредоносным ПО?", ["Троян", "Браузер", "Текстовый редактор", "Архиватор"], [0], ""),
    ("Как называется копия данных для восстановления после сбоя?", ["Кэш", "Резервная копия", "Прокси", "Драйвер"], [1], ""),
]
L = "ABCDEFGH"


def make_csv():
    with open(os.path.join(OUT, "sample.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Вопрос", "Вариант A", "Вариант B", "Вариант C", "Вариант D", "Правильный ответ", "Пояснение"])
        for q, opts, cor, ex in QUESTIONS:
            w.writerow([q] + opts + [", ".join(L[i] for i in cor), ex])


def make_xlsx():
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Вопросы"
    ws.append(["Вопрос", "Вариант A", "Вариант B", "Вариант C", "Вариант D", "Правильный ответ", "Предмет", "Пояснение"])
    for q, opts, cor, ex in QUESTIONS:
        ws.append([q] + opts + [", ".join(L[i] for i in cor), "Информационная безопасность", ex])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="4F46E5")
    for col, width in zip("ABCDEFGH", (50, 30, 30, 30, 30, 18, 28, 36)):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(os.path.join(OUT, "sample.xlsx"))


def _p(text, bold=False):
    rpr = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return f'<w:p><w:r>{rpr}<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def make_docx():
    body = [_p("Тест: Информационная безопасность", bold=True), _p("")]
    for n, (q, opts, cor, ex) in enumerate(QUESTIONS, 1):
        body.append(_p(f"{n}. {q}"))
        use_bold = n % 2 == 0 and len(cor) == 1  # в части вопросов правильный ответ выделен жирным
        for i, o in enumerate(opts):
            body.append(_p(f"{'абвгдеж'[i]}) {o}", bold=use_bold and i in cor))
        if not use_bold:
            body.append(_p("Ответ: " + ", ".join("абвгдеж"[i] for i in cor)))
        body.append(_p(""))
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        + "".join(body) + "</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(os.path.join(OUT, "sample.docx"), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/document.xml", document)


def make_pdf():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font = "Helvetica"
    for path in (r"C:\Windows\Fonts\arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf"):
        if os.path.exists(path):
            pdfmetrics.registerFont(TTFont("Cyr", path))
            font = "Cyr"
            break
    c = canvas.Canvas(os.path.join(OUT, "sample.pdf"), pagesize=A4)
    w, h = A4
    y = h - 60
    c.setFont(font, 14)
    c.drawString(50, y, "Тест: Информационная безопасность")
    y -= 30
    c.setFont(font, 11)
    for n, (q, opts, cor, ex) in enumerate(QUESTIONS, 1):
        lines = [f"Вопрос {n}. {q}"] + [f"{L[i]}) {o}" for i, o in enumerate(opts)] + ["Правильный ответ: " + ", ".join(L[i] for i in cor), ""]
        if y < 60 + 16 * len(lines):
            c.showPage()
            c.setFont(font, 11)
            y = h - 60
        for line in lines:
            c.drawString(50, y, line)
            y -= 16
    c.save()


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    make_csv()
    make_xlsx()
    make_docx()
    make_pdf()
    print("Готово:", ", ".join(sorted(os.listdir(OUT))))
