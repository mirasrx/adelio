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

    def register(self, email="a@test.kz", invite=None):
        r = self.post("/api/auth/register", {"name": "Тест", "email": email, "password": "secret1", "invite": invite})
        self.assertEqual(r.status_code, 201, r.json)
        return r.json["user"]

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

    def test_import_duplicates(self):
        self.register()
        sid = self.import_sample()
        r = self.post("/api/import/parse", {"text": SAMPLE})
        self.assertEqual(r.json["summary"]["duplicates"], 3)
        items = r.json["items"]
        items[2]["correct"] = [1]
        r = self.post("/api/import/commit", {"subject_id": sid, "items": items})
        self.assertEqual((r.json["added"], r.json["skipped"]), (0, 3))

    def test_shared_library_and_roles(self):
        admin = self.register()
        self.assertTrue(admin["is_admin"])
        sid = self.import_sample()
        code = self.c.get("/api/auth/admin").json["invite_code"]
        self.assertFalse(self.c.get("/api/auth/admin").json["invite_required"])  # по умолчанию регистрация открыта
        self.assertEqual(self.c.put("/api/auth/admin/invite-required", json={"value": True}, headers=H).status_code, 200)
        qid = self.c.get("/api/questions").json["items"][0]["id"]
        self.post("/api/auth/logout")
        # без кода и с неверным кодом зарегистрироваться нельзя
        self.assertTrue(self.c.get("/api/auth/signup-info").json["invite_required"])
        for bad in (None, "AAAA-BBBB"):
            r = self.post("/api/auth/register", {"name": "x", "email": "s@test.kz", "password": "secret1", "invite": bad})
            self.assertEqual(r.status_code, 403)
        student = self.register("s@test.kz", invite=code.lower().replace("-", " "))  # регистр и разделители не важны
        self.assertFalse(student["is_admin"])
        # ученик видит общие тесты...
        self.assertEqual(self.c.get("/api/questions").json["total"], 3)
        self.assertEqual(self.c.get("/api/subjects").json["subjects"][0]["question_count"], 3)
        # ...но не может их менять
        self.assertEqual(self.c.delete(f"/api/subjects/{sid}", headers=H).status_code, 403)
        self.assertEqual(self.c.delete(f"/api/questions/{qid}", headers=H).status_code, 403)
        self.assertEqual(self.c.patch(f"/api/questions/{qid}", json={"text": "x"}, headers=H).status_code, 403)
        self.assertEqual(self.post("/api/import/parse", {"text": SAMPLE}).status_code, 403)
        self.assertEqual(self.post("/api/questions/bulk", {"ids": [qid], "action": "delete"}).status_code, 403)
        self.assertEqual(self.c.get("/api/auth/admin").status_code, 403)
        # личные отметки и статистика ученика
        r = self.c.patch(f"/api/questions/{qid}", json={"is_favorite": True, "note": "моя заметка"}, headers=H)
        self.assertEqual(r.status_code, 200, r.json)
        self.assertTrue(r.json["question"]["is_favorite"])
        aid = self.post("/api/attempts", {"mode": "learn", "question_ids": [qid]}).json["id"]
        q = self.c.get(f"/api/attempts/{aid}").json["attempt"]["questions"][0]
        wrong = next(o["idx"] for o in q["options"] if o["idx"] not in self.c.get(f"/api/questions/{qid}").json["question"]["correct"])
        self.assertTrue(self.post(f"/api/attempts/{aid}/answer", {"qid": qid, "chosen": [wrong]}).json["feedback"]["in_mistakes"])
        self.assertEqual(self.c.get("/api/questions?filter=mistakes").json["total"], 1)
        self.assertEqual(self.c.get("/api/questions?filter=favorites").json["total"], 1)
        self.post("/api/auth/logout")
        # у администратора отметок и ошибок ученика нет, а ученика он видит в списке
        self.assertEqual(self.post("/api/auth/login", {"email": "a@test.kz", "password": "secret1"}).status_code, 200)
        self.assertEqual(self.c.get("/api/questions?filter=mistakes").json["total"], 0)
        self.assertEqual(self.c.get("/api/questions?filter=favorites").json["total"], 0)
        self.assertEqual(self.c.get(f"/api/questions/{qid}").json["question"]["note"], "")
        users = self.c.get("/api/auth/admin").json["users"]
        self.assertEqual([u["role"] for u in users], ["admin", "student"])
        # новый код отменяет старый
        new = self.post("/api/auth/admin/invite").json["invite_code"]
        self.assertNotEqual(new, code)
        self.post("/api/auth/logout")
        r = self.post("/api/auth/register", {"name": "x", "email": "t@test.kz", "password": "secret1", "invite": code})
        self.assertEqual(r.status_code, 403)
        self.register("t@test.kz", invite=new)
        self.post("/api/auth/logout")
        self.post("/api/auth/login", {"email": "a@test.kz", "password": "secret1"})
        # пароль ученику и удаление ученика
        sid_student = users[1]["id"]
        self.assertEqual(self.c.put(f"/api/auth/admin/users/{sid_student}/password", json={"password": "newpass1"}, headers=H).status_code, 200)
        self.assertEqual(self.c.delete("/api/auth/admin/users/%d" % users[0]["id"], headers=H).status_code, 403)
        self.assertEqual(self.c.delete(f"/api/auth/admin/users/{sid_student}", headers=H).status_code, 200)
        self.assertEqual(len(self.c.get("/api/auth/admin").json["users"]), 2)
        self.assertEqual(self.c.get("/api/questions").json["total"], 3)

    def test_open_registration(self):
        self.register()
        self.import_sample()
        self.post("/api/auth/logout")
        info = self.c.get("/api/auth/signup-info").json
        self.assertEqual((info["invite_required"], info["first"]), (False, False))
        me = self.register("free@test.kz")  # без кода
        self.assertFalse(me["can_edit"])
        self.assertEqual(self.c.get("/api/questions").json["total"], 3)
        self.assertEqual(self.c.put("/api/auth/admin/invite-required", json={"value": True}, headers=H).status_code, 403)

    def test_editor_role(self):
        self.register()
        self.import_sample()
        code = self.c.get("/api/auth/admin").json["invite_code"]
        self.post("/api/auth/logout")
        ed = self.register("ed@test.kz", invite=code)
        self.assertFalse(ed["can_edit"])
        self.assertEqual(self.post("/api/questions", {"subject_name": "Информатика", "text": "Новый?", "options": ["да", "нет"], "correct": [0]}).status_code, 403)
        self.post("/api/auth/logout")
        self.post("/api/auth/login", {"email": "a@test.kz", "password": "secret1"})
        users = self.c.get("/api/auth/admin").json["users"]
        ed_id = users[1]["id"]
        self.assertEqual(self.c.put(f"/api/auth/admin/users/{ed_id}/role", json={"role": "admin"}, headers=H).status_code, 400)
        self.assertEqual(self.c.put(f"/api/auth/admin/users/{users[0]['id']}/role", json={"role": "student"}, headers=H).status_code, 403)
        self.assertEqual(self.c.put(f"/api/auth/admin/users/{ed_id}/role", json={"role": "editor"}, headers=H).status_code, 200)
        self.post("/api/auth/logout")
        # редактор добавляет, импортирует и правит — вопросы попадают в общий банк
        me = self.post("/api/auth/login", {"email": "ed@test.kz", "password": "secret1"}).json["user"]
        self.assertTrue(me["can_edit"])
        self.assertFalse(me["is_admin"])
        r = self.post("/api/questions", {"subject_name": "Физика", "text": "Скорость света?", "options": ["300 000 км/с", "1 км/с"], "correct": [0], "is_favorite": True})
        self.assertEqual(r.status_code, 201, r.json)
        new_id = r.json["id"]
        r = self.post("/api/import/parse", {"text": "Вопрос: 2+2?\nA) 4\nB) 5\nОтвет: A"})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(self.post("/api/import/commit", {"subject_name": "Математика", "items": r.json["items"]}).json["added"], 1)
        self.assertEqual(self.c.patch(f"/api/questions/{new_id}", json={"text": "Скорость света в вакууме?"}, headers=H).status_code, 200)
        img = self.c.post("/api/images", headers=H, data={"file": (io.BytesIO(b"x"), "x.png")}, content_type="multipart/form-data")
        self.assertNotEqual(img.status_code, 403)  # загрузка картинок разрешена (файл просто некорректный)
        self.assertEqual(self.c.get("/api/questions?filter=favorites").json["total"], 1)  # избранное — личное, у редактора
        # но управлять пользователями и восстанавливать копии редактор не может
        self.assertEqual(self.c.get("/api/auth/admin").status_code, 403)
        r = self.c.post("/api/backup/restore", headers=H, data={"file": (io.BytesIO(b"{}"), "b.json")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 403)
        self.post("/api/auth/logout")
        # администратор и ученики видят вопросы редактора
        self.post("/api/auth/login", {"email": "a@test.kz", "password": "secret1"})
        self.assertEqual(self.c.get("/api/questions").json["total"], 5)
        self.assertEqual(self.c.get("/api/questions?filter=favorites").json["total"], 0)
        self.assertEqual(len(self.c.get("/api/subjects").json["subjects"]), 3)
        # вернуть в ученики — права пропадают
        self.c.put(f"/api/auth/admin/users/{ed_id}/role", json={"role": "student"}, headers=H)
        self.post("/api/auth/logout")
        self.post("/api/auth/login", {"email": "ed@test.kz", "password": "secret1"})
        self.assertEqual(self.c.delete(f"/api/questions/{new_id}", headers=H).status_code, 403)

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
        # восстановление на новом сайте: первый аккаунт — администратор
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        self.c = create_app(other.name, start_backups=False).test_client()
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
