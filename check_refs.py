"""只读抽取 Word 文稿的 REF 引用与原句，生成 CSV，供逐句核对。

Python 3.10+，依赖 defusedxml。可将 docx 作为命令行参数，也可在运行后粘贴文件路径。
python check_refs.py "文稿.docx"
python check_refs.py "文稿.docx" --out "句子与引文.csv"

范围：主文档（含表格），“参考文献”或“参考文献与数据来源”段落之后每个非空段对应一条文献，
编号应从1连续递增。检查 REF _Ref… 的目标书签、跳转开关和缓存数字。
分句优先使用中文句末标点。段序按 XML 顺序含空段和表格。暂不识别纯文本编号、尾注、
Zotero 插件域、脚注与跨段复杂域。这里只判断链接结构，原文支持程度需回看原始资料。
"""
import argparse, csv, re, zipfile, hashlib
from collections import Counter
from pathlib import Path
from defusedxml import ElementTree as ET
W="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
def text(p):
    return "".join(t.text or "" for t in p.iter(W+"t")).strip()
def find_fields(p):
    # 同一引用编号可能分散在多个 run 中，按域边界读取。
    stack=[];pos=0
    for tag in p.iter():
        if tag.tag==W+"fldSimple":
            code=tag.get(W+"instr","")
            yield code,pos,text(tag)
        elif tag.tag==W+"fldChar":
            k=tag.get(W+"fldCharType")
            if k=="begin":
                stack.append(["",pos,False,""])
            elif stack and k=="separate":
                stack[-1][1:3]=[pos,True]
            elif stack and k=="end":
                code,n,_,shown=stack.pop()
                yield code,n,shown
        elif tag.tag==W+"instrText" and stack:
            stack[-1][0]+=tag.text or ""
        elif tag.tag==W+"t":
            pos+=len(tag.text or "")
            if stack and stack[-1][2]:
                stack[-1][3]+=tag.text or ""
def rows_from_doc(doc):
    with zipfile.ZipFile(doc) as z:
        xml=z.read("word/document.xml")
    root=ET.fromstring(xml)
    if any(root.find(".//"+W+k) is not None for k in ["del","ins","moveFrom","moveTo"]):
        print("文档有修订，建议另存一份确认修订的副本后再校核。")
    ps=list(root.iter(W+"p"))
    headings=["参考文献","参考文献与数据来源","参考文献及数据来源","References"]
    split=[i for i,p in enumerate(ps) if re.sub(r"\s","",text(p)) in headings]
    if not split:
        raise ValueError("未找到单独的参考文献标题。")
    end=split[-1]
    refs=[p for p in ps[end+1:] if text(p)]
    bookmarks={}
    for rank,p in enumerate(refs,1):
        for b in p.iter(W+"bookmarkStart"):
            bookmarks.setdefault(b.get(W+"name"),[]).append((rank,text(p)))
    closed=Counter(t.get(W+"id") for t in root.iter(W+"bookmarkEnd"))
    starts={}
    for t in root.iter(W+"bookmarkStart"):
        starts.setdefault(t.get(W+"name"),[]).append(t.get(W+"id"))
    out=[]
    for i,p in enumerate(ps[:end],1):
        line="".join(t.text or "" for t in p.iter(W+"t"))
        for code,n,shown in find_fields(p):
            hit=re.match(r'\s*REF\s+"?(_Ref[^\s"\\]+)',code,re.I)
            if not hit:continue
            name=hit.group(1);status=[];rank=label=""
            if not re.search(r'\\h\b',code,re.I):status.append("缺跳转开关")
            if name not in bookmarks:status.append("文献区内未找到目标")
            elif len(starts[name])!=1 or len(bookmarks[name])!=1:status.append("书签名重复")
            else:
                if closed[starts[name][0]]!=1:status.append("书签结束标识异常")
                rank,label=bookmarks[name][0]
                digits=re.findall(r"\d+",shown)
                if len(digits)!=1:status.append("核对显示编号")
                elif int(digits[0])!=rank:status.append("核对编号与文末段序")
            l=max((line.rfind(s,0,n) for s in "。！？"),default=-1)+1
            stop=re.search(r"[。！？]",line[n:])
            sentence=line[l:n+stop.end() if stop else len(line)].strip()
            out.append([i,n+1,shown,name,rank,"、".join(status) or "结构匹配",sentence,label])
    return out,len(refs)
def csv_safe(v):
    return "'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("doc",nargs="?");p.add_argument("--out",type=Path)
    args=p.parse_args()
    source=Path((args.doc or input("Word 文档路径 > ")).strip().strip('"'))
    if source.suffix.lower()!=".docx":raise SystemExit("请选择 .docx 文件。")
    out=args.out or source.with_name(source.stem+"_引文定位.csv")
    if out.suffix.lower()!=".csv":raise SystemExit("输出格式为 .csv")
    data,total=rows_from_doc(source)
    if not data:raise SystemExit("未识别到 REF _Ref 交叉引用。")
    sig=hashlib.sha256(source.read_bytes()).hexdigest()
    if out.exists():raise SystemExit(f"保留已有输出，请更换 --out 参数。{out}")
    with out.open("x",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(["段序","字符位置","域显示片段","目标书签","文献段序","结构检查","对应原句","文末目标段","文稿SHA256"])
        for row in data:w.writerow([*(csv_safe(x) for x in row),sig])
    print("文献区非空段",total,"REF 数",len(data),"目标书签",len(set(x[3] for x in data)),dict(Counter(x[5] for x in data)))
    print("结果",out.resolve())
if __name__=="__main__":
    main()
