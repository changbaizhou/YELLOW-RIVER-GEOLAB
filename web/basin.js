'use strict';

function disposeBasin(section){
 section.atlas?.remove()
}

async function showBasin(section){
 if(section.atlas){section.atlas.refresh();return}
 if(section.dataset.loading)return;
 section.dataset.loading='1';
 const panel=$('.basin-panel',section);
 try{
   const [response,catalog,layers]=await Promise.all([fetch('/basin.json'),api('basin_catalog'),api('basin_layers')]);
   if(!response.ok)throw Error('地图数据加载失败');
   const data=await response.json();
   if(!section.isConnected)return;
   section.atlas=stationMap(panel,data,catalog,layers)
 }catch(e){
   panel.textContent='流域底图读取失败。'+e.message;
   act(panel,'重试',()=>showBasin(section))
 }finally{delete section.dataset.loading}
}

function stationMap(panel,data,catalog,initial){
 const types={hydro:'水文 / 流量',level:'水位站',rsvr:'水库站',unknown:'待核实'};
 const colors={hydro:'#106596',level:'#19844f',rsvr:'#8a449f',unknown:'#657482'};
 const refs={bai:['Bai 等（2016）表 1','https://doi.org/10.1016/j.quaint.2015.04.053'],zhu:['朱薇儒等（2026）表 1','https://www.geog.com.cn/CN/10.11821/dlxb202605009'],cdr:['CDR² 站点位置','https://zenodo.org/records/20152832'],sample:['文献采样点','https://www.mdpi.com/2071-1050/17/19/8826#table1']};
 const source=['全国水雨情信息','http://xxfb.mwr.cn/'];
 const network=catalog.sites;
 const stations=data.stations.map(s=>{
   const match=network.find(t=>s.name===t.name&&t.river==='黄河'&&t.role==='hydro');
   if(!match)throw Error('站点名录缺少下游七站，请检查名录或恢复内置站表。');
   return {...match,code:s.code,km:s.km,sample:s}
 });
 const sites=stations.concat(network.filter(s=>!stations.some(t=>s.lon===t.lon&&s.lat===t.lat)));
 const study=i=>i<stations.length;
 const siteLabel=s=>[s.name,s.river,s.province].filter(Boolean).join(' · ');
 const provinces=[...new Set(sites.map(s=>s.province).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'zh'));
 const typeOptions=Object.entries(types).map(([k,v])=>'<button data-type="'+k+'" aria-pressed="false"><i style="background:'+colors[k]+'"></i>'+v+' '+network.filter(s=>s.role===k).length+'</button>').join('');
 const link=(title,url)=>'<a href="'+html(url)+'" target="_blank" rel="noreferrer">'+html(title)+' ↗</a>';
 const sectionSource='https://henu.geodata.cn/data/datadetails.html?dataguid=133345338689312&docId=535';
 const markerFor=(id,name,n)=>'<button data-focus="'+id+'" aria-pressed="false"><i></i>'+name+' '+n+'</button>';
 panel.innerHTML=`<div class="bar">
   <div class="basin-views"><button data-view="all">黄河全流域</button><button data-view="lower">花园口—利津</button></div>
   <div class="basin-locator">
    <select class="basin-prov" aria-label="按省区筛选"><option value="">全部省区</option>${provinces.map(x=>'<option>'+html(x)+'</option>').join('')}</select>
    <input type="search" class="basin-search" aria-label="搜索站名、站码或河名" placeholder="搜索站名、站码或河名" autocomplete="off">
    <select class="basin-list" aria-label="选择站点定位"></select><button class="basin-reset">重置</button>
   </div>
   </div>
   <div class="basin-filters"><button data-type="all" aria-pressed="true">全部 ${sites.length}</button>${typeOptions}
   <div class="basin-focus">${markerFor('study','研究七站',7)}${markerFor('sand','泥沙监测',sites.filter(s=>s.sediment).length)}</div></div>
   <div class="basin-lines">
    <button data-kind="measured" aria-pressed="false"><i></i>实测大断面 <span>0</span></button>
    <button data-kind="virtual" aria-pressed="false"><i></i>遥感虚拟测线 <span>0</span></button>
    <select class="basin-record" aria-label="选择项目测线来源"></select>
   <div class="basin-line-tools" hidden>
     <select class="basin-line-list" aria-label="选择测线编号"></select><button class="basin-focus-line">定位测线</button>
     <span class="basin-origin"></span><button class="basin-drop">移除导入层</button>
   </div>
    <button class="basin-open-import" aria-expanded="false">＋ 导入测线</button>
   </div>
   <details class="basin-import"><summary>导入测线</summary>
    <div class="basin-fields">
     <label>图层<select name="kind"><option value="measured">实测大断面</option><option value="virtual">遥感虚拟测线</option></select></label>
     <label>端点表或 GeoJSON<input type="file" name="a" accept=".geojson,.json,.csv,.tsv,.xlsx"></label>
     <label>表格坐标系<select name="crs"><option value="4326">WGS84 经纬度</option><option value="4490">CGCS2000 经纬度</option>${[46,47,48,49,50,51].map(z=>'<option value="326'+z+'">WGS84 / UTM '+z+'N</option>').join('')}</select></label>
     <label class="basin-evidence">资料来源<input name="evidence" maxlength="500" required placeholder="必填，注明桩号依据、测绘资料或 DOI"></label>
     <button class="primary basin-add-line">导入本项目</button>
    </div>
    <p>表格列为断面编号、起点X、起点Y、终点X、终点Y。GeoJSON 使用 WGS84 经纬度 LineString，需提供断面编号或 line_id。每层限 12 MiB、2,000 条唯一线、50,000 个顶点。断面距离与高程点列缺少两岸平面坐标，无法单独定位。</p>
    <p>实测线按自报来源登记，需另核测桩和基准。${link('大断面历史图件申请',sectionSource)}　<a href="/samples/lines.csv" download>虚拟测线表头与示意行 ↓</a></p>
   </details>
   <div class="basin-message" role="status"></div>
   <div class="basin-body">
    <div class="basin-left">
     <div class="basin-stage"><div class="basin-map" role="region" aria-label="黄河流域交互地图，可使用方向键和加减键"></div>
     <div class="basin-north" aria-hidden="true">N<span>▲</span></div>
     <div class="basin-labels"><svg aria-hidden="true"></svg></div>
     <div class="basin-key"><span class="basin-scale-note">河道概化线，仅供定位</span>${marker('#15799d','黄河干流')}${marker('#df7430','研究河段')}${marker('#488b78','流域边界')}</div>
     </div>
     <div class="basin-under"><span class="basin-count"></span><span class="basin-coords"></span></div>
     <div class="basin-route" aria-label="七站，自上游至下游"></div>
    </div>
    <div class="basin-info" aria-live="polite" hidden></div>
   </div>
   <details class="basin-source"><summary>分类依据、资料范围与地图来源</summary>
   <p>河道站是站网对河道观测点的统称。水位站以水位观测为主，水文站还测流量，部分站另测含沙量。水库站关注库水位、蓄量和出入库流量。断面是横跨河道的测量位置，一座站可对应多条测线。</p>
   <p>${catalog.local?'本机站网采用全国水雨情信息的黄河流域公开地图快照（2026 年 12 月）及文献补充点，原分类和站点来源保留在详情中。':'当前采用公开文献与 CDR² 站点子集。完整的本机站网需另放在 data/basin-stations.json。'} ${link(...source)}　${link(...refs.cdr)}　${link(...refs.bai)}　${link(...refs.zhu)}</p>
   <p>水文 / 流量收录文献明列的水文站及有流量测站元数据的位置。水位站按历史站网资料分类，水库站沿用原目录。待核实点缺少专业站类依据。研究七站和泥沙监测是交叉筛选项，泥沙监测按含沙量或输沙记录及文献识别。各项数量按站点去重，现行测验项目仍需逐站核查。</p>
   <p>站码及观测数来自 Wang 等 CDR² 测站元数据，重建流量与实测日表分开使用。站点详情的本机标记根据资料目录匹配。遥感虚拟测线用于平面分析。站点快照供本地查阅，公开使用请核对原站授权。七站另列 ${link(...refs.sample)} 和距小浪底里程。站网、采样和断面桩位分别使用，测量需核对坐标及高程基准。</p>
   <p>流域边界来自 <a href="https://www.hydrosheds.org/products/hydrobasins" target="_blank" rel="noreferrer">HydroBASINS v1c</a> 亚洲四级子流域，合并 MAIN_BAS 4040007850。水系来自 <a href="https://www.hydrosheds.org/products/hydrorivers" target="_blank" rel="noreferrer">HydroRIVERS v1.0</a>，由河口沿汇水面积较大的河段上溯，展示主要支流。河道经概化，河口及移动河段采用数据集参考线。</p>
   <p>地形由 <a href="https://registry.opendata.aws/terrain-tiles/" target="_blank" rel="noreferrer">Mapzen Terrain Tiles</a> 计算分层设色和山影，数据含 USGS、SRTM、GMTED2010、ETOPO1。城市和海岸取自 <a href="https://www.naturalearthdata.com/" target="_blank" rel="noreferrer">Natural Earth</a>。地图引擎 Leaflet 1.9.4。底图离线存放，仅作区域浏览。</p>
   </details>`;
 const stage=$('.basin-stage',panel),host=$('.basin-map',stage),labels=$('.basin-labels',stage),svg=$('svg',labels);
 const route=$('.basin-route',panel),info=$('.basin-info',panel);
 const form=$('.basin-import',panel),toggle=$('.basin-open-import',panel);
 toggle.onclick=()=>{form.open=!form.open};
 form.ontoggle=()=>{toggle.setAttribute('aria-expanded',String(form.open));toggle.textContent=form.open?'收起导入':'＋ 导入测线'};
 const map=L.map(host,{attributionControl:false,zoomSnap:.1,zoomDelta:.6,minZoom:3,maxZoom:15,
        zoomAnimation:false,fadeAnimation:false,boxZoom:false,maxBounds:[[26,88],[49,128]],maxBoundsViscosity:1});
 L.control.scale({imperial:false,maxWidth:110}).addTo(map);
 const stroke={interactive:false,lineJoin:'round',lineCap:'round',smoothFactor:.5};
 const ll=s=>[s.lat,s.lon];
 const paths=nums=>Array.from({length:nums.length/2},(_,i)=>[nums[i*2+1],nums[i*2]]);
 const lat=v=>Math.atan(Math.sinh(Math.PI*(1-2*v)))*180/Math.PI;
 const terrain=data.terrain.map(([src,a,b,c,d])=>L.imageOverlay('/'+src,[[lat(d),a*360-180],[lat(b),c*360-180]],{interactive:false,alt:'流域地形'}));
 terrain[0].addTo(map);
 const border=paths(data.basin);
 const all=L.latLngBounds(border),lower=L.latLngBounds(paths(data.study));
 L.polygon([[[2,0],[2,179],[75,179],[75,0]],border],{...stroke,stroke:false,fillColor:'#f7faf7',fillOpacity:.66}).addTo(map);
 L.polygon(border,{...stroke,weight:1.55,color:'#488b78',fill:false}).addTo(map);
 L.polyline(data.branches.map(paths),{...stroke,color:'#5c9fb4',weight:1.05,opacity:.81}).addTo(map);
 L.polyline(paths(data.river),{...stroke,color:'#f2f8f5',weight:4.9}).addTo(map);
 L.polyline(paths(data.river),{...stroke,color:'#15799d',weight:2.65}).addTo(map);
 L.polyline(paths(data.study),{...stroke,color:'#df7430',weight:3.4}).addTo(map);
 let selected=-1,view='all',frame=0;
 const typeButtons=$$('.basin-filters button[data-type]',panel),focusButtons=$$('[data-focus]',panel);
 const province=$('.basin-prov',panel),search=$('.basin-search',panel),list=$('.basin-list',panel);
 const layer=L.layerGroup().addTo(map);
 const labelNames=['黄河沿','吉迈','玛曲','唐乃亥','刘家峡水库','兰州','石嘴山','头道拐','吴堡','龙门','潼关','小浪底','三门峡','花园口','利津','龙羊峡','咸阳','青铜峡','河津','高村'];
 const priority=sites.map((_,i)=>i).sort((a,b)=>(labelNames.indexOf(sites[a].name)+1||999)-(labelNames.indexOf(sites[b].name)+1||999));
 let matches=[],role='all';
 const shown=new Set();
 const on=k=>$('[data-focus='+k+']',panel).getAttribute('aria-pressed')==='true';
 const annotated=sites.map((s,i)=>add(labels,'<button class="basin-name" hidden data-index="'+i+'">'+html(s.name)+'</button>'));
 const dots=sites.map((s,i)=>{
   annotated[i].onclick=()=>pick(i);
   const dot=L.circleMarker(ll(s),{className:'basin-dot',color:'white',weight:1.2,fillColor:colors[s.role],fillOpacity:.95,bubblingMouseEvents:false});
   dot.bindTooltip(html(siteLabel(s)+' · '+types[s.role]+(s.sediment?' · 有泥沙资料依据':'')),{direction:'top',offset:[0,-6],className:'basin-hint'});
   dot.on('click',()=>pick(i));return dot
 });
 function filter(focus){
   const q=search.value.trim().toLowerCase(),sand=on('sand'),seven=on('study');
   typeButtons.forEach(b=>b.setAttribute('aria-pressed',String(role===b.dataset.type)));
   shown.clear();
   matches=priority.filter(i=>{
     const s=sites[i];
     return (role==='all'||role===s.role)&&(!sand||s.sediment)&&(!seven||study(i))&&
       (!province.value||province.value===s.province)&&(!q||[s.name,s.river,s.code||'',s.gauge].some(t=>t.toLowerCase().includes(q)))
   });
   layer.clearLayers();
   for(const i of matches){shown.add(i);layer.addLayer(dots[i])}
   list.innerHTML='<option value="">'+(matches.length?'定位站点 · '+matches.length+' 处':'没有匹配站点')+'</option>'+
     [...matches].sort((a,b)=>sites[a].name.localeCompare(sites[b].name,'zh')).map(i=>'<option value="'+i+'">'+html(siteLabel(sites[i]))+'</option>').join('');
   $('.basin-count',panel).textContent=matches.length?'筛选 '+matches.length+' / '+sites.length+' 处 · 点击站点查看资料'+(catalog.local?'':' · 文献站网'):'没有匹配站点，请调整条件或重置';
   pick(-1);
   if(focus&&matches.length){
     if(matches.length===1){pick(matches[0]);return}
     view='';syncViews();
     map.fitBounds(matches.map(i=>ll(sites[i])),{padding:[42,45],maxZoom:9,animate:false})
   }
 }
 function reset(){
   province.value=search.value='';role='all';
   focusButtons.forEach(b=>b.setAttribute('aria-pressed','false'));filter(false)
 }
 typeButtons.forEach(b=>b.onclick=()=>{
   role=b.dataset.type;
   if(role==='all')focusButtons.forEach(t=>t.setAttribute('aria-pressed','false'));
   filter(true)
 });
 focusButtons.forEach(b=>b.onclick=()=>{
   b.setAttribute('aria-pressed',String(b.getAttribute('aria-pressed')!=='true'));filter(true)
 });
 search.oninput=e=>{if(!e.isComposing)filter(true)};
 search.oncompositionend=()=>filter(true);
 search.onkeydown=e=>{if(!e.isComposing&&e.key==='Enter'&&matches.length)pick(matches.find(i=>sites[i].name===search.value.trim())??matches[0])};
 province.onchange=()=>filter(true);
 list.onchange=()=>{if(list.value!=='')pick(Number(list.value))};
 $('.basin-reset',panel).onclick=()=>{reset();fit('all')};
 function showInfo(){
   const s=sites[selected];
   info.hidden=!s;
   if(!s){info.replaceChildren();return}
   const src=s.ref?refs[s.ref]:source;
   const local=s.files.filter(f=>f.local).length;
   const chips=[types[s.role],study(selected)?'研究七站':'',s.sediment?'泥沙监测':''].filter(Boolean);
   const files=s.files.map((f,j)=>`<div class="basin-file">
     <div><b>${html(f.label)}</b><span class="${f.local?'here':'online'}">${f.csv?'本机表格':f.local?'本机原件':'来源线索'}</span></div>
     <p>${html(f.period)}</p><p>${html(f.note)}</p>
     <div>${link('来源',f.url)}${f.csv?'<button data-csv="'+j+'">本站 CSV ↓</button>':''}</div>
   </div>`).join('');
   const own=study(selected)?`<div class="basin-near">上游 · ${stations[selected-1]?.name||'研究区起点'}　下游 · ${stations[selected+1]?.name||'研究区终点'}</div>
     <div>${link(...refs.sample)}　${s.sample.lon.toFixed(4)}° E　${s.sample.lat.toFixed(4)}° N</div>
     <div>采样点距小浪底 ${s.km} km</div>`:'';
   const original=s.ref?'文献点':s.type==='rsvr'?'水库站':'河道站';
   info.innerHTML=`<div class="basin-info-head"><div><h2>${html(s.name)} <small>${html(s.code||'')}</small></h2>
    <p>${html(s.province)} · ${html(s.river)}${s.gauge?' · '+html(s.gauge):''}</p></div><button aria-label="关闭站点详情">×</button></div>
    <div class="basin-tags">${chips.map((c,j)=>'<span style="--role:'+([colors[s.role],j===1&&study(selected)?'#b33739':'#ac5a09','#ac5a09'][j])+'">'+html(c)+'</span>').join('')}</div>
    <div class="basin-loc"><b>${s.lon}° E　${s.lat}° N</b><div>${original} · ${link(...src)}</div>${own}</div>
    <p class="basin-proof">${html(s.note)} ${link(s.source,s.url)}</p>
    <p class="basin-available">观测资料 <span>本机 ${local} 项</span></p>
    ${files||'<p class="basin-empty">本机目录未匹配到本站数据。测站类别与观测依据可从上方来源核查。</p>'}
    ${study(selected)?'<div class="basin-caution"><b>断面桩位与高程基准</b><p>现有断面资料缺少已核实的两岸桩位。点列高程基准待核，测线需单独导入。</p>'+link('申请历史断面图件',sectionSource)+'</div>':''}
   `;
   info.scrollTop=0;
   $('.basin-info-head button',info).onclick=()=>pick(-1);
   $$('[data-csv]',info).forEach(btn=>btn.onclick=async()=>{
     const f=s.files[Number(btn.dataset.csv)];
     btn.disabled=true;
     try{
       const data=await api('basin_csv',{key:f.id,station:s.name});
       binary(s.name+'_'+f.label.replaceAll('、','与')+'.csv',data.csv)
     }catch(e){toast(e.message)}
     finally{btn.disabled=false}
   })
 }
 function pick(i){
   if(i>=0&&!shown.has(i))reset();
   selected=i;list.value=i<0?'':String(i);
   keys.forEach((btn,j)=>{btn.setAttribute('aria-pressed',String(i===j));pins[j].setAttribute('aria-pressed',String(i===j))});
   showInfo();map.invalidateSize({animate:false});schedule();
   if(i<0)return;
   view='';syncViews();
   map.setView(ll(sites[i]),Math.max(map.getZoom(),8.8),{animate:false});
   dots[i].bringToFront().closeTooltip();
   if(host.clientWidth<620&&window.innerWidth<1080)info.scrollIntoView({block:'nearest'})
 }
 const keys=stations.map((s,i)=>act(route,'<small>0'+(i+1)+'</small>'+s.name,()=>pick(i)));
 const pins=stations.map((s,i)=>{
   const b=add(labels,'<button class="basin-pin" aria-label="定位'+s.name+'站"><span>'+(i+1)+'</span><strong>'+s.name+'</strong></button>');
   b.onclick=()=>pick(i);return b
 });
 const towns=data.cities.map(([name,x,y])=>({node:add(labels,'<span class="basin-town">'+html(name)+'</span>'),point:[y,x]}));
 const views=$$('button[data-view]',panel);
 function syncViews(){views.forEach(b=>b.setAttribute('aria-pressed',String(view===b.dataset.view)))}
 function fit(k){
   const w=host.clientWidth,compact=w<600;
   map.invalidateSize({animate:false});
   map.fitBounds(k==='all'?all:lower,{padding:[compact?24:48,compact?36:45],animate:false});view=k;syncViews()
 }
 views.forEach(b=>b.onclick=()=>{reset();fit(b.dataset.view)});
 map.on('dragstart zoomstart',()=>{view='';syncViews()});
 function draw(){
   frame=0;
   const {x:w,y:h}=map.getSize(),zoom=map.getZoom();
   $('.basin-key',stage).classList.toggle('detailed',zoom>=10);
   const dense=w<610&&zoom<7.8;
   labels.classList.toggle('dense',dense);
   const used=[[0,0,50,91],[w-45,0,w,70],[0,h-35,135,h],[w-255,h-31,w,h]];
   const free=([l,t,r,b])=>l>2&&t>2&&r<w-2&&b<h-3&&!used.some(([x,y,u,v])=>l<u&&t<v&&r>x&&b>y);
   const close=zoom>=7.4||view==='lower'||!network.length;
   const overview=!close&&matches.length>22;
   const coords=sites.map(s=>map.latLngToContainerPoint(ll(s)));
   const paths=[],sand=on('sand');
   const visible=({x,y})=>x>=0&&x<w&&y>=0&&y<h;
   for(const i of matches){
     const {x,y}=coords[i],dot=dots[i];
     const active=i===selected,big=i<7&&(close||active);
     if(!visible(coords[i]))continue;
     const radius=active?7:big?5.5:zoom>8?5:zoom>6?4:w<600?2.4:3.5;
     if(dot.getRadius()!==radius)dot.setRadius(radius);
     const color=i<7?'#c43f3f':sand?'#d87511':colors[sites[i].role];
     const rim=active?'#192f37':sand&&i<7?'#f29a19':'white';
     if(dot.options.fillColor!==color||dot.options.color!==rim)dot.setStyle({fillColor:color,color:rim,weight:active||sand&&i<7?2.4:1.2});
     used.push([x-radius,y-radius,x+radius,y+radius])
   }
   coords.slice(0,7).forEach(({x,y},i)=>{
     const node=pins[i];node.hidden=!shown.has(i)||!visible(coords[i])||(!close&&i!==selected);
     if(node.hidden)return;
     const bw=node.offsetWidth,bh=node.offsetHeight;
     const side=i%2?1:-1;
     let left,top;
     for(let r=0;r<6&&left==null;r++){
       for(const dx of [0,-.6,.6,-1.2,1.2]){
         const u=Math.min(w-bw-5,Math.max(5,Math.round(x-bw/2+dx*bw)));
         const direction=r%2?-side:side;
         const v=Math.round(y+direction*(14+Math.floor(r/2)*(bh+6))-(direction<0?bh:0));
         const box=[u-2,v-2,u+bw+2,v+bh+2];
         if(free(box)){left=u;top=v;used.push(box);break}
       }
     }
     if(left==null){node.hidden=true;return}
     node.style.transform='translate('+left+'px,'+top+'px)';
     const color=selected===i?'#922028':'#bf3739';
     paths.push('<path stroke="'+color+'" stroke-width="1.2" fill="none" d="M'+x+','+y+' L'+(left+bw/2)+','+(top+bh/2)+'"/>');
     used.push([x-5,y-5,x+5,y+5])
   });
   const ranked=selected<0?matches:[selected,...matches.filter(i=>i!==selected)];
   for(const node of annotated)node.hidden=true;
   const candidates=ranked.filter(i=>visible(coords[i])&&(i>=7||pins[i].hidden)&&
     (i===selected||!overview||labelNames.includes(sites[i].name)));
   for(const i of candidates){
     annotated[i].hidden=false;
     annotated[i].classList.toggle('chosen',i===selected)
   }
   const sizes=candidates.map(i=>[i,annotated[i].offsetWidth,annotated[i].offsetHeight]);
   for(const [i,bw,bh] of sizes){
     const {x,y}=coords[i],node=annotated[i];
     let accepted=false;
     const positions=[[x-bw/2,y-bh-8],[x-bw/2,y+8],[x+8,y-bh/2],[x-bw-8,y-bh/2]];
     if(overview)for(const dx of [-12,12,-35,35,-53,53]){
       positions.push([x+dx-bw/2,y-bh-22],[x+dx-bw/2,y+22])
     }
     for(const [l,t] of positions){
       const box=[l-1,t-1,l+bw+1,t+bh+1];
       if(free(box)){
         if(Math.abs(t+bh/2-y)>29)paths.push('<path d="M'+x+','+y+' L'+(l+bw/2)+','+(t+bh/2)+'" stroke="#3d656d"/>');
         used.push(box);node.style.transform='translate('+Math.round(l)+'px,'+Math.round(t)+'px)';accepted=true;break
       }
     }
     node.hidden=!accepted
   }

   svg.innerHTML=paths.join('');
   for(const {node,point} of towns){
     const {x,y}=map.latLngToContainerPoint(point),box=[x-6,y-12,x+52,y+12];
     node.hidden=!free(box);
     if(!node.hidden){used.push(box);node.style.transform='translate('+(x-2)+'px,'+(y-10)+'px)'}
   }
 }
 function schedule(){if(!frame)frame=requestAnimationFrame(draw)}
 function refresh(){
   if(!host.clientWidth)return;
   const old=view;
   map.invalidateSize({animate:false});
   if(old)fit(old);
   schedule()
 }
 map.on('move zoom resize',schedule);
 map.on('zoomend moveend',()=>{
   if(map.getZoom()>7.8&&lower.pad(.4).contains(map.getCenter()))terrain[1].addTo(map);
   else terrain[1].remove()
 });
 map.on('mousemove',e=>$('.basin-coords',panel).textContent=e.latlng.lng.toFixed(4)+'° E　'+e.latlng.lat.toFixed(4)+'° N');
 map.on('mouseout',()=>$('.basin-coords',panel).textContent='');
 const ro=new ResizeObserver(refresh);ro.observe(host);
 if(host.clientWidth)fit('all');
 else map.setView(all.getCenter(),5);
 reset();
 const syncRecords=basinLines(panel,map,initial);
 return {refresh(){refresh();syncRecords()},remove(){ro.disconnect();cancelAnimationFrame(frame);map.remove()}}
}

