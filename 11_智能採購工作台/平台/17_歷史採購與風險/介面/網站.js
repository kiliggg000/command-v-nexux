;(()=>{
const primary={
 home:'採購工作台|采购工作台|Buying Desk',replenish:'採購計劃|采购计划|Indent Planning',forecast:'需求預測|需求预测|Demand Forecasting',
 suppliers:'供應商管理|供应商管理|Suppliers',dock:'運輸與裝載計劃|运输与装载计划|Transport & Loading',orders:'採購訂單管理|采购订单管理|Purchase Orders',performance:'成本績效|成本绩效|Cost & Performance'}
const topics={performance:{
 overview:'績效總覽|绩效总览|Performance Overview',cost:'成本改善|成本改善|Cost Improvement',forecast:'預測評價|预测评价|Forecast Evaluation',
 decision:'採購決策評價|采购决策评价|Decision Evaluation',
 risk:'情境與敏感度|情境与敏感度|Scenarios & Sensitivity',learning:'持續改善|持续改善|Continuous Improvement'},
 data:{sources:'資料來源|数据来源|Sources',quality:'資料品質|数据质量|Data quality',assumptions:'業務假設|业务假设|Business assumptions',rules:'規則與驗證|规则与验证|Rules & validation',imports:'匯入與範本|导入与模板|Import & templates'}}
const options={
 cost:{history:'滾動採購比較|滚动采购比较|Rolling comparison',basket:'單批比較|单批比较|Single basket'},
 risk:{profiles:'情境比較|情境比较|Scenarios',basket:'單批試算|单批试算|Shipment costs',abc:'ABC · 盈虧平衡|ABC · 盈亏平衡|ABC · Break-even',sweep:'敏感度分析|敏感度分析|Sensitivity',mc:'Monte Carlo'},
 learning:{reviews:'回測覆核|回测复核|Experiment reviews',insights:'改善建議|改善建议|Actions'}}
const dataLabel='資料管理|数据管理|Data Management'
const stored=k=>JSON.parse(sessionStorage.getItem(k)||'null')
let ctx=stored('workContext')||{}
function patch(x){Object.assign(ctx,x);sessionStorage.setItem('workContext',JSON.stringify(ctx));ribbon()}
function selectSku(sku){
 if(sku!==ctx.sku||!sku){sessionStorage.removeItem('basket07');patch({sku,ids:sku?[sku]:[],order:null,stale:false})}
}
function invalidate(){
 const stale=!!stored('basket07')||ctx.stale
 sessionStorage.removeItem('basket07');patch({stale,order:null})
}
function ribbon(){
 if(!$('focusLine'))return
 const batch=stored('basket07'), s=ctx.sku, a=all?.find(i=>i.sku===s), source=stored('source14')
 const focus=ctx.ids?.length>3?num(ctx.ids.length)+' SKU':ctx.ids?.length>1?ctx.ids.join(', '):s? [s,source?.sku===s?source.supplier:a?.supplier,source?.sku===s?source.coo:a?.coo].filter(Boolean).join(' · '):''
 const slot=['home','replenish'].includes(portal.area)&&$('activeSelection')
 if(slot)$('focusLine').replaceChildren()
 const line=slot||$('focusLine')
 line.innerHTML=(focus?`<span>${T('採購選取|采购选择|Planning selection')}　<b>${esc(focus)}</b></span><button id="release">${T('取消選取|取消选择|Clear selection')} ×</button>`:'')+
 (ctx.stale?`<button onclick="go('dock')">${T('批次已變更，請重算物流|批次已变更，请重算物流|Basket changed · Recalculate loading')} →</button>`:'')+
 (batch&&!ctx.stale&&view!=='history'?`<button onclick="openPerformance()">${T('已選運輸方案|已选运输方案|Shipment plan')} →</button>`:'')
 if($('release'))$('release').onclick=()=>{selectSku('');patch({stale:false,ids:[],order:null});sessionStorage.removeItem('basket07');search='';page=0;portal.reset=true;render()}
}
window.portal={ribbon,batch(ids){
 if(JSON.stringify(ids)!==JSON.stringify(ctx.ids)){sessionStorage.removeItem('basket07');patch({ids,sku:ids.length===1?ids[0]:'',order:null})}
},completed(){sessionStorage.removeItem('basket07');patch({stale:false,order:null})},ctx,patch,select:selectSku,invalidate,stored,topics}
$('lang').insertAdjacentHTML('beforebegin','<time id="localTime"></time><button id="dataNav"></button>')
$('app').insertAdjacentHTML('beforebegin','<div id="subbar"></div><div id="focusLine"></div>')
document.querySelector('.brand').innerHTML='<i></i>PARKnSHOP'
document.documentElement.classList.add('workspaceUI')
portal.loading=()=>`<div class="loadingRows" role="status" aria-label="${T('載入中|加载中|Loading')}"><i></i><i></i><i></i></div>`
portal.toast=message=>{
 $('uiFeedback')?.remove()
 const el=document.createElement('div')
 el.id='uiFeedback';el.setAttribute('role','status');el.textContent=message
 document.body.append(el);setTimeout(()=>el.remove(),3000)
}
window.hkDate=(now=new Date())=>{
 const locale=['zh-HK','zh-CN','en-GB'][lang],zone={timeZone:'Asia/Hong_Kong'}
 const date=new Intl.DateTimeFormat('sv-SE',zone).format(now)
 const th=new Date(date+'T00:00:00Z')
 th.setUTCDate(th.getUTCDate()+4-(th.getUTCDay()||7))
 const y=th.getUTCFullYear(),w=1+Math.floor((th-Date.UTC(y,0,1))/604800000)
 return T('香港|香港|Hong Kong')+'　'+now.toLocaleDateString(locale,{...zone,dateStyle:'full'})+'　ISO '+y+'-W'+String(w).padStart(2,'0')
}
function clock(){
 const el=$('localTime'),now=new Date(),full=hkDate(now)
 let text
 {
  const zone={timeZone:'Asia/Hong_Kong'},w=Number(full.slice(-2))
  const date=now.toLocaleDateString('sv-SE',zone)
  const weekday='日一二三四五六'[new Date(date).getUTCDay()]
  const shortDay=lang===2?now.toLocaleDateString('en-GB',{...zone,weekday:'short'}):T('週|周|')+weekday
  const stamp=date.replaceAll('-','/')
  el.dateTime=date
  el.dataset.short=stamp.slice(5)+' '+shortDay+' · W'+w
  text=stamp+' '+shortDay+' · W'+w
 }
 if(el.textContent!==text){el.textContent=text;el.title=full}
}
setInterval(clock,1000);document.addEventListener('visibilitychange',clock)
function suggest(){
 if(!all?.length)return
 if(!$('skuAZ')){
  const d=document.createElement('datalist');d.id='skuAZ'
  d.innerHTML=all.map(r=>r.sku).sort().map(k=>opt(k,k,null)).join('')
  document.body.append(d)
 }
 document.querySelectorAll('input[name=sku],#term,#find17,#search,#skuSearch').forEach(e=>e.setAttribute('list','skuAZ'))
}
new MutationObserver(suggest).observe($('app'),{childList:true,subtree:true})
nav=()=>{
 suggest()
 const [path,fragmentQuery]=location.hash.slice(1).split('?')
 let [area,sub,part]=path.split('/')
 const params=new URLSearchParams(location.search), id=params.get('experiment')||new URLSearchParams(fragmentQuery).get('experiment')
 if(area==='history'||id&&!(area==='performance'&&['risk','backtest'].includes(sub))){area='performance';sub='backtest'}
 if(sub==='backtest'){area='performance';sub='cost';part='history'}
 if(area==='quality'){area='data';sub='quality'}
 if(area!=='data'&&!Object.hasOwn(primary,area))area='home'
 const section=topics[area]
 if(section&&!Object.hasOwn(section,sub))sub=Object.keys(section)[0]
 if(!section)sub=''
 const parts=options[sub]
 if(parts&&!Object.hasOwn(parts,part))part=Object.keys(parts)[0]
 if(!parts)part=''
 const dest=[area,sub,part].filter(Boolean).join('/')
 if(location.hash!=='#'+dest||id){
  if(id)portal.link=id
  params.delete('experiment')
  history.replaceState(null,'',location.pathname+(params.size?'?'+params:'')+'#'+dest)
 }
 const old=portal.area
 Object.assign(portal,{area,sub,part,changed:old!==area})
 view=area==='data'?(sub==='quality'?'quality':'data'):area==='performance'&&(['overview','cost','risk','learning'].includes(sub)&&!['basket','insights'].includes(part))?'history':area
 document.documentElement.lang=['zh-HK','zh-CN','en'][lang]
 document.title='PARKnSHOP · '+T(section?.[sub]||primary[area])
 document.documentElement.dataset.page=area
 clock()
 const ids={suppliers:'supplierNav',dock:'dockTab',orders:'ordersTab',performance:'perfTab'}
 const short={home:'Buying Desk',forecast:'Forecasting',replenish:'Indent Planning',suppliers:'Suppliers',dock:'Transport',orders:'Purchase Orders',performance:'Performance'}
 const mobile={home:'工作台|工作台|Desk',replenish:'採購計劃|采购计划|Planning',forecast:'需求預測|需求预测|Forecast',suppliers:'供應商|供应商|Suppliers',dock:'運輸裝載|运输装载|Transport',orders:'採購訂單|采购订单|Orders',performance:'成本績效|成本绩效|Performance'}
 const links=(items,active,prefix='')=>Object.entries(items).map(([key,value])=>`<button id="${prefix&&key==='forecast'?'eval-forecast':ids[key]||'nav-'+key}" data-route="${prefix+key}" class="${key===active?'on':''}" ${key===active?'aria-current="page"':''} onclick="go('${prefix+key}')" aria-label="${T(value)}">${prefix?T(value):`<span class="fullName">${T(value)}</span><span class="abbrev">${lang===2?short[key]:T(value)}</span><span class="mobileName">${T(mobile[key])}</span>`}</button>`).join('')
 $('nav').innerHTML=links(primary,area)
 $('dataNav').textContent=T(dataLabel);$('dataNav').className=area==='data'?'on':'';$('dataNav').onclick=()=>go('data/sources')
 $('dataNav').title=T(dataLabel)
 $('dataNav').ariaLabel=T(dataLabel)
 $('dataNav').innerHTML=`<svg aria-hidden="true" viewBox="0 0 24 24"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/></svg><span>${T(dataLabel)}</span>`
 $('subbar').innerHTML=section?`<div class="sections">${links(section,sub,area+'/')}</div>`+(parts?`<div class="segments">${links(parts,part,area+'/'+sub+'/')}</div>`:''):''
 ribbon()
 if(view==='forecast'&&old!==area&&ctx.sku){search=ctx.sku;page=0;dept='';filter='all'}
}

const rows=(titles,values)=>table(titles.map(T),values.map(a=>a.map(v=>esc(v))))
portal.data=async()=>{
 const el=$('app')
 el.innerHTML='<div id="management">…</div>'
 const node=$('management')
 const res=await fetch('/study',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"op":"init"}'})
 const d=await res.json()
 if(!node.isConnected)return
 const cfg=stored('buyer-config')||d.buy, profile=stored('historyParameters')||{...d.defaults,rule:'both'}
 const missing=T('未接入|未接入|Unavailable'),source=T('原始檔|原始文件|Workbook'),team=T('團隊假設|团队假设|Team assumption'),sim=T('模擬參數|模拟参数|Simulation input')
 const guide='採購計劃|采购计划|Planning',cost='成本|成本|Costs',dock='物流|物流|Logistics',vendor=primary.suppliers
 let html=header(T(topics.data[portal.sub]))
 if(portal.sub==='sources'){
 const list=[
 ['銷量|销量|Sales',q.valid,0,primary.forecast,'銷量或受缺貨限制|销量或受缺货限制|Sales may be constrained'],
 ['公司預測|公司预测|Company forecast',d.company,0,primary.forecast,'生成時間待核|生成时间待核|Issue time unverified'],
 ['Item Master',q.fields[1].rows,1,vendor,'主檔供應商不等於核准替代來源|主档供应商不等于核准替代来源|No alternate approval implied'],
 ['MOQ Sample',q.fields[2].rows,2,dock,T('已匹配箱規及容量|已匹配箱规及容量|Pack and capacity matched')+' · '+q.mapped+' SKU'],
 ['DC 可用庫存|DC 可用库存|DC stock',null,null,guide,'無法核實缺口|无法核实缺口|Gap unverified'],
 ['未完成採購單|未完成采购单|Open POs',null,null,guide,'待收量未知|待收量未知|Open balance unknown'],
 ['在途訂單|在途订单|In transit',null,null,primary.orders,'需批次及到貨日|需批次及到货日|Need lots and ETAs'],
 ['供應商績效|供应商绩效|Supplier history',null,null,vendor,'無法核實準時率|无法核实准时率|On-time rate unknown'],
 ['採購報價|采购报价|Quotes',null,null,cost,'未有有效期及幣種|缺少有效期及币种|Need validity and currency'],
 ['運費|运费|Freight',null,null,cost,'無法核實節省|无法核实节省|Savings unverified'],
 ['紙箱及托盤|纸箱及托盘|Cartons & pallets',null,null,dock,'實際擺位未核實|实际摆位未核实|Physical fit unverified'],
 ['實際採購決定|实际采购决定|Buyer decisions',null,null,primary.performance,'無法評價決策一致率|无法评价决策一致率|Agreement unscored']]
 html+=`<section class="panel"><p>2025 · ${num(d.counts.item_master)} SKU · ${num(d.counts.supplier)} ${T(vendor)} · ${T('只統計原檔實際接入資料，排除模擬單。|只统计原文件接入数据，排除模拟单。|Source records only. Simulation orders excluded.')}</p>`+
 rows(['資料|数据|Dataset','狀態|状态|Status','來源|来源|Source','更新|更新|Updated','記錄|记录|Records','用途|用途|Used by','限制|限制|Limit'],list.map(([n,a,i,m,l])=>[T(n),a==null?missing:T('已接入|已接入|Connected'),a==null?'—':q.fields[i].sheet,a==null?'—':q.modified.slice(0,10),num(a),T(m),T(l)]))+'</section>'
 }
 if(portal.sub==='assumptions'){
 const live=stored('basket07')?.params
 const ruleName=k=>T(({cap:'容量上限|容量上限|Capacity',min:'最低訂量|最低订量|MOQ',both:'容量及最低訂量|容量及最低订量|Capacity + MOQ'})[k]||'—')
 html+=`<section class="panel"><p>${T('公司已確認規則尚待提供。歷史欄沿用最近載入的實驗，與本週採購分開。|公司已确认规则尚待提供。历史栏沿用最近载入的实验，与本周采购分开。|Confirmed company rules pending. Last loaded experiment shown separately from current planning.')}</p>`+
 rows(['規則|规则|Rule','來源|来源|Basis',primary.replenish,topics.performance.backtest],[
 ['預測提前期|预测提前期|Forecast horizon',team,'1 W + LT','1 W'],
 ['同供應商及產地混櫃|同供应商及产地混柜|Same supplier + COO',team,T('必要條件，另核對路線與運期|必要条件，另核对路线与运期|Required. Check route and timing too.'),T('D 同供應商及產地|D 同供应商及产地|D · same supplier & COO')],
 ['安全庫存|安全库存|Safety stock',team,[T('統計安全庫存法|统计安全库存法|Statistical buffer'),T('覆蓋週數法|覆盖周数法|Weeks of cover'),T('保守壓力測試|保守压力测试|Stress test')][cfg.policy],profile.safety+' W'],
 ['SKU · MOQ / MOV',sim,cfg.itemQ+' / HK$'+cfg.itemV,profile.moq+' / HK$'+profile.mov],
 ['PO · MOQ / MOV',sim,cfg.supQ+' / HK$'+cfg.supV,profile.supQ+' / HK$'+profile.supV],
 ['BAEFAA 900',T('採購設定，待公司核實|采购设置，待公司核实|Planning assumption, unverified'), ruleName('both'),ruleName(profile.rule)],
 ['服務目標|服务目标|Service target',sim,cfg.service+'%',profile.service+'%'],
 ['延誤概率|延误概率|Delay probability',sim,'—',profile.prob+'%'],
 ['缺貨 HKD|缺货 HKD|Shortage HKD',sim,live?.loss??'—',profile.loss],
 ['20ft HKD',sim,live?.fleet[0].fee??cfg.freight,profile.freight],
 ['持貨 HKD / 件週|持货 HKD / 件周|Holding HKD / unit-week',sim,cfg.carry,profile.hold],
 ['包裝及旋轉|包装及旋转|Packing & rotation',missing,live?.lines.map(x=>x.sku+' '+x.rotate).join(', ')||'—',T('僅估算容量|仅估算容量|Capacity only')]].map(([k,...v])=>[T(k),...v]))+
 `<div class="tools"><button onclick="go('replenish')">${T(primary.replenish)}</button><button onclick="go('performance/backtest')">${T(options.cost.history)}</button></div></section>`
 }
 node.innerHTML=html
 if(portal.sub==='rules'){
 node.innerHTML+=`<section class="panel"><h2>MOQ / MOV</h2><p>${T('預覽與版本存檔，不自動套用。|预览与版本存档，不自动套用。|Review snapshots only. No automatic changes.')} BAEFAA · Blueprint MOQ 900 / Excel MOQ Sample · 20ft 900</p>
 <div class="tools"><input type="file" id="rulefile" accept=".csv"><button id="readRules">${T('讀取 CSV 或原表|读取 CSV 或原表|Preview CSV or original workbook')}</button><input id="ruleNote" placeholder="${T('複核備註|复核备注|Review note')}"><button id="ruleSave" disabled>${T('存檔|存档|Archive')}</button></div><div id="ruleHistory"></div><div id="ruleList"></div></section>
 <section class="panel"><h2>${T('測試期預測命中率|测试期预测命中率|Held-out coverage')}</h2>± <input id="ruleBand" type="number" value="20" min="0" max="99"> % <button id="testBand">${T('計算|计算|Calculate')}</button><p>${T('第 33–52 週，實銷落入預測值 ± 指定百分比即命中。WAPE 越低越好。LightGBM 僅供比較，使用前 32 週訓練。公司預測時間待核。|第 33–52 周，实销落入预测值 ± 指定百分比即命中。WAPE 越低越好。LightGBM 仅供比较，使用前 32 周训练。公司预测时间待核。|Weeks 33–52. Hit if sales fall within the forecast band. Lower WAPE is better. LightGBM trained on weeks 1–32 for comparison only. Company forecast timestamps unverified.')}</p><div id="bandResult"></div></section>`
 const call=async(op,b={})=>{let r=await fetch('/rules',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,...b})});if(!r.ok)throw Error();return r.json()}
 const safe=fn=>async()=>{try{await fn()}catch{alert(T('請檢查檔案與輸入|请检查文件与输入|Check file and inputs'))}}
 function display(r){
 $('ruleList').innerHTML=`<p>${r.blocks} ${T('區塊|区块|blocks')} · ${r.rules.length} ${T('待確認|待确认|pending')} · ${r.issues.length} ${T('異常|异常|issues')}</p><div style="overflow:auto;max-height:380px">`+rows(['SKU','Supplier','COO','Brand','Rule','Scope','Value','Unit','Source','Row'],r.rules.map(v=>[v.sku,v.supplier,v.coo,v.brand,v.rule_type,v.scope_type,v.value,v.unit,v.source_sheet,v.source_row]))+'</div><pre style="white-space:pre-wrap">'+esc(JSON.stringify(r.issues.slice(0,20)))+'</pre>'
 }
 async function historyList(){
 const list=await call('history')
 $('ruleHistory').innerHTML=list.map(([id,date,note])=>`<button data-snap="${id}">v${id} · ${esc(note)} · ${esc(date)}</button>`).join('')
 node.querySelectorAll('[data-snap]').forEach(b=>b.onclick=safe(async()=>{$('ruleSave').disabled=true;display(await call('read',{id:+b.dataset.snap}))}))
 }
 $('rulefile').onchange=()=>{$('ruleSave').disabled=true}
 $('readRules').onclick=safe(async()=>{
 const file=$('rulefile').files[0]
 if(file&&(!file.size||file.size>100000))throw Error()
 const text=file?await file.text():''
 const r=await call('preview',{text});display(r)
 $('ruleSave').disabled=!r.rules.length
 $('ruleSave').onclick=safe(async()=>{await call('save',{source:r.source,text,note:$('ruleNote').value});await historyList()})
 })
 $('testBand').onclick=safe(async()=>{const r=await call('band',{band:+$('ruleBand').value});$('bandResult').innerHTML=rows(['Model','WAPE %', 'Hit % · n='+r.n],Object.entries(r.rates).map(([k,v])=>[k,num(r.wape[k],2),num(v,2)]))})
 await safe(historyList)()
 }

 if(portal.sub==='imports'){
 node.insertAdjacentHTML('beforeend',`<section class="panel"><h2>CSV · ${T('只作預檢|仅作预检|Preview only')}</h2><p>${T('檢查欄名、SKU、重複及格式，不寫入業務資料。日期使用 YYYY-MM-DD，請分批上載。|检查字段、SKU、重复及格式，不写入业务数据。日期使用 YYYY-MM-DD，请分批上传。|Check headers, SKUs, duplicates and formats. No writes. Use YYYY-MM-DD and small batches.')} · UTF-8 ≤ 100 KB</p><div class="tools"><select id="kind">${Object.keys(d.templates).map((k,i)=>opt(k,T(['庫存|库存|Stock','到貨|到货|Inbound','報價|报价|Quotes','包裝|包装|Packing'][i]),'stock')).join('')}</select><a class="btn" id="template">${T('下載範本|下载模板|Download template')} ↓</a><input type="file" accept=".csv" id="upload"></div><p id="preview"></p></section>`)
 const kind=$('kind'),out=$('preview'),file=$('upload')
 kind.onchange=()=>{file.value='';out.textContent='';$('template').download=kind.value+'.csv';$('template').href='data:text/csv;charset=utf8,'+encodeURIComponent('\uFEFF'+d.templates[kind.value].join(',')+'\r\n')}
 kind.onchange()
 file.onchange=async()=>{const pick=file.files[0];if(!pick)return
 try{if(pick.size>100000)throw Error()
 const a=await fetch('/study',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op:'preview',kind:kind.value,text:await pick.text()})})
 if(!a.ok)throw Error()
 const z=await a.json()
 if(pick===file.files[0])out.textContent=T('異常行|异常行|Invalid rows')+' '+z.issues.length+' / '+z.count+' · '+z.issues.slice(0,25).join(' · ')
 }catch{out.textContent=T('請檢查欄名、檔案大小及內容|请检查字段、文件大小及内容|Check headers, file size and contents')}}
 }
}
})()
