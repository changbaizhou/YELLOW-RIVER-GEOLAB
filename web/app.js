'use strict';
const $=(s,n=document)=>n.querySelector(s), $$=(s,n=document)=>Array.from(n.querySelectorAll(s));
const html=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(v,d=3)=>v==null||v===''?'—':Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d});
const sign=(v,d=3)=>(v>0?'+':'')+fmt(v,d);
const tag=(name,cls='')=>`<span class="tag ${cls}">${html(name)}</span>`;
const field=(id,name,v='',type='text',cls='')=>`<label class="${cls}">${name}<input type="${type}" name="${id}" value="${html(v)}" ${type==='number'?'step="any"':''}></label>`;
const num=(k,s,v)=>field(k,s,v,'number'),date=(k,s,v)=>field(k,s,v,'date');
const options=(pairs,sel)=>pairs.map(t=>{let [v,s]=Array.isArray(t)?t:[t,t];return `<option value="${html(v)}" ${String(v)===String(sel)?'selected':''}>${html(s)}</option>`}).join('');
const select=(k,s,opts,sel)=>`<label>${s}<select name="${k}">${options(opts,sel)}</select></label>`;
const check=(k,s,t=false)=>`<label class="check"><input name="${k}" type="checkbox" ${t?'checked':''}>${s}</label>`;
const file=(k,s,a='.csv,.xlsx,.tsv')=>`<label>${s}<input name="${k}" type="file" accept="${a}"></label>`;
const dl=(p,s)=>`<a class="dl" download href="/${p}">↓ ${s}</a>`;
const sample=(p,s)=>dl('samples/'+p,s);
const btn=(s,key='run',p=true)=>`<button data-run="${key}" class="${p?'primary':''}">${s}</button>`;
const demo=(s='运行模拟样例')=>btn(s,'demo',false);
const box=(title,content,actions='')=>`<div class="panel config"><div class="bar"><h2>${title}</h2><div class="row">${actions}</div></div>${content}</div>`;
const controls=(...x)=>'<div class="controls">'+x.join('')+'</div>';
const row=(...x)=>'<div class="row">'+x.join('')+'</div>';
const note=t=>'<p>'+t+'</p>';
const marker=(c,s)=>`<span><b style="background:${c}"></b>${html(s)}</span>`;
const colors=['#08796b','#3169aa','#cd7537','#8266b4','#b74761','#81923a'];
const years=Array.from({length:26},(_,i)=>2000+i);
const parts=['净冲淤面积_m2','左生产堤内高滩','生产堤外左高滩','左高滩岸','左低滩','左低滩岸','河底','右低滩岸','右低滩','右高滩岸','生产堤外右高滩','右生产堤内高滩'];
const forms={
 basin:()=>'<div class="panel basin-panel"><p role="status">正在读取本地流域底图…</p></div>',
 series:seriesForm,
 migration:migrationForm,
 water:()=>box('按研究范围提取水体',controls(field('sid','影像 ID · 从影像目录或配流结果选取，也可粘贴完整产品编号','','text','grow'))+
   controls(field('bbox','经纬度范围 · 西,南,东,北','115.132,35.397,115.237,35.444','text','grow'),num('threshold','MNDWI 阈值',0),btn('联网提取水体'))+
   note('读取原始波段并剔除云影，MNDWI 大于阈值的像元计为水体。Landsat 为 30 m，Sentinel-2 为 20 m。每边最多 1024 像元。')+'<div class="pair"></div>'),
 batch:()=>box('按年份批量处理掩膜',controls(file('a','逐年单波段 0/1 掩膜 · ZIP','.zip'),file('l','可选固定测线表'),field('window','可选窗口 · 起始列,行,宽,高'))+controls(btn('批量计算'),demo('运行公开样区 26 期'))+note('以最早年份为基准，文件名包含独立四位年份，每年一景。请逐年核对共同有效范围、异常面积和交长。ZIP ≤ 256 MiB，限 100 期。'),sample('gaocun.zip','公开样区')+sample('lines.csv','示意测线')),
 explore:()=>box('断面冲淤与水沙量的关系',controls(file('a',cat.eds?'四站原表 · 默认工作区已有表':'四站原表 · 必选','.xlsx'),file('b','站点年表 · 默认公开资料'))+controls(select('site','冲淤断面',['夹河滩','高村','泺口','利津'],'高村'),field('station','对应水文站','高村'),select('part','面积指标',parts),select('lag','水沙年份',[[0,'同期'],[1,'前一年']]),btn('配对与分析'))+note('默认高村对高村。内置年表有花园口、高村、艾山、利津。建议优先同站配对，跨站时需论证代表性。剔除有备注的年值，统计 Spearman 秩相关，保留可复核散点。'),sample('annual.csv','水沙年表')),
 cards:()=>box('逐句研究笔记',controls(field('title','文稿标题','黄河下游水沙与河道形态研究笔记','text','grow'),btn('导出 Word','notebook'),btn('导出证据 CSV','evidenceCsv',false))+note('在“原文定位”检索 PDF，选择证据后写入摘记。每句附 PDF 页码与指向文末题录的交叉引用。')+'<div class="cards"></div>'),
 plane:()=>box('高村—孙口 · 局部样区',controls(select('start','前期年份',years,2000),select('end','后期年份',years,2025),check('lines','叠加 5 条示意测线',true),btn('比较两期')) ,tag('公开掩膜 · 2000—2025')),
 upload:()=>box('导入两期同网格 GeoTIFF',controls(file('a','前期栅格','.tif,.tiff'),file('b','后期栅格','.tif,.tiff'),select('mode','输入类型',[['mask','二值掩膜 0 / 1'],['index','NDWI / MNDWI']]))+
 `<div class="controls idx" hidden>${num('green','绿光波段',1)+num('ir','近红外或短波红外波段',2)+num('scale','比例系数',1)+num('offset','偏移量',0)+num('threshold','指数阈值',0)}</div>`+
 controls(field('window','可选窗口 · 起始列,行,宽,高','','text','grow'),file('l','可选测线表 · 与栅格同坐标系'),btn('分析并制图'))+note('每个文件 ≤ 256 MiB，区域 ≤ 4000 万像元。北向上，坐标系、像元及范围一致。0 为背景，1 为目标，缺测请单列为 NoData。计算指数前须掩去云影并核对缩放值。'),sample('lines.csv','测线模板')),
 annual:()=>box('逐年水沙系列',controls(file('a','自有年表 · 径流亿 m³ / 输沙亿 t'),btn('读取年表'),demo('查看四站公开资料'))+note('内置花园口、高村、艾山、利津四站 1950—2022 年资料。点击图例可选择对比站点，拖动图下滑块缩放年份。'),sample('annual.csv','年表与模板')),
 daily:()=>box('从逐日资料计算年总量',controls(file('a','逐日流量、含沙量或输沙率'),btn('汇总与质检'),demo())+note('逐日输沙率优先，缺失时按日均流量与日均含沙量乘积估算。按有效天数分别核查径流、输沙；全年缺测时保留有效日小计。'),sample('daily.csv','逐日模拟表')),
 search:()=>box('检索卫星影像清单',controls(select('sensor','数据目录',[['landsat','Landsat · USGS'],['sentinel','Sentinel-2 · Copernicus']]),date('start','开始日期','2024-05-01'),date('end','结束日期','2024-05-31'),num('limit','结果上限 ≤ 100',50))+
 controls(field('bbox','经纬度范围 · 西,南,东,北（默认高村样区）','115.132,35.397,115.237,35.444','text','grow'),btn('联网检索'),btn('读取缓存','offline',false))+note('联网失败时自动尝试备用目录和相同条件的本机清单。首次预览影像需要联网，打开后可用左右方向键切换。'),dl('gee_template.js','GEE 脚本')+'<a href="https://code.earthengine.google.com/" target="_blank" rel="noreferrer">打开 GEE ↗</a>'),
 match:()=>box('按过境日匹配流量',controls(select('online','清单来源',[['file','本地清单'],['search','本项目最近一次检索']]),file('b','影像清单'),file('a','逐日水文表'))+
 controls(field('station','站名 · 单站可留空'),num('min','下限 m³/s',400),num('max','上限 m³/s',600),num('cloud','云量上限 %',20),btn('筛选影像'),demo())+note('按北京时间同日匹配日均流量，云量为整景值。核对水流传播时间、局部云影与洪水涨落，必要时人工调整观测时差。'),sample('daily.csv','逐日流量')+sample('scenes.csv','影像清单')),
 sections:()=>box('同断面两期点列',controls(file('a','断面点表 · 起点距与高程均为 m'),date('before','前期测次','2019-10-01'),date('after','后期测次','2024-10-01'))+
 '<details><summary>按实际测次汇总逐日水沙（可选）</summary>'+controls(file('b','逐日水文表'),field('station','配流站名 · 单站可留空'),sample('daily.csv','逐日模板'))+note('含前测日，不含后测日。日流量或输沙不完整时对应总量留空。')+'</details>'+
 controls(check('confirmed','已核对同线、同向、同基准，测点无缺口'),check('volume','连续河段、控制范围完整且有里程，估算体积'))+
 controls(btn('计算断面变化'),demo('运行四断面模拟'))+note('导入实测点列或经人工复核的数字化点列。面积按两期共同范围积分，估算体积时还须核对断面间距及代表性。'),sample('xs.csv','点列模板')),
 eds:()=>box('四站地貌单元年冲淤面积',controls(file('a','Eds_YellowRiver_1966-2014 工作簿','.xlsx'),btn('读取工作簿'),cat.eds?btn('读取工作区已有原表','local',false):'')+note('分别读取夹河滩、高村、泺口、利津 11 个地貌单元，保留原表年值与缺测空档。还原断面几何形状需要另行获取起点距—高程点列。'),'<a href="https://doi.org/10.3974/geodb.2022.06.06.V1" target="_blank" rel="noreferrer">数据来源 ↗</a>'),
 digit:()=>box('从线性坐标图提取有色剖面',controls(file('a','PNG / JPG 图像','.jpg,.jpeg,.png'),select('pick','点击图像设定',[['p1','左上角'],['p2','右下角'],['color','拾取线色']]),field('color','曲线颜色','#3067ad','color'),num('tolerance','色差容限',40))+
 '<img class="image cal" src="/samples/diagram.png" alt="点按标定坐标或取色">'+
 controls(field('p1','左上 · 像素列,行,起点距 m,高程 m','60,30,0,80','text','grow'),field('p2','右下 · 像素列,行,起点距 m,高程 m','780,290,600,70','text','grow'),btn('提取曲线'))+note('先依次点选图框左上角、右下角，再放大原图核对线色和坐标数值。横轴向右、纵轴向上。自动读数后须逐段复核。当前未选择文件时使用模拟图。'),sample('diagram.png','模拟图')),
 build:()=>box('断面、年水沙与遥感宽度配对',controls(file('a','历年固定断面点列'),file('b','逐站年水沙量'),file('c','测次对应水面宽'))+
 controls(select('boundary','相邻年测次',[['01-01','1 月 1 日'],['12-31','12 月 31 日']]),check('confirmed','已复核测线、高程基准、年度完整性及流量可比性'),btn('生成样本'),demo())+note('精确年界配对。汛前、汛后等测次可在断面差分页按实际间隔汇总逐日资料。年模型只适合时长与季节可比的年度样本。'),sample('assemble_xs.csv','点列')+sample('assemble_annual.csv','年水沙')+sample('assemble_widths.csv','遥感宽度')),
 model:()=>box('逐年留出 · 床面高程变化回估',controls(file('a','模型样本表'),num('split','留出起始年',2018),btn('运行对照'),demo(),btn('使用已配对样本','paired',false))+note('按年份划分训练期和验证期，比较床面不变、水沙与前期河宽、再加入同期遥感宽度变化三种方案。指标为平均绝对误差 MAE，单位 m。'),sample('model.csv','样本模板')),
 papers:()=>box('Crossref 文献题录',controls(field('query','题名或主题词','Lower Yellow River sediment channel morphology','text','grow'),num('limit','结果上限 ≤ 100',20),btn('联网检索'))+note('提供 DOI、期刊、发表年份及 Crossref 检索时的被引次数，支持 RIS 导入文献管理器。覆盖范围与统计口径依数据库而异。')),
 evidence:()=>box('本项目 PDF 原文库',controls(file('a','含文字层的 PDF · 单份 ≤ 50 MiB','.pdf'),btn('建立本地索引','importpdf',false))+'<div class="library"></div>'+controls(field('query','关键词 · 空格分隔','花园口 利津','text','grow'),btn('查找原文'))+note('只在本机保存按页提取的文字和文件摘要。页码从 PDF 首页起算。扫描件请先 OCR，引用前回原文核对上下文。')),
 refs:()=>box('逐句核对 Word 交叉引用',controls(file('a','Word 文档 · DOCX','.docx'),btn('读取引用与书签'))+note('仅检查主文档内 REF _Ref 域、跳转开关、显示编号与文末书签。参考文献题名单列，每条文献独立成段。纯文本编号、脚注、Zotero 域需另行核对。原文依据与导出 PDF 跳转效果需人工复查。')),
 history:()=>'<div class="archive"></div>'
};
const groups=[
 ['流域与站点','查看黄河干支流和水库站，沿水流方向定位花园口至利津七站。',[['basin','流域与站点']],'M2 5l6-3 8 3 6-3v17l-6 3-8-3-6 3zM8 2v17m8-14v17'],
 ['平面形态','比较多期河道范围，量算平面变化与固定测线交长。',[['plane','公开样区'],['upload','自有栅格'],['batch','多年批处理'],['migration','平面迁移']],'M2 6l7-3 6 3 7-3v15l-7 3-6-3-7 3zM9 3v15M15 6v15'],
 ['影像与配流','按水情筛选影像，比较水体范围与河宽的变化。',[['search','影像目录'],['match','水文配流'],['water','水体提取'],['series','多年河宽']],'M12 3l10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5'],
 ['水文泥沙','对照年径流量与输沙量，检查逐日资料完整性。',[['annual','年际变化'],['daily','逐日汇总'],['explore','水沙与冲淤']],'M2 6q3-3 6 0t6 0t7 0M2 12q3-3 6 0t6 0t7 0M2 18q3-3 6 0t6 0t7 0'],
 ['断面与冲淤','从断面高程、地貌单元面积或历史图件提取变化。',[['sections','断面差分'],['eds','四站年表'],['digit','曲线数字化']],'M2 4v16h20M4 7l4 2 2 7 5-2 3-7 4-2M5 4h1m4 0h1m4 0h1'],
 ['水沙建模','检验同期遥感信息能否改善平均床面高程变化的回估。',[['build','样本配对'],['model','模型对照']],'M3 3v18h18M6 16l5-7 4 3 6-8M7 6h.2M17 17h.2'],
 ['科研文献','从题录检索到原文页码和文末引用，逐条核对依据。',[['papers','检索题录'],['evidence','原文定位'],['cards','摘记成稿'],['refs','引文检查']],'M12 6c-3-2-7-2-10-1v14c3-1 7-1 10 1 3-2 7-2 10-1V5c-3-1-7-1-10 1v14'],
 ['项目记录','在本机保存与重新打开分析结果，保留输入文件摘要、参数和时间。',[['history','项目记录']],'M2 5h8l2 3h10v12H2zM7 13h10M7 16h6']
];
const titles=Object.fromEntries(groups.flatMap(g=>g[2]));
const cache={},instances=new Map();
let cat=null,active='',toastTimer,busy=0;
const token=$('meta[name=lab-token]').content;
function toast(s){let t=$('#toast'); t.textContent=s;t.hidden=false; clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.hidden=true,4300)}
function ask(title,msg,init=null){
 let d=$('#modal'),i=$('#entry');$('#ask').textContent=title;$('#context').textContent=msg;i.hidden=init===null;i.value=init??'';i.required=init!==null;d.returnValue='cancel';d.showModal();if(!i.hidden)i.select();
 return new Promise(resolve=>{d.onclose=()=>resolve(d.returnValue==='ok'?(i.hidden?true:i.value.trim()):false)})
}
async function api(op,props={},files={}){
 let m=JSON.stringify({op,pid:cat?.pid||1,...props}),h={'X-Lab-Token':token},body=m;
 if(Object.keys(files).length){
   body=new FormData();body.append('m',m);for(let [k,v] of Object.entries(files))body.append(k,v)
 }else h['Content-Type']='application/json';
 let r;
 try{r=await fetch('/api',{method:'POST',headers:h,body})}catch{throw Error('本地服务已断开，请重新启动平台。')}
 let data=await r.json();if(!r.ok)throw Error(data.error||'连接已失效，请重新打开软件。');return data
}
function saveFile(name,content,type='text/plain;charset=utf-8'){
 let a=document.createElement('a'),u=URL.createObjectURL(new Blob([content],{type}));a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),30000)
}
function binary(name,data){saveFile(name,Uint8Array.from(atob(data),c=>c.charCodeAt(0)),'application/octet-stream')}
function csvFile(name,rows){
 if(!rows.length)return toast('本表没有可导出的记录。');
 const keys=Object.keys(rows[0]),cell=v=>{let s=String(v??'');if(typeof v==='string'&&/^\s*[=+\-@]/.test(s)&&!Number.isFinite(Number(s)))s="'"+s;return '"'+s.replaceAll('"','""')+'"'};
 saveFile(name+'.csv','\ufeff'+[keys,...rows.map(r=>keys.map(k=>r[k]))].map(a=>a.map(cell).join(',')).join('\r\n'),'text/csv;charset=utf-8')
}
function add(el,s){el.insertAdjacentHTML('beforeend',s);return el.lastElementChild}
function act(el,s,fn,primary=false){let b=add(el,`<button class="${primary?'primary':''}">${s}</button>`);b.onclick=async()=>{b.disabled=true;try{await fn(b)}catch(e){toast(e.message)}finally{b.disabled=false}};return b}
function panel(el,title,extra='',cls=''){let p=add(el,`<div class="panel ${cls}"><div class="bar"><h2>${html(title)}</h2><div class="actions">${extra}</div></div></div>`);p.actions=$('.actions',p);return p}
function metrics(el,items){return add(el,'<div class="metrics">'+items.map(([s,v,u,c])=>`<div class="metric"><span>${html(s)}</span><strong class="${c||''}">${html(v)}</strong><em>${html(u)}</em></div>`).join('')+'</div>')}
function notes(el,a){if(a?.length)add(el,'<div class="note">'+a.map(s=>'<div>'+html(s)+'</div>').join('')+'</div>')}
function sceneType(row){
 const id=String(row['影像ID']||'');
 if(/^L(?:C0[89]|E07|T0[45])_L2S[PR]_\d{6}_\d{8}_\d{8}_02_(?:T[12]|RT)_SR$/.test(id))return 'landsat';
 if(/^S2[A-D]_MSIL2A_\d{8}T\d{6}_N\d{4}_R\d{3}_T\d{2}[A-Z]{3}_\d{8}T\d{6}$/.test(id))return 'sentinel';
 return ''
}
function selectWater(row,section){
 if($('#water')?.dataset.busy==='1')return toast('请等待当前影像提取完成。');
 const m=cache[section]?.meta,params=section==='match'?m?.catalog?.parameters:m?.parameters;
 navigate('water');
 const n=$('#water');
 $('[name=sid]',n).value=row['影像ID'];
 if(params)$('[name=bbox]',n).value=params.bbox||'115.132,35.397,115.237,35.444';
 $('.error',n).textContent='';
 $('.results',n).replaceChildren();
 showPair()
}
function sceneDialog(rows,selected,section){
 const list=rows.filter(sceneType);
 let index=list.indexOf(selected),request=0;
 if(index<0)return;
 const modal=add(document.body,
  '<dialog class="scene" aria-label="卫星影像预览"><div class="bar"><h2>影像预览</h2><div class="actions"><button class="back">上一景</button><span class="count"></span><button class="forward">下一景</button><button class="close" aria-label="关闭预览">×</button></div></div>'+
  '<div class="scene-body"><div class="viewer"></div><div class="info"></div></div></dialog>');
 const viewer=$('.viewer',modal),info=$('.info',modal);
 $('.close',modal).onclick=()=>modal.close();
 modal.onclose=()=>{request++;modal.remove()};
 const jump=step=>{if(index+step>=0&&index+step<list.length){index+=step;show()}};
 $('.back',modal).onclick=()=>jump(-1);
 $('.forward',modal).onclick=()=>jump(1);
 modal.onkeydown=e=>{if(e.key==='ArrowRight')jump(1);if(e.key==='ArrowLeft')jump(-1)};
 async function show(){
  const serial=++request,r=list[index],sid=r['影像ID'],us=sceneType(r)==='landsat';
  const raw=us?'https://landsatlook.usgs.gov/stac-server/collections/landsat-c2l2-sr/items/'+sid:'https://stac.dataspace.copernicus.eu/v1/collections/sentinel-2-l2a/items/'+sid;
  const portal=us?'https://earthexplorer.usgs.gov/':'https://browser.stac.dataspace.copernicus.eu/collections/sentinel-2-l2a/items/'+sid;
  const cloud=r['云量(%)'],time=r['过境时间(北京时间)'];
  $('.back',modal).disabled=index===0;$('.forward',modal).disabled=index===list.length-1;
  $('.count',modal).textContent=(index+1)+' / '+list.length;
  viewer.classList.remove('large');
  viewer.innerHTML='<div class="pending" role="status">正在读取该景预览图…</div>';
  info.innerHTML=tag(us?'Landsat · USGS':'Sentinel-2 · Copernicus')+
    '<h2>'+html(r.日期||'卫星影像')+'</h2>'+
    '<dl><dt>卫星平台</dt><dd>'+html(r.平台||'—')+'</dd><dt>整景云量</dt><dd>'+html(cloud==null||cloud===''?'—':cloud+'%')+'</dd><dt>过境时间<br>北京时间</dt><dd>'+html(time||'—')+'</dd></dl>'+
    '<div class="muted">影像 ID</div><div class="scene-id">'+html(sid)+'</div><div class="actions"></div>'+
    '<div class="caption preview-source"></div><p>速览图覆盖整景或整幅瓦片，适合目视检查云层和地表。定量分析请使用原始波段及质量掩膜。</p>'+
    '<div class="scene-links"><a target="_blank" rel="noopener noreferrer" href="'+portal+'">'+(us?'USGS EarthExplorer ↗':'Copernicus 产品页 ↗')+'</a><a target="_blank" rel="noopener noreferrer" href="'+raw+'">原始元数据（JSON）↗</a></div>';
  const buttons=$('.actions',info);
  act(buttons,'复制 ID',async b=>{await navigator.clipboard.writeText(sid);b.textContent='已复制'});
   act(buttons,'提取水体',()=>{modal.close();selectWater(r,section)});
  try{
   const item=await api('preview',{sid});
   if(serial!==request||!modal.open)return;
   if(item.sid!==sid||!['image/jpeg','image/png'].includes(item.mime))throw Error('产品或图像格式未通过核对。');
   const img=new Image();
   img.alt='影像预览 '+sid;img.src='data:'+item.mime+';base64,'+item.image;
   await img.decode();
   if(serial!==request||!modal.open)return;
   img.title='点击切换放大与适应窗口';
   img.onclick=()=>viewer.classList.toggle('large');
   viewer.replaceChildren(img);
   $('.preview-source',info).textContent=item.kind+' · '+item.width+' × '+item.height+' px。来源为 '+item.provider+'。';
   act(buttons,'↓ 保存预览图',()=>binary(sid+'-preview.'+(item.mime==='image/png'?'png':'jpg'),item.image),true)
  }catch(e){
   if(serial!==request||!modal.open)return;
   viewer.innerHTML='<div role="alert"><h3>暂时无法预览</h3><p>'+html(e.message)+'</p><p>可复制影像 ID，在官方目录中核查。</p></div>';
   act(viewer.firstElementChild,'重新加载',show)
  }
 }
 modal.showModal();show()
}
function table(el,rows,name,cols=null,action=null){
 const p=panel(el,name,tag(rows.length+' 条','grey'),'dataPanel');
 if(!rows.length){add(p,'<div class="empty">暂无符合条件的记录</div>');return p}
 const scenes=['search','match','series'].includes(el.closest('section')?.id);
 const keys=cols||Object.keys(rows[0]);act(p.actions,'↓ CSV',()=>csvFile(name,rows));
 let page=0,count=50,total=Math.ceil(rows.length/count);
 const heading=k=>el.closest('#water,#series,#migration')?k.replace(/_km2$/,' (km²)').replace(/_km$/,' (km)').replace(/_pct$/,' (%)').replace(/_m$/,' (m)').replace(/_m年$/,' (m/年)'):k;
 let wrap=add(p,'<div class="table"><table><thead><tr>'+(action?['摘记',...keys]:keys).map(k=>'<th>'+html(heading(k))+'</th>').join('')+'</tr></thead><tbody></tbody></table></div>');
 let pager=add(p,'<div class="tablesub"><span class="muted"></span><div class="actions"></div></div>'),buttons=$('.actions',pager);
 const render=()=>{
  $('tbody',wrap).innerHTML=rows.slice(page*count,(page+1)*count).map((r,i)=>'<tr>'+(action?'<td><button data-i="'+(page*count+i)+'">选用</button></td>':'')+keys.map(k=>{
   let v=r[k],s=String(v??'');
   if((scenes||el.closest('#migration'))&&(k==='年份'||k==='基年'))v=s;
   if(scenes&&k==='影像预览'){
    if(sceneType(r))return '<td><button class="view-scene" data-index="'+(page*count+i)+'">预览影像</button> <button class="extract-scene" data-index="'+(page*count+i)+'">提取水体</button></td>';
    return '<td class="muted">'+(String(r.来源).includes('模拟')?'模拟记录':'无在线预览')+'</td>'
   }
   if(k==='来源'&&/^https:\/\//.test(s))return '<td><a rel="noreferrer" href="'+html(s)+'" target="_blank">访问 ↗</a></td>';
   let vc=['入选','结构匹配','通过'].includes(s)?tag(s):['剔除','优先复核'].includes(s)||k==='备注'&&s?'<span class="warn">'+html(s)+'</span>':html(typeof v==='number'?fmt(v,6):s||'—');
   return '<td class="'+(s.length>20?'wrap':'')+'">'+vc+'</td>'
  }).join('')+'</tr>').join('');wrap.scrollTop=0;for(let b of $$('button[data-i]',wrap))b.onclick=()=>action(rows[+b.dataset.i]);
  for(let b of $$('button.view-scene',wrap))b.onclick=()=>sceneDialog(rows,rows[+b.dataset.index],el.closest('section').id);
  for(let b of $$('button.extract-scene',wrap))b.onclick=()=>selectWater(rows[+b.dataset.index],el.closest('section').id);
  $('.muted',pager).textContent='第 '+(page+1)+' / '+total+' 页';buttons.replaceChildren();
  if(page>0)act(buttons,'上一页',()=>{page--;render()});if(page<total-1)act(buttons,'下一页',()=>{page++;render()})
 };pager.hidden=total===1;render();return p
}
function dispose(n){for(let [el,c] of instances)if(n.contains(el)){c.dispose();instances.delete(el)}}
function resize(){for(let [el,c] of instances)if(el.clientWidth)c.resize({width:el.clientWidth})}
window.addEventListener('resize',resize);
function chart(el,title,x,series,unit,zoom=false,extra='',numeric=false){
 let p=panel(el,title,extra),div=add(p,'<div class="chart"></div>');
 const c=echarts.init(div,null,{renderer:'canvas',width:div.clientWidth||880});instances.set(div,c);
 c.setOption({animation:false,color:colors,textStyle:{fontFamily:'Microsoft YaHei UI, sans-serif',color:'#5f747d'},
  tooltip:{trigger:'axis',renderMode:'richText',confine:true,valueFormatter:v=>typeof v==='number'?fmt(v,4):v},
  legend:{show:series.length>1||series[0]?.type!=='bar',top:0,right:5,type:'scroll',itemWidth:18,itemHeight:9},grid:{left:15,right:29,bottom:zoom?58:15,top:55,containLabel:true},
  xAxis:{type:numeric?'value':'category',data:x,scale:numeric,name:numeric?'起点距 (m)':'',nameLocation:'middle',nameGap:28,boundaryGap:!numeric,axisLine:{lineStyle:{color:'#acbfc4'}},axisLabel:{color:'#516771',hideOverlap:true},splitLine:{show:false}},
  yAxis:{type:'value',name:unit,scale:!series.some(t=>t.type==='bar'),nameGap:18,axisLabel:{formatter:v=>fmt(v,4)},splitLine:{lineStyle:{color:'#e3eaec',type:'dashed'}}},
  dataZoom:zoom?[{type:'inside',zoomOnMouseWheel:'ctrl',moveOnMouseMove:false},{type:'slider',height:19,bottom:7,borderColor:'transparent',fillerColor:'#16796c20',handleSize:16}]:[],
  series:series.map(s=>({type:'line',showSymbol:x?.length<30,symbolSize:5,symbol:'circle',lineStyle:{width:2.2},...s}))
 });
 act(p.actions,'↓ 图 PNG',()=>{chartPng(c,title,el)});return {c,p}
}


function waterDate(sid){
 const raw=sid.startsWith('S2')?sid.split('_')[2]?.slice(0,8):sid.split('_')[3];
 return /^\d{8}$/.test(raw)?raw.slice(0,4)+'-'+raw.slice(4,6)+'-'+raw.slice(6):''
}
function maskName(r){return waterDate(r.sid)+'_'+r.sid+'_MNDWI_'+r.threshold+'.tif'}
function showPair(){
 const host=$('#water .pair'),pair=cache.periods||{};
 host.replaceChildren();
 if(!pair.a&&!pair.b)return;
 const box=add(host,'<div class="controls"></div>');
 for(let [k,s] of [['a','前期'],['b','后期']]){
   const r=pair[k];
   const slot=add(box,'<div class="grow">'+tag(s,r?'':'grey')+' '+html(r?r.sid+' · 阈值 '+r.threshold:'待选')+'</div>');
   if(r)act(slot,'移除',()=>{delete pair[k];showPair()})
 }
 const {a,b}=pair;
 if(!a||!b)return;
 const issue=waterDate(a.sid)>=waterDate(b.sid)?'请选择日期先后不同的两期影像。':
   a.bbox!==b.bbox||a.crs!==b.crs||a.width!==b.width||a.height!==b.height||String(a.transform)!==String(b.transform)?
   '请使用相同范围、投影、分辨率和像元起点的两景。':'';
 if(issue)return notes(host,[issue]);
 if(a.threshold!==b.threshold)notes(host,['两期阈值不同，请检查分类依据。']);
 act(box,'比较两期',async()=>{
   if(busy)return toast('请等待当前处理完成。');
   const previous=$('#upload');
   if(previous&&($$('input[type=file]',previous).some(f=>f.files.length)||$('.results',previous).childElementCount)){
     if(!await ask('载入两期水体','将替换“自有栅格”页当前的输入与显示结果。已保存的项目记录会保留。'))return
   }
   navigate('upload',true);
   for(let [k,r] of [['a',a],['b',b]]){
     const dt=new DataTransfer();
     dt.items.add(new File([Uint8Array.from(atob(r.tif),c=>c.charCodeAt(0))],maskName(r),{type:'image/tiff'}));
     $('#upload [name='+k+']').files=dt.files
   }
   $('#upload [data-run=run]').click()
 },true)
}
function waterView(el,r){
 const valid=100*r.valid/r.total;
 metrics(el,[['识别水面面积',fmt(r.area,4),'km²'],['范围内有效率',fmt(valid,2),'%'],['水体像元',fmt(r.water),'个'],['网格分辨率',r.pixel,'m']]);
 if(valid<80)notes(el,['有效覆盖不足 80%，请先检查云影与瓦片边界。缺测处的水体面积未知，建议换景。']);
 const p=panel(el,waterDate(r.sid)+' · 水体提取 · MNDWI > '+r.threshold);
 for(let [k,label] of [['a','设为前期'],['b','设为后期']])act(p.actions,label,()=>{
   const pair=cache.periods||(cache.periods={});
   pair[k]=r;showPair();$('#water .pair').scrollIntoView({block:'nearest'})
 });
 act(p.actions,'↓ 水体 GeoTIFF',()=>binary(maskName(r),r.tif),true);
 waterMap(p,r);
 add(p,'<div class="source">'+html(r.provider+' · '+r.quality)+'<br>'+html(r.sid+' · '+r.bbox)+'</div>');
 notes(el,['面积包含范围内所有识别水体。比较河道变化时，请核对支渠、坑塘、滩地和同期流量。']);
 classificationPanel(el,r,r)
}
function mapView(el,r,a){
 const demo=a.demo,pair=r.water_scenes,first=demo?a.start:waterDate(pair?.[0].product_id||'')||'前期',second=demo?a.end:waterDate(pair?.[1].product_id||'')||'后期';
 const val=winner=>fmt(winner,pair?4:3);
 metrics(el,[[first+' · 面积',val(r.before),'km²'],[second+' · 面积',val(r.after),'km²'],['净变化',sign(r.delta,pair?4:3),'km²',r.delta>0?'good':'warn'],['重叠面积',val(r.common),'km²'],['共同有效率',fmt(100*r.valid/(r.roi_pixels||r.width*r.height),2),'%']]);
 let p=panel(el,demo?'高村—孙口  /  活动河道掩膜变化':pair?'两期水体变化 · 共同有效范围':'两期目标范围叠置',r.lines?check('show','测线',true):'');
 act(p.actions,'↓ 分类 GeoTIFF',()=>binary(first+'-'+second+'-分类.tif',r.tif));
 const [left,bottom,right,top]=r.bounds;
 let lines=r.lines?.rows||[],w=1200,h=1200*r.height*r.pixel_m[1]/(r.width*r.pixel_m[0]);
 let lineShapes=lines.slice(0,100).map((t,i)=>{
  let x=(t.起点X-left)*w/(right-left),y=(top-t.起点Y)*h/(top-bottom),x2=(t.终点X-left)*w/(right-left),y2=(top-t.终点Y)*h/(top-bottom);
  return `<path d="M${x} ${y} L${x2} ${y2}" stroke="#102f38" stroke-width="2" stroke-dasharray="7 4" stroke-opacity=".8"/><circle cx="${x}" cy="${y}" r="5" fill="#102f38"/><text x="${x+8}" y="${y-6}" font-size="16" font-weight="600" fill="#12333c" stroke="#fff" stroke-width="4" paint-order="stroke">${html(t.断面编号)}</text>`
 }).join('');
 let plot=add(p,`<div class="map"><img src="data:image/png;base64,${r.png}" alt="两期掩膜分类"><svg width="1200" height="${h}" viewBox="0 0 1200 ${h}" xmlns="http://www.w3.org/2000/svg"><g class="shapes">${lineShapes}</g></svg><div class="north">N<b>↑</b></div></div>`);
 let legend=add(p,`<div class="bar" style="margin:13px 0 0"><div class="legend">${marker('#ce7537','仅'+first+'  '+val(r.lost)+' km²')+marker('#3067ad','仅'+second+'  '+val(r.gain)+' km²')+marker('#16796c','重叠  '+val(r.common)+' km²')}</div><span class="muted">${html(r.crs)} · ${r.width} × ${r.height} px</span></div>`);
 if(pair)add($('.legend',legend),marker('#bcc6d0','缺测或范围外'));
 p.insertBefore(legend,plot);legend.style.margin='0 0 12px';
 let svg=$('svg',plot);
 let meters=r.width*r.pixel_m[0],magnitude=10**Math.floor(Math.log10(meters/6)),scale=[5,2,1].map(s=>s*magnitude).find(s=>s<=meters/6);
 if(h>185&&scale&&Number.isFinite(scale)){
  let len=1200*scale/meters;
  svg.insertAdjacentHTML('beforeend',`<g class="scale" transform="translate(22,${h-23})"><rect x="-7" y="-37" width="${Math.max(len+14,98)}" height="47" rx="3" fill="white" opacity=".9"/><path d="M0 -8V0H${len}V-8M${len/2} -5V0" stroke="#123540" fill="none" stroke-width="2.5"/><text x="0" y="-15" fill="#123540" font-size="17" font-family="Arial">${html(scale>=1000?fmt(scale/1000,4)+' km':fmt(scale,4)+' m')}</text></g>`)
 }
 if(demo){add(p,'<div class="row" style="margin-top:12px">'+sample('gaocun.zip','原始掩膜')+sample('lines.csv','示意测线')+'</div>')}
 if(r.lines)$('[name=show]',p).onchange=e=>$('.shapes',svg).style.display=e.target.checked?'block':'none';
 act(p.actions,'↓ 地图 PNG',async()=>{
   let c=document.createElement('canvas'),ctx=c.getContext('2d'),height=Math.min(1500,Math.max(280,h)),f=Math.min(1,height/h),mw=1200*f,mh=h*f;
   c.width=2560;c.height=Math.ceil(height+175)*2;ctx.scale(2,2);ctx.fillStyle='white';ctx.fillRect(0,0,1280,height+175);
   ctx.fillStyle='#153440';ctx.font='bold 25px Microsoft YaHei';ctx.fillText($('h2',p).textContent,40,44);
   ctx.font='16px Microsoft YaHei';ctx.fillText(r.crs+'   '+r.width+' × '+r.height+' px',995,44);
   ctx.imageSmoothingEnabled=false;ctx.drawImage($('img',plot),640-mw/2,64,mw,mh);
   if(svg.querySelector('.scale')||lines.length){let im=new Image();im.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg));await im.decode();ctx.drawImage(im,640-mw/2,64,mw,mh)}
   ctx.font='bold 20px Arial';ctx.fillText('N ↑',1180,100);
   const step=pair?310:400;
   $$('.legend span',legend).forEach((s,i)=>{ctx.fillStyle=$('b',s).style.background;ctx.fillRect(40+step*i,height+87,18,18);ctx.fillStyle='#203841';ctx.font='18px Microsoft YaHei';ctx.fillText(s.textContent,68+step*i,height+103,step-36)});
   const source=pair?pair[0].provider+'  ·  MNDWI > '+pair[0].threshold+' / '+pair[1].threshold+'  ·  共同有效面积 '+val(r.valid_area)+' km²  ·  净变化 '+sign(r.delta,4)+' km²':'输入文件  '+r.meta.inputs.map(x=>x.name).join(' / ');
   ctx.font='15px Microsoft YaHei';ctx.fillStyle='#526873';ctx.fillText(demo?r.meta.source+(lines.length&&$('.shapes',svg).style.display!=='none'?'  ·  测线为示意线':''):source,40,height+145,1190);
   let link=document.createElement('a');link.download=first+'-'+second+'-掩膜变化.png';link.href=c.toDataURL();link.click()
 });
 add(p,'<div class="source">'+(demo?'来源  Song、Xu、Bai · <a target="_blank" rel="noreferrer" href="https://doi.org/10.5281/zenodo.21211950">Zenodo 21211950</a> · CC BY 4.0。局部活动河道掩膜，示意测线仅供演示。':'栅格边界  '+r.bounds.map(x=>x.toFixed(6)).join(' / '))+'</div>');
 if(lines.length>100)notes(p,['预览绘制前100条测线，全部统计见下表。']);
 if(demo){
   let ann=r.annual;
   let {p:card,c}=chart(el,'样区年度掩膜面积',ann.map(t=>t.年份),[{name:'掩膜面积',type:'bar',barMaxWidth:30,data:ann.map(t=>({value:+t.本年面积_km2,itemStyle:{color:t.复核顺序==='优先复核'?'#cc793a':'#23877a',borderRadius:[4,4,0,0]}}))}],'km²');
   act(card.actions,'↓ 年表 CSV',()=>csvFile('年度掩膜面积',ann));
   c.on('click',o=>{let y=2000+o.dataIndex;if(y===2000)return;let section=$('#plane');$('[name=start]',section).value='2000';$('[name=end]',section).value=y;$('[data-run=run]',section).click();window.scrollTo(0,0)});
   add(card,note('橙色为偏离中位数超过 3 × 1.4826 MAD 的年份，需优先复核原始影像和非目标水体。点击 2001 年以后的柱，载入该年与 2000 年比较。'))
 }
 if(r.lines){table(el,lines,'固定测线交长');notes(el,r.lines.notes)}
 let summary=[{'前期面积_km2':r.before,'后期面积_km2':r.after,'仅前期_km2':r.lost,'仅后期_km2':r.gain,'重叠_km2':r.common,'净变化_km2':r.delta,'共同有效面积_km2':r.valid_area,'坐标系':r.crs,'前期SHA256':r.sha256[0],'后期SHA256':r.sha256[1]}];
 if(pair){
   add(p,'<div class="source">'+pair.map(d=>html(d.provider+' · '+d.product_id+' · MNDWI > '+d.threshold)).join('<br>')+'</div>');
   Object.assign(summary[0],{'前期产品':pair[0].product_id,'后期产品':pair[1].product_id,'前期阈值':pair[0].threshold,'后期阈值':pair[1].threshold})
 }
 act(p.actions,'↓ 面积 CSV',()=>csvFile('两期面积',summary));
 table(el,r.widths,'逐列纵向交长')
}
function annualView(el,r){
 let stations=[...new Set(r.rows.map(t=>t.站名))],years=r.rows.map(t=>t.年份),mi=years.reduce((a,b)=>Math.min(a,b)),ma=years.reduce((a,b)=>Math.max(a,b)),x=Array.from({length:ma-mi+1},(_,i)=>i+mi);
 let map=new Map(r.rows.map(t=>[JSON.stringify([t.站名,+t.年份]),t]));
 metrics(el,[['站点数',stations.length,'站'],['资料范围',mi+'—'+ma,'年'],['站年记录',r.rows.length,'条'],['缺站年或缺测',x.length*stations.length-r.rows.filter(t=>t['年径流量(亿m³)']!=null&&t['年输沙量(亿t)']!=null).length,'条']]);
 for(let [key,name,u] of [['年径流量(亿m³)','年径流量','亿 m³'],['年输沙量(亿t)','年输沙量','亿 t']]){
   let {p}=chart(el,name,x,stations.map(s=>({name:String(s),data:x.map(y=>map.get(JSON.stringify([s,y]))?.[key]??null)})),u,true);
   if(r.meta.source)add(p,'<div class="source">来源  Wen Yihao · <a href="https://doi.org/10.5281/zenodo.15045090" target="_blank" rel="noreferrer">Zenodo 15045090</a> · CC BY 4.0</div>')
 }
 table(el,r.rows,'年水沙表')
}
function edsView(el,r){
 const stations=[...new Set(r.rows.map(t=>t.站名))],parts=Object.keys(r.rows[0]).slice(2,13);
 const x=Array.from({length:49},(_,i)=>1966+i),key='净冲淤面积_m2';
 let k=add(el,'<div class="panel"><div class="controls">'+select('site','断面',stations)+select('component','年变化指标',[key,...parts])+select('year','分项年份',[])+'<span class="muted">正值淤积，负值冲刷，单位 m²</span></div></div>');
 let main=add(el,'<div></div>'),[site,component,year]=$$('select',k);
 function update(reset){
   let data=r.rows.filter(t=>t.站名===site.value);
   if(reset)year.innerHTML=options(data.map(t=>t.年份),data.at(-1).年份);
   let selected=data.find(t=>t.年份==year.value),mark=data.filter(t=>t.备注);
   dispose(main);main.innerHTML='';
   metrics(main,[['年记录',data.length,'条'],['标注待复核',mark.length,'条'],[year.value+' · 河底',fmt(selected.河底,2),'m²'],[year.value+' · 全断面净值',fmt(selected[key],2),'m²']]);
   let bars=x.map(y=>{let row=data.find(t=>+t.年份===y);return row?{value:row[component.value],itemStyle:{color:row[component.value]<0?'#3169aa':'#cb7332',borderColor:row.备注?'#542935':'transparent',borderWidth:row.备注?2:0}}:null});
   let {c,p}=chart(main,site.value+' · '+(component.value===key?'净冲淤面积':component.value),x,[{name:'年变化',type:'bar',data:bars}],'m²',true);
   c.on('click',e=>{if(data.some(t=>t.年份==e.name)){year.value=e.name;update(false)}});
   add(p,note('深色轮廓表示原表有折算或需复核。空缺年份保留空档。点击柱形查看当年分项。'));
   let {c:part}=chart(main,site.value+' · '+year.value+' 年地貌单元',parts,[{name:'年变化',type:'bar',data:parts.map(t=>({value:selected[t],itemStyle:{color:selected[t]<0?'#3169aa':'#cd7537'}}))}],'m²');
   part.setOption({xAxis:{axisLabel:{rotate:24,interval:0,fontSize:11}}});
   if(selected.备注)notes(main,[selected.备注]);
   table(main,data,site.value+' · 年值与备注');
 }
 site.onchange=()=>update(true);year.onchange=component.onchange=()=>update(false);update(true);
 table(el,r.rows.filter(t=>t.备注),'四站需复核记录');table(el,r.rows,'四站全表')
}
function profileView(el,r){
 let sel=add(el,'<div class="panel"><div class="controls">'+select('xs','查看断面',r.sections.map(t=>t.id))+tag(r.datum,'grey')+tag(r.sections.length+' 个断面')+tag(r.volume==null?'仅面积':'河段净体积 '+fmt(r.volume,2)+' m³')+'</div></div>');
 let main=add(el,'<div></div>'),s=$('select',sel);
 function draw(){
  dispose(main);main.innerHTML='';let d=r.sections[s.selectedIndex];
  metrics(main,[['淤积面积',sign(d.plus,2),'m²','warn'],['冲刷面积',fmt(d.minus,2),'m²'],['净冲淤面积',sign(d.net,2),'m²','good'],['平均高程变化',sign(d.mean,4),'m']]);
  const xy=i=>d.points.map(t=>[t[0],t[i]]);
  let {p,c}=chart(main,d.id+' · 断面形态对比',null,[{name:r.before,data:xy(1),showSymbol:false,color:'#3169aa'},{name:r.after,data:xy(2),showSymbol:false,color:'#d07032'}],'高程 (m)',true,'',true);
  c.setOption({grid:{bottom:80},xAxis:{min:'dataMin',max:'dataMax'}});
  add(p,note('共同范围 '+fmt(d.left)+' 至 '+fmt(d.right)+' m。原测点之间线性插值，按交点分开积分。'));
  act(p.actions,'↓ 对齐点列',()=>csvFile(d.id+'-点列',d.points.map(t=>({'起点距_m':t[0],'前期高程_m':t[1],'后期高程_m':t[2],'高差_m':t[2]-t[1]}))));
  if(r.sections.length>1)chart(main,'沿程净冲淤面积',r.sections.map(t=>t.id),[{name:'净面积',type:'bar',barMaxWidth:64,data:r.sections.map(t=>({value:t.net,itemStyle:{color:t.net<0?'#3169aa':'#cd7537'}}))}],'m²')
 }
 s.onchange=draw;draw();table(el,r.summary,'断面冲淤明细');if(r.intervals.length)table(el,r.intervals,'分河段净体积');
 if(r.interval){table(el,r.interval.summary,'实际测次间水沙量');if(r.interval.missing.length)table(el,r.interval.missing,'区间缺测日');notes(el,r.interval.notes)}
}
function modelView(el,r){
 metrics(el,[['训练样本',r.train_n,'条'],['留出样本',r.test_n,'条'],['基线 MAE',fmt(r.mae_base,4),'m'],['加入遥感 MAE',fmt(r.mae_rs,4),'m'],['误差减少量',sign(r.improvement,4),'m',r.improvement>0?'good':'warn']]);
 let {p}=chart(el,'留出期误差比较',['床面不变','水沙与前期河宽','加入遥感变化'],[{name:'MAE',type:'bar',barMaxWidth:95,label:{show:true,position:'top',formatter:e=>fmt(e.value,5)},data:[r.mae_zero,r.mae_base,r.mae_rs].map((v,i)=>({value:v,itemStyle:{color:['#93a8ae','#346ba8','#0a7e70'][i]}}))}],'MAE (m)');
 add(p,note('训练期 '+r.train_years.join('—')+' 年，留出期 '+r.test_years.join('—')+' 年。相对水沙与前期河宽模型，加入同期遥感后 MAE '+(r.improvement>0?'降低':r.improvement<0?'增加':'变化')+' '+fmt(Math.abs(r.improvement),5)+' m。'));
 let data=r.predictions;
 chart(el,'逐样本回估与参考值',data.map(t=>t.断面编号+' · '+t.年份),['参考变化_m','水沙与前期河宽_m','加入遥感_m'].map(k=>({name:k.slice(0,-2),data:data.map(t=>t[k])})),'高程变化 (m)',true);
 table(el,data,'留出期回估');table(el,r.coefficients,'训练标准化与系数')
}
function ris(rows){
 const clean=v=>String(v??'').replace(/[\r\n]/g,' ');
 saveFile('文献题录.ris',rows.map(t=>['TY  - JOUR','TI  - '+clean(t.题名),...t.作者.split('、').filter(Boolean).map(a=>'AU  - '+clean(a)),'PY  - '+clean(t.年份),'JO  - '+clean(t.期刊),'DO  - '+clean(t.DOI),'UR  - '+clean(t.来源),'ER  - '].join('\r\n')).join('\r\n\r\n'))
}
function render(id,r){
 let section=$('#'+id),el=$('.results',section);
 dispose(el);el.innerHTML='';
 let a=r.meta.parameters,rows=r.rows||[],kind=r.meta.op;
 let simulated=r.demo||a.demo&&!['plane','annual','batch'].includes(kind)||rows.some(t=>String(t.来源).includes('模拟'));
 el.dataset.sim=simulated?'1':'';let bar=add(el,'<div class="toolbar"><div class="row">'+tag(simulated?'模拟演示':r.meta.source?'公开资料':r.meta.inputs.length?'本机数据':kind==='match'?'配流结果':'检索结果',simulated?'orange':'')+'<span class="muted">'+html(r.meta.time.slice(0,19).replace('T',' '))+' · '+html(titles[id])+'</span></div><div class="actions"></div></div>'),actions=$('.actions',bar);
 act(actions,'保存到项目',async()=>{
   let title=await ask('保存分析记录','保存本次结果、参数和输入文件摘要。原始资料请单独保管。',titles[id]+(kind==='water'?' '+r.sid:a.start?' '+a.start+'—'+a.end:'')+(simulated?' · 模拟':''));
   if(title){cat=await api('save',{name:title,result:r});toast('记录已保存到当前项目。')}
 },true);
 act(actions,'导出 JSON',()=>saveFile(titles[id]+'.json',JSON.stringify(r,null,2),'application/json'));
 act(actions,'打印图表',()=>window.print());
 const info=kind==='search'?r.meta.retrieval:kind==='match'?r.meta.catalog?.retrieval:null;
 if(info){
   const labels={live:'联网检索',retry:'重试成功',backup:'备用目录',cache:'本机缓存'};
   const row=$('.row',bar);
   row.innerHTML=(simulated?tag('模拟演示','orange'):'')+tag(labels[info.mode]||'影像清单',info.mode==='cache'?'orange':'')+
     '<span class="muted">'+html(info.provider)+' · 清单获取于 '+html(info.fetched.replace('T',' '))+'</span>';
   if(info.reason)notes(el,[info.reason+(info.mode==='cache'?' 已读取相同条件的本机清单，数据未更新。':' 已切换至备用目录。')]);
 }
 switch(kind){
 case 'plane':mapView(el,r,a);break;
 case 'water':waterView(el,r);break;
 case 'series':seriesView(el,r,actions);break;
 case 'migration':migrationView(el,r,actions);break;
 case 'annual':annualView(el,r);break;
 case 'eds':edsView(el,r);break;
 case 'sections':profileView(el,r);break;
 case 'model':modelView(el,r);break;
 case 'digit':{
  metrics(el,[['可用单解',r.matched,'列'],['多解或过厚',r.ambiguous,'列'],['未识别',r.missing,'列'],['连续片段',r.segments,'段']]);
  let p=panel(el,'数字化核对图');act(p.actions,'↓ 核对图',()=>binary('数字化核对.png',r.png));add(p,'<img class="image" src="data:image/png;base64,'+r.png+'" alt="曲线识别结果">');table(el,rows,'数字化点列');break
 }
 case 'daily':table(el,rows,'逐年有效日和年总量');break;
 case 'search':{
  let p=table(el,rows,'候选影像',['影像预览','日期','平台','云量(%)','过境时间(北京时间)','影像ID']);if(rows.length)act(p.actions,'使用清单配流',()=>{navigate('match');let s=$('#match [name=online]');s.value='search';s.onchange()},true);
  if(rows.length>=+a.limit)notes(el,['结果达到条数上限。请缩小检索时段，核实目录完整性。']);break
 }
 case 'match':{
  let selected=rows.filter(t=>t.筛选==='入选');metrics(el,[['候选',rows.length,'景'],['入选',selected.length,'景','good'],['剔除',rows.length-selected.length,'景']]);
  let p=table(el,rows,'配流与筛选理由',['影像预览','筛选','理由','日期','站名','流量(m³/s)','云量(%)','影像ID','平台','过境时间(北京时间)']);if(selected.length)act(p.actions,'↓ 仅入选',()=>csvFile('入选清单',selected));break
 }
 case 'build':{
  metrics(el,[['完成配对',rows.length,'条'],['剔除',r.excluded.length,'条']]);let p=table(el,rows,'模型输入样本');if(rows.length)act(p.actions,'送入模型对照',()=>{navigate('model');$('#model [data-run=paired]').click()},true);
  if(r.excluded.length)table(el,r.excluded,'剔除原因');break
 }
 case 'papers':{let p=table(el,rows,'文献检索结果',['题名','年份','期刊','被引次数','来源','作者','DOI']);if(rows.length)act(p.actions,'↓ RIS',()=>ris(rows));break}
 case 'evidence': table(el,rows,'原文与 PDF 页码',['PDF页','原文片段','文献','命中词'],selectEvidence);break;
 case 'explore':exploreView(el,r);break;
 case 'batch':batchView(el,r);break;
 case 'refs':{
  let issues=rows.filter(t=>t.结构检查!=='结构匹配');
  metrics(el,[['文末非空段',r.total,'段'],['识别 REF',rows.length,'处'],['结构匹配',rows.length-issues.length,'处'],['待核对',issues.length,'处']]);if(!rows.length)notes(el,['未识别到 REF _Ref 交叉引用，请核对域类型。']);
  if(issues.length)table(el,issues,'待核对引文');table(el,rows,'逐句引文检查',['结构检查','对应原句','文末目标段','域显示片段','目标书签','段序','字符位置','文献段序']);break
 }}
 if(kind!=='batch')notes(el,r.notes);
 add(el,'<details class="summary"><summary>数据来源、输入摘要与计算参数</summary><pre>'+html(JSON.stringify(r.meta,null,2))+'</pre></details>')
}

