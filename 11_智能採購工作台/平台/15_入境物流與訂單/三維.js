// Orthographic projection. Only server-provided solids are drawn.
window.drawCargo=(parent,plan,mode)=>{
 const codes=[...new Set(plan.bins.flatMap(b=>b.items.map(a=>a.sku)))]
 const hidden=new Set(),hue=k=>(207+codes.indexOf(k)*139)%360
 let bin=0,angle=-.55,tilt=.42,scale=1,layer=0,selected=-1,paths=[],drag
 parent.innerHTML=`<div class="row"><strong>${plan.name} · ${T('三維試算|三维试算|3D simulation')}</strong>
 <div class="tools"><select id="bin">${plan.bins.map((b,i)=>opt(i,'#'+(i+1)+' · '+num(b.kg,1)+' kg',0)).join('')}</select><select id="layers"></select></div></div>
 <div class="tools spaced"><button id="reset3">3D</button><button id="top3">${T('俯視|俯视|Top')}</button><button id="side3">${T('側視|侧视|Side')}</button><button id="zin">＋</button><button id="zout">−</button>
 <label><input id="glass" type="checkbox" checked> ${T('透明貨櫃|透明货柜|Transparent shell')}</label></div>
 <div class="tools">${codes.map(k=>`<label style="color:hsl(${hue(k)} 75% 32%)"><input class="visibleSku" value="${esc(k)}" type="checkbox" checked> ${esc(k)}</label>`).join('')}</div>
 <canvas id="scene" aria-label="3D cargo"></canvas><div id="cargoInfo"></div><p id="pick"></p>`
 const canvas=$('scene'),ctx=canvas.getContext('2d')
 function refresh(){
 const b=plan.bins[bin]
 $('layers').innerHTML=opt(0,T('全部層|全部层|All layers'),0)+Array.from({length:Math.max(...b.items.map(a=>a.layer))},(_,i)=>opt(i+1,'L'+(i+1),0)).join('')
 layer=0;selected=-1;render()
 }
 function render(){
 const w=canvas.clientWidth,h=canvas.clientHeight
 if(!w)return
 const ratio=Math.min(2,window.devicePixelRatio||1)
 canvas.width=w*ratio;canvas.height=h*ratio;ctx.setTransform(ratio,0,0,ratio,0,0)
 const [L,W,H]=plan.dim,co=Math.cos(angle),si=Math.sin(angle),ct=Math.cos(tilt),st=Math.sin(tilt)
 const zoom=scale*.89*Math.min(w/(L*Math.abs(co)+W*Math.abs(si)),h/(H*ct+(L*Math.abs(si)+W*Math.abs(co))*st))
 const project=([x,y,z])=>{
 x-=L/2;y-=W/2;z-=H/2
 const d=x*si+y*co
 return [w/2+(x*co-y*si)*zoom,h/2+(d*st-z*ct)*zoom,d*ct+z*st]
 }
 const faces=[[0,1,3,2],[4,5,7,6],[0,1,5,4],[2,3,7,6],[0,2,6,4],[1,3,7,5]]
 const solid=(pos,dim)=>Array.from({length:8},(_,n)=>project(pos.map((v,j)=>v+((n>>j)&1)*dim[j])))
 function poly(v,face,fill,stroke,width=1){
 const path=new Path2D()
 face.forEach((k,i)=>path[i?'lineTo':'moveTo'](v[k][0],v[k][1]));path.closePath()
 if(fill){ctx.fillStyle=fill;ctx.fill(path)}
 ctx.lineWidth=width;ctx.strokeStyle=stroke;ctx.stroke(path)
 return path
 }
 const shell=solid([0,0,0],plan.dim)
 poly(shell,faces[0],'#dbe6f3','#98acc4')
 const b=plan.bins[bin],cargo=b.items.map((a,i)=>({a,i,depth:project(a.pos.map((v,j)=>v+a.dim[j]/2))[2]})).filter(({a})=>!hidden.has(a.sku)&&(!layer||layer===a.layer)).sort((a,b)=>a.depth-b.depth)
 paths=[]
 for(const {a,i} of cargo){
 const v=solid(a.pos,a.dim)
 for(const [j,idx] of [si<0?4:5,co<0?2:3,1].entries()){
 const path=poly(v,faces[idx],`hsl(${hue(a.sku)} 67% ${[37,49,69][j]}%)`,selected===i?'#ffbd22':'#ffffffc9',selected===i?3:.7)
 paths.push({path,i})
 }
 }
 for(const f of faces)poly(shell,f,$('glass').checked?null:'#60758835','#28496788')
 canvas.dataset.count=cargo.length
 $('cargoInfo').textContent=T('可見|可见|Visible')+' '+cargo.length+' · '+plan.dim.join(' × ')+' mm · '+num(b.cbm,2)+' m³ · '+T('重心|重心|Centre')+' '+b.center.map(v=>num(v)).join(', ')+' mm · '+num(b.offset,1)+'%'
 const a=b.items[selected]
 $('pick').textContent=a?`#${bin+1}.${selected+1} · ${a.sku} · ${a.cases} ${T('箱|箱|cases')} · XYZ (${a.pos.join(', ')}) mm · ${a.dim.join(' × ')} mm · ${num(a.kg,2)} kg · L${a.layer}`+(a.per?` · ${T('每層|每层|Per layer')} ${a.per} · ${T('層數|层数|Layers')} ${a.levels} · ${T('上限|上限|Limit')} ${a.limit}`:''):T('拖動旋轉，滾輪縮放，點選貨物查看座標。|拖动旋转，滚轮缩放，点击货物查看坐标。|Drag to rotate, scroll to zoom and click cargo for coordinates.')
 }
 function view(a,t){angle=a;tilt=t;scale=1;render()}
 $('top3').onclick=()=>view(0,Math.PI/2);$('side3').onclick=()=>view(0,0);$('reset3').onclick=()=>view(-.55,.42)
 function magnify(x){scale=Math.max(.4,Math.min(6,scale*x));render()}
 $('zin').onclick=()=>magnify(1.2);$('zout').onclick=()=>magnify(1/1.2)
 canvas.onwheel=e=>{e.preventDefault();magnify(e.deltaY>0?.9:1.1)}
 canvas.onpointerdown=e=>{drag=[e.clientX,e.clientY,angle,tilt];canvas.setPointerCapture(e.pointerId)}
 canvas.onpointermove=e=>{if(!drag)return;angle=drag[2]+(e.clientX-drag[0])*.01;tilt=Math.max(0,Math.min(Math.PI/2,drag[3]+(e.clientY-drag[1])*.01));render()}
 canvas.onpointerup=e=>{
 if(drag&&Math.hypot(e.clientX-drag[0],e.clientY-drag[1])<4){
 const box=canvas.getBoundingClientRect()
 selected=paths.slice().reverse().find(p=>ctx.isPointInPath(p.path,(e.clientX-box.left)*canvas.width/box.width,(e.clientY-box.top)*canvas.height/box.height))?.i??-1
 render()
 }
 drag=null
 }
 canvas.onpointercancel=()=>drag=null
 $('bin').onchange=e=>{bin=+e.target.value;refresh()}
 $('layers').onchange=e=>{layer=+e.target.value;selected=-1;render()}
 $('glass').onchange=render
 parent.querySelectorAll('.visibleSku').forEach(el=>el.onchange=()=>{hidden[el.checked?'delete':'add'](el.value);selected=-1;render()})
 refresh()
 const ro=new ResizeObserver(()=>canvas.isConnected?render():ro.disconnect());ro.observe(canvas)
}
