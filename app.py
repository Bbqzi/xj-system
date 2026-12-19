import asyncio
import json
import logging
import os
import re
import secrets
import sqlite3
import tempfile
import threading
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

import management
import wireless
import layout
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
    archive,
    restore_batch,
    rows,
    shrink,
    snapshot,
    today,
    write_photo,
)

KEY = os.getenv("INSPECT_KEY", "")
WEBHOOK = os.getenv("INSPECT_WEBHOOK", "")
Space = Literal["work", "demo"]
# 由 start.py 注入 uvicorn.Server，供 /api/shutdown 请求退出后台服务。
STATE = {"server": None}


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
    schedule_task=asyncio.create_task(management.schedule())
    task = asyncio.create_task(reminders())
    try:
        yield
    finally:
        task.cancel()
        schedule_task.cancel()
        management.pairing.stop()


app = FastAPI(title="新能源检查工作台 API", version="2.2.0", lifespan=lifespan, docs_url=None, redoc_url=None)


app.include_router(management.router)

@app.middleware("http")
async def protect(req: Request, call_next):
    path = req.url.path
    if path.startswith("/api/") or path == "/openapi.json":
        bearer = req.headers.get("authorization", "").removeprefix("Bearer ")
        auth = bool(KEY and secrets.compare_digest(bearer.encode(), KEY.encode()))
        if (
            KEY
            and not auth
            and not secrets.compare_digest(req.cookies.get("inspection", "").encode(), SESSION.encode())
        ):
            return JSONResponse({"detail": "请先输入访问密钥"}, 401)
        if req.method != "GET" and not auth and req.headers.get("X-Inspect") != "1":
            return JSONResponse({"detail": "请使用 X-Inspect: 1 请求头"}, 403)
    response = await call_next(req)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cache-Control"] = "no-store" if not path.startswith("/static/") else "no-cache"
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


@app.exception_handler(sqlite3.OperationalError)
async def dberr(req, e):
    logging.exception("数据库操作失败")
    if "locked" in str(e).lower() or "busy" in str(e).lower():
        return JSONResponse({"detail": "系统正在保存其他数据，请等几秒后再试一次"}, 503)
    return JSONResponse({"detail": "数据库读写失败，本次操作没有保存，请重试"}, 500)


@app.exception_handler(Exception)
async def crashed(req, e):
    logging.exception("接口处理失败 %s %s", req.method, req.url.path)
    return JSONResponse(
        {
            "detail": "服务处理本次操作时出错，操作没有保存。请重试；若反复出现，请把报错信息（后台运行时见 data\\logs\\server.log）发给维护人员。"
        },
        500,
    )


@app.get("/ping")
def ping():
    """Lightweight check used by the page to tell a dropped connection from a busy one."""
    return {"ok": True, "time": now().strftime("%H:%M:%S")}


@app.post("/api/shutdown")
def shutdown():
    """Stop the locally launched service after this response has been sent."""
    server = STATE.get("server")
    if server is None:
        fail("当前服务不是由启动脚本运行的，请在运行窗口按 Ctrl+C 停止", 409)
    threading.Timer(0.3, setattr, (server, "should_exit", True)).start()
    return {"ok": True}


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


@app.post("/api/{space}/recycle/{batch}/restore")
def restore(space: Space, batch: int):
    with connect(space, True) as (db, _):
        restore_batch(db, space, batch)
    return {"ok": True}


class ContactLog(Model):
    ids: list[int] = Field(min_length=1, max_length=5000)
    note: str = Field(min_length=1)


@app.post("/api/{space}/projects/{pid}/remind")
def remind_project(space: Space, pid: int, body: ContactLog):
    with connect(space, True) as (db, _):
        ids = set(body.ids)
        pending = {
            r[0]
            for r in db.execute(
                "SELECT i.id FROM issues i JOIN visits v ON i.visit=v.id WHERE v.project=? AND i.state='待整改'",
                (pid,),
            )
        }
        if not ids.issubset(pending):
            fail("待办状态已变化，请刷新后再登记", 409)
        for iid in ids:
            log(db, iid, "登记催办", body.note)
    return {"count": len(ids)}


