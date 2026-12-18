import csv
import re
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from io import BytesIO, StringIO

import openpyxl as x
from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from PIL import Image

import layout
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
            kind = raw.strip()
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


def scope(data, project=0, plan=0, start="", end="", kind="", issue=0, plans=None):
    plan_ids = [int(x) for x in (plans or [])]
    if not plan_ids and plan:
        plan_ids = [plan]
    plan_set = set(plan_ids)
    projects = {
        p["id"]: p
        for p in data["projects"]
        if (not project or p["id"] == project) and (not kind or p["type"] == kind)
    }
    plan_map = {p["id"]: p for p in data["plans"] if not plan_set or p["id"] in plan_set}
    visits = {
        v["id"]: v
        for v in data["visits"]
        if v["project"] in projects
        and v["plan"] in plan_map
        and (not start or (v["checked"] or plan_map[v["plan"]]["date"]) >= start)
        and (not end or (v["checked"] or plan_map[v["plan"]]["date"]) <= end)
    }
    issues = {
        i["id"]: i
        for i in data["issues"]
        if i["visit"] in visits and (not issue or i["id"] == issue)
    }
    if plan_ids or start or end:
        ids = {v["project"] for v in visits.values()}
        projects = {k: p for k, p in projects.items() if k in ids}
    return projects, plan_map, visits, issues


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
    for cat in [*dict.fromkeys(["光伏", "热泵", *(p["type"] for p in projects.values())]), "总计"]:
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


CN_FONT = "仿宋_GB2312"
EN_FONT = "Times New Roman"

_TBL_W_AFTER = (
    "w:jc",
    "w:tblCellSpacing",
    "w:tblInd",
    "w:tblBorders",
    "w:shd",
    "w:tblLayout",
    "w:tblCellMar",
    "w:tblLook",
    "w:tblCaption",
    "w:tblDescription",
    "w:tblPrChange",
)
_BORDERS_AFTER = (
    "w:shd",
    "w:tblLayout",
    "w:tblCellMar",
    "w:tblLook",
    "w:tblCaption",
    "w:tblDescription",
    "w:tblPrChange",
)
_LAYOUT_AFTER = (
    "w:tblCellMar",
    "w:tblLook",
    "w:tblCaption",
    "w:tblDescription",
    "w:tblPrChange",
)
_CELLMAR_AFTER = ("w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")


def _style_run(run, bold=False, size=layout.FONT_PT):
    run.font.name = EN_FONT
    run.font.size = Pt(size)
    run.bold = bold
    rpr = run._element.get_or_add_rPr()
    rf = rpr.get_or_add_rFonts()
    rf.set(qn("w:ascii"), EN_FONT)
    rf.set(qn("w:hAnsi"), EN_FONT)
    rf.set(qn("w:eastAsia"), CN_FONT)
    rf.set(qn("w:cs"), EN_FONT)
    if rpr.find(qn("w:szCs")) is None:
        szcs = OxmlElement("w:szCs")
        szcs.set(qn("w:val"), str(int(round(size * 2))))
        rpr.append(szcs)


def _format_paragraph(par, align=WD_ALIGN_PARAGRAPH.CENTER):
    par.alignment = align
    pf = par.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing = 1.0
    pf.first_line_indent = 0
    pf.left_indent = 0
    pf.right_indent = 0


def _write_caption(par, text, bold=False):
    _format_paragraph(par)
    first = True
    for line in str(text).split("\n"):
        if not first:
            br = par.add_run()
            _style_run(br, bold)
            br.add_break()
        run = par.add_run(line)
        _style_run(run, bold)
        first = False


def _set_child(parent, tag, successors, attrs=None):
    for el in parent.findall(qn(tag)):
        parent.remove(el)
    el = OxmlElement(tag)
    for k, v in (attrs or {}).items():
        el.set(qn(k), v)
    parent.insert_element_before(el, *successors)
    return el


def _setup_table(table, cfg, tws):
    tbl = table._tbl
    tblPr = tbl.tblPr
    _set_child(
        tblPr,
        "w:tblW",
        _TBL_W_AFTER,
        {"w:w": str(sum(tws)), "w:type": "dxa"},
    )
    borders = _set_child(tblPr, "w:tblBorders", _BORDERS_AFTER)
    for side in ("w:top", "w:left", "w:bottom", "w:right", "w:insideH", "w:insideV"):
        e = OxmlElement(side)
        e.set(qn("w:val"), "single")
        e.set(qn("w:sz"), "4")
        e.set(qn("w:space"), "0")
        e.set(qn("w:color"), "auto")
        borders.append(e)
    _set_child(tblPr, "w:tblLayout", _LAYOUT_AFTER, {"w:type": "fixed"})
    cm = _set_child(tblPr, "w:tblCellMar", _CELLMAR_AFTER)
    for side, val in (
        ("w:top", "0"),
        ("w:left", str(layout.CELL_PAD_TWIPS)),
        ("w:bottom", "0"),
        ("w:right", str(layout.CELL_PAD_TWIPS)),
    ):
        e = OxmlElement(side)
        e.set(qn("w:w"), val)
        e.set(qn("w:type"), "dxa")
        cm.append(e)
    for gc, tw in zip(tbl.tblGrid.gridCol_lst, tws):
        gc.set(qn("w:w"), str(tw))


