"""Распознавание тестов из файлов: XLSX, CSV, DOCX, PDF и обычного текста.

Результат — список словарей:
    {"text": str, "options": [str], "correct": [int], "explanation": str,
     "subject": str | None, "warnings": [str]}

Поддерживаемые текстовые форматы (можно смешивать):
  * «Вопрос: ...» / «1. ...» / «1) ...» / «#...» + варианты «A) ...», «а. ...», «Б) ...»
    + строка «Правильный ответ: A» / «Ответ: B, C»
  * отметка правильного варианта: «*A) ...», «+ ...», «A) ... (правильный)», жирный шрифт в DOCX
  * формат «+/-»: строки вариантов начинаются с «+» (верный) или «-» (неверный)
  * формат «<question> ... <variant> ...» (первый вариант — правильный, либо <variantright>)
"""
import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET

LAT = "ABCDEFGHIJKL"
CYR = "АБВГДЕЖЗИКЛМ"
HOMOGLYPH = str.maketrans("АВСЕНКМОРТХ", "ABCEHKMOPTX")
MAX_ROWS = 20000


class ParseError(Exception):
    pass


class ImageContext:
    """Сохраняет найденные в файле изображения и возвращает метки [[img:ID]] для текста."""

    def __init__(self, saver=None):
        self.saver = saver
        self.saved = self.failed = self.skipped = 0
        self.cache = {}
        self.docx_zip = None
        self.docx_rels = {}

    def save(self, blob, key=None):
        if key is not None and key in self.cache:
            return self.cache[key]
        if self.saver is None:
            self.skipped += 1
            token = ""
        else:
            try:
                token = img_token(self.saver(blob))
                self.saved += 1
            except Exception:
                self.failed += 1
                token = ""
        if key is not None:
            self.cache[key] = token
        return token

    def docx_image(self, rid):
        target = self.docx_rels.get(rid)
        if not target or self.docx_zip is None:
            return ""
        import posixpath
        path = posixpath.normpath(posixpath.join("word", target))
        try:
            blob = self.docx_zip.read(path)
        except KeyError:
            self.failed += 1
            return ""
        if path not in self.cache:
            from .images import strip_highlight
            blob = strip_highlight(blob)  # подсветка, впечатанная в картинку, выдала бы правильный ответ
        return self.save(blob, key=path)


# --------------------------------------------------------------------------- регулярные выражения
OPT_LETTER = r"[A-Ha-hА-Жа-жСс]"  # С — частая «латинская C», набранная кириллицей
OPTION_RE = re.compile(
    rf"^\(?(?P<m>{OPT_LETTER})\s*(?:\)|\]|\.(?=\s)|:(?=\s)|\s[-–—](?=\s))\s*(?P<body>\S.*)$"
)
NUM_RE = re.compile(
    r"^(?:(?:вопрос|question|задание|task)\b\s*(?:№\s*)?(?P<n1>\d+)?\s*[.):\-–]?\s*"
    r"|№\s*(?P<n2>\d{1,4})\s*[.)]?\s*"
    r"|(?P<n3>\d{1,4})\s*(?P<sep>[.)])\s*)"
    r"(?P<body>.*)$",
    re.IGNORECASE,
)
HASH_Q_RE = re.compile(r"^(?:#|\?|S:|V\d*:)\s*(?P<body>\S.*)$")
ANSWER_RE = re.compile(
    r"^(?:правильн\w*(?:\s+(?:ответ|вариант)\w*)?|верн\w*(?:\s+(?:ответ|вариант)\w*)?|ответ\w*|"
    r"correct(?:\s+answer)?|right\s+answer|answer|ключ|key)\s*[:\-–—=]\s*(?P<v>.+)$",
    re.IGNORECASE,
)
EXPL_RE = re.compile(
    r"^(?:пояснение|объяснение|комментарий|обоснование|explanation|comment)\s*[:\-–—]\s*(?P<v>.+)$",
    re.IGNORECASE,
)
PLUSMINUS_RE = re.compile(r"^(?P<s>[+\-–—])\s*(?P<body>\S.*)$")
BULLET_RE = re.compile(r"^[•●◦▪■□○·➢►]\s*(?P<body>\S.*)$")
PREFIX_FLAG_RE = re.compile(r"^[*✓✔✅]\s*")
SUFFIX_FLAG_RE = re.compile(
    r"\s*(?:\(\s*(?:правильн\w*|верн\w*|correct|true)\s*\)|\[\s*(?:правильн\w*|верн\w*|correct)\s*\]|\s\*|\s\+|✓|✔|✅)\s*$",
    re.IGNORECASE,
)
INLINE_ANSWER_RE = re.compile(r"\s((?:правильн\w*\s+)?(?:ответ|answer)\s*[:=]\s*\S.{0,40})$", re.IGNORECASE)
OPTION_TIGHT_RE = re.compile(rf"^(?P<m>{OPT_LETTER})\s?\.(?!\s)(?P<body>(?![A-ZА-ЯЁ]\.)\S.*)$")
INLINE_OPT_RE =re.compile(rf"(?:(?<=\s)|^)({OPT_LETTER})\)\s*")
TAG_Q_RE = re.compile(r"<\s*question\s*\d*\s*>", re.IGNORECASE)
TAG_V_RE = re.compile(r"<\s*variant(right)?\s*>", re.IGNORECASE)


