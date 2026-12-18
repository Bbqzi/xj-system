"""整改照片表（Word）版式规则：A4、三列、每页固定行数、题注与照片槽位计算。

数值与公式依据《整改照片表导出工具_AI实现规格 v2》（2026-12-17），长度单位 cm。
录入校验与 Word 导出、自测脚本共用本模块，避免口径不一致。
"""

import math
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

PAGE_W = 21.0
PAGE_H = 29.7
MARGIN_TB = 1.91
MARGIN_LR = 2.54
BODY_W = 15.92
BODY_H = 25.88

HEADER_H = 0.868          # 预算用表头估算高度（实测渲染约 0.868）
HEADER_MIN_H = 0.848      # 表头行高最小值（twips 481）
DEFAULT_ROWS = 3
DEFAULT_WIDTHS = (2.38, 6.55, 6.55)
DEFAULT_WIDTH_TWIPS = (1350, 3714, 3715)
DEFAULT_MIN_ROW = 6.80

CELL_PAD = 0.19
CELL_PAD_TWIPS = 108
FONT_PT = 12.0            # 小四
LINE_H = 0.55             # 单倍行距下一行约 0.55 cm
BASE_H = 0.423
PHOTO_GAP = 0.40          # 两行照片之间的垂直间隙
SLOT_GAP = 0.03           # 同行两个照片槽位之间的间隙
MIN_PHOTO_H = 2.0         # 照片可用高度绝对下限（h_cap 不得低于此值）
FRAME_MAX_W = 3.0         # 3～4 张照片时每张照片的基准框最大宽度
H_CAP_MAX_K2 = 2.8        # 3～4 张照片时可用高度上限（基准框高）
MAX_PHOTOS = 4
MIN_PHOTOS_AFTER_FEEDBACK = 1
MAX_LINES = 6

CM_PER_PT = 2.54 / 72.0
PT_PER_CM = 72.0 / 2.54
TWIPS_PER_CM = 1440.0 / 2.54


class LayoutError(ValueError):
    """配置或数据不满足版式硬约束。"""


def twips(cm):
    return int(round(cm * TWIPS_PER_CM))


def _num(v, default, name):
    if v is None:
        return default
    if isinstance(v, str):
        v = v.strip()
        if not v:
            return default
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise LayoutError(f"配置错误：{name}需要填写数字")
    if not math.isfinite(f):
        raise LayoutError(f"配置错误：{name}需要填写有效数字")
    return f


def parse_config(rows="", widths="", min_row_height=""):
    """把用户可填的配置文本解析并校验，返回规范化配置。空值取默认。"""
    if rows is None or str(rows).strip() == "":
        r = DEFAULT_ROWS
    else:
        txt = str(rows).strip()
        if not re.fullmatch(r"\d+", txt):
            raise LayoutError("配置错误：每页数据行数必须为正整数")
        r = int(txt)
    if widths is None or str(widths).strip() == "":
        w = DEFAULT_WIDTHS
    else:
        parts = [p for p in re.split(r"[,，、\s]+", str(widths).strip()) if p]
        if len(parts) != 3:
            raise LayoutError("配置错误：列宽需填写 3 个用逗号分隔的数字（厘米）")
        try:
            w = tuple(float(p) for p in parts)
        except ValueError:
            raise LayoutError("配置错误：列宽需要填写数字（厘米）")
    m = _num(min_row_height, DEFAULT_MIN_ROW, "数据行最小行高")
    return check_config(r, w, m)


