"""构造内存 PDF，检查页码、文字抽取、空页、检索和错误处理。"""
import io
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import evidence


def sample_pdf(has_text):
    writer = PdfWriter()
    writer.add_blank_page(width=400, height=500)
    if has_text:
        p = writer.add_blank_page(width=400, height=500)
        n = NameObject
        font = DictionaryObject({n("/Type"): n("/Font"), n("/Subtype"): n("/Type1"),
                                 n("/BaseFont"): n("/Helvetica")})
        p[n("/Resources")] = DictionaryObject({n("/Font"): DictionaryObject({n("/F1"):font})})
        obj = DecodedStreamObject()
        obj.set_data(b"BT /F1 12 Tf 10 350 Td (Yellow River 2024) Tj ET")
        p[n("/Contents")] = writer._add_object(obj)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class EvidenceChecks(unittest.TestCase):
    def test_pdf_pages(self):
        data = evidence.extract(sample_pdf(True))
        self.assertEqual(data["pages"], 2)
        self.assertEqual(data["text"], ["", "Yellow River 2024"])
        self.assertTrue(data["notes"])
        result = evidence.search([{"title":"A", **data}], "yellow RIVER 2024")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["PDF页"], 2)

    def test_scanned(self):
        meta = evidence.extract(sample_pdf(False))
        self.assertEqual(meta["text"], [""])
        self.assertIn("OCR", meta["notes"][0])
        self.assertEqual(evidence.search([meta], "黄河"), [])

    def test_invalid(self):
        with self.assertRaises(ValueError):
            evidence.extract(b"other file")
        with self.assertRaises(ValueError):
            evidence.search([], "    ")
        with self.assertRaises(ValueError):
            evidence.search([], "黄河", limit=101)

    @patch("evidence.PdfReader")
    def test_too_many_pages(self, reader):
        reader.return_value.is_encrypted = False
        reader.return_value.pages = [None] * 501
        with self.assertRaisesRegex(ValueError, "500"):
            evidence.extract(b"%PDF-")

    def test_terms(self):
        docs = [{"title": "示例", "text": ["流量约为500 m³/s", "20 2024年黄河下游花\n园口流量 450 m³/s"]}]
        result = evidence.search(docs, "2024，黄河下游 花园口 m3/s")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["PDF页"], 2)
        self.assertIn("m³/s", result[0]["原文片段"])
        self.assertFalse(evidence.search(docs, "50"))
        self.assertFalse(evidence.search(docs, "500 450"))

    def test_order_and_gaps(self):
        docs = [{"title":"A","text":["岸坡"+"较"*500+"低"]},
                {"title":"B","text":["岸坡低"]}]
        result = evidence.search(docs, "岸坡 低")
        self.assertEqual([r["文献"] for r in result], ["B", "A"])
        self.assertIn("[…]", result[1]["原文片段"])
        self.assertEqual(len(evidence.search(docs, "岸坡 低", 1)), 1)


if __name__=="__main__":
    unittest.main()
