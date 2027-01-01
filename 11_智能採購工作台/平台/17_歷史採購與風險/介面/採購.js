;(()=>{
const oldNav=nav
const paths={
 adjust:'M10 2h4l.6 2.6 2 .9 2.3-1.2 2.8 3-1.3 2.2.6 1.7 2 .8v3l-2.4.7-.9 1.7 1.1 2.3-2.9 2.3-2-1.3-1.9.7-.7 2.1h-3.2l-.9-2.5-1.8-.9-2.3 1.1-2.6-3 1.3-2.1-.7-1.9L1 13v-3l2.6-.7.8-1.8-1-2.2 3-2.4 1.9 1.4 1.3-.5ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
 next:'M4 12h16m-6-6 6 6-6 6', open:'m9 6 6 6-6 6',
 search:'M18 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 5 6',
 export:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
 close:'M6 6l12 12M6 18 18 6',sort:'m8 9 4-4 4 4m-8 6 4 4 4-4',
 up:'m6 12 6-6 6 6m-6-6v13',down:'M6 12l6 6 6-6m-6 6V5',
 due:'M5 5h4m6 0h4v16H5V5m4-2h6v4H9Zm0 9h6m-6 4h4',
 now:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM8 12l3 3 5-6',
 review:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2',
 urgent:'M12 3 2 20h20L12 3Zm0 6v4m0 3v.2',
 alerts:'M3 17V5h12v12H9m6-9h4l3 5v4h-2m-15 0H3m6 0a2 2 0 1 1-4 0 2 2 0 1 1 4 0Zm11 0a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z'
}
const icon=name=>`<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`
function feedback(message,error=false){
 const host=$('detail')?.open?$('detail'):$('buyer')
 if(!host)return
 host.querySelector('.feedback')?.remove()
 const box=document.createElement('div')
 box.className='feedback'+(error?' failed':'')
 box.setAttribute('role',error?'alert':'status')
 box.textContent=message
 if(error){
  const close=document.createElement('button')
  close.textContent=T('關閉|关闭|Dismiss')
  close.onclick=()=>box.remove()
  box.append(close)
 }else setTimeout(()=>box.remove(),3200)
 host.append(box)
}
function skeleton(){
 return `<div class="skeleton" role="status"><span>${T('計算補貨需要…|计算补货需求…|Calculating requirements…')}</span><div class="${view==='home'?'split':''}">${'<i></i>'.repeat(view==='home'?2:1)}</div></div>`
}
let data,token=0,params=JSON.parse(sessionStorage.getItem('buyer-config')||'{}'),marked=new Set(),ix=0,term='',state='',origin='',sort='priority',desc=false,focused='',sequence=0
const cash=x=>x==null?'—':'HK$'+num(x,2), fmt=x=>num(x,1), dateAt=i=>i==null?'—':new Date(Date.parse(data.start)+i*604800000).toISOString().slice(0,10)
const names={
sim:'業務資料|业务资料|Business data',seed:'模擬種子|模拟种子|Simulation seed',stock:'DC 庫存倍數|DC 库存倍数|DC stock factor',po:'訂單量倍數|订单量倍数|Order factor',review:'覆核周期（週）|复核周期（周）|Review weeks',service:'服務水平 %|服务水平 %|Service level %',floor:'最低安全量（件）|最低安全量（件）|Minimum buffer · units',policy:'安全量算法|安全量算法|Buffer method',weeks:'安全週數|安全周数|Buffer weeks',pack:'缺箱規時每箱件數|缺箱规时每箱件数|Fallback units per case',itemQ:'單品最低箱數|单品最低箱数|Item MOQ · cases',itemV:'單品最低金額|单品最低金额|Item MOV',supQ:'供應商最低箱數|供应商最低箱数|Supplier MOQ · cases',supV:'供應商最低金額|供应商最低金额|Supplier MOV',price:'每件貨價|每件货价|Unit price',capacity:'每車上限（箱）|每车上限（箱）|Cases per load',freight:'每車運費|每车运费|Freight per load',carry:'每件每週持貨費|每件每周持货费|Holding per unit-week',rush:'加急附加費（每車）|加急附加费（每车）|Rush fee per load'}
const labels={review:'待覆核|待复核|Review needed',covered:'已計算|已计算|Calculated',now:'本週可訂|本周可订|Ready this week',later:'稍後訂購|稍后订购|Order later',missing:'資料不足|资料不足|Missing data',skip:'暫不訂購|暂不订购|No order',blocked:'供應商未達標|供应商未达标|Supplier minimum',item:'單品未達標|单品未达标|Item minimum',urgent:'兩週內缺貨|两周内缺货|At risk in 2 weeks',watch:'留意|留意|Watch',normal:'一般|一般|Routine',late:'逾期訂單|逾期订单|Overdue POs',pool:'同供應商及產地合運|同供应商及产地合运|Shared freight',edited:'已調整|已调整|Edited',due:'本週建議|本周建议|Due this week'}
const L=k=>labels[k]?T(labels[k]):'—'
async function api(op,more={}){
 let r=await fetch('/buyer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({business:true,op,generation:data?.generation,config:params,source:JSON.parse(sessionStorage.getItem("source14")||"null"),...more})})
 if(!r.ok)throw Error(r.status)
 return op==='export'?r.blob():r.json()
}
const err=()=>T('未能更新。請檢查輸入，或重新載入最新草稿。|未能更新。请检查输入，或重新加载最新草稿。|Check inputs or reload the latest draft.')
dashboard=async()=>{
 const ticket=++token
 $('app').innerHTML=`<div id="buyer">${skeleton()}</div>`
 try{
 const d=await api('list')
 if(!$('buyer')||ticket!==token)return
 if(portal.stored('basket07')&&portal.stored('basket07').stamp!==d.stamp)portal.invalidate()
 if(portal.changed||portal.ctx.sku!==focused){
  if(portal.ctx.sku||focused){term=portal.ctx.sku||'';ix=0;state=origin=''}
  focused=portal.ctx.sku||''
  marked=new Set(portal.ctx.ids||[])
 }
 portal.patch({scenario:d.stamp,date:d.start})
 data=d;params=d.config;sessionStorage.setItem('buyer-config',JSON.stringify(params))
 draw()
 }catch(e){if($('buyer')){ $('buyer').innerHTML=err()+'<button id="recover">'+T('清除來源試算|清除来源试算|Clear source')+'</button>'; $('recover').onclick=()=>{sessionStorage.removeItem("source14");dashboard()}}}
}
const settings=advanced=>Object.entries(data.spec).filter(([k])=>['seed','stock','po','rush','pack','capacity','carry','price','freight','loss'].includes(k)===advanced).map(([k,[v,min,max]])=>{
 const opts=k==='sim'?['只看實有資料|只看实有数据|Source only','混合模擬|混合模拟|Mixed scenario']:k==='policy'?['統計安全庫存法|统计安全库存法|Statistical safety stock','覆蓋週數法|覆盖周数法|Weeks of cover','保守壓力測試|保守压力测试|Combined stress test']:null
 return `<label>${T(names[k])}${opts?`<select name="${k}">${opts.map((x,i)=>opt(i,T(x),params[k])).join('')}</select>`:`<input required name="${k}" type="number" step="${['service','stock','po','price','freight','carry','rush'].includes(k)?'.01':1}" min="${min}" max="${max}" value="${params[k]}">`}</label>`
}).join('')
function draw(){
 let s=data.stats
 if(portal.task!=null){state=portal.task;portal.task=null;term=origin='';ix=0}
 $('buyer').innerHTML=`<div class="pagehead">
 <h1>${view==='home'?T('採購工作台|采购工作台|Buying Desk'):T('採購計劃|采购计划|Indent Planning')}</h1>
 <div class="tools planning"><span class="basis">${T('採購計劃基準：|采购计划基准：|Planning date ')}${data.start}</span>
 <button id="configure" aria-expanded="false" aria-controls="config">${icon('adjust')}${T('情境設定|情境设定|Scenario settings')}</button></div>
 <div id="activeSelection"></div><div class="sourceNote"><span class="tag">${params.sim?T('混合模擬|混合模拟|Hybrid simulation'):T('僅有原始資料|仅有原始数据|Source only')}</span>
 ${T('尚未接入實際庫存、訂單及費率|尚未接入实际库存、订单及费率|Actual stock, orders and rates unavailable')}</div></div>
 <div id="simSummary"></div><div id="quoteLink"></div>
 <form id="config" hidden class="panel"><h2>${T('業務設定|业务设置|Business settings')}</h2><div class="fields">${settings(false)}</div>
 <p>${T('服務目標用於估算安全量。壓測才疊加兩種緩衝。|服务目标用于估算安全量。压力测试才叠加两种缓冲。|Service target sizes the buffer. Only stress testing adds both buffers.')}</p>
 <details><summary>${T('進階模擬設定|高级模拟设置|Advanced simulation')}</summary><div class="fields">${settings(true)}</div></details>
 <button class="primary">${T('重新計算|重新计算|Recalculate')}</button> <button type="button" id="defaults">${T('預設情境|默认情境|Default scenario')}</button></form>
 <div id="queue"></div>
 <section class="panel tasks"><div class="taskTabs" role="group" aria-label="${T('快速篩選|快速筛选|Quick filters')}">
 ${[['','全部|全部|All'],['due','建議採購|建议采购|Suggested'],['now','符合條件|符合条件|Eligible'],['review',labels.review],['urgent','缺貨預警|缺货预警|Stockout risk']].map(([key,label])=>`<button data-task="${key}">${T(label)}</button>`).join('')}</div>
 <div class="row"><h2>${T('採購任務|采购任务|Purchase tasks')} <small id="count"></small></h2><div class="tools"><button id="choose"></button><button id="clearSel"></button><button id="toDock">${T("裝櫃比較|装柜比较|Plan loads")}</button><button id="exportSelection"></button><button id="excel" class="primary">${icon("export")}${T('匯出篩選結果 Excel|导出筛选结果 Excel|Export results to Excel')}</button></div></div>
 <div class="tools filters"><div class="lookup">${icon("search")}<input type="search" id="term" value="${esc(term)}" placeholder="${T('搜尋 SKU、供應商、產地|搜索 SKU、供应商、产地|Find SKU, supplier, origin')}"></div><select id="status">${opt('',T('全部任務|全部任务|All tasks'),state)+Object.keys(labels).map(k=>opt(k,L(k),state)).join('')}</select>
 <select id="coo">${opt('',T('全部產地|全部产地|All origins'),origin)+[...new Set(data.rows.map(r=>r.coo))].sort().map(x=>opt(x,x,origin)).join('')}</select>
 <select id="sort">${Object.entries({priority:'工作優先次序|工作优先级|Priority',out:'缺貨日期|缺货日期|Stockout',sku:'SKU',supplier:'供應商|供应商|Supplier',next4:'預測需求|预测需求|Demand',dc:'庫存|库存|Inventory',git:'在途|在途|Transit',ss:'安全量|安全量|Buffer',date:'採購日期|采购日期|Order date',boxes:'箱數|箱数|Cases',cost:'成本|成本|Cost'}).map(([k,x])=>opt(k,T(x),sort)).join('')}</select><button id="direction">${desc?'↓':'↑'} ${T('排序|排序|Sort')}</button></div>
 <div id="tasks"></div></section><dialog id="detail" aria-labelledby="skuName"></dialog>`
 portal.ribbon()
 window.linkSources(data.source,()=>{term=data.source?.sku||'';ix=0;state=origin='';draw()})
 if(view==='replenish'&&data.source&&sessionStorage.getItem("focus14")){
 sessionStorage.removeItem("focus14");term=data.source.sku;state=origin='';ix=0;draw();detail(term);return
 }
 $('configure').onclick=()=>{
  $('config').hidden=!$('config').hidden
  $('configure').setAttribute('aria-expanded',String(!$('config').hidden))
 }
 function apply(p){portal.invalidate();params=p;marked.clear();ix=0;state='';dashboard()}
 $('config').onsubmit=e=>{e.preventDefault();apply(Object.fromEntries([...new FormData(e.target)].map(([k,v])=>[k,+v])))}
 $('defaults').onclick=()=>apply({})
 if(view==='home'){document.querySelector('.tasks').remove();desk(s);return}
 $('buyer').querySelectorAll('[data-stat]').forEach(b=>b.onclick=()=>{state=b.dataset.stat;$('status').value=state;origin=term=$('term').value=$('coo').value='';ix=0;list()})
 for(const [key,text] of Object.entries({term:$('term').placeholder,status:T('任務狀態|任务状态|Task status'),coo:T('產地|产地|Origin'),sort:T('排序依據|排序依据|Sort by')}))$(key).ariaLabel=text
 $('term').oninput=e=>{term=e.target.value;ix=0;list()}
 $('status').onchange=e=>{state=e.target.value;ix=0;list()}
 for(const b of document.querySelectorAll('[data-task]'))b.onclick=()=>{
  $('status').value=b.dataset.task
  $('status').dispatchEvent(new Event('change'))
 }
 $('coo').onchange=e=>{origin=e.target.value;ix=0;list()}
 $('sort').onchange=e=>{sort=e.target.value;ix=0;list()}
 $('direction').onclick=e=>{desc=!desc;ix=0;list()}
 $('clearSel').onclick=()=>{marked.clear();portal.batch([]);list()}
 list()
}
const reason=r=>r.status==='missing'?L('missing'):r.reason?esc(r.reason):r.risk!=null&&r.risk===r.trigger?T('需求超出可用量|需求超出可用量|Demand exceeds supply'):r.trigger!=null?T('低於安全量|低于安全量|Below buffer'):T('暫無缺口|暂无缺口|Covered')
function priority(a,b){
 const tier=r=>r.gap2?0:r.order===0&&r.boxes?1:r.status==='missing'?2:r.boxes?3:4
 return tier(a)-tier(b)||(a.latest||'9999').localeCompare(b.latest||'9999')||(a.risk??99)-(b.risk??99)||(+!!b.late)-(+!!a.late)||(b.gap2||0)-(a.gap2||0)||a.sku.localeCompare(b.sku)
}
function obstacle(r){
 const gaps=['item','sup'].map(k=>{
  const q=r.shortfalls?.[k+'Q'],v=r.shortfalls?.[k+'V']
  if(!q&&!v)return ''
  return (k==='sup'?T('供應商尚差 |供应商尚差 |Supplier short '):T('單品尚差 |单品尚差 |Item short '))+
    [q?num(q)+T(' 箱| 箱| cases'):'',v?cash(v):''].filter(Boolean).join(T('、|、|, '))
 }).filter(Boolean)
 if(r.status==='missing')return !params.sim?T('需庫存與訂單|需库存与订单|Stock & open POs needed'):r.next4==null?T('補齊銷量|补齐销量|Check sales'):T('檢查交期與預測|检查交期与预测|Check lead and horizon')
 if(['item','blocked'].includes(r.status))return '<span class="amber">'+(gaps.join('<br>')||esc(r.issues?.join(', '))||L(r.status))+'</span>'
 return L(r.status)
}
function desk(s){
 const cards=[
 ['due','本週建議採購|本周建议采购|Suggested SKUs',s.count],['now','符合採購條件|符合采购条件|Eligible',s.eligible],
 ['review','待覆核|待复核|Review needed',s.covered?s.count-s.eligible:null],
 ['urgent','兩週缺貨預警|两周缺货预警|Risk in 2 weeks',s.urgent],
 ['alerts','到貨異常|到货异常|Arrival exceptions',s.alerts]]
 const row=(label,n)=>`<div><span>${T(label)}</span><b>${cash(n)}</b></div>`
 const actions=data.rows.slice().sort(priority).filter(r=>r.gap2||r.order===0&&r.boxes).slice(0,8)
 $('queue').innerHTML=`<div class="indicators">${cards.map(([id,title,n])=>`<button data-stat="${id}"><span>${icon(id)}${T(title)}</span><strong>${num(n)} <small>${id==='alerts'?'PO':'SKU'}</small></strong></button>`).join('')}</div>
 <div class="deskGrid"><section class="priority surface"><div class="row"><h2>${T('優先跟進|优先跟进|Priority actions')}</h2><button class="jump" data-stat="">${T('全部計劃|全部计划|All plans')}${icon("next")}</button></div>
 ${actions.length?table(['SKU',T('供應商|供应商|Supplier'),T('最遲下單|最迟下单|Order by'),T('兩週缺口（件）|两周缺口（件）|2-wk gap (units)'),T('建議箱數|建议箱数|Cases'),T('跟進|跟进|Action')],actions.map(r=>[`<button class="skuLink" data-key="${esc(r.sku)}">${esc(r.sku)}${icon("open")}</button>`,esc(r.supplier),r.latest&&r.latest<data.start?`${r.latest} <span class="tag bad">${T('已逾期|已逾期|Overdue')}</span>`:r.latest||'—',`<b class="${r.gap2?'gap':''}">${num(r.gap2)}</b>`,num(r.boxes),r.status==='now'&&r.gap2?T('核對能否提早到貨|核对能否提前到货|Check earlier delivery'):['item','blocked'].includes(r.status)?T('核對同批商品及門檻|核对同批商品及门槛|Review batch terms')+'<small>'+obstacle(r)+'</small>':obstacle(r)])):s.covered?T('暫無緊急任務|暂无紧急任务|No urgent tasks'):notice()} <div class="coverage"><button data-stat="">${T('商品總數|商品总数|All SKUs')} ${num(data.rows.length)}</button><button data-stat="covered">${L('covered')} ${num(s.covered)}</button><button data-stat="missing">${T('待補資料|待补资料|Missing inputs')} ${num(data.rows.length-s.covered)}</button></div></section>
 <section class="charges surface"><section><h2>${T('本週需求貨值|本周需求货值|Suggested spend')}</h2><strong class="spend">${cash(s.amount)}</strong>${row('其中待覆核|其中待复核|Of which under review',s.review)}
 </section><section><div class="row"><h2>${T('符合條件的成本|符合条件的成本|Eligible costs')}</h2><small>${num(s.eligible)} SKU</small></div>
 ${row('貨值|货值|Goods',s.goods)}${row('運費|运费|Freight',s.freight)}${row(s.weeks+' '+weeks()+' '+T('持貨費|持货费|holding'),s.hold)}
 ${row('相關總成本|相关总成本|Total',s.cost)}</section><section class="saving ${s.saving>0?'positive':''}"><h2>${T('合運較分運少付|合运比分运少付|Freight saved by pooling')}</h2><strong>${cash(s.saving)}</strong>
 <small>${T('同供應商、產地及交期，按箱數估算。|同供应商、产地及交期，按箱数估算。|Case estimate by supplier, origin and lead time.')}</small></section></section></div>
`
 $('queue').querySelectorAll('[data-key]').forEach(b=>b.onclick=()=>detail(b.dataset.key))
 $('queue').querySelectorAll('[data-stat]').forEach(b=>b.onclick=()=>{
 if(b.dataset.stat==='alerts'){portal.alerts=true;go('orders');return}
 portal.task=b.dataset.stat;go('replenish')})
}
function list(){
 const matches=r=>!state||r.status===state||r.level===state||({covered:r.status!=="missing",review:r.order===0&&r.boxes&&r.status!=="now",due:r.order===0&&r.boxes,late:r.late,pool:r.pool>1&&r.order===0,edited:r.reason})[state]
 let rows=data.rows.filter(r=>matches(r)&&(!origin||origin===r.coo)&&[r.sku,r.supplier,r.coo].join(' ').toLowerCase().includes(term.trim().toLowerCase()))
 rows.sort((a,b)=>sort==='priority'?priority(a,b)*(desc?-1:1):a[sort]==null?+(b[sort]!=null):b[sort]==null?-1:((a[sort]>b[sort])-(a[sort]<b[sort]))*(desc?-1:1)||a.sku.localeCompare(b.sku))
 const pages=Math.max(1,Math.ceil(rows.length/20));ix=Math.min(ix,pages-1)
 document.querySelectorAll('[data-task]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.task===state)))
 $('count').textContent=num(rows.length)+' SKU'
 $('choose').textContent=T('全選結果|全选结果|Select results')
 $('choose').onclick=()=>{rows.forEach(r=>marked.add(r.sku));portal.batch([...marked]);list()}
 $('clearSel').textContent=T('清除|清除|Clear')+' ('+marked.size+')'
 $('clearSel').disabled=!marked.size
 $('toDock').disabled=!marked.size||marked.size>16||!params.sim
 $('toDock').onclick=()=>window.toDock([...marked])
 $('excel').disabled=!rows.length
 $('exportSelection').hidden=!marked.size
 $('exportSelection').textContent=T('匯出已選|导出已选|Export selection')+' ('+marked.size+')'
 $('excel').onclick=()=>exportRows(rows.map(r=>r.sku))
 $('exportSelection').onclick=()=>exportRows([...marked])
 async function exportRows(ids){try{
 let blob=await api('export',{ids})
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='Draft-'+data.scenario+'.xlsx';a.click();feedback(T('Excel 已準備好，開始下載|Excel 已准备好，开始下载|Excel ready. Download started.'));setTimeout(()=>URL.revokeObjectURL(a.href),5000)
 }catch(e){feedback(err(),true)}}
 const heads=['SKU','供應商及產地|供应商及产地|Supplier & origin','四週需求（件）|四周需求（件）|4-week demand','庫存（件）|库存（件）|Stock (units)','缺貨風險|缺货风险|Stockout risk','建議採購|建议采购|Suggested order','預計成本|预计成本|Est. cost'].map(T)
 const cell=(i,x,y,gap=false)=>`<td><b>${x}</b><small class="${gap?'gap':''}">${y}</small></td>`
 const keys=['sku','supplier','next4','dc','out','date','cost']
 const direction=desc?'down':'up'
 $('direction').innerHTML=icon(direction)+(desc?T('降序|降序|Descending'):T('升序|升序|Ascending'))
 const head=(title,i)=>`<th ${keys[i]===sort?'aria-sort="'+(desc?'descending':'ascending')+'"':''}><button data-sort="${keys[i]}" title="${T('按此欄排序|按此列排序|Sort by')} ${title}">${title}${icon(keys[i]===sort?direction:'sort')}</button></th>`
 const pageRows=rows.slice(ix*20,ix*20+20)
 $('tasks').innerHTML=`<div class="scroll"><table><thead><tr><th><input type="checkbox" id="markPage" title="${T('選取本頁|选择本页|Select page')}" aria-label="${T('選取本頁|选择本页|Select page')}"></th>${heads.map(head).join('')}<th>${T('訂購狀態|订购状态|Status')}</th></tr></thead><tbody>`+pageRows.map(r=>`<tr class="line"><td>
 <input type="checkbox" aria-label="${esc(r.sku)}" value="${esc(r.sku)}" ${marked.has(r.sku)?'checked':''}></td>
 ${cell(0,`<button class="skuLink" data-key="${esc(r.sku)}">${esc(r.sku)}${icon("open")}</button>`,L(r.level))}
 ${cell(1,esc(r.supplier),esc(r.coo))}
 ${cell(2,fmt(r.next4),T('安全量 |安全量 |Buffer ')+num(r.ss))}
 ${cell(3,num(r.dc),T('在途 |在途 |Transit ')+num(r.git))}
 ${cell(4,r.out||'—',r.gap2?T('兩週缺 |两周缺 |2-week gap ')+num(r.gap2)+' '+units():reason(r),r.gap2)}
 ${cell(5,r.date||'—',num(r.boxes)+T(' 箱| 箱| cases'))}
 <td>${cash(r.cost)}</td><td>
 <span class="tag ${r.status==='now'?'good':['blocked','item','missing'].includes(r.status)?'check':''}">${['blocked','item'].includes(r.status)?L('review'):L(r.status)}</span>
 ${r.reason?L('edited'):''}
 ${['blocked','item','missing'].includes(r.status)?'<small>'+obstacle(r)+'</small>':''}</td>
 </tr>`).join('')+`</tbody></table></div><div class="row spaced"><small>${T('按 SKU 查看計算及調整。數量以件計，日期指該週週一。|点击 SKU 查看计算及调整。数量以件计，日期指该周周一。|Open a SKU for calculations and edits. Units, week starting Monday.')}</small><div class="tools"><button id="prevPage" ${ix?'':'disabled'}>←</button>${ix+1} / ${pages}<button id="nextPage" ${ix+1>=pages?'disabled':''}>→</button></div></div>`
 if(!rows.length)$('tasks').querySelector('.scroll').insertAdjacentHTML('afterend',`<p class="empty">${T('沒有符合條件的商品，請調整篩選。|没有符合条件的商品，请调整筛选。|No matches. Adjust the filters.')}</p>`)
 $('tasks').querySelectorAll('[data-sort]').forEach(b=>b.onclick=()=>{
  desc=b.dataset.sort===sort?!desc:false
  sort=$('sort').value=b.dataset.sort;ix=0;list()
 })
 const checked=pageRows.filter(r=>marked.has(r.sku)).length
 $('markPage').disabled=!pageRows.length
 $('markPage').checked=checked>0&&checked===pageRows.length
 $('markPage').indeterminate=checked>0&&checked<pageRows.length
 $('tasks').querySelectorAll('input').forEach((el,index)=>el.onchange=()=>{
  const {scrollLeft,scrollTop}=$('tasks').querySelector('.scroll')
  for(const key of el.id==='markPage'?pageRows.map(r=>r.sku):[el.value])marked[el.checked?'add':'delete'](key)
  portal.batch([...marked]);list()
  $('tasks').querySelector('.scroll').scrollTo(scrollLeft,scrollTop)
  $('tasks').querySelectorAll('input')[index].focus({preventScroll:true})
 })
 $('tasks').querySelectorAll('.skuLink').forEach(el=>el.onclick=()=>detail(el.dataset.key))
 $('prevPage').ariaLabel=T('上一頁|上一页|Previous page')
 $('nextPage').ariaLabel=T('下一頁|下一页|Next page')
 $('prevPage').onclick=()=>{ix--;list()}
 $('nextPage').onclick=()=>{ix++;list()}
}
const notice=()=>T('缺少預測或業務資料，無法提供建議。|缺少预测或业务数据，无法提供建议。|Forecast or operating inputs unavailable.')
async function detail(sku){
 const dlg=$('detail');focused=sku;portal.select(sku)
 const listNode=document.querySelector('#tasks .scroll')
 const scroll=listNode&&[listNode.scrollLeft,listNode.scrollTop]
 async function refreshDetail(){
  portal.invalidate();dlg.close();data=await api('list');draw()
  if(scroll)document.querySelector('#tasks .scroll')?.scrollTo(...scroll)
  await detail(sku)
 }
 let x
 try{x=await api('detail',{sku})}catch{feedback(err(),true);return}
 if(!dlg.isConnected||sku!==focused)return
 const r=x.row
 const record=data.rows.find(a=>a.sku===sku)||r
 const item=(l,v)=>`<dt>${T(l)}</dt><dd>${v}</dd>`
 const gaps=Object.entries(record.shortfalls||{}).map(([k,v])=>item(names[k],T('差 |差 |Short ')+(k.endsWith('Q')?num(v)+T(' 箱| 箱| cases'):cash(v)))).join('')
 const facts=`<div class="skuFacts"><div class="breach"><div><small>${T('兩週缺口|两周缺口|2-week gap')}</small><strong class="${record.gap2?'gap':''}">${num(record.gap2)} ${units()}</strong></div>
 <div><small>${T('訂購狀態|订购状态|Order status')}</small><span class="tag ${gaps||['blocked','item','missing'].includes(r.status)?'check':r.status==='now'?'good':''}">${['item','blocked'].includes(r.status)?L('review'):L(r.status)}</span></div></div>
 <dl>${item('供應商|供应商|Supplier',esc(r.supplier))}${item('產地|产地|Origin',esc(r.coo))}${item('四週需求|四周需求|4-week demand',fmt(record.next4)+' '+units())}${item('庫存|库存|Stock',num(r.dc)+' '+units())}${item('安全量|安全量|Safety stock',num(r.ss)+' '+units())}${item('建議箱數|建议箱数|Suggested cases',num(r.boxes))}</dl>
 ${gaps?'<dl>'+gaps+'</dl>':''}
 <h3>${T('採購依據|采购依据|Order rationale')}</h3>
 <p>${reason(record)}${gaps?T('。核對同批商品及最低訂購要求。|。核对同批商品及最低订购要求。|. Check the batch against order minimums.'):''}</p>
 <button id="fullSku" aria-expanded="false">${T('查看完整詳情|查看完整详情|View full details')}</button></div>`
 dlg.innerHTML=`<div class="row sticky"><h2 id="skuName">${esc(sku)}<small>${T('模型|模型|Model')}　${esc(r.model)}</small></h2><div class="tools"><button id="reviewSource">${T("比較來源|比较来源|Compare sources")}</button><button id="history">${T('需求預測|需求预测|Demand forecast')}</button><button id="close" aria-label="${T('關閉|关闭|Close')}">${icon("close")}</button></div></div>
 ${facts}<p id="skuLimit">${params.sim?T('混合模擬 · |混合模拟 · |Mixed simulation · '):''}${T('不會送交 ERP。缺少實際交期分佈，未加入供應波動。|不会送交 ERP。缺少实际交期分布，未加入供应波动。|Draft only. No ERP submission. Supply variability unknown and excluded.')}</p>
 ${!x.timeline?notice():`<div class="calc"><b>${T('原建議|原建议|Original')}　${r.original||'—'}　·　${num(r.initial)} ${T('箱|箱|cases')}</b>　${reason({...r,reason:null})}
 </div><details class="math"><summary>${T('查看補貨計算|查看补货计算|Replenishment calculation')}</summary><div>
 <p>${T('首個風險週|首个风险周|First breach')} ${dateAt(r.trigger)}　−　${r.days} ${T('日，向上取整為|天，向上取整为|days rounded up to')} ${r.lead} ${weeks()}　→　${T('按覆核周期向前取整，最早本週|按复核周期向前取整，最早本周|round back to review slot, earliest this week')} (${(r.quote?.review??params.review)} ${weeks()})</p>
 ${x.formula?`<p>${T('覆蓋期|覆盖期|Coverage')} ${x.formula.start} – ${x.formula.end} · ${T('最大缺口截至|最大缺口截至|Peak through')} ${x.formula.peak}<br>${T('累計需求|累计需求|Demand')} ${fmt(x.formula.demand)} + ${T('安全量|安全量|Buffer')} ${r.ss} − ${T('期初|期初|Opening')} ${fmt(x.formula.dc)} − ${T('及時到貨|及时到货|Receipts')} ${fmt(x.formula.inbound)} ≈ ${fmt(r.raw)}</p>`:''}
 ${sku==='BAEFAA'?'<p>'+T('整箱後每張訂單最少 900 箱，每個 20 尺櫃最多 900 箱。|整箱后每张订单最少 900 箱，每个 20 尺柜最多 900 箱。|Minimum 900 cases per PO. Capacity 900 per 20ft container.')+'</p>':''}
 <p>${T('到貨至覆核前逐週最大淨缺口（含安全量）|到货至复核前逐周最大净缺口（含安全量）|Peak net gap from arrival to review incl. buffer')} ${fmt(r.raw)} ${units()} ÷ ${r.pack} (${r.verified?T('已核實|已核实|verified'):T('模擬|模拟|simulated')}) → ${r.rounded} ${T('箱，再核對單品最低箱數及金額|箱，再核对单品最低箱数及金额|cases, then item MOQ and MOV')} (${params.itemQ} · ${cash(params.itemV)})</p>
 <p>${T('安全量|安全量|Buffer')} ${r.ss} · ${T('最低|最低|Floor')} ${params.floor} · ${T('目標|目标|Target')} ${params.service}% · ${T('單週誤差標準差|单周误差标准差|Weekly error SD')} ${fmt(r.sd)} (n=${num(r.n)}) × z × √${r.lead} → ${num(r.stat)} · ${T('安全週需求|安全周需求|Buffer weeks demand')} ${r.weekSS} · ${document.querySelector('[name=policy]').selectedOptions[0].textContent} ${r.sd==null?T('誤差不足，僅按所設下限或安全週試算|误差不足，仅按所设下限或安全周试算|Insufficient errors, floor or weeks only'):''}</p>
 <p>${T('未發貨|未发货|Unshipped')} ${r.pending} · ${T('在途|在途|Transit')} ${r.git}　${x.lines.map(l=>esc(l.id)+' · '+(l.due<0?T('逾期，未計到貨|逾期，未计到货|Overdue, excluded'):dateAt(l.openETA)+' · '+dateAt(l.gitETA))).join('')}</p></div></details>
 <form id="draft" class="tools spaced"><label>${T('草稿箱數|草稿箱数|Cases')}<input required type="number" min="0" max="1000000" id="boxes" value="${r.boxes}"></label>
 <label>${T('採購週一|采购周一|Order Monday')}<input type="date" id="order" required step="7" min="${data.start}" max="${dateAt(40-r.lead-Math.max((r.quote?.review??params.review),2))}" value="${r.date||data.start}"></label>
 <label class="grow">${T('修改原因|修改原因|Reason')}<input id="why" required maxlength="300"></label><button class="primary" id="save">${T('儲存草稿|保存草稿|Save draft')}</button></form>
 <div id="impact"></div>
 <h3>${T('本機調整紀錄|本机调整记录|Local revision history')}</h3>
 ${x.history.map(e=>`<p>${esc(e.stamp)} · ${e.edit.date} · ${e.edit.boxes} ${T('箱|箱|cases')} · ${esc(e.edit.reason)}</p>`).join('')||'—'}`}`
 $('fullSku').onclick=()=>{
  const expanded=dlg.classList.toggle('expanded')
  $('fullSku').setAttribute('aria-expanded',String(expanded))
  $('fullSku').textContent=expanded?T('返回摘要|返回摘要|Back to summary'):T('查看完整詳情|查看完整详情|View full details')
  if(expanded)$('skuLimit').scrollIntoView({block:'start'})
  else dlg.scrollTop=0
 }
 dlg.classList.remove('expanded')
 const opener=document.activeElement
 const line=opener?.closest('tr')
 line?.classList.add('viewing')
 dlg.onclose=()=>{line?.classList.remove('viewing');if(opener?.isConnected)opener.focus({preventScroll:true})}
 $('close').onclick=()=>dlg.close()
 $('reviewSource').onclick=()=>{dlg.close();window.openSources(sku)}
 $('history').onclick=()=>{dlg.close();openList('all',sku)}
 dlg.showModal();dlg.scrollTop=0
 dlg.onclick=e=>{if(e.target===dlg&&e.clientX<dlg.getBoundingClientRect().left)dlg.close()}
 if(!x.timeline)return
 const versions=x.versions||[], current=versions.at(-1)
 const init={stock:null,forecast:null,method:'default',weeks:1,band:20}
 const labels={review:'待覆核|待复核|Review needed',covered:'已計算|已计算|Calculated',default:'沿用全局|沿用全局|Default',manual:'最低週數|最低周数|Minimum weeks',band:'需求波幅|需求波幅|Demand band',stat:'統計安全量|统计安全量|Statistical'}
 const panel=document.createElement('details')
 panel.className='panel'
 $('draft').before(panel)
 panel.innerHTML=`<summary>${T('預測與安全量|预测与安全量|Forecast & safety stock')}</summary><small>v${current?.id||0}</small>
 <p>${T('首週模型值|首周模型值|Week 1 model')} ${fmt(r.modelWeek1??x.timeline[0][2])} → ${fmt(x.timeline[0][2])} · ${T('僅影響當前模擬。發佈後重算同供應商及產地的建議，清除本品舊草稿。|仅影响当前模拟。发布后重算同供应商及产地的建议，清除本品旧草稿。|Current simulation only. Publishing recalculates the supplier and origin group and supersedes this item’s draft.')}</p>
 <form id="skuRule" class="tools">
 ${[['forecast','首週需求|首周需求|Week 1 demand',10000000],['stock','可用庫存|可用库存|Available stock',10000000],['weeks','最低週數|最低周数|Minimum weeks',20],['band','波幅 %|波幅 %|Band %',99]].map(([k,l,m])=>`<label>${T(l)}<input name="${k}" type="number" min="0" max="${m}" ${m<100?'required':''} placeholder="${T('留空沿用|留空沿用|Default')}"></label>`).join('')}
 <label>${T('安全量算法|安全量算法|Buffer method')}<select name="method">${Object.entries(labels).map(([k,v])=>opt(k,T(v),'default')).join('')}</select></label>
 <label>${T('原因|原因|Reason')}<input name="reason" required maxlength="250"></label><button class="primary">${T('發佈並重算|发布并重算|Publish & recalculate')}</button></form>
 <p>${T('波幅模式按交期及複核期需求的指定百分比補足整週。統計模式使用預測誤差。|波幅模式按交期及复核期需求的指定百分比补足整周。统计模式使用预测误差。|Band covers the specified share of lead and review demand in whole weeks. Statistical uses forecast errors.')}</p>
 ${[init,...versions].map((v,i)=>`<button type="button" data-ver="${i}">${T('載入|载入|Load')} v${v.id||0} · ${esc(v.reason||T(labels.default))} ${esc(v.stamp)}</button>`).join(' ')}`
 const form=$('skuRule')
 function fill(v){for(const k of Object.keys(init))form.elements[k].value=v[k]??''}
 fill(current||init)
 panel.querySelectorAll('[data-ver]').forEach(b=>b.onclick=()=>fill([init,...versions][+b.dataset.ver]))
 form.onsubmit=async e=>{
 e.preventDefault()
 const policy=Object.fromEntries(new FormData(form))
 for(const k of ['forecast','stock','weeks','band'])policy[k]=policy[k]===''?null:Number(policy[k])
 try{await api('policy',{sku,policy,version:current?.id||0,rev:x.rev});await refreshDetail();feedback(T('已發佈並重算|已发布并重算|Recalculated'))}
 catch{feedback(T('請先處理待確認訂單、確認需求週期或重新整理。|请先处理待确认订单、确认需求周期或刷新。|Resolve pending orders, check the horizon or refresh.'),true)}
 }

 impact(x)
 const input=()=>({sku,rev:x.rev,edit:{date:$('order').value,boxes:+$('boxes').value,reason:$('why').value.trim()}})
 let timer
 function preview(){
  const id=++sequence;clearTimeout(timer);$('save').disabled=true;$('impact').innerHTML=portal.loading()
  if(!$('boxes').checkValidity()||!$('order').checkValidity()){$('impact').textContent=err();return}
  const form=input()
  timer=setTimeout(async()=>{try{
    const ans=await api('preview',form)
    if(id===sequence&&focused===sku&&dlg.open){impact(ans);$('save').disabled=false}
  }catch(e){if(dlg.open&&id===sequence)$('impact').textContent=err()}},180)
 }
 $('order').oninput=$('boxes').oninput=preview
 $('draft').onsubmit=async e=>{
  e.preventDefault()
  if(!$('why').value.trim()||$('save').disabled)return
  $('save').disabled=true
  try{await api('save',input());await refreshDetail();feedback(T('草稿已儲存|草稿已保存|Draft saved'))}
  catch(e){feedback(err(),true);if($('save'))$('save').disabled=false}
 }
}
function impact(x){
 const r=x.row
 const modes={advance:'提前補下期需求|提前补下期需求|Pull forward volume',priority:'先補最早缺貨款|先补最早缺货款|Earliest shortage first',wait:'等下次覆核|等下次复核|Wait one cycle',waiver:'申請豁免|申请豁免|Request waiver',separate:'分開運送|分开发运|Separate',pool:labels.pool,rush:'合運加急一週|合运加急一周|Expedite 1 week'}
 const comp=(fields,items)=>table(['',...items.map(a=>a[0])],fields.map(([key,name,fn])=>[T(name),...items.map(([,v])=>fn?fn(v[key]):v[key]??'—')]))
 const summary=comp([['eta','到貨週|到货周|Arrival'],['value','貨值|货值|Goods',cash],['hold','持貨費|持货费|Holding',cash],['weekGap','草稿到貨週缺口|草稿到货周缺口|Gap in draft ETA week',fmt],['shortByDate','截至該週累計缺口|截至该周累计缺口|Gap through that week',fmt],['lost','40 週未滿足量|40 周未满足量|40-week unmet',fmt],['ending','期末件數|期末件数|Ending units',fmt]],[[T('原建議|原建议|Original'),x.original],[T('目前草稿|目前草稿|Draft'),x.now],[T('再遲一週|再迟一周|1 week later'),x.delay]])
 let ref=x.options.find(o=>o.mode==='waiver'||o.mode==='separate')
 let alts=x.options.map(o=>[T(modes[o.mode]),{...o,ok:o.ok?T('達標|达标|Met'):T('未達標或超期|未达标或超期|Blocked'),diff:o.total!=null?o.total-ref.total:null,delta:o.late!=null?o.late-ref.late:null}])
 let alternative=comp([['date','採購日|采购日|Order'],['ok','訂購門檻|订购门槛|Minimums'],['boxes','箱數|箱数|Cases',num],['value','貨值|货值|Goods',cash],['freight','運費|运费|Freight',cash],['hold','持貨費|持货费|Holding',cash],['total','基本總成本|基础总成本|Total',cash],['diff','成本差額|成本差额|Cost change',cash],['lost','未滿足件數|未满足件数|Unmet units',fmt],['late','遲一週缺口|迟一周缺口|Late gap',fmt],['delta','延誤缺口差額|延误缺口差额|Late gap change',fmt]],alts)
 const weekly=rows=>table(['週一|周一|Week','期初|期初|Start','需求|需求|Demand','舊單到貨|旧单到货|PO + GIT','新到貨|新到货|New','期末|期末|End','安全缺口|安全缺口|Buffer gap','未滿足|未满足|Unmet'].map(T),rows.map(row=>[row[0],...row.slice(1).map(fmt)]))
 $('impact').innerHTML=`<div class="context"><span class="tag ${r.status==='now'?'good':['blocked','item'].includes(r.status)?'check':''}">${L(r.status)}</span> ${T('同供應商、產地及採購週|同供应商、产地及采购周|Supplier, origin and week')} · ${num(r.groupQ)} ${r.groupQ==null?"·":r.groupQ>=(r.quote?.moq??params.supQ)?"≥":"<"} ${(r.quote?.moq??params.supQ)} ${T('箱|箱|cases')}　·　${cash(r.groupV)} ${r.groupV==null?"·":r.groupV>=(r.quote?r.quote.mov*r.quote.fx:params.supV)?"≥":"<"} ${cash((r.quote?r.quote.mov*r.quote.fx:params.supV))}
 ${r.groupQ!=null&&(r.groupQ<(r.quote?.moq??params.supQ)||r.groupV<(r.quote?r.quote.mov*r.quote.fx:params.supV))?`<br>${T('仍欠|仍缺|Short by')} ${num(Math.max(0,(r.quote?.moq??params.supQ)-r.groupQ))} ${T('箱|箱|cases')} · ${cash(Math.max(0,(r.quote?r.quote.mov*r.quote.fx:params.supV)-r.groupV))}`:''}<br>
 <div class="impactRow">
 <div>${T('本週達標款數|本周达标款数|Qualified this week')}<b>${num(x.stats.eligible)} SKU</b></div>
 <div>${T('本週成本|本周成本|Weekly cohort cost')}<b>${cash(x.stats.cost)}</b></div>
 <div>${T('合運可少付|合运可少付|Potential savings')}<b>${cash(x.stats.saving)}</b></div></div></div>
 ${r.quote?`<p>${T('獨立供應情境 · 未併櫃|独立供应情境 · 未并柜|Standalone scenario · no pooling')} · ${cash(r.cost)} · ${(r.issues||[]).map(window.sourceIssue).join(' · ')}</p>`:''}
 <h3>${T('單品影響 · 40 週|单品影响 · 40 周|Item impact · 40 weeks')}</h3>${summary}
 <p>${T('未滿足量按失銷估算，不累欠。安全缺口另計。到貨前的缺貨無法靠這次正常補貨挽回。|未满足量按失销估算，不累欠。安全缺口另计。到货前的缺货无法靠这次正常补货挽回。|Unmet demand is lost, not carried over. Buffer gaps are separate. Standard orders cannot recover pre-arrival losses.')}</p>
 ${alts.length?`<h3>${r.pool?T('同供應商及產地、相同採購週及到貨週 · 與分運比較|同供应商及产地、相同采购周及到货周 · 与分运比较|Same supplier and origin and order / arrival weeks · vs separate'):T('未達門檻 · 與申請豁免比較|未达门槛 · 与申请豁免比较|Below minimum · vs waiver')}</h3>
 <p>${x.members.length} SKU · ${r.pool?num(r.poolQ)+T(' 箱，估算車次 | 箱，估算车次 | cases · loads ')+r.loads:T('只預支下一周期整箱需求。等候未計新訂單，豁免須批准。|只预支下一周期整箱需求。等候未计新订单，豁免须批准。|Pull forward up to next cycle’s full cases. Wait excludes new orders. Waiver requires approval.')}</p>
 <p>${T('缺口按各款原定到貨週截至當週累計，假設只有這一張新單。|缺口按各款原定到货周截至当周累计，假设只有这一张新单。|Unmet units through each planned arrival week, assuming one new order.')}</p>
 ${x.options.filter(o=>o.mode==='wait'&&o.joining!=null).map(o=>`<p>${T('等候方案可併入下期訂單|等候方案可并入下期订单|Next-cycle orders counted towards minimums')} · ${o.joining} ${T('箱|箱|cases')} · ${cash(o.joiningValue)} · ${T('只計本批貨物分攤運費|只计本批货物分摊运费|Freight allocated to this basket only')}</p>`).join('')}
 ${alternative}
 ${x.options.filter(o=>Object.keys(o.changes||{}).length).map(o=>`<p>${T(modes[o.mode])}　${Object.entries(o.changes).map(([k,v])=>esc(k)+' +'+v).join(' · ')}</p>`).join('')}
 <details><summary>${T('查看組內商品|查看组内商品|View basket')}</summary>${x.members.map(esc).join(' · ')}</details>
 <p>${T('箱數僅作運力估算。路線、提貨、加急、重量及裝載待核實。未計缺貨及過期損失。|箱数仅作运力估算。路线、提货、加急、重量及装载待核实。未计缺货及过期损失。|Case-based estimate. Routes, pickup, express, payload and fit unverified. Excludes shortage and expiry penalties.')}</p>`:''}
 <details open><summary>${T('逐週庫存 · 含草稿|逐周库存 · 含草稿|Weekly inventory · draft')}</summary>${weekly(x.timeline)}</details>
 <details><summary>${T('逐週庫存 · 不加新單|逐周库存 · 不加新单|Without new orders')}</summary>${weekly(x.base)}</details>`
}
})()