def check_config(rows_per_page=DEFAULT_ROWS, widths=DEFAULT_WIDTHS, min_row_height=DEFAULT_MIN_ROW):
    if isinstance(rows_per_page, bool) or not isinstance(rows_per_page, int):
        raise LayoutError("配置错误：每页数据行数必须为正整数")
    if rows_per_page < 1:
        raise LayoutError("配置错误：每页数据行数必须为正整数")
    widths = tuple(float(x) for x in widths)
    if len(widths) != 3:
        raise LayoutError("配置错误：表格固定为三列，需要 3 个列宽")
    if any(not math.isfinite(x) or x <= 0 for x in widths):
        raise LayoutError("配置错误：列宽必须为正数")
    if sum(widths) > BODY_W + 1e-9:
        raise LayoutError(
            f"配置错误：三列宽度合计 {sum(widths):.2f} cm，超过版心宽度 {BODY_W:.2f} cm"
        )
    min_row_height = float(min_row_height)
    if not math.isfinite(min_row_height) or min_row_height <= 0:
        raise LayoutError("配置错误：数据行最小行高必须为正数")
    if HEADER_H + rows_per_page * min_row_height > BODY_H + 1e-9:
        raise LayoutError(
            f"配置错误：表头 {HEADER_H:.3f} cm 加 {rows_per_page} 行 × 最小行高 "
            f"{min_row_height:.2f} cm 超过版心高度 {BODY_H:.2f} cm，无法保证每页 {rows_per_page} 行"
        )
    for j, w in enumerate(widths):
        inner = w - 2 * CELL_PAD
        if inner <= 0.3:
            raise LayoutError(f"配置错误：第 {j + 1} 列列宽 {w:.2f} cm 过窄，扣除内边距后放不下内容")
    # 表头文字与“未反馈”都须保持一行，否则表头高度与行高假设失效。
    need = [
        (0, "项目名称", "第 1 列表头「项目名称」"),
        (1, "整改前照片", "第 2 列表头「整改前照片」"),
        (2, "整改后照片", "第 3 列表头「整改后照片」"),
        (1, "未反馈", "第 2 列文字「未反馈」"),
        (2, "未反馈", "第 3 列文字「未反馈」"),
    ]
    for j, sample, label in need:
        inner = widths[j] - 2 * CELL_PAD
        req = width_for_text(sample)
        if inner + 1e-9 < req:
            raise LayoutError(
                f"配置错误：第 {j + 1} 列净宽 {inner:.2f} cm 放不下{label}（至少 {req:.2f} cm）"
            )
    budget = (BODY_H - HEADER_H) / rows_per_page
    return {
        "rows": rows_per_page,
        "widths": widths,
        "min_row": min_row_height,
        "budget": budget,
    }


def width_for_text(text, bold=False):
    """单行不换行时的文字宽度（cm），用于校验列宽是否放得下表头。"""
    total_pt = 0.0
    for tok in _tokens(str(text)):
        total_pt += _token_width_pt(tok)
    return total_pt * CM_PER_PT


@lru_cache(maxsize=1)
def _times_font():
    windir = os.environ.get("WINDIR") or "C:/Windows"
    path = Path(windir) / "Fonts" / "times.ttf"
    if not path.exists():
        return None
    try:
        from PIL import ImageFont

        return ImageFont.truetype(str(path), 1200)
    except Exception:
        return None


_FALLBACK_ASCII_PT = {
    " ": 3.0,
    ".": 3.0,
    ",": 3.0,
    ":": 3.0,
    ";": 3.0,
    "i": 3.3,
    "l": 3.3,
    "j": 3.3,
    "I": 4.0,
    "1": 6.0,
    "0": 6.0,
    "m": 9.3,
    "w": 8.7,
    "M": 10.7,
    "W": 11.3,
}


def _is_wide(ch):
    return unicodedata.east_asian_width(ch) in ("W", "F")


@lru_cache(maxsize=16384)
def _token_width_pt(tok):
    if len(tok) == 1 and _is_wide(tok):
        return FONT_PT
    total = 0.0
    font = _times_font()
    if font is not None:
        try:
            return float(font.getlength(tok)) / 100.0
        except Exception:
            pass
    for ch in tok:
        if _is_wide(ch):
            total += FONT_PT
        elif ch in _FALLBACK_ASCII_PT:
            total += _FALLBACK_ASCII_PT[ch]
        else:
            total += 6.0 if ch.isupper() or ch.isdigit() else 5.3
    return total


def _tokens(paragraph):
    out = []
    buf = ""
    for ch in paragraph:
        if ch == "\t":
            ch = " "
        if ch == " ":
            if buf:
                out.append(buf)
                buf = ""
            out.append(" ")
        elif _is_wide(ch):
            if buf:
                out.append(buf)
                buf = ""
            out.append(ch)
        else:
            buf += ch
    if buf:
        out.append(buf)
    return out


