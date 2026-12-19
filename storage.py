"""Inspection records. Dates and filenames use China Standard Time."""

import threading
maintenance_lock = threading.RLock()
import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
import schema_versions

def data_location():
    if os.getenv("INSPECT_DATA"):
        return Path(os.environ["INSPECT_DATA"]).resolve()
    if (ROOT/'desktop_host.py').exists():
        return Path(os.environ['LOCALAPPDATA']) / ('EnergyDesk-QA-703' if (ROOT/'lab.flag').exists() else '新能源检查工作台') / 'data'
    pointer=ROOT / "data-location.json"
    if not pointer.exists():
        return ROOT / "data"
    config=json.loads(pointer.read_text("utf8"))
    dest=Path(config["directory"])
    for space in ("demo","work"):
        file=dest/space/"records.db"
        if not dest.is_absolute() or not file.is_file():
            raise RuntimeError("已迁移的数据目录不可用，已阻止初始化空库")
        db=sqlite3.connect(file.as_uri()+"?mode=ro",uri=True)
        try:
            if db.execute("SELECT uid FROM workspace_info").fetchone()[0]!=config[space]:
                raise RuntimeError("数据空间不匹配，请核对数据目录")
        finally:
            db.close()
    return dest.resolve()

DATA = data_location()
BACKUP = Path(os.getenv("INSPECT_BACKUP", DATA / "照片备份")).resolve()
if BACKUP == DATA:
    raise RuntimeError("备份目录和数据目录必须不同")
CST = timezone(timedelta(hours=8))


def now():
    return datetime.now(CST)


def today():
    return now().date().isoformat()


def stamp():
    return now().strftime("%Y-%m-%d %H:%M:%S")


def fail(msg, status=400):
    raise HTTPException(status, msg)


