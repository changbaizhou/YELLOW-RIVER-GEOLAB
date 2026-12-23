from io import BytesIO
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_refs
import notebook


class NotebookTests(unittest.TestCase):
    def test_round_trip(self):
        cards = [
            dict(sentence="甲研究采用断面法。", reference="甲作者. 甲研究.", page=9,
                 quote="仅供比对的原文", digest="private-digest", document="local-file.pdf"),
            dict(sentence="乙研究考虑不同流量", reference="乙作者. 乙研究.", page="3"),
            dict(sentence="甲研究的时间间隔如何？", reference=" [8]  甲作者. 甲研究. ", page=10),
        ]
        data = notebook.create("黄河下游研究摘记", cards)
        rows, count = check_refs.rows_from_doc(BytesIO(data))
        self.assertEqual(count, 2)
        self.assertEqual([r[4] for r in rows], [1, 2, 1])
        self.assertEqual([r[2] for r in rows], ["1", "2", "1"])
        self.assertTrue(all(r[5] == "结构匹配" for r in rows))
        self.assertEqual(rows[0][6], "甲研究采用断面法（PDF 第 9 页）[1]。")
        self.assertEqual(rows[1][6], "乙研究考虑不同流量（PDF 第 3 页）[2]。")
        self.assertEqual(rows[2][6], "甲研究的时间间隔如何（PDF 第 10 页）[1]？")
        self.assertEqual(rows[0][7], "[1]甲作者. 甲研究.")
        doc = Document(BytesIO(data))
        self.assertEqual(doc.paragraphs[0].text, "黄河下游研究摘记")
        for p in doc.paragraphs[1:4]:
            self.assertTrue(all(run.font.superscript for run in p.runs[2:-1]))
        for number, p in enumerate(doc.paragraphs[-2:], 1):
            mark = p._p.find(qn("w:bookmarkStart"))
            self.assertEqual(mark.getnext().find(qn("w:t")).text, str(number))
            self.assertEqual(mark.getnext().getnext().tag, qn("w:bookmarkEnd"))
        with ZipFile(BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode()
            for key in ("quote", "digest", "document"):
                self.assertNotIn(cards[0][key], xml)

    def test_bad_cards(self):
        card = dict(sentence="一句摘记", reference="完整题录", page=1)
        for cards in ([], [None], [dict(card, page=-2)], [dict(card, sentence=" ")],
                      [dict(card, reference="[2]")], [dict(card, page="3.5")]):
            with self.subTest(cards=cards), self.assertRaises(ValueError):
                notebook.create("", cards)


if __name__ == "__main__":
    unittest.main()
