'use strict';

function seriesForm(){
 return box('同月选景与河宽测量',
   controls(select('sensor','影像目录',[['landsat','Landsat · 30 m'],['sentinel','Sentinel-2 · 20 m']]),
     num('start','起始年',2022),num('end','终止年',2024),select('month','月份',Array.from({length:12},(_,i)=>[i+1,(i+1)+' 月']),5),
     field('bbox','经纬度范围 · 西,南,东,北','115.132,35.397,115.237,35.444','text','grow'))+
   controls(num('cloud','整景云量上限 %',20),num('coverage','范围有效率下限 %',90),num('tries','每年最多尝试景数',3),
     num('threshold','MNDWI 阈值',0),num('spacing','法线间距 m',300))+
   '<details><summary>按同日流量筛选 · 可选</summary>'+
    controls(file('a','逐日水文表'),field('station','站名 · 单站可留空'),num('qmin','下限 m³/s',400),num('qmax','上限 m³/s',600),sample('daily.csv','模拟格式示例'))+
   note('上传表格后启用流量筛选。按北京时间匹配同日日均流量，请核对水流传播时间和涨落过程。')+'</details>'+
   '<div class="series-run"><p>逐年按云量从低到高尝试，每年取一景。只选景无需读取波段。每边最多 1024 像元。</p>'+
   row(btn('仅选景','pick',false),btn('选景并测宽'))+'</div>'+
   '<div class="series-progress" hidden><div role="status" aria-live="polite"></div><progress max="1"></progress><button type="button">停止</button></div>',
   tag('每年最多 1 景','grey'))
}

async function runSeries(n,a,files,action){
 const progress=$('.series-progress',n),status=$('[role=status]',progress),meter=$('progress',progress),stop=$('button',progress);
 const job=crypto.randomUUID(),fields=$$('.config input,.config select',n);
 let ended=false,polling=false,stopping=false;
 a.only=action==='pick';
 fields.forEach(f=>f.disabled=true);
 progress.hidden=false;stop.disabled=false;meter.removeAttribute('value');
 status.textContent='正在检查检索条件…';
 stop.onclick=async()=>{
   stop.disabled=true;stopping=true;status.textContent='当前请求完成后停止，保留已处理结果。';
   try{await api('series_stop',{job})}catch(e){toast(e.message)}
 };
 const poll=async()=>{
   if(ended||polling)return;
   polling=true;
   try{
     const data=await api(stopping?'series_stop':'series_status',{job});
     if(data.running&&!ended&&!stopping){
       status.textContent=data.message;meter.value=(data.done+0.2)/data.total
     }
   }catch{}finally{polling=false}
 };
 const timer=setInterval(poll,900);
 try{return await api('series',{job,opts:a},files)}
 finally{
   ended=true;clearInterval(timer);progress.hidden=true;stop.onclick=null;
   fields.forEach(f=>f.disabled=false)
 }
}

