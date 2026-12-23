from io import BytesIO
import json
from pathlib import Path
import sys
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from digitize import trace


def image_bytes(im, fmt="PNG", **kw):
    buf=BytesIO()
    im.save(buf,format=fmt,**kw)
    return buf.getvalue()


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.im=Image.new("RGB",(160,90),"#ffffff")
        for x,r in [(30,20),(31,21),(31,22),(32,22),(32,45),(34,55)]:
            self.im.putpixel((x,r),(200,10,10))
        self.args=dict(p1=[30,60,0,70],p2=[34,10,100,80],color="#c80a0a",tolerance=0)

    def test_segments(self):
        result,png=trace(image_bytes(self.im),self.args)
        json.dumps(result,allow_nan=False)
        self.assertEqual((result["matched"],result["ambiguous"],result["missing"]),(3,1,1))
        rows=result["rows"]
        self.assertEqual([r["分段号"] for r in rows],[1,1,None,None,2])
        self.assertEqual([r["起点距_m"] for r in rows],[0,25,50,75,100])
        self.assertEqual(rows[1]["像素行"],21.5)
        self.assertAlmostEqual(rows[1]["高程_m"],77.7)
        self.assertEqual(rows[2]["候选像素行"],"22 / 45")
        self.assertIsNone(rows[2]["高程_m"])
        self.assertIsNone(rows[3]["高程_m"])
        with Image.open(BytesIO(png)) as im:
            self.assertEqual(im.size,(160,90))
            self.assertEqual(im.getpixel((30,20))[:3],(0,200,189))
            self.assertEqual(im.getpixel((32,45))[:3],(245,144,23))

    def test_reverse_axis_and_color(self):
        opts=dict(self.args,p1=[34,10,0,70],p2=[30,60,100,80],color=[201,11,11],tolerance=2,max_thickness=1)
        r,_=trace(image_bytes(self.im),opts)
        self.assertEqual(r["rows"][0]["像素列"],34)
        self.assertEqual(r["rows"][0]["高程_m"],79)
        self.assertEqual(r["rows"][3]["状态"],"线厚超限")
        self.assertEqual(r["ambiguous"],2)

    def test_transparent_no_match_and_candidates(self):
        im=Image.new("RGBA",(160,90),(200,10,10,0))
        m,_=trace(image_bytes(im),self.args)
        self.assertEqual(m["missing"],5)
        for y in range(10,61,2):
            im.putpixel((30,y),(200,10,10,255))
        m,_=trace(image_bytes(im),self.args)
        self.assertEqual(m["rows"][0]["候选数"],26)
        self.assertTrue(m["rows"][0]["候选像素行"].endswith("…"))

    def test_reject_bad_data(self):
        for invalid in (b"\x89PNG\r\n\x1a\n",b"x",image_bytes(self.im,"BMP")):
            with self.assertRaises(ValueError):
                trace(invalid,self.args)
        for kw in (dict(p2=[160,0,3,4]),dict(p2=[30,40,3,4]),dict(p1=None),dict(tolerance=256),
                   dict(color="#AB"),dict(max_thickness=1.8),dict(p1=[2,3,float("inf"),6])):
            with self.assertRaises(ValueError):
                trace(image_bytes(self.im),dict(self.args,**kw))

    def test_jpeg(self):
        m,_=trace(image_bytes(Image.new("RGB",(160,90),"white"),"JPEG"),self.args)
        self.assertEqual(m["missing"],5)


if __name__=="__main__":
    unittest.main()
