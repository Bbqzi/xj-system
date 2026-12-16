import asyncio
import json
import logging
import os
import secrets
import tempfile
import urllib.request
import zipfile
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.background import BackgroundTask

import reports
from storage import (
    DATA,
    ROOT,
    connect,
    fail,
    init,
    load_image,
    log,
    now,
    read_photo,
    record,
    rows,
    shrink,
    snapshot,
    today,
    write_photo,
)

KEY = os.getenv("INSPECT_KEY", "")
WEBHOOK = os.getenv("INSPECT_WEBHOOK", "")
Space = Literal["work", "demo"]


def dispatch():
    if not WEBHOOK.startswith("https://") or now().hour < 9:
        return
    with connect("work") as (db, _):
        due = rows(
            db,
            """SELECT i.id,i.text,i.due,p.name,p.contact,p.phone FROM issues i
            JOIN visits v ON v.id=i.visit JOIN projects p ON p.id=v.project
            WHERE i.state='待整改' AND i.due<=? AND i.id NOT IN (SELECT issue FROM deliveries WHERE day=?)""",
            today(),
            today(),
        )
    if not due:
        return
    payload = {"event": "inspection.due", "date": today(), "issues": due}
    req = urllib.request.Request(
        WEBHOOK,
        json.dumps(payload, ensure_ascii=False).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        if 200 <= resp.status < 300:
            with connect("work", True) as (db, _):
                for i in due:
                    db.execute(
                        "INSERT OR IGNORE INTO deliveries VALUES(?,?)", (i["id"], payload["date"])
                    )
                    log(db, i["id"], "已推送到期提醒", "Webhook 接口已接收")


async def reminders():
    while True:
        try:
            await asyncio.to_thread(dispatch)
        except Exception:
            logging.warning("到期推送未成功，将在 15 分钟后重试")
        await asyncio.sleep(900)


@asynccontextmanager
async def lifespan(app):
    init()
    task = asyncio.create_task(reminders())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="巡检通 API", version="1.0", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def protect(req: Request, call_next):
    path = req.url.path
    if path.startswith("/api/") or path == "/openapi.json":
        bearer = req.headers.get("authorization", "").removeprefix("Bearer ")
        auth = bool(KEY and secrets.compare_digest(bearer.encode(), KEY.encode()))
        if (
            KEY
            and not auth
            and not secrets.compare_digest(
                req.cookies.get("inspection", "").encode(), SESSION.encode()
            )
        ):
            return JSONResponse({"detail": "请先输入访问密钥"}, 401)
        if req.method != "GET" and not auth and req.headers.get("X-Inspect") != "1":
            return JSONResponse({"detail": "请使用 X-Inspect: 1 请求头"}, 403)
    response = await call_next(req)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cache-Control"] = (
        "no-store" if not path.startswith("/static/") else "no-cache"
    )
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response


SESSION = secrets.token_hex(32)


@app.post("/login")
def login(key: str = Form()):
    if not KEY or not secrets.compare_digest(key.encode(), KEY.encode()):
        fail("访问密钥错误", 401)
    resp = JSONResponse({"ok": True})
    resp.set_cookie("inspection", SESSION, httponly=True, samesite="strict")
    return resp


@app.exception_handler(RequestValidationError)
async def invalid(req, e):
    return JSONResponse({"detail": "请检查必填项、日期和字段长度是否正确"}, 422)


@app.exception_handler(OSError)
async def diskerr(req, e):
    logging.exception("读写失败")
    return JSONResponse({"detail": "文件读写失败，请检查数据及备份目录的空间和权限，再重试"}, 500)


@app.get("/")
def home():
    return FileResponse(ROOT / "static/index.html")


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/api/{space}/state")
def overview(space: Space):
    with connect(space) as (db, _):
        data = snapshot(db)
        data.update(
            webhook=WEBHOOK.startswith("https://") and space == "work",
            secure=bool(KEY),
            external=space == "work" and bool(os.getenv("INSPECT_BACKUP")),
        )
        return data


