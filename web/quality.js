'use strict';

// 仅在查看时按同一产品与网格请求 RGB。切换年份立即丢弃前一景的显示状态。
function imageryLayer(p,redraw,change=false){
 const bar=add(p,'<div class="imagery-tools"></div>');
 const mode=add(bar,'<select aria-label="地图显示">'+options([['overlay','底图叠加'],['split','卷帘对照'],['rgb','真彩底图'],['mask',change?'水面变化':'水体掩膜']])+'</select>');
 const slider=add(bar,'<label><span></span><input type="range" min="0" max="100"><output></output></label>');
 const range=$('input',slider);
 const status=add(p,'<div class="imagery-status" role="status"></div>');
 const retry=act(bar,'重新加载底图',load);
 let frame,bbox,photo,paint,seq=0,loading=false,opacity=65,cut=50;
 const view=()=>photo?mode.value:'mask';
 function controls(){
   retry.hidden=!frame||loading||!!photo||mode.value==='mask';
   slider.hidden=!['overlay','split'].includes(view());
   $('span',slider).textContent=mode.value==='split'?'左侧原景':'图层透明度';
   range.value=mode.value==='split'?cut:100-opacity;
   $('output',slider).textContent=range.value+'%';
   if(mode.value==='mask')status.textContent='仅显示分类结果';
   else if(loading)status.textContent='正在读取 '+frame.date+' 同景真彩影像，当前显示分类结果…';
   else if(photo)status.textContent=frame.date+' · '+photo.provider+' · 同景 RGB'+(view()==='split'?'　左侧为原景，右侧为分类结果':'');
   redraw()
 }
 async function load(){
   if(!frame||loading||photo||mode.value==='mask')return controls();
   const id=++seq,{sid,crs,width,height,affine}=frame;
   loading=true;controls();
   try{
     const data=await api('basemap',{sid,crs,width,height,affine,bbox});
     if(id!==seq||!p.isConnected)return;
     const img=new Image();img.src='data:image/png;base64,'+data.png;await img.decode();
     if(id!==seq||!p.isConnected)return;
     if(data.sid!==sid||data.crs!==crs||img.naturalWidth!==width||img.naturalHeight!==height||
        JSON.stringify(data.affine)!==JSON.stringify(affine))throw Error('底图网格与掩膜不一致。');
     photo={img,provider:data.provider}
   }catch(e){
     if(id===seq&&p.isConnected)status.textContent='底图暂不可用，已保留分类结果。'+e.message
   }finally{
     if(id===seq&&p.isConnected){loading=false;controls()}
   }
 }
 mode.onchange=load;
 range.oninput=()=>{if(mode.value==='split')cut=+range.value;else opacity=100-Number(range.value);controls()};
 function set(f,extent){
   seq++;frame=f;bbox=extent;loading=false;photo=paint=null;load()
 }
 function draw(ctx,mask,x,y,w,h){
   const kind=view();
   ctx.save();ctx.imageSmoothingEnabled=false;
   if(kind==='mask')ctx.drawImage(mask,x,y,w,h);
   else{
     ctx.fillStyle='#bcc6d0';ctx.fillRect(x,y,w,h);
     ctx.drawImage(photo.img,x,y,w,h);
     if(kind==='split'){
       const left=x+w*cut/100;
       ctx.beginPath();ctx.rect(left,y,x+w-left,h);ctx.clip();ctx.drawImage(mask,x,y,w,h);
       ctx.fillStyle='#fff';ctx.fillRect(left,y,4,h)
     }else if(kind==='overlay'){
       if(!paint){
         paint=document.createElement('canvas');paint.width=frame.width;paint.height=frame.height;
         const g=paint.getContext('2d');g.drawImage(mask,0,0);
         const raster=g.getImageData(0,0,paint.width,paint.height),a=raster.data;
         for(let i=0;i<a.length;i+=4){
           if(a[i]===(change?242:231))a[i+3]=0; // 非水区透出原始影像
           else if(!change&&a[i]===8){a[i]=0;a[i+1]=188;a[i+2]=245}
         }
         g.putImageData(raster,0,0)
       }
       ctx.globalAlpha=opacity/100;ctx.drawImage(paint,x,y,w,h)
     }
   }
   ctx.restore()
 }
 function caption(){
   return view()==='mask'?(change?'水面变化':'水体掩膜'):mode.selectedOptions[0].textContent+' · '+frame.date+' RGB'
 }
 function legend(){
   if(view()==='rgb')return '';
   return marker(view()==='overlay'?'#00bcf5':'#086391','水体')+marker('#bcc6d0','缺测或范围外')
 }
 return {set,draw,view,legend,caption,bar}
}