async function chartPng(c,title,el){
 const source=new Image();source.src=c.getDataURL({pixelRatio:3,backgroundColor:'#fff'});await source.decode();
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d');
 canvas.width=source.width;canvas.height=source.height+165;ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
 ctx.fillStyle='#163645';ctx.font='bold 54px Microsoft YaHei';ctx.fillText((el.closest('.results')?.dataset.sim?'模拟  ·  ':'')+title,45,90,canvas.width-70);
 ctx.drawImage(source,0,132);
 let a=document.createElement('a');a.download=title+'.png';a.href=canvas.toDataURL();a.click()
}
function batchView(el,r){
 let rows=r.rows,base=+rows[0].基年;
 metrics(el,[['基年',base,'年'],['有效记录',rows.length,'期'],['剔除',r.excluded.length,'期'],['固定测线',new Set(r.lines.map(t=>t.断面编号)).size,'条']]);
 let x=Array.from({length:+rows.at(-1).年份-base+1},(_,i)=>i+base),lookup=new Map(rows.map(t=>[+t.年份,t]));
 chart(el,'批量掩膜面积 · 各年与基年共同有效范围',x,[{name:'本年面积',data:x.map(y=>lookup.get(y)?.面积_km2??null)},{name:'对应基年面积',data:x.map(y=>lookup.get(y)?.基年面积_km2??null)}],'km²',true);
 notes(el,r.notes);table(el,rows,'历年掩膜统计');
 if(r.lines.length){
   let lineNames=[...new Set(r.lines.map(t=>t.断面编号))];
   let p=add(el,'<div class="panel">'+select('line','查看固定测线',lineNames)+'</div>'),plot=add(el,'<div></div>');
   let draw=()=>{
      dispose(plot);plot.innerHTML='';let sid=$('select',p).value;
      let m=new Map(r.lines.filter(t=>String(t.断面编号)===sid).map(t=>[+t.年份,t]));
      chart(plot,sid+' · 掩膜交长',x,[{name:'本年交长',data:x.map(y=>m.get(y)?.交长_m??null)},{name:'基年交长',data:x.map(y=>m.get(y)?.基年交长_m??null)}],'m',true)
   };$('select',p).onchange=draw;draw();table(el,r.lines,'固定测线逐年统计')
 }
 if(r.excluded.length)table(el,r.excluded,'剔除影像')
}
function exploreView(el,r){
 let a=r.meta.parameters,rows=r.rows;
 metrics(el,[['有效配对',rows.length,'年'],['剔除',r.excluded.length,'条'],...r.stats.map((s,i)=>[i?'输沙量 ρ':'径流量 ρ',fmt(s.rho,3),''])]);
 if(rows.length)for(let [i,k] of ['径流量_亿m3','输沙量_亿t'].entries()){
   let data=rows.map(t=>[t[k],t.冲淤面积_m2,t.年份]);
   let {c}=chart(el,a.site+' · '+a.part.replace('_m2','')+' 与 '+(a.lag?'前一年':'同期')+(i?'输沙':'径流'),null,[{type:'scatter',symbolSize:10,name:'年冲淤面积',data,encode:{x:0,y:1},color:colors[i]}],'冲淤面积 (m²)',false,'',true);
   c.setOption({legend:{show:false},tooltip:{trigger:'item',formatter:d=>d.value[2]+' 年\n'+(i?'输沙量 ':'径流量 ')+fmt(d.value[0])+(i?' 亿 t':' 亿 m³')+'\n冲淤面积 '+fmt(d.value[1])+' m²'},grid:{bottom:42},xAxis:{name:a.station+(i?' · 年输沙量 (亿 t)':' · 年径流量 (亿 m³)')}})
 }
 table(el,r.stats,'Spearman 秩相关');table(el,rows,'参与计算的年份');if(r.excluded.length)table(el,r.excluded,'剔除年份及原因')
}
function showCards(){
 let p=$('#cards .cards');p.replaceChildren();
 if(!cat.cards.length){add(p,'<div class="empty">本项目还没有摘记。</div>');return}
 cat.cards.forEach((c,i)=>{
  let box=add(p,'<div class="summary"><div class="bar"><h3>摘记 '+(i+1)+' · PDF 第 '+html(c.page)+' 页</h3><div class="actions"></div></div><div>'+html(c.sentence)+'</div><p>'+html(c.reference)+'</p><details><summary>查看证据</summary><p>'+html(c.document)+' · '+html(c.quote)+'</p></details></div>');
  act($('.actions',box),'删除',async()=>{if(await ask('移除摘记','本项目中这条摘记将被删除。')){cat=await api('discard',{id:c.id});showCards()}})
 })
}
function selectEvidence(r){
 let dialog=add(document.body,'<dialog class="evidenceCard"><h2>撰写逐句摘记</h2><p>'+html(r.文献)+' · PDF 第 '+html(r.PDF页)+' 页</p><div class="note">'+html(r.原文片段)+'</div><label>完整题录 · 同一题录将共用编号<textarea name="reference" maxlength="1500" rows="2"></textarea></label><label>一句研究摘记<textarea name="sentence" maxlength="1500" rows="3"></textarea></label><details><summary>本机模型辅助转述 · 可选</summary><p>需运行本机 Ollama 并已下载离线模型。只将上方选段发给本机接口，模型生成的草稿请逐字核实。</p><div class="controls"></div></details><div class="error"></div><div class="actions"></div></dialog>');
 const t=$('[name=sentence]',dialog),ref=$('[name=reference]',dialog),controls=$('.controls',dialog),actions=$('.actions',dialog),err=$('.error',dialog),pid=cat.pid;
 ref.value=cat.cards.find(c=>c.digest===r.SHA256)?.reference||'';
 act(controls,'读取已安装模型',async()=>{
   try{
    err.textContent='';let response=await api('models');if(!response.models.length)throw Error('本机未找到离线模型。');
    controls.replaceChildren();add(controls,select('model','本地模型',response.models));act(controls,'生成候选句',async b=>{
      try{b.textContent='转述中…';let res=await api('draft',{model:$('select',controls).value,quote:r.原文片段});
      let draft=$('.draft',dialog)||add($('details',dialog),'<div class="draft note"></div>');draft.textContent=res.text;act(draft,'填入摘记框',()=>{t.value=res.text})}
      catch(e){err.textContent=e.message}finally{b.textContent='生成候选句'}
    })
   }catch(e){err.textContent=e.message}
 });
 act(actions,'取消',()=>dialog.close());act(actions,'核对后保存',async()=>{
   try{
    if(pid!==cat.pid)throw Error('项目已切换，请重新选取。');
    if(!ref.value.trim()||!t.value.trim())throw Error('请填写完整题录与摘记。');
    cat=await api('card',{card:{sentence:t.value,reference:ref.value,document:r.文献,digest:r.SHA256,page:r.PDF页,quote:r.原文片段}});
    dialog.close();toast('已保存，可在“摘记成稿”中导出。')
   }catch(e){err.textContent=e.message}
 },true);
 dialog.onclose=()=>dialog.remove();dialog.showModal()
}


