'use strict';

function migrationForm(){
 return box('沿固定测线比较河道位置',
   '<div class="controls"><label class="grow">多年河宽成果<select name="source"></select></label>'+
   select('start','前期影像',[])+select('end','后期影像',[])+'</div>'+
   controls(select('downstream','河段总体下游方向',[['east','向东 →'],['north','向北 ↑'],['west','向西 ←'],['south','向南 ↓']]),
     btn('计算平面迁移'),'<button class="to-series">前往多年河宽</button>','<span class="caption migration-info" role="status"></span>')+
   note('请按河段实际流向选择方向。面向下游，向左为正，向右为负。两期之间的各年与所选前期分别比较。'),
   tag('本机计算','grey'))
}

async function migrationSources(n,restore=null){
 const src=$('[name=source]',n),from=$('[name=start]',n),to=$('[name=end]',n),run=$('[data-run]',n);
 const current=cache.series,info=$('.migration-info',n);
 $('.to-series',n).onclick=()=>navigate('series');
 const choices=cat.history.filter(h=>h.kind==='series').map(h=>[String(h.id),h.title]);
 if(current?.frames?.length>=2&&current.fixed?.length)choices.unshift(['current','当前测宽 · '+current.frames[0].date+' 至 '+current.frames.at(-1).date]);
 const old=src.value, prior=from.value?{start:from.value,end:to.value}:null;
 let val=restore?.source??old;
 if(restore?.source==='current'&&restore.seriesTime!==current?.meta.time)val='unavailable';
 if(restore&&!choices.some(t=>t[0]===val))choices.unshift([val,'原始记录未打开 · 仍可查看下方成果']);
 src.innerHTML=options(choices,val);
 async function selectDates(preset){
   const task=Symbol();src.task=task;run.disabled=true;
   from.replaceChildren();to.replaceChildren();
   info.textContent='正在读取可用日期…';
   try{
     if(!src.value)throw Error('先完成至少两期测宽，或打开本项目已有的多年河宽记录。');
     if(src.value==='unavailable')throw Error('重新计算前请先打开对应的多年河宽记录。');
     const d=src.value==='current'?{dates:current.frames.map(t=>t.date),base:current.fixed[0].基年,demo:current.demo}:
       await api('migration_source',{id:src.value});
     if(task!==src.task)return;
     const years=d.dates.map(day=>[day.slice(0,4),day]);
     from.innerHTML=options(years.slice(0,-1),preset?.start);
     const update=end=>{
       const later=years.filter(([y])=>y>from.value);
       to.innerHTML=options(later,later.some(t=>t[0]===end)?end:later.at(-1)[0])
     };
     update(preset?.end);from.onchange=()=>update(to.value);
     info.textContent=d.dates.length+' 期影像 · 沿用 '+d.base+' 年固定测线'+(d.demo?' · 模拟配流':'');
     run.disabled=false
   }catch(e){if(task===src.task)info.textContent=e.message}
 }
 src.onchange=()=>selectDates();
 await selectDates(restore||(old===src.value?prior:null))
}