class Model(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Project(Model):
    name: str = Field(min_length=1, max_length=300)
    type: Literal["光伏", "热泵", "其他"]
    address: str = ""
    contact: str = ""
    phone: str = ""
    extra: dict[str, str] = Field(default_factory=dict)


def values(p):
    return p.name, p.type, p.address, p.contact, p.phone, json.dumps(p.extra, ensure_ascii=False)


@app.post("/api/{space}/projects")
def add_projects(space: Space, items: list[Project]):
    if not 1 <= len(items) <= 5000:
        fail("请选择 1 到 5000 个项目")
    with connect(space, True) as (db, _):
        count = 0
        for p in items:
            count += db.execute(
                "INSERT OR IGNORE INTO projects(name,type,address,contact,phone,extra) VALUES(?,?,?,?,?,?)",
                values(p),
            ).rowcount
        return {"added": count, "skipped": len(items) - count}


@app.put("/api/{space}/projects/{pid}")
def edit_project(space: Space, pid: int, p: Project):
    with connect(space, True) as (db, _):
        record(db, "projects", pid)
        if rows(db, "SELECT id FROM projects WHERE name=? AND id!=?", p.name, pid):
            fail("项目名称已存在")
        db.execute(
            "UPDATE projects SET name=?,type=?,address=?,contact=?,phone=?,extra=? WHERE id=?",
            (*values(p), pid),
        )
    return {"ok": True}


@app.post("/api/{space}/preview")
def preview_import(space: Space, file: UploadFile):
    data = file.file.read(16 * 1024**2)
    if len(data) >= 16 * 1024**2:
        fail("请上传小于 16 MB 的表格")
    try:
        result = reports.parse(data, file.filename or "")
    except HTTPException:
        raise
    except Exception:
        fail("无法解析表格，请用 WPS 另存为 .xlsx 后重试")
    with connect(space) as (db, _):
        names = {r["name"] for r in rows(db, "SELECT name FROM projects")}
        result["skipped"] = len([p for p in result["items"] if p["name"] in names])
        result["items"] = [p for p in result["items"] if p["name"] not in names]
    return result


class Plan(Model):
    title: str = Field(min_length=1, max_length=150)
    date: str
    inspector: str = Field(min_length=1, max_length=60)
    note: str = ""
    projects: list[int] = Field(min_length=1, max_length=5000)


def checkday(d):
    try:
        if date.fromisoformat(d).isoformat() != d:
            raise ValueError
    except ValueError:
        fail("日期格式应为 YYYY-MM-DD")


@app.post("/api/{space}/plans")
def add_plan(space: Space, p: Plan):
    checkday(p.date)
    with connect(space, True) as (db, _):
        known = {r[0] for r in db.execute("SELECT id FROM projects")}
        if not known.issuperset(p.projects):
            fail("所选项目不存在")
        pid = db.execute(
            "INSERT INTO plans(title,date,inspector,note) VALUES(?,?,?,?)",
            (p.title, p.date, p.inspector, p.note),
        ).lastrowid
        db.executemany(
            "INSERT INTO visits(plan,project,inspector) VALUES(?,?,?)",
            [(pid, i, p.inspector) for i in dict.fromkeys(p.projects)],
        )
        return {"id": pid}


@app.put("/api/{space}/plans/{pid}")
def edit_plan(space: Space, pid: int, p: Plan):
    checkday(p.date)
    with connect(space, True) as (db, _):
        record(db, "plans", pid)
        current = rows(db, "SELECT project,checked FROM visits WHERE plan=?", pid)
        keep = set(p.projects)
        if not keep.issubset({r[0] for r in db.execute("SELECT id FROM projects")}):
            fail("所选项目不存在")
        for v in current:
            if v["checked"] and v["project"] not in keep:
                fail("已检查的项目必须保留在原计划中")
        db.execute(
            "UPDATE plans SET title=?,date=?,inspector=?,note=? WHERE id=?",
            (p.title, p.date, p.inspector, p.note, pid),
        )
        for v in current:
            if v["project"] not in keep:
                db.execute(
                    "DELETE FROM visits WHERE plan=? AND project=? AND checked IS NULL",
                    (pid, v["project"]),
                )
        db.execute(
            "UPDATE visits SET inspector=? WHERE plan=? AND checked IS NULL", (p.inspector, pid)
        )
        db.executemany(
            "INSERT OR IGNORE INTO visits(plan,project,inspector) VALUES(?,?,?)",
            [(pid, i, p.inspector) for i in dict.fromkeys(p.projects)],
        )
        return {"id": pid}


class Finding(Model):
    text: str = Field(min_length=1, max_length=2000)
    due: str
    count: int = Field(ge=1, le=12)


class Check(Model):
    checked: str
    inspector: str = Field(min_length=1, max_length=60)
    training: str = ""
    duty: str = ""
    note: str = ""
    issues: list[Finding]
    no_issues: bool = False


@app.post("/api/{space}/visits/{vid}/inspect")
def inspect(
    space: Space, vid: int, details: str = Form(), files: list[UploadFile] = File(default=[])
):
    """details 为检查信息 JSON 字符串。files 按隐患顺序依次上传，每项 count 为其照片数。"""
    try:
        c = Check.model_validate_json(details)
    except ValidationError:
        fail("请检查问题描述、检查人和照片数量，每项需 1 至 12 张照片")
    checkday(c.checked)
    if c.checked > today():
        fail("检查日期不能晚于今天")
    if not c.issues and not c.no_issues:
        fail("请填写问题或确认未发现隐患")
    if sum(i.count for i in c.issues) != len(files):
        fail("请为每条隐患添加整改前照片")
    for i in c.issues:
        checkday(i.due)
        if i.due < c.checked:
            fail("整改期限不能早于检查日期")
    with connect(space, True) as (db, made):
        visit = record(db, "visits", vid)
        if visit["checked"]:
            fail("该项目已提交检查，请刷新", 409)
        p = record(db, "projects", visit["project"])
        db.execute(
            "UPDATE visits SET checked=?,inspector=?,training=?,duty=?,note=? WHERE id=?",
            (c.checked, c.inspector, c.training, c.duty, c.note, vid),
        )
        pos = 0
        for i in c.issues:
            iid = db.execute(
                "INSERT INTO issues(visit,text,due) VALUES(?,?,?)", (vid, i.text, i.due)
            ).lastrowid
            log(db, iid, "登记隐患", i.text)
            for file in files[pos : pos + i.count]:
                write_photo(db, space, made, p, iid, "整改前", c.checked, 0, *load_image(file))
            pos += i.count
        return {"count": len(c.issues)}


@app.post("/api/{space}/issues/{iid}/feedback")
def feedback(
    space: Space, iid: int, note: str = Form(), day: str = Form(), files: list[UploadFile] = File()
):
    checkday(day)
    if not note.strip() or not 1 <= len(files) <= 12:
        fail("请填写整改说明并上传 1 至 12 张照片")
    with connect(space, True) as (db, made):
        i = record(db, "issues", iid)
        if i["state"] != "待整改":
            fail("记录状态已更新，请刷新", 409)
        v = record(db, "visits", i["visit"])
        if not v["checked"] <= day <= today():
            fail("反馈日期应在检查日至今天之间")
        p = record(db, "projects", v["project"])
        for file in files:
            write_photo(
                db, space, made, p, iid, "整改后", day, i["revision"] + 1, *load_image(file)
            )
        db.execute(
            "UPDATE issues SET state='待复核',feedback=?,received=?,revision=revision+1 WHERE id=?",
            (note.strip(), day, iid),
        )
        log(db, iid, "提交整改反馈", note.strip())
    return {"ok": True}


class Action(Model):
    action: Literal["通过", "退回", "催办", "修改"]
    note: str = ""
    due: str = ""
    revision: int


@app.post("/api/{space}/issues/{iid}/action")
def action(space: Space, iid: int, body: Action):
    with connect(space, True) as (db, _):
        i = record(db, "issues", iid)
        review = body.action in ("通过", "退回")
        if i["revision"] != body.revision or i["state"] != ("待复核" if review else "待整改"):
            fail("状态已变化，请刷新后重试", 409)
        note = body.note
        if body.action == "通过":
            db.execute("UPDATE issues SET state='已整改',closed=? WHERE id=?", (today(), iid))
            label = "复核通过"
        elif body.action == "退回":
            if not note:
                fail("请说明需要补充的内容")
            db.execute("UPDATE issues SET state='待整改' WHERE id=?", (iid,))
            label = "复核退回"
        elif body.action == "修改":
            checkday(body.due)
            if body.due < record(db, "visits", i["visit"])["checked"] or not note:
                fail("请填写问题描述及有效的期限")
            db.execute("UPDATE issues SET text=?,due=? WHERE id=?", (note, body.due, iid))
            label = "更新隐患"
            note = f"{i['text']}（{i['due']}） → {note}（{body.due}）"
        else:
            label = "登记催办"
        log(db, iid, label, note)
    return {"ok": True}


@app.get("/api/{space}/photos/{fid}")
def get_photo(space: Space, fid: int, thumb: bool = False, download: bool = False):
    with connect(space) as (db, _):
        ph = record(db, "photos", fid)
    path = read_photo(space, ph)
    if thumb:
        return Response(shrink(path, 360).getvalue(), media_type="image/jpeg")
    return FileResponse(path, filename=path.name if download else None)


def attachment(content, name):
    return Response(
        content,
        media_type="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename*=UTF-8''" + quote(name)},
    )


