"""Картинки в вопросах и вариантах: загрузка, вопросы, импорт DOCX/XLSX, тест, резервная копия."""
import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

from server import create_app  # noqa: E402

H = {"X-Requested-With": "ExamPrep"}


def png(color, size=(40, 30)):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def make_docx(images):
    """Минимальный .docx: вопрос с картинкой, варианты A–C, у варианта B — картинка."""
    W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ' \
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" ' \
        'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" ' \
        'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'

    def drawing(rid):
        return (f'<w:r><w:drawing><wp:inline><a:graphic><a:graphicData><pic:pic><pic:blipFill>'
                f'<a:blip r:embed="{rid}"/></pic:blipFill></pic:pic></a:graphicData></a:graphic>'
                f'</wp:inline></w:drawing></w:r>')

    def p(text, extra=""):
        return f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r>{extra}</w:p>'

    body = (p("1. Что изображено на рисунке?") + f"<w:p>{drawing('rId10')}</w:p>"
            + p("A) Квадрат") + p("B) ", drawing("rId11")) + p("C) Круг") + p("Ответ: B"))
    doc = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{body}</w:body></w:document>'
    rels = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId10" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image1.png"/>'
            '<Relationship Id="rId11" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/image2.png"/>'
            '</Relationships>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", doc)
        z.writestr("word/_rels/document.xml.rels", rels)
        z.writestr("word/media/image1.png", images[0])
        z.writestr("word/media/image2.png", images[1])
    return out.getvalue()


def make_xlsx(img_bytes):
    import openpyxl
    from openpyxl.drawing.image import Image as XlImage
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Вопрос", "Вариант A", "Вариант B", "Правильный ответ"])
    ws.append(["Какой это цвет?", "Красный", "Синий", "A"])
    ws.add_image(XlImage(io.BytesIO(img_bytes)), "A2")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


class ImagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(self.tmp.name, start_backups=False)
        self.c = self.app.test_client()
        r = self.c.post("/api/auth/register", json={"name": "Т", "email": "img@test.kz", "password": "secret1"}, headers=H)
        self.assertEqual(r.status_code, 201)

    def tearDown(self):
        self.tmp.cleanup()

    def fresh_site(self):
        """Клиент другого (нового) сайта, где зарегистрирован первый — администратор."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c = create_app(tmp.name, start_backups=False).test_client()
        r = c.post("/api/auth/register", json={"name": "Б", "email": "new@test.kz", "password": "secret1"}, headers=H)
        self.assertEqual(r.status_code, 201, r.json)
        return c

    def upload(self, data, name="a.png"):
        return self.c.post("/api/images", data={"file": (io.BytesIO(data), name)}, headers=H,
                           content_type="multipart/form-data")

    def test_upload_question_attempt_backup(self):
        r = self.upload(png("red"))
        self.assertEqual(r.status_code, 201, r.json)
        q_img = r.json["id"]
        o_img = self.upload(png("blue")).json["id"]
        self.assertEqual(self.upload(png("red")).json["id"], q_img)  # без дублей
        self.assertEqual(self.upload(b"not an image").status_code, 422)
        # BMP конвертируется в PNG
        bmp = io.BytesIO()
        Image.new("RGB", (10, 10), "green").save(bmp, "BMP")
        bid = self.upload(bmp.getvalue(), "x.bmp").json["id"]
        self.assertEqual(self.c.get(f"/api/images/{bid}").mimetype, "image/png")

        # вариант только из картинки
        r = self.c.post("/api/questions", json={
            "subject_name": "Геометрия", "text": "Найдите синий квадрат", "images": [q_img],
            "options": ["Красный", ""], "option_images": [None, o_img], "correct": [1],
        }, headers=H)
        self.assertEqual(r.status_code, 201, r.json)
        qid = r.json["id"]
        q = self.c.get(f"/api/questions/{qid}").json["question"]
        self.assertEqual(q["images"], [q_img])
        self.assertEqual(q["option_images"], [None, o_img])

        # чужие/несуществующие картинки запрещены
        r = self.c.post("/api/questions", json={"text": "X", "options": ["1", "2"], "correct": [0], "images": [9999]}, headers=H)
        self.assertEqual(r.status_code, 400)
        # пустой вариант без картинки отбрасывается -> меньше двух вариантов
        r = self.c.post("/api/questions", json={"text": "Y", "options": ["1", ""], "correct": [0]}, headers=H)
        self.assertEqual(r.status_code, 400)

        # тест: картинки в состоянии попытки и в разборе
        r = self.c.post("/api/attempts", json={"mode": "exam", "question_ids": [qid], "time_limit_min": 5}, headers=H)
        self.assertEqual(r.status_code, 201, r.json)
        aid = r.json["id"]
        st = self.c.get(f"/api/attempts/{aid}").json["attempt"]
        item = st["questions"][0]
        self.assertEqual(item["images"], [q_img])
        self.assertIn(o_img, [o["image"] for o in item["options"]])
        self.c.post(f"/api/attempts/{aid}/answer", json={"qid": qid, "chosen": [1]}, headers=H)
        self.c.post(f"/api/attempts/{aid}/finish", headers=H)
        res = self.c.get(f"/api/attempts/{aid}/result").json
        self.assertEqual(res["review"][0]["option_images"], [None, o_img])

        # изменение: убираем картинку у вопроса
        r = self.c.patch(f"/api/questions/{qid}", json={"images": []}, headers=H)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["question"]["images"], [])
        self.assertEqual(r.json["question"]["option_images"], [None, o_img])

        # без входа картинку не получить; ученик сайта видит картинки общих тестов, но не загружает свои
        anon = self.app.test_client()
        self.assertEqual(anon.get(f"/api/images/{o_img}").status_code, 401)
        code = self.c.get("/api/auth/admin").json["invite_code"]
        student = self.app.test_client()
        r = student.post("/api/auth/register", json={"name": "Б", "email": "b@test.kz", "password": "secret1", "invite": code}, headers=H)
        self.assertEqual(r.status_code, 201, r.json)
        self.assertEqual(student.get(f"/api/images/{o_img}").status_code, 200)
        r = student.post("/api/images", data={"file": (io.BytesIO(png("red")), "a.png")}, headers=H,
                         content_type="multipart/form-data")
        self.assertEqual(r.status_code, 403)

        # резервная копия: картинки переносятся на другой сайт
        backup = self.c.get("/api/backup/export?format=json").data
        other = self.fresh_site()
        r = other.post("/api/backup/restore", data={"file": (io.BytesIO(backup), "b.json")}, headers=H,
                       content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.json)
        oq = other.get("/api/questions").json["items"][0]
        new_img = [i for i in oq["option_images"] if i][0]
        self.assertEqual(other.get(f"/api/images/{new_img}").status_code, 200)
        # Excel-экспорт с картинками открывается
        self.assertEqual(self.c.get("/api/backup/export?format=xlsx").status_code, 200)

    def test_import_docx_xlsx_with_images(self):
        docx = make_docx([png("red"), png("blue")])
        r = self.c.post("/api/import/parse", data={"file": (io.BytesIO(docx), "t.docx")}, headers=H,
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.json)
        items = r.json["items"]
        self.assertEqual(len(items), 1, items)
        it = items[0]
        self.assertEqual(it["text"], "Что изображено на рисунке?")
        self.assertEqual(len(it["images"]), 1)
        self.assertEqual(it["options"], ["Квадрат", "", "Круг"])
        self.assertTrue(it["option_images"][1])
        self.assertEqual(it["correct"], [1])
        r = self.c.post("/api/import/commit", json={"subject_name": "Рисунки", "items": items}, headers=H)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(r.json["added"], 1)

        xlsx = make_xlsx(png("yellow"))
        r = self.c.post("/api/import/parse", data={"file": (io.BytesIO(xlsx), "t.xlsx")}, headers=H,
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.json)
        it = r.json["items"][0]
        self.assertEqual(it["text"], "Какой это цвет?")
        self.assertEqual(len(it["images"]), 1)
        self.assertEqual(it["correct"], [0])


    def test_inline_formula_and_highlighted_picture_answer(self):
        """Формула внутри текста остаётся на месте; вариант-картинка с выделением цветом — правильный."""
        NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
             'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ' \
             'xmlns:v="urn:schemas-microsoft-com:vml"'

        def pict(rid, hl=False):
            rpr = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>' if hl else ''
            return f'<w:r>{rpr}<w:pict><v:shape><v:imagedata r:id="{rid}"/></v:shape></w:pict></w:r>'

        def t(s):
            return f'<w:r><w:t xml:space="preserve">{s}</w:t></w:r>'

        body = (f"<w:p>{t('1. Степень свободы ')}{pict('rIdF')}{t(' называется?')}</w:p>"
                f"<w:p>{t('A) ')}{pict('rIdA')}</w:p><w:p>{t('B) ')}{pict('rIdB', hl=True)}</w:p>"
                f"<w:p>{t('C) Механизм с ')}{pict('rIdF')}{t(' звеньями')}</w:p>")
        rels = "".join(f'<Relationship Id="{k}" Type="x" Target="media/{k}.png"/>' for k in ("rIdF", "rIdA", "rIdB"))
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("word/document.xml", f'<w:document {NS}><w:body>{body}</w:body></w:document>')
            z.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>')
            z.writestr("word/media/rIdF.png", png("black", (30, 12)))
            z.writestr("word/media/rIdA.png", png("red"))
            z.writestr("word/media/rIdB.png", png("blue"))
        r = self.c.post("/api/import/parse", data={"file": (io.BytesIO(out.getvalue()), "f.docx")}, headers=H,
                        content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200, r.json)
        it = r.json["items"][0]
        self.assertRegex(it["text"], r"^Степень свободы \[\[img:\d+\]\] называется\?$")
        self.assertEqual(it["images"], [])
        self.assertEqual(it["options"][:2], ["", ""])
        self.assertTrue(it["option_images"][0] and it["option_images"][1])
        self.assertRegex(it["options"][2], r"^Механизм с \[\[img:\d+\]\] звеньями$")
        self.assertEqual(it["correct"], [1])
        r = self.c.post("/api/import/commit", json={"subject_name": "Формулы", "items": [it]}, headers=H)
        self.assertEqual(r.status_code, 200, r.json)
        # чужой id в тексте запрещён
        r = self.c.post("/api/questions", json={"text": "X [[img:999]]", "options": ["1", "2"], "correct": [0]}, headers=H)
        self.assertEqual(r.status_code, 400)
        # резервная копия переносит формулы внутри текста с новыми id
        backup = self.c.get("/api/backup/export?format=json").data
        other = self.fresh_site()
        r = other.post("/api/backup/restore", data={"file": (io.BytesIO(backup), "b.json")}, headers=H,
                       content_type="multipart/form-data")
        self.assertEqual(r.json["added"], 1, r.json)
        q = other.get("/api/questions").json["items"][0]
        new_id = int(q["text"].split("[[img:")[1].split("]]")[0])
        self.assertEqual(other.get(f"/api/images/{new_id}").status_code, 200)
        # Excel-экспорт заменяет формулы пометкой
        self.assertEqual(self.c.get("/api/backup/export?format=csv").status_code, 200)
        self.assertIn("[формула]", self.c.get("/api/backup/export?format=csv").data.decode("utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