function migrationView(el,r,actions){
 const s=r.summary[0],a=r.area,key=r.first.date+'_'+r.last.date;
 act(actions,'↓ GIS 成果包',async b=>{
   b.textContent='打包中…';
   try{const out=await api('migration_zip',{result:r});binary('平面迁移_'+key+'.zip',out.zip)}
   finally{b.textContent='↓ GIS 成果包'}
 },true);
 const measure=(title,k)=>[title,s[k]==null?'—':sign(s[k],1),'m'];
 metrics(el,[['主统计测线',s.主统计线数,' / '+r.rows.length+' 条'],
   measure('中心线位移中位数','中心线位移中位数_m'),measure('左岸水边线位移中位数','左岸位移中位数_m'),measure('右岸水边线位移中位数','右岸位移中位数_m')]);
 notes(el,[r.first.date+' → '+r.last.date+' · '+r.meta.hydro+'。另有 '+s.待复核线数+' 条多段水体测线待复核，'+s.不可测线数+' 条不可测。'+
   (!s.主统计线数?'主统计无有效样本，请核对下游方向及逐线标记。':'中位数只概括通过检查的测线。')]);
 const focus=migrationMap(el,r);
 const geom=panel(el,'水面变化与弯曲度',tag('共同有效区 '+fmt(a.valid,4)+' km²','grey'));
 const cells=[['仅前期有水',fmt(a.loss,4)+' km²'],['仅后期有水',fmt(a.gain,4)+' km²'],['两期有水',fmt(a.stable,4)+' km²'],['水面净变化',sign(s.净水面变化_km2,4)+' km²']];
 add(geom,'<div class="area-list">'+cells.map(([label,v])=>'<div>'+label+'<strong>'+v+'</strong></div>').join('')+'</div>');
 add(geom,note(s.弯曲度起止测线?'共用测线 '+html(s.弯曲度起止测线)+' 间，中心线路径长与弦长之比从 '+fmt(s.前期弯曲度,4)+' 变为 '+fmt(s.后期弯曲度,4)+'。起止测线可能包含待复核点。':'缺少两条顺序一致的共用测线，弯曲度留空。'));
 add(geom,note('水面范围包括支汊和孤立水体。水位、滩地湿度和分类误差都能改变水边线，河床冲淤量需另用地形或断面实测资料计算。'));
 const vals=r.rows.filter(d=>d.中心线位移_m!=null);
 if(vals.length){
   const g=chart(el,r.first.year+'—'+r.last.year+' 年固定测线横向位移 · 左正右负，空心点待复核',r.rows.map(d=>d.断面编号),
     ['中心线','左岸','右岸'].map((k,i)=>({type:'scatter',name:i?k+'水边线':k,symbolSize:8,
       data:r.rows.map(d=>d[k+'位移_m']==null?null:{value:d[k+'位移_m'],symbol:d.质量标记==='完整覆盖'?'circle':'emptyCircle'})})),'m',r.rows.length>36);
   g.c.on('click',e=>{
     if(e.componentType!=='series')return;
     const layer=$('[aria-label=迁移图层]',el);
     layer.value=['中心线','左岸','右岸'][e.seriesIndex];layer.onchange();
     focus(r.rows[e.dataIndex].断面编号).scrollIntoView({block:'center'})
   });
   add(g.p,note('实心点参与主统计，空心点为多段水体。点击数据点在地图上定位对应测线。'))
 }
 table(el,r.rows,'逐线位移与速率',['断面编号','质量标记','中心线位移_m','中心线速率_m年','左岸位移_m','左岸速率_m年','右岸位移_m','右岸速率_m年','沿程_m']);
 if(r.trend.length){
   const years=Array.from({length:r.last.year-r.first.year},(_,i)=>r.first.year+1+i);
   const byYear=new Map(r.trend.map(t=>[t.年份,t]));
   const seq=k=>years.map(y=>byYear.get(y)?.[k]??null);
   const g=chart(el,'相对 '+r.first.year+' 年的中心线位移',years,[
     {name:'位移中位数',showSymbol:true,data:seq('中心线位移中位数_m')},
     {name:'主统计线数',type:'bar',itemStyle:{color:'#b8d2e7'},data:seq('主统计线数')}],'m',years.length>12);
   g.c.setOption({xAxis:{axisLabel:{showMaxLabel:true}},yAxis:[{type:'value',name:'位移 (m)'},{type:'value',min:0,minInterval:1,name:'测线 (条)',splitLine:{show:false}}],series:[{z:3},{yAxisIndex:1}]});
   add(g.p,note('各年主统计线的位置和数量会变化，缺年及无有效线的年份留空。点击有数据的年份可将其设为后期影像。'));
   g.c.on('click',e=>{
     const year=years[e.dataIndex],n=$('#migration');
     if(!byYear.has(year)||n.dataset.busy)return;
     if(!$$('[name=end] option',n).some(t=>+t.value===year)||$('[name=source]',n).value!==r.meta.parameters.source||+$('[name=start]',n).value!==r.first.year)
       return toast('请先选回原测宽记录与前期年份。');
     $('[name=end]',n).value=year;$('[name=downstream]',n).value=r.meta.parameters.downstream;
     $('.config',n).scrollIntoView({block:'center'});toast('已选 '+year+' 年，点击“计算平面迁移”更新地图。')
   })
   table(el,r.trend,'逐年相对前期的迁移',['后期日期','主统计线数','待复核线数','不可测线数','中心线位移中位数_m','左岸位移中位数_m','右岸位移中位数_m','弯曲度起止测线','前期弯曲度','后期弯曲度']);
 }
 table(el,r.summary,'两期汇总与计算区间');
 classificationPanel(el,r,r);
 positionPanel(el,r,key)
}
