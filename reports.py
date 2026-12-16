import csv
import re
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from io import BytesIO, StringIO

import openpyxl as x
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from storage import fail, read_photo, shrink

BASE = ["项目名称", "项目类型", "项目地址", "联系人", "联系电话"]
KEYS = ["name", "type", "address", "contact", "phone"]
EXTRA = [
    "属地",
    "项目规模（kW）",
    "立项批复（备案）",
    "上网模式",
    "投运时间",
    "产权单位",
    "运营单位",
    "安全责任主体",
    "运维方式",
    "运行状态",
    "安全责任人及联系方式",
    "项目备案时间",
]


def norm(v):
    return re.sub(r"[\s:：()（）]+", "", str(v or "")).lower()


MAPPING = {norm(v): v for v in BASE + EXTRA}
MAPPING.update(
    {
        "项目类别": "项目类型",
        "项目种类": "项目类型",
        "项目性质": "项目类型",
        "类型": "项目类型",
        "类别": "项目类型",
        "名称": "项目名称",
        "地址": "项目地址",
        "电话": "联系电话",
        "联系人电话": "联系电话",
        "手机号码": "联系电话",
        "联系方式": "联系电话",
        "联系人及联系方式": "联系人",
    }
)


def clean(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return re.sub(r"[\x00-\x08\x0b-\x1f]", "", str(v)).strip()[:2000]


def sheets(data, name):
    if name.endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeError:
            text = data.decode("gb18030")
        yield name, csv.reader(StringIO(text))
    elif name.endswith(".xls"):
        import xlrd

        book = xlrd.open_workbook(file_contents=data)
        for s in book.sheets():
            yield s.name, (s.row_values(i) for i in range(s.nrows))
    else:
        with zipfile.ZipFile(BytesIO(data)) as z:
            if sum(f.file_size for f in z.infolist()) > 100 * 1024 * 1024:
                fail("表格解压后过大，请删除图片后再导入")
        book = x.load_workbook(BytesIO(data), read_only=True, data_only=True)
        for s in book:
            yield s.title, s.iter_rows(values_only=True, max_col=min(100, s.max_column or 100))


def parse(data, name):
    result = []
    warnings = []
    seen = set()
    for title, s in sheets(data, name.lower()):
        fields = []
        for i, r in enumerate(s):
            if not fields:
                fields = [MAPPING.get(norm(t), clean(t)[:80]) for t in r[:100]]
                if "项目名称" not in fields:
                    fields = []
                    if i >= 14:
                        break
                continue
            row = {k: clean(v) for k, v in zip(fields, r) if k and k != "序号" and clean(v)}
            n = row.get("项目名称", "")
            if not row:
                continue
            if not n or n in ("合计", "总计", "项目名称") or n in seen:
                warnings.append(f"{title} 第 {i + 1} 行：名称重复、汇总行或无项目名称，已跳过")
                continue
            raw = row.get("项目类型", "")
            kind = next((t for t in ["光伏", "热泵"] if t in raw), None)
            if not kind:
                kind = next((t for t in ["光伏", "热泵"] if t in n + title), "其他")
            if kind == "其他" and raw:
                row["原项目类别"] = raw
            p = {k: row.pop(col, "") for k, col in zip(KEYS, BASE)}
            p.update(type=kind, extra=row)
            result.append(p)
            seen.add(n)
            if len(result) > 5000:
                fail("每次最多导入 5000 个项目")
        if not fields:
            warnings.append(f"{title} 未找到“项目名称”列")
    if not result:
        fail("未识别到有效项目，请检查前 15 行内是否有“项目名称”表头")
    return dict(items=result, warnings=warnings)


def sheet(wb, title, headers, records):
    s = wb.create_sheet(title)
    s.freeze_panes = "B2"
    s.sheet_view.showGridLines = False
    for i, row in enumerate([headers, *records], 1):
        height = 1
        for j, val in enumerate(row, 1):
            cell = s.cell(i, j)
            if isinstance(val, str):
                cell.value = val
                cell.data_type = "s"
                height = max(height, len(val) // 23 + val.count("\n") + 1)
            else:
                cell.value = val
            cell.fill = PatternFill(
                "solid", fgColor="0D8779" if i == 1 else ("F0F8F7" if i % 2 == 0 else "FFFFFF")
            )
            cell.font = Font(
                name="微软雅黑", size=10, color="FFFFFF" if i == 1 else "18384D", bold=i == 1
            )
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            if i == 1:
                s.column_dimensions[get_column_letter(j)].width = (
                    42
                    if val
                    in (
                        "项目名称",
                        "检查计划",
                        "项目地址",
                        "现场管理问题",
                        "整改说明",
                        "隐患描述",
                        "内容",
                    )
                    else max(16, min(32, len(val) * 2 + 6))
                )
        s.row_dimensions[i].height = min(380, 18 * height + 13)
    s.auto_filter.ref = s.dimensions
    return s


def as_bytes(obj):
    b = BytesIO()
    obj.save(b)
    return b.getvalue()


def template():
    wb = x.Workbook()
    wb.remove(wb.active)
    sheet(wb, "项目台账", BASE + EXTRA, [])
    return as_bytes(wb)


def scope(data, project=0, plan=0, start="", end="", kind="", issue=0):
    projects = {
        p["id"]: p
        for p in data["projects"]
        if (not project or p["id"] == project) and (not kind or p["type"] == kind)
    }
    plans = {p["id"]: p for p in data["plans"] if not plan or p["id"] == plan}
    visits = {
        v["id"]: v
        for v in data["visits"]
        if v["project"] in projects
        and v["plan"] in plans
        and (not start or (v["checked"] or plans[v["plan"]]["date"]) >= start)
        and (not end or (v["checked"] or plans[v["plan"]]["date"]) <= end)
    }
    issues = {
        i["id"]: i
        for i in data["issues"]
        if i["visit"] in visits and (not issue or i["id"] == issue)
    }
    if plan or start or end:
        ids = {v["project"] for v in visits.values()}
        projects = {k: p for k, p in projects.items() if k in ids}
    return projects, plans, visits, issues


def workbook(data, **query):
    projects, plans, visits, issues = scope(data, **query)
    wb = x.Workbook()
    wb.remove(wb.active)
    extra = list(dict.fromkeys(EXTRA + [k for p in projects.values() for k in p["extra"]]))
    byvisit = defaultdict(list)
    bytype = defaultdict(list)
    byproject = defaultdict(list)
    for i in issues.values():
        v = visits[i["visit"]]
        pid = v["project"]
        byvisit[v["id"]].append(i)
        bytype[projects[pid]["type"]].append(i)
        byproject[pid].append(i)
    summary = []
    for cat in ["光伏", "热泵", "其他", "总计"]:
        items = list(issues.values()) if cat == "总计" else bytype[cat]
        c = Counter(i["status"] for i in items)
        done = sum(
            1
            for pid, group in byproject.items()
            if (cat == "总计" or projects[pid]["type"] == cat)
            and all(i["state"] == "已整改" for i in group)
        )
        summary.append(
            [
                cat,
                len(items),
                c["已整改"],
                c["待整改"],
                c["已逾期"],
                c["待复核"],
                c["已整改"] / len(items) if items else None,
                done,
            ]
        )
    s = sheet(
        wb,
        "统计汇总",
        [
            "类别",
            "隐患数量",
            "整改数量",
            "待整改（未逾期）",
            "已逾期",
            "待复核",
            "整改率",
            "完成整改项目数",
        ],
        summary,
    )
    for cell in s["G"][1:]:
        cell.number_format = "0.00%"
    sheet(
        wb,
        "项目台账",
        ["序号"] + BASE + extra,
        [
            [n] + [p[k] for k in KEYS] + [p["extra"].get(k, "") for k in extra]
            for n, p in enumerate(projects.values(), 1)
        ],
    )
    checks = []
    details = []
    for v in visits.values():
        p = projects[v["project"]]
        pl = plans[v["plan"]]
        group = byvisit[v["id"]]
        fixed = sum(1 for i in group if i["state"] == "已整改")
        checks.append(
            [
                len(checks) + 1,
                p["type"],
                p["name"],
                p["extra"].get("运维方式", ""),
                p["extra"].get("运行状态", ""),
                p["extra"].get("安全责任人及联系方式", ""),
                p["contact"],
                p["phone"],
                pl["title"],
                pl["date"],
                v["checked"],
                v["inspector"],
                v["training"],
                v["duty"],
                "\n".join(f"{j}、{i['text']}" for j, i in enumerate(group, 1)),
                len(group),
                fixed,
                len(group) - fixed,
                "待检查"
                if not v["checked"]
                else "无隐患"
                if not group
                else "完成整改"
                if fixed == len(group)
                else "整改中",
                v["note"],
            ]
        )
        for i in group:
            details.append(
                [
                    i["id"],
                    p["type"],
                    p["name"],
                    pl["title"],
                    v["checked"],
                    i["text"],
                    i["due"],
                    i["status"],
                    i["received"],
                    i["feedback"],
                    i["closed"],
                    p["contact"],
                    p["phone"],
                ]
            )
    sheet(
        wb,
        "检查记录",
        [
            "序号",
            "项目类型",
            "项目名称",
            "运维方式",
            "运行状态",
            "安全责任人及联系方式",
            "联系人",
            "联系电话",
            "检查计划",
            "计划日期",
            "检查日期",
            "检查人",
            "安全生产教育培训",
            "现场制度与执行情况",
            "现场管理问题",
            "安全隐患个数",
            "已整改个数",
            "未整改个数",
            "整改情况",
            "备注",
        ],
        checks,
    )
    sheet(
        wb,
        "整改明细",
        [
            "隐患编号",
            "项目类型",
            "项目名称",
            "检查计划",
            "检查日期",
            "隐患描述",
            "整改期限",
            "状态",
            "反馈日期",
            "整改说明",
            "完成日期",
            "联系人",
            "联系电话",
        ],
        details,
    )
    sheet(
        wb,
        "跟踪记录",
        ["隐患编号", "时间", "操作", "内容"],
        [
            [e["issue"], e["time"], e["action"], e["note"]]
            for e in data["events"]
            if e["issue"] in issues
        ],
    )
    return as_bytes(wb)


def document(space, data, **query):
    projects, plans, visits, issues = scope(data, **query)
    if not issues:
        fail("所选范围内没有隐患记录")
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21)
    sec.page_height = Cm(29.7)
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(1.7)
    style = doc.styles["Normal"]
    style.font.name = "宋体"
    style.font.size = Pt(10.5)
    style._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    style.paragraph_format.space_after = Pt(4)
    style.paragraph_format.space_before = Pt(4)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    table.autofit = False
    for col, w in zip(table.columns, [3.4, 7.1, 7.1]):
        col.width = Cm(w)
        col.cells[0].width = Cm(w)
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))

    def para(c, text, bold=False):
        c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        p = c.paragraphs[0]
        p.alignment = 1
        p.add_run(text).bold = bold

    for c, t in zip(table.rows[0].cells, ["项目名称", "整改前照片", "整改后照片"]):
        para(c, t, True)
    pics = defaultdict(list)
    for ph in data["photos"]:
        pics[ph["issue"], ph["revision"]].append(ph)
    byvisit = defaultdict(list)
    for i in issues.values():
        byvisit[i["visit"]].append(i)
    for vid, group in byvisit.items():
        v = visits[vid]
        project = projects[v["project"]]
        for idx, i in enumerate(group, 1):
            before = pics[i["id"], 0]
            after = pics[i["id"], i["revision"]] if i["revision"] else []
            for n in range(max(1, len(before), len(after))):
                row = table.add_row()
                row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
                a, b, c = row.cells
                para(a, f"{project['name']}\n{v['checked']} 检查\n\n限期 {i['due']}\n{i['status']}")
                para(b, f"{idx}、{i['text']}")
                para(c, f"{idx}、{i['feedback']}\n{i['received']} 反馈" if i["feedback"] else "")
                for cell, images in [(b, before), (c, after)]:
                    if n >= len(images):
                        continue
                    file = shrink(read_photo(space, images[n]), 1350)
                    par = cell.add_paragraph()
                    par.alignment = 1
                    shape = par.add_run().add_picture(file, width=Cm(6.55))
                    if shape.height > Cm(8.6):
                        shape.width = int(shape.width * Cm(8.6) / shape.height)
                        shape.height = Cm(8.6)
    return as_bytes(doc)