def clean_text(s):
    s = (s or "").replace(" ", " ").replace("​", "").replace("﻿", "")
    return re.sub(r"[ \t]+", " ", s).strip()


def letter_index(ch):
    ch = ch.upper()
    if ch in LAT:
        return LAT.index(ch)
    if ch in CYR:
        return CYR.index(ch)
    if ch == "С":  # кириллическая С вместо латинской C
        return 2
    return None


# --------------------------------------------------------------------------- разбор правильного ответа
def resolve_answer(raw, markers, options):
    """Возвращает список индексов правильных вариантов по строке «A», «A, C», «2», «Текст ответа»."""
    raw = clean_text(raw).strip(" .;")
    if not raw:
        return []
    norm = lambda s: re.sub(r"[^\w]+", " ", s.lower().replace("ё", "е")).strip()
    # 1) совпадение с текстом варианта
    for i, opt in enumerate(options):
        if norm(opt) and norm(opt) == norm(raw):
            return [i]
    # 2) «A) текст варианта» — берём букву
    m = re.match(rf"^({OPT_LETTER})\s*[).]\s+\S", raw)
    if m:
        raw = m.group(1)
    tokens = [t for t in re.split(r"\s*(?:[,;/&]|\s+и\s+|\s+and\s+|\s)\s*", raw) if t]
    if len(tokens) == 1 and re.fullmatch(r"[A-Ha-hА-Жа-ж]{2,6}", tokens[0]) and len(tokens[0]) <= len(options):
        tokens = list(tokens[0])  # «AC» -> A, C
    result = []
    for tok in tokens:
        tok = tok.strip("().:")
        idx = None
        if re.fullmatch(r"\d{1,2}", tok):
            n = int(tok) - 1
            idx = n if 0 <= n < len(options) else None
        elif re.fullmatch(r"[A-Za-zА-Яа-яЁё]", tok):
            up = tok.upper()
            exact = [i for i, mk in enumerate(markers) if mk and mk.upper() == up]
            if exact:
                idx = exact[0]
            else:
                homo = [i for i, mk in enumerate(markers) if mk and mk.upper().translate(HOMOGLYPH) == up.translate(HOMOGLYPH)]
                if homo:
                    idx = homo[0]
                else:
                    li = letter_index(up)
                    idx = li if li is not None and li < len(options) else None
        if idx is None:
            return []
        if idx not in result:
            result.append(idx)
    return sorted(result)


# [[img:ID]] — картинка внутри строки (формула в тексте), [[pic:ID]] — отдельный рисунок (свой абзац / ячейка)
IMG_TOKEN_RE = re.compile(r"\[\[(?:img|pic):(\d+)\]\]")
INLINE_RE = re.compile(r"\[\[img:(\d+)\]\]")
PIC_RE = re.compile(r"\[\[pic:(\d+)\]\]")


def img_token(image_id):
    return f"[[img:{image_id}]]"


def pic_token(image_id):
    return f" [[pic:{image_id}]] "


def only_images(s):
    return bool(IMG_TOKEN_RE.search(s or "")) and not IMG_TOKEN_RE.sub("", s or "").strip()


def to_block(s):
    """Абзац, в котором нет ничего, кроме картинок, — отдельный рисунок, а не формула в строке."""
    return INLINE_RE.sub(lambda m: pic_token(m.group(1)), s) if only_images(s) else s


