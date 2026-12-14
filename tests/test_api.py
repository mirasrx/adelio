"""Сквозной тест API: python -m unittest discover -s tests -v"""
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import create_app  # noqa: E402

H = {"X-Requested-With": "ExamPrep"}
SAMPLE = """Вопрос: Что такое информационная безопасность?
A) Защита информации от несанкционированного доступа.
B) Увеличение скорости интернета.
C) Создание веб-сайтов.
D) Установка операционной системы.
Правильный ответ: A.

Вопрос: Какой порт у HTTPS по умолчанию?
A) 80
B) 443
C) 21
Ответ: B

Вопрос: Что из перечисленного является антивирусом?
A) Excel
B) Касперский
C) Paint
"""


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(self.tmp.name, start_backups=False)
        self.c = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def post(self, url, data=None, **kw):
        return self.c.post(url, json=data, headers=H, **kw)

    def register(self, email="a@test.kz"):
        r = self.post("/api/auth/register", {"name": "Тест", "email": email, "password": "secret1"})
        self.assertEqual(r.status_code, 201, r.json)

    def import_sample(self):
        r = self.post("/api/import/parse", {"text": SAMPLE})
        self.assertEqual(r.status_code, 200, r.json)
        items = r.json["items"]
        self.assertEqual(len(items), 3)
        self.assertEqual(r.json["summary"]["needs_answer"], 1)
        # Без правильного ответа сохранить нельзя
        r = self.post("/api/import/commit", {"subject_name": "Информатика", "items": items})
        self.assertEqual(r.status_code, 400)
        items[2]["correct"] = [1]
        r = self.post("/api/import/commit", {"subject_name": "Информатика", "items": items})
        self.assertEqual(r.json["added"], 3)
        return r.json["subject_id"]

    def test_auth_and_csrf(self):
        self.assertEqual(self.c.get("/api/stats/overview").status_code, 401)
        r = self.c.post("/api/auth/register", json={"name": "x", "email": "b@b.kz", "password": "123456"})
        self.assertEqual(r.status_code, 403)
        self.register()
        self.assertEqual(self.c.get("/api/auth/me").json["user"]["name"], "Тест")
        self.post("/api/auth/logout")
        self.assertIsNone(self.c.get("/api/auth/me").json["user"])
        self.assertEqual(self.post("/api/auth/login", {"email": "a@test.kz", "password": "bad"}).status_code, 401)
        self.assertEqual(self.post("/api/auth/login", {"email": "A@test.kz", "password": "secret1"}).status_code, 200)

    def test_import_duplicates_and_isolation(self):
        self.register()
        sid = self.import_sample()
        r = self.post("/api/import/parse", {"text": SAMPLE})
        self.assertEqual(r.json["summary"]["duplicates"], 3)
        items = r.json["items"]
        items[2]["correct"] = [1]
        r = self.post("/api/import/commit", {"subject_id": sid, "items": items})
        self.assertEqual((r.json["added"], r.json["skipped"]), (0, 3))
        # Другой пользователь не видит чужие вопросы
        self.post("/api/auth/logout")
        self.register("other@test.kz")
        self.assertEqual(self.c.get("/api/questions").json["total"], 0)
        self.assertEqual(self.c.get(f"/api/questions?subject_id={sid}").json["total"], 0)
        self.assertEqual(self.c.delete(f"/api/subjects/{sid}", headers=H).status_code, 404)

    def test_learn_and_mistakes_flow(self):
        self.register()
        self.import_sample()
        aid = self.post("/api/attempts", {"mode": "learn"}).json["id"]
        st = self.c.get(f"/api/attempts/{aid}").json["attempt"]
        self.assertEqual(st["total"], 3)
        q = st["questions"][0]
        r = self.post(f"/api/attempts/{aid}/answer", {"qid": q["qid"], "chosen": [3]})
        self.assertFalse(r.json["feedback"]["is_correct"])
        self.assertTrue(r.json["feedback"]["in_mistakes"])
        self.post(f"/api/attempts/{aid}/finish")
        res = self.c.get(f"/api/attempts/{aid}/result").json
        self.assertEqual(res["result"]["wrong_count"], 1)
        self.assertEqual(res["result"]["skipped_count"], 2)
        # Работа над ошибками: 3 верных ответа подряд убирают вопрос
        for i in range(3):
            mid = self.post("/api/attempts", {"mode": "mistakes"}).json["id"]
            mq = self.c.get(f"/api/attempts/{mid}").json["attempt"]["questions"]
            self.assertEqual(len(mq), 1)
            r = self.post(f"/api/attempts/{mid}/answer", {"qid": mq[0]["qid"], "chosen": r.json["feedback"]["correct"] if i else [0]})
            self.assertTrue(r.json["feedback"]["is_correct"])
            self.post(f"/api/attempts/{mid}/finish")
        self.assertTrue(r.json["feedback"]["removed_from_mistakes"])
        self.assertEqual(self.post("/api/attempts", {"mode": "mistakes"}).status_code, 404)

    def test_exam_flow_and_retry(self):
        self.register()
        self.import_sample()
        aid = self.post("/api/attempts", {"mode": "exam", "count": 2, "time_limit_min": 5}).json["id"]
        st = self.c.get(f"/api/attempts/{aid}").json["attempt"]
        self.assertEqual(st["total"], 2)
        self.assertEqual(st["remaining_sec"], 300)
        q = st["questions"][0]
        r = self.post(f"/api/attempts/{aid}/answer", {"qid": q["qid"], "chosen": [q["options"][0]["idx"]]})
        self.assertNotIn("feedback", r.json)  # в экзамене ответы не раскрываются
        st = self.c.get(f"/api/attempts/{aid}").json["attempt"]
        self.assertNotIn("feedback", st["questions"][0])
        self.post(f"/api/attempts/{aid}/finish")
        res = self.c.get(f"/api/attempts/{aid}/result").json
        self.assertEqual(res["result"]["total"], 2)
        self.assertEqual(res["result"]["skipped_count"], 1)
        r = self.post(f"/api/attempts/{aid}/retry", {"mode": "learn"})
        self.assertEqual(r.status_code, 201)
        ov = self.c.get("/api/stats/overview").json
        self.assertEqual(ov["totals"]["tests"], 1)
        an = self.c.get("/api/stats/analytics").json
        self.assertEqual(len(an["daily"]), 30)

    def test_backup_roundtrip(self):
        self.register()
        self.import_sample()
        data = self.c.get("/api/backup/export?format=json").data
        for fmt in ("xlsx", "csv"):
            self.assertEqual(self.c.get(f"/api/backup/export?format={fmt}").status_code, 200)
        self.post("/api/auth/logout")
        self.register("restore@test.kz")
        r = self.c.post("/api/backup/restore", headers=H,
                        data={"file": (io.BytesIO(data), "backup.json")}, content_type="multipart/form-data")
        self.assertEqual(r.json["added"], 3, r.json)
        xlsx = self.c.get("/api/backup/export?format=xlsx").data
        r = self.c.post("/api/import/parse", headers=H,
                        data={"file": (io.BytesIO(xlsx), "q.xlsx")}, content_type="multipart/form-data")
        self.assertEqual(r.json["summary"]["duplicates"], 3, json.dumps(r.json, ensure_ascii=False)[:500])
        self.assertTrue(all(it["correct"] for it in r.json["items"]))

    def test_bad_files(self):
        self.register()
        for name, data in (("x.docx", b"not a zip"), ("x.pdf", b"%PDF-broken"), ("x.exe", b"MZ"), ("x.xlsx", b"zzz")):
            r = self.c.post("/api/import/parse", headers=H,
                            data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")
            self.assertIn(r.status_code, (400, 422), (name, r.json))
            self.assertTrue(r.json["error"])


if __name__ == "__main__":
    unittest.main()
