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
        group_path = f"/projects/{state()['visits'][0]['project']}/remind"
        msg = {"ids": [1, 2], "note": "电话催办"}
        original_count = len(state()["events"])
        post(group_path, {**msg, "ids": [1, 999999]}, 409)
        assert len(state()["events"]) == original_count
        assert post(group_path, msg)["count"] == 2
        assert {e["issue"] for e in state()["events"][-2:]} == {1, 2}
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
            assert mock.call_count == 1 and len(json.loads(mock.call_args.args[0].data)["issues"]) == 2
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
        with ZipFile(BytesIO(get("/export/zip?project=1&stage=整改后&start=" + day(0)).content)) as z:
            names_in_zip = z.namelist()
            assert len(names_in_zip) == 2 and "照片清单.json" in names_in_zip
            photo_entry = [n for n in names_in_zip if n != "照片清单.json"][0]
            p1name = next(p["name"] for p in state()["projects"] if p["id"] == 1)
            # 整改后照片也按“检查日期”（day(-6)）归档，而不是反馈日期 day(0)
            assert photo_entry.startswith(f"整改后/{day(-6)}/{app.zip_part(p1name)}/"), photo_entry
            assert z.read("照片清单.json")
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
        assert c.get("/ping").json()["ok"] is True

        # ---- project deletion, batch deletion and one-step completion ----
        added = post(
            "/projects", [{"name": "批量甲", "type": "其他"}, {"name": "批量乙", "type": "其他"}]
        )
        assert added["added"] == 2 and len(added["added_ids"]) == 2
        batch_ids = added["added_ids"]
        gone = post("/projects/delete", {"ids": batch_ids})
        assert gone["deleted"] == 2 and gone["removed"]["photos"] == 0
        assert all(p["name"] not in ("批量甲", "批量乙") for p in state()["projects"])
        assert c.delete(api + "/projects/2").json()["deleted"] == 1  # 未列入计划，可直接删除
        assert [v["project"] for v in state()["visits"]] == [1, 3]

        # project 1 already has a checked visit, issues and photos: refused without force
        refused = c.post(api + "/projects/delete", json={"ids": [1]})
        assert refused.status_code == 409 and len(state()["photos"]) == 6
        forced = post("/projects/delete", {"ids": [1], "force": True})
        assert forced["deleted"] == 1
        assert forced["removed"] == {
            "visits": 1,
            "checked": 1,
            "issues": 2,
            "photos": 6,
            "plans": 0,
            "files": 0,
        }
        st = state()
        assert [p["id"] for p in st["projects"]] == [3] and not st["issues"] and not st["photos"]
        assert [v["project"] for v in st["visits"]] == [3]
        assert list((Path(temp) / "app" / "work" / "photos").rglob("*.jpg"))
        assert list(storage.BACKUP.rglob("*.jpg"))
        # deleting the last project of a plan also removes the now empty plan
        forced = post("/projects/delete", {"ids": [3], "force": True})
        assert forced["removed"]["plans"] == 1 and not state()["plans"] and not state()["projects"]

        # one-step feedback: photos + note + finish=true closes the issue immediately
        only = post("/projects", [{"name": "一次办结项目", "type": "光伏"}])["added_ids"][0]
        plan2 = post(
            "/plans", {"title": "一次办结", "date": day(0), "inspector": "检查员", "projects": [only]}
        )
        vid2 = [v for v in state()["visits"] if v["plan"] == plan2["id"]][0]["id"]
        one = {
            "checked": day(0),
            "inspector": "检查员",
            "issues": [{"text": "标识缺失", "due": day(5), "count": 1}],
        }
        post(f"/visits/{vid2}/inspect", data={"details": json.dumps(one)}, files=[file])
        iid2 = state()["issues"][0]["id"]
        done = post(
            f"/issues/{iid2}/feedback",
            data={"day": day(0), "note": "已补贴标识", "finish": "1"},
            files=[file],
        )
        assert done["state"] == "已整改"
        closed = state()["issues"][0]
        assert closed["state"] == "已整改" and closed["closed"] == day(0) and closed["revision"] == 1
        actions = [e["action"] for e in state()["events"] if e["issue"] == iid2]
        assert actions == ["登记隐患", "提交整改反馈", "复核通过"]
        assert len(state()["photos"]) == 2

        # ---- 整改照片表（Word）版式：录入校验、未反馈、0 张照片、配置错误 ----
        import layout

        pref = post("/projects", [{"name": "照片表校验项目", "type": "光伏"}])["added_ids"][0]
        pl3 = post(
            "/plans",
            {"title": "照片表校验", "date": day(0), "inspector": "检查员", "projects": [pref]},
        )
        vid3 = [v for v in state()["visits"] if v["plan"] == pl3["id"]][0]["id"]
        long85 = "测" * 85
        assert layout.caption_lines("测" * 84, 6.55) == 6
        assert layout.caption_lines(long85, 6.55) == 7
        bad5 = {
            "checked": day(0),
            "inspector": "检查员",
            "issues": [{"text": "正常问题", "due": day(5), "count": 5}],
        }
        r = c.post(
            f"{api}/visits/{vid3}/inspect",
            data={"details": json.dumps(bad5)},
        )
        assert r.status_code == 400 and "最多 4 张" in r.json()["detail"]  # count 超出 0～4
        badlong = {
            "checked": day(0),
            "inspector": "检查员",
            "issues": [{"text": long85, "due": day(5), "count": 0}],
        }
        r = c.post(
            f"{api}/visits/{vid3}/inspect",
            data={"details": json.dumps(badlong)},
        )
        assert r.status_code == 400 and "最多 6 行" in r.json()["detail"]
        # 整改前 0 张照片允许提交
        ok0 = {
            "checked": day(0),
            "inspector": "检查员",
            "issues": [{"text": "未附照片的隐患", "due": day(5), "count": 0}],
        }
        post(f"/visits/{vid3}/inspect", data={"details": json.dumps(ok0)})
        iid3 = state()["issues"][-1]["id"]
        # 未反馈：整改后照片列只显示“未反馈”，无图片
        word0 = Document(BytesIO(get(f"/export/docx?issue={iid3}").content))
        assert len(word0.tables) == 1 and len(word0.tables[0].rows) == 2
        assert word0.tables[0].cell(1, 2).text.strip() == "未反馈"
        assert len(word0.inline_shapes) == 0
        # 反馈超过 4 张或题注超过 6 行被拒绝
        r = c.post(
            f"{api}/issues/{iid3}/feedback",
            data={"day": day(0), "note": "已整改"},
            files=[file] * 5,
        )
        assert r.status_code == 400
        r = c.post(
            f"{api}/issues/{iid3}/feedback",
            data={"day": day(0), "note": long85},
            files=[file],
        )
        assert r.status_code == 400 and "最多 6 行" in r.json()["detail"]
        post(f"/issues/{iid3}/feedback", data={"day": day(0), "note": "已整改"}, files=[file])
        word1 = Document(BytesIO(get(f"/export/docx?issue={iid3}").content))
        assert word1.tables[0].cell(1, 2).text.strip() == "已整改"
        assert len(word1.inline_shapes) == 1
        assert len(word1.tables[0].rows[1].cells) == 3
        # 配置错误返回中文说明
        r = c.get(f"{api}/export/docx?rows_per_page=0")
        assert r.status_code == 400 and "配置错误" in r.json()["detail"]
        r = c.get(f"{api}/export/docx?widths=4,10,4")
        assert r.status_code == 400 and "配置错误" in r.json()["detail"]
        r = c.get(f"{api}/export/docx?rows_per_page=4")
        assert r.status_code == 400 and "配置错误" in r.json()["detail"]

        # ---- 计划项目排序（新增/编辑/已检查保留）与多计划合并导出 ----
        order_ids = post(
            "/projects",
            [{"name": n, "type": "光伏"} for n in ("顺序甲", "顺序乙", "顺序丙")],
        )["added_ids"]
        pa = post(
            "/plans",
            {
                "title": "顺序计划A",
                "date": day(0),
                "inspector": "甲",
                "projects": [order_ids[2], order_ids[0], order_ids[1]],
            },
        )

        def plan_seq(pid):
            return [v["project"] for v in state()["visits"] if v["plan"] == pid]

        assert plan_seq(pa["id"]) == [order_ids[2], order_ids[0], order_ids[1]]
        edit_body = {"title": "顺序计划A", "date": day(0), "inspector": "甲", "note": "调整顺序"}
        r = c.put(
            f"{api}/plans/{pa['id']}",
            json={**edit_body, "projects": [order_ids[1], order_ids[2], order_ids[0]]},
        )
        assert r.status_code == 200
        assert plan_seq(pa["id"]) == [order_ids[1], order_ids[2], order_ids[0]]
        # 检查顺序计划A里的“顺序乙”后仍可将已检查项目换到其他位置，但不能移除
        vA = next(v for v in state()["visits"] if v["plan"] == pa["id"] and v["project"] == order_ids[1])
        post(
            f"/visits/{vA['id']}/inspect",
            data={
                "details": json.dumps(
                    {
                        "checked": day(0),
                        "inspector": "甲",
                        "issues": [{"text": "顺序计划A隐患", "due": day(5), "count": 1}],
                    }
                )
            },
            files=[file],
        )
        r = c.put(
            f"{api}/plans/{pa['id']}", json={**edit_body, "projects": [order_ids[0], order_ids[2]]}
        )
        assert r.status_code == 400 and "已检查的项目必须保留" in r.json()["detail"]
        r = c.put(
            f"{api}/plans/{pa['id']}",
            json={**edit_body, "projects": [order_ids[0], order_ids[2], order_ids[1]]},
        )
        assert r.status_code == 200 and plan_seq(pa["id"]) == [order_ids[0], order_ids[2], order_ids[1]]

        pB = post("/projects", [{"name": "合并计划乙项目", "type": "热泵"}])["added_ids"][0]
        pb = post("/plans", {"title": "顺序计划B", "date": day(0), "inspector": "乙", "projects": [pB]})
        vB = next(v for v in state()["visits"] if v["plan"] == pb["id"])
        post(
            f"/visits/{vB['id']}/inspect",
            data={
                "details": json.dumps(
                    {
                        "checked": day(0),
                        "inspector": "乙",
                        "issues": [{"text": "顺序计划B隐患", "due": day(5), "count": 1}],
                    }
                )
            },
            files=[file],
        )
        # 合并导出按请求中的计划顺序分段：先 B 后 A
        w_ba = Document(BytesIO(get(f"/export/docx?plans={pb['id']},{pa['id']}").content))
        assert len(w_ba.tables) == 1 and len(w_ba.tables[0].rows) == 3
        assert w_ba.tables[0].cell(1, 0).text.strip() == "合并计划乙项目"
        assert w_ba.tables[0].cell(2, 0).text.strip() == "顺序乙"
        w_ab = Document(BytesIO(get(f"/export/docx?plans={pa['id']},{pb['id']}").content))
        assert w_ab.tables[0].cell(1, 0).text.strip() == "顺序乙"
        assert w_ab.tables[0].cell(2, 0).text.strip() == "合并计划乙项目"
        assert len(Document(BytesIO(get(f"/export/docx?plan={pa['id']}").content)).tables[0].rows) == 2
        assert c.get(f"{api}/export/docx?plans=abc").status_code == 400
        # 合并导出到 Excel 同样按多计划筛选
        xl = load_workbook(BytesIO(get(f"/export/xlsx?plans={pa['id']},{pb['id']}").content))
        names_in_xl = [row[2] for row in list(xl["检查记录"].values)[1:]]
        assert names_in_xl == ["顺序甲", "顺序丙", "顺序乙", "合并计划乙项目"]

        # ---- 已完成检查隐患的整改前照片二次修改 ----
        iidB = next(i for i in state()["issues"] if i["text"] == "顺序计划B隐患")["id"]
        # 先完成反馈（已整改），仍可修改整改前照片
        post(
            f"/issues/{iidB}/feedback",
            data={"day": day(0), "note": "已完成整改", "finish": "1"},
            files=[file],
        )
        assert next(i for i in state()["issues"] if i["id"] == iidB)["state"] == "已整改"
        # 照片下载按“整改前/整改后 → 检查日期 → 项目名称 → 照片”分两个文件夹
        with ZipFile(BytesIO(get(f"/export/zip?issue={iidB}").content)) as z:
            entries = [n for n in z.namelist() if n != "照片清单.json"]
            assert {n.split("/")[0] for n in entries} == {"整改前", "整改后"}, entries
            assert any(n.startswith(f"整改前/{day(0)}/合并计划乙项目/") for n in entries), entries
            assert any(n.startswith(f"整改后/{day(0)}/合并计划乙项目/") for n in entries), entries
            assert all(len(n.split("/")) == 4 for n in entries), entries
            assert "照片清单.json" in z.namelist()
        before_old = [p for p in state()["photos"] if p["issue"] == iidB and p["stage"] == "整改前"]
        assert len(before_old) == 1
        old_paths = storage.paths("work", before_old[0]["path"])
        assert all(p.is_file() for p in old_paths)
        # 替换：保留 0 张，新增 2 张
        r = c.put(f"{api}/issues/{iidB}/before-photos", data={"keep": ""}, files=[file, file])
        assert r.status_code == 200 and r.json() == {"ok": True, "removed": 1, "added": 2, "count": 2}
        assert all(p.exists() for p in old_paths)
        before_now = [p for p in state()["photos"] if p["issue"] == iidB and p["stage"] == "整改前"]
        assert len(before_now) == 2 and all(
            all(p.is_file() for p in storage.paths("work", ph["path"])) for ph in before_now
        )
        # 再：保留 1 张 + 新增 3 张 = 4 张
        keep1 = before_now[0]["id"]
        r = c.put(f"{api}/issues/{iidB}/before-photos", data={"keep": str(keep1)}, files=[file] * 3)
        assert r.status_code == 200 and r.json()["count"] == 4 and r.json()["removed"] == 1
        before4 = [p for p in state()["photos"] if p["issue"] == iidB and p["stage"] == "整改前"]
        assert len(before4) == 4
        # 超过 4 张被拒绝；非法保留编号返回 409；格式错误返回 400
        r = c.put(
            f"{api}/issues/{iidB}/before-photos",
            data={"keep": ",".join(str(p["id"]) for p in before4)},
            files=[file],
        )
        assert r.status_code == 400 and "最多 4 张" in r.json()["detail"]
        r = c.put(f"{api}/issues/{iidB}/before-photos", data={"keep": "999999"}, files=[file])
        assert r.status_code == 409
        r = c.put(f"{api}/issues/{iidB}/before-photos", data={"keep": "x1"}, files=[])
        assert r.status_code == 400
        ev = [e for e in state()["events"] if e["issue"] == iidB]
        assert any(e["action"] == "修改整改前照片" for e in ev)

        # ---- 删除误录隐患（级联照片、事件、推送记录） ----
        all_paths = [
            storage.paths("work", ph["path"]) for ph in state()["photos"] if ph["issue"] == iidB
        ]
        pic_count = len(state()["photos"])
        gone = c.delete(f"{api}/issues/{iidB}")
        assert gone.status_code == 200 and gone.json()["ok"] is True and gone.json()["photos"] == 5
        assert gone.json()["files"] == 0
        st_after = state()
        assert all(i["id"] != iidB for i in st_after["issues"])
        assert not [p for p in st_after["photos"] if p["issue"] == iidB]
        assert len(st_after["photos"]) == pic_count - 5
        assert not [e for e in st_after["events"] if e["issue"] == iidB]
        assert all(p.exists() for pair in all_paths for p in pair)
        assert any(v["id"] == vB["id"] and v["checked"] for v in st_after["visits"])
        assert c.get(f"{api}/photos/{before4[0]['id']}").status_code == 404
        assert c.delete(f"{api}/issues/{iidB}").status_code == 404

        # ---- 删除检查计划（单个/批量、风险确认、级联检查记录与照片、项目保留） ----
        pX = post("/projects", [{"name": "删计划项目甲", "type": "光伏"}])["added_ids"][0]
        pY = post("/projects", [{"name": "删计划项目乙", "type": "热泵"}])["added_ids"][0]
        pl_empty = post(
            "/plans", {"title": "待删除空计划", "date": day(0), "inspector": "甲", "projects": [pX]}
        )
        r = c.delete(f"{api}/plans/{pl_empty['id']}")
        assert r.status_code == 200
        assert r.json()["removed"] == {
            "plans": 1,
            "visits": 1,
            "checked": 0,
            "issues": 0,
            "photos": 0,
            "files": 0,
        }
        assert all(l["id"] != pl_empty["id"] for l in state()["plans"])
        assert any(p["id"] == pX for p in state()["projects"])

        pl_risk = post(
            "/plans", {"title": "待删除有记录计划", "date": day(0), "inspector": "甲", "projects": [pY]}
        )
        vR = next(v for v in state()["visits"] if v["plan"] == pl_risk["id"])
        post(
            f"/visits/{vR['id']}/inspect",
            data={
                "details": json.dumps(
                    {
                        "checked": day(0),
                        "inspector": "甲",
                        "issues": [{"text": "删计划隐患", "due": day(5), "count": 1}],
                    }
                )
            },
            files=[file],
        )
        iidR = next(i["id"] for i in state()["issues"] if i["text"] == "删计划隐患")
        phR = next(p for p in state()["photos"] if p["issue"] == iidR)
        pathsR = storage.paths("work", phR["path"])
        assert all(p.is_file() for p in pathsR)
        r = c.delete(f"{api}/plans/{pl_risk['id']}")
        assert r.status_code == 409 and "force=true" in r.json()["detail"]
        assert any(l["id"] == pl_risk["id"] for l in state()["plans"])
        pl_extra = post(
            "/plans", {"title": "批量删除伴随计划", "date": day(0), "inspector": "甲", "projects": [pX]}
        )
        res = post("/plans/delete", {"ids": [pl_risk["id"], pl_extra["id"], 99999], "force": True})
        assert res["deleted"] == 2 and res["not_found"] == [99999]
        assert res["removed"] == {
            "plans": 2,
            "visits": 2,
            "checked": 1,
            "issues": 1,
            "photos": 1,
            "files": 0,
        }
        st = state()
        assert not any(l["id"] in (pl_risk["id"], pl_extra["id"]) for l in st["plans"])
        assert not any(i["id"] == iidR for i in st["issues"]) and not any(
            p["issue"] == iidR for p in st["photos"]
        )
        assert all(p.exists() for p in pathsR)
        assert any(p["id"] == pY for p in st["projects"]) and any(p["id"] == pX for p in st["projects"])
        assert c.delete(f"{api}/plans/99999").status_code == 404
        assert c.post(f"{api}/plans/delete", json={"ids": []}).status_code == 422
        batch = state()["recycled"][0]["id"]
        newplan = post("/plans", {"title": "新增", "date": day(0), "inspector": "甲", "projects": [pX]})
        post(f"/recycle/{batch}/restore", {})
        assert any(i["id"] == iidR for i in state()["issues"])
        assert any(l["id"] == newplan["id"] for l in state()["plans"])
        duplicate = post("/projects", [{"name": "批量甲", "type": "其他"}])["added_ids"][0]
        batch = state()["recycled"][-1]["id"]
        post(f"/recycle/{batch}/restore", {}, 409)
        assert not any(p["name"] == "批量乙" for p in state()["projects"])
        assert c.delete(f"{api}/projects/{duplicate}").status_code == 200
        post(f"/recycle/{batch}/restore", {})
        assert any(p["name"] == "批量乙" for p in state()["projects"])
        print("All checks passed.")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check(temp)