def split_images(s):
    """Возвращает (текст с формулами [[img:ID]] внутри, список отдельных рисунков)."""
    s = s or ""
    blocks = [int(x) for x in PIC_RE.findall(s)]
    text = clean_text(PIC_RE.sub(" ", s))
    if only_images(text):  # в тексте одни картинки — это рисунки
        blocks += [int(x) for x in INLINE_RE.findall(text)]
        text = ""
    return text, blocks


def make_item(text, opts, answer_raw=None, explanation="", subject=None, bold_hint=True):
    """opts: список словарей {marker, text, flag, bold}. Текст может содержать метки [[img:ID]]."""
    warnings = []
    options, markers, flags, bolds, option_images = [], [], [], [], []
    for o in opts:
        t, imgs = split_images(o.get("text"))
        flag = bool(o.get("flag"))
        if PREFIX_FLAG_RE.match(t):
            t = PREFIX_FLAG_RE.sub("", t)
            flag = True
        if SUFFIX_FLAG_RE.search(t):
            t = SUFFIX_FLAG_RE.sub("", t)
            flag = True
        t = t.strip()
        if not t and not imgs:
            continue
        if len(imgs) > 1:  # несколько рисунков в варианте: первый — картинка варианта, остальные — в текст
            t = (t + " " + " ".join(img_token(i) for i in imgs[1:])).strip()
        options.append(t)
        option_images.append(imgs[0] if imgs else None)
        markers.append(o.get("marker"))
        flags.append(flag)
        bolds.append(bool(o.get("bold")))
    correct = []
    if answer_raw:
        correct = resolve_answer(answer_raw, markers, options)
        if not correct:
            warnings.append(f"Не удалось распознать правильный ответ «{clean_text(answer_raw)[:40]}»")
    if not correct and any(flags):
        correct = [i for i, f in enumerate(flags) if f]
    if not correct and bold_hint and 0 < sum(bolds) < len(options):
        correct = [i for i, b in enumerate(bolds) if b]
        warnings.append("Правильный ответ определён по выделению в документе (жирный шрифт или цвет) — проверьте")
    text, images = split_images(text)
    text = re.sub(r"^(?:вопрос|question)\s*[:.]\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^\d{1,4}\s+(?=[A-ZА-ЯЁӘІҢҒҮҰҚӨҺ])", "", text)  # «227 Статикалық…» — номер без точки
    expl, expl_imgs = split_images(explanation)
    if expl_imgs:  # рисунки в пояснении оставляем в тексте пояснения
        expl = (expl + " " + " ".join(img_token(i) for i in expl_imgs)).strip()
    if not text and not images:
        warnings.append("Пустой текст вопроса")
    if len(options) < 2:
        warnings.append("Меньше двух вариантов ответа")
    if not correct:
        warnings.append("Не указан правильный ответ — укажите вручную")
    return {
        "text": text,
        "images": list(dict.fromkeys(images)),
        "options": options,
        "option_images": option_images if any(option_images) else [],
        "correct": correct,
        "explanation": expl,
        "subject": clean_text(subject) or None,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- текстовый парсер
def _split_inline_options(text, bold):
    """«Вопрос? A) один B) два C) три» -> отдельные строки."""
    matches = list(INLINE_OPT_RE.finditer(text))
    if len(matches) < 2:
        return [(text, bold)]
    letters = [letter_index(m.group(1)) for m in matches]
    if letters != list(range(letters[0], letters[0] + len(letters))):
        return [(text, bold)]
    out = []
    head = text[: matches[0].start()].strip()
    if head:
        out.append((head, bold))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[m.end():end].strip()
        if not body:  # «B) В)» — это один вариант с подписью «В)», а не два пустых
            return [(text, bold)]
        out.append((f"{m.group(1)}) {body}", bold))
    return out


def _parse_tag_format(text, subject=None):
    items = []
    for chunk in TAG_Q_RE.split(text)[1:]:
        parts = TAG_V_RE.split(chunk)
        qtext = parts[0]
        opts = []
        any_right = False
        for i in range(1, len(parts), 2):
            right = bool(parts[i])
            any_right = any_right or right
            opts.append({"marker": None, "text": parts[i + 1].replace("\n", " "), "flag": right})
        if opts and not any_right:
            opts[0]["flag"] = True  # классический формат: первый вариант — правильный
        item = make_item(qtext.replace("\n", " "), opts, subject=subject)
        items.append(item)
    return items


def parse_lines(lines, subject=None):
    """lines: список (текст, выделен_ли_жирным)."""
    full = "\n".join(t for t, _ in lines)
    if TAG_Q_RE.search(full) and TAG_V_RE.search(full):
        return _parse_tag_format(full, subject)

    expanded = []
    for text, bold in lines:
        for part in (text or "").split("\n"):
            part = clean_text(part)
            tail = INLINE_ANSWER_RE.search(part)
            if tail and tail.start() > 0:
                expanded.extend(_split_inline_options(part[: tail.start()].strip(), bold))
                expanded.append((tail.group(1), False))
            elif part:
                expanded.extend(_split_inline_options(part, bold))
            else:
                expanded.append(("", False))

    items = []
    cur = None
    blank_after_options = False

    def flush():
        nonlocal cur
        if cur and (cur["text"].strip() or cur["opts"]):
            items.append(make_item(cur["text"], cur["opts"], cur["answer"], cur["expl"], subject))
        cur = None

    def new_question(text, number=None, sep=None):
        nonlocal cur, blank_after_options
        flush()
        cur = {"text": text, "opts": [], "answer": None, "expl": "", "number": number, "sep": sep, "numeric_opts": False}
        blank_after_options = False

    def next_is_option(k, want):
        for t2, _ in expanded[k + 1:k + 3]:
            if t2:
                t2 = PREFIX_FLAG_RE.sub("", t2)
                m2 = OPTION_RE.match(t2) or OPTION_TIGHT_RE.match(t2)
                return bool(m2) and letter_index(m2.group("m")) == want
        return False

    for k, (text, bold) in enumerate(expanded):
        if not text:
            if cur and cur["opts"]:
                blank_after_options = True
            continue

        m = ANSWER_RE.match(text)
        if m and cur is not None:
            cur["answer"] = m.group("v")
            continue
        m = EXPL_RE.match(text)
        if m and cur is not None:
            cur["expl"] = m.group("v")
            continue

        m = OPTION_RE.match(PREFIX_FLAG_RE.sub("", text))
        if not m and cur is not None and not blank_after_options:
            # «A.5», «A.топсалы», «A .иілу» — вариант без пробела после точки; принимаем только по порядку букв
            mt = OPTION_TIGHT_RE.match(PREFIX_FLAG_RE.sub("", text))
            if mt and letter_index(mt.group("m")) == len(cur["opts"]) and (
                    cur["opts"] or next_is_option(k, len(cur["opts"]) + 1)):
                m = mt
        if m and cur is not None and not blank_after_options:
            flag = bool(PREFIX_FLAG_RE.match(text))
            cur["opts"].append({"marker": m.group("m"), "text": m.group("body"), "flag": flag, "bold": bold})
            continue
        if m and cur is not None and blank_after_options and not cur["answer"]:
            # пустая строка между вариантами — продолжаем тот же вопрос
            li = letter_index(m.group("m"))
            if li is not None and li == len(cur["opts"]):
                cur["opts"].append({"marker": m.group("m"), "text": m.group("body"), "flag": bool(PREFIX_FLAG_RE.match(text)), "bold": bold})
                blank_after_options = False
                continue

        m = NUM_RE.match(text)
        if m:
            n = int(m.group("n1") or m.group("n2") or m.group("n3") or 0) or None
            sep = m.group("sep")
            body = m.group("body")
            # Нумерованные варианты «1) ... 2) ...» внутри вопроса
            if cur is not None and m.group("n3") and cur["text"] and not cur["answer"] and n == len(cur["opts"]) + 1:
                as_option = False
                if cur["numeric_opts"]:
                    as_option = True
                elif not cur["opts"] and (cur["number"] is None or n != cur["number"] + 1 or (cur["sep"] and sep != cur["sep"])):
                    as_option = True
                if as_option and not body.rstrip().endswith("?"):
                    cur["numeric_opts"] = True
                    cur["opts"].append({"marker": str(n), "text": body, "flag": False, "bold": bold})
                    continue
            new_question(body, n, sep)
            continue

        m = HASH_Q_RE.match(text)
        if m:
            new_question(m.group("body"))
            continue

        m = PLUSMINUS_RE.match(text)
        if m and cur is not None and cur["text"]:
            cur["opts"].append({"marker": None, "text": m.group("body"), "flag": m.group("s") == "+", "bold": bold, "pm": True})
            continue
        m = BULLET_RE.match(text)
        if m and cur is not None and cur["text"]:
            cur["opts"].append({"marker": None, "text": m.group("body"), "flag": False, "bold": bold})
            continue

        # Обычная строка текста
        if cur is None:
            new_question(text)
        elif not cur["opts"]:
            cur["text"] += " " + text
        elif cur["answer"] or blank_after_options or text.rstrip().endswith(("?", ":")):
            new_question(text)
        else:
            cur["opts"][-1]["text"] += " " + text  # перенос строки внутри варианта
    flush()
    # отбрасываем «мусор» без вариантов, если рядом есть нормальные вопросы
    good = [it for it in items if it["options"]]
    if good and len(good) < len(items):
        return good
    return items


def parse_text(text, subject=None):
    return parse_lines([(line, False) for line in (text or "").splitlines()], subject)


# --------------------------------------------------------------------------- таблицы (XLSX/CSV)
def _classify_header(h):
    n = re.sub(r"[^\w]+", " ", (h or "").lower().replace("ё", "е")).strip()
    if not n or n in ("n", "id", "номер", "no", "nn"):
        return "skip"
    if re.search(r"вопрос|question|задани", n) and not re.search(r"номер|id\b", n):
        return "question"
    if re.search(r"правильн|верн|correct|right|ключ|^ответ$|^answer$|^key$", n):
        return "correct"
    if re.search(r"предмет|дисциплин|subject|категор|^тема|раздел|topic", n):
        return "subject"
    if re.search(r"пояснен|объяснен|коммент|explanation|обоснован", n):
        return "explanation"
    if re.fullmatch(r"(?:вариант|option|ответ|answer|choice)?\s*(?:[a-hа-ж]|\d{1,2})", n) or re.search(r"вариант|option|choice", n):
        return "option"
    return None


def _option_marker(header, pos):
    n = clean_text(header)
    m = re.search(r"(?:^|\s)([A-Ha-hА-Жа-ж]|\d{1,2})\s*$", n)
    return m.group(1) if m else LAT[pos] if pos < len(LAT) else None


def _strip_option_marker(cell):
    m = OPTION_RE.match(cell)
    return (m.group("m"), m.group("body")) if m else (None, cell)


ANSWER_CELL_RE = re.compile(r"^[A-Ha-hА-Жа-ж1-9](?:\s*[,;/ ]\s*[A-Ha-hА-Жа-ж1-9])*\.?$")


def parse_rows(rows, default_subject=None):
    rows = [[clean_text(c) for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]

    roles = [_classify_header(h) for h in rows[0]]
    if "question" in roles and roles.count("option") >= 2:
        data = rows[1:]
        headers = rows[0]
    else:
        roles, data, headers = None, rows, None
        if width < 3:
            # одна-две колонки — скорее всего обычный текст
            return parse_lines([("\n".join(c for c in r if c), False) for r in rows], default_subject)
        start = 0
        if all(re.fullmatch(r"\d+[.)]?", r[0] or "0") for r in data):
            start = 1
        answers_col = width - 1
        tail = [r[answers_col] for r in data if r[answers_col]]
        has_answer_col = tail and sum(bool(ANSWER_CELL_RE.match(v)) for v in tail) >= 0.6 * len(tail)
        roles = ["skip"] * start + ["question"] + ["option"] * (width - start - 1)
        if has_answer_col:
            roles[answers_col] = "correct"
        headers = [""] * width

    items = []
    for r in data[:MAX_ROWS]:
        # картинки из «служебных» столбцов (номер, ответ, предмет…) относим к вопросу
        extra_imgs = ""
        for i, ro in enumerate(roles):
            if ro not in ("question", "option") and IMG_TOKEN_RE.search(r[i]):
                extra_imgs += " " + " ".join(pic_token(x) for x in IMG_TOKEN_RE.findall(r[i]))
                r[i] = clean_text(IMG_TOKEN_RE.sub(" ", r[i]))
        qtext = " ".join(r[i] for i, ro in enumerate(roles) if ro == "question" and r[i]) + extra_imgs
        if not qtext.strip() and not any(r[i] for i, ro in enumerate(roles) if ro == "option"):
            continue
        opts, pos = [], 0
        for i, ro in enumerate(roles):
            if ro != "option":
                continue
            marker = _option_marker(headers[i], pos) if headers else LAT[pos] if pos < len(LAT) else None
            pos += 1
            if not r[i]:
                continue
            mk, body = _strip_option_marker(r[i])
            opts.append({"marker": mk or marker, "text": body, "flag": False})
        answer = " ".join(r[i] for i, ro in enumerate(roles) if ro == "correct" and r[i]) or None
        expl = " ".join(r[i] for i, ro in enumerate(roles) if ro == "explanation" and r[i])
        subj = " ".join(r[i] for i, ro in enumerate(roles) if ro == "subject" and r[i]) or default_subject
        items.append(make_item(qtext, opts, answer, expl, subj, bold_hint=False))
    return items


def _cell_str(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def parse_xlsx(data, ctx=None):
    ctx = ctx or ImageContext()
    try:
        import openpyxl
        has_media = any(n.startswith("xl/media/") for n in zipfile.ZipFile(io.BytesIO(data)).namelist())
        # картинки доступны только в обычном (не read-only) режиме
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=not has_media, data_only=True)
    except zipfile.BadZipFile:
        raise ParseError("Файл повреждён или не является книгой Excel (.xlsx).")
    except Exception as exc:
        raise ParseError(f"Не удалось открыть Excel-файл: {exc}")
    sheets = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append([_cell_str(v) for v in row])
            if len(rows) > MAX_ROWS:
                break
        # изображения, привязанные к ячейкам, — метка [[img:ID]] в соответствующую ячейку
        for img in getattr(ws, "_images", []) if has_media else []:
            anchor = getattr(img, "anchor", None)
            frm = getattr(anchor, "_from", None)
            if frm is None:
                ctx.skipped += 1
                continue
            try:
                blob = img._data()
            except Exception:
                ctx.skipped += 1
                continue
            token = ctx.save(blob)
            if not token:
                continue
            r, c = frm.row, frm.col
            while len(rows) <= r:
                rows.append([])
            while len(rows[r]) <= c:
                rows[r].append("")
            rows[r][c] = f"{rows[r][c]} {token.replace('[[img:', '[[pic:')}"
        if any(any(c.strip() for c in r) for r in rows):
            sheets.append((ws.title, rows))
    wb.close()
    multi = len(sheets) > 1
    items = []
    for title, rows in sheets:
        items += parse_rows(rows, default_subject=title if multi else None)
    return items


def decode_bytes(data):
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(enc)
            if enc == "utf-16" and not data[:2] in (b"\xff\xfe", b"\xfe\xff"):
                continue
            return text
        except UnicodeDecodeError:
            continue
    return data.decode("cp1251", errors="replace")


def parse_csv(data):
    text = decode_bytes(data)
    sample = "\n".join(text.splitlines()[:20])
    counts = {d: sample.count(d) for d in (";", ",", "\t", "|")}
    delim = max(counts, key=counts.get) if max(counts.values()) else ","
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    except csv.Error as exc:
        raise ParseError(f"Ошибка чтения CSV: {exc}")
    return parse_rows(rows)


# --------------------------------------------------------------------------- DOCX
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CYR_LOWER = "абвгдежзиклмнопрстуфхцчшщэюя"


def _numbering(z):
    try:
        root = ET.fromstring(z.read("word/numbering.xml"))
    except KeyError:
        return {}
    abstract = {}
    for an in root.findall(W + "abstractNum"):
        levels = {}
        for lvl in an.findall(W + "lvl"):
            fmt = lvl.find(W + "numFmt")
            start = lvl.find(W + "start")
            levels[lvl.get(W + "ilvl")] = (
                fmt.get(W + "val") if fmt is not None else "decimal",
                int(start.get(W + "val")) if start is not None else 1,
            )
        abstract[an.get(W + "abstractNumId")] = levels
    result = {}
    for num in root.findall(W + "num"):
        ref = num.find(W + "abstractNumId")
        if ref is not None:
            result[num.get(W + "numId")] = abstract.get(ref.get(W + "val"), {})
    return result


def _fmt_number(fmt, n):
    if fmt in ("lowerLetter", "upperLetter"):
        ch = LAT[(n - 1) % len(LAT)]
        return (ch.lower() if fmt == "lowerLetter" else ch) + ")"
    if fmt in ("russianLower", "russianUpper"):
        ch = CYR_LOWER[(n - 1) % len(CYR_LOWER)]
        return (ch if fmt == "russianLower" else ch.upper()) + ")"
    if fmt == "bullet":
        return "•"
    if fmt == "none":
        return ""
    return f"{n}."


def _run_marked(r):
    rpr = r.find(W + "rPr")
    if rpr is None:
        return False
    b = rpr.find(W + "b")
    if b is not None and b.get(W + "val") not in ("0", "false"):
        return True
    hl = rpr.find(W + "highlight")
    if hl is not None and hl.get(W + "val") not in (None, "none"):
        return True
    shd = rpr.find(W + "shd")
    if shd is not None and (shd.get(W + "fill") or "auto").lower() not in ("auto", "ffffff", "none"):
        return True
    return False


A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
V_NS = "{urn:schemas-microsoft-com:vml}"


MARKER_ONLY_RE = re.compile(r"^\s*\(?[A-Ha-hА-Жа-жСс1-9]\s*[).:]\s*$")


def parts_have_content(parts):
    return any(p.strip() for p in parts)


def rid_present(r):
    return r.find('.//' + A_NS + 'blip') is not None or r.find('.//' + V_NS + 'imagedata') is not None


def _paragraph(p, numbering, counters, ctx=None):
    parts, marked, total = [], 0, 0
    seen_tokens = set()
    mk_total = mk_marked = 0
    in_instr = []  # стек полей Word: служебная часть поля (до «separate») не показывается
    for r in p.iter(W + "r"):
        fc = r.find(W + "fldChar")
        if fc is not None:
            kind = fc.get(W + "fldCharType")
            if kind == "begin":
                in_instr.append([True, _run_marked(r)])
            elif kind == "separate" and in_instr:
                in_instr[-1][0] = False
                in_instr[-1][1] = in_instr[-1][1] or _run_marked(r)
            elif kind == "end" and in_instr:
                in_instr.pop()
        if any(f[0] for f in in_instr):
            continue
        field_marked = any(f[1] for f in in_instr)  # выделено поле целиком (формула QUOTE/EQ)
        run_text = []
        for ch in r:
            if ch.tag == W + "t":
                run_text.append(ch.text or "")
            elif ch.tag == W + "tab":
                run_text.append(" ")
            elif ch.tag in (W + "br", W + "cr"):
                run_text.append("\n")
        t = "".join(run_text)
        # выделение считаем по буквам: невыделенные « / », точки и пробелы не мешают
        weight = sum(ch.isalnum() for ch in t)
        if not parts_have_content(parts) and MARKER_ONLY_RE.match(t):
            # набранная буква варианта «B) » — её выделение учитываем, только если кроме неё ничего нет
            mk_total += weight
            mk_marked += weight if _run_marked(r) else 0
            weight = 0
        is_marked = (_run_marked(r) or field_marked) if (weight or rid_present(r)) else False
        total += weight
        if is_marked:
            marked += weight
        if ctx is not None:
            # рисунки (w:drawing) и старые VML-картинки/формулы (w:pict, w:object)
            rids = [b.get(R_NS + "embed") for b in r.iter(A_NS + "blip") if b.get(R_NS + "embed")]
            if not rids:
                rids = [v.get(R_NS + "id") for v in r.iter(V_NS + "imagedata") if v.get(R_NS + "id")]
            tokens = ""
            for rid in dict.fromkeys(rids):
                tok = ctx.docx_image(rid)
                if tok and tok not in seen_tokens:  # одна и та же картинка дважды в абзаце — показываем один раз
                    seen_tokens.add(tok)
                    tokens += tok
            if tokens:
                t += tokens
                # формула/рисунок, выделенные цветом или жирным, — тоже признак правильного варианта
                total += 3
                if is_marked:
                    marked += 3
        parts.append(t)
    text = to_block("".join(parts))
    if total == 0:
        total, marked = mk_total, mk_marked
    ppr = p.find(W + "pPr")
    num = ppr.find(W + "numPr") if ppr is not None else None
    if num is not None and text.strip():
        ilvl_el, nid_el = num.find(W + "ilvl"), num.find(W + "numId")
        ilvl = ilvl_el.get(W + "val") if ilvl_el is not None else "0"
        nid = nid_el.get(W + "val") if nid_el is not None else None
        if nid and nid != "0":
            fmt, start = numbering.get(nid, {}).get(ilvl, ("decimal", 1))
            key = (nid, ilvl)
            counters[key] = counters.get(key, start - 1) + 1
            for k in list(counters):  # сброс вложенных уровней
                if k[0] == nid and int(k[1]) > int(ilvl):
                    del counters[k]
            prefix = _fmt_number(fmt, counters[key])
            if prefix:
                text = f"{prefix} {text}"
    return text, total > 0 and marked >= 0.9 * total


def _docx_rels(z):
    try:
        root = ET.fromstring(z.read("word/_rels/document.xml.rels"))
    except (KeyError, ET.ParseError):
        return {}
    rels = {}
    for rel in root:
        if rel.get("TargetMode") == "External":
            continue
        rels[rel.get("Id")] = rel.get("Target") or ""
    return rels


def parse_docx(data, ctx=None):
    ctx = ctx or ImageContext()
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        root = ET.fromstring(z.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError):
        raise ParseError("Файл повреждён или не является документом Word (.docx). Старый формат .doc не поддерживается — пересохраните файл как .docx.")
    except ET.ParseError as exc:
        raise ParseError(f"Не удалось прочитать документ Word: {exc}")
    ctx.docx_zip = z
    ctx.docx_rels = _docx_rels(z)
    numbering = _numbering(z)
    counters = {}
    body = root.find(W + "body")
    lines, table_items = [], []
    for el in list(body) if body is not None else []:
        if el.tag == W + "p":
            lines.append(_paragraph(el, numbering, counters, ctx))
        elif el.tag == W + "tbl":
            rows = []
            for tr in el.findall(W + "tr"):
                cells = []
                for tc in tr.findall(W + "tc"):
                    cells.append("\n".join(_paragraph(p, numbering, counters, ctx)[0] for p in tc.findall(".//" + W + "p")).strip())
                rows.append(cells)
            width = max((len(r) for r in rows), default=0)
            if len(rows) >= 2 and width >= 3:
                table_items += parse_rows(rows)
            else:
                for r in rows:
                    for c in r:
                        lines.append((c, False))
    return table_items + parse_lines(lines)


# --------------------------------------------------------------------------- PDF
def parse_pdf(data, ctx=None):
    ctx = ctx or ImageContext()
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise ParseError("PDF защищён паролем.")
        texts = [(page.extract_text() or "") for page in reader.pages]
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"Не удалось прочитать PDF: {exc}")
    text = "\n".join(texts)
    if not text.strip():
        raise ParseError("В PDF нет текстового слоя (похоже на скан). Распознавание изображений не поддерживается — используйте PDF с текстом или DOCX.")
    # В PDF нельзя надёжно понять, к какому вопросу относится картинка, — только сообщаем о них
    try:
        ctx.skipped += sum(len(p.images) for p in reader.pages)
    except Exception:
        pass
    return parse_text(text)


# --------------------------------------------------------------------------- точка входа
def parse_file(filename, data, save_image=None):
    """Возвращает (items, формат, примечания). save_image(bytes) -> id сохраняет найденные картинки."""
    name = (filename or "").lower()
    ctx = ImageContext(save_image)
    if not data:
        raise ParseError("Файл пустой.")
    if name.endswith((".xlsx", ".xlsm")):
        items, fmt = parse_xlsx(data, ctx), "Excel"
    elif name.endswith(".xls"):
        raise ParseError("Старый формат .xls не поддерживается — сохраните файл как .xlsx.")
    elif name.endswith((".csv", ".tsv")):
        items, fmt = parse_csv(data), "CSV"
    elif name.endswith(".docx"):
        items, fmt = parse_docx(data, ctx), "Word"
    elif name.endswith(".doc"):
        raise ParseError("Старый формат .doc не поддерживается — сохраните документ как .docx.")
    elif name.endswith(".pdf"):
        items, fmt = parse_pdf(data, ctx), "PDF"
    elif name.endswith(".txt"):
        items, fmt = parse_text(decode_bytes(data)), "Текст"
    else:
        raise ParseError("Неподдерживаемый формат файла. Допустимы: .xlsx, .csv, .docx, .pdf, .txt")
    if not items:
        raise ParseError("В файле не найдено ни одного вопроса. Проверьте структуру (см. «Как оформить файл»).")
    notes = []
    if ctx.saved:
        notes.append(f"Перенесено изображений: {ctx.saved}.")
    if ctx.failed:
        notes.append(f"Не удалось прочитать изображений: {ctx.failed} (неподдерживаемый формат). Добавьте их вручную.")
    if ctx.skipped and fmt == "PDF":
        notes.append(f"В PDF найдено изображений: {ctx.skipped}. Из PDF картинки не переносятся — "
                     "загрузите тот же тест в формате Word (.docx) или добавьте картинки вручную в предпросмотре.")
    elif ctx.skipped:
        notes.append(f"Пропущено изображений: {ctx.skipped} (не привязаны к ячейке).")
    return items, fmt, notes
