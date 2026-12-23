"""从一张线性坐标图按颜色数字化一条横断面。像元中心以左上角为 (0, 0)。"""

import hashlib
import io
import math
import os
from pathlib import Path
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError


def _num(v, name, integer=False):
    try:
        n = float(v)
        if isinstance(v,bool) or not math.isfinite(n) or (integer and n != int(n)):
            raise ValueError
        return int(n) if integer else n
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"{name}格式有误，请检查标定点和识别参数。") from exc


def _point(seq, w, h):
    if not isinstance(seq,(list,tuple)) or len(seq)!=4:
        raise ValueError("每个标定点须包含像素列、像素行、起点距和高程。")
    c,r = [_num(v,"像素坐标",True) for v in seq[:2]]
    x,y = [_num(v,"起点距和高程") for v in seq[2:]]
    if not (0 <= c < w and 0 <= r < h):
        raise ValueError(f"标定点超出图片，列为 0～{w-1}，行为 0～{h-1}。")
    if max(abs(x),abs(y))>1e9:
        raise ValueError("标定值过大，请核对单位。")
    return c,r,x,y


def _color(v):
    if isinstance(v,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",v):
        return tuple(bytes.fromhex(v[1:]))
    if isinstance(v,(list,tuple)) and len(v)==3:
        color=tuple(_num(c,"曲线颜色",True) for c in v)
        if all(0 <= c <= 255 for c in color):
            return color
    raise ValueError("请选择曲线颜色，格式为 #RRGGBB 或 RGB 三个整数。")


def _decode(image):
    if not isinstance(image,bytes) or not image.startswith((b"\x89PNG\r\n\x1a\n",b"\xff\xd8\xff")):
        raise ValueError("仅支持 PNG 和 JPEG 横断面图。")
    if len(image)>24*1024*1024:
        raise ValueError("图片超过 24 MiB，请裁出所需的断面图。")
    try:
        with Image.open(io.BytesIO(image),formats=("PNG","JPEG")) as im:
            if im.width*im.height>16_000_000 or max(im.size)>12_000 or getattr(im,"n_frames",1)!=1:
                raise ValueError("请上传单张图片，最多 1600 万像元，长边不超过 12000 像素。")
            ImageOps.exif_transpose(im,in_place=True)
            rgba=im.convert("RGBA")
            rgba.info.clear()
            return rgba
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError("图片尺寸过大或格式损坏，请重新导出 PNG 或 JPEG。") from exc


def _match(picture, box, rgb, tolerance):
    """分块计算 RGB 欧氏距离。透明背景不参与识别。"""
    left,top,right,bottom=box
    matched=np.empty((bottom-top+1,right-left+1),dtype=bool)
    step=max(1,250_000//matched.shape[1])
    target=np.array(rgb,dtype=np.int32)
    for i in range(0,len(matched),step):
        block=np.asarray(picture.crop((left,top+i,right+1,min(bottom+1,top+i+step))))
        diff=block[:,:,:3]-target
        matched[i:i+step]=(block[:,:,3]>0) & (np.einsum("ijk,ijk->ij",diff,diff)<=tolerance**2)
    return matched


def _label(picture, draw):
    size=max(9,min(32,picture.width//32,picture.height//10))
    try:
        font=ImageFont.truetype(str(Path(os.getenv("WINDIR","C:/Windows"))/"Fonts"/"msyh.ttc"),size)
        title="仅图像数字化 · 非实测点"
    except OSError:
        font=ImageFont.load_default(size=size)
        title="DIGITIZED ONLY"
    x0,y0,x1,y1=draw.textbbox((0,0),title,font=font)
    # 小图按比例缩小标签。水印只用于叠加图，原始数据在内存中预先完成识别。
    label=Image.new("RGBA",(x1-x0+8,y1-y0+6),"#183443")
    ImageDraw.Draw(label).text((4-x0,3-y0),title,fill="white",font=font)
    label.thumbnail((picture.width,max(1,picture.height//6)))
    picture.paste(label,(picture.width-label.width,0))


def trace(image: bytes, opts: dict):
    """返回逐列识别与不确定性标记，以及同尺寸的 PNG 叠加图。p1、p2 是取样框的相对角。"""
    if not isinstance(opts,dict):
        raise ValueError("请提供坐标标定和颜色识别参数。")
    picture=_decode(image)
    width,height=picture.size
    p1=_point(opts.get("p1"),width,height)
    p2=_point(opts.get("p2"),width,height)
    c1,r1,x1,y1=p1
    c2,r2,x2,y2=p2
    if c1==c2 or r1==r2 or x1==x2 or y1==y2:
        raise ValueError("标定框须有宽度和高度，两点的起点距、高程也须分别不同。")
    dx=(x2-x1)/(c2-c1)
    dy=(y2-y1)/(r2-r1)
    rgb=_color(opts.get("color"))
    tol=_num(opts.get("tolerance",40),"色差阈值")
    thick=_num(opts.get("max_thickness",12),"最大线厚",True)
    if not 0<=tol<=255 or thick<1:
        raise ValueError("色差阈值须为 0～255，最大线厚为像素正整数。")
    left,right=sorted([c1,c2])
    top,bottom=sorted([r1,r2])
    box=(left,top,right,bottom)
    hit=_match(picture,box,rgb,tol)
    line=max(1,min(width,height)//450)
    draw=ImageDraw.Draw(picture)
    draw.rectangle(box, outline="#557a80", width=1)
    rows=[]
    good=bad=gaps=seg=0
    new_seg=True
    # 按起点距递增输出；每列只接受一个、且足够细的同色连通段。
    columns=range(left,right+1) if dx>0 else range(right,left-1,-1)
    for col in columns:
        ys=np.flatnonzero(hit[:,col-left])+top
        row=value=part=None
        candidates=""
        if not len(ys):
            gaps+=1
            status="缺口"
            draw.line((col,bottom,col,max(top,bottom-4*line)),fill="#ad56d9")
        else:
            edges=np.flatnonzero(np.diff(ys)>1)
            n=len(edges)+1
            if n>1 or len(ys)>thick:
                bad+=1
                status="多解" if n>1 else "线厚超限"
                # 对图案填充等极密噪声只显示前 16 个候选。完整候选数单列给出。
                starts=ys[np.r_[0,edges[:15]+1]]
                stops=ys[np.r_[edges[:16],len(ys)-1][:16]]
                mid=(starts+stops)*.5
                candidates=" / ".join(f"{v:g}" for v in mid)
                if n>16:
                    candidates+=" / …"
                for r in mid:
                    draw.line((col,r-line,col,r+line),fill="#f59017")
            else:
                good+=1
                status="单解"
                row=float((ys[0]+ys[-1])/2)
                value=y1+(row-r1)*dy
                if new_seg:
                    seg+=1
                part=seg
                draw.line((col,row-line,col,row+line),fill="#00c8bd")
                candidates=f"{row:g}"
        new_seg=part is None
        rows.append({"像素列":col,"像素行":row,"起点距_m":x1+(col-c1)*dx,"高程_m":value,
                     "状态":status,"候选像素行":candidates,"候选数":n if len(ys) else 0,
                     "分段号":part,"来源类型":"图像数字化"})
    _label(picture,draw)
    out=io.BytesIO()
    picture.save(out,format="PNG",compress_level=3)
    notes=[
        "青色为单解，橙色为多解或超厚，底部紫线为缺口。歧义及缺口均留空，不跨段补点。",
        f"每像素对应水平 {abs(dx):.5g} m、垂向 {abs(dy):.5g} m。按线性刻度换算，同列连续像素取中点。",
        "结果为图像数字化读数。图例、网格、同色曲线交叠可能产生假单解，需与原图逐段复核。候选超过16组时仅列前16组。",
    ]
    if not good:
        notes.insert(0,"没有可用单解，请检查选色、标定框及色差阈值。")
    return dict(width=width,height=height,matched=good,ambiguous=bad,missing=gaps,segments=seg,
                rows=rows,notes=notes,sha256=hashlib.sha256(image).hexdigest(),
                options=dict(p1=list(p1),p2=list(p2),color="#%02x%02x%02x"%rgb,
                             tolerance=tol,max_thickness=thick)),out.getvalue()
