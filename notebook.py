"""将逐句研究摘记与可跳转的文献题录写入 Word。"""

from io import BytesIO
import re

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


def _style(doc, name, face, size, color, *, bold=False):
    style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    style.base_style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.element.rPr.rFonts.set(qn("w:eastAsia"), face)
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = RGBColor.from_string(color)
    fmt = style.paragraph_format
    fmt.widow_control = True
    fmt.line_spacing = 1.5
    fmt.space_after = Pt(6)
    return fmt


def _layout(doc):
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.7)
    section.top_margin = section.bottom_margin = Cm(2.5)
    title = _style(doc, "笔记题名", "黑体", 19, "16364B", bold=True)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.keep_with_next = True
    title.space_after = Pt(18)
    body = _style(doc, "研究摘记", "宋体", 12, "172934")
    body.first_line_indent = Pt(24)
    head = _style(doc, "文献标题", "黑体", 14, "175970", bold=True)
    head.keep_with_next = True
    head.space_before = Pt(12)
    ref = _style(doc, "文献题录", "宋体", 10.5, "283D4A")
    ref.left_indent = Pt(31.5)
    ref.first_line_indent = Pt(-31.5)
    ref.tab_stops.add_tab_stop(Pt(31.5))
    ref.keep_together = True
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    page = OxmlElement("w:fldSimple")
    page.set(qn("w:instr"), " PAGE ")
    footer._p.append(page)


def _cite(p, number):
    # 书签只包住题录序号。CHARFORMAT 保证更新域后序号仍为上标。
    def superscript(text=""):
        run = p.add_run(text)
        run.font.superscript = True
        run.font.color.rgb = RGBColor.from_string("105F78")
        return run

    def marker(kind):
        element = OxmlElement("w:fldChar")
        element.set(qn("w:fldCharType"), kind)
        superscript()._r.append(element)

    superscript("[")
    marker("begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = f" REF _Ref{number} \\h \\* CHARFORMAT "
    superscript()._r.append(instruction)
    marker("separate")
    superscript(str(number))
    marker("end")
    superscript("]")


def _entry(p, number, reference):
    p.add_run("[")
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(number))
    start.set(qn("w:name"), f"_Ref{number}")
    p._p.append(start)
    p.add_run(str(number))
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(number))
    p._p.append(end)
    p.add_run("]\t" + reference)


def _clean(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def create(title: str, cards: list[dict]) -> bytes:
    """按摘记首次引用顺序编号，同一题录的 PDF 页码分别保留于各句。"""
    if not isinstance(cards, list) or not cards:
        raise ValueError("请至少添加一条研究摘记。")
    title = _clean(title) or "研究笔记"
    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    _layout(doc)
    doc.add_paragraph(title, "笔记题名")
    references = {}
    for index, card in enumerate(cards, 1):
        if not isinstance(card, dict):
            raise ValueError(f"第 {index} 条摘记格式不正确。")
        sentence = _clean(card.get("sentence"))
        reference = re.sub(r"^\[\d+\]\s*", "", _clean(card.get("reference")))
        page = str(card.get("page", "")).strip()
        if not re.fullmatch(r"[1-9]\d*", page):
            raise ValueError(f"第 {index} 条摘记的 PDF 页码应为正整数。")
        ending = sentence[-1:] if sentence.endswith(("。", "？", "！", ".", "!", "?")) else "。"
        sentence = sentence.removesuffix(ending).rstrip()
        if not sentence or not reference:
            raise ValueError(f"请填写第 {index} 条摘记的研究内容和完整题录。")
        number = references.setdefault(reference, len(references) + 1)
        p = doc.add_paragraph(sentence, "研究摘记")
        note = p.add_run(f"（PDF 第 {page} 页）")
        note.font.size = Pt(10.5)
        note.font.color.rgb = RGBColor.from_string("526876")
        _cite(p, number)
        p.add_run(ending)

    doc.add_paragraph("参考文献", "文献标题")
    for reference, number in references.items():
        _entry(doc.add_paragraph(style="文献题录"), number, reference)
    result = BytesIO()
    doc.save(result)
    return result.getvalue()
