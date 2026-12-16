# -*- coding: utf-8 -*-
"""把运营教程 Markdown 转成 Word（python-docx）。"""
from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

SRC = Path(r"E:\seer研究室\work\赛尔号新手上路教程-运营版-2026-12-13.md")
OUT = Path(r"E:\seer研究室\work\赛尔号新手上路教程-运营版-2026-12-13.docx")

FONT_CN = "微软雅黑"
FONT_MONO = "Consolas"
DARK = RGBColor(0x22, 0x22, 0x22)
GRAY = RGBColor(0x66, 0x66, 0x66)
ACCENT = RGBColor(0x8B, 0x1A, 0x1A)


def set_cn(run, name=FONT_CN):
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    fonts.set(qn("w:eastAsia"), name)
    fonts.set(qn("w:ascii"), name)
    fonts.set(qn("w:hAnsi"), name)


def shade(cell, hexcolor):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hexcolor)
    tcpr.append(shd)


def add_runs(par, text, size=10.5, bold=False, color=DARK, italic=False, mono=False):
    text = text.replace("`", "")
    parts = re.split(r"(\*\*.+?\*\*)", text)
    for part in parts:
        if not part:
            continue
        is_bold = bold
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            part = part[2:-2]
            is_bold = True
        run = par.add_run(part)
        run.bold = is_bold
        run.italic = italic
        run.font.size = Pt(size)
        run.font.color.rgb = color
        set_cn(run, FONT_MONO if mono else FONT_CN)


def para(doc, text="", size=10.5, bold=False, color=DARK, italic=False,
         space_before=0, space_after=4, style=None, align=None, mono=False,
         indent=None):
    p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.line_spacing = 1.28
    if indent is not None:
        pf.left_indent = Cm(indent)
    if align is not None:
        p.alignment = align
    if text:
        add_runs(p, text, size=size, bold=bold, color=color, italic=italic, mono=mono)
    return p


def heading(doc, text, level):
    sizes = {1: 17, 2: 13.5, 3: 11.5}
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(14 if level == 1 else 10)
    pf.space_after = Pt(6)
    pf.keep_with_next = True
    add_runs(p, text, size=sizes[level], bold=True,
             color=ACCENT if level == 1 else DARK)
    if level == 1:
        ppr = p._p.get_or_add_pPr()
        borders = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:space"), "2")
        bottom.set(qn("w:color"), "C9A227")
        borders.append(bottom)
        ppr.append(borders)
    return p


def _weight(text):
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _col_widths(rows, total_cm=16.4, min_cm=2.2):
    cols = max(len(r) for r in rows)
    weights = []
    for ci in range(cols):
        widest = max((_weight(r[ci]) for r in rows if ci < len(r)), default=4)
        weights.append(max(widest, 6))
    total_w = sum(weights)
    widths = [max(min_cm, total_cm * w / total_w) for w in weights]
    scale = total_cm / sum(widths)
    if scale < 1:
        widths = [w * scale for w in widths]
    return widths


def add_table(doc, rows):
    header, body = rows[0], rows[1:]
    cols = max(len(r) for r in rows)
    table = doc.add_table(rows=1 + len(body), cols=cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    widths = _col_widths(rows)
    for ci, w in enumerate(widths):
        table.columns[ci].width = Cm(w)
        for row in table.rows:
            row.cells[ci].width = Cm(w)
    for ci in range(cols):
        cell = table.rows[0].cells[ci]
        cell.text = ""
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(1)
        add_runs(p, header[ci] if ci < len(header) else "", size=9, bold=True, color=DARK)
        shade(cell, "F2E9DA")
    for ri, row in enumerate(body, start=1):
        for ci in range(cols):
            cell = table.rows[ri].cells[ci]
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(1)
            add_runs(p, row[ci] if ci < len(row) else "", size=9)
    para(doc, "", size=2, space_after=2)


def add_footer(doc, text):
    section = doc.sections[0]
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(text + "    第 ")
    run.font.size = Pt(8)
    run.font.color.rgb = GRAY
    set_cn(run)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r = p.add_run()
    r.font.size = Pt(8)
    r._r.append(fld_begin)
    r._r.append(instr)
    r._r.append(fld_end)
    r2 = p.add_run(" 页")
    r2.font.size = Pt(8)
    r2.font.color.rgb = GRAY
    set_cn(r2)


def main():
    lines = SRC.read_text(encoding="utf-8").splitlines()
    doc = Document()
    sec = doc.sections[0]
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)

    normal = doc.styles["Normal"]
    normal.font.name = FONT_CN
    normal.font.size = Pt(10.5)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_CN)

    # 封面标题
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    title.paragraph_format.space_after = Pt(2)
    add_runs(title, "赛尔号 · 运营新手上路教程", size=26, bold=True, color=ACCENT)
    sub = doc.add_paragraph()
    sub.paragraph_format.space_after = Pt(2)
    add_runs(sub, "游戏机制版 ｜ 30 分钟听懂玩家在说什么", size=12, color=GRAY)
    meta = doc.add_paragraph()
    meta.paragraph_format.space_after = Pt(10)
    add_runs(meta, "内部培训资料 ｜ 2026-12-13 ｜ 依据本机图鉴库与游戏机制资料整理", size=9, color=GRAY)

    i = 0
    in_code = False
    table_buf: list[list[str]] = []

    def flush_table():
        nonlocal table_buf
        if table_buf:
            add_table(doc, table_buf)
            table_buf = []

    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        stripped = line.strip()

        # 代码块
        if stripped.startswith("```"):
            flush_table()
            in_code = not in_code
            i += 1
            continue
        if in_code:
            p = para(doc, line, size=9, mono=True, space_after=0, indent=0.4)
            i += 1
            continue

        # 表格
        if stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                i += 1
                continue
            table_buf.append(cells)
            i += 1
            continue
        else:
            flush_table()

        if not stripped:
            i += 1
            continue
        if stripped in ("---", "***"):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(4)
            ppr = p._p.get_or_add_pPr()
            borders = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "4")
            bottom.set(qn("w:space"), "1")
            bottom.set(qn("w:color"), "D9D9D9")
            borders.append(bottom)
            ppr.append(borders)
            i += 1
            continue

        m = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if m:
            level, text = len(m.group(1)), m.group(2)
            # 文档标题已在封面绘制，跳过首个一级标题避免重复
            if not (level == 1 and text.startswith("赛尔号 · 运营新手上路教程")):
                heading(doc, text, level)
            i += 1
            continue

        if stripped.startswith(">"):
            text = stripped.lstrip(">").strip()
            if text:
                para(doc, text, size=9.5, color=GRAY, italic=True, indent=0.3, space_after=2)
            i += 1
            continue

        if re.match(r"^[-*]\s+", stripped):
            text = re.sub(r"^[-*]\s+", "", stripped)
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.25
            add_runs(p, text, size=10.5)
            i += 1
            continue

        m = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if m:
            # 手写序号，避免 Word 列表编号跨节连续
            p = doc.add_paragraph()
            pf = p.paragraph_format
            pf.left_indent = Cm(0.95)
            pf.first_line_indent = Cm(-0.55)
            pf.space_before = Pt(0)
            pf.space_after = Pt(2)
            pf.line_spacing = 1.25
            add_runs(p, f"{m.group(1)}. {m.group(2)}", size=10.5)
            i += 1
            continue

        para(doc, stripped, size=10.5, space_after=4)
        i += 1

    flush_table()
    add_footer(doc, "赛尔号运营新手上路教程 · 2026-12-13")
    doc.save(OUT)
    print("saved", OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
