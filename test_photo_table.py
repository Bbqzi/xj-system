# -*- coding: utf-8 -*-
"""整改照片表（Word）版式自测：运行时不读写正式数据，不需要安装 Word。"""

import io
import os
import re
import json
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

import layout


def approx(a, b, tol=1e-3):
    return abs(a - b) <= tol


class DocBuilder:
    def __init__(self, reports):
        self.reports = reports
        reports._prepare_photo = self.prepare

    def prepare(self, space, ph):
        from PIL import Image

        size = tuple(ph["size"])
        im = Image.new("RGB", size, (ph.get("color", (120, 150, 130))))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=80)
        return {"data": buf.getvalue(), "size": size}

    def build(self, entries, cfg=None, **kw):
        data = {
            "projects": [],
            "plans": [{"id": 1, "title": "计划", "date": "2026-12-01"}],
            "visits": [],
            "issues": [],
            "photos": [],
            "events": [],
        }
        ids = {}
        for e in entries:
            name = e["name"]
            if name not in ids:
                pid = len(ids) + 1
                ids[name] = pid
                data["projects"].append({"id": pid, "name": name, "type": "光伏", "extra": {}})
                data["visits"].append(
                    {"id": pid, "project": pid, "plan": 1, "checked": "2026-12-10"}
                )
            issue_id = len(data["issues"]) + 1
            has_after = bool(e.get("after"))
            data["issues"].append(
                {
                    "id": issue_id,
                    "visit": ids[name],
                    "text": e.get("problem", ""),
                    "due": "2026-12-17",
                    "state": "已整改" if has_after else "待整改",
                    "feedback": e.get("rectify", ""),
                    "received": "2026-12-12",
                    "closed": "2026-12-12",
                    "revision": 1 if has_after else 0,
                }
            )
            for w, h in e.get("before", []):
                data["photos"].append(
                    {"id": len(data["photos"]) + 1, "issue": issue_id, "revision": 0,
                     "size": (w, h), "color": (120, 120, 170)}
                )
            for w, h in e.get("after", []):
                data["photos"].append(
                    {"id": len(data["photos"]) + 1, "issue": issue_id, "revision": 1,
                     "size": (w, h), "color": (170, 130, 100)}
                )
        if cfg is None:
            cfg = layout.check_config(3, layout.DEFAULT_WIDTHS, 6.80)
        return self.reports.document("work", data, cfg=cfg, **kw)