class Project(Model):
    name: str = Field(min_length=1, max_length=300)
    type: str = Field(min_length=1, max_length=300)
    target: int | None = Field(default=None, strict=True, ge=0, le=2147483647)
    year: str | None = None
    address: str = ""
    contact: str = ""
    phone: str = ""
    extra: dict[str, str] = Field(default_factory=dict)


class AnnualPlan(Model):
    ids: list[int] = Field(min_length=1, max_length=5000)
    year: str
    target: int = Field(strict=True, ge=0, le=2147483647)


def set_target(db, pid, body):
    if body.target is None:
        return
    year = today()[:4]
    if body.year != year:
        fail("年度已切换，请刷新后再设置", 409)
    annual = json.loads(record(db, "projects", pid)["annual"])
    annual[year] = body.target
    db.execute("UPDATE projects SET annual=? WHERE id=?", (json.dumps(annual), pid))


@app.post("/api/{space}/annual")
def batch_annual(space: Space, body: AnnualPlan):
    ids = set(body.ids)
    with connect(space, True) as (db, _):
        for pid in ids:
            set_target(db, pid, body)
    return {"count": len(ids)}


def values(p):
    if p.type in ("全部类型", "全部项目", "总计", "自定义"):
        fail("请填写具体项目类型，避开系统筛选和汇总名称")
    return p.name, p.type, p.address, p.contact, p.phone, json.dumps(p.extra, ensure_ascii=False)


@app.post("/api/{space}/projects")
def add_projects(space: Space, items: list[Project]):
    if not 1 <= len(items) <= 5000:
        fail("请选择 1 到 5000 个项目")
    with connect(space, True) as (db, _):
        added = []
        for p in items:
            cur = db.execute(
                "INSERT OR IGNORE INTO projects(id,name,type,address,contact,phone,extra) VALUES((SELECT max(coalesce((SELECT max(id) FROM projects),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='projects'),0))+1),?,?,?,?,?,?)",
                values(p),
            )
            if cur.rowcount:
                set_target(db, cur.lastrowid, p)
                added.append(cur.lastrowid)
        return {"added": len(added), "skipped": len(items) - len(added), "added_ids": added}


class DeleteProjects(Model):
    ids: list[int] = Field(min_length=1, max_length=5000)
    force: bool = False


def remove_projects(space, ids, force):
    """Delete projects. Projects that already have plans, checks, issues or photos need force=true."""
    ids = list(dict.fromkeys(ids))
    with connect(space, True) as (db, _):
        marks = ",".join("?" * len(ids))
        found = [r["id"] for r in rows(db, f"SELECT id FROM projects WHERE id IN ({marks})", *ids)]
        if not found:
            fail("项目不存在或已被删除，请刷新页面", 404)
        fm = ",".join("?" * len(found))
        visits = rows(db, f"SELECT id,plan,project,checked FROM visits WHERE project IN ({fm})", *found)
        vids = [v["id"] for v in visits]
        issues = []
        if vids:
            vm = ",".join("?" * len(vids))
            issues = rows(db, f"SELECT id FROM issues WHERE visit IN ({vm})", *vids)
        iids = [i["id"] for i in issues]
        photos = []
        if iids:
            im = ",".join("?" * len(iids))
            photos = rows(db, f"SELECT id,path FROM photos WHERE issue IN ({im})", *iids)
        checked = sum(1 for v in visits if v["checked"])
        project_set = set(found)
        marked = {v["project"] for v in visits}
        if visits and not force:
            fail(
                f"所选项目中有 {len(marked)} 个已有检查计划或检查记录（涉及 {len(visits)} 条计划项目、{checked} 次检查、{len(iids)} 条隐患、{len(photos)} 张照片）。"
                "如确认删除，请一并确认清除这些检查记录和照片；只想清理未使用的项目时，请取消勾选这些项目。",
                409,
            )
        empty_plans = []
        for pid in {v["plan"] for v in visits}:
            left = db.execute(
                f"SELECT COUNT(*) FROM visits WHERE plan=? AND project NOT IN ({fm})", (pid, *found)
            ).fetchone()[0]
            if not left:
                empty_plans.append(pid)
        archive(
            db,
            projects=found,
            plans=empty_plans,
            visits=vids,
            issues=iids,
            photos=[ph["id"] for ph in photos],
        )
        if iids:
            im = ",".join("?" * len(iids))
            db.execute(f"DELETE FROM deliveries WHERE issue IN ({im})", iids)
            db.execute(f"DELETE FROM events WHERE issue IN ({im})", iids)
            db.execute(f"DELETE FROM photos WHERE issue IN ({im})", iids)
            db.execute(f"DELETE FROM issues WHERE id IN ({im})", iids)
        if vids:
            vm = ",".join("?" * len(vids))
            db.execute(f"DELETE FROM visits WHERE id IN ({vm})", vids)
        if empty_plans:
            em = ",".join("?" * len(empty_plans))
            db.execute(f"DELETE FROM plans WHERE id IN ({em})", empty_plans)
        db.execute(f"DELETE FROM projects WHERE id IN ({fm})", found)
    files = 0  # Original files remain available for restoration.
    return {
        "deleted": len(found),
        "not_found": [i for i in ids if i not in project_set],
        "removed": {
            "visits": len(vids),
            "checked": checked,
            "issues": len(iids),
            "photos": len(photos),
            "plans": len(empty_plans),
            "files": files,
        },
    }


