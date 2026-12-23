from io import BytesIO
from pathlib import Path
import sys
import unittest

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import eds

SOURCE = ROOT.parent / "Eds_YellowRiver_1966-2014" / "Eds_YellowRiver_1966-2014.xlsx"


def workbook(change=None):
    book = openpyxl.Workbook()
    for i, name in enumerate(("夹河滩", "高村", "泺口", "利津"), 2):
        sheet = book.create_sheet(f"Tab.{i}")
        sheet["A1"], sheet["A3"], sheet["X5"] = name, "Unit：m2", "年冲淤面积"
        sheet["A6"] = "Year"
        sheet.append(["年份", *(eds.PARTS * 3), "冲淤面积", "累积冲淤面积"])
        previous = 1965
        total = 0
        for year in range(1966, 2015):
            if 1990 <= year <= 2007 and (i == 2 or year != 2006):
                continue
            gap = year - previous
            total += 3
            sheet.append([year, 4 * gap, *([0] * 10), -gap, *([0] * 10), 3, *([0] * 10), 3, total])
            previous = year
    if change:
        addr, value = change
        book["Tab.3"][addr] = value
    result = BytesIO()
    book.save(result)
    book.close()
    return result.getvalue()


class EdsTests(unittest.TestCase):
    def test_annual_column_not_cumulative_or_seasonal_sum(self):
        data = eds.read(workbook())
        self.assertEqual(len(data["rows"]), 127)
        rows = {(r["站名"], r["年份"]): r for r in data["rows"]}
        self.assertNotIn(("夹河滩", 2006), rows)
        self.assertNotIn(("高村", 2007), rows)
        for station, year, gap in [("夹河滩", 2008, 19), ("高村", 2006, 17), ("利津", 2008, 2)]:
            row = rows[station, year]
            self.assertEqual(row["净冲淤面积_m2"], 3)
            self.assertIn(f"除以 {gap}", row["备注"])
        self.assertEqual(rows["高村", 2014]["备注"], "")

    def test_bad_workbook_or_uncached_formula(self):
        for src in (b"", b"invalid"):
            with self.assertRaises(ValueError):
                eds.read(src)
        for addr, value, message in [("AI8", 77, "11 个"), ("X8", "=3", "重算"),
                                     ("A9", 1966, "1967"), ("A3", "t", "单位")]:
            with self.subTest(cell=addr), self.assertRaisesRegex(ValueError, message):
                eds.read(workbook((addr, value)))

    @unittest.skipUnless(SOURCE.is_file(), "当前环境未附 Eds 原始工作簿")
    def test_published_workbook(self):
        records = eds.read(SOURCE.read_bytes())["rows"]
        rows = {(r["站名"], r["年份"]): r for r in records}
        self.assertEqual(len(rows), 127)
        self.assertEqual(sum(bool(r["备注"]) for r in records), 10)
        for r in records:
            self.assertAlmostEqual(sum(r[k] for k in eds.PARTS), r["净冲淤面积_m2"])
        self.assertAlmostEqual(rows["高村", 2006]["净冲淤面积_m2"], 13.16323172)
        self.assertAlmostEqual(rows["高村", 2008]["净冲淤面积_m2"], -357.8053)
        self.assertAlmostEqual(rows["高村", 2008]["左生产堤内高滩"], 11.25)
        self.assertIn("仅左生产堤内高滩", rows["高村", 2008]["备注"])
        self.assertEqual(rows["夹河滩", 1982]["右生产堤内高滩"], -61.9625)
        self.assertIn("不符", rows["夹河滩", 1982]["备注"])
        self.assertAlmostEqual(rows["夹河滩", 2009]["河底"], 869.055)
        for station in ("泺口", "利津"):
            for year in (2008, 2009):
                self.assertIn("累积值", rows[station, year]["备注"])


if __name__ == "__main__":
    unittest.main()