function seriesView(el,r,actions){
 const a=r.meta.parameters,frames=r.frames;
 if(frames.length>1&&r.fixed.length)act(actions,'平面迁移 →',()=>{
   if($('#migration')?.dataset.busy==='1')return toast('正在计算迁移，请稍后再试。');
   navigate('migration',true);
   migrationSources($('#migration'),{source:'current',seriesTime:r.meta.time})
 });
 const name='河宽_'+a.sensor+'_'+a.start+'-'+a.end+'_'+a.month+'月'+(r.demo?'_含模拟配流':'');
 act(actions,'↓ GIS 成果包',async b=>{
   const label=b.textContent;b.textContent='打包中…';
   try{const data=await api('series_zip',{result:r});binary(name+'.zip',data.zip)}
   finally{b.textContent=label}
 },true);
 if(r.stopped)notes(el,['已提前停止。此处仅显示已处理的时段。']);
 const years=Array.from({length:+a.end-Number(a.start)+1},(_,i)=>+a.start+i);
 if(a.only||!frames.length){
   metrics(el,[['完成检索',r.stats.filter(s=>s.目录景数!=='').length,'年'],['有候选影像',r.stats.filter(s=>s.合格景数>0).length,'年'],['候选影像',r.candidates.length,'景'],['尝试提取',r.attempts.length,'景']]);
 }else{
   const ref=r.rows[0];
   metrics(el,[['采用年份',frames.length,' / '+years.length],['共同有效率',fmt(ref.共同有效率_pct,2),'%'],[frames.length>1?'全期可比固定线':'单期有效固定线',ref.全期可比线数,'条'],['逐年有效法线',r.widths.filter(x=>x.连续水宽_m!=null).length,'条']]);
   const missing=r.stats.filter(s=>s.状态!=='已采用').map(s=>s.年份);
   if(missing.length)notes(el,['未采用 '+missing.join('、')+' 年。折线图保留空缺，原因见下方逐年选景与逐景检查。']);
   if(ref.共同有效率_pct<80)notes(el,['共同有效率低于 80%，建议缩短时段并检查云影位置。']);
   if(!r.meta.inputs.length)notes(el,['未配流。各期流量差异会影响水面宽度，解释河道变化前请核对水情。']);
   seriesMap(el,r);
   if(frames.length>1){
     const byYear=new Map(r.rows.map(d=>[d.年份,d])),seq=k=>years.map(y=>byYear.get(y)?.[k]??null);
     if(r.fixed.length){
       const fixed=[...new Set(r.fixed.map(d=>d.断面编号))];
       const count=ref.全期可比线数;
       const common=r.fixed.find(d=>d.全期可比==='是')?.断面编号;
       if(count<=1)notes(el,[count?'仅有 '+common+' 在所有入选年份均有效。该线结果只描述本处水面变化。':'没有全期可比的固定线。可逐线查看有记录的年份。']);
       const g=chart(el,'同一位置的水面总交长',years,[{name:'固定测线',data:[]}],'m',years.length>12);
       const choices=count>1?[['all','全期可比线中位数'],...fixed]:fixed;
       const choose=add(g.p.actions,'<select aria-label="选择固定测线">'+options(choices,count>1?'all':common||fixed[0])+'</select>');
       choose.onchange=()=>{
         const data=new Map(r.fixed.filter(d=>d.断面编号===choose.value).map(d=>[d.年份,d.水面总交长_m]));
         g.c.setOption({series:[{name:choose.value==='all'?count+' 条可比线中位数':choose.value,showSymbol:true,data:choose.value==='all'?seq('固定线总交长中位数_m'):years.map(y=>data.get(y)??null)}]})
       };
       choose.onchange();
       add(g.p,note('固定线沿基年法向延伸至研究区边界，累加全部水段。沿线缺测或水体触及端点时留空。'));
       const change=chart(el,'相对 '+ref.固定线基年+' 年的逐线变化',years,[{type:'bar',name:'总交长变化中位数',data:seq('逐线变化中位数_m')},
         {name:'配对线数',showSymbol:true,data:seq('与基年配对线数')}],'m',years.length>12);
       change.c.setOption({yAxis:[{name:'变化 (m)',type:'value'},{name:'线数 (条)',type:'value',min:0,minInterval:1,splitLine:{show:false}}],series:[{}, {yAxisIndex:1}]});
       add(change.p,note('逐线计算当年与基年的差值，再取中位数。每年采用两期均有效的测线，数量和位置可能变化。'))
     }else notes(el,['没有全期可比的固定测线，请检查缺测范围或缩短比较时段。']);
     chart(el,'各年共同有效范围内的水面面积',years,[{name:'共同区水面',showSymbol:true,data:seq('共同区水面_km2')}],'km²',years.length>12)
   }
   table(el,r.rows,'年度测量结果',['年份','日期','范围有效率_pct','主水体占比_pct','单景水面_km2','共同区水面_km2','共同区水面保留率_pct','与基年配对线数','逐线变化中位数_m','固定线总交长中位数_m','连续水宽中位数_m','主路径_km','流量(m³/s)','复核']);
   if(r.fixed.length)table(el,r.fixed,'固定测线 · 各汊总交长',['年份','断面编号','基年','沿程_m','水面总交长_m','较基年变化_m','连续段数','全期可比','质量标记']);
   table(el,r.widths,'逐年法线 · 中心所在连续水段',['年份','编号','沿程_m','连续水宽_m','质量标记','中心X','中心Y'])
 }
 table(el,r.stats,'逐年选景',['年份','目录景数','合格景数','状态','清单状态','说明']);
 if(r.attempts.length)table(el,r.attempts,'逐景检查',['年份','日期','年内排序','整景云量_pct','范围有效率_pct','处理结果','掩膜来源','影像ID']);
 table(el,r.candidates,'合格候选 · 年内排序 1 为首选',['影像预览','年份','年内排序','日期','平台','云量(%)','流量(m³/s)','水文来源','影像ID'])
}