@app.delete("/api/{space}/projects/{pid}")
def delete_project(space: Space, pid: int):
    """Single delete for API callers. Projects with inspection records are refused here."""
    return remove_projects(space, [pid], False)


@app.post("/api/{space}/projects/delete")
def delete_projects(space: Space, body: DeleteProjects):
    return remove_projects(space, body.ids, body.force)


@app.put("/api/{space}/projects/{pid}")
def edit_project(space: Space, pid: int, p: Project):
    with connect(space, True) as (db, _):
        record(db, "projects", pid)
        set_target(db, pid, p)
        if rows(db, "SELECT id FROM projects WHERE name=? AND id!=?", p.name, pid):
            fail("项目名称已存在")
        db.execute(
            "UPDATE projects SET last_custom=CASE WHEN type IN ('光伏','热泵') THEN last_custom ELSE type END,name=?,type=?,address=?,contact=?,phone=?,extra=? WHERE id=?",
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
    order = list(dict.fromkeys(p.projects))
    with connect(space, True) as (db, _):
        known = {r[0] for r in db.execute("SELECT id FROM projects")}
        if not known.issuperset(order):
            fail("所选项目不存在")
        pid = db.execute(
            "INSERT INTO plans(id,title,date,inspector,note) VALUES((SELECT max(coalesce((SELECT max(id) FROM plans),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='plans'),0))+1),?,?,?,?)",
            (p.title, p.date, p.inspector, p.note),
        ).lastrowid
        db.executemany(
            "INSERT INTO visits(plan,project,inspector,position) VALUES(?,?,?,?)",
            [(pid, i, p.inspector, pos) for pos, i in enumerate(order, 1)],
        )
        return {"id": pid}


@app.put("/api/{space}/plans/{pid}")
def edit_plan(space: Space, pid: int, p: Plan):
    checkday(p.date)
    order = list(dict.fromkeys(p.projects))
    with connect(space, True) as (db, _):
        record(db, "plans", pid)
        current = {
            r["project"]: r for r in rows(db, "SELECT project,checked FROM visits WHERE plan=?", pid)
        }
        keep = set(order)
        if not keep.issubset({r[0] for r in db.execute("SELECT id FROM projects")}):
            fail("所选项目不存在")
        for proj, v in current.items():
            if v["checked"] and proj not in keep:
                fail("已检查的项目必须保留在原计划中")
            if proj not in keep:
                db.execute(
                    "DELETE FROM visits WHERE plan=? AND project=? AND checked IS NULL",
                    (pid, proj),
                )
        db.execute(
            "UPDATE plans SET title=?,date=?,inspector=?,note=? WHERE id=?",
            (p.title, p.date, p.inspector, p.note, pid),
        )
        # 按提交顺序重写 position；已检查项目保留原检查数据和实际检查人。
        for pos, proj in enumerate(order, 1):
            if proj in current:
                if current[proj]["checked"] is None:
                    db.execute(
                        "UPDATE visits SET position=?,inspector=? WHERE plan=? AND project=?",
                        (pos, p.inspector, pid, proj),
                    )
                else:
                    db.execute(
                        "UPDATE visits SET position=? WHERE plan=? AND project=?",
                        (pos, pid, proj),
                    )
            else:
                db.execute(
                    "INSERT INTO visits(plan,project,inspector,position) VALUES(?,?,?,?)",
                    (pid, proj, p.inspector, pos),
                )
        return {"id": pid}


class DeletePlans(Model):
    ids: list[int] = Field(min_length=1, max_length=1000)
    force: bool = False


def remove_plans(space, ids, force=False):
    """删除检查计划；涉及已检查记录、隐患或照片时须 force=true，项目台账本身保留。"""
    ids = list(dict.fromkeys(ids))
    with connect(space, True) as (db, _):
        marks = ",".join("?" * len(ids))
        found = [r["id"] for r in rows(db, f"SELECT id FROM plans WHERE id IN ({marks})", *ids)]
        if not found:
            fail("检查计划不存在或已被删除，请刷新页面", 404)
        fm = ",".join("?" * len(found))
        visits = rows(db, f"SELECT id,checked FROM visits WHERE plan IN ({fm})", *found)
        vids = [v["id"] for v in visits]
        issues = []
        if vids:
            vm = ",".join("?" * len(vids))
            issues = rows(db, f"SELECT id FROM issues WHERE visit IN ({vm})", *vids)
        iids = [i["id"] for i in issues]
        photos = []
        if iids:
            im = ",".join("?" * len(iids))
            photos = rows(db, f"SELECT id,path FROM photos WHERE issue IN ({im})", *iids)
        checked = sum(1 for v in visits if v["checked"])
        if not force and (checked or iids or photos):
            fail(
                f"所选检查计划已有 {checked} 次已检查记录、{len(iids)} 条隐患、{len(photos)} 张照片。"
                "如确认删除计划并一并清除这些检查记录和照片，请传 force=true。",
                409,
            )
        archive(db, plans=found, visits=vids, issues=iids, photos=[ph["id"] for ph in photos])
        if iids:
            im = ",".join("?" * len(iids))
            db.execute(f"DELETE FROM deliveries WHERE issue IN ({im})", iids)
            db.execute(f"DELETE FROM events WHERE issue IN ({im})", iids)
            db.execute(f"DELETE FROM photos WHERE issue IN ({im})", iids)
            db.execute(f"DELETE FROM issues WHERE id IN ({im})", iids)
        if vids:
            vm = ",".join("?" * len(vids))
            db.execute(f"DELETE FROM visits WHERE id IN ({vm})", vids)
        db.execute(f"DELETE FROM plans WHERE id IN ({fm})", found)
    files = 0  # Original files remain available for restoration.
    return {
        "ok": True,
        "deleted": len(found),
        "not_found": [i for i in ids if i not in set(found)],
        "removed": {
            "plans": len(found),
            "visits": len(vids),
            "checked": checked,
            "issues": len(iids),
            "photos": len(photos),
            "files": files,
        },
    }


@app.delete("/api/{space}/plans/{pid}")
def delete_plan(space: Space, pid: int):
    return remove_plans(space, [pid], False)


@app.post("/api/{space}/plans/delete")
def delete_plans(space: Space, body: DeletePlans):
    return remove_plans(space, body.ids, body.force)


class Finding(Model):
    text: str = Field(min_length=1, max_length=2000)
    due: str
    count: int = Field(ge=0, le=4)


class Check(Model):
    checked: str
    inspector: str = Field(min_length=1, max_length=60)
    training: str = ""
    duty: str = ""
    note: str = ""
    issues: list[Finding]
    no_issues: bool = False


def validate_check(c, nfiles):
    checkday(c.checked)
    if c.checked > today():
        fail("检查日期不能晚于今天")
    if not c.issues and not c.no_issues:
        fail("请填写问题或确认未发现隐患")
    if sum(i.count for i in c.issues) != nfiles:
        fail("上传的整改前照片数量与填写不一致，请重新选择照片")
    for n, i in enumerate(c.issues, 1):
        checkday(i.due)
        if i.due < c.checked:
            fail("整改期限不能早于检查日期")
        try:
            layout.check_entry_input(problem_text=i.text, before_count=i.count)
        except layout.LayoutError as e:
            fail(f"第 {n} 条隐患：{e}")


@app.get("/api/{space}/field")
def field_catalog(space: Space):
    from field_transfer import catalog
    return catalog(space)


@app.post("/api/{space}/field")
def field_import(space: Space, file: UploadFile, commit: bool = Form(False),
                 mapping: str = Form("{}"), skip: str = Form("[]")):
    from field_transfer import transfer
    return transfer(space, file, commit, mapping, skip, Check, validate_check)


@app.post("/api/{space}/visits/{vid}/inspect")
def inspect(space: Space, vid: int, details: str = Form(), files: list[UploadFile] = File(default=[])):
    """details 为检查信息 JSON 字符串。files 按隐患顺序依次上传，每项 count 为其照片数。"""
    try:
        c = Check.model_validate_json(details)
    except ValidationError:
        fail("请检查问题描述、检查人和照片数量，每条隐患最多 4 张整改前照片")
    validate_check(c, len(files))
    # Check the pictures before taking the database write lock, so other saves are not kept waiting.
    images = [load_image(file) for file in files]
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
                "INSERT INTO issues(id,visit,text,due) VALUES((SELECT max(coalesce((SELECT max(id) FROM issues),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='issues'),0))+1),?,?,?)",
                (vid, i.text, i.due),
            ).lastrowid
            log(db, iid, "登记隐患", i.text)
            for content, suffix in images[pos : pos + i.count]:
                write_photo(db, space, made, p, iid, "整改前", c.checked, 0, content, suffix)
            pos += i.count
        return {"count": len(c.issues)}