function waterMap(p,r){
 const date=waterDate(r.sid),f={...r,date,affine:r.transform};
 const imagery=imageryLayer(p,draw);
 const legend=add(p,'<div class="legend"></div>');
 const stage=add(p,'<div class="axis-stage"><canvas aria-label="同景真彩底图与水体掩膜"></canvas></div>');
 const canvas=$('canvas',stage),ctx=canvas.getContext('2d'),mask=new Image();
 const scale=2000/Math.max(r.width,r.height);
 canvas.width=Math.round(r.width*scale);canvas.height=Math.round(r.height*scale);
 const detail=add(p,'<div class="axis-detail"></div>');
 const hint=r.crs+' · '+r.width+' × '+r.height+' px · 移动指针查看像元中心坐标';
 detail.textContent=hint;
 canvas.onpointerleave=()=>detail.textContent=hint;
 canvas.onpointerdown=canvas.onpointermove=e=>{
   const b=canvas.getBoundingClientRect(),[a,,x,,,y]=f.affine;
   const col=Math.min(r.width-1,Math.max(0,Math.floor((e.clientX-b.left)/b.width*r.width)));
   const row=Math.min(r.height-1,Math.max(0,Math.floor((e.clientY-b.top)/b.height*r.height)));
   detail.textContent=r.crs+' · X '+(x+(col+.5)*a)+' m · Y '+(y-(row+.5)*a)+' m · 第 '+(row+1)+' 行，第 '+(col+1)+' 列'
 };
 function draw(){
   imagery.draw(ctx,mask,0,0,canvas.width,canvas.height);
   const land=['mask','split'].includes(imagery.view())?marker('#e7e1cd','非水体'):'';
   legend.innerHTML=imagery.legend()+land;
   const d=[5000,2000,1000,500,200,100,50,20,10].find(n=>n<=r.width*r.pixel/5);
   if(d&&canvas.height>=130&&canvas.width>=380){
     const len=d/r.pixel*scale,h=canvas.height;
     ctx.fillStyle='#ffffffe0';ctx.fillRect(18,h-96,Math.max(len+32,140),78);ctx.fillRect(canvas.width-98,18,80,51);
     ctx.fillStyle='#173541';ctx.font='bold 29px Arial';ctx.fillText('N ↑',canvas.width-82,54);
     ctx.fillText(d>=1000?d/1000+' km':d+' m',34,h-54);ctx.fillRect(34,h-41,len,5)
   }
 }
 const save=act(p.actions,'↓ 地图 PNG',()=>{
   const out=document.createElement('canvas'),g=out.getContext('2d');
   out.width=Math.max(canvas.width,1120);out.height=canvas.height+158;
   g.fillStyle='white';g.fillRect(0,0,out.width,out.height);g.fillStyle='#173541';g.font='bold 32px Microsoft YaHei';
   g.fillText([imagery.view()==='mask'?date:'',imagery.caption(),'MNDWI > '+r.threshold,$$('span',legend).map(x=>x.textContent).join(' / ')].filter(Boolean).join('   '),30,52,out.width-60);
   g.drawImage(canvas,(out.width-canvas.width)/2,80);
   g.font='23px Microsoft YaHei';g.fillText(r.sid+' · '+r.crs+' · '+r.pixel+' m',30,out.height-29,out.width-60);
   out.toBlob(blob=>saveFile(date+'_'+imagery.caption()+'.png',blob,'image/png'))
 });
 save.disabled=true;
 mask.onload=()=>{save.disabled=false;imagery.set(f,r.bbox)};
 mask.src='data:image/png;base64,'+r.png
}

