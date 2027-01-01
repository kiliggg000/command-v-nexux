;(()=>{
const prev=dashboard,prior=nav
const names={dock:'運輸與裝載計劃|运输与装载计划|Transport & loading',orders:'採購訂單管理|采购订单管理|Purchase orders',week:'同週合運|同周合运|Same week',window:'跨週等候|跨周等候|Wait window',separate:'單獨發運|单独发运|Separate',cap:'只作容量|仅作容量|Capacity only',min:'只作最低量|仅作最低量|MOQ only',both:'容量及最低量|容量及最低量|Both',
 boxes:'箱數|箱数|Cases',moq:'供應商最低箱數|供应商最低箱数|Supplier MOQ',mov:'供應商最低港元|供应商最低港元|Supplier MOV',order:'採購日|采购日|Order',ready:'備貨日|备货日|Ready',travel:'運輸週數|运输周数|Transit weeks',wait:'最多等候週數|最多等候周数|Max wait weeks',due:'最遲到倉|最迟到仓|DC deadline',route:'航線|航线|Route',pickup:'提貨點|提货点|Pickup',compat:'兼容組|兼容组|Compatibility',
 Length:'長 mm|长 mm|Length mm',Width:'寬 mm|宽 mm|Width mm',Height:'高 mm|高 mm|Height mm',Tare:'自重 kg|自重 kg|Tare kg',MaxHeight:'最高 mm|最高 mm|Max height mm',MaxWeight:'最大毛重 kg|最大毛重 kg|Max gross kg',doorW:'門寬 mm|门宽 mm|Door width mm',doorH:'門高 mm|门高 mm|Door height mm',kg:'毛重 kg|毛重 kg|Gross kg',layers:'層數上限|层数上限|Max layers',top:'承壓上限 kg|承压上限 kg|Top load kg',support:'最低支撐 %|最低支撑 %|Min support %',rotate:'方向|方向|Orientation',fixed:'固定|固定|Fixed',upright:'直立可水平轉向|直立可水平转向|Upright, yaw only',free:'允許六向|允许六向|All six',fragile:'易碎，不疊放|易碎，不叠放|Fragile, no stacking',payload:'載重 kg|载重 kg|Payload kg',fee:'整櫃費|整柜费|FCL fee',balance:'重心偏差上限 %|重心偏差上限 %|Max offset %',
 waiting:'等候費每箱週|等候费每箱周|Per case-week wait',handling:'每箱裝卸|每箱装卸|Handling per case',palletFee:'每托費用|每托费用|Per pallet',loss:'每件缺貨|每件缺货|Per unmet unit',lcl:'拼箱每噸或立方米|拼箱每吨或立方米|LCL per tonne or m³',
 missing:'尚缺尺寸|尚缺尺寸|Dimensions missing',sim:'模擬尺寸|模拟尺寸|Simulated dimensions',entered:'手動輸入，待驗證|手动输入，待验证|Entered, unverified',dimensions:'請補齊尺寸、重量及資料來源|请补齐尺寸、重量及数据来源|Enter dimensions, weight and source',capacity:'缺少經核實的 20ft 容量|缺少已核实的 20ft 容量|Missing verified 20ft capacity',dates:'核對採購、備貨及到貨週|核对采购、备货及到货周|Check order, ready and arrival weeks',terms:'同一訂單門檻須一致|同一订单门槛须一致|Use consistent minimums per PO',limit:'超出單次計算上限|超出单次计算上限|Batch limit exceeded',door:'櫃門或尺寸不符|柜门或尺寸不符|Door or clearance',blocked:'未通過|未通过|Blocked',confirm:'供應商確認|供应商确认|Supplier confirms',ship:'分批發貨|分批发货|Dispatch lot',transit:'運輸中|运输中|In transit',eta:'更新到倉日|更新到仓日|Update ETA',receive:'到倉簽收|到仓签收|DC receipt',revise:'更新預計數量及日期|更新预计数量及日期|Revise expected quantity and dates',approved:'人工確認|人工确认|Approved',create:'建立模擬採購單|创建模拟采购单|Create simulated PO',discard:'撤回建議|撤回建议|Withdraw',
 qty:'件數|件数|Units',depart:'發貨週|发货周|Dispatch',arrival:'到倉週|到仓周|DC arrival',advance:'提前下一單|提前下一单|Advance next PO',alternative:'其他核准來源|其他核准来源|Approved alternative',rush:'改快運|改快运|Expedite',accept:'接受部分缺貨|接受部分缺货|Accept shortfall',stay:'繼續等待|继续等待|Wait',lead:'交期不足|交期不足|Lead time',deadline:'逾期|逾期|Late',item:'單品限制|单品限制|Item minimum',contract:'合約限制|合同限制|Contract',state:'請核對訂單狀態|请核对订单状态|Check PO status',basket:'請開啟混合模擬並選取 1 至 16 款|请开启混合模拟并选取 1 至 16 款|Enable simulation and select 1–16 SKUs',input:'請核對數量、日期或規格|请核对数量、日期或规格|Check quantities, dates or specs'}
const l=k=>names[k]?T(names[k]):esc(k),cash=n=>n==null?'—':'HK$'+num(n,2)
let stamp,raw,res,rev=0,seq=0,selectedSku=[],output,debounce
const dateAt=i=>i==null?'—':new Date(Date.UTC(2025,11,29)+i*604800000).toISOString().slice(0,10)
const warning=()=>current().sim===0?T('未接入正式訂單|未接入正式订单|ERP orders unavailable'):T('混合情境模擬 · 2025 銷量推算需求，運價、供貨及訂單均為模擬。只到 DC，不送交 ERP。|混合情境模拟 · 2025 销量推算需求，运价、供货及订单均为模拟。只到 DC，不送交 ERP。|Mixed simulation · Forecast from 2025 sales. Simulated freight, supply and orders. Ends at DC. No ERP.')
const current=()=>JSON.parse(sessionStorage.getItem('buyer-config')||'{}')
async function api(op,body={}){
 let r=await fetch('/buyer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({business:true,op,config:current(),source:JSON.parse(sessionStorage.getItem('source14')||'null'),...body})})
 if(r.status===409)throw Error(T('資料已變更或有待處理建議，請查看採購訂單再重新載入。|数据已变化或有待处理建议，请查看采购订单再重新加载。|Data changed or an approval is pending. Review POs and reload.'))
 if(r.ok&&op==='poExport')return r.blob()
 const d=await r.json()
 if(!r.ok)throw Error(l(d.error))
 return d
}
window.confirmBatch=async b=>{await api('approve',b);portal.completed();go('orders')}
function failDock(e){if($('dockError')){$('dockError').textContent=e.message;$('dockError').scrollIntoView({block:'center'})}}
function download(a,n){
 const url=URL.createObjectURL(new Blob([JSON.stringify(a,null,2)],{type:'application/json'}))
 const el=document.createElement('a');el.href=url;el.download='SIMULATION-'+n+'.json';el.click();portal.toast(T('匯出檔案已準備好|导出文件已准备好|Export ready'));setTimeout(()=>URL.revokeObjectURL(url),2000)
}
window.toDock=ids=>{portal.batch(ids);selectedSku=ids;go('dock')}
window.simSummary=data=>{
 const a=data.simOrders
 $('simSummary').innerHTML=`<div class="dockSummary"><span>${a.created?T('已建立模擬單 · 確認時成本 |已创建模拟单 · 确认时成本 |Created POs · cost at approval ')+cash(a.quoted)+' · '+T('相對單運少付 |相对单运少付 |Saving vs separate ')+cash(a.saving)+' · ':''}${T('優先核對兩週內缺貨及未達門檻商品。勾選 1–16 款比較裝櫃。|优先核对两周内缺货及未达门槛商品。勾选 1–16 款比较装柜。|Review two-week risks and blocked minimums first. Select 1–16 items to compare loads.')}</span><button onclick="go('orders')">${l('orders')} ${a.created} · ${l('deadline')} ${a.active} ${T('行|行|lines')} →</button></div>`
}
dashboard=async()=>{
 if(!['dock','orders'].includes(view))return prev()
 clearTimeout(debounce);const id=++seq
 $('app').innerHTML=`<div id="inbound"><div class="row"><div><div class="kicker">PARKnSHOP</div><h1>${l(view)}</h1></div></div><div class="context">${warning()}</div><div id="dockError" role="alert"></div><div id="flow">${portal.loading()}</div></div>`
 try{
 if(view==='orders'){const x=await api('ledger');if(id===seq&&$('flow'))orders(x);return}
 if(portal.changed)portal.changed=false
 selectedSku=portal.ctx.ids||[]
 const ids=selectedSku
 if(current().sim===0){$('flow').innerHTML=T('缺少庫存及訂單，請在採購計劃開啟模擬。|缺少库存和订单，请在采购计划开启模拟。|Stock and orders missing. Enable simulation in indent planning.');return}
 if(!ids.length){$('flow').innerHTML=`<section class="panel shipEmpty"><h2>${T('發運清單|发运清单|Shipment basket')}</h2><p>${T('尚未選取商品。請先在採購計劃勾選 1 至 16 款商品。|尚未选择商品。请先在采购计划勾选 1 至 16 款商品。|Select 1 to 16 items in Indent Planning to begin.')}</p><button class="primary" onclick="go('replenish')">${T('從採購計劃選擇待發運商品|从采购计划选择待发运商品|Choose shipment items from indent planning')} →</button></section>`;return}
 const x=await api('prepare',{ids})
 if(!$('flow')||id!==seq)return
 stamp=x.stamp;raw=x.params
 const prevBatch=portal.stored('basket07')
 if(prevBatch&&prevBatch.stamp===stamp&&JSON.stringify(prevBatch.params.lines.map(l=>l.sku))===JSON.stringify(ids)){raw=prevBatch.params;setup();compute(false);return}
 if(prevBatch)portal.invalidate()
 setup()
 }catch(e){failDock(e)}
}
const label=(a,key,name=key,type='number')=>`<label>${l(name)}${["waiting","handling","loss","fee","palletFee","lcl","mov"].includes(key)?" (HK$)":""}<input data-key="${key}" type="${type}" value="${esc(type==='date'?dateAt(a[key]):a[key])}" ${type==='number'?'step="any" min="0"':type==='date'?'min="2025-12-29" step="7"':''}></label>`
const choices=(key,opts,x)=>`<select id="${key}">${opts.map(k=>opt(k,l(k),x)).join('')}</select>`
function setup(){
 clearTimeout(debounce)
 let box=raw.mode!=='A'
 $('flow').innerHTML=`<section class="panel"><div class="row"><h2>${T('發運清單|发运清单|Shipment basket')}</h2><div class="tools"><button onclick="go('replenish')">${T('從採購計劃選擇待發運商品|从采购计划选择待发运商品|Select items from indent planning')}</button></div></div>
 <strong>${T('裝櫃測算方式|装柜测算方式|Loading calculation')}</strong>
 <div class="tools spaced loadModes">${['A','B','C'].map((m,i)=>`<button id="mode${m}" class="${raw.mode===m?'primary':''}">${m}　${T(['容量估算｜快速測算|容量估算｜快速测算|Quick capacity estimate','托盤裝載｜按托盤規格|托盘装载｜按托盘规格|Pallet dimensions','紙箱 3D｜按箱規|纸箱 3D｜按箱规|3D carton dimensions'][i])}</button>`).join('')}</div>
 <div class="tools">${raw.lines.some(x=>x.sku==='BAEFAA')?T('BAEFAA 每訂單最少 900 箱，20 尺櫃容量 900 箱。|BAEFAA 每订单最少 900 箱，20 尺柜容量 900 箱。|BAEFAA minimum 900 cases per order, 900 cases per 20ft container.') : ''}
 ${box?choices('geo',['missing','sim','entered'],raw.geometry)+`<button id="simDims">${T('填入模擬箱規|填入模拟箱规|Use simulated specs')}</button>`:''}</div>
 <p>${T('日期為週一。備貨加運輸週數不可短於交期。缺路線、提貨點或兼容組的合運待核實。|日期为周一。备货加运输周数不可短于交期。缺路线、提货点或兼容组的合运待核实。|Use Mondays. Ready plus transit must respect lead time. Missing routes, pickup or compatibility require review.')}</p>
 ${raw.lines.map((a,i)=>`<details class="lineEdit" data-row="${i}" ${i===0?'open':''}><summary>SKU ${esc(a.sku)}　${T('供應商|供应商|Supplier')} ${esc(a.supplier)}　${T('產地|产地|Origin')} ${esc(a.coo)}　20ft ${a.cap??'—'} ${T('箱／櫃|箱／柜|cases per container')}　${a.pack} ${T('件／箱|件／箱|units per case')}　${cash(a.price)} / ${units()}</summary>
 <div class="fields">${['boxes','moq','mov','order','ready','travel','wait','due','route','pickup','compat'].map(k=>label(a,k,k,['order','ready','due'].includes(k)?'date':['route','pickup','compat'].includes(k)?'text':'number')).join('')}</div>
 ${box?`<div class="fields spec">${['Length','Width','Height'].map((k,j)=>label(a.dim,j,k)).join('')}${['kg','layers','top','support'].map(k=>label(a,k)).join('')}<label>${l('rotate')}${choices('rot'+i,['fixed','upright','free'],a.rotate)}</label><label>${l('fragile')}<input type="checkbox" data-key="fragile" ${a.fragile?'checked':''}></label></div>`:''}</details>`).join('')}
 <details id="charges"><summary>${T('模擬報價、櫃型及托盤 · HKD|模拟报价、柜型及托盘 · HKD|Simulated rates, containers & pallets · HKD')}</summary>
 <div class="fields">${['waiting','handling','loss','palletFee','lcl'].map(k=>label(raw,k)).join('')}</div>
 ${raw.mode==='B'?`<div class="fields" data-pal>${Object.keys(raw.pallet).map(k=>label(raw.pallet,k)).join('')}</div>`:''}
 ${raw.fleet.slice(0,box?4:1).map((a,i)=>`<b>${a.name}</b><div class="fields" data-bin="${i}">${label(a,'fee')}${box?['Length','Width','Height','doorW','doorH'].map((k,j)=>label(a.dim,j,k)).join('')+label(a,'kg','payload')+label(a,'balance'):''}</div>`).join('')}</details>
 <div class="row spaced"><small>${box?T('100% 底面支撐。固定方向不旋轉。|100% 底面支撑。固定方向不旋转。|Full base support. Fixed orientation stays fixed.'):T('只估算 20ft 箱位比例。物理可行性待驗證。|只估算 20ft 箱位比例。物理可行性待验证。|20ft ratio only. Physical fit unverified.')}</small><button id="runLoad" class="primary">${T('計算及比較|计算及比较|Compare loads')}</button></div></section><div id="plans"></div>`
 for(const m of 'ABC')$('mode'+m).onclick=()=>{portal.invalidate();raw.mode=m;rev++;setup()}
 if(box)$('simDims').onclick=()=>{portal.invalidate();raw.geometry='sim';raw.lines.forEach((a,i)=>Object.assign(a,{dim:i%2?[350,280,225]:[400,300,250],kg:8,layers:5,top:50,rotate:'upright',fragile:false}));rev++;setup()}
 $('flow').oninput=e=>{
 const v=e.target,k=v.dataset.key
 if(v.id==='geo')raw.geometry=v.value
 else if(v.id.startsWith('rot'))raw.lines[+v.id.slice(3)].rotate=v.value
 else if(k!=null){
 let o=v.closest('[data-row]'),b=v.closest('[data-bin]')
 let a=o?raw.lines[o.dataset.row]:b?raw.fleet[b.dataset.bin]:v.closest('[data-pal]')?raw.pallet:raw
 if(/^\d+$/.test(k))a=a.dim
 a[k]=v.type==='checkbox'?v.checked:v.type==='text'?v.value:v.value===''?null:v.type==='date'?(Date.parse(v.value)-Date.UTC(2025,11,29))/604800000:+v.value
 }else return
 portal.invalidate();rev++;$('plans').innerHTML='';$('dockError').textContent=''
 clearTimeout(debounce)
 const container=$('flow'),id=rev
 debounce=setTimeout(()=>{if(container.isConnected&&rev===id&&raw.lines.every(a=>a.boxes>0)&&(raw.mode==='A'||raw.geometry!=='missing'&&raw.lines.every(a=>a.kg&&a.dim.every(Boolean))))compute(false)},500)
 }
 $('runLoad').onclick=()=>compute(true)
}
async function compute(scroll){
 const v=++rev;const el=$('plans');el.innerHTML=portal.loading();$('dockError').textContent=''
 try{
 const ans=await api('shipping',{params:raw,stamp})
 if(v!==rev||!el.isConnected)return
 res=ans;plans()
 if(scroll)el.scrollIntoView({block:'start'})
 }catch(e){el.textContent='';failDock(e)}
}
function plans(){
 const list=res.plans,baseline=list.find(p=>p.id==='separate-20ft')
 const ok=list.find(x=>!x.issues.length&&!x.pending.length)
 const risks=x=>x.issues.map(k=>{const [a,b]=k.split(' ');return l(a)+' '+esc(b)}).join(' · ')||(x.pending.length?T('物流待核|物流待核|Unverified'):x===ok?T('最低成本|最低成本|Lowest cost'):T('試算通過|试算通过|Model pass'))
 $('plans').innerHTML=`<section class="panel"><div class="row"><h2>${T('運輸方案比較|运输方案比较|Shipment options')}</h2><button id="costReview">${T('送往成本比較|送往成本比较|Review costs')} →</button><button id="exportLoads">${T('匯出方案及座標|导出方案及坐标|Export plans & coordinates')}</button></div>
 <p>${T('僅同供應商、同產地且運期相容才可合運。同一批貨，含貨款、運輸、等待、持貨及缺貨。以 20ft 單獨運送為基準。|仅同供应商、同产地且运期兼容才可合运。同一批货，含货款、运输、等待、持货及缺货。以 20ft 单独运送为基准。|Consolidation requires matching supplier, COO and compatible timing. Same basket. Includes goods, transport, wait, holding and shortage. Baseline is separate 20ft loads.')}</p>
 ${res.suppliers.map(g=>`<p>${esc(g.supplier)} · ${dateAt(g.order)} · ${num(g.boxes)} ${l('boxes')} (MOQ ${g.moq}) · ${cash(g.value)} (MOV ${cash(g.mov)})</p>`).join('')}
 ${res.errors.map(e=>`<p class="problem">${l(e.method)} · ${e.name} · ${l(e.error)}</p>`).join('')}
 ${list.length?table([T('方案|方案|Plan'),T('櫃數|柜数|Loads'),raw.mode==='A'?T('容量比|容量比|Case ratio'):T('體積率|体积率|Volume'),T('載重率|载重率|Weight'),T('運輸費|运输费|Logistics'),T('等候費|等候费|Waiting'),T('缺貨件數|缺货件数|Unmet'),T('總成本|总成本|Total'),T('狀態|状态|Status')],list.map((x,i)=>{
 let r=[`<button class="loadLink" data-plan="${i}">${l(x.method)} · ${x.name}</button>`,x.count??'—',pct((x.volume??x.ratio)==null?null:100*(x.volume??x.ratio)),pct(x.weight==null?null:x.weight*100),cash(x.logistics),cash(x.wait),num(x.lost,1),cash(x.total),risks(x)]
 r.chosen=x===ok;return r
 })) :''}</section><section class="panel" id="planDetail"></section>`
 $('costReview').onclick=()=>{sessionStorage.setItem("basket07",JSON.stringify({params:raw,stamp,id:chosen,token:res.token,trace:res.trace,timing:res.plans.find(x=>x.id===chosen).timing.map(t=>({sku:t.sku,eta:dateAt(t.eta)}))}));window.openPerformance()}
 $('exportLoads').onclick=()=>download({simulation:true,stamp,params:raw,...res},'loading')
 let chosen
 function choose(x){
 chosen=x.id
 $('plans').querySelectorAll('[data-plan]').forEach(button=>{
  button.setAttribute('aria-pressed',String(list[button.dataset.plan]===x))
 })
 portal.batch(raw.lines.map(v=>v.sku))
 sessionStorage.setItem('basket07',JSON.stringify({params:raw,stamp,id:chosen,token:res.token,trace:res.trace,timing:res.plans.find(x=>x.id===chosen).timing.map(t=>({sku:t.sku,eta:dateAt(t.eta)}))}))
 portal.patch({stale:false,order:null,scenario:stamp})
 $('costReview').textContent=T('比較成本|比较成本|Compare costs')+' · '+l(x.method)+' '+x.name+' →'
 const delta=baseline?baseline.total-x.total:null
 $('planDetail').innerHTML=`<div class="row"><h2>${l(x.method)} · ${x.name}　<small>${risks(x)}</small></h2><button id="approve" class="primary" ${x.issues.length?'disabled':''}>${T('確認模擬建議|确认模拟建议|Approve simulation')}</button></div>
 <div class="context">${warning()}　${raw.mode==='A'?T('只作容量估算|仅作容量估算|Estimate only'):l(raw.geometry)} · ${T('相對基準少付（負值為多付）|相对基准少付（负值为多付）|Saving vs baseline, negative means extra')} ${cash(delta)}</div>
 <div class="dockBreak">${['goods','freight','handling','pallet','wait','hold','loss','total'].map((k,i)=>`<div><small>${T(['貨值|货值|Goods','運費|运费|Freight','裝卸|装卸|Handling','托盤|托盘|Pallets','等候|等候|Waiting','持貨|持货|Holding','缺貨|缺货|Shortage','總計|总计|Total'][i])}</small><b>${cash(x[k])}</b></div>`).join('')}</div>
 <p>${T('40 週缺口|40 周缺口|40-week gap')} ${num(x.lost,1)} · ${T('另計等候期短缺|另计等候期短缺|Additional wait exposure')} ${num(x.lateqty,1)} · ${T('按件計算損失，避免重複。|按件计算损失，避免重复。|Priced once per unmet unit.')}</p>
 ${table(['SKU',l('depart'),l('arrival'),T('等待週數|等待周数|Wait weeks')],x.timing.map(a=>[esc(a.sku),dateAt(a.depart),dateAt(a.eta),a.waiting]))}
 <div id="visual"></div>`
 if(raw.mode==='A')$('visual').innerHTML=x.bins.map((b,i)=>`<div class="ratio"><b>20ft #${i+1} · ${pct(b.used*100)}</b>${b.items.map(a=>`<div class="row"><span>${esc(a.sku)} · ${a.cases} ${l('boxes')}</span><progress value="${a.ratio}" max="1"></progress><strong>${pct(a.ratio*100)}</strong></div>`).join('')}</div>`).join('')+`<p>${T('容量估算，未驗證實際擺位。|容量估算，未验证实际摆放。|Capacity estimate only. Physical fit pending.')}</p>`
 else if(x.bins.length)window.drawCargo($('visual'),x,raw.mode)
 else $('visual').innerHTML=`<p>${T('拼箱按重量噸與立方米較高者計費，不指定貨櫃。|拼箱按重量吨与立方米较高者计费，不指定货柜。|LCL uses the higher of tonnes or cubic metres. No dedicated container.')}</p>`
 $('approve').onclick=async e=>{
 e.target.disabled=true
 try{await api('approve',{params:raw,stamp,id:x.id,token:res.token});portal.completed();go('orders')}catch(err){failDock(err);e.target.disabled=false}
 }
 }
 $('plans').querySelectorAll('[data-plan]').forEach(el=>el.onclick=()=>{choose(list[el.dataset.plan]);$('planDetail').scrollIntoView()})
 if(list.length)choose(list.find(x=>x.id===portal.stored('basket07')?.id)||list[0])
 else $('costReview').disabled=true
}
let orderFilter='',activePO='',pagePO=0
const states={'':'全部訂單|全部订单|All POs',confirm:'待確認|待确认|To confirm',waiting:'待發貨|待发货|Awaiting shipment',moving:'運輸中|运输中|In transit',received:'已收貨|已收货|Received',alerts:'到貨異常|到货异常|Exceptions'}
const flags={overdue:'逾期未到|逾期未到|Overdue',short:'數量不足|数量不足|Short delivery',changed:'到貨日變更|到货日变更|ETA changed',split:'部分批次延誤|部分批次延误|Delayed lot',lateReceipt:'逾期收貨|逾期收货|Received late'}
function orders(x){
 output=x
 const initial=!!$('findPo'),term=initial?$('findPo').value:portal.alerts?'':portal.ctx.sku||''
 if(!initial){orderFilter=portal.alerts?'alerts':'';portal.alerts=false;pagePO=0;activePO=''}
 $('flow').innerHTML=`<div class="poHead"><div class="quad ordersLine"></div><div class="poSearch"><div class="tools"><input id="findPo" type="search" placeholder="${T('採購單號、SKU、供應商、發運單號、貨櫃號|采购单号、SKU、供应商、发运单号、货柜号|PO number, SKU, supplier, shipment or container')}"><button id="expPo" class="primary">${T('匯出|导出|Export')} Excel</button><button onclick="go('replenish')">${T('建立採購計劃|建立采购计划|Plan an order')} →</button></div><div class="poFilters"></div></div></div><section class="panel poSheet"><div id="poList"></div></section><div id="records"></div>`
 $('findPo').ariaLabel=$('findPo').placeholder
 $('findPo').value=term
 $('findPo').oninput=()=>{activePO='';pagePO=0;drawOrders()}
 drawOrders()
}
function drawOrders(){
 const search=$('findPo').value.toUpperCase().trim()
 const match=(r,k)=>!k||(k==='alerts'?r.issues.length:r.state===k)
 const all=output.register.filter(r=>[r.po,...r.skus,r.supplier,...(r.refs||[])].join(' ').toUpperCase().includes(search)).sort((a,b)=>Number(!!a.origin)-Number(!!b.origin)||Number(!!b.issues.length)-Number(!!a.issues.length))
 const rows=all.filter(r=>match(r,orderFilter))
 const stateControl=k=>`<button data-state="${k}" aria-pressed="${orderFilter===k}" class="${orderFilter===k?'active':''}"><small>${T(states[k])}</small><strong>${num(all.filter(r=>match(r,k)).length)}</strong></button>`
 document.querySelector('.ordersLine').innerHTML=['','waiting','moving','alerts'].map(stateControl).join('')
 document.querySelector('.poFilters').innerHTML=['confirm','received'].map(stateControl).join('')
 document.querySelectorAll('[data-state]').forEach(b=>b.onclick=()=>{orderFilter=b.dataset.state;pagePO=0;activePO='';drawOrders()})
 const heads=['PO',T('供應商|供应商|Supplier'),T('狀態|状态|Status'),T('原定到貨|原定到货|Promised'),T('最新到貨|最新到货|Latest ETA'),T('延誤週數|延误周数|Delay weeks'),T('未收件數|未收件数|Outstanding units'),T('兩週缺口（件）|两周缺口（件）|2-week gap (units)'),T('異常|异常|Exceptions')]
 const orderCell=(r,v,j)=>{
  if(j===1)return `<span class="tag" data-stage="${esc(r.state)}">${esc(v)}</span>`
  if(j===2&&r.promise){
   const scheduled=r.state==='received'||r.eta
   return `<span class="${scheduled?'poPlanned':'poPending'}">${esc(v)}</span>`
  }
  if(j===3&&r.eta)return `<span class="poEta" title="${T('最新預計到貨日期|最新预计到货日期|Latest estimated arrival')}">${esc(v)}</span>`
  if(j===7&&r.issues.length)return `<span class="tag bad">${esc(v)}</span>`
  return j===5?num(v):esc(v)
 }
 const fields=r=>[r.po,r.supplier,T(states[r.state]),r.promise,r.eta||'—',r.delay,r.left,num(r.impact),r.issues.map(k=>T(flags[k])).join(', ')||'—']
 $('expPo').disabled=!rows.length
 $('expPo').onclick=async()=>{
 try{
 const blob=await api('poExport',{stamp:output.stamp,language:lang,ids:rows.map(r=>r.po)})
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='Simulation-PO.xlsx';a.click();portal.toast(T('Excel 已準備好|Excel 已准备好|Excel ready'));setTimeout(()=>URL.revokeObjectURL(a.href),5000)
 }catch(e){failDock(e)}}
 const pages=Math.max(1,Math.ceil(rows.length/15));pagePO=Math.min(pagePO,pages-1)
 $('poList').innerHTML=rows.length?table(heads,rows.slice(pagePO*15,pagePO*15+15).map(r=>[`<button class="skuLink" data-po="${esc(r.po)}">${esc(r.po)}</button>`,...fields(r).slice(1).map((v,j)=>orderCell(r,v,j))]))+`<div class="tools"><button id="poPrev" ${pagePO?'':'disabled'}>←</button>${pagePO+1} / ${pages}<button id="poNext" ${pagePO+1<pages?'':'disabled'}>→</button></div>`:T('沒有符合條件的訂單。請核對篩選或從已確認建議建單。|没有符合条件的订单。请核对筛选或从已确认建议建单。|No matching orders. Check filters or create a PO from an approved draft.')
 if($('poPrev')){$('poPrev').onclick=()=>{pagePO--;drawOrders()};$('poNext').onclick=()=>{pagePO++;drawOrders()}}
 document.querySelectorAll('[data-po]').forEach(b=>b.onclick=()=>{activePO=b.dataset.po;drawOrders();$('records').scrollIntoView({block:'start'})})
 const selected=rows.find(r=>r.po===activePO)
 const list=output.records.filter(r=>r.created?r.id===selected?.rec:!orderFilter&&r.lines.some(l=>[l.sku,l.supplier].join(' ').toUpperCase().includes(search)))
 const active=[...document.querySelectorAll('[data-po]')].find(b=>b.dataset.po===activePO)
 active?.closest('tr').classList.add('viewing')
 $('records').innerHTML=(selected?`<section class="panel"><h2>${esc(selected.po)}</h2>${selected.issues.length?T('請向供應商核實餘量及到貨日。|请向供应商核实余量及到货日。|Confirm outstanding units and ETA with supplier.'):''}${selected.origin?table(['SKU',T('待發件數|待发件数|Open units'),'ETA',T('在途件數|在途件数|In transit units'),'ETA'],selected.lines.map(x=>[esc(x.sku),x.open,dateAt(x.openETA),x.road,dateAt(x.gitETA)]))+T('期初模擬訂單，僅供查閱。|期初模拟订单，仅供查阅。|Opening order, read-only.')+`<button id="reviewGap">${T('跟進缺口|跟进缺口|Review gap')} →</button>`:''}</section>`:'')+list.map(rec=>`<section class="panel" data-id="${rec.id}"><div class="row"><h2>${rec.created?esc(activePO):T('待建單建議|待建单建议|Approved draft')}　${l(rec.plan.method)} ｜ ${rec.plan.name}　${cash(rec.plan.total)}</h2>
 <div class="tools"><button onclick="reviewOrder(${rec.id})">${T('評價成本|评价成本|Evaluate cost')} →</button>${rec.created?'':btn('discard')+btn('create')}</div></div>
 ${rec.plan.trace?`<details><summary>${T('決策追溯|决策追溯|Trace decision')}</summary><p>${esc(rec.plan.trace.decisionID)} · ${esc(rec.plan.trace.assumptionVersion)}</p>${table(['SKU','COO',T('建議編號|建议编号|Recommendation'),'PO','Shipment','Container'],rec.lines.map(r=>[r.sku,r.coo,r.recommendationID,r.po,r.shipment,r.allocation.map(a=>a.container).join(', ')].map(esc)))}</details>`:''}
 <p>${rec.created?T('確認時的運輸方案及金額，實際變動見下方。|确认时的运输方案及金额，实际变化见下方。|Original simulation at approval. Updated exposure below.'):T('已確認建議，尚未計入未完成訂單。|已确认建议，尚未计入未完成订单。|Approved draft. Excluded from open orders until created.')}</p>
 ${rec.lines.filter(l=>!rec.created||l.po===activePO).map((r,i)=>details(r,rec.created,i)).join('')}
 <details><summary>${T('操作紀錄|操作记录|Event log')}</summary>${rec.log.slice().reverse().map(e=>`<p>${esc(e.time)}　${esc(e.sku)} ${l(e.op)}　${e.qty??''} ${dateAt(e.week??e.eta)}</p>`).join('')}</details></section>`).join('')||''

 if($('reviewGap'))$('reviewGap').onclick=()=>{portal.select(selected.skus[0]);go('replenish')}
 $('records').querySelectorAll('[data-event]').forEach(button=>button.onclick=async()=>{
 const e={action:button.dataset.event},rec=button.closest('[data-id]'),row=button.closest('[data-sku]'),form=button.parentNode
 if(row)e.sku=row.dataset.sku
 if(form.dataset.lot)e.lot=+form.dataset.lot
 form.querySelectorAll('[data-key]').forEach(i=>e[i.dataset.key]=i.value===''?null:i.type==='date'?(Date.parse(i.value)-Date.UTC(2025,11,29))/604800000:+i.value)
 button.disabled=true
 try{
 await api('action',{stamp:output.stamp,id:+rec.dataset.id,event:e});portal.invalidate()
 const updated=await api('ledger')
 if(!$('findPo'))return
 if(e.action==='create'){activePO=updated.records.find(r=>r.id===+rec.dataset.id)?.lines[0]?.po||'';orderFilter='';$('findPo').value=''}
 orders(updated);$('dockError').textContent=''
 portal.toast(T('模擬訂單已更新|模拟订单已更新|Simulation order updated'))
 }catch(err){button.disabled=false;failDock(err)}
 })
}
function btn(k){return `<button data-event="${k}">${l(k)}</button>`}
function details(r,created,i){
 let status=!created?l('approved'):r.done===r.ordered?T('抵達 DC|抵达 DC|Arrived at DC'):r.done?T('部分到貨|部分到货|Partial receipt'):r.road?r.lots.some(x=>x.transit)?l('transit'):T('已發貨|已发货|Shipped'):r.confirmed?T('供應商已確認|供应商已确认|Confirmed'):T('待供應商確認|待供应商确认|Awaiting confirmation')
 const controls=(qty,depart,eta,op)=>`<div class="tools action">${label({qty},'qty')}${label({depart},'depart','depart','date')}${label({eta},'eta','arrival','date')}${btn(op)}</div>`
 const m=r.impact
 return `<details data-sku="${esc(r.sku)}" ${i===0?'open':''}><summary>${esc(r.po)} · ${esc(r.sku)} · ${esc(r.supplier)}　${status} ${r.late?`<b class="problem">${l('deadline')}</b>`:''}</summary>
 <p>${T('原計劃|原计划|Planned')} ${esc(r.shipment)} · ${r.allocation.map(a=>a.container+' × '+a.boxes).join(' · ')} · ${dateAt(r.order)} → ${dateAt(r.promise)}</p>
 <p>${T('訂購|订购|Ordered')} ${r.ordered} · ${T('預計合計|预计合计|Expected')} ${r.expect} · ${T('未發|未发|Open')} ${r.open} · ${T('在途|在途|In transit')} ${r.road} · ${T('已收|已收|Received')} ${r.done} · ${T('未交|未交|Outstanding')} ${r.ordered-r.done} ${units()}</p>
 ${!created?'':!r.confirmed?`<div class="tools">${btn('confirm')}</div>`:r.done===r.ordered?'':controls(r.expect,r.depart,r.eta,'revise')+(r.open?controls(r.open,r.depart,r.eta,'ship'):'')}
 ${r.lots.map(a=>`<div class="lot"><strong>${esc(r.shipment)} · #${a.id}　${a.qty} ${units()}　${dateAt(a.depart)} → ${dateAt(a.eta)}　${T('未收|未收|Remaining')} ${a.left}</strong>${!a.left?'':`<div data-lot="${a.id}" class="tools action">${label(a,'eta','arrival','date')}${btn('eta')}${a.transit?'':btn('transit')}</div>${a.transit?`<div data-lot="${a.id}" class="tools action">${label({qty:a.left},'qty')}${label({week:a.eta},'week','arrival','date')}${btn('receive')}</div>`:''}`}</div>`).join('')}
 ${m?`<div class="recalc">${T('重算後缺貨週|重算后缺货周|Revised stockout')} ${m.out||'—'}　·　${T('下一單|下一单|Next order')} ${m.date||'—'}　${m.boxes} ${l('boxes')}　${cash(m.cost)}</div>
 ${r.done<r.ordered?`<details ${r.late||r.expect!==r.ordered?'open':''}><summary>${T('延誤應對 · 與準時足量比較|延误应对 · 与准时足量比较|Delay options vs full on-time supply')}</summary>
 ${table([T('方案|方案|Option'),T('承諾週累計缺口|承诺周累计缺口|Gap by promise'),T('40 週缺口|40 周缺口|40-week gap'),T('額外成本|额外成本|Extra cost')],m.options.map(o=>[l(o.kind==='wait'?'stay':o.kind)+' '+esc(o.supplier),num(o.gap,1),num(o.lost,1),cash(o.extra)]))}
 <p>${T('差額含貨值增量、額外運費、持貨及缺貨變化。快運假設早一週，接受缺貨只保留在途。空白表示缺合約或無可執行選項。|差额含货值增量、额外运费、持货及缺货变化。快运假设早一周，接受缺货只保留在途。空白表示缺合同或无可执行选项。|Differences include additional purchases, freight, holding and shortages. Expedite one week. Accept retains only dispatched goods. Dashes mean unavailable.')}</p></details>`:''}`:''}</details>`
}
})()