def _set_cell(cell, tw):
    tcPr = cell._tc.get_or_add_tcPr()
    tcW = tcPr.find(qn("w:tcW"))
    if tcW is None:
        tcW = OxmlElement("w:tcW")
        tcPr.insert_element_before(
            tcW,
            "w:gridSpan",
            "w:hMerge",
            "w:vMerge",
            "w:tcBorders",
            "w:shd",
            "w:noWrap",
            "w:tcMar",
            "w:textDirection",
            "w:tcFitText",
            "w:vAlign",
            "w:hideMark",
        )
    tcW.set(qn("w:w"), str(tw))
    tcW.set(qn("w:type"), "dxa")
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def _row_setup(row, height_twips, header=False):
    trPr = row._tr.get_or_add_trPr()
    for tag in ("w:cantSplit", "w:trHeight", "w:tblHeader"):
        for el in trPr.findall(qn(tag)):
            trPr.remove(el)
    trPr.append(OxmlElement("w:cantSplit"))
    h = OxmlElement("w:trHeight")
    h.set(qn("w:val"), str(height_twips))
    h.set(qn("w:hRule"), "atLeast")
    trPr.append(h)
    if header:
        trPr.append(OxmlElement("w:tblHeader"))


def _vmerge(cell, restart):
    tcPr = cell._tc.get_or_add_tcPr()
    el = OxmlElement("w:vMerge")
    if restart:
        el.set(qn("w:val"), "restart")
    tcPr.insert_element_before(
        el,
        "w:tcBorders",
        "w:shd",
        "w:noWrap",
        "w:tcMar",
        "w:textDirection",
        "w:tcFitText",
        "w:vAlign",
        "w:hideMark",
    )


def _paint_photos(cell, plan, photos):
    rows = plan.get("rows") or []
    for ri, idxs in enumerate(rows):
        p = cell.add_paragraph()
        single = plan["n"] == 1
        _format_paragraph(p, WD_ALIGN_PARAGRAPH.CENTER if single else WD_ALIGN_PARAGRAPH.LEFT)
        if ri == 1:
            p.paragraph_format.space_before = Cm(layout.PHOTO_GAP)
        if not single:
            for cx in plan["slots"]:
                p.paragraph_format.tab_stops.add_tab_stop(Cm(cx), WD_TAB_ALIGNMENT.CENTER)
        for idx in idxs:
            if not single:
                tab_run = p.add_run()
                _style_run(tab_run)
                tab_run.add_tab()
            ph = photos[idx]
            shown = plan["photos"][idx]
            run = p.add_run()
            _style_run(run)
            run.add_picture(
                BytesIO(ph["data"]), width=Cm(shown["width"]), height=Cm(shown["height"])
            )


def _page_break(doc):
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.LEFT
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing = Pt(1)
    pf.first_line_indent = 0
    pPr = p._p.get_or_add_pPr()
    rPr = OxmlElement("w:rPr")
    for tag in ("w:sz", "w:szCs"):
        e = OxmlElement(tag)
        e.set(qn("w:val"), "2")
        rPr.append(e)
    pPr.append(rPr)
    run = p.add_run()
    run.font.size = Pt(1)
    run.add_break(WD_BREAK.PAGE)


def _setup_document(doc):
    sec = doc.sections[0]
    sec.page_width = Cm(layout.PAGE_W)
    sec.page_height = Cm(layout.PAGE_H)
    sec.top_margin = sec.bottom_margin = Cm(layout.MARGIN_TB)
    sec.left_margin = sec.right_margin = Cm(layout.MARGIN_LR)
    # 规格参考 twips：上下 1082、左右 1440（Word 以 1082 保存 1.91 cm）。
    pgmar = sec._sectPr.find(qn("w:pgMar"))
    pgmar.set(qn("w:top"), "1082")
    pgmar.set(qn("w:bottom"), "1082")
    pgmar.set(qn("w:left"), "1440")
    pgmar.set(qn("w:right"), "1440")
    style = doc.styles["Normal"]
    style.font.name = EN_FONT
    style.font.size = Pt(layout.FONT_PT)
    rpr = style.element.get_or_add_rPr()
    rf = rpr.get_or_add_rFonts()
    rf.set(qn("w:ascii"), EN_FONT)
    rf.set(qn("w:hAnsi"), EN_FONT)
    rf.set(qn("w:eastAsia"), CN_FONT)
    rf.set(qn("w:cs"), EN_FONT)
    pf = style.paragraph_format
    pf.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing = 1.0
    pf.first_line_indent = 0