function validationForm(el,result,target,key,props,title,help,download){
 const position=key==='positionValidation',label=position?'计算岸线误差':'计算分类精度';
 const p=panel(el,title,tag('待独立判读','grey'),'quality-panel');
 act(p.actions,position?'↓ 岸线判读 CSV':'↓ 盲判样点 CSV',download);
 add(p,note(help));
 const entry=add(p,controls(file('ref','判读表 · CSV / XLSX / TSV'),field('evidence','参考资料与日期',target[key]?.evidence||'','text','grow')));
 const output=add(p,'<div class="quality-result"></div>');
 function display(){
   const v=target[key];if(!v)return;
   output.replaceChildren();
   const badge=$('.tag',p);badge.classList.remove('grey');
   badge.textContent=position?'已核对岸位':'已验证 '+v.rows.length+' 期';
   add(output,note('参考资料　'+html(v.evidence)+' · '+html(v.file?.name)));
   if(position){
     add(output,note('误差为提取值减参考值。单期岸位沿测线起点至终点为正，迁移量面向下游左正右负。Bias 为平均偏差，MAE 为平均绝对误差，RMSE 为均方根误差。汇总包含判读表中已填写的待复核线。'));
     table(output,v.summary,'岸位、河宽与迁移误差');
     table(output,v.details,'逐线误差明细')
   }else{
     add(output,note('按各层有效像元占比加权。精确率反映识别出的水体中有多少正确，召回率反映参考水体中有多少被识别。IoU 为交并比，F1 为精确率与召回率的调和平均。'));
     for(const row of v.rows){
       const group=add(output,'<div class="quality-summary"></div>');
       add(group,'<strong>'+html(row.日期)+' · '+fmt(row.样点数)+' 个样点</strong>');
       const grid=add(group,'<div class="quality-grid"></div>');
       for(const name of ['水体精确率','水体召回率','水体IoU','水体F1','总体精度']){
         const v=row[name+'_pct'],lo=row[name+'_下限95_pct'],hi=row[name+'_上限95_pct'];
         const ci=lo==null?'区间缺失':'95% 区间 '+fmt(lo,1)+'–'+fmt(hi,1)+'%';
         add(grid,'<div>'+name+'<strong>'+(v==null?'—':fmt(v,2)+'%')+'</strong><small>'+ci+'</small></div>')
       }
       add(group,note(html(row.区间说明||'旧记录仅保留点估计，重新导入判读表可计算区间。')))
     }
     const matrix=table(output,v.rows,'加权混淆矩阵 · 占有效区比例（%）',['日期','真水体_TP_pct','误判水体_FP_pct','漏判水体_FN_pct','真非水_TN_pct']);
     $('button',matrix.actions).textContent='↓ 全部精度指标 CSV'
   }
 }
 act(entry,label,async()=>{
   const ref=$('[name=ref]',entry).files[0],evidence=$('[name=evidence]',entry).value.trim();
   if(!ref||!evidence)throw Error('请选择判读表，填写参考资料与日期。');
   const {validation}=await api(position?'position_score':'migration_score',{...props,evidence},{ref});
   if(!p.isConnected)return;
   target[key]=validation;
   if(target===result)result.meta[key]=position?{evidence,file:validation.file,summary:validation.summary}:validation;
   else (result.meta.validation??={})[target.date]=validation;
   display();
   const pre=$('details.summary pre',p.closest('.results'));
   if(pre)pre.textContent=JSON.stringify(result.meta,null,2);
   toast('已完成验证。点“保存到项目”保留本次结果。')
 },true);
 display()
}

function classificationPanel(el,r,f){
 const {sid,crs,tif}=f,date=f.date||(sid&&waterDate(sid));
 const masks=r.masks||[{year:Number(date.slice(0,4)),date,sid,crs,tif}];
 const key=masks.map(x=>x.date).join('_');
 const help='每期在水体内部、边界带和非水内部各随机抽取至多 50 个有效像元。请用同期独立高分影像或实测资料，按完整像元判读。参考类别填 1（水体）或 0（非水），每期需填全。'+(masks.length===2?'可整期留空其中一期。':'')+'同景底图仅供目视复核。';
 validationForm(el,r,f,'validation',{masks},'水体分类精度验证'+(date?' · '+date:''),help,async()=>{
   const points=r.samples||(await api('water_samples',{masks})).samples;
   csvFile('水体盲判_'+key,points)
 })
}

function positionPanel(el,r,key){
 const props={rows:r.rows,first:r.first,last:r.last};
 const help='按测线编号和日期，在独立参考影像或实测资料上量取从起点到左右岸的距离（米），面向下游区分左右。可留空整行，已判读的测线须填齐两岸。同线两期都有参考距离时，同时核算迁移误差。';
 validationForm(el,r,r,'positionValidation',props,'岸线位置与迁移精度验证',help,async()=>{
   const {samples}=await api('position_template',props);
   if(!samples.length)throw Error('所选时期没有可核对的岸线交点。');
   csvFile('岸线判读_'+key,samples)
 })
}