function basinLines(panel,map,initial){
 const toolbar=$('.basin-lines',panel),form=$('.basin-import',panel),notice=$('.basin-message',panel);
 const group={measured:L.layerGroup(),virtual:L.layerGroup()},layers={};
 const bindings=$$('.basin-lines [data-kind]',panel);
 const records=$('.basin-record',toolbar),tools=$('.basin-line-tools',panel);
 const origin=$('.basin-origin',tools),names=$('.basin-line-list',tools);
 const field=k=>$('[name='+k+']',form);
 let saved=initial,revision=0,current=null;
 const title=k=>k==='measured'?'实测大断面':'遥感虚拟测线';
 const label=(k,id)=>title(k)+' · '+id;
 function message(s){notice.textContent=s}
 function openLine(k,line){
   const item=layers[k].data;
   current=line;
   const del=!!item.sha256;
   tools.hidden=false;
   names.innerHTML='<option value="">'+title(k)+' · '+item.lines.length+' 条</option>'+
     item.lines.map((l,i)=>'<option value="'+i+'">'+html(l.id)+'</option>').join('');
   if(line)names.value=String(item.lines.indexOf(line));
   origin.hidden=!del;
   origin.textContent=del?'本机导入 · '+item.source+(k==='measured'?' · 桩位待核':' · 仅用于平面分析'):'';
   records.title=records.selectedOptions[0]?.textContent||'';
   $('.basin-drop',tools).hidden=!del;
   tools.dataset.kind=k;
   names.onchange=()=>{if(names.value!=='')focus(k,item.lines[Number(names.value)]);else focus(k)}
 }
 function focus(k,line){
   const layer=layers[k];
   if(!layer){
     message(k==='measured'?'暂无可定位的实测断面线。请导入带坐标的测线及来源，已有点列可在对应站点下载。':'请先选择项目记录，或导入遥感测线文件。');
     form.open=true;field('kind').value=k;field('kind').onchange();return
   }
   message('');group[k].addTo(map);openLine(k,line);sync();
   const bounds=L.latLngBounds((line?[line]:layer.data.lines).flatMap(l=>l.coords.map(([x,y])=>[y,x])));
   map.fitBounds(bounds,{padding:[38,38],maxZoom:14,animate:false});
   if(line)layer.paths.get(line.id).openTooltip()
 }
 function sync(){
   for(const b of bindings){
     const k=b.dataset.kind,n=layers[k]?.data.lines.length||0;
     $('span',b).textContent=n;
     b.setAttribute('aria-pressed',String(n>0&&map.hasLayer(group[k])));
     b.title=n?'点击显示或隐藏图层':'点击查看导入方式'
   }
   const enabled=bindings.filter(b=>b.getAttribute('aria-pressed')==='true');
   if(!enabled.length){tools.hidden=true;current=null}
   else if(!enabled.some(b=>b.dataset.kind===tools.dataset.kind))openLine(enabled[0].dataset.kind)
 }
 function put(k,item,locate=false){
   const g=group[k];g.remove();g.clearLayers();
   delete layers[k];
   if(tools.dataset.kind===k)tools.dataset.kind='';
   if(item?.lines?.length){
     const paths=new Map();
     layers[k]={data:item,paths};
     for(const line of item.lines){
       const path=L.polyline(line.coords.map(([x,y])=>[y,x]),{
         color:k==='virtual'?'#8b3ca2':'#303444',dashArray:k==='virtual'?'6 4':null,weight:3,
         className:'basin-path-'+k,bubblingMouseEvents:false,smoothFactor:0
       }).bindTooltip(html(label(k,line.id)),{sticky:true}).on('click',()=>{openLine(k,line);path.openTooltip()});
       g.addLayer(path);paths.set(line.id,path)
     }
     if(locate)focus(k);
     else g.addTo(map)
   }
   sync()
 }
 bindings.forEach(b=>b.onclick=()=>{
   const k=b.dataset.kind;
   if(!map.hasLayer(group[k]))focus(k);
   else{group[k].remove();sync()}
 });
 $('.basin-focus-line',tools).onclick=()=>focus(tools.dataset.kind,current);
 function refresh(){
   const history=cat.history.filter(t=>['series','migration'].includes(t.kind));
   const prev=records.value;
   records.innerHTML='<option value="">'+(saved.virtual?'已导入的虚拟测线':'选择已有测线记录')+'</option>'+
     history.map(t=>'<option value="'+t.id+'">'+html(t.title)+'</option>').join('');
   if(history.some(t=>String(t.id)===prev))records.value=prev;
   records.hidden=!history.length;
   if(prev&&!records.value)loadRecord(false)
 }
 async function loadRecord(locate){
   const id=records.value,seq=++revision;
   message('');
   if(!id){put('virtual',saved.virtual,locate);return}
   try{
     const data=await api('basin_record',{id});
     if(seq===revision&&panel.isConnected)put('virtual',data,locate)
   }catch(e){
     if(seq!==revision||!panel.isConnected)return;
     records.value='';put('virtual',saved.virtual);message(e.message)
   }
 }
 records.onchange=()=>loadRecord(true);
 field('kind').onchange=()=>{
   const k=field('kind').value;
   field('evidence').required=k==='measured';
   field('evidence').placeholder=k==='measured'?'必填，注明桩号依据、测绘资料或 DOI':'选填，默认记录文件名'
 };
 field('a').onchange=()=>{field('crs').disabled=/\.(geojson|json)$/i.test(field('a').files[0]?.name||'')};
 const submit=$('.basin-add-line',form),drop=$('.basin-drop',tools);
 async function update(remove){
   const k=remove?tools.dataset.kind:field('kind').value,file=field('a').files[0];
   const evidence=field('evidence').value.trim(),pid=cat.pid;
   if(!remove&&!file){message('请先选择测线文件。');return}
   if(!remove&&k==='measured'&&!evidence){message('请填写实测测线来源。');field('evidence').focus();return}
   if(saved[k]&&!await ask(remove?'移除已导入图层':'替换已导入图层','本项目的'+title(k)+'将被'+(remove?'移除':'替换')+'。原始文件及分析记录保留。'))return;
   if(cat.pid!==pid||!panel.isConnected)return;
   submit.disabled=drop.disabled=records.disabled=true;
   try{
     saved=await api(remove?'basin_clear':'basin_upload',{kind:k,evidence,crs:field('crs').value},remove?{}:{a:file});
     if(!panel.isConnected)return;
     if(k==='virtual'){revision++;records.value='';refresh()}
     put(k,saved[k],!remove);
     if(!remove){form.open=false;field('a').value='';field('evidence').value='';field('crs').disabled=false}
     message(remove?'已从本项目移除导入图层。':title(k)+'已保存到本项目。')
   }catch(e){message(e.message)}
   finally{submit.disabled=drop.disabled=records.disabled=false}
 }
 submit.onclick=()=>update(false);drop.onclick=()=>update(true);
 refresh();
 put('measured',saved.measured);put('virtual',saved.virtual);
 if(!saved.virtual&&records.options.length>1){records.selectedIndex=1;loadRecord(false)}
 return refresh
}