def _prepare_photo(space, ph):
    stream = shrink(read_photo(space, ph), 1350)
    data = stream.getvalue()
    with Image.open(BytesIO(data)) as im:
        size = im.size
    return {"data": data, "size": size}


def _page_table(doc, cfg, items, tws):
    table = doc.add_table(rows=1 + len(items), cols=3)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    _setup_table(table, cfg, tws)
    _row_setup(table.rows[0], layout.twips(layout.HEADER_MIN_H), header=True)
    for j, (cell, text) in enumerate(zip(table.rows[0].cells, ("项目名称", "整改前照片", "整改后照片"))):
        _set_cell(cell, tws[j])
        _write_caption(cell.paragraphs[0], text, bold=True)
    for ri, item in enumerate(items, 1):
        row = table.rows[ri]
        _row_setup(row, layout.twips(cfg["min_row"]))
        cells = row.cells
        for j, cell in enumerate(cells):
            _set_cell(cell, tws[j])
        first_cell = cells[0]
        if ri > 1 and item["project"] == items[ri - 2]["project"]:
            _vmerge(first_cell, False)
            _format_paragraph(first_cell.paragraphs[0])
        else:
            _vmerge(first_cell, True)
            _write_caption(first_cell.paragraphs[0], item["project"])
        before_cell = cells[1]
        _write_caption(before_cell.paragraphs[0], item["before"]["text"])
        _paint_photos(before_cell, item["before"], item["_before_photos"])
        after_cell = cells[2]
        _write_caption(after_cell.paragraphs[0], item["after"]["text"])
        _paint_photos(after_cell, item["after"], item["_after_photos"])
    return table


def document(
    space,
    data,
    rows_per_page=layout.DEFAULT_ROWS,
    col_widths=None,
    min_row_height=layout.DEFAULT_MIN_ROW,
    project=0,
    plan=0,
    start="",
    end="",
    kind="",
    issue=0,
    cfg=None,
    plans=None,
):
    """导出整改照片表（.docx），严格按《整改照片表导出工具_AI实现规格 v2》排版。"""
    projects, plans_map, visits, issues = scope(
        data, project=project, plan=plan, start=start, end=end, kind=kind, issue=issue, plans=plans
    )
    if not issues:
        fail("所选范围内没有隐患记录")
    if cfg is None:
        widths = tuple(col_widths) if col_widths else layout.DEFAULT_WIDTHS
        cfg = layout.check_config(rows_per_page, widths, min_row_height)
    pics = defaultdict(list)
    for ph in data["photos"]:
        pics[(ph["issue"], ph["revision"])].append(ph)
    plan_order = [int(x) for x in (plans or [])]
    if not plan_order and plan:
        plan_order = [plan]
    rank = {pid: idx for idx, pid in enumerate(plan_order)}
    records = []
    for i in issues.values():
        v = visits[i["visit"]]
        p = projects[v["project"]]
        before = [_prepare_photo(space, ph) for ph in pics[(i["id"], 0)]]
        after = [_prepare_photo(space, ph) for ph in pics[(i["id"], i["revision"])]] if i["revision"] else []
        try:
            item = layout.layout_entry(
                p["name"],
                i["text"],
                i["feedback"] or "",
                [ph["size"] for ph in before],
                [ph["size"] for ph in after],
                cfg,
            )
        except layout.LayoutError as e:
            snippet = (i["text"] or "").replace("\n", " ")[:18]
            raise layout.LayoutError(f"项目「{p['name']}」的隐患「{snippet}」：{e}") from e
        item["_before_photos"] = before
        item["_after_photos"] = after
        records.append((rank.get(v["plan"], 0), i["id"], item))
    if len(plan_order) > 1:
        # 合并多个计划时，按请求中的计划顺序分段，同一计划内保持原记录顺序。
        records.sort(key=lambda r: (r[0], r[1]))
    items = [r[2] for r in records]

    doc = Document()
    _setup_document(doc)
    widths = cfg["widths"]
    if tuple(widths) == tuple(layout.DEFAULT_WIDTHS):
        tws = layout.DEFAULT_WIDTH_TWIPS
    else:
        tws = tuple(layout.twips(w) for w in widths)
    for pi, page in enumerate(layout.paginate(items, cfg["rows"])):
        if pi:
            _page_break(doc)
        _page_table(doc, cfg, page, tws)
    return as_bytes(doc)