def _wrap_paragraph(paragraph, avail_pt):
    lines = 1
    cur = 0.0
    for tok in _tokens(paragraph):
        w = _token_width_pt(tok)
        if tok == " ":
            if cur > 0:
                cur = min(avail_pt, cur + w)
            continue
        if cur <= 1e-9 and w <= avail_pt + 1e-9:
            cur = w
            continue
        if cur + w <= avail_pt + 1e-9:
            cur += w
            continue
        if w <= avail_pt + 1e-9:
            lines += 1
            cur = w
            continue
        # 超长英文单词/串：Word 也会在字符间断开
        cur = 0.0
        for ch in tok:
            cw = _token_width_pt(ch)
            if cur > 1e-9 and cur + cw > avail_pt + 1e-9:
                lines += 1
                cur = cw
            else:
                cur += cw
    return lines


def caption_lines(text, col_width):
    """题注在给定列宽下的实际（估算）换行行数，至少为 1。"""
    inner = col_width - 2 * CELL_PAD
    if inner <= 0:
        raise LayoutError("配置错误：列宽过窄，放不下题注")
    avail_pt = inner * PT_PER_CM - 0.02
    total = 0
    for paragraph in str(text or "").replace("\r", "").split("\n"):
        total += _wrap_paragraph(paragraph, avail_pt)
    return max(1, total)


def _line_count_or_error(text, col_width, what):
    lines = caption_lines(text, col_width)
    if lines > MAX_LINES:
        raise LayoutError(f"{what}排版为 {lines} 行，超过最多 {MAX_LINES} 行，请精简文字")
    return lines


def cell_plan(n_photos, lines, col_width, budget):
    """单个照片格的排布参数。lines 为题注行数。"""
    if isinstance(n_photos, bool) or not isinstance(n_photos, int) or n_photos < 0 or n_photos > MAX_PHOTOS:
        raise LayoutError(f"每格照片最多 {MAX_PHOTOS} 张")
    if lines < 1 or lines > MAX_LINES:
        raise LayoutError(f"题注行数需在 1 至 {MAX_LINES} 行之间")
    inner = col_width - 2 * CELL_PAD
    if inner <= 0:
        raise LayoutError("配置错误：列宽过窄，放不下照片")
    base = {
        "n": n_photos,
        "lines": lines,
        "inner": inner,
        "pad": CELL_PAD,
        "k": 0,
        "h_cap": None,
        "box_w": None,
        "slot_w": None,
        "slots": [],
    }
    if n_photos == 0:
        return base
    slot_w = (inner - SLOT_GAP) / 2.0
    if n_photos <= 2:
        k = 1
        h_cap = min(inner, budget - LINE_H * lines - BASE_H)
        box_w = inner if n_photos == 1 else slot_w
        centers = [slot_w / 2.0, slot_w + SLOT_GAP + slot_w / 2.0]
    else:
        k = 2
        h_cap = min(H_CAP_MAX_K2, (budget - LINE_H * lines - (BASE_H + PHOTO_GAP)) / 2.0)
        box_w = min(FRAME_MAX_W, slot_w)
        centers = [slot_w / 2.0, slot_w + SLOT_GAP + slot_w / 2.0]
    if box_w <= 0 or slot_w <= 0:
        raise LayoutError("配置错误：列宽不足以放下照片槽位")
    if h_cap < MIN_PHOTO_H - 1e-9:
        raise LayoutError(
            f"题注 {lines} 行、照片 {n_photos} 张时照片可用高度仅 {max(h_cap, 0):.2f} cm，"
            f"低于 {MIN_PHOTO_H:.1f} cm 下限；请缩短题注、减少每页行数或加宽列宽"
        )
    base.update(
        k=k,
        h_cap=h_cap,
        box_w=box_w,
        slot_w=slot_w,
        slots=centers,
        rows=[list(range(min(2, n_photos)))]
        + ([list(range(2, n_photos))] if n_photos > 2 else []),
    )
    return base


def fit_photo(iw, ih, box_w, box_h):
    """等比缩放放入框内，不裁剪不拉伸。返回显示宽高（cm）。"""
    if not iw or not ih or iw <= 0 or ih <= 0:
        raise LayoutError("照片尺寸无效，无法排版")
    scale = min(box_w / iw, box_h / ih)
    return iw * scale, ih * scale