function seriesMap(el,r){
 const p=panel(el,'主水体中心线与测线');
 const year=add(p.actions,'<select aria-label="查看年份">'+options(r.frames.map(f=>[f.year,f.date]))+'</select>');
 const layer=add(p.actions,'<select aria-label="测线图层">'+options([['width','当年法线'],['fixed','固定测线'],['none','仅中心线']])+'</select>');
 const show=add(p.actions,check('axis','中心线',true));
 const imagery=imageryLayer(p,()=>{if(selected)draw()});
 const quality=add(el,'<div></div>');
 const legend=add(p,'<div class="legend"></div>');
 const stage=add(p,'<div class="axis-stage"><canvas aria-label="主水体与测线分布"></canvas></div>');
 const detail=add(p,'<div class="axis-detail"></div>'),review=add(p,'<div></div>'),source=add(p,'<div class="source"></div>');
 const canvas=$('canvas',stage),ctx=canvas.getContext('2d');
 let serial=0,selected,paths=[],scale;
 function draw(){
   const f=selected,s=scale,aff=f.affine,axis=f.axis;
   const pixel=([x,y])=>[(x-aff[2])/aff[0]*s,(y-aff[5])/aff[4]*s];
   const stroke=(points,color,width,dash=[])=>{
     ctx.beginPath();points.forEach((pt,i)=>i?ctx.lineTo(...pt):ctx.moveTo(...pt));
     ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dash);ctx.stroke()
   };
   imagery.draw(ctx,f.img,0,0,canvas.width,canvas.height);
   const fixed=layer.value==='fixed',visible=layer.value!=='none',overlay=$('input',show).checked;
   const ink=fixed?'#822d69':'#f5fcff';
   legend.innerHTML=imagery.legend()+(overlay?marker('#f8a33a','中心线'):'')+
     (visible?marker(ink,fixed?'固定测线':'当年法线')+marker('#d14939','需复核'):'');
   if(visible&&!fixed)$$('b',legend).at(-2).style.border='2px solid #194967';
   paths=[];
   const lines=fixed?r.fixed.filter(x=>x.年份===f.year):axis.sections;
   if(visible)lines.forEach((d,i)=>{
     const pts=fixed?[[d.起点X,d.起点Y],[d.终点X,d.终点Y]]:d.points;
     const width=fixed?d.水面总交长_m:d.width;
     const flag=fixed?d.质量标记:d.flag;
     const id=fixed?d.断面编号:'N'+String(i+1).padStart(3,'0');
     const caution=flag!=='完整覆盖';
     const label=id+' · '+(fixed?'总交长':'连续水宽')+' '+(width==null?'缺测':fmt(width,1)+' m')+' · '+flag;
     if(!pts.length){
       const [x,y]=pixel(d.center);ctx.fillStyle='#d14939';ctx.beginPath();ctx.arc(x,y,5,0,2*Math.PI);ctx.fill();
       paths.push({a:[x,y],b:[x,y],label});return
     }
     const [a,b]=pts.map(pixel);
     if(!fixed)stroke([a,b],'#194967',5);
     stroke([a,b],caution?'#d14939':ink,fixed?2.8:2.4,width==null?[8,6]:[]);
     paths.push({a,b,label})
   });
   if(overlay){
     const line=axis.center.map(pixel);
     stroke(line,'#593a1f',6);stroke(line,'#f8a33a',3.6)
   }
   const length=[5000,2000,1000,500,200,100,50,20,10].find(d=>d<=f.width*f.pixel/5);
   ctx.font='bold 23px Arial';ctx.fillStyle='#183442';ctx.fillText('N ↑',canvas.width-69,35);
   if(length&&canvas.height>100){
     const w=length/f.pixel*s, y=canvas.height-24;
     ctx.fillStyle='#ffffffe0';ctx.fillRect(16,y-44,Math.max(w+22,112),59);
     ctx.fillStyle='#183442';ctx.fillText(length>=1000?length/1000+' km':length+' m',26,y-13);
     stroke([[26,y-6],[26,y],[26+w,y],[26+w,y-6]],'#183442',3)
   }
   const row=r.rows.find(d=>d.年份===f.year);
   const desc=layer.value==='none'?'主路径 '+fmt(axis.length/1000,2)+' km':
     !paths.length?'当前没有可用固定线':fixed?'固定线共 '+paths.length+' 条 · 端点固定，累加全部水段':
     '连续水宽中位数 '+fmt(row.连续水宽中位数_m,1)+' m · 有效法线 '+row.有效法线数+' / '+row.法线总数;
   detail.textContent=desc+(paths.length?'　移动指针或点选测线查看数值。':'');
   review.replaceChildren();
   if(row.复核!=='请核对主汊')notes(review,[row.复核+'。请检查中心线是否贯通目标河段。']);
   source.textContent='主水体占比 '+fmt(row.主水体占比_pct,1)+'% · '+f.crs+' · '+f.pixel+' m · '+f.provider+' · '+f.sid;
   canvas.onpointerleave=()=>detail.textContent=desc;
   canvas.onpointermove=canvas.onpointerdown=e=>{
     const rect=canvas.getBoundingClientRect(),k=canvas.width/rect.width,x=(e.clientX-rect.left)*k,y=(e.clientY-rect.top)*k;
     let best=10*k,text=desc;
     for(const {a,b,label} of paths){
       const dx=b[0]-a[0],dy=b[1]-a[1],u=Math.max(0,Math.min(1,((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy||1)));
       const d=Math.hypot(x-a[0]-u*dx,y-a[1]-u*dy);
       if(d<best){best=d;text=label}
     }
     detail.textContent=text
   }
 }
 async function update(){
   const task=++serial, f=r.frames.find(d=>d.year===+year.value);
   quality.replaceChildren();
   classificationPanel(quality,r,f);
   selected=null;const img=new Image();img.src='data:image/png;base64,'+f.png;
   await img.decode();if(task!==serial)return;
   selected={...f,img};scale=1800/Math.max(f.width,f.height);
   canvas.width=Math.round(f.width*scale);canvas.height=Math.round(f.height*scale);
   imagery.set(f,r.meta.parameters.bbox)
 }
 year.onchange=update;layer.onchange=show.onchange=()=>{if(selected)draw()};
 act(p.actions,'↓ 地图 PNG',()=>{
   if(!selected)return;
   const f=selected,w=Math.max(1100,canvas.width+80),h=canvas.height+202;
   const out=document.createElement('canvas');out.width=w;out.height=h;
   const g=out.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,w,h);
   const overlays=[$('input',show).checked?'中心线':'',layer.value==='none'?'':layer.selectedOptions[0].textContent].filter(Boolean);
   g.fillStyle='#173541';g.font='bold 30px Microsoft YaHei';g.fillText(f.date+'  '+imagery.caption()+overlays.map(x=>' · '+x).join('')+(r.demo?' · 模拟配流':''),40,50,w-360);
   g.font='21px Microsoft YaHei';g.fillText(f.crs+'  ·  '+f.pixel+' m',w-300,50);
   g.drawImage(canvas,(w-canvas.width)/2,78);
   $$('.legend span',legend).forEach((node,i)=>{
     const x=40+i*(w-80)/5;g.fillStyle=$('b',node).style.background;g.fillRect(x,h-90,21,21);
     if($('b',node).style.border){g.strokeStyle='#194967';g.lineWidth=2;g.strokeRect(x,h-90,21,21)}
     g.fillStyle='#173541';g.fillText(node.textContent,x+30,h-72)
   });
   g.fillStyle='#496372';g.font='19px Microsoft YaHei';g.fillText(f.provider+' · '+f.sid+' · MNDWI > '+r.meta.parameters.threshold,40,h-24,w-80);
   const link=document.createElement('a');link.download=f.date+'-'+layer.value+'.png';link.href=out.toDataURL();link.click()
 });
 update()
}
