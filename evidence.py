"""本机 PDF 文字层检索。页码从 PDF 首页算起，检索结果只用于定位。"""
from collections import Counter
import io
import math
import re
import unicodedata

from pypdf import PdfReader


def extract(data: bytes) -> dict:
    """每一页占一个元素，保留空页，以免后面的 PDF 页码错位。"""
    if not isinstance(data, bytes) or b"%PDF-" not in data[:1024]:
        raise ValueError("请选择有效的 PDF 文件。")
    if len(data) > 50 * 1024 * 1024:
        raise ValueError("单份 PDF 限 50 MiB，请分册处理。")
    try:
        doc = PdfReader(io.BytesIO(data), strict=False)
        locked = doc.is_encrypted
        count = 0 if locked else len(doc.pages)
    except Exception as exc:
        raise ValueError("PDF 无法解析，请核实文件是否损坏或已加密。") from exc
    if locked:
        raise ValueError("加密文件无法建立索引，请使用有权读取的未加密 PDF。")
    if not 1 <= count <= 500:
        raise ValueError("单份 PDF 需有 1～500 页，请检查文件或分册处理。")

    pages, failures, empty = [], [], []
    size = 0
    for i in range(count):
        try:
            s = doc.pages[i].extract_text() or ""
            s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s).strip()
        except Exception:
            s = ""
            failures.append(i+1)
        else:
            if not re.search(r"[\u3400-\u9fffA-Za-z]{2}", re.sub(r"\s+", "", s)):
                empty.append(i+1)
        size += len(s)
        if size > 2_500_000 or len(s) > 60_000:
            raise ValueError("文字层超过单页6万字符或全篇250万字符的限制，请拆分或检查文字层。")
        pages.append(s)
    notes = []
    for ids, msg in [(failures, "文字解析异常"), (empty, "未识别到连续文字，图表或扫描页建议人工检查或先做OCR")]:
        if ids:
            examples = "、".join(str(i) for i in ids[:12]) + ("等" if len(ids)>12 else "")
            notes.append(f"{len(ids)}页{msg}（PDF第{examples}页）。")
    return {"pages": count, "text": pages, "notes": notes}


def _terms(q):
    # 空格、逗号分词，完整中文短语按字面搜索，不要求给中文正文分词。
    clean = unicodedata.normalize("NFKC", q).casefold()
    raw = re.split(r"[\s,、;]+", clean)
    return list(dict.fromkeys(s for s in raw if any(c.isalnum() for c in s)))


def _index(text):
    # 只对匹配串折叠空白和全半角。片段按原字符坐标截取，保留原文数字与单位。
    chars, offsets = [], []
    for i, char in enumerate(text):
        if char.isspace() or char in "\u00ad\u200b\ufeff":
            continue
        folded = unicodedata.normalize("NFKC", char).casefold()
        if folded.isdecimal() and i and text[i-1].isspace() and chars and chars[-1].isdecimal():
            chars.append(" ")
            offsets.append(i-1)
        chars.append(folded)
        offsets.extend([i]*len(folded))
    return "".join(chars), offsets


def _window(content, terms):
    """同页包含所有词，择取最紧凑的一组命中位置。"""
    if not all(t in content for t in terms):
        return None
    positions = []
    counts = []
    for k, term in enumerate(terms):
        pattern = re.escape(term)
        if term.isdecimal():
            pattern = r"(?<!\d)" + pattern + r"(?!\d)"
        hits = [m.start() for m in re.finditer(pattern, content)]
        if not hits:
            return None
        positions.extend((start, k) for start in hits)
        counts.append(len(hits))
    positions.sort()
    current = Counter()
    first, best_len = 0, len(content)+1
    best = (0, len(positions))
    for idx, (right, k) in enumerate(positions):
        current[k] += 1
        while len(current) == len(terms):
            left, other = positions[first]
            span = right-left+len(terms[k])
            if span < best_len:
                best_len, best = span, (first, idx+1)
            current[other] -= 1
            if not current[other]:
                del current[other]
            first += 1
    chosen = {}
    for pos, k in positions[best[0]:best[1]]:
        chosen.setdefault(k, pos)
    spans = sorted((pos, pos+len(terms[k])) for k,pos in chosen.items())
    # 紧密共现优先，同等间距下多次提及者略优于单次。
    score = sum(math.log1p(min(n,8)) for n in counts)/len(terms) - 3*math.log1p(best_len/40)
    return score, spans


def _snippet(text, offsets, spans):
    margin = max(15, 115//len(spans))
    windows = []
    for a, b in spans:
        start, stop = max(0,offsets[a]-margin), min(len(text),offsets[b-1]+1+margin)
        if windows and start <= windows[-1][1] + 16:
            windows[-1][1] = max(stop, windows[-1][1])
        else:
            windows.append([start,stop])
    body = " […] ".join(re.sub(r"\s+", " ", text[x:y]) for x,y in windows)
    return ("…" if windows[0][0] else "") + body + ("…" if windows[-1][1]<len(text) else "")


def search(documents: list[dict], query, limit=30) -> list[dict]:
    """返回同页的关键词证据。每个文献页最多一行，[] 表示无命中。"""
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 160:
        raise ValueError("请输入1～160个字符的检索词。")
    terms = _terms(query)
    if not 1 <= len(terms) <= 12:
        raise ValueError("请输入1～12个关键词，空格或逗号分隔。")
    if not re.fullmatch(r"\d{1,3}", str(limit)) or not 1 <= int(limit) <= 100:
        raise ValueError("检索条数应为1～100的整数。")
    results = []
    for doc in documents:
        if not isinstance(doc, dict) or not isinstance(doc.get("text"), list):
            raise ValueError("每篇文献需提供逐页文字列表。")
        for i, text in enumerate(doc["text"], 1):
            if not isinstance(text, str):
                raise ValueError("PDF索引中的每个页面都应为字符串。")
            if not text:
                continue
            # 全库扫描先做快速预筛，仅命中页生成偏移表。
            clean = re.sub(r"[\s\u00ad\u200b\ufeff]", "", unicodedata.normalize("NFKC", text).casefold())
            if not all(t in clean for t in terms):
                continue
            content, offsets = _index(text)
            found = _window(content, terms)
            if found:
                score, spans = found
                results.append((score, {
                    "文献": str(doc.get("title") or "未命名文献"),
                    "PDF页": i,
                    "原文片段": _snippet(text, offsets, spans),
                    "命中词": "、".join(terms),
                }))
    results.sort(key=lambda pair: -pair[0])
    return [r for score,r in results[:int(limit)]]