def xml_of(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        return z.read("word/document.xml").decode("utf-8"), z.read("word/styles.xml").decode("utf-8")


def extents_cm(xml):
    return [
        (round(int(a) / 360000.0, 3), round(int(b) / 360000.0, 3))
        for a, b in re.findall(r'<wp:extent cx="(\d+)" cy="(\d+)"', xml)
    ]


def table_parts(xml):
    return re.findall(r"<w:tbl>.*?</w:tbl>", xml, re.S)


def row_parts(tbl):
    return re.findall(r"<w:tr[ >].*?</w:tr>", tbl, re.S)


def cell_texts(tbl):
    rows = []
    for tr in row_parts(tbl):
        cells = re.findall(r"<w:tc>.*?</w:tc>", tr, re.S)
        rows.append(
            ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", tc)) for tc in cells]
        )
    return rows


def check():
    # ---------- 1. 纯公式与配置校验 ----------
    cfg = layout.check_config(3, layout.DEFAULT_WIDTHS, 6.80)
    assert approx(cfg["budget"], (25.88 - 0.868) / 3, 1e-9)
    parsed = layout.parse_config("", "", "")
    assert parsed["rows"] == 3 and parsed["widths"] == layout.DEFAULT_WIDTHS
    assert layout.parse_config("3", "2.38, 6.55, 6.55", "6.8")["min_row"] == 6.8
    for bad in [
        lambda: layout.parse_config("0"),
        lambda: layout.parse_config("abc"),
        lambda: layout.parse_config("3", "4,10,4"),
        lambda: layout.parse_config("3", "6.55,6.55"),
        lambda: layout.check_config(4, layout.DEFAULT_WIDTHS, 6.8),
        lambda: layout.check_config(3, (1.5, 7.0, 7.0), 6.8),
        lambda: layout.check_config(3, (2.38, 6.55, 6.55), 0),
    ]:
        try:
            bad()
            raise AssertionError("应报配置错误")
        except layout.LayoutError:
            pass

    # 题注行数估算（默认列净宽 6.17 cm）
    assert layout.caption_lines("测" * 42, 6.55) == 3
    assert layout.caption_lines("测" * 43, 6.55) == 4
    assert layout.caption_lines("测" * 84, 6.55) == 6
    assert layout.caption_lines("测" * 85, 6.55) == 7
    assert layout.caption_lines("第一行\n第二行", 6.55) == 2
    assert layout.caption_lines("", 6.55) == 1

    # 4.4 h_cap 表（默认参数，3～4 张）
    expect = {1: 2.8, 2: 2.8, 3: 2.8, 4: 2.657, 5: 2.382, 6: 2.107}
    for lines, val in expect.items():
        p = layout.cell_plan(4, lines, 6.55, cfg["budget"])
        assert approx(p["h_cap"], val, 0.002), (lines, p["h_cap"])
        assert approx(p["box_w"], 3.0) and approx(p["slot_w"], 3.07)
        assert p["k"] == 2
    p12 = layout.cell_plan(2, 1, 6.55, cfg["budget"])
    assert approx(p12["k"], 1) and approx(p12["box_w"], 3.07)
    assert approx(p12["h_cap"], 6.17)
    p1 = layout.cell_plan(1, 1, 6.55, cfg["budget"])
    assert approx(p1["box_w"], 6.17) and approx(p1["h_cap"], 6.17)
    assert approx(layout.cell_plan(1, 6, 6.55, cfg["budget"])["h_cap"], 4.614, 0.003)
    p3 = layout.cell_plan(3, 1, 6.55, cfg["budget"])
    p4 = layout.cell_plan(4, 1, 6.55, cfg["budget"])
    assert p3["h_cap"] == p4["h_cap"] and p3["rows"] == [[0, 1], [2]]
    assert p4["rows"] == [[0, 1], [2, 3]]

    # 等比缩放示例
    w, h = layout.fit_photo(900, 1200, 3.0, 2.8)
    assert approx(w, 2.1) and approx(h, 2.8)
    w, h = layout.fit_photo(1600, 1200, 3.0, 2.8)
    assert approx(w, 3.0) and approx(h, 2.25)
    w, h = layout.fit_photo(1000, 1000, 3.0, 2.8)
    assert approx(w, 2.8) and approx(h, 2.8)
    w, h = layout.fit_photo(900, 1200, 6.17, 6.17)
    assert approx(w, 4.628, 0.002) and approx(h, 6.17)

    # 行高公式
    e1 = layout.layout_entry("项目", "测" * 42, "测" * 42, [(900, 1200)] * 4, [(900, 1200)] * 4, cfg)
    assert approx(e1["height"], 8.073, 0.002)
    e2 = layout.layout_entry("项目", "测" * 84, "测" * 84, [(900, 1200)] * 4, [(900, 1200)] * 4, cfg)
    assert approx(e2["height"], cfg["budget"], 0.001)
    e9 = layout.layout_entry("项目", "问题", "整改", [(900, 1200)], [(900, 1200)], cfg)
    assert approx(e9["height"], 7.143, 0.003)

    # T10 联动重算
    cfg10 = layout.check_config(2, (2.38, 6.0, 6.0), 6.80)
    assert approx(cfg10["budget"], 12.506) and approx(cfg10["budget"], (25.88 - 0.868) / 2)
    p10 = layout.cell_plan(4, 3, 6.0, cfg10["budget"])
    assert approx(p10["slot_w"], 2.795) and approx(p10["box_w"], 2.795)
    assert approx(p10["h_cap"], 2.8)

    # 超出硬约束报错
    for bad in [
        lambda: layout.layout_entry("项目", "题注", "说明", [(900, 1200)] * 5, [], cfg),
        lambda: layout.layout_entry("项目", "测" * 85, "说明", [], [], cfg),
        lambda: layout.cell_plan(4, 6, 6.55, (25.88 - 0.868) / 4),
        lambda: layout.cell_plan(4, 7, 6.55, cfg["budget"]),
    ]:
        try:
            bad()
            raise AssertionError("应拒绝超出硬约束的输入")
        except layout.LayoutError:
            pass
    try:
        layout.layout_entry("项目", "测" * 42, "说明", [(900, 1200)] * 4, [(900, 1200)] * 4,
                            layout.check_config(4, layout.DEFAULT_WIDTHS, 4.0))
        raise AssertionError("h_cap<2.0 应报错")
    except layout.LayoutError as e:
        assert "2.0" in str(e)

    # 录入端校验
    layout.check_entry_input(problem_text="测" * 84, rectify_text="测" * 84, before_count=0, after_count=4)
    for bad in [
        lambda: layout.check_entry_input(problem_text="测" * 85),
        lambda: layout.check_entry_input(rectify_text="测" * 85),
        lambda: layout.check_entry_input(before_count=5),
        lambda: layout.check_entry_input(after_count=0),
        lambda: layout.check_entry_input(after_count=5),
    ]:
        try:
            bad()
            raise AssertionError("录入校验应报错")
        except layout.LayoutError:
            pass

    # ---------- 2. 生成 docx 并核对结构 ----------
    with TemporaryDirectory() as tmp:
        os.environ["INSPECT_DATA"] = os.path.join(tmp, "app")
        os.environ["INSPECT_BACKUP"] = os.path.join(tmp, "disk")
        import reports

        B = DocBuilder(reports)

        # T1：题注 3 行均估算 3 行、每列 4 张 3:4 照片
        cap3 = "测" * 42
        t1 = B.build(
            [{"name": "史家营乡政府食堂屋顶光伏发电项目", "problem": cap3, "rectify": cap3,
              "before": [(900, 1200)] * 4, "after": [(900, 1200)] * 4} for _ in range(3)]
        )
        xml, styles = xml_of(t1)
        assert xml.count("<w:tbl>") == 1
        tbls = table_parts(xml)
        rows = row_parts(tbls[0])
        assert len(rows) == 4
        # 页面设置
        assert '<w:pgSz w:w="11906" w:h="16838"/>' in xml
        assert 'w:top="1082"' in xml and 'w:bottom="1082"' in xml
        assert 'w:left="1440"' in xml and 'w:right="1440"' in xml
        # 表格属性
        assert '<w:tblW w:w="8779" w:type="dxa"/>' in xml
        assert '<w:jc w:val="center"/>' in xml
        assert '<w:tblLayout w:type="fixed"/>' in xml
        assert '<w:tblBorders>' in xml and 'w:sz="4"' in xml
        assert '<w:gridCol w:w="1350"/><w:gridCol w:w="3714"/><w:gridCol w:w="3715"/>' in xml
        assert re.search(r'<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108"', xml)
        # 表头行：重复、最小高 481、cantSplit、文字加粗
        assert '<w:tblHeader/>' in rows[0] and '<w:trHeight w:val="481" w:hRule="atLeast"/>' in rows[0]
        assert '<w:cantSplit/>' in rows[0]
        assert '<w:b/>' in rows[0] and "项目名称" in rows[0] and "整改前照片" in rows[0] and "整改后照片" in rows[0]
        # 数据行：最小高 3855、cantSplit
        for r in rows[1:]:
            assert '<w:cantSplit/>' in r
            assert '<w:trHeight w:val="3855" w:hRule="atLeast"/>' in r
            assert '<w:b/>' not in r
        # 单元格宽度、内边距、垂直居中
        for tr in rows[1:]:
            cells = re.findall(r"<w:tc>.*?</w:tc>", tr, re.S)
            assert len(cells) == 3
            for tc, w in zip(cells, ("1350", "3714", "3715")):
                assert f'<w:tcW w:type="dxa" w:w="{w}"/>' in tc or f'<w:tcW w:w="{w}" w:type="dxa"/>' in tc
                assert '<w:vAlign w:val="center"/>' in tc
        # 字体：中文 仿宋_GB2312、西文 Times New Roman、小四=24 半磅、居中、单倍行距、首行缩进 0
        assert 'w:eastAsia="仿宋_GB2312"' in xml and 'w:ascii="Times New Roman"' in xml
        assert not re.search(r'<w:sz w:val="(?!24")\d+"/>', tbls[0])
        assert 'w:line="240" w:lineRule="auto"' in xml
        assert '<w:ind w:firstLine="0"' in xml
        assert '<w:jc w:val="center"/>' in xml
        # 相邻同名三行合并：第 1 行 restart 有名称，后 2 行 continue 且无文字
        assert rows[1].count('w:vMerge w:val="restart"') == 1
        assert len(re.findall(r'<w:vMerge(?:\s*/>)', rows[1])) == 0
        for r in rows[2:]:
            assert re.search(r"<w:vMerge/>", r) and "史家营乡" not in r
        # T1 图片显示尺寸 2.1×2.8 cm，共 3×8=24 张
        ext = extents_cm(xml)
        assert len(ext) == 24 and all(approx(a, 2.1) and approx(b, 2.8) for a, b in ext)
        # 照片在题注下方（同格）

        # T2：6 行题注 + 4 张照片仍 3 行一页，图片高度约 2.107
        cap6 = "测" * 84
        t2 = B.build(
            [{"name": "项目一", "problem": cap6, "rectify": cap6,
              "before": [(900, 1200)] * 4, "after": [(900, 1200)] * 4} for _ in range(3)]
        )
        xml2, _ = xml_of(t2)
        assert xml2.count("<w:tbl>") == 1 and len(row_parts(table_parts(xml2)[0])) == 4
        e2ext = extents_cm(xml2)
        assert all(approx(b, 2.107, 0.002) for _, b in e2ext)

        # T3/T6：4 条和 5 条分页 3+1、3+2；页首重新显示项目名，页内继续合并
        names = ["甲", "甲", "乙", "乙", "乙", "乙", "乙"]
        more = [
            {"name": n, "problem": f"问题{i}", "rectify": "", "before": [(900, 1200)] * 2, "after": []}
            for i, n in enumerate(names)
        ]
        new = more
        d7 = B.build(new)
        x7, _ = xml_of(d7)
        tp = table_parts(x7)
        assert len(tp) == 3
        rows_per = [len(row_parts(t)) for t in tp]
        assert rows_per == [4, 4, 2], rows_per  # 每表 1 表头 + 每页数据行
        p1 = row_parts(tp[0])
        p2 = row_parts(tp[1])
        p3 = row_parts(tp[2])
        # 第 1 页：甲 restart / 甲 continue / 乙 restart
        assert 'w:vMerge w:val="restart"' in p1[1] and ">甲<" in p1[1]
        assert re.search(r"<w:vMerge/>", p1[2]) and ">甲<" not in p1[2]
        assert 'w:vMerge w:val="restart"' in p1[3] and ">乙<" in p1[3]
        # 第 2 页首行是乙（跨页重显名称并 restart），后续两行 continue
        assert 'w:vMerge w:val="restart"' in p2[1] and ">乙<" in p2[1]
        assert re.search(r"<w:vMerge/>", p2[2]) and re.search(r"<w:vMerge/>", p2[3])
        assert ">乙<" not in p2[2] and ">乙<" not in p2[3]
        # 第 3 页首行乙重新 restart 显示完整名称
        assert 'w:vMerge w:val="restart"' in p3[1] and ">乙<" in p3[1]
        d4 = B.build(new[:4])
        x4, _ = xml_of(d4)
        assert [len(row_parts(t)) for t in table_parts(x4)] == [4, 2]
        # 页间有分页符
        assert '<w:br w:type="page"/>' in x7
        # 不重排：单元格文本顺序与输入一致
        texts = ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", tp[i])) for i in range(3)]
        assert "问题0" in texts[0] and "问题3" in texts[1] and "问题6" in texts[2]

        # T5：中间隔着其他项目的同名项目不合并
        t5 = B.build(
            [{"name": n, "problem": f"问题{i}", "before": [(900, 1200)], "after": []}
             for i, n in enumerate(["甲", "乙", "甲"])]
        )
        x5, _ = xml_of(t5)
        r5 = row_parts(table_parts(x5)[0])
        assert all('w:vMerge w:val="restart"' in r for r in r5[1:])

        # T7 / T8 / 0 张整改前：未反馈、3 张布局、整改前空照片
        t7 = B.build(
            [
                {"name": "项目A", "problem": "问题A", "rectify": "不应出现的整改说明", "before": [(900, 1200)], "after": []},
                {"name": "项目B", "problem": "问题B", "rectify": "已整改", "before": [(900, 1200)] * 3, "after": [(900, 1200)] * 3},
                {"name": "项目C", "problem": "只有题注没有照片", "rectify": "整改C", "before": [], "after": [(900, 1200)]},
            ]
        )
        x8, _ = xml_of(t7)
        tt = cell_texts(table_parts(x8)[0])
        assert tt[1][2] == "未反馈" and "不应出现的整改说明" not in x8
        assert tt[3][1] == "只有题注没有照片" and tt[3][2] == "整改C"
        assert "问题B" in tt[2][1]
        # 3 张：共 1 + 3 + 0 + 0 + 3 + 1 = 8 张：单张为 4.628×6.17，3 张的 6 张为 2.1×2.8；第 2 行只有 1 张靠左槽（由 tab 位置保证）
        ext7 = extents_cm(x8)
        assert len(ext7) == 8
        assert ext7[0] == (4.628, 6.17) and ext7[-1] == (4.628, 6.17)
        assert all(approx(a, 2.1) and approx(b, 2.8) for a, b in ext7[1:7])
        # tab 位置：3.07 槽宽时两槽中心 1.535 / 4.635 cm = 870 / 2628 twips
        assert '<w:tab w:pos="870" w:val="center"/><w:tab w:pos="2628" w:val="center"/>' in x8
        # 3 张的格子：两张一行（2 个 drawing）后另一段只有 1 个 drawing；4 张为 2+2
        b_cell = re.findall(r"<w:tc>.*?</w:tc>", row_parts(table_parts(x8)[0])[2], re.S)[1]
        paras = re.findall(r"<w:p>.*?</w:p>", b_cell, re.S)
        counts = [p.count("<w:drawing>") for p in paras]
        assert counts == [0, 2, 1], counts

        # T9：2 张并列 / 单张放大
        t9 = B.build(
            [{"name": "单张", "problem": "问题", "rectify": "整改", "before": [(900, 1200)], "after": [(900, 1200)]},
             {"name": "两张", "problem": "问题", "rectify": "整改", "before": [(900, 1200)] * 2, "after": [(900, 1200)] * 2}]
        )
        x9, _ = xml_of(t9)
        ext9 = extents_cm(x9)
        assert ext9[0] == (4.628, 6.17) and ext9[1] == (4.628, 6.17)
        assert all(approx(a, 3.07) and approx(b, 4.093) for a, b in ext9[2:])

        # T10：R=2、列宽 6.0；图片框宽 2.795，3:4 图 2.1×2.8；4:3 横图 2.795×2.096
        cfg10 = layout.check_config(2, (2.38, 6.0, 6.0), 6.8)
        t10 = B.build(
            [{"name": f"项目{i}", "problem": cap3, "rectify": cap3,
              "before": [(900, 1200)] * 4, "after": [(1600, 1200)] * 4} for i in range(3)],
            cfg=cfg10,
        )
        x10, _ = xml_of(t10)
        assert [len(row_parts(t)) for t in table_parts(x10)] == [3, 2]
        assert '<w:gridCol w:w="1349"/><w:gridCol w:w="3402"/><w:gridCol w:w="3402"/>' in x10
        ext10 = extents_cm(x10)
        assert len(ext10) == 24
        for base in (0, 8, 16):
            assert all(approx(a, 2.1) and approx(b, 2.8) for a, b in ext10[base:base + 4])
            assert all(approx(a, 2.795) and approx(b, 2.096, 0.003) for a, b in ext10[base + 4:base + 8])

        # 页边距/版心、段落与文字格式、Normal 样式
        assert 'w:eastAsia="仿宋_GB2312"' in styles
        assert 'w:ascii="Times New Roman"' in styles
        assert '<w:sz w:val="24"/>' in styles

        # 名称为空或过长：项目名估算
        e_proj = layout.layout_entry("长" * 20, "问题", "整改", [], [], cfg)
        assert e_proj["project_lines"] == 5

    print("photo table checks passed")


if __name__ == "__main__":
    check()