@app.post("/api/{space}/issues/{iid}/feedback")
def feedback(
    space: Space,
    iid: int,
    note: str = Form(),
    day: str = Form(),
    finish: bool = Form(False),
    files: list[UploadFile] = File(),
):
    """finish=true 时在同一次提交里完成复核确认，直接进入已整改。"""
    with connect(space, True) as (db, made):
        return apply_feedback(space,iid,note,day,finish,files,db,made)

def apply_feedback(space,iid,note,day,finish,files,db,made):
    checkday(day)
    note = note.strip()
    if not note or not 1 <= len(files) <= 4:
        fail("请填写整改说明并上传 1 至 4 张整改后照片")
    try:
        layout.check_entry_input(rectify_text=note, after_count=len(files))
    except layout.LayoutError as e:
        fail(str(e))
    images = [load_image(file) for file in files]
    i = record(db, "issues", iid)
    if i["state"] != "待整改":
        fail("记录状态已更新，请刷新", 409)
    v = record(db, "visits", i["visit"])
    if not v["checked"] <= day <= today():
        fail("反馈日期应在检查日至今天之间")
    p = record(db, "projects", v["project"])
    for content, suffix in images:
        write_photo(db, space, made, p, iid, "整改后", day, i["revision"] + 1, content, suffix)
    db.execute(
        "UPDATE issues SET state='待复核',feedback=?,received=?,revision=revision+1 WHERE id=?",
        (note.strip(), day, iid),
    )
    log(db, iid, "提交整改反馈", note.strip())
    if finish:
        db.execute("UPDATE issues SET state='已整改',closed=? WHERE id=?", (today(), iid))
        log(db, iid, "复核通过", "提交反馈时已核对照片和说明，确认整改完成")
    return {"ok": True, "state": "已整改" if finish else "待复核"}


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
            if body.due < record(db, "visits", i["visit"])["checked"] or not note.strip():
                fail("请填写问题描述及有效的期限")
            note = note.strip()
            try:
                layout.check_entry_input(problem_text=note)
            except layout.LayoutError as e:
                fail(str(e))
            db.execute("UPDATE issues SET text=?,due=? WHERE id=?", (note, body.due, iid))
            label = "更新隐患"
            note = f"{i['text']}（{i['due']}） → {note}（{body.due}）"
        else:
            label = "登记催办"
        log(db, iid, label, note)
    return {"ok": True}