def layout_entry(project_name, problem_text, rectify_text, before_sizes, after_sizes, cfg):
    """计算一条记录（表格一行）的全部尺寸与校验。

    before_sizes / after_sizes：[(宽, 高), ...] 按原图等比后的像素尺寸（只需比例正确）。
    返回的 before/after 中 photos 的 width/height 为显示厘米。
    """
    widths = cfg["widths"]
    budget = cfg["budget"]
    min_row = cfg["min_row"]

    p_lines = _line_count_or_error(project_name, widths[0], "项目名称")
    p_height = BASE_H + LINE_H * p_lines

    def make_cell(text, sizes, col_width, what):
        if len(sizes) > MAX_PHOTOS:
            raise LayoutError(f"{what}有 {len(sizes)} 张照片，超过每格最多 {MAX_PHOTOS} 张")
        lines = _line_count_or_error(text, col_width, f"{what}题注")
        plan = cell_plan(len(sizes), lines, col_width, budget)
        shown = []
        for iw, ih in sizes:
            if plan["n"] == 0:
                break
            w, h = fit_photo(iw, ih, plan["box_w"], plan["h_cap"])
            # 防止浮点误差超过上限
            if h > plan["h_cap"]:
                ratio = plan["h_cap"] / h
                w, h = w * ratio, h * ratio
            shown.append({"width": w, "height": h})
        h_max = max([p["height"] for p in shown], default=0.0)
        cell_h = BASE_H + LINE_H * lines + plan["k"] * h_max + (PHOTO_GAP if plan["k"] == 2 else 0.0)
        cell = dict(plan)
        cell.update(text=text, photos=shown, h_max=h_max, height=cell_h, col_width=col_width)
        return cell

    before = make_cell(problem_text, before_sizes, widths[1], "整改前照片")
    if len(after_sizes) == 0:
        lines = 1
        plan = cell_plan(0, lines, widths[2], budget)
        after = dict(plan)
        after.update(
            text="未反馈",
            photos=[],
            h_max=0.0,
            height=BASE_H + LINE_H * 1,
            col_width=widths[2],
            unfed=True,
        )
    else:
        after = make_cell(rectify_text, after_sizes, widths[2], "整改后照片")
        after["unfed"] = False

    height = max(min_row, p_height, before["height"], after["height"])
    if height > budget + 0.001:
        raise LayoutError(
            f"行高估算 {height:.3f} cm 超过单行预算 {budget:.3f} cm（项目名称 {p_lines} 行、"
            f"题注 {before['lines']}/{after['lines']} 行），无法保证每页 {cfg['rows']} 行"
        )
    return {
        "project": project_name,
        "project_lines": p_lines,
        "before": before,
        "after": after,
        "height": height,
    }


def paginate(entries, rows_per_page):
    return [entries[i : i + rows_per_page] for i in range(0, len(entries), rows_per_page)]


def check_entry_input(problem_text=None, rectify_text=None, before_count=None, after_count=None):
    """录入端的快速校验（按默认列宽 6.55 cm），返回各列题注估算行数。

    整改前照片 0～4 张；整改后照片 1～4 张；题注最多 6 行。
    """
    widths = DEFAULT_WIDTHS
    if before_count is not None:
        if before_count < 0 or before_count > MAX_PHOTOS:
            raise LayoutError(f"每条隐患的整改前照片最多 {MAX_PHOTOS} 张")
    if after_count is not None:
        if after_count < MIN_PHOTOS_AFTER_FEEDBACK or after_count > MAX_PHOTOS:
            raise LayoutError(f"整改后照片需上传 {MIN_PHOTOS_AFTER_FEEDBACK} 至 {MAX_PHOTOS} 张")
    out = {}
    if problem_text is not None:
        out["problem"] = caption_lines(problem_text, widths[1])
        if out["problem"] > MAX_LINES:
            raise LayoutError(
                f"问题描述按第 2 列宽度排版为 {out['problem']} 行，超过最多 {MAX_LINES} 行，请精简文字"
            )
    if rectify_text is not None:
        out["rectify"] = caption_lines(rectify_text, widths[2])
        if out["rectify"] > MAX_LINES:
            raise LayoutError(
                f"整改说明按第 3 列宽度排版为 {out['rectify']} 行，超过最多 {MAX_LINES} 行，请精简文字"
            )
    return out
