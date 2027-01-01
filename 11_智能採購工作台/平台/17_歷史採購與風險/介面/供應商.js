;(()=>{
const previous=dashboard,previousNav=nav
const label=()=>T('供應商分析|供应商分析|Suppliers')
const settings=()=>JSON.parse(sessionStorage.getItem('buyer-config')||'{}')
let country='',directory,chosen='',lookup='',sku='',mode='master',drafts=[],results=[],period={start:'2025-01-01',end:'2025-12-31',asof:'2025-12-31'},seq=0,active=0
const unavailable=()=>T('待接入|待接入|Data Unavailable'),money=v=>v==null?'—':'HK$'+num(v,2)
const issue=window.sourceIssue=k=>T(({minimum:'未達 MOQ 或 MOV|未达 MOQ 或 MOV|MOQ or MOV unmet',calendar:'不符訂購日曆|不符订购日历|Off calendar',capacity:'超出供應上限|超出供应上限|Over capacity',contract:'不符已約定周期|不符已约定周期|Contract cycle conflict'})[k]||k)
const warning=err=>T('資料或參數有誤，請核對後再試。|数据或参数有误，请核对后重试。|Check the inputs and try again.')
async function call(op,args={}){
 const res=await fetch('/buyer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({business:true,op,config:settings(),source:JSON.parse(sessionStorage.getItem("source14")||"null"),...args})})
 if(!res.ok)throw Error(res.status)
 return res.json()
}
window.openSources=k=>{portal.select(k);sku=k;mode='compare';drafts=[];results=[];lookup='';go('suppliers')}
window.linkSources=(q,focus)=>{
 if(!q)return
 $('quoteLink').innerHTML=`<div class="row sourced"><strong>${T('獨立來源試算|独立来源试算|Standalone source trial')} · ${esc(q.sku)} → ${esc(q.supplier)} · ${q.review} ${weeks()}</strong><div class="tools"><button id="inspectQuote">${T('查看商品|查看商品|Find SKU')}</button><button id="clearQuote">${T('還原原有情境|还原原有情境|Restore scenario')}</button></div></div>`
 $('inspectQuote').onclick=focus
 $('clearQuote').onclick=()=>{portal.invalidate();sessionStorage.removeItem('source14');sessionStorage.removeItem('focus14');dashboard()}
}
dashboard=async()=>{
 if(view!=='suppliers')return previous()
 if(portal.ctx.sku&&portal.ctx.sku!==sku){sku=portal.ctx.sku;lookup='';results=[];drafts=[]}
 const token=++seq
 $('app').innerHTML='<div id="supply">'+portal.loading()+'</div>'
 try{
 directory=(await call('directory')).items
 if(token!==seq||!$('supply'))return
 if(sku)chosen=Object.keys(directory).find(k=>directory[k].items.some(r=>r.sku===sku))||chosen
 if(!chosen)chosen=Object.keys(directory).find(k=>directory[k].items.length)
 $('supply').innerHTML=`<div class="row"><div><div class="kicker">PARKnSHOP　·　ITEM MASTER</div><h1>${T('供應商管理|供应商管理|Supplier management')}</h1></div>
 <div class="tools"><button id="master" class="${mode==='master'?'primary':''}">${T('主表及績效|主表及绩效|Directory & performance')}</button><button id="sim" class="${mode==='compare'?'primary':''}">${T('來源及周期試算|来源及周期试算|Source & cycle scenarios')}</button></div></div>
 <div class="supplyFrame"><aside class="panel"><h3>${T('供應商主表|供应商主表|Suppliers')} <small id="matches"></small></h3><select id="country">${opt('',T('所有產地|所有产地|All origins'),country)}${[...new Set(Object.values(directory).flatMap(g=>g.items.map(x=>x.coo)))].sort().map(k=>opt(k,k,country)).join('')}</select><input id="lookup"  type="search" placeholder="${T('供應商、SKU、產地|供应商、SKU、产地|Supplier, SKU, COO')}" value="${esc(lookup)}"><small class="byOrigin">${T("產地及供應商按 A–Z 排列|产地及供应商按 A–Z 排列|Origin and supplier A–Z")}</small><div id="directory"></div></aside><div id="report"></div></div>`
 $('country').onchange=e=>{country=e.target.value;filterDirectory()}
 $('lookup').oninput=e=>{lookup=e.target.value;filterDirectory()}
 $('master').onclick=()=>{mode='master';dashboard()}
 $('sim').onclick=()=>{mode='compare';dashboard()}
 filterDirectory();await report()
 }catch(e){if($('supply'))$('supply').textContent=warning(e)}
}
function items(k){
 const term=lookup.trim().toLowerCase()
 const r=directory[k]
 return [k,r.name].join(' ').toLowerCase().includes(term)?r.items:r.items.filter(x=>(x.sku+' '+x.coo).toLowerCase().includes(term))
}
function filterDirectory(){
 const origins=[...new Set(Object.values(directory).flatMap(g=>g.items.map(x=>x.coo)))].sort()
 const groups=[]
 for(const [id,{items:rows}] of Object.entries(directory)){
  for(const coo of new Set(items(id).map(x=>x.coo))){
   if(country&&country!==coo)continue
   groups.push({id,coo,n:rows.filter(x=>x.coo===coo).length,total:rows.length})
  }
 }
 groups.sort((a,b)=>a.coo.localeCompare(b.coo,'en')||a.id.localeCompare(b.id,'en'))
 $('matches').textContent=new Set(groups.map(g=>g.id)).size
 $('directory').innerHTML=groups.map(({id,coo,n,total},i)=>`${groups[i-1]?.coo!==coo?'<h4 style="--origin-hue:'+((211+origins.indexOf(coo)*137)%360)+'">'+esc(coo)+'</h4>':''}<button data-sid="${esc(id)}" data-coo="${esc(coo)}" data-n="${n}" class="${chosen===id&&directory[id].items.some(r=>r.sku===sku&&r.coo===coo)?'picked':''}"><strong>${esc(id)}</strong>　${n} SKU ${total===n?'':T('總計|总计|Total')+' '+total}</button>`).join('')||T('找不到相符供應商|找不到匹配的供应商|No suppliers found')
 $('directory').querySelectorAll('button').forEach(b=>b.onclick=()=>{
 chosen=b.dataset.sid;sku=items(chosen).find(r=>r.coo===b.dataset.coo)?.sku||'';portal.select(sku);drafts=[];results=[];filterDirectory();report().catch(e=>{$('report').textContent=warning(e)})
 })
}
async function report(){
 const group=directory[chosen].items
 const row=group.find(r=>r.sku===sku)||group[0]
 sku=row?.sku||'';filterDirectory()
 const id=++seq
 $('report').innerHTML=`<section class="panel"><div class="row"><h2>${esc(chosen)}　<small>${group.length} SKU</small></h2>
 <select id="chooseSku">${group.map(r=>opt(r.sku,'SKU '+r.sku+'　'+T('產地|产地|Origin')+' '+r.coo+'　'+T('標準交期|标准交期|Lead')+' '+r.days+T(' 日| 天| days'),sku)).join('')}</select></div>
 <p>${T('商品主表交期以日計。主表對應不等於核准替代來源。|商品主表交期以天计。主表对应不等于核准替代来源。|Item Master lead times in days. A listing does not confirm alternate sourcing approval.')}</p><div id="sources"></div></section><div id="body14"></div>`
 $('chooseSku').onchange=e=>{sku=e.target.value;portal.select(sku);filterDirectory();drafts=[];results=[];report().catch(()=>{})}
 let data=sku?await call('quotes',{sku}):null
 if(id!==seq||!$('body14'))return
 if(data){
 $('sources').innerHTML=`<p>${T('已核准來源|已核准来源|Approved sources')}　${data.approved.map(q=>esc(q.supplier)+' · '+esc(q.coo)).join('，')||unavailable()}</p>`
 }
 if(mode==='master')return historyPanel()
 if(!data||data.item.dc==null){
 $('body14').innerHTML=`<div class="context">${T('請選擇有預測的商品，並在採購首頁開啟混合模擬。|请选择有预测的商品，并在采购首页开启混合模拟。|Choose a forecastable item and enable mixed simulation on the procurement page.')}</div>`;return
 }
 editor(data)
}
function historyPanel(){
 const fields={start:'承諾日起|承诺日起|Promised from',end:'承諾日止|承诺日止|Promised to',asof:'統計截至|统计截至|Known by'}
 $('body14').innerHTML=`<section class="panel"><h2>${T('歷史績效 · 全部商品|历史绩效 · 全部商品|Performance · all supplier SKUs')}</h2>
 <form id="period" class="tools spaced">${Object.keys(fields).map(k=>`<label>${T(fields[k])}<input required type="date" name="${k}" value="${period[k]}"></label>`).join('')}<button class="primary">${T('更新|更新|Update')}</button></form><div id="measures"></div></section>`
 $('period').onsubmit=e=>{e.preventDefault();period=Object.fromEntries(new FormData(e.target));metrics()}
 return metrics()
}
async function metrics(){
 const id=++seq;const el=$('measures');el.innerHTML=portal.loading()
 try{
 const x=await call('performance',{supplier:chosen,...period})
 if(id!==seq||!el.isConnected)return
 let val=(v,isPct=false)=>v==null?unavailable():isPct?num(v*100,2)+'%':num(v,2)
 const costs=Object.entries(x.purchases)
 let rows=[
 [T('平均交貨日數|平均交货天数|Mean lead days'),val(x.lead),x.completed+' '+T('張已收齊訂單|张已收齐订单|complete POs')],
 [T('交期標準差（日）|交期标准差（天）|Lead SD · days'),val(x.sd),x.completed+' '+T('張 · 至少兩張|张 · 至少两张|POs · min 2')],
 [T('準時率|准时率|On time'),val(x.ontime,true),x.otCount+' / '+x.orders+' PO'],
 [T('交付率|交付率|Fill rate'),val(x.fill,true),num(x.filled)+' / '+num(x.ordered)+' '+units()],
 ['OTIF',val(x.otif,true),x.fullCount+' / '+x.orders+' PO'],
 [T('平均採購單價|平均采购单价|Mean purchase price'),costs.map(([k,v])=>esc(k)+' '+num(v.cost,3)).join('<br>')||unavailable(),costs.map(([k,v])=>esc(k)+' '+num(v.amount,2)+' ÷ '+num(v.units)).join('<br>')||'—']]
 if(!x.orders)rows.forEach(row=>row[2]='—')
 const days=directory[chosen].items.map(r=>r.days).filter(n=>Number.isFinite(n))
 el.innerHTML=`<div class="context">${T('標準交期|标准交期|Standard lead')} ${days.length?Math.min(...days)+'–'+Math.max(...days):'—'} ${T('日|天|days')}　${x.orders?T('準時足量交付|准时足量交付|On time and in full')+' '+val(x.otif,true)+'　'+T('未足量或延遲訂單|未足量或延迟订单|Late or incomplete POs')+' '+(x.orders-x.fullCount)+'　'+(x.orders>x.fullCount?T('核對短交與交期|核对短交与交期|Review shortages and delays'):T('按現有條款覆核|按现有条款复核|Review existing terms')):T('需補交付紀錄才可評估供應風險。|需补交付记录才可评估供应风险。|Delivery history needed to assess risk.')}${x.orders?'':` ${T('模擬訂單不計入績效。|模拟订单不计入绩效。|Simulated POs excluded.')}`}</div>
 ${table([T('指標|指标|Metric'),T('結果|结果|Result'),T('樣本或分子及分母|样本或分子和分母|Sample or ratio')],rows)}
 <p>${T('全單取消|全单取消|Cancelled')} ${x.cancelled} · ${T('未到期|未到期|Not due')} ${x.future} · ${T('缺價件數|缺价件数|Unpriced units')} ${x.unpriced}</p>
 <details><summary>${T('統計口徑（待公司確認）|统计口径（待公司确认）|Definitions · pending confirmation')}</summary>
 <p>${T('按整單最後承諾日分期。扣除截至統計日已取消數量，排除全單取消及未到期單。交期從下單到收齊，波動用樣本標準差。每行都在各自承諾日前或當日有收貨才算準時，全部足量才計 OTIF。交付率按行累計並以淨訂量封頂。單價按有金額的實收件數加權，分幣種。|按整单最后承诺日分期。扣除截至统计日已取消数量，排除全单取消及未到期单。交期从下单到收齐，波动用样本标准差。每行都在各自承诺日前或当天有收货才算准时，全部足量才计 OTIF。交付率按行累计并以净订量封顶。单价按有金额的实收件数加权，分币种。|Cohort by last active promise. Net dated cancellations, exclude cancelled and future orders. Lead to completion, sample SD. Every line needs a receipt by its own due date for on-time, and full delivery by then for OTIF. Fill capped per line. Price weighted by priced receipts per currency.')}</p></details>`
 const definition=el.querySelector('details p')
 if(definition){
 const parts=definition.innerText.split(/。|\. /).filter(Boolean)
 definition.replaceWith(Object.assign(document.createElement('ul'),{innerHTML:parts.map(part=>'<li>'+esc(part)+'</li>').join('')}))
 }
 if(x.orders&&x.otif!=null){
 el.firstElementChild.insertAdjacentHTML('afterend',`<div class="tools"><label>${T('自訂準時足量率目標|自定义准时足量率目标|Your OTIF target')} %<input type="number" id="otifTarget" min="0" max="100" step="0.01"></label><span id="otifCheck"></span></div>`)
 const target=$('otifTarget')
 target.value=sessionStorage.getItem('otifTarget')||''
 target.oninput=()=>{
 const valid=target.value&&target.checkValidity()
 $('otifCheck').textContent=!valid?'':x.otif*100>=+target.value?T('達標，按現有條款覆核|达标，按现有条款复核|Target met. Review current terms.'):T('低於目標，跟進逾期及短交|低于目标，跟进逾期及短交|Below target. Check late and short shipments.')
 if(valid||!target.value)sessionStorage.setItem('otifTarget',target.value)
 }
 target.oninput()
 }
 }catch(e){el.textContent=warning(e)}
}
const fieldNames={
 supplier:'供應商代碼|供应商代码|Supplier ID',coo:'產地|产地|COO',days:'交期（日）|交期（天）|Lead days',pack:'每箱件數|每箱件数|Units per case',price:'每件貨價|每件货价|Unit price',currency:'幣種|币种|Currency',fx:'每單位兌港元|每单位兑港元|HKD per currency unit',moq:'最低箱數|最低箱数|MOQ · cases',mov:'最低金額（原幣）|最低金额（原币）|MOV · local currency',freight:'每車運費（港元）|每车运费（港元）|HKD per load',capacity:'每單上限（箱）|每单上限（箱）|Capacity · cases per PO',review:'覆核周期（週）|复核周期（周）|Review weeks',calendar:'可下單間隔（週）|可下单间隔（周）|Order interval · weeks'}
const sourceName=q=>T(({master:'主表來源|主表来源|Master',approved:'已核准|已核准|Approved',test:'純假設|纯假设|Hypothetical'})[q.kind])
function editor(data){
 const r=data.item,c=data.settings
 if(drafts.length&&drafts[0].settingsKey!==JSON.stringify(c)){drafts=[];results=[]}
 if(!drafts.length||drafts[0].sku!==sku){
 let initial={sku,settingsKey:JSON.stringify(c),kind:'master',supplier:r.supplier,coo:r.coo,days:r.days,pack:r.pack,price:c.price,currency:'HKD',fx:1,moq:c.supQ,mov:c.supV,freight:c.freight,capacity:null,review:c.review,calendar:1}
 drafts=[initial,...data.approved.map(a=>({...initial,...Object.fromEntries(Object.entries(a).filter(([,v])=>v!=null)),kind:'approved',fx:a.currency&&a.currency!=='HKD'?a.fx:1}))]
 active=0;results=[]
 }
 $('body14').innerHTML=`<div class="context"><b>${T('獨立模擬 · 不計入歷史績效|独立模拟 · 不计入历史绩效|Scenario only · excluded from performance')}</b><br>${T('沿用採購首頁的模擬庫存、在途及費率。只比較同一商品，獨立付運。加上 SIM 來源只供試算，不授予採購資格。|沿用采购首页的模拟库存、在途及费率。只比较同一商品，独立发运。添加 SIM 来源只供试算，不授予采购资格。|Uses simulated stock, pipeline and rates. Same SKU and dedicated shipments. SIM sources are never approved.')}</div>
 <section class="panel"><div class="row"><h2>${esc(sku)}　<small>DC ${num(r.dc)} · ${T('在途|在途|Transit')} ${num(r.git)}</small></h2>
 <button id="addSource" ${drafts.length>=20?'disabled':''}>＋ ${T('新增假設來源|新增假设来源|Add hypothetical source')}</button></div>
 <div id="tabs14" class="tools spaced"></div><form id="terms"></form><div id="validation14"></div></section>
 <div id="compare14"></div>`
 function paint(){
 const q=drafts[active]
 const actual=q.kind==='approved'?data.approved.find(a=>a.supplier===q.supplier&&a.coo===q.coo):null
 $('tabs14').innerHTML=drafts.map((o,i)=>`<button class="${i===active?'primary':''}">${esc(o.supplier)} · ${sourceName(o)}</button>`).join('')
 ;[...$('tabs14').children].forEach((el,i)=>el.onclick=()=>{active=i;paint()})
 $('terms').innerHTML=`<div class="fields">${Object.keys(fieldNames).map(k=>{
 const fixed=(q.kind==='master'&&(['supplier','coo','days'].includes(k)||k==='pack'&&r.verified))||(actual&&actual[k]!=null&&k!=='review')
 const text=['supplier','coo','currency'].includes(k)
 return `<label>${T(fieldNames[k])}<input name="${k}" ${fixed?'readonly':''} ${text?'type="text" maxlength="65"':'type="number" min="0" step="any"'} ${k!=='capacity'?'required':''} value="${esc(q[k])}" placeholder="${k==='capacity'?unavailable():''}" ></label>`
 }).join('')}</div>
 <p>${T('灰底為固定資料，其餘為試算值。未知產能留空。每逢情境首週起按指定間隔的週一下單。外幣須提供匯率。|灰底为固定数据，其余为试算值。未知产能留空。每逢情境首周起按指定间隔的周一下单。外币须提供汇率。|Grey fields are fixed. Other values are assumptions. Leave unknown capacity blank. Order Mondays from week one at the stated interval. Enter FX for foreign currencies.')}</p>
 <div class="tools spaced"><button class="primary" id="compareBtn">${T('比較總成本及周期|比较总成本及周期|Compare cost and cycles')}</button>
 ${q.kind==='test'?`<button type="button" id="drop">${T('移除假設|移除假设|Remove trial')}</button>`:''}</div>`
 if($('drop'))$('drop').onclick=()=>{drafts.splice(active,1);active=0;results=[];editor(data)}
 $('terms').oninput=e=>{
 const el=e.target
 ++seq; q[el.name]=el.type==='number'?(el.value===''?null:+el.value):el.value.trim()
 if(el.name==='currency'){q.fx=q.currency==='HKD'?1:null;$('terms').elements.fx.value=q.fx??''}
 results=[];$('compare14').innerHTML='';$('validation14').textContent=''
 }
 $('terms').onsubmit=async e=>{
 e.preventDefault()
 const token=++seq
 if(new Set(drafts.map(q=>[q.kind,q.supplier,q.coo].join('/'))).size!==drafts.length){
 $('validation14').textContent=T('請用不同的假設代碼|请用不同的假设代码|Choose distinct trial IDs');return
 }
 try{
 let res=await call('compare',{sku,quotes:drafts,period})
 if(token!==seq)return
 $('validation14').textContent='';results=res.results;showResults();$('compare14').scrollIntoView({block:'start'})
 }catch(err){$('validation14').textContent=T('請核對每個來源。SIM- 後接英數代碼，幣種用三位大寫，周期 1–8 週，交期 1–161 日。|请核对每个来源。SIM- 后接英数代码，币种用三位大写，周期 1–8 周，交期 1–161 天。|Check each source. Use SIM- plus an ID, three uppercase currency letters, cycles 1–8 weeks and lead 1–161 days.')}
 }
 }
 $('addSource').onclick=()=>{
 let next=drafts.length+1
 while(drafts.some(q=>q.supplier==='SIM-'+next))next++
 drafts.push({...drafts[0],kind:'test',supplier:'SIM-'+next,capacity:null})
 active=drafts.length-1;results=[];editor(data)
 }
 paint();if(results.length)showResults()
}
function showResults(){
 const asPct=x=>x==null?'—':num(x*100,1)+'%'
 const title=T('40 週補貨比較|40 周补货比较|40-week replenishment')
 const rank=T('達標最低成本|达标最低成本|Lowest qualifying cost')
 const list=results.map((x,i)=>{
 let q=x.quote,a=x.selected,h=x.performance
 return `<div class="option14 ${i===0&&x.eligible?'winner':''}">
 <div class="row"><strong>${esc(q.supplier)} · ${esc(q.coo)}　<small>${sourceName(q)} · ${q.days} ${T('日|天|days')} · ${q.review} ${weeks()}</small></strong><b>${money(a.total)}</b></div>
 <div class="break14">
 ${[[T('單價|单价|Unit'),money(x.unit)],['MOQ · MOV',num(q.moq)+' · '+esc(q.currency)+' '+num(q.mov,2)],[T('貨值|货值|Goods'),money(a.goods)],[T('運費|运费|Freight'),money(a.freight)],[T('持貨|持货|Holding'),money(a.hold)],[T('安全量|安全量|Buffer'),num(a.ss)],[T('滿足率|满足率|Fill'),asPct(a.service)],[T('遲一週缺口|迟一周缺口|Late unmet'),num(a.late,1)]].map(([l,v])=>`<div><small>${l}</small><b>${v}</b></div>`).join('')}
 </div><div class="row"><span>${a.issues.map(issue).join(' · ')||(!x.eligible?T('服務未達標或需求不足|服务未达标或需求不足|Below target or no demand'):i===0?rank:T('達標|达标|Qualified'))} ${q.capacity==null?' · '+T('產能待核|产能待核|Capacity unknown'):''}</span>
 <button data-use="${i}" ${x.first.issues.length||a.issues.length?'disabled':''}>${T('帶入補貨試算|带入补货试算|Apply to replenishment')}</button></div>
 <p>${T('歷史準時率|历史准时率|Historical on time')} · ${h?.orders?asPct(h.ontime)+' · OTIF '+asPct(h.otif)+' · n='+h.orders+' · '+h.start+' — '+h.end:unavailable()}</p>
 <p>${T('首單|首单|First order')}　${x.first.date||'—'} · ${num(x.first.boxes)} ${T('箱|箱|cases')} · ${money(x.first.cost)}　${T('期末餘量|期末余量|Ending stock')} ${num(a.ending,1)}</p></div>`
 }).join('')
 $('compare14').innerHTML=`<section class="panel"><h2>${title}</h2><p>${T('以滿足率達標且符合已知限制的最低成本優先。未計缺貨罰款，延誤是假設每批遲一週。首單按單次補貨估算。|以满足率达标且符合已知限制的最低成本优先。未计缺货罚款，延误是假设每批迟一周。首单按单次补货估算。|Lowest cost subject to fill target and known rules. No shortage penalty. Stress assumes each load is one week late. First-order cost models a single order.')} · ${results[0].target}%</p>
 ${list}</section><section class="panel"><div class="row"><h2>${T('覆核周期及敏感度|复核周期及敏感度|Review cycles & sensitivity')}</h2><select id="analysis14">${results.map((x,i)=>opt(i,x.quote.supplier+' · '+sourceName(x.quote),0)).join('')}</select></div><div id="cycles14"></div></section>`
 $('compare14').querySelectorAll('[data-use]').forEach(b=>b.onclick=()=>{
 const q=results[b.dataset.use].quote
 portal.select(sku);portal.invalidate();sessionStorage.setItem('source14',JSON.stringify(q));sessionStorage.setItem('focus14','1');go('replenish')
 })
 function show(){
 const x=results[+$('analysis14').value]
 const rows=x.cycles.map(a=>{
 const row=[a.review,a.count,money(a.freight),money(a.hold),money(a.total),asPct(a.service),num(a.late,1),a.issues.map(issue).join(' · ')||'—']
 row.chosen=x.best===a.review;return row
 })
 $('cycles14').innerHTML=`<p>${x.best?T('試算建議每 |试算建议每 |Modelled interval · ')+x.best+' '+weeks():T('沒有符合全部已知限制及目標的周期|没有符合全部已知限制及目标的周期|No interval meets all known rules and target')}</p>
 ${x.best&&x.best!==x.quote.review?`<button id="tryCycle">${T('按建議周期重新比較|按建议周期重新比较|Recompare at suggested interval')}</button>`:''}
 ${table([weeks(),T('單數|单数|Orders'),T('運費|运费|Freight'),T('持貨費|持货费|Holding'),T('總成本|总成本|Total'),T('滿足率|满足率|Fill'),T('延誤缺口|延误缺口|Late gap'),T('限制|限制|Issues')],rows)}
 <h3>${T('單項變動後的總成本|单项变动后的总成本|Total under individual changes')}</h3>
 ${table(['','−20%','+20%'],[T('運費|运费|Freight'),T('單價|单价|Price'),T('持貨費率|持货费率|Carry rate')].map((n,i)=>[n,...x.sensitivity.slice(2*i,2*i+2).map(z=>money(z.cost)+' '+z.issues.map(issue).join(' '))]))}
 <p>${T('待確認合資格來源、合約價格、產能、船期及實際交付。周期建議限本商品，不代表整個供應商組合。|待确认合资格来源、合同价格、产能、船期及实际交付。周期建议限本商品，不代表整个供应商组合。|Verify source approvals, quotations, capacity, sailing dates and delivery history. Cycle advice covers this SKU only.')}</p>`
 if($('tryCycle'))$('tryCycle').onclick=()=>{
 const i=drafts.findIndex(q=>q.supplier===x.quote.supplier&&q.coo===x.quote.coo&&q.kind===x.quote.kind&&q.review===x.quote.review)
 if(i<0)return
 $('tabs14').children[i].click();const f=$('terms').elements.review;f.value=x.best;f.dispatchEvent(new Event('input',{bubbles:true}));$('terms').requestSubmit()
 }
 }
 $('analysis14').onchange=show;show()
}
})()