function values(section){
 let opts={},files={};
 for(let e of $$('input[name],select[name]',$('.config',section))){
  if(e.type==='file'){if(e.files[0])files[e.name]=e.files[0]}
  else if(e.type==='checkbox')opts[e.name]=e.checked;
  else opts[e.name]=e.value.trim();
 }
 return {opts,files}
}
function parseNumbers(str){let a=str.split(/[,，\s]+/).map(Number);if(a.length!==4||a.some(x=>!Number.isFinite(x)))throw Error('请输入四个数字，用逗号分隔。');return a}
async function run(id,action,button){
 let n=$('#'+id),error=$('.error',n),text=button.textContent;
 if(n.dataset.busy==='1')return;
 n.dataset.busy='1';busy++;error.textContent='';button.textContent='正在处理…';$$('[data-run]',n).forEach(b=>b.disabled=true);
 try{
  let {opts:a,files}=values(n),props={},op=id;
  a.demo=action==='demo'||id==='plane';
  if(a.demo)files={};
  if(!a.demo&&action==='run'){
    if(id==='annual'&&!files.a)throw Error('读取年表需要选择自有年表。使用内置数据请点击“查看四站公开资料”。');
    if(id==='sections'&&!files.a)throw Error('请先选择带起点距与高程的断面点表。地貌单元年冲淤面积请在“四站年表”读取。');
    if(id==='build'&&(!files.a||!files.b||!files.c))throw Error('配对需要断面点列、站点年水沙量和测次水面宽三张表。可点击“运行模拟样例”试算。');
  }
  if(id==='cards'){
    if(!cat.cards.length)throw Error('请从原文定位页选用一条证据并写入摘记。');
    if(action==='notebook'){
      if(!a.title)throw Error('请填写标题。');
      let doc=await api('notebook',{title:a.title});binary('逐句研究笔记.docx',doc.docx)
    }else csvFile('研究摘记与证据',cat.cards.map(t=>({'摘记':t.sentence,'参考文献':t.reference,'PDF页':t.page,'原文片段':t.quote,'文档':t.document,'SHA256':t.digest})));
    return
  }
  if(id==='batch'){if(a.window&&!a.demo)a.window=parseNumbers(a.window);else delete a.window}
  if(id==='upload'){
    op='plane';a.lines=!!files.l;
    if(a.window)a.window=parseNumbers(a.window);else delete a.window
  }
  if(id==='match'){
    a.online=a.online==='search'&&!a.demo;
    if(a.online){
      let found=cache.search;if(!found?.rows.length)throw Error('请先在“影像目录”页检索，或在记录中打开已保存清单。');
      props.scenes=found.rows;props.catalog=found.meta;delete files.b
    }
    if(a.demo)a.station='示例站'
  }
  if(id==='eds'){a.local=action==='local';if(a.local)files={}}
  if(id==='sections'&&a.demo)Object.assign(a,{station:'',confirmed:true,volume:true,before:'2019-10-01',after:'2024-10-01'});
  if(id==='build'&&a.demo)Object.assign(a,{confirmed:true,boundary:'01-01'});
  if(id==='digit'){
    a.demo=!files.a;a.p1=parseNumbers(a.p1);a.p2=parseNumbers(a.p2);delete a.pick;
  }
  if(id==='model'&&action==='paired'){
    if(!cache.build?.rows.length)throw Error('请先生成配对样本或打开已保存的配对记录。');
    a.demo=cache.build.meta.parameters.demo;props.dataset={rows:cache.build.rows,meta:cache.build.meta};files={}
  }
  if(id==='evidence'){
    if(action==='importpdf'){
      cat=await api('importpdf',{},files);
      library();toast(cat.notes?.join(' ')||'PDF 已建立索引。');return
    }
    files={}
  }
  if(id==='search')props.offline=action==='offline';
  if(id==='migration'&&a.source==='current')props.series=cache.series;
  if(id==='water')button.textContent='读取原始波段…';
  let result=id==='series'?await runSeries(n,a,files,action):await api(op,{opts:a,...props},files);
  cache[id]=result;render(id,result)
  if((id==='water'||id==='series'||id==='migration'||result.water_scenes)&&active===id)$('.results',n).scrollIntoView({block:'start'})
 }catch(e){
  error.textContent=e.message+($('.results',n).childElementCount?' 下方保留上一次成功结果。':'');console.warn(e.message)
 }finally{
   busy--;n.dataset.busy='';button.textContent=text;$$('[data-run]',n).forEach(b=>b.disabled=false)
 }
}
function localTable(el,head,items,draw){
 let t=add(el,'<div class="table"><table><thead><tr>'+head.map(s=>'<th>'+s+'</th>').join('')+'</tr></thead><tbody></tbody></table></div>');
 for(let item of items){
   let tr=add($('tbody',t),'<tr></tr>');draw(tr,item)
 }
}
function library(){
 let el=$('#evidence .library');if(!el)return;el.replaceChildren();
 if(cat.papers.length)localTable(el,['已索引文献','页数','管理'],cat.papers,(tr,r)=>{
  add(tr,'<td class="wrap">'+html(r.title)+'</td><td>'+r.pages+'</td><td></td>');
  act(tr.lastElementChild,'移除索引',async()=>{
   if(await ask('移除本地文字索引',r.title+'。原文件及已保存的分析记录会保留。')){
    cat=await api('forget',{id:r.id});library();$('#evidence .results').replaceChildren();delete cache.evidence
   }
  })
 })
}
function archive(){
 let el=$('#history .archive');el.replaceChildren();
 metrics(el,[['已存分析',cat.history.length,'项'],['已索引文献',cat.papers.length,'篇'],['本机项目',cat.projects.length,'个']]);
 let p=panel(el,'本项目分析记录');
 if(!cat.history.length)add(p,'<div class="empty">在任一分析结果上方点击“保存到项目”，即可在这里重新打开。</div>');
 else localTable(p,['名称','模块','保存时间','操作'],cat.history,(tr,t)=>{
   add(tr,'<td class="wrap">'+html(t.title)+'</td><td>'+html(titles[t.kind])+'</td><td>'+html(t.stamp.slice(0,19).replace('T',' '))+'</td><td><div class="actions"></div></td>');
   let cell=$('.actions',tr);
   act(cell,'打开',async()=>{
    if(busy)return toast('请等待当前计算结束后打开记录。');
    let pid=cat.pid,r=await api('read',{id:t.id});if(cat.pid!==pid)return;
    let id=r.meta.op==='plane'&&!r.meta.parameters.demo?'upload':r.meta.op;
    navigate(id,true);cache[id]=r;
    let n=$('#'+id);
    for(let [k,v] of Object.entries(r.meta.parameters)){
      let field=$$('input,select',$('.config',n)).find(e=>e.name===k);if(!field||field.type==='file')continue;
      if(field.type==='checkbox')field.checked=v;else field.value=Array.isArray(v)?v.join(','):v
    }
    if(id==='upload')$('[name=mode]',n).onchange();
    if(id==='sections'||id==='build'){for(let box of $$('input[type=checkbox]',n))box.checked=false}
    if(id==='match'){$('[name=online]',n).value=r.meta.parameters.online?'search':'file';$('[name=online]',n).onchange()}
    if(id==='migration')await migrationSources(n,{...r.meta.parameters,seriesTime:r.meta.series.time});
    else $('.error',n).textContent='已打开历史结果。重新计算时请核对参数并重新选择相应的原始文件。';
    if(cat.pid!==pid||!n.isConnected)return;
    render(id,r)
   });
   act(cell,'导出',async()=>{let r=await api('read',{id:t.id});saveFile(t.title+'.json',JSON.stringify(r),'application/json')});
   act(cell,'删除',async()=>{if(await ask('删除这条记录',t.title+'。本次删除不可恢复，原始资料会保留。')){cat=await api('remove',{id:t.id});archive()}})
 });
 add(p,'<p class="caption">本机目录　'+html(cat.folder)+'</p>');
 add(p,note('退出平台后可复制 lab.sqlite 备份全部项目。数据库包含分析结果与已索引 PDF 的文字；原始文件请另行备份。'))
}
function calibration(n){
 let img=$('.cal',n),get=k=>$('[name='+k+']',n),link=null;
 get('a').onchange=()=>{
  if(link)URL.revokeObjectURL(link);let f=get('a').files[0];
  if(f&&f.size>24*1024*1024){get('a').value='';toast('图片请控制在 24 MiB 内。');f=null}
  img.src=f?(link=URL.createObjectURL(f)):'/samples/diagram.png';get('pick').value='p1'
 };
 img.onclick=e=>{
  const box=img.getBoundingClientRect(),x=Math.min(img.naturalWidth-1,Math.floor((e.clientX-box.left)*img.naturalWidth/box.width)),y=Math.min(img.naturalHeight-1,Math.floor((e.clientY-box.top)*img.naturalHeight/box.height));
  let k=get('pick').value;
  if(k==='color'){
    let canvas=document.createElement('canvas');canvas.width=canvas.height=1;let ctx=canvas.getContext('2d');ctx.drawImage(img,x,y,1,1,0,0,1,1);
    get('color').value='#'+Array.from(ctx.getImageData(0,0,1,1).data).slice(0,3).map(v=>v.toString(16).padStart(2,'0')).join('');
    toast('已取色 '+get('color').value)
  }else{
    let v=get(k).value.split(/[,，\s]+/);get(k).value=[x,y,v[2]??'',v[3]??''].join(',');get('pick').value=k==='p1'?'p2':'color';toast('像素坐标 '+x+', '+y+'，请核对对应的起点距与高程。')
  }
 }
}
function navigate(id,fresh=false){
 let group=groups.findIndex(g=>g[2].some(t=>t[0]===id)),[title,sub,tabs]=groups[group];
 active=id;document.title=title+' · 黄河地貌实验室';
 $('h1').textContent=title;$('#sub').textContent=sub;
 $$('nav button').forEach((b,i)=>b.classList.toggle('active',i===group));
 let tabsEl=$('#tabs');tabsEl.replaceChildren();
 if(tabs.length>1)for(let [k,s] of tabs){let b=add(tabsEl,'<button>'+s+'</button>');b.onclick=()=>navigate(k);b.classList.toggle('active',k===id)}
 $$('#pages>section').forEach(n=>n.hidden=n.id!==id);
 let n=$('#'+id);
 if(n&&fresh){dispose(n);n.remove();n=null}
 if(!n){
  n=add($('#pages'),'<section id="'+id+'">'+forms[id]()+'<div class="error" role="alert"></div><div class="results"></div></section>');
  for(let b of $$('[data-run]',n))b.onclick=()=>run(id,b.dataset.run,b);
  if(id==='upload'){let mode=$('[name=mode]',n);mode.onchange=()=>$('.idx',n).hidden=mode.value!=='index'}
  if(id==='match'){let source=$('[name=online]',n);source.onchange=()=>$('[name=b]',n).parentElement.hidden=source.value==='search'}
  if(id==='digit')calibration(n);
  if(id==='explore')$('[name=site]',n).onchange=e=>$('[name=station]',n).value=e.target.value;
  if(!fresh){
    let action={plane:'run',annual:'demo',sections:'demo',eds:cat.eds?'local':null}[id];
    if(action)$('[data-run='+action+']',n).click()
  }
 }
 n.hidden=false;
 if(id==='basin')showBasin(n);
 if(id==='water')showPair();
 if(id==='migration'&&!fresh&&n.dataset.busy!=='1')migrationSources(n);
 if(id==='history')archive();if(id==='cards')showCards();if(id==='evidence')library();
 window.scrollTo(0,0);requestAnimationFrame(resize)
}
function switchProject(info){
 if($('#basin'))disposeBasin($('#basin'));
 cat=info;$('#project').innerHTML=options(cat.projects.map(t=>[t.id,t.title]),cat.pid);
 dispose($('#pages'));$('#pages').replaceChildren();
 for(let k in cache)delete cache[k];navigate('plane')
}
async function start(){
 for(let [i,g] of groups.entries()){
   if([0,5,7].includes(i))add($('nav'),'<div class="navcap">'+({0:'数据与观测',5:'分析与写作',7:'工作空间'})[i]+'</div>');
   let b=add($('nav'),`<button><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="${g[3]}"/></svg>${g[0]}</button>`);
   b.onclick=()=>navigate(g[2][0][0])
 }
 $('#project').onchange=async e=>{
   let pid=+e.target.value;e.target.value=cat.pid;
   if(busy)return toast('请等待当前计算结束。');
   if(pid!==cat.pid&&await ask('切换项目','未保存的分析会清空，已保存记录仍可打开。'))switchProject(await api('info',{pid}))
 };
 $('#add').onclick=async()=>{
  if(busy)return toast('请等待当前计算结束。');
  let name=await ask('新建项目','输入项目名称并切换。当前未保存的分析会清空。','');
  if(name)try{switchProject(await api('new',{name}))}catch(e){toast(e.message)}
 };
 $('#exit').onclick=async()=>{
   if(await ask('退出本机服务','所有本平台标签页都会断开，未保存的结果会丢失。')){
    await api('stop');document.body.innerHTML='<div id="mask"><h1>本地服务已关闭</h1><p>可以关闭此标签页。下次双击启动程序即可继续。</p></div>'
   }
 };
 switchProject(await api('info'));
 if(location.hash==='#basin')navigate('basin');
 if(location.hash==='#search')navigate('search');
 if(location.hash==='#water')navigate('water');
 if(location.hash==='#series')navigate('series');
 if(location.hash==='#migration')navigate('migration');
 setInterval(()=>{if(!$('#mask'))api('alive').catch(e=>toast(e.message))},90000)
}
start().catch(e=>toast(e.message));