def rows(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def record(db, table, rid):
    obj = db.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
    if not obj:
        fail("记录不存在，请刷新页面", 404)
    return dict(obj)


FIELD_SCHEMA = """
CREATE TABLE IF NOT EXISTS field_ids(
 uid TEXT PRIMARY KEY, kind TEXT NOT NULL, local_id INTEGER NOT NULL,
 owner TEXT NOT NULL, digest TEXT NOT NULL, submitted TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS field_owner ON field_ids(owner);
"""
SCHEMA = FIELD_SCHEMA + """
CREATE TABLE IF NOT EXISTS workspace_info(uid TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS recycle(
 id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, deleted_at TEXT, nphotos INTEGER, payload TEXT);
CREATE TABLE IF NOT EXISTS reserved_ids(kind TEXT PRIMARY KEY, highest INTEGER);
CREATE TABLE IF NOT EXISTS projects(
 id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, type TEXT NOT NULL, address TEXT,
 contact TEXT, phone TEXT, extra TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plans(
 id INTEGER PRIMARY KEY, title TEXT, date TEXT, inspector TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS visits(
 id INTEGER PRIMARY KEY AUTOINCREMENT, plan INTEGER REFERENCES plans, project INTEGER REFERENCES projects,
 checked TEXT, inspector TEXT, training TEXT, duty TEXT, note TEXT, position INTEGER NOT NULL DEFAULT 0,
 UNIQUE(plan,project));
CREATE TABLE IF NOT EXISTS issues(
 id INTEGER PRIMARY KEY, visit INTEGER REFERENCES visits, text TEXT, due TEXT,
 state TEXT DEFAULT '待整改', feedback TEXT DEFAULT '', received TEXT, closed TEXT, revision INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, issue INTEGER REFERENCES issues, action TEXT, note TEXT, time TEXT);
CREATE TABLE IF NOT EXISTS photos(
 id INTEGER PRIMARY KEY, issue INTEGER REFERENCES issues, project INTEGER REFERENCES projects,
 stage TEXT, day TEXT, time TEXT, revision INTEGER, path TEXT UNIQUE, digest TEXT, size INTEGER);
CREATE INDEX IF NOT EXISTS photo_project ON photos(project);
CREATE TABLE IF NOT EXISTS deliveries(
 issue INTEGER REFERENCES issues, day TEXT, PRIMARY KEY(issue, day));
"""


@contextmanager
def connect(space, write=False):
    if write:
        with maintenance_lock, _connect(space,write) as conn:
            yield conn
    else:
        with _connect(space,write) as conn:
            yield conn

@contextmanager
def _connect(space, write=False):
    if space not in ("demo", "work"):
        fail("工作空间不存在", 404)
    db = sqlite3.connect(DATA / space / "records.db", timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    made = []
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write:
            schema_versions.check_version(db)
        yield db, made
        if write:
            schema_versions.fill_ids(db)
        db.commit()
    except Exception:
        db.rollback()
        for p in made:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        db.close()


def folder(p):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", p["name"]).strip(" .")[:45]
    return f"{p['id']:05d}_{name}"


def photo_path(p, stage, day, iid, suffix, instant):
    return f"{folder(p)}/{day}/隐患{iid:05d}/{stage}/{instant.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:10]}.{suffix}"


def backup_root(space):
    return BACKUP if space == "work" else DATA / "demo" / "示例备份"


def paths(space, rel):
    return DATA / space / "photos" / rel, backup_root(space) / space / rel


def prune_empty(directory, stop):
    """Remove empty folders left behind after a project's photos were deleted."""
    try:
        directory, stop = directory.resolve(), stop.resolve()
        while directory != stop and stop in directory.parents:
            try:
                directory.rmdir()
            except OSError:
                break
            directory = directory.parent
    except OSError:
        pass


def remove_photo_files(space, rel):
    """Delete one photo from both the original and the backup location."""
    removed = 0
    original_root = DATA / space / "photos"
    copied_root = backup_root(space) / space
    for root, folder in ((original_root, original_root), (copied_root, copied_root)):
        path = root / rel
        try:
            path.unlink()
            removed += 1
        except FileNotFoundError:
            pass
        except OSError:
            pass
        prune_empty(path.parent, folder)
    return removed


def write_photo(db, space, made, p, iid, stage, day, revision, content, suffix, instant=None):
    instant = instant or now()
    rel = photo_path(p, stage, day, iid, suffix, instant)
    # Keep each project together even if the user later corrects its name.
    first = db.execute(
        "SELECT path FROM photos WHERE project=? ORDER BY id LIMIT 1", (p["id"],)
    ).fetchone()
    if first:
        rel = first[0].split("/")[0] + "/" + rel.split("/", 1)[1]
    primary, copy = paths(space, rel)
    if copy.resolve() == primary.resolve():
        fail("请指定独立的备份目录")
    sha = hashlib.sha256(content).hexdigest()
    for target in [primary, copy]:
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as f:
            made.append(target)
            f.write(content)
        if hashlib.sha256(target.read_bytes()).hexdigest() != sha:
            fail("照片校验失败，请重试")
    return db.execute(
        "INSERT INTO photos(id,issue,project,stage,day,time,revision,path,digest,size) VALUES((SELECT max(coalesce((SELECT max(id) FROM photos),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='photos'),0))+1),?,?,?,?,?,?,?,?,?)",
        (
            iid,
            p["id"],
            stage,
            day,
            instant.strftime("%Y-%m-%d %H:%M:%S"),
            revision,
            rel,
            sha,
            len(content),
        ),
    ).lastrowid


def read_photo(space, ph):
    for path in paths(space, ph["path"]):
        if path.is_file():
            return path
    fail("照片文件缺失，请从完整备份恢复", 404)


def shrink(path, width=260):
    with Image.open(path) as im:
        im.thumbnail((width, width))
        im = ImageOps.exif_transpose(im)
        out = BytesIO()
        im.convert("RGB").save(out, format="JPEG", quality=88)
        out.seek(0)
        return out


def load_image(file):
    data = file.file.read(20 * 1024**2 + 1)
    if len(data) > 20 * 1024**2:
        fail("每张照片请控制在 20 MB 以内")
    try:
        with Image.open(BytesIO(data)) as im:
            suffix = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}.get(im.format)
            if not suffix or im.width * im.height > 60_000_000:
                raise ValueError()
            im.load()
    except Exception:
        fail("照片无法读取，请使用 JPG、PNG 或 WebP 格式，最多 6000 万像素")
    return data, suffix


def log(db, iid, action, note="", when=None):
    db.execute(
        "INSERT INTO events(id,issue,action,note,time) VALUES((SELECT max(coalesce((SELECT max(id) FROM events),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='events'),0))+1),?,?,?,?)",
        (iid, action, note, when or stamp()),
    )


def state(i):
    return "已逾期" if i["state"] == "待整改" and i["due"] < today() else i["state"]


def snapshot(db):
    res = {
        k: rows(db, f"SELECT * FROM {k} ORDER BY id") for k in ("projects", "plans", "events", "photos")
    }
    # 计划内项目按人工排定的 position 顺序返回；旧库在 init() 中已用 id 回填。
    res["visits"] = rows(db, "SELECT * FROM visits ORDER BY plan, position, id")
    res["issues"] = rows(db, "SELECT * FROM issues ORDER BY id")
    for p in res["projects"]:
        p["extra"] = json.loads(p["extra"])
        p["annual"] = json.loads(p.get("annual", "{}"))
        p["completed"] = {}
    projects = {p["id"]: p for p in res["projects"]}
    for visit in res["visits"]:
        if visit["checked"]:
            counts = projects[visit["project"]]["completed"]
            year = visit["checked"][:4]
            counts[year] = counts.get(year, 0) + 1
    for i in res["issues"]:
        i["status"] = state(i)
    res["workspaceId"] = db.execute("SELECT uid FROM workspace_info").fetchone()[0]
    res["recycled"] = rows(db, "SELECT id,title,deleted_at,nphotos FROM recycle ORDER BY id DESC")
    res["today"] = today()
    return res


def migrate_annual(db):
    columns = {r[1] for r in db.execute("PRAGMA table_info(projects)")}
    if "last_custom" not in columns:
        db.execute("ALTER TABLE projects ADD COLUMN last_custom TEXT NOT NULL DEFAULT ''")
    if "annual" not in columns:
        db.execute("ALTER TABLE projects ADD COLUMN annual TEXT NOT NULL DEFAULT '{}'")


def init():
    for space in ("demo", "work"):
        (DATA / space).mkdir(parents=True, exist_ok=True)
        # WAL lets page reads continue while photos are being saved; the setting is kept in the file.
        raw = sqlite3.connect(DATA / space / "records.db", timeout=30)
        try:
            schema_versions.check_version(raw)
            raw.execute("PRAGMA journal_mode=WAL")
        finally:
            raw.close()
        with connect(space) as (db, made):
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT uid FROM workspace_info").fetchone():
                db.execute("INSERT INTO workspace_info VALUES(?)", (uuid.uuid4().hex,))
            migrate_annual(db)
            cols = {r[1] for r in db.execute("PRAGMA table_info(visits)")}
            if "position" not in cols:
                db.execute("ALTER TABLE visits ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            db.execute("UPDATE visits SET position=id WHERE position IS NULL OR position=0")
            if (
                space == "demo"
                and not db.execute("SELECT 1 FROM projects").fetchone()
                and not db.execute("SELECT 1 FROM recycle").fetchone()
            ):
                seed(db, made)
            schema_versions.migrate(db)


def seed(db, made):
    districts = "海淀 朝阳 丰台 昌平 顺义 大兴 房山 通州 密云 怀柔 石景山 延庆".split()
    terms = (
        "云谷 东升 中关村 金桥 望京 亦庄 北辰 星河 西苑 景山 长阳 枫林 未来科技 绿洲 新源 龙湖".split()
    )
    locs = "产业园 物流中心 科技园 商务中心 创新园 工业园 科创大厦 文创园 实验学校 商业广场 智造中心 产业基地".split()

    def day(n):
        return (now().date() + timedelta(days=n)).isoformat()

    for j in range(328):
        kind = "热泵" if j % 4 == 1 else "光伏"
        name = (
            terms[j % 16]
            + locs[(j // 16) % 12]
            + ({"热泵": "地源热泵", "光伏": "分布式光伏"}[kind])
            + ("二期" if j >= 192 else "")
            + "项目"
        )
        addr = f"北京市{districts[j % 12]}区科创路{j % 80 + 1}号"
        db.execute(
            "INSERT INTO projects(id,name,type,address,contact,phone,extra) VALUES((SELECT max(coalesce((SELECT max(id) FROM projects),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='projects'),0))+1),?,?,?,?,?,?)",
            (
                name,
                kind,
                addr,
                ["王工", "李工", "张工", "陈工"][j % 4],
                "",
                json.dumps(
                    {
                        "运行状态": "正常运行",
                        "运维方式": "自营" if j % 3 else "委托",
                        "项目规模（kW）": str(250 + j * 7),
                        "并网模式": "全额上网" if kind == "光伏" else "",
                    }
                ),
            ),
        )
    this = now().month
    prev = (now().date().replace(day=1) - timedelta(days=1)).month
    plans = [
        (f"{prev}月新能源项目例行检查", -32, 38, 38, "全部"),
        ("重点项目安全复查", -18, 14, 14, "全部"),
        ("热泵机房安全专项检查", -9, 8, 8, "热泵"),
        ("分布式光伏专项检查", -3, 12, 8, "光伏"),
        (f"{this}月项目日常巡检", 0, 16, 5, "全部"),
        ("园区安全联合检查", 4, 10, 0, "全部"),
    ]
    solar = [
        ("配电箱未张贴安全警示标志", "已补贴清晰的安全警示标志", "electric"),
        ("光伏组件表面积尘较多", "已完成组件清洗", "park"),
        ("屋顶电缆未固定，局部散落", "已整理并固定电缆", "cable"),
        ("光伏支架周边杂草未清理", "已清理支架周围杂草", "solar"),
        ("光伏组件边框有污渍", "已清洁边框", "panels"),
    ]
    pump = [
        ("机房管道保温层局部破损", "已重新包覆保温层", "unit"),
        ("控制柜内积灰需清理", "已完成清灰", "electric"),
        ("机房设备缺少标识牌", "已补充设备标识", "unit"),
    ]
    pics = {k.stem: k.read_bytes() for k in (ROOT / "static/demo").glob("*.jpg")}
    count = 0
    for k, (title, dt, n, m, kind) in enumerate(plans):
        person = ["周晨", "陈明", "李然"][k % 3]
        pid = db.execute(
            "INSERT INTO plans(id,title,date,inspector,note) VALUES((SELECT max(coalesce((SELECT max(id) FROM plans),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='plans'),0))+1),?,?,?,?)",
            (title, day(dt), person, ""),
        ).lastrowid
        pool = rows(
            db,
            "SELECT * FROM projects WHERE id>? AND (type=? OR ?='全部') ORDER BY id LIMIT ?",
            [0, 54, 68, 104, 128, 160][k],
            kind,
            kind,
            n,
        )
        for j, p in enumerate(pool):
            checked = day(dt) if j < m else None
            vid = db.execute(
                "INSERT INTO visits(plan,project,checked,inspector,training,duty,note) VALUES(?,?,?,?,?,?,?)",
                (pid, p["id"], checked, person, "符合要求", "符合要求", ""),
            ).lastrowid
            if not checked:
                continue
            for b in range(2 if (k == 0 and j < 16) or (k == 3 and j < 3) else 1):
                count += 1
                st = "已整改" if count <= 68 else "待复核" if count in (73, 76, 80, 86) else "待整改"
                text, fix, pic = (
                    pump[(j + b) % 3] if p["type"] == "热泵" else solar[(j + b + 2 * (k != 3)) % 5]
                )
                due = day(
                    dt + 7 if k < 2 else (-2 + j // 2 if k == 2 else (-4 + j + b if k == 3 else 4 + j))
                )
                if due < checked:
                    due = day(-1)
                if k == 3 and j == 0 and b == 0:
                    due = day(-3)
                got = day(min(0, dt + 3)) if st != "待整改" else None
                finished = day(dt + 4) if st == "已整改" else None
                iid = db.execute(
                    "INSERT INTO issues(id,visit,text,due,state,feedback,received,closed,revision) VALUES((SELECT max(coalesce((SELECT max(id) FROM issues),0),coalesce((SELECT highest FROM reserved_ids WHERE kind='issues'),0))+1),?,?,?,?,?,?,?,?)",
                    (vid, text, due, st, fix if got else "", got, finished, int(bool(got))),
                ).lastrowid
                for d, stage, rev in [(checked, "整改前", 0), (got, "整改后", 1)]:
                    if not d:
                        continue
                    ts = datetime.fromisoformat(d + "T10:30:00")
                    write_photo(db, "demo", made, p, iid, stage, d, rev, pics[pic], "jpg", ts)
                    log(
                        db,
                        iid,
                        "提交整改反馈" if rev else "登记隐患",
                        fix if rev else text,
                        d + " 10:30:00",
                    )
                if finished:
                    log(db, iid, "复核通过", "已确认整改完成", finished + " 09:00:00")


TABLES = ("projects", "plans", "visits", "issues", "events", "photos", "deliveries")


def archive(db, *, projects=(), plans=(), visits=(), issues=(), photos=()):
    # Called under the same write lock as the removal. Keep files in both stores.
    payload = {}
    ids = (projects, plans, visits, issues, issues, photos, issues)
    for table, keys in zip(TABLES, ids):
        if not keys:
            continue
        col = "issue" if table in ("deliveries", "events") else "id"
        group = []
        for offset in range(0, len(keys), 500):
            batch = keys[offset : offset + 500]
            group.extend(
                rows(db, f"SELECT * FROM {table} WHERE {col} IN ({','.join('?' * len(batch))})", *batch)
            )
        if group:
            payload[table] = group
            if table != "deliveries":
                high = max(item["id"] for item in group)
                db.execute(
                    "INSERT INTO reserved_ids VALUES(?,?) ON CONFLICT(kind) DO UPDATE SET highest=max(highest,excluded.highest)",
                    (table, high),
                )
    if not payload:
        return
    for key, label, field in [
        ("projects", "项目", "name"),
        ("plans", "计划", "title"),
        ("issues", "隐患", "text"),
        ("photos", "整改前照片", "day"),
    ]:
        if key in payload:
            items = payload[key]
            title = f"{label} · {items[0][field][:55]}" + (
                f" 等 {len(items)} 条" if len(items) > 1 else ""
            )
            break
    db.execute(
        "INSERT INTO recycle(title,deleted_at,nphotos,payload) VALUES(?,?,?,?)",
        (title, stamp(), len(payload.get("photos", [])), json.dumps(payload, ensure_ascii=False)),
    )


def restore_batch(db, space, batch):
    payload = json.loads(record(db, "recycle", batch)["payload"])
    try:
        for table in TABLES:
            for row in payload.get(table, []):
                if table == "photos":
                    read_photo(space, row)
                    if (
                        row["revision"] == 0
                        and db.execute(
                            "SELECT count(*) FROM photos WHERE issue=? AND revision=0", (row["issue"],)
                        ).fetchone()[0]
                        >= 4
                    ):
                        fail("整改前照片已有 4 张，请先腾出位置再恢复", 409)
                fields = [r[1] for r in db.execute(f"PRAGMA table_info({table})") if r[1] in row]
                db.execute(
                    f"INSERT INTO {table}({','.join(fields)}) VALUES({','.join('?' * len(fields))})",
                    [row[k] for k in fields],
                )
        db.execute("DELETE FROM recycle WHERE id=?", (batch,))
    except sqlite3.IntegrityError:
        fail(
            "暂时无法恢复。请先恢复所关联的项目、计划或隐患，并检查是否存在同名项目。现有记录未改变。",
            409,
        )
