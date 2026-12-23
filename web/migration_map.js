'use strict';

function migrationMap(el,r){
 const {first,last,rows}=r;
 const p=panel(el,'水面变化与中心线迁移','','migration-map');
 const layer=add(p.actions,'<select aria-label="迁移图层">'+options([['中心线','中心线迁移'],['左岸','左岸水边线迁移'],['右岸','右岸水边线迁移'],['none','仅水面变化']])+'</select>');
 const choice=add(p.actions,'<select aria-label="高亮测线">'+options([['','全部测线'],...rows.map(d=>[d.断面编号,d.断面编号+(d.质量标记==='完整覆盖'?'':' · 复核')])])+'</select>');
 const imagery=imageryLayer(p,draw,true);
 const period=add(imagery.bar,'<select aria-label="底图日期">'+options([[first.date,'前期 · '+first.date],[last.date,'后期 · '+last.date]],last.date)+'</select>');
 period.onchange=()=>imagery.set(period.value===first.date?first:last,r.meta.series.parameters.bbox);
 const legend=add(p,'<div class="legend"></div>'),symbols=add(p,'<div class="legend"></div>');
 const stage=add(p,'<div class="axis-stage"><canvas aria-label="前后期水面叠置与横向迁移"></canvas></div>');
 const detail=add(p,'<div class="axis-detail" role="status">正在绘图…</div>');
 const source=add(p,'<div class="source"></div>');
 const sources=[first,last].map(f=>[f.date,f.provider,f.sid].filter(Boolean).join(' · '));
 source.innerHTML=sources.map(html).join('<br>');
 const canvas=$('canvas',stage),ctx=canvas.getContext('2d'),img=new Image();
 const direction={east:'东 →',west:'西 ←',north:'北 ↑',south:'南 ↓'}[r.meta.parameters.downstream];
 const land=[['#d97734','仅前期有水'],['#009d88','仅后期有水'],['#27648b','两期有水'],['#f2f0e8','两期非水'],['#c1cbd2','缺测或范围外']];
 const visibleLand=()=>imagery.view()==='rgb'?[]:land.filter(([c])=>imagery.view()!=='overlay'||c!=='#f2f0e8');
 const early='#7d330c',late='#103955',vector='#9e174d',review='#684b90',ink='#173541';
 const [a,,x0,,,y0]=first.affine,scale=2400/Math.max(first.width,first.height);
 const w=Math.round(first.width*scale),h=Math.round(first.height*scale);
 canvas.width=Math.max(760,w);canvas.height=h+90;
 const pad=(canvas.width-w)/2;
 const point=([x,y])=>[pad+(x-x0)*scale/a,(y0-y)*scale/a];
 const axes=[first,last].map(f=>f.center.map(point));
 const items=rows.map(row=>({row,caution:row.质量标记!=='完整覆盖',line:[point([row.起点X,row.起点Y]),point([row.终点X,row.终点Y])]}));
 let ready=false,active,arrows=[],keys=[],sampled=false;
 function stroke(points,color,width,dash=[]){
   ctx.beginPath();points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));
   ctx.lineJoin='round';ctx.lineCap='round';ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dash);ctx.stroke()
 }
 function arrow(item,highlight){
   const [[x,y],[u,v]]=item.ends,angle=Math.atan2(v-y,u-x),length=Math.hypot(u-x,v-y);
   const size=Math.min(highlight?30:21,length*.7);
   const hue=item.caution?review:vector;
   ctx.save();ctx.translate(u,v);ctx.rotate(angle);
   if(length<6){
     ctx.beginPath();ctx.arc(0,0,highlight?11:7,0,Math.PI*2);ctx.strokeStyle='#fff';ctx.lineWidth=4;ctx.setLineDash([]);ctx.stroke();
     ctx.fillStyle=hue;ctx.fill()
   }else{
     const line=[[-length,0],[0,0]],head=[[-size,-size*.54],[0,0],[-size,size*.54]];
     for(const [color,width] of [['#fff',highlight?15:10],[hue,highlight?9:5]]){
       stroke(line,color,width,item.caution?[14,14]:[]);stroke(head,color,width)
     }
   }
   ctx.restore()
 }
 function measure(){
   const y=h+58;
   const m=[5000,2000,1000,500,200,100,50,20,10,5,2,1].find(n=>n<=Math.min(420,w*.3)*a/scale);
   ctx.fillStyle=ink;ctx.font='600 '+Math.min(45,canvas.width/26)+'px Microsoft YaHei';
   if(m){
     const width=m*scale/a;
     stroke([[18,y-13],[18,y],[18+width,y],[18+width,y-13]],ink,4);
     ctx.fillText(m>=1000?m/1000+' km':m+' m',36+width,y)
   }
   ctx.textAlign='right';ctx.fillText('下游向'+direction+'       网格北 ↑',canvas.width-18,y);ctx.textAlign='left'
 }
 function setup(){
   const k=layer.value,key=k==='中心线'?'中心':k;
   const overlay=k!=='none';
   choice.disabled=!overlay||!rows.length;
   for(const item of items){
     const d=item.row;
     const xy=['前期','后期'].map(t=>[d[t+key+'X'],d[t+key+'Y']]);
     item.ends=overlay&&Number.isFinite(d[k+'位移_m'])&&xy.flat().every(Number.isFinite)?xy.map(point):null
   }
   const valid=items.filter(t=>t.ends),skip=Math.max(1,Math.ceil(valid.length/60));
   sampled=skip>1;arrows=valid.filter((t,i)=>i%skip===0).sort((a,b)=>b.caution-a.caution);
   keys=overlay?[[early,first.date+' 中心线','dash'],[late,last.date+' 中心线','solid']]:[];
   if(valid.some(t=>!t.caution))keys.push([vector,layer.selectedOptions[0].textContent,'arrow']);
   if(valid.some(t=>t.caution))keys.push([review,'需复核 · 未计入主统计','review']);
   symbols.innerHTML=keys.map(([c,s,t])=>
     '<span><svg width="26" height="14" aria-hidden="true"><path d="M1 7H24" stroke="'+c+'" stroke-width="2.5" '+(t==='dash'||t==='review'?'stroke-dasharray="5 3"':'')+'/>'+
     (t==='arrow'||t==='review'?'<path d="M17 2L24 7L17 12" fill="none" stroke="'+c+'" stroke-width="2.5"/>':'')+'</svg>'+html(s)+'</span>').join('');
   draw()
 }
 function draw(){
   if(!ready)return;
   ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
   imagery.draw(ctx,img,pad,0,w,h);
   legend.innerHTML=visibleLand().map(([c,s])=>marker(c,s)).join('');
   const k=layer.value;
   active=items.find(t=>t.row.断面编号===choice.value&&k!=='none');
   if(k!=='none'){
     // 前期线用虚线，重合处保留后期实线。
     for(const i of [1,0]){
       const dash=i?[]:[18,16];
       stroke(axes[i],'#fff',11,dash);stroke(axes[i],i?late:early,6,dash)
     }
     for(const t of arrows)if(t!==active)arrow(t,false);
     if(active){
       stroke(active.line,'#fff',10,[13,11]);stroke(active.line,ink,5,[13,11]);
       if(active.ends)arrow(active,true)
     }
   }
   measure();
   if(active){
     const d=active.row,v=d[k+'位移_m'],speed=d[k+'速率_m年'];
     detail.textContent=d.断面编号+' · '+layer.selectedOptions[0].textContent+' '+(v==null?'缺测':sign(v,2)+' m')+
       (speed==null?'':' · '+sign(speed,2)+' m/年')+' · '+d.质量标记
   }else{
     detail.textContent=k==='none'?first.date+' → '+last.date+' · 共同有效区水面变化':
       !arrows.length?(rows.length?'本图层无有效迁移段，可在测线列表中查看原因。':'没有可用的固定测线。'):
       (sampled?'图中等间隔抽选有效测线。':'')+'箭头由前期指向后期，短位移以点表示。面向下游，左正右负。点选箭头查看数值。'
   }
 }
 function selectLine(id){
   if(id&&layer.value==='none'){layer.value='中心线';setup()}
   choice.value=String(id||'');draw();return p
 }
 choice.onchange=draw;layer.onchange=setup;
 canvas.onclick=e=>{
   if(layer.value==='none')return;
   const rect=canvas.getBoundingClientRect(),s=canvas.width/rect.width;
   const x=(e.clientX-rect.left)*s,y=(e.clientY-rect.top)*canvas.height/rect.height;
   let best=10*s,id='';
   for(const t of arrows){
     const [[a,b],[c,d]]=t.ends,dx=c-a,dy=d-b;
     const u=Math.max(0,Math.min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy||1)));
     const dist=Math.hypot(x-a-u*dx,y-b-u*dy);
     if(dist<best){best=dist;id=t.row.断面编号}
   }
   selectLine(id)
 };
 const download=act(p.actions,'↓ 地图 PNG',()=>{
   const out=document.createElement('canvas'),g=out.getContext('2d');
   out.width=2496;out.height=canvas.height+394;
   const title=layer.value==='none'?'两期水面变化':'水面变化与'+layer.selectedOptions[0].textContent;
   g.fillStyle='#fff';g.fillRect(0,0,out.width,out.height);
   g.fillStyle=ink;g.font='bold 47px Microsoft YaHei';g.fillText(title+(imagery.view()==='mask'?'':' · '+imagery.caption())+(r.demo?' · 模拟配流':''),48,69,1740);
   g.textAlign='right';g.font='600 37px Microsoft YaHei';g.fillText(first.date+'  →  '+last.date,2448,68);g.textAlign='left';
   g.drawImage(canvas,(out.width-canvas.width)/2,110);
   const y=canvas.height+149;
   g.font='31px Microsoft YaHei';
   visibleLand().forEach(([color,text],i)=>{
     const x=48+290*i;
     g.fillStyle=color;g.fillRect(x,y-27,31,31);g.fillStyle=ink;g.fillText(text,x+45,y)
   });
   g.fillText(first.crs+'  ·  '+first.pixel+' m',1980,y);
   keys.forEach(([color,text,kind],i)=>{
     const x=48+615*i;
     g.beginPath();g.moveTo(x,y+49);g.lineTo(x+66,y+49);
     g.setLineDash(kind==='dash'||kind==='review'?[14,9]:[]);g.strokeStyle=color;g.lineWidth=6;g.stroke();
     if(kind==='arrow'||kind==='review'){
       g.beginPath();g.setLineDash([]);g.moveTo(x+49,y+39);g.lineTo(x+66,y+49);g.lineTo(x+49,y+59);g.stroke()
     }
     g.fillText(text,x+84,y+60)
   });
   if(keys.length)g.fillText([sampled?'箭头抽样':'',active?'高亮 '+active.row.断面编号:'短位移以点表示'].filter(Boolean).join(' · '),1510,y,435);
   g.fillStyle='#4f6670';g.font='28px Microsoft YaHei';
   sources.forEach((s,i)=>g.fillText(s,48,y+135+52*i,2400));
   const link=document.createElement('a');link.download=first.date+'_'+last.date+'_'+title+'.png';link.href=out.toDataURL();link.click()
 });
 download.disabled=true;
 img.onload=()=>{ready=true;setup();period.onchange();download.disabled=false};
 img.onerror=()=>{detail.textContent='水面变化底图读取失败，请重新运行分析。'};
 img.src='data:image/png;base64,'+r.png;
 return selectLine
}