@app.get("/api/{space}/export/{format}")
def export(
    space: Space,
    format: Literal["xlsx", "docx", "template", "zip", "backup"],
    project: int = 0,
    plan: int = 0,
    start: str = "",
    end: str = "",
    kind: str = "",
    stage: str = "",
    issue: int = 0,
    search: str = "",
):
    if start and end and end < start:
        fail("结束日期不能早于起始日期")
    if format == "template":
        return attachment(reports.template(), "项目导入模板.xlsx")
    with connect(space) as (db, _):
        data = snapshot(db)
    prefix = ("示例_" if space == "demo" else "") + today() + "_"
    q = dict(project=project, plan=plan, start=start, end=end, kind=kind, issue=issue)
    if format == "xlsx":
        return attachment(reports.workbook(data, **q), prefix + "巡检整改台账.xlsx")
    if format == "docx":
        return attachment(reports.document(space, data, **q), prefix + "整改照片对照表.docx")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as f:
            target = Path(f.name)
        try:
            with zipfile.ZipFile(target, "w", allowZip64=True) as z:
                if format == "backup":
                    import sqlite3

                    src = sqlite3.connect(DATA / space / "records.db")
                    dst = sqlite3.connect(Path(tmp) / "records.db")
                    try:
                        src.backup(dst)
                        dst.row_factory = sqlite3.Row
                        data = snapshot(dst)
                    finally:
                        dst.close()
                        src.close()
                    z.write(Path(tmp) / "records.db", "records.db")
                    pics = data["photos"]
                else:
                    ids = reports.scope(data, project, plan, kind=kind, issue=issue)[3]
                    selected = {
                        p["id"]
                        for p in data["projects"]
                        if search.strip().lower()
                        in " ".join(
                            [
                                p["name"],
                                p["address"],
                                p["contact"],
                                p["phone"],
                                *p["extra"].values(),
                            ]
                        ).lower()
                    }
                    pics = [
                        p
                        for p in data["photos"]
                        if p["project"] in selected
                        and p["issue"] in ids
                        and (not start or p["day"] >= start)
                        and (not end or p["day"] <= end)
                        and (not stage or p["stage"] == stage)
                    ]
                    if not pics:
                        fail("所选条件下没有照片")
                for ph in pics:
                    z.write(
                        read_photo(space, ph),
                        ("photos/" if format == "backup" else "") + ph["path"],
                    )
                issues = {i["id"]: i for i in data["issues"]}
                names = {p["id"]: p["name"] for p in data["projects"]}
                feedback = {}
                for event in data["events"]:
                    if event["action"] == "提交整改反馈":
                        feedback.setdefault(event["issue"], []).append(event["note"])
                for photo in pics:
                    i = issues[photo["issue"]]
                    photo.update(
                        项目名称=names[photo["project"]],
                        问题=i["text"],
                        状态=i["status"],
                        整改说明=feedback[i["id"]][photo["revision"] - 1]
                        if photo["revision"]
                        else "",
                    )
                z.writestr("照片清单.json", json.dumps(pics, ensure_ascii=False, indent=2).encode())
            return FileResponse(
                target,
                filename=prefix + ("完整备份" if format == "backup" else "项目照片") + ".zip",
                background=BackgroundTask(target.unlink, missing_ok=True),
            )
        except Exception:
            target.unlink(missing_ok=True)
            raise


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.getenv("INSPECT_HOST", "127.0.0.1"),
        port=int(os.getenv("INSPECT_PORT", "3000")),
    )