@app.put("/api/{space}/issues/{iid}/before-photos")
def edit_before_photos(
    space: Space,
    iid: int,
    keep: str = Form(""),
    files: list[UploadFile] = File(default=[]),
):
    """修改已完成检查隐患的整改前照片：keep 为保留的照片编号（逗号分隔），files 为新增照片。"""
    try:
        keep_ids = [int(x) for x in keep.replace("，", ",").split(",") if x.strip()]
    except ValueError:
        fail("照片编号格式不正确")
    if len(keep_ids) != len(set(keep_ids)):
        fail("照片编号重复，请刷新后重试")
    if len(keep_ids) + len(files) > 4:
        fail(
            f"每条隐患的整改前照片最多 4 张：保留 {len(keep_ids)} 张、新增 {len(files)} 张，合计超过 4 张"
        )
    images = [load_image(file) for file in files]
    removed_paths = []
    with connect(space, True) as (db, made):
        i = record(db, "issues", iid)
        v = record(db, "visits", i["visit"])
        p = record(db, "projects", v["project"])
        current = rows(
            db,
            "SELECT id,path FROM photos WHERE issue=? AND revision=0 AND stage='整改前' ORDER BY id",
            iid,
        )
        current_ids = {ph["id"] for ph in current}
        if not set(keep_ids).issubset(current_ids):
            fail("部分照片已被修改，请刷新后重试", 409)
        keep_set = set(keep_ids)
        removed = [ph for ph in current if ph["id"] not in keep_set]
        archive(db, photos=[ph["id"] for ph in removed])
        for ph in removed:
            db.execute("DELETE FROM photos WHERE id=?", (ph["id"],))
            removed_paths.append(ph["path"])
        for content, suffix in images:
            write_photo(db, space, made, p, iid, "整改前", v["checked"], 0, content, suffix)
        changes = []
        if removed:
            changes.append(f"移除 {len(removed)} 张")
        if images:
            changes.append(f"新增 {len(images)} 张")
        if changes:
            log(db, iid, "修改整改前照片", "；".join(changes))
    return {
        "ok": True,
        "removed": len(removed_paths),
        "added": len(images),
        "count": len(keep_ids) + len(images),
    }


