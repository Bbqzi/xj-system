"""Regression test using a disposable store, never the user's database."""

import hashlib
import json
import os
import sqlite3
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook


def check(temp):
    os.environ.update(
        INSPECT_DATA=temp + "/app",
        INSPECT_BACKUP=temp + "/disk",
        INSPECT_KEY="test-key",
        INSPECT_WEBHOOK="",
    )
    import app
    import start
    import storage

    cli = TestClient(app.app)
    with cli as c:
        api = "/api/work"
        assert c.get(api + "/state").status_code == 401
        assert c.post("/login", data={"key": "wrong"}).status_code == 401
        assert c.post("/login", data={"key": "test-key"}).status_code == 200
        assert c.post(api + "/projects", json=[]).status_code == 403
        c.headers["Authorization"] = "Bearer test-key"

        def get(path):
            res = c.get(api + path)
            assert res.status_code == 200, res.text
            return res

        def state():
            return get("/state").json()

        def post(path, j=None, code=200, **options):
            r = c.post(api + path, json=j, **options)
            assert r.status_code == code, (path, r.text)
            return r.json()

        assert len(state()["projects"]) == 0
        assert len(c.get("/api/demo/state").json()["projects"]) == 328
        x = load_workbook(BytesIO(get("/export/template").content))
        x.active.append(["=光伏测试", "光伏", "项目路1号", "李工", "1234567"])
        x.active["A2"].data_type = "s"
        x.active.append(["第二项目", "热泵"])
        x.active.append(["第三项目", "热泵"])
        x.active.append(["第二项目", "热泵"])
        file = BytesIO()
        x.save(file)
        preview = post("/preview", files={"file": ("测试.xlsx", file.getvalue())})
        assert len(preview["items"]) == 3 and preview["warnings"]
        assert post("/projects", preview["items"])["added"] == 3
        assert post("/projects", preview["items"])["skipped"] == 3
        day = lambda n: (date.fromisoformat(storage.today()) + timedelta(days=n)).isoformat()
        plan = dict(title="检查", date=day(-10), inspector="检查员", projects=[1, 2])
        post("/plans", plan)
        assert c.put(api + "/plans/1", json={**plan, "projects": [1, 3]}).status_code == 200
        vid = state()["visits"][-1]["id"]
        pic = Path(__file__).parent.joinpath("static/demo/solar.jpg").read_bytes()
        file = ("files", ("a.jpg", pic, "image/jpeg"))
        details = {
            "checked": day(-6),
            "inspector": "李工",
            "issues": [
                {"text": "设备清洁", "due": day(-2), "count": 2},
                {"text": "检查标识", "due": day(0), "count": 1},
            ],
        }
        form = {"details": json.dumps(details)}
        post(
            "/visits/1/inspect",
            code=400,
            data=form,
            files=[file, ("files", ("bad.jpg", b"bad")), file],
        )
        assert not state()["photos"] and not list(Path(temp + "/disk").rglob("*.jpg"))
        post("/visits/1/inspect", data=form, files=[file] * 3)
        assert c.put(api + "/plans/1", json={**plan, "projects": [3]}).status_code == 400
        post(
            "/visits/" + str(vid) + "/inspect",
            data={"details": json.dumps({**details, "issues": [], "no_issues": True})},
        )
        assert state()["issues"][0]["status"] == "已逾期"
        start.verify()
        storage.BACKUP = Path(temp) / "newDisk"
        start.verify()
        assert len(list(storage.BACKUP.rglob("*.jpg"))) == 3

        # Simulate the configured receiver, no requests leave this test.
        class Receiver:
            status = 204

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        with (
            patch.object(app, "WEBHOOK", "https://example.invalid/hook"),
            patch.object(app, "now") as now,
            patch("urllib.request.urlopen", return_value=Receiver()) as mock,
        ):
            now.return_value.hour = 10
            app.dispatch()
            app.dispatch()
            assert (
                mock.call_count == 1 and len(json.loads(mock.call_args.args[0].data)["issues"]) == 2
            )
        for i in [1, 2]:
            path = f"/issues/{i}"
            post(path + "/action", {"action": "催办", "note": "电话", "revision": 0})
            post(path + "/action", {"action": "通过", "revision": 0}, code=409)
            post(path + "/feedback", data={"day": day(-1), "note": "完成清洁"}, files=[file])
            assert state()["issues"][i - 1]["status"] == "待复核"
            if i == 1:
                post(path + "/action", {"action": "退回", "note": "补图", "revision": 1})
                post(path + "/feedback", data={"day": day(0), "note": "新图"}, files=[file])
                post(path + "/action", {"action": "通过", "revision": 1}, code=409)
            post(path + "/action", {"action": "通过", "revision": 2 if i == 1 else 1})
        excel = load_workbook(BytesIO(get("/export/xlsx").content))
        assert excel.worksheets[1]["B2"].data_type == "s"
        assert list(excel.worksheets[0].values)[-1] == ("总计", 2, 2, 0, 0, 0, 1, 1)
        word = Document(BytesIO(get("/export/docx").content))
        assert len(word.inline_shapes) == 5 and "新图" in word.tables[0].cell(1, 2).text
        with ZipFile(
            BytesIO(get("/export/zip?project=1&stage=整改后&start=" + day(0)).content)
        ) as z:
            assert len(z.namelist()) == 2
        with ZipFile(BytesIO(get("/export/backup").content)) as z:
            assert not z.testzip()
            for ph in json.loads(z.read("照片清单.json")):
                assert hashlib.sha256(z.read("photos/" + ph["path"])).hexdigest() == ph["digest"]
            z.extract("records.db", temp)
        with sqlite3.connect(temp + "/records.db") as db:
            assert db.execute("pragma integrity_check").fetchone()[0] == "ok"
            assert db.execute("select count(*) from photos").fetchone()[0] == 6
        db.close()
        assert len(get("/state").json()["photos"]) == 6
        print("All checks passed.")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check(temp)
