;(()=>{
const oldNav=nav, oldPage=dashboard
const routes=['overview','cost','forecast','decision','risk/basket','learning/insights']
const dict={shipment:'所選運輸方案|所选运输方案|Chosen shipment',
 basis:'比較基準|比较基准|Reference',adjust:'餘下數量調整|其余数量调整|Other quantity edits',
 center:'成本與績效|成本与绩效|Cost & performance',overview:'績效總覽|绩效总览|Performance overview',costs:'成本改善|成本改善|Cost improvement',forecast:'預測評估|预测评估|Forecast evaluation',decision:'決策評估|决策评估|Decision evaluation',scenario:'情境與敏感度|情境与敏感度|Scenario & sensitivity',learning:'持續改善|持续改善|Learning & improvement',
 baseline:'規則基準|规则基准|Rule-based baseline',optimized:'成本優化|成本优化|Optimized plan',cost:'成本優先|成本优先|Cost priority',balanced:'平衡方案|平衡方案|Balanced plan',service:'服務優先|服务优先|Service priority',historical:'歷史買手方案|历史买手方案|Historical buyer plan',
 real:'真實資料|真实数据|Real data',backtest:'歷史回測|历史回测|Backtested',hybrid:'混合情境模擬|混合情境模拟|Hybrid simulation',test:'模擬演練|模拟演练|Simulated · TEST ONLY',pending:'待補資料|待补数据|Pending data',assumed:'假設參數|假设参数|Assumed',calculated:'計算值|计算值|Calculated',all:'全部|全部|All',
 sku:'SKU',supplier:'供應商|供应商|Supplier',coo:'產地|产地|COO',kind:'需求類型|需求类型|Demand type',abc:'銷售價值 ABC–XYZ|销售价值 ABC–XYZ|Sales value ABC–XYZ',regular:'常規|常规|Regular',variable:'高波動|高波动|Variable',intermittent:'間歇需求|间歇需求|Intermittent',zero:'零需求|零需求|Zero demand',unknown:'樣本不足|样本不足|Insufficient',source:'資料來源|数据来源|Source',version:'模型版本|模型版本|Model version',plan:'採購方案|采购方案|Plan',start:'開始|开始|From',end:'結束|结束|To',live:'合資格 20ft 建議|合资格 20ft 建议|Eligible 20ft basket',loaded:'從物流頁帶入|从物流页带入|From loading',basket:'比較批次|比较批次|Basket',h:'提前期|提前期|Horizon',group:'分組|分组|Breakdown',
 goods:'採購貨值|采购货值|Purchase',freight:'運費|运费|Freight',pallet:'托盤費|托盘费|Pallets',handling:'裝卸費|装卸费|Handling',other:'其他物流|其他物流|Other logistics',hold:'增量持貨費|增量持货费|Incremental holding',wait:'等待費|等待费|Waiting',emergency:'緊急採購附加費|紧急采购附加费|Emergency surcharge',loss:'缺貨損失|缺货损失|Stockout',risk:'預期風險成本|预期风险成本|Expected risk',fixed:'直接費用|直接费用|Direct',increment:'增量費用|增量费用|Incremental',
 known:'已量化成本|已量化成本|Known cost',total:'總成本|总成本|Total cost',savings:'估計少付|预计节省|Estimated savings',fill:'需求滿足率|需求满足率|Demand fill',lost:'未滿足件數|未满足件数|Shortage units',perUnit:'每件已滿足成本|每件已满足成本|Cost per fulfilled unit',ending:'期末存貨（件）|期末库存（件）|Ending units',endingValue:'期末存貨價值 WAC|期末库存价值 WAC|Ending value · WAC',unfilledCommitments:'期末未到貨承諾（件）|期末未到货承诺（件）|Outstanding units',demand:'需求|需求|Demand',ordered:'採購件數|采购件数|Ordered units',opening:'期初存貨|期初库存|Opening stock',delta:'少付金額|节省金额|Savings',reduction:'降幅|降幅|Reduction',exposure:'額外等候缺口|额外等候缺口|Wait exposure',
 agreement:'訂購決策一致率|订购决策一致率|Order agreement',coverage:'重建覆蓋率|重建覆盖率|Reconstruction coverage',precision:'精確率|精确率|Precision',recall:'召回率|召回率|Recall',f1:'F1',wape:'數量 WAPE|数量 WAPE|Quantity WAPE',timing:'日期 MAE（日）|日期 MAE（天）|Timing MAE · days',compliance:'限制合規率|限制合规率|Constraint compliance',match:'供應商一致率|供应商一致率|Supplier agreement',
 orderDate:'採購日期|采购日期|Order date',minimum:'MOQ · MOV',pool:'合併運輸|合并运输|Consolidation',dispatch:'發運日期|发运日期|Dispatch date',equipment:'櫃型及運輸模式|柜型及运输模式|Equipment & mode',joint:'聯合影響|联合影响|Combined effect',separate:'獨立發運|独立发运|Separate shipment',week:'同週合運|同周合运|Same-week consolidation',window:'跨週合運|跨周合运|Wait and combine',target:'最低滿足率|最低满足率|Min fill',rules:'違反限制|违反限制|Rule breach',missing:'參數缺失|参数缺失|Missing parameters',scope:'比較範圍|比较范围|Scope',
 freightFactor:'運費倍數|运费倍数|Freight factor',holdFactor:'持貨費倍數|持货费倍数|Holding factor',lossFactor:'缺貨費倍數|缺货费倍数|Shortage factor',delay:'統一延遲週數|统一延迟周数|Delay weeks',probability:'獨立風險概率|独立风险概率|Risk probability',severity:'每次損失 HK$|每次损失 HK$|Severity HK$',Selected:'選定模型|选定模型|Selected',company:'公司預測|公司预测|Company',Naive:'上週銷量|上周销量|Naive'}
const t=k=>k==='abc'?T('商品銷售貢獻與需求穩定性|商品销售贡献与需求稳定性|Sales contribution and demand stability'):T(Object.hasOwn(dict,k)?dict[k]:String(k)),usd=n=>n==null?'—':'HK$'+num(n,2),pp=n=>n==null?'—':num(n,2)+T(' 個百分點| 个百分点| percentage points'),ratio=n=>n==null?'—':pct(100*n)
const tabs=['overview','costs','forecast','decision','scenario','learning']
const defaults=()=>({start:'2024-12-30',end:'2026-12-31',sku:'',supplier:'',coo:'',kind:'',source:'all',version:'all',plan:'optimized',basis:'fixed',group:'abc',h:1})
let filters=defaults(),assume={},basket='live',tab=0,R,seq=0,offset=0
const section=(title,body)=>`<section class="panel"><h2>${title}</h2>${body}</section>`
const tag=k=>`<span class="stamp ${k}">${t(k)}</span>`
const warn=s=>`<p class="pWarn">${s}</p>`
const jump=(i,v)=>`<button data-section="${i}" class="pLink">${v} →</button>`
const rows=(head,a)=>table(head.map(k=>t(k)),a)
const chip=(l,v,b='')=>`<div><small>${l}</small><strong>${v}</strong><small>${b}</small></div>`
const chips=html=>`<div class="pMetrics">${html}</div>`
const select=(k,opts,v=filters[k])=>`<label>${t(k)}<select name="${k}">${opts.map(x=>Array.isArray(x)?opt(x[0],x[1],v):opt(x,t(x),v)).join('')}</select></label>`
const name=x=>{if(!x)return '—'
 const [method,box]=x.id?.split('-')||[]
 const kind=x.container||box
 return t(x.method||method)+' ｜ '+esc(lang===2?kind:kind?.replace('ft',' 尺櫃').replace('櫃',lang===1?'柜':'櫃'))}
const absent=()=>warn(R.stale?T('批次已變更，請在物流頁重新計算後送入。|批次已变更，请在物流页重新计算后送入。|Basket changed. Reopen loading and send the recalculated basket.'):T('目前篩選沒有可比較資料。可調整日期、來源或批次。|当前筛选没有可比较数据。可调整日期、来源或批次。|No comparable records. Check period, source or basket.'))
window.openPerformance=()=>{basket='loaded';filters=defaults();assume={};tab=1;filters.plan='shipment';go('performance/cost/basket')}
window.reviewOrder=id=>{portal.patch({order:id});basket=String(id);filters={...defaults(),plan:'shipment'};assume={};go('performance/cost/basket')}
dashboard=()=>{if(view!=='performance')return oldPage()
 tab=routes.findIndex(x=>x.split('/')[0]===portal.sub)
 if(portal.changed||portal.reset){portal.reset=false;
  filters=defaults();assume={};offset=0
  basket=portal.ctx.order?String(portal.ctx.order):portal.stored('basket07')||portal.ctx.stale?'loaded':'live'
  if(basket!=='live')filters.plan='shipment'
  else filters.sku=''
 }
 $('app').innerHTML=`<div id="perf"><div class="row"><div><div class="kicker">PARKnSHOP</div><h1>${T(portal.topics.performance[portal.sub])}</h1></div><div class="tools"><button id="pReset">${T('重設|重置|Reset')}</button><button id="pExport" class="primary" disabled>${T('匯出分析|导出分析|Export analysis')}</button></div></div><div id="tabs07"></div><div id="filter07"></div><div id="out07"></div></div>`
 $('pReset').onclick=()=>{filters=defaults();basket='live';assume={};offset=0;update()}
 $('pExport').onclick=()=>{
 const url=URL.createObjectURL(new Blob([JSON.stringify({filter:filters,assume,basket,simulationOnly:true,report:R},null,2)],{type:'application/json'}))
 const link=document.createElement('a');link.href=url;link.download='07-Report-'+R.stamp+'.json';link.click();portal.toast(T('分析檔已準備好|分析文件已准备好|Report ready'));setTimeout(()=>URL.revokeObjectURL(url),1000)}
 update()
}
async function update(){
 const ticket=++seq,el=$('out07');$('tabs07').innerHTML='';$('filter07').innerHTML=''
 $('pExport').disabled=true
 el.innerHTML=portal.loading()+`<p>${T('核對樣本與成本…|核对样本和成本…|Checking samples and costs…')}</p>`
 const stored=k=>JSON.parse(sessionStorage.getItem(k)||'null')
 try{
 const res=await fetch('/buyer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({business:true,op:'centre',source:stored('source14'),config:stored('buyer-config')||{},basket,filter:filters,assume,...(basket==='loaded'?stored('basket07'):{})})})
 if(!res.ok)throw Error()
 const data=await res.json()
 if(ticket!==seq||!el.isConnected)return
 R=data;if(data.stale&&basket==='loaded')portal.invalidate();$('pExport').disabled=!!data.stale;form();paint()
 }catch(e){if(el.isConnected&&ticket===seq)el.innerHTML=warn(T('未能完成計算。請檢查日期、參數及批次，或重設。|未能完成计算。请检查日期、参数及批次，或重置。|Check dates, inputs and basket or reset.'))}
}
function form(){
 const single=[1,4].includes(tab)
 const opts=['live',...(sessionStorage.getItem('basket07')||portal.ctx.stale?['loaded']:[]),...R.records.map(r=>[String(r.id),T('模擬批次|模拟批次|Batch')+' '+r.id+'　'+name({id:r.plan})])]
 $('filter07').innerHTML=`<form id="controls07">
 ${['start','end'].map(k=>`<label>${t(k)}<input name="${k}" type="date" required value="${esc(filters[k])}"></label>`).join('')}
 <label>SKU<input type="search" name="sku" placeholder="${t('all')}" value="${esc(filters.sku)}"></label>
 ${select('supplier',[['',t('all')],...R.suppliers])}${select('coo',[['',t('all')],...R.countries])}
 ${select('source',['all','real','backtest','hybrid','test'])}
 ${select('version',['all',['0.4.1',T('銷量預測|销量预测|Forecast model')],['0.8.0',T('採購模型|采购模型|Planning model')],['D0','ABC · TEST ONLY']])}
 ${select('plan',[...(basket==='live'?[]:['shipment']),'baseline','optimized','cost','balanced','service',['historical',t('historical')+' · '+t('pending')]])}
 ${select('basket',opts,basket)}
 ${select('basis',[['fixed',T('本批分運|本批分运|Same basket · separate')],['rules',T('原始建議分運|原始建议分运|original · separate')]])}
 ${select('kind',[['',t('all')],'regular','variable','intermittent','zero','unknown'])}
 ${select('h',[1,4,8,12,16].map(n=>[n,n+' '+weeks()]))}
 ${select('group',['abc','sku','supplier','coo','kind'])}
 <button class="primary" id="apply07">${T('套用篩選|应用筛选|Apply filters')}</button></form>
 ${single?`<p class="pFoot">${T('單批承諾全額計入，不含後續補貨。觀察週數只影響庫存和缺貨。|单批承诺全额计入，不含后续补货。观察周数只影响库存和缺货。|Full basket commitment, no replenishment. Window affects stock and shortages.')}</p>`:''}`
 const form=$('controls07')
 for(const key of ['basket','plan','basis','group','h','kind']){
 const control=form.elements[key]
 control.parentElement.hidden=['basket','plan','basis'].includes(key)?!single:['group','h'].includes(key)?![2,5].includes(tab):tab===3
 }
 if(single)$('apply07').insertAdjacentHTML('beforebegin',`<label>${T('觀察週數|观察周数|Observation weeks')}<input type="number" name="weeks" min="1" max="40" required value="${assume.weeks||40}"></label>`)
 $('controls07').oninput=()=>{$('pExport').disabled=true;$('out07').innerHTML=warn(T('請套用新篩選。|请应用新筛选。|Apply the new filters.'))}
 $('controls07').onsubmit=e=>{e.preventDefault();const f=Object.fromEntries(new FormData(e.target));if(basket!==f.basket){assume={};f.plan=f.basket==='live'?'optimized':'shipment'}if(f.weeks){if(+f.weeks!==40)assume.weeks=+f.weeks;else delete assume.weeks;delete f.weeks}
 basket=f.basket;delete f.basket;filters={...f,h:+f.h};offset=0;update()}
}
function paint(){
 if(tab===3)fetch('/buyer',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op:'ledger',config:portal.stored('buyer-config')||{}})}).then(r=>r.json()).then(({drill:d})=>{if($('drillStats')&&d)$('drillStats').innerText=T('完整快照|完整快照|Complete snapshots')+' '+d.available+' / '+d.n+'　'+T('評分樣本|评分样本|Scored sample')+' '+d.scored+'　WAPE '+num(d.wape,3)+'　'+T('貨櫃一致率|货柜一致率|Container agreement')+' '+num(d.container,3)})

 $('out07').innerHTML=[overview,costs,forecast,decision,scenario,learning][tab]()
 if(Object.keys(assume).length&&[0,1].includes(tab)){
 $('out07').insertAdjacentHTML('afterbegin',`<p class="pWarn">${T('已套用單批試算參數，未改動原裝櫃方案。|已应用单批试算参数，未改动原装柜方案。|Scenario rates applied. Original shipment unchanged.')} <button id="baseRates">${T('恢復原條件|恢复原条件|Restore rates')}</button></p>`)
 $('baseRates').onclick=()=>{assume={};update()}
 }
 $('perf').querySelectorAll('[data-section]').forEach(b=>b.onclick=()=>{go('performance/'+routes[+b.dataset.section])})
 if(tab===1&&basket==='loaded'&&R.comparison?.selected&&filters.plan==='shipment'&&!Object.keys(assume).length){
 const b=portal.stored('basket07'),x=R.comparison.selected
 const ready=b&&b.token&&x.id===b.id&&b.stamp===R.stamp&&!Object.keys(assume).length&&b.params.lines.length===R.basketLines.length&&!x.issues.length
 $('out07').insertAdjacentHTML('afterbegin',`<section class="panel"><div class="row"><b>${name(x)}　${T('裝櫃原總額|装柜原总额|Shipment total')} ${usd(x.rawTotal)} · ${T('增量口徑|增量口径|Incremental basis')} ${usd(x.known)}</b><button class="primary" id="verifyPO" ${ready?'':'disabled'}>${T('確認模擬建議|确认模拟建议|Approve simulation')} →</button></div><details><summary>${T('核對箱數及到倉日|核对箱数及到仓日|Check quantities and arrival')}</summary>${table(['SKU',t('supplier'),'COO',T('箱數|箱数|Cases'),units(),T('到倉|到仓|DC arrival')],R.basketLines.map(l=>[esc(l.sku),esc(l.supplier),esc(l.coo),num(l.boxes),num(l.boxes*l.pack),esc(b?.timing?.find(t=>t.sku===l.sku)?.eta||'—')]))}<small>${esc(R.trace?.decisionID)}</small></details><p id="batchMsg">${T('確認只適用於原批次全數貨品及原費率，增量口徑扣除無新單持貨費。|确认仅适用于原批次全部商品和原费率，增量口径扣除无新单持货费。|Approval requires the full original basket and rates. Incremental cost excludes no-order holding.')}</p></section>`)
 $('verifyPO').onclick=async e=>{e.target.disabled=true;try{await confirmBatch(b)}catch(err){$('batchMsg').textContent=err.message}}
 }
 if($('more07'))$('more07').onclick=()=>{offset+=25;paint()}
 if($('prev07'))$('prev07').onclick=()=>{offset-=25;paint()}
 if($('whatif'))$('whatif').oninput=()=>{$('pExport').disabled=true;for(const n of document.querySelectorAll('#out07 .panel:not(:has(#whatif))'))n.hidden=true}
 if($('whatif'))$('whatif').onsubmit=e=>{e.preventDefault();const values={wac:{},included:{}}
 for(const [k,v] of new FormData(e.target))if(v!==''){if(k.startsWith('incl.'))values.included[k.slice(5)]=v;else if(k.startsWith('wac.'))values.wac[k.slice(4)]=+v;else values[k]=+v}
 if(assume.weeks)values.weeks=assume.weeks;assume=values;update()}
 if($('clear07'))$('clear07').onclick=()=>{assume={};update()}
}
function overview(){
 const c=R.comparison,x=c?.selected,f=R.forecast?.scores.find(s=>s.model==='Selected')
 return `<p>${T('團隊暫定優先次序 · 成本改善 → 預測準確度 → 買手決策一致性。公司尚未確認權重。|团队暂定优先顺序 · 成本改善 → 预测准确度 → 买手决策一致性。公司尚未确认权重。|Team priorities · cost, forecast quality, buyer alignment. No company weights confirmed.')}</p>`+
 section(tag('hybrid')+' '+t(filters.plan),!x?absent():chips(chip(t('known'),usd(x.known),name(x))+chip(t('savings'),usd(x.savings),ratio(x.reduction))+chip(t('fill'),ratio(x.fill),change(x))+chip(t('lost'),num(x.lost,1),t('demand')+' '+num(x.demand,1)+' '+units()))+
 warn(T('只追蹤這一批新單 40 週，不含後續補貨。只比較已量化項目，不能當作百佳實際節省。|只跟踪这一批新单 40 周，不含后续补货。仅比较已量化项目，不能当作百佳实际节省。|One new basket over 40 weeks without future replenishment. Quantified costs only. No actual company savings.')+' '+t('missing')+' · '+(x.missing.map(t).join(' · ')||'—')+(x.pending.length?' · '+T('合運路線待確認|合运路线待确认|Unverified consolidation'):''))
 +jump(1,t('costs')))+
 `<div class="split">${section(tag('backtest')+' '+t('forecast'),(f?chips(chip('WAPE',pct(f.wape),'n = '+num(f.n))+chip('FVA',pp(f.fva),t('Naive'))):absent())+jump(2,t('forecast')))}
 ${section(tag('pending')+' '+t('decision'),`<p>${T('尚無完整企業決策機會、未下單記錄及有效報價。|尚无完整企业决策机会、未下单记录及有效报价。|Enterprise opportunities, no-order events and valid quotations are missing.')}</p>`+jump(3,t('decision')))}</div>`+
 (R.real?section(tag('real')+' 2025',`<p>${num(R.real.sku)} SKU · ${num(R.real.count)} ${T('有效商品週|有效商品周|valid item-weeks')} · ${num(R.real.units)} ${units()} · ${R.workbook}</p>`):'')
}
function trend(a,b,labels,fmt=usd){
 const val=[...a,...b].filter(x=>x!=null),max=Math.max(1,...val),px=i=>80+870*i/Math.max(1,a.length-1),py=v=>148-130*v/max
 const path=(data,color)=>data.map((v,i)=>v==null?'':`${i&&data[i-1]!=null?`<line x1="${px(i-1)}" y1="${py(data[i-1])}" x2="${px(i)}" y2="${py(v)}" stroke="${color}" stroke-width="2.5"/>`:''}<circle cx="${px(i)}" cy="${py(v)}" r="3.6" fill="${color}"><title>${labels[i]} · ${fmt(v)}</title></circle>`).join('')
 return `<svg viewBox="0 0 1000 180" style="width:100%" role="img" aria-label="${labels[0]} – ${labels.at(-1)}"><text x="0" y="18">${fmt(max)}</text><path d="M80 25V148H955" stroke="#dfe6ef" fill="none"/>${path(a,'#244f93')}${path(b,'#00796c')}${labels.map((x,i)=>i%Math.ceil(a.length/8)?'':`<text x="${px(i)}" y="170" text-anchor="middle">${x}</text>`).join('')}</svg>`
}
const change=x=>pp(x.serviceChange==null?null:x.serviceChange*100)
const formula=e=>lang===2?e.formula:T({
goods:'箱數 × 箱規 × 每件報價|箱数 × 箱规 × 每件报价',freight:'櫃數 × 櫃費，拼箱按噸或立方米較高者|柜数 × 柜费，拼箱按吨或立方米较高者',pallet:'托盤數 × 單價|托盘数 × 单价',handling:'箱數 × 單價|箱数 × 单价',other:'發運批次 × 附加費|发运批次 × 附加费',hold:'各週較無新單增加的結存 × 費率|各周较无新单增加的结存 × 费率',wait:'等候箱週 × 費率|等候箱周 × 费率',emergency:'整批另收，不含貨值及運費|整批另收，不含货值及运费',loss:'（短缺件數 + 不重複的等候缺口）× 費率|（短缺件数 + 不重复的等候缺口）× 费率',risk:'批次 × 概率 × 獨立損失|批次 × 概率 × 独立损失'
}[e.key])
function costs(){
 const c=R.comparison,x=c?.selected
 const execution=R.execution?(R.frozenInputs?'':warn(T('舊單缺少完整決策快照，回放採用可重建資料。|旧单缺少完整决策快照，回放采用可重建数据。|Earlier order without frozen inputs. Replay uses reconstructed data.')))+section(tag('hybrid')+' '+T('訂單履行 · 原情境費率|订单履行 · 原情境费率|Order execution · original rates'),
 rows(['sku','ordered',T('最新預計|最新预计|Latest expected'),T('已到倉|已到仓|Received'),T('原缺口|原缺口|Original shortage'),T('更新缺口|更新缺口|Revised shortage'),T('持貨及缺貨成本變化|持货及缺货成本变化|Holding & shortage change')],R.execution.map(v=>[esc(v.sku),num(v.ordered),num(v.expected),num(v.received),num(v.before,1),num(v.after,1),usd(v.change)]))+
 warn(T('上表按最新分批到貨重算。下方重播原批次的方案，不將該訂單重複加入在途。|上表按最新分批到货重算。下方重播原批次的方案，不将该订单重复加入在途。|Above uses updated receipts. Below replays the initial basket without counting its own PO as inbound.'))):''
 if(!c)return execution+absent()+(R.basketLines?warn(T('請檢查 20ft 基準是否可裝載，或有否相同箱規的建議。|请检查 20ft 基准是否可装载，或是否有相同箱规的建议。|Check 20ft feasibility and a comparable case pack.')):'')
 const plans=execution+section(tag('hybrid')+' '+t('plan'),rows(['plan',t('scope'), 'known','savings','reduction','fill',T('滿足率變化|满足率变化|Fill change'),'lost'],Object.entries(c.roles).sort(([a],[b])=>Number(b==="optimized")-Number(a==="optimized")).map(([k,p])=>{
 const r=[t(k),p?name(p):t(k==='historical'?'pending':'rules'),usd(p?.known),usd(p?.savings),ratio(p?.reduction),ratio(p?.fill),p?change(p):'—',num(p?.lost,1)]
 r.chosen=k==="optimized"&&p&&!p.pending.length&&!p.reasons.length;return r}))+
 warn(T('按已量化成本比較。未達基準服務或期末條件不報節省。不同策略可選中同一方案。|按已量化成本比较。未达基准服务或期末条件不报节省。不同策略可选中同一方案。|Compare quantified costs only. Savings withheld below service or terminal guardrails. Strategies may coincide.'))+
 `<details><summary>${T('所有候選與排除原因|所有候选与排除原因|All candidates & exclusions')}</summary>${rows(['plan','known','fill','savings','rules','pending'],c.candidates.map(p=>[name(p),usd(p.known),ratio(p.fill),usd(p.savings),[...p.reasons.map(t),...p.issues.map(esc)].join(' · ')||'—',p.issues.length||p.reasons.length?T("排除，核對限制|排除，核对限制|Excluded, check terms"):p.pending.length?T("核實路線及提貨|核实路线及提货|Check route and pickup"):T("可行|可行|Eligible")]))}</details>`)
 if(!x)return plans+warn(filters.plan==='historical'?t('pending'):T('沒有通過比較條件的方案，請展開候選查看原因。|没有通过比较条件的方案，请展开候选查看原因。|No eligible option. Expand candidates for reasons.'))
 const b=c.baseline,z=c.attribution,limit=Math.max(1,...x.items.concat(b.items).map(i=>i.amount||0))
 const bar=(v,color)=>`<div class="charge">${usd(v)}<i style="width:${100*v/limit}%;background:${color}"></i></div>`
 const path=[{key:'baseline',cost:b.known},...z.actions,{key:filters.plan,cost:x.known}]
 const low=Math.min(...path.map(i=>i.cost)),span=Math.max(1,Math.max(...path.map(i=>i.cost))-low)
 const step=(i,j)=>{let prev=i.delta==null?low:path[j-1].cost
 return `<div class="step"><span>${t(i.key)}${i.issues?.length?` · ${t('rules')}`:''}</span><div><i style="left:${98*(Math.min(prev,i.cost)-low)/span}%;width:${98*Math.abs(prev-i.cost)/span}%;background:${i.delta==null?'#465fa2':i.delta<0?'#cc6237':'#00796c'}"></i></div><b>${usd(i.delta??i.cost)}</b></div>`}
 return plans+(x.pending.length?warn(T('路線、提貨或相容性仍待驗證。|路线、提货或兼容性仍待验证。|Routes, pickup or compatibility pending.')):'')+
 section(T('比較對象|比较对象|Comparison')+'　'+name(x)+' · '+x.mode+' · '+num(x.scope.length)+' SKU',rows(['','baseline',filters.plan],['demand','opening','ordered','lost','exposure','ending','unfilledCommitments','endingValue','perUnit','known','total'].map((k,j)=>[t(k),...[b,x].map(v=>j>=7?usd(v[k]):num(v[k],1))]))+
 `<p>${t('missing')} · ${x.missing.map(t).join(' · ')||'—'}${x.endingValue==null?' · WAC':''}</p>`+
 warn(T('未量化風險包括實際延誤、短交及過期。每件成本以已量化費用除以已滿足需求。|未量化风险包括实际延误、短交及过期。每件成本以已量化费用除以已满足需求。|Unquantified risks include actual delay, short shipment and expiry. Unit cost uses known cost over fulfilled demand.')))+
 section(T('成本明細（基準減所選）|成本明细（基准减所选）|Cost breakdown (baseline less selected)'),rows(['','baseline',filters.plan,'Δ HKD'],x.items.map((e,j)=>[t(e.key),bar(b.items[j].amount,'#244f93'),bar(e.amount,'#00796c'),usd(z.expense[e.key])]))+
 `<p class="pKey"><span class="seriesKey" style="--series:#244f93">${t('baseline')}</span> <span class="seriesKey" style="--series:#00796c">${t(filters.plan)}</span> ${x.weeks} ${weeks()} · HKD</p>`+trend(b.trend,x.trend,b.trend.map((_,i)=>'W'+(i+1))))+
 section(T('成本差額來源|成本差额来源|Sources of cost difference')+' · Δ '+usd(z.diff),`<p>${T('逐步切換，正數代表少付。橫軸起點|逐步切换，正数代表少付。横轴起点|Sequential switches, positive means lower cost. Axis starts at')} ${usd(low)}</p>`+path.map(step).join('')+
 warn((filters.basis==='rules'?T('從 原始建議依次切換來源、採購與備貨日、單品門檻及其餘數量。供應商門檻只作合規檢查。各步已含庫存與風險，請勿重複相加。|从 原始建议依次切换来源、采购与备货日、单品门槛及其余数量。供应商门槛仅作合规检查。各步已含库存与风险，请勿重复相加。|Switch source, PO and ready dates, item minimums and residual units. Supplier minimums are eligibility checks. Steps include stock and risk. Do not add breakdowns.'):T('固定供應商、訂購日及門檻。庫存和風險影響已包含在各步。下列各表為同一差額的不同拆分，切勿相加。|固定供应商、订购日及门槛。库存和风险影响已包含在各步。下列各表为同一差额的不同拆分，切勿相加。|Source, PO date and minimums held constant. Steps include inventory and risk. These breakdowns explain the same delta. Do not add them.')))+
 rows(['sku','supplier','coo','baseline',filters.plan,'Δ HKD','ending','endingValue'],z.lines.map(l=>[esc(l.sku),(l.originalSupplier!==l.supplier?esc(l.originalSupplier)+' → ':'')+esc(l.supplier),esc(l.coo),usd(l.base),usd(l.current),usd(l.delta),num(l.ending,1),usd(l.value)]))+
 rows(['supplier','Δ HKD'],z.suppliers.map(l=>[esc(l.name),usd(l.delta)])))+
 '<details><summary>'+T('計算明細|计算明细|Calculation details')+'</summary>'+section(t('calculated'),(x.rawTotal==null?'':`<p>${T("物流|物流|Logistics")} · ${usd(x.rawTotal)}　−　${T('無新單持貨成本|无新单持货成本|No-order holding')} ${usd(x.baseHolding)}　+　 ${T('情境調整|情境调整|scenario adjustments')} ${usd(x.known-x.rawTotal+x.baseHolding)}</p>`)+
 rows(['','HKD',t('source'),T('數量 × 單價|数量 × 单价|Quantity × rate'),T('公式|公式|Formula'),T('已包含於|已包含于|Included in')],x.items.map(e=>[t(e.key)+'<br>'+t(e.category),usd(e.amount),(e.key==='goods'?T('情境單價|情境单价|Scenario price'):esc(({'03':T('採購計劃|采购计划|Planning'),'05':T('運輸|运输|Transport'),'07':T('情境|情境|Scenario')})[e.origin]||e.origin))+' · '+t(({'Pending Data':'pending',Calculated:'calculated',Assumed:'assumed'})[e.source]),num(e.detail.quantity,2)+' '+e.unit+' × '+esc(e.detail.rate==null?'—':JSON.stringify(e.detail.rate)),formula(e),e.includedIn?t(e.includedIn):'—'])))+'</details>'
}
function forecast(){
 const f=R.forecast
 const base=R.regression?section('2025 · '+T('固定全量基準（不隨篩選）|固定全量基准（不随筛选）|Fixed full regression · unfiltered'),rows(['','n','WAPE','Bias'],R.regression.map(a=>[esc(a.model),num(a.n),pct(a.wape),bias(a.bias)]))):''
 if(!f?.n)return absent()+base
 const error=k=>f.scores.find(x=>x.model===k)?.wape,co=error('company'),sys=error('Selected')
 return chips(chip(T('公司預測誤差|公司预测误差|Company error'),pct(co),'WAPE')+chip(T('系統預測誤差|系统预测误差|System error'),pct(sys),'WAPE')+chip(T('改善（公司減系統）|改善（公司减系统）|Change (company less system)'),co==null||sys==null?'—':pp(co-sys)))+
 section(tag('backtest')+' '+f.period.join(' – ')+'　'+f.h+' '+weeks()+' · '+num(f.sku)+' SKU',
 `<details><summary>${T("誤差及計算口徑|误差及计算口径|Error measures")}</summary><p>${hint()} ${T('各模型共用完整樣本，多週按整段總量評估。FVA 為上週銷量法 WAPE 減模型 WAPE。|各模型共用完整样本，多周按整段总量评估。FVA 为上周销量法 WAPE 减模型 WAPE。|Common samples. Multi-week scores use horizon totals. FVA is Naive WAPE less model WAPE.')}</p>`+
 rows(['','n','WAPE','Bias','MAE','RMSE','FVA'],f.scores.map(a=>[t(a.model),num(a.n),pct(a.wape),bias(a.bias),num(a.mae,2),num(a.rmse,2),pp(a.fva)]))+
 `</details><h3>${t('Selected')} · WAPE</h3>`+trend(f.trend.map(a=>a.wape),[],f.trend.map(a=>'W'+a.week),pct))+
 section(t(filters.group)+'　'+t('Selected'),`<p>${T('分類凍結於第 32 週。ABC 按銷量 × ASP 累計 80%、95% 分界，XYZ 按銷量變異系數 0.5、1 分界。? 表示不足 8 週。|分类冻结于第 32 周。ABC 按销量 × ASP 累计 80%、95% 分界，XYZ 按销量变异系数 0.5、1 分界。? 表示不足 8 周。|Frozen W32. ABC by sales × ASP at 80% and 95%, XYZ by volume CV at 0.5 and 1. ? means under eight observations.')}</p>`+
 rows([filters.group,'SKU','n',units(),'WAPE','Bias','MAE','RMSE','FVA'],f.groups.slice(offset,offset+25).map(a=>[filters.group==='kind'?t(a.label):esc(a.label),num(a.sku),num(a.n),num(a.sales),pct(a.wape),bias(a.bias),num(a.mae,2),num(a.rmse,2),pp(a.fva)]))+
 `<button id="prev07" ${offset?'':'disabled'}>←</button> ${offset+1}–${Math.min(offset+25,f.groups.length)} · ${num(f.groups.length)} <button id="more07" ${offset+25>=f.groups.length?'disabled':''}>→</button>`)+base
}
function decision(){
 const d=R.drill
 return section(tag('pending')+' '+t('historical'),T('需補齊採購機會、未下單記錄、當時庫存及訂單明細。重建覆蓋率只反映資料完整程度。|需补齐采购机会、未下单记录、当时库存及订单明细。重建覆盖率只反映数据完整程度。|Need review opportunities, explicit no-orders, as-of stock and PO lines. Coverage measures reconstructability only.'))+
 rows([T('評估項目|评估项目|Measure'),T('狀態|状态|Status')],['採購數量|采购数量|Order quantity','下單時機|下单时机|Timing','供應商選擇|供应商选择|Supplier choice','約束合規|约束合规|Compliance','供貨與成本影響|供货与成本影响|Service and cost'].map(x=>[T(x),t('pending')]))+
 '<details><summary>TEST ONLY · D0K1</summary><div id="drillStats"></div>'+
 (!d?.events.length?absent():section(tag('test')+' D0 · n = '+d.n,warn(T('只檢查整箱及 MOQ。分母為零時不評分。有效樣本中未下單次數|只检查整箱及 MOQ。分母为零时不评分。有效样本中未下单次数|Only pack and MOQ checked. Zero denominators are unscored. Valid no-order cases')+' · '+d.negative)+
 rows(['',T('分子|分子|Numerator'),T('分母|分母|Denominator'),T('結果|结果|Result')],d.metrics.map(v=>[t(v.key==='supplier'?'match':v.key),num(v.num),num(v.den),v.key==='timing'?num(v.value,2):ratio(v.value)]))+
 rows(['ID',T('決策日|决策日|Decision date'),t('supplier'),t('coo'),T('演練記錄|演练记录|Fixture'),T('自主預測|自主预测|Autonomous'),t('coverage')],d.events.map(v=>[esc(v.id),v.date,esc(v.supplier),esc(v.coo),num(v.actual),num(v.pred),v.complete?'✓':t('pending')]))))+'</details>'
}
function scenario(){
 const inputs=[['freightFactor',5,1],['holdFactor',5,1],['lossFactor',5,1],['delay',4,0],['target',1],['other',1e9],['emergency',1e9],['probability',1],['severity',1],...(R.basketLines||[]).map(l=>['wac.'+l.sku,1e9])]
 const x=R.comparison?.selected
 const parents=['other','emergency','risk'].map(k=>select('incl.'+k,[['',T('獨立計算|独立计算|Separate')],...['goods','freight','handling'].map(v=>[v,T('已包含於|已包含于|Included in')+' '+t(v)])],assume.included?.[k]||'').replace('incl.'+k,t(k))).join('')
 return section(tag('assumed')+' '+t('scenario'),`<p>${T('目標及概率填 0 至 1。其他物流按每批發運計，緊急附加費按整張清單計。只填尚未計入的獨立費用，留空表示未知。WAC 只估值。|目标及概率填 0 至 1。其他物流按每批发运计，紧急附加费按整张清单计。只填尚未计入的独立费用，留空表示未知。WAC 只估值。|Target and probability range from 0 to 1. Other logistics per dispatch, emergency per basket. Enter only independent charges. Blank means unknown. WAC only values stock.')}</p>
 <form id="whatif">${inputs.map(([k,m,v])=>`<label>${k.startsWith('wac.')?'WAC · '+esc(k.slice(4)):t(k)}<input type="number" min="0" max="${m}" step="${k==='delay'?1:'any'}" name="${esc(k)}" value="${(k.startsWith('wac.')?assume.wac?.[k.slice(4)]:assume[k])??v??''}"></label>`).join('')}${parents}<button class="primary">${T('重新計算|重新计算|Recalculate')}</button><button id="clear07" type="button">${T('清除假設|清除假设|Clear assumptions')}</button></form>`)+
 (!x?absent()+jump(1,t('costs')):section(tag('hybrid')+' '+name(x),chips(chip(t('known'),usd(x.known))+chip(t('savings'),usd(x.savings))+chip(t('fill'),ratio(x.fill))+chip(t('lost'),num(x.lost,1)))+
 `<h3>${T('固定方案 · 單一費率調整|固定方案 · 单一费率调整|Fixed plans · one rate at a time')}</h3>`+
 rows(['','×','baseline',filters.plan,'Δ HKD'],R.sensitivity.map(l=>[t(l.field),l.factor,usd(l.baseline),usd(l.current),usd(l.delta)]))+jump(1,t('costs'))))
}
function learning(){
 const x=R.comparison?.selected,f=R.forecast?.groups.filter(a=>a.fva!=null&&a.fva<0).sort((a,b)=>a.fva-b.fva)
 return section(tag('calculated')+' '+t('learning'),`<h3>01　${T('補齊報價與路線|补齐报价与路线|Confirm quotes & routes')}</h3>${x?`<p>${t('missing')} · ${x.missing.map(t).join(' · ')||'—'}　${t('pending')} · ${x.pending.length}</p>`:absent()}${jump(4,t('scenario'))}
 <h3>02　${T('優先複核低於上週銷量法的組別|优先复核低于上周销量法的组别|Review groups below Naive first')}</h3>
 ${f?rows([filters.group,'n','FVA'],f.slice(0,5).map(a=>[filters.group==='kind'?t(a.label):esc(a.label),num(a.n),pp(a.fva)]))+'<p>FVA &lt; 0 · '+f.length+'</p>':absent()}${jump(2,t('forecast'))}
 <h3>${T('保留採購決策與理由，按未來新週驗證，避免重新調整測試期。|保留采购决策与理由，按未来新周验证，避免重新调整测试期。|Log decisions and reasons. Validate on fresh weeks and keep the holdout frozen.')}</h3>${jump(3,t('decision'))}`)
}
})()