@app.delete("/api/{space}/issues/{iid}")
def delete_issue(space: Space, iid: int):
    """将隐患与关联记录移入回收站，原图与备份保留。"""
    with connect(space, True) as (db, _):
        record(db, "issues", iid)
        photos = rows(db, "SELECT id,path FROM photos WHERE issue=?", iid)
        archive(db, issues=[iid], photos=[ph["id"] for ph in photos])
        db.execute("DELETE FROM deliveries WHERE issue=?", (iid,))
        db.execute("DELETE FROM events WHERE issue=?", (iid,))
        db.execute("DELETE FROM photos WHERE issue=?", (iid,))
        db.execute("DELETE FROM issues WHERE id=?", (iid,))
    files = 0  # Original files remain available for restoration.
    return {"ok": True, "deleted": iid, "photos": len(photos), "files": files}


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


def zip_part(name):
    """Windows 文件夹/文件名中不允许的字符替换为下划线，保持可读。"""
    value = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(name or "")).strip(" .")
    return (value or "未命名")[:80]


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
    plans: str = "",
    rows_per_page: str = "",
    widths: str = "",
    col_widths_cm: str = "",
    min_row_height: str = "",
    min_row_height_cm: str = "",
):
    if start and end and end < start:
        fail("结束日期不能早于起始日期")
    plan_ids = []
    if plans.strip():
        try:
            plan_ids = [int(x) for x in plans.replace("，", ",").split(",") if x.strip()]
            if any(x <= 0 for x in plan_ids):
                raise ValueError
        except ValueError:
            fail("检查计划编号格式不正确，应为用逗号分隔的数字")
        plan_ids = list(dict.fromkeys(plan_ids))
    elif plan:
        plan_ids = [plan]
    if format == "template":
        return attachment(reports.template(), "项目导入模板.xlsx")
    if format == "docx":
        try:
            cfg = layout.parse_config(
                rows_per_page,
                widths or col_widths_cm,
                min_row_height or min_row_height_cm,
            )
        except layout.LayoutError as e:
            fail(str(e))
    with connect(space) as (db, _):
        data = snapshot(db)
    prefix = ("示例_" if space == "demo" else "") + today() + "_"
    q = dict(
        project=project,
        plan=plan,
        plans=plan_ids,
        start=start,
        end=end,
        kind=kind,
        issue=issue,
    )
    if format == "xlsx":
        return attachment(reports.workbook(data, **q), prefix + "巡检整改台账.xlsx")
    if format == "docx":
        try:
            content = reports.document(space, data, cfg=cfg, **q)
        except layout.LayoutError as e:
            fail(str(e))
        return attachment(content, prefix + "整改照片表.docx")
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
                        inactive = [
                            ph
                            for row in dst.execute("SELECT payload FROM recycle")
                            for ph in json.loads(row[0]).get("photos", [])
                        ]
                    finally:
                        dst.close()
                        src.close()
                    z.write(Path(tmp) / "records.db", "records.db")
                    pics = data["photos"]
                else:
                    ids = reports.scope(data, project, plan, kind=kind, issue=issue, plans=plan_ids)[3]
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
                issues = {i["id"]: i for i in data["issues"]}
                names = {p["id"]: p["name"] for p in data["projects"]}
                visits_map = {v["id"]: v for v in data["visits"]}
                plans_map = {p["id"]: p for p in data["plans"]}
                if format == "backup":
                    for ph in pics + inactive:
                        z.write(read_photo(space, ph), "photos/" + ph["path"])
                else:
                    # 照片档案下载：按 整改前/整改后 → 检查日期 → 项目名称 → 照片 分文件夹。
                    def folder(ph):
                        issue = issues[ph["issue"]]
                        visit = visits_map[issue["visit"]]
                        day = visit["checked"] or plans_map[visit["plan"]]["date"]
                        stage = ph["stage"] if ph["stage"] in ("整改前", "整改后") else "其他"
                        return stage, day, names[ph["project"]]

                    rank = {"整改前": 0, "整改后": 1, "其他": 2}
                    pics.sort(
                        key=lambda ph: (
                            rank.get(ph["stage"], 2),
                            folder(ph)[1],
                            folder(ph)[2],
                            Path(ph["path"]).name,
                        )
                    )
                    used = {}
                    for ph in pics:
                        stage, day, project = folder(ph)
                        name = f"{stage}/{day}/{zip_part(project)}/{Path(ph['path']).name}"
                        if name in used:
                            used[name] += 1
                            p = Path(name)
                            name = str(p.with_name(f"{p.stem}_{used[name]}{p.suffix}"))
                        else:
                            used[name] = 1
                        z.write(read_photo(space, ph), name)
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
                        整改说明=feedback[i["id"]][photo["revision"] - 1] if photo["revision"] else "",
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

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=os.getenv("INSPECT_HOST", "127.0.0.1"),
            port=int(os.getenv("INSPECT_PORT", "3000")),
            access_log=False,
            timeout_keep_alive=350,
        )
    )
    STATE["server"] = server
    server.run()
