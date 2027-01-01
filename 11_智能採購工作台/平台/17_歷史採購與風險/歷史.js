;(()=>{
const previous=dashboard,prior=nav
const L={
 volatility:'需求波幅來源|需求波幅来源|Demand variability',prior:'優先使用過往誤差|优先使用过往误差|Use prior errors first',assumed:'採用輸入值|采用输入值|Use assumption',
 
 title:'歷史採購回測|历史采购回测|Procurement backtest',run:'運行實驗|运行实验|Run experiment',cancel:'取消|取消|Cancel',review:'複核週期|复核周期|Review interval',cost:'經濟成本|经济成本|Economic cost',cash:'採購現金支出|采购现金支出|Purchase outlay',hold:'每件每週持貨費|每件每周持货费|Holding per unit / wk',freight:'每櫃運費|每柜运费|Freight per 20ft',prob:'延誤概率|延误概率|Delay probability',delay:'延誤週數|延误周数|Delay weeks',service:'最低滿足率|最低满足率|Minimum fill',scale:'需求倍率|需求倍率|Demand scale',lead:'交期|交期|Lead time',safety:'安全存貨|安全库存|Safety buffer',loss:'缺貨單價|缺货单价|Unit shortage cost',price:'單價及期初 WAC|单价及期初 WAC|Price & initial WAC',stock:'初始存貨|初始库存|Opening cover',po:'期初未交訂單|期初未交订单|Initial PO cover',poETA:'期初訂單到貨偏移|期初订单到货偏移|Initial PO offset',partial:'遲交比例（模擬上限）|迟交比例（模拟上限）|Partial (MC max)',fuel:'運費波幅|运费波幅|Freight range',error:'需求誤差標準差|需求误差标准差|Demand error SD',jitter:'額外交期波幅|额外交期波幅|Lead jitter',seed:'隨機種子|随机种子|Random seed',runs:'模擬次數|模拟次数|Paths',pack:'缺失箱規假設|缺失箱规假设|Fallback pack',capacity:'假設容量|假设容量|Fallback capacity',mode:'實驗|实验|Experiment',core:'四組對照|四组对照|Core arms',mc:'蒙地卡羅模擬|蒙特卡洛模拟|Monte Carlo',sweep:'敏感度分析|敏感度分析|Sensitivity',sku:'SKU',supplier:'供應商|供应商|Supplier',coo:'產地|产地|COO',start:'起始週|起始周|Start week',end:'結束週|结束周|End week',model:'預測模型|预测模型|Forecast model',policy:'採購策略|采购策略|Purchasing',batch:'比較提前合單|比较提前合单|Compare batching',buffer:'比較延誤緩衝|比较延误缓冲|Compare buffer',short:'缺貨處理|缺货处理|Unmet demand',lost:'流失銷售|流失销售|Lost sales',backorder:'欠單結轉|欠单结转|Backorder',rule:'BAEFAA 900 箱|BAEFAA 900 箱|BAEFAA 900 cases',cap:'最高容量|最大容量|Capacity',min:'最低訂量|最低订量|MOQ',both:'兩者適用|两者适用|Both',moq:'SKU MOQ',mov:'SKU MOV',supQ:'PO MOQ',supV:'PO MOV',
 main:'成本與服務|成本与服务|Cost & service',timeline:'逐週追查|逐周追查|Weekly decisions',risk:'盈虧平衡|盈亏平衡|Break-even',learn:'持續改善|持续改善|Learning',fill:'即時滿足率|即时满足率|Immediate fill',gap:'缺口件數|缺口件数|Unmet units',reserve:'期末保障缺口|期末保障缺口|Terminal gap',back:'期末欠單|期末欠单|Backlog',minimum:'未達門檻|未达门槛|Below minimum',missing:'資料中斷|数据中断|Data gap',dominated:'受支配|受支配|Dominated',all:'全部|全部|All',units:'採購件數|采购件数|Ordered',orders:'供應商訂單|供应商订单|Supplier POs',lines:'訂購行次|订购行次|Order lines',bins:'估計櫃數|估计柜数|Est. containers',shipping:'運費|运费|Freight',ending:'期末庫存|期末库存|Closing stock',outstanding:'未到貨件數|未到货件数|Open units',commitments:'承諾貨值|承诺货值|Committed',inventoryValue:'期末貨值|期末货值|Closing value',holding:'持貨|持货|Holding',penalty:'缺貨費|缺货费|Shortage fee',provision:'期末風險準備|期末风险准备|Terminal provision',adjust:'庫存及承諾調整|库存及承诺调整|Stock & PO adjustment',demand:'觀察需求|观察需求|Demand proxy',cumulative:'累計成本|累计成本|Cumulative cost',week:'週|周|Week',delta:'成本差額|成本差额|Cost difference',forecast:'預測|预测|Forecast',economic:'成本|成本|Cost',holdout:'時間外測試|时间外测试|Holdout',normal:'普通方案|普通方案|Standard',early:'提前方案|提前方案|Early',retry:'重試|重试|Retry',above:'高於門檻選提前|高于门槛选提前|Early above threshold',below:'低於門檻選提前|低于门槛选提前|Early below threshold',tie:'相同|相同|Tie',empty:'沒有合資格樣本|无合资格样本|No eligible items',limit:'請縮小範圍或減少次數|请缩小范围或减少次数|Reduce scope or paths',weeks:'檢查週次。Selected 須由第 33 週開始或之後。|检查周次。Selected 须从第 33 周开始或以后。|Check range. Selected starts at W33 or later.',cancelled:'已取消|已取消|Cancelled',interrupted:'已中斷|已中断|Interrupted'}
const tr=k=>T(L[k]||String(k)),cash=v=>v==null?'—':'HK$'+num(v/100,2),rate=v=>v==null?'—':pct(v*100)
const panel=(h,s)=>`<section class="panel"><h2>${h}</h2>${s}</section>`
const grid=(heads,values)=>table(heads.map(tr),values)
const note=s=>`<p class="context">${s}</p>`
const options=(a,v)=>a.map(k=>opt(k,k===''?tr('all'):tr(k),v)).join('')
const colors=['#235cb9','#7942b1','#ffd229','#087951']
const armKey=(arm,i)=>`<span class="seriesKey armKey" data-arm="${arm}" style="--series:${colors[i]}">${arm}</span>`
const tabs=['main','timeline','risk','sweep','mc','learn']
let link=new URLSearchParams(location.search).get('experiment'),init,p,report,tab=0,timer,jid,week,arm='D',detail=[],riskProfile={lead:1,delay:1,prob:20,loss:5,scale:100,safety:0,moq:1,mov:1,freight:100,hold:1},request=0
let snapshot, scenario='',targetArm='D',baseResult,dirty=false,serial=0
const presets=[
 ['default','預設採購情境|默认采购情境|Default purchasing',{}],
 ['abc','ABC 原版驗證|ABC 原版验证|Original ABC verification',{}],
 ['late1','延誤一週|延误一周|One week late',{prob:100,delay:1}],
 ['late2','延誤兩週|延误两周|Two weeks late',{prob:100,delay:2}],
 ['split','部分交付 · 30% 延一週|部分交付 · 30% 延一周|Partial · 30% one week later',{partial:30}],
 ['solo','禁止混櫃 · C|禁止混柜 · C|Separate only · C',{}],
 ['mix','同產地混櫃（同供應商）· D|同产地混柜（同供应商）· D|Same COO & supplier · D',{}],
 ['fee','運費增加 50%|运费增加 50%|Freight +50%',a=>({freight:a.freight*1.5})],
 ['volume','需求增加 30%|需求增加 30%|Demand +30%',a=>({scale:a.scale*1.3})],
 ['min','最低訂量增加 10 箱|最低订量增加 10 箱|MOQ +10 cases',a=>({moq:a.moq+10})],
 ['safe','安全庫存增加一週|安全库存增加一周|Safety +1 week',a=>({safety:a.safety+1})],
 ['target','服務水平 98%|服务水平 98%|98% service target',{service:98}]
]
const experimentTitle=x=>`2025 W${x.profile.start}–${x.profile.end} · ${num(x.scope)} SKU · ${tr(x.profile.mode)} · ${x.profile.model} · ${tr(x.profile.rule)}${x.current===false?' · '+T('封存|存档|Archived'):''}`
const isProfiles=()=>portal.part==='profiles'
const riskMode=()=>({sweep:3,mc:4,abc:2,reviews:5}[portal.part]||0)
function remember(r){
 report=r;dirty=false;p={...r.profile};week=p.start
 sessionStorage.setItem('historyParameters',JSON.stringify(p))
 sessionStorage.setItem('experimentID',r.id)
}
function restore(){
 if(snapshot){clearTimeout(timer);jid=null;({report,p,dirty}=snapshot);snapshot=null}
 if(report)remember(report)
 scenario='';targetArm='D';baseResult=null
}
function scenarioTools(){
 return `<section class="panel"><div class="tools"><label>${T('預設或已儲存的情境|预设或已保存的情境|Preset or saved scenario')}
 <select id="preset">${opt('',T('以目前實驗為基準|以当前实验为基准|Use current experiment'),scenario)}${presets.map(([id,k])=>opt(id,T(k),scenario)).join('')}${init.saved.map(x=>opt(x.id,x.label+' · '+x.id.slice(0,6),scenario)).join('')}</select></label>
 <button id="compareCase" class="primary">${T('運行並比較|运行并比较|Run & compare')}</button>
 <button id="copyCase">${T('複製|复制|Copy')}</button><button id="restoreCase">${T('恢復原條件|恢复原条件|Restore')}</button>
 <button id="exitCase">${T('退出模擬|退出模拟|Exit simulation')}</button></div>
 <div class="tools spaced"><input id="caseName" maxlength="64" placeholder="${T('新情境名稱|新情境名称|New scenario name')}"><button id="saveCase">${T('另存情境|另存情境|Save as new')}</button><span id="savedCase"></span></div>
 <p>${T('比較同一批商品的逐週經營結果。預設變化均相對原條件。C 分運，D 允許合運。|比较同一批商品的逐周经营结果。预设变化均相对原条件。C 分运，D 允许合运。|Weekly outcomes. Changes apply to the original profile. C ships separately, D allows pooling.')} · ${targetArm}</p></section>`
}
function bindScenarios(){
 if(!$('preset'))return
 function arm(){if(!snapshot){snapshot={report,p:{...p},dirty};baseResult=report}}
 $('preset').onchange=async e=>{
  const id=e.target.value
  if(!id){restore();shell();paint();return}
  if(id==='abc'){go('performance/risk/abc');return}
  arm();scenario=id
  const v=init.saved.find(x=>x.id===id)
  targetArm=v?.arm||(id==='solo'?'C':'D')
  const orig=snapshot.p
  const mod=presets.find(x=>x[0]===id)?.[2]
  p=v?{...v.profile}:id==='default'?{...init.defaults,sku:orig.sku,coo:orig.coo,supplier:orig.supplier,start:orig.start,end:orig.end}:{...orig,...(typeof mod==='function'?mod(orig):mod),mode:'core'}
  report=null;dirty=true;shell();paint()
  if($('params17').checkValidity())start()
  else $('advanced').open=true
 }
 $('compareCase').onclick=()=>{arm();start()}
 $('restoreCase').onclick=()=>{restore();shell();paint()}
 $('exitCase').onclick=()=>{restore();go('performance')}
 $('copyCase').onclick=()=>{arm();$('advanced').open=true;$('caseName').value=$('preset').selectedOptions[0].text.slice(0,51)+' · '+T('副本|副本|Copy');$('caseName').focus()}
 $('saveCase').onclick=async()=>{
  const out=$('savedCase'),name=$('caseName').value.trim()
  try{const x=await api('saveProfile',{profile:unpack($('params17')),name,arm:targetArm})
   if(!out.isConnected)return
   $('preset').add(new Option(name+' · '+x.id.slice(0,6),x.id))
   init.saved.unshift({id:x.id,label:name,profile:unpack($('params17')),arm:targetArm})
   out.innerText=name+' · '+x.id.slice(0,6)
   portal.toast(T('情境已儲存|情境已保存|Scenario saved'))
  }catch{out.innerText=T('核對名稱及參數|核对名称及参数|Check name and inputs')}
 }
}
function summarize(r){
 const stage=$('stage17'),[a,b,c,d]=r.plans,blocked=r.bridge[3].reasons
 const title=[T('公司預測及原規則|公司预测及原规则|Company forecast and rules'),T('改用模型預測|改用模型预测|Model forecast'),T('再調整採購|再调整采购|Add purchasing changes'),T('再優化運輸|再优化运输|Add logistics changes')]
 const box=document.createElement('details')
 box.innerHTML=`<summary>${T('成本明細、趨勢及商品貢獻|成本明细、趋势及商品贡献|Cost details, trends and SKU contributions')}</summary>`
 while(stage.firstChild)box.append(stage.firstChild)
 const best=r.pareto.best
 const compare=grid([T('逐週補貨策略|逐周补货策略|Rolling policy'),'cost','fill','gap',T('預測誤差 WAPE|预测误差 WAPE|Forecast WAPE'),T('未達條件|未达条件|Unmet criteria')],[3,0,1,2].map(i=>{
  const x=r.plans[i],row=[armKey(x.arm,i)+' '+title[i],cash(x.cost),rate(x.fill),num(x.gap),rate(x.wape),x.reasons.map(tr).join(', ')||'—']
  row.chosen=x.arm===best&&!x.reasons.length&&!blocked.length;return row
 }))
 stage.innerHTML=`<section class="panel comparison"><div class="row"><h2>2025 W${r.profile.start}–${r.profile.end}　${num(r.scope)} SKU</h2><button onclick="go('performance/cost/basket')">${T('獨立單批試算|独立单批试算|Single basket analysis')} →</button></div>
 ${compare}
 <p class="amber">${blocked.length?T('未確認節省。請核對服務、缺貨與期末條件。|未确认节省。请核对服务、缺货与期末条件。|Savings withheld. Check service, shortages and closing position.')+' '+blocked.map(tr).join(', '):T('模擬節省（基準 A 減 D）|模拟节省（基准 A 减 D）|Simulated savings (A less D)')+' '+cash(a.cost-d.cost)}</p>
 ${r.profile.rule!=='both'?note(T('歷史或敏感度口徑，未同時採用兩項 900 箱規則。|历史或敏感度口径，未同时采用两项 900 箱规则。|Historical or sensitivity rule. Dual 900-case rule inactive.')):''}
 ${portal.sub==='overview'?`<button onclick="go('performance/forecast')">${T('比較預測誤差|比较预测误差|Review forecast error')} →</button> <button onclick="go('performance/decision')">${T('採購決策評估待接入實際訂單|采购决策评估待接入实际订单|Buyer evaluation awaits order records')} →</button>`:''}</section>`
 if(portal.sub==='cost'){
 const compareTerms=['cash','adjust','shipping','holding','penalty','provision','cost']
 stage.insertAdjacentHTML('beforeend',panel(T('成本明細（港元）|成本明细（港元）|Cost components (HKD)'),grid(['','A','B','C','D',T('基準 A 減 D|基准 A 减 D|A less D')],compareTerms.map(k=>{
 const field=k==='shipping'?'freight':k
 return [tr(k),...[a,b,c,d].map(x=>cash(x[field])),cash(a[field]-d[field])]
 }))+note(T('已計入期末庫存、在途承諾及未來缺口準備。|已计入期末库存、在途承诺及未来缺口准备。|Adjusted for ending stock, open commitments and terminal exposure.'))))
 }
 stage.append(box)
}
function business(r){
 const [a,b,c,d]=r.plans
 const f=d.fill==null||a.fill==null?null:(d.fill-a.fill)*100
 const diff=(v)=>v==null?'—':(v>0?'+':'')+num(v,Number.isInteger(v)?0:2)
 const kpi=(k,v)=>`<div><small>${k}</small><strong>${v}</strong></div>`
 const best=r.bridge[3].reasons.length?null:r.pareto.best
 const causes=[T('預測|预测|Forecast'),T('採購|采购|Purchasing'),T('物流|物流|Logistics')]

 const z=r.bridge.slice(0,3).map((v,i)=>'<span>'+causes[i]+(v.difference<0?T('成本上升 |成本上升 | cost up '):T('成本下降 |成本下降 | cost down '))+cash(Math.abs(v.difference))+'</span>').join('')
 const title=a.cost===d.cost?T('成本相同|成本相同|Equal costs'):a.cost>d.cost?T('D 較 A 成本低|D 比 A 成本低|Lower cost vs A (D)'):T('D 較 A 成本高|D 比 A 成本高|Higher cost vs A (D)')
 const summary=`<div class="strip outcomeMetrics">${kpi(title,cash(Math.abs(a.cost-d.cost)))}${kpi(T('滿足率變化（D − A）|满足率变化（D − A）|Fill change (D − A)'),f==null?'—':diff(f)+'%')}${kpi(T('未滿足件數變化|未满足件数变化|Unmet unit change'),diff(d.gap-a.gap))}${kpi(T('估算櫃數|估算柜数|Estimated loads'),num(a.bins)+' → '+num(d.bins))}</div>
 <div class="takeaway ${!best||f<0?'caution':''}">${a.cost>d.cost&&(f<0||a.gap<d.gap)?T('成本較低，但供貨轉差。|成本较低，但供货变差。|Lower cost but worse service. '):''}${T('服務目標|服务目标|Service target')} ${r.profile.service}% · ${best?T('合資格最低成本|合资格最低成本|Lowest eligible cost')+' '+best:T('未確認合資格的改善方案|未确认合资格的改善方案|No verified improvement')}</div><p class="drivers">${z}</p>`
 let out=''
 if(isProfiles()&&baseResult){
  const x=baseResult.plans[3],y=r.plans.find(i=>i.arm===targetArm)
  const comparable=baseResult.source===r.source&&baseResult.code===r.code&&['start','end','short','scale','seed'].every(k=>baseResult.profile[k]===r.profile[k])&&baseResult.meta.map(x=>x.sku).join()===r.meta.map(x=>x.sku).join()
  out=panel(T('情境對照|情境对照|Scenario comparison'),grid(['','cost','fill','gap','bins'],[x,y].map((v,i)=>[(i?T('試算|试算|Scenario'):T('原條件|原条件|Original'))+' · '+v.arm,cash(v.cost),rate(v.fill),num(v.gap),num(v.bins)]))+
  note(comparable?T('成本差額|成本差额|Cost difference')+' '+cash(x.cost-y.cost):T('需求或比較範圍不同，不能視為節省。|需求或比较范围不同，不能视为节省。|Scope or demand changed. No savings claim.')))
 }
 return out+summary
}
async function original(){
 $('stage17').innerHTML='<div id="abcResult">TEST ONLY · ABC …</div><div id="dynamicRisk"></div>'
 const el=$('abcResult')
 riskPanel()
 try{
 const plan=mix=>fetch('/plan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mix})}).then(x=>x.json())
 const [yes,no,ledger]=await Promise.all([plan(true),plan(false),get('/check')])
 if(!el.isConnected)return
 const [x,y]=yes.plans
 const a=x.items.find(i=>i.sku==='A')
 const links=ledger.links.filter(i=>i.batch==='D0')
 el.innerHTML=panel('TEST ONLY · ABC · '+num(yes.count)+' '+T('候選安排|候选安排|candidates'),grid(['','cost',T('延誤一週缺口|延误一周缺口|One-week delay gap'),'bins'],[x,y,no.plans[0]].map((i,k)=>[[tr('normal'),tr('early'),T('禁止混櫃|禁止混柜|No pooling')][k],cash(i.cost*100),num(i.late),i.bins.length]))+
 note('A · '+T('缺口|缺口|Gap')+' '+a.net+' → '+T('採購|采购|Order')+' '+a.qty+' · '+a.cases+' × '+a.pack)+
 grid(['SKU',T('供應商|供应商|Supplier'),'COO',tr('gap'),tr('units'),T('箱數|箱数|Cases'),T('到貨週|到货周|Arrival week')],x.items.map(i=>[i.sku,i.supplier,i.origin,i.net,i.qty,i.cases,i.arrival]))+
 `<details><summary>D0K1 · ${T('追查演練訂單|追查演练订单|Trace test orders')}</summary>${grid(['PO','SKU','Shipment','Container','units','ETA'],links.map(i=>[i.PO,i.SKU,i.Shipment,i.Container,i.Units,i.eta].map(esc)))}</details>
 <button class="spaced" onclick="go('performance/risk/profiles')">${T('退出測試|退出测试|Exit test')}</button>`)
 }catch{el.innerText=T('測試資料未能載入|测试数据未能加载|Test case unavailable')}
}

const api=async(op,data={})=>{const res=await fetch('/study',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,...data})});const x=await res.json();if(!res.ok)throw Error(x.error);return x}
function problem(e){if($('job'))$('job').innerHTML=`<strong>${esc(tr(e.message))}</strong>　<button id="again">${tr('retry')}</button>`;if($('again'))$('again').onclick=start}
const unit=u=>lang===2?u:({'wk':tr('week'),'wk · 0=Master':tr('week')+' · 0='+T('主表|主表|Master'),'units / case':T('件／箱|件／箱|units / case'),'cases / SKU':T('箱／款|箱／款|cases / SKU'),'cases / PO':T('箱／單|箱／单|cases / PO'),'cases / 20ft':T('箱／20呎|箱／20尺|cases / 20ft'),'HKD / unit':'HKD／件','HKD / unit / wk':'HKD／件／'+tr('week'),'ISO week':'ISO',seed:'',paths:''}[u]??u)
const field=(k,v,a,spec=init.spec[k])=>`<label>${tr(k)} <small>${a||!spec?'':esc(unit(spec[3]))}</small>${a?`<select name="${k}">${options(a,v)}</select>`:`<input name="${k}" value="${esc(v)}" ${k==='sku'?'placeholder="SKU, SKU…"':'type="number" required step="'+(spec&&['price','hold','freight','loss','prob','scale','mov','supV','stock','po','safety','partial','fuel','error','service'].includes(k)?'any':'1')+'" min="'+(spec?.[1]??0)+'" max="'+(spec?.[2]??100000)+'"'}>`}</label>`
function unpack(form){return Object.fromEntries([...new FormData(form)].map(([k,v])=>[k,form.elements[k].type==='number'?+v:v]))}
dashboard=async()=>{
 const ticket=++serial
 if(view!=='history'){if(snapshot)restore();return previous()}
 if(!isProfiles()&&snapshot)restore()
 tab=riskMode()
 $('app').innerHTML='<div id="study">'+portal.loading()+'</div>'
 try{
 init=await api('init');Object.assign(init.defaults,{sku:'',rule:'both'})
 if(ticket!==serial||!$('study'))return
 const desired=portal.link||link
 link=portal.link=null
 if(tab===2){$('study').innerHTML='<h1>'+T(portal.topics.performance.risk)+'</h1><div id="stage17"></div>';original();return}
 const saved=init.history.find(x=>x.id===desired)
 if(desired&&!saved){$('study').innerText=T('找不到實驗|找不到实验|Experiment not found')+' · '+desired;return}
 if(saved){
  jid=saved.id;p=saved.profile;report=null
  if(['sweep','mc'].includes(p.mode)&&portal.part!==p.mode){go('performance/risk/'+p.mode);return}
 }
 if(!jid&&!dirty){
  if(['overview','cost'].includes(portal.sub)&&report?.profile.mode!=='core')report=null
  let mode=tab===3?'sweep':tab===4?'mc':'core'
  const ordered=init.history.filter(x=>x.profile.mode===mode).sort((a,b)=>Number(b.current)-Number(a.current)||Number(b.known===b.scope)-Number(a.known===a.scope)||b.known-a.known)
  const item=ordered.find(x=>x.id===sessionStorage.getItem('experimentID')&&(mode!=='core'||x.profile.rule==='both'))||ordered.find(x=>x.current&&!x.profile.sku&&!x.profile.supplier&&!x.profile.coo&&x.profile.rule==='both'&&Object.keys(init.defaults).every(k=>x.profile[k]===init.defaults[k]))||ordered[0]
  if(item&&(!report||report.profile.mode!==mode)){jid=item.id;p=item.profile;report=null}
 }
 if(!p)p={...init.defaults,...JSON.parse(localStorage.getItem('profile07')||'{}')}
 if(!report&&!jid&&!dirty&&['sweep','mc'].includes(portal.part))p.mode=portal.part
 shell();if(jid)poll();else paint()
 }catch(e){if($('study'))$('study').innerText=e.message}}
function shell(){
 const inputs=keys=>keys.split(' ').map(k=>field(k,p[k],k==='supplier'?['',...init.suppliers]:k==='coo'?['',...init.coos]:init.options[k])).join('')
 const picker=`<select id="recent" aria-label="Experiments">${opt('',T('已保存實驗|已保存实验|Saved experiments'),'')}${init.history.map(x=>opt(x.id,experimentTitle(x),report?.id||jid)).join('')}</select>`
 $('study').innerHTML=`<div class="row"><h1>${T(portal.topics.performance[portal.sub])}</h1>${picker}</div>
 ${isProfiles()?scenarioTools():''}
 <p class="sim"><span class="tag">${T('混合模擬|混合模拟|Hybrid simulation')}</span>  ${T('銷量可能受歷史缺貨限制。公司預測時點待核。裝櫃只按容量估算，路線及混櫃可行性待核。|销量可能受历史缺货限制。公司预测时点待核。装柜仅按容量估算，路线及混柜可行性待核。|Sales may be censored. Company issue dates unverified. Capacity estimates only. Routes and mixing pending.')}</p>
 <div id="job"></div><div id="summary17"></div>
 ${portal.ctx.ids?.length&&['overview','cost'].includes(portal.sub)?`<button id="useSelection">${T('用已選商品建立回測|用已选商品建立回测|Backtest selection')} · ${portal.ctx.ids.length} SKU →</button>`:''}
 <details id="advanced" ${!report&&!jid||dirty?'open':''}><summary>${T('設定新實驗與進階參數|设置新实验与高级参数|New experiment & advanced settings')}</summary>
 <form id="params17"  class="panel"><small>${T('輸入 SKU，以逗號分隔。留空選取全部。|输入 SKU，以逗号分隔。留空选取全部。|Comma-separated SKU codes. Leave blank for all.')}</small><div class="fields">${inputs('sku supplier coo start end model policy short mode runs seed rule')}</div>
 <details><summary>${T('假設參數與成本|假设参数与成本|Assumed parameters & costs')} · HKD</summary><div class="fields">${inputs('stock po poETA lead review safety moq mov supQ supV price freight hold loss service pack capacity scale prob delay partial jitter fuel volatility error')}</div>
 ${note(T('以起點前四週平均銷量換算存貨與期初訂單。交期 0 採用主表。兩組預測均平推本週值。波幅及需求誤差只用於隨機模擬。|以起点前四周平均销量换算库存与期初订单。交期 0 使用主表。两组预测均平推本周值。波幅及需求误差仅用于随机模拟。|Stock and PO cover use prior four weeks. Lead 0 uses master. Both forecasts repeat one week. Jitter, freight range and demand noise apply to Monte Carlo only.'))}</details>
 <div class="tools"><button id="go17" class="primary">${tr('run')}</button><button type="button" id="stop17" disabled>${tr('cancel')}</button><button type="button" id="reset17">${T('重設|重置|Reset')}</button>
 </div></form></details>
 <div id="nav17"></div><div id="out17"></div>`
 bindScenarios()
 if($('useSelection'))$('useSelection').onclick=()=>{
  p={...p,mode:'core',sku:portal.ctx.ids.join(','),supplier:'',coo:''}
  dirty=true;report=null;shell();paint();$('advanced').open=true
 }
 $('params17').onsubmit=e=>{e.preventDefault();start()}
 $('params17').oninput=e=>{if(e.target.id!=='recent'){if(isProfiles()&&!snapshot){snapshot={p,report,dirty};baseResult=report}dirty=true;$('summary17').innerHTML='';p=unpack($('params17'));$('go17').classList.add('dirty');$('out17').innerHTML=note(T('請重新運行。|请重新运行。|Run to update.'));report=null}}
 $('reset17').onclick=()=>{dirty=true;p={...init.defaults};report=null;localStorage.removeItem('profile07');shell();paint()}
 $('recent').onchange=async e=>{if(e.target.value){const k=e.target.value;restore();report=null;jid=k;p=init.history.find(x=>x.id===k).profile
 if(!isProfiles()&&portal.sub!=='learning'&&p.mode!=='core'&&portal.part!==p.mode){go('performance/risk/'+p.mode);return}
 if(['sweep','mc'].includes(portal.part)&&p.mode==='core'){go('performance/backtest');return}
 tab=riskMode();shell();poll()}}
 $('stop17').onclick=()=>api('cancel',{id:jid}).catch(problem)
}
function lock(v){
 $('recent').disabled=v
 if($('useSelection'))$('useSelection').disabled=v
 if(v&&!init.history.some(x=>x.id===jid))$('advanced').open=true
 document.querySelectorAll('#preset,#compareCase,#exitCase,#copyCase,#restoreCase,#saveCase').forEach(b=>b.disabled=v)
 $('params17').querySelectorAll('input,select,button').forEach(b=>b.disabled=b.id==='stop17'?!v:v)}
async function start(){
 if(!$('params17').reportValidity()||$('go17').disabled)return
 try{p=unpack($('params17'));$('summary17').innerHTML='';lock(true);report=null;$('out17').innerHTML='';localStorage.setItem('profile07',JSON.stringify(snapshot?.p||p))
 const jobNode=$('job'),savedSnapshot=snapshot,x=await api('run',{profile:p})
 if(savedSnapshot&&snapshot!==savedSnapshot)return
 jid=x.id
 if(!jobNode.isConnected&&!$('job'))return
 if(!isProfiles()&&['sweep','mc'].includes(p.mode)&&portal.part!==p.mode){go('performance/risk/'+p.mode);return}
 tab=riskMode();poll()
 }catch(e){if($('job')){lock(false);problem(e)}}}
async function poll(){
 clearTimeout(timer)
 if(!$('job')||!jid)return
 lock(true)
 const id=jid,node=$('job')
 try{const x=await api('status',{id})
 if(!node.isConnected||jid!==id)return
 if(x.state==='done'){
 const r=await api('result',{id})
 if(!node.isConnected||jid!==id)return
 remember(r);jid=null
 if(!init.history.some(v=>v.id===id))init.history.unshift({id,profile:p,scope:r.scope,current:true})
 shell();paint();return}
 if(!['queued','running'].includes(x.state))throw Error(x.error||x.state)
 $('job').innerHTML=`<progress value="${x.progress}" max="1"></progress> ${rate(x.progress)} · ${x.arm||''} W${x.week||'…'}`
 timer=setTimeout(poll,420)
 }catch(e){if(jid===id&&node.isConnected){jid=null;lock(false);problem(e)}}}
function paint(){
 ++request
 $('nav17').innerHTML=(['overview','cost'].includes(portal.sub)?tabs.slice(0,2):[]).map((k,i)=>`<button data-lab="${i}" class="${tab===i?'sel':''}">${tr(k)}</button>`).join('')
 $('nav17').querySelectorAll('button').forEach(b=>b.onclick=()=>{tab=+b.dataset.lab;paint()})
 const r=report
 if(r){
 $('recent').value=r.id
 $('summary17').innerHTML=(init.history.find(x=>x.id===r.id)?.current===false?note(T('封存版本 · 重跑會採用目前版本|存档版本 · 重跑使用当前版本|Archived run · reruns use current version')):'')+(tab===0?business(r):'')
 }
 $('out17').innerHTML=(r?`<div class="row inf"><details><summary>${r.scope} SKU · 2025 W${r.profile.start}–${r.profile.end} · ${T('執行記錄|运行记录|Run details')}</summary><small>${r.id} · ${r.created} · ${num(r.seconds,2)} s<br>${esc(r.version)} · ${esc(r.modelVersion)} · ${esc(r.source.slice(0,12))}</small></details><div class="tools"><a href="?experiment=${r.id}#performance/backtest">${T('本機連結|本机链接|Local link')}</a><a href="/report/${r.id}/xlsx">Excel ↓</a><a href="/report/${r.id}/zip">JSON ZIP ↓</a></div></div>`:'')+'<div id="stage17"></div>'
 if(tab===2){original();return}
 if(!r){$('stage17').innerHTML=note(T('輸入商品編號，留空可測試全部商品。選擇實驗後按運行，或載入已保存的結果。|输入商品编号，留空可测试全部商品。选择实验后点击运行，或载入已保存的结果。|Enter SKUs or leave blank for all. Run an experiment or load a saved result.'));return}
 if(tab===0){overview(r);summarize(r);if(portal.ctx.sku&&$('find17')){$('find17').value=portal.ctx.sku;$('find17').dispatchEvent(new Event('input'))}}
 if(tab===1)timeline(r)
 if(tab===3||tab===4){
 sensitivity(r)
 if(tab===3&&r.sweeps?.length){
  const node=$('stage17'),box=document.createElement('details')
  box.innerHTML='<summary>'+T('查看各項成本及供貨變化|查看各项成本及供货变化|Inspect service and cost changes')+'</summary>'
  node.querySelectorAll('.panel').forEach(p=>box.append(p));node.append(box)
 }
 }
 if(tab===5)learning(r)
}
function plot(labels,series,fmt=num,weekly=false,seriesName=null){
 const y=series.flat().filter(x=>x!=null),hi=Math.max(1,...y),lo=Math.min(0,...y),X=i=>105+i*575/Math.max(1,labels.length-1),Y=v=>145-121*(v-lo)/(hi-lo)
 return `<svg viewBox="0 0 710 180" role="img"><text x="2" y="24">${fmt(hi)}</text><text x="2" y="145">${fmt(lo)}</text><path d="M105 18V145H680 M105 84H680" stroke="#d7e0ed" fill="none"/>${series.map((a,j)=>`<polyline fill="none" stroke="${colors[j]}" stroke-width="2.2" points="${a.map((v,i)=>v==null?'':X(i)+','+Y(v)).join(' ')}"/>`).join('')}${labels.map((l,i)=>`<g>${i%Math.ceil(labels.length/7)?'':`<text x="${X(i)}" y="170" text-anchor="middle">${esc(l)}</text>`}<rect x="${X(i)-280/labels.length}" y="8" width="${570/labels.length}" height="140" fill="transparent" ${weekly?'data-w="'+l+'"':''}><title>${esc(l)}　${series.map((s,j)=>(seriesName||'ABCD'[j])+' '+fmt(s[i])).join('　')}</title></rect></g>`).join('')}</svg>`
}
const legend=()=>['A','B','C','D'].map((k,j)=>armKey(k,j)).join('')
const explain=()=>note((report?.code===init.build?T('合運須同供應商及同產地。|合运须同供应商及同产地。|Same supplier and COO required. '):T('封存實驗，按當時規則。|存档实验，按当时规则。|Archived rules. '))+T('A 公司預測、規則採購、分運。B 改用模型。C 再調整採購。D 再嘗試同產地同週合運。各步貢獻隨引入次序改變。|A 公司预测、规则采购、分运。B 改用模型。C 再调整采购。D 再尝试同产地同周合运。各步贡献随引入顺序改变。|A company forecast, rules and separate loads. B swaps forecast. C adds purchasing policy. D adds same-origin weekly pooling. Attribution depends on switch order.'))

function overview(r){
 const plans=r.plans.slice(0,4),D=plans[3],pareto=r.pareto,ws=r.weeks.A.map(x=>x.week)
 const items=['cash','adjust','freight','holding','penalty','provision','cost','inventoryValue','commitments','units','lines','orders','bins','demand','gap','back','end','outstanding','reserve']
 $('stage17').innerHTML=explain()+note(T('經濟成本差額只供情境比較。缺貨成本、期末準備、未核實容量與現實提貨條件都可能改變排序。|经济成本差额仅供情境比较。缺货成本、期末准备、未核实容量与实际提货条件均可能改变排序。|Simulated differences only. Shortage prices, terminal provision, assumed capacities and pickup feasibility can alter rankings.'))+
 `<div class="duo">${['cumulative','end','gap','fill'].map((key,i)=>panel(tr(i===1?'ending':key)+'　'+legend(),plot(ws,plans.map(a=>r.weeks[a.arm].map(x=>x[key])),[cash,num,num,rate][i],true))).join('')}</div>`+
 panel(tr('delta'),grid(['','delta',T('減少缺口|减少缺口|Gap avoided'),T('未確認節省原因|未确认节省原因|Savings withheld')],r.bridge.map(x=>[x.pair,cash(x.difference),num(x.gap),x.reasons.map(tr).join(' · ')||'—']))+
 note(T('正數代表後者成本較低。欠缺實際費率、損耗與提貨限制，不能作實際節省。|正数代表后者成本较低。缺少实际费率、损耗和提货限制，不能作为实际节省。|Positive means lower cost in the second arm. Rates, waste and pickup constraints remain unverified. No actual savings.')))+
 panel('SKU · A − D',`<div class="tools"><select id="rank17">${options([T('成本上升|成本上升|Higher cost'),T('成本下降|成本下降|Lower cost')],'')}</select><input type="search" id="find17" placeholder="SKU"></div><div id="rankOut"></div>`)+
 panel('HKD · '+tr('cost'),grid(['','A','B','C','D'],items.map((k,i)=>[tr(k==='end'?'ending':k==='freight'?'shipping':k),...plans.map(x=>i<9?cash(x[k]):num(x[k]))]))+
 note(T('經濟成本含現金支出、期初減期末存貨及已付未到貨貨值、運費、持貨費、缺貨費和期末風險準備。|经济成本含现金支出、期初减期末库存及已付未到货货值、运费、持货费、缺货费和期末风险准备。|Economic cost includes cash, opening less closing stock and prepaid commitments, freight, holding, shortage and terminal provision.')))
 const draw=()=>{const up=$('rank17').selectedIndex===0
 const rows=r.ranking.filter(x=>(up?x.delta<0:x.delta>0)&&x.sku.includes($('find17').value.toUpperCase()))
 if(up)rows.reverse()
 $('rankOut').innerHTML=`<small>Top 30 · ${num(rows.length)} SKU</small>`+grid(['sku','A','D','delta','Δ '+tr('gap'),'Δ '+tr('units')],rows.slice(0,30).map(x=>[esc(x.sku),cash(x.a.cost),cash(x.d.cost),cash(x.delta),num(x.gap),num(x.a.units-x.d.units)]))}
 $('rank17').onchange=draw;$('find17').oninput=draw;draw()
 $('stage17').querySelectorAll('[data-w]').forEach(g=>g.onclick=()=>{week=+g.dataset.w;tab=1;paint()})
}
function timeline(r){
 const rows=r.weeks[arm]
 $('stage17').innerHTML=panel(tr('timeline'),`<div class="tools"><select id="arm17">${options(['A','B','C','D','E'],arm)}</select><select id="wk17">${rows.map(x=>opt(x.week,'W'+x.week,week)).join('')}</select><select id="item17"></select></div><div id="inspect17"></div>`)+
 panel(tr('week')+' · '+arm,grid(['week','demand','units','orders','bins','ending','outstanding','gap','fill','cumulative'],rows.map(v=>[`<button data-at="${v.week}">W${v.week}</button>`,num(v.demand),num(v.units),v.orders,v.bins,num(v.end),num(v.outstanding),num(v.gap),rate(v.fill),cash(v.cumulative)])))
 $('arm17').onchange=e=>{arm=e.target.value;timeline(r)}
 $('wk17').onchange=e=>{week=+e.target.value;readWeek()}
 $('stage17').querySelectorAll('[data-at]').forEach(b=>b.onclick=()=>{week=+b.dataset.at;$('wk17').value=week;readWeek();$('arm17').scrollIntoView({block:'center'})})
 async function readWeek(){
 const token=++request,sku=$('item17').value
 $('inspect17').innerHTML='…'
 try{
 const data=await api('week',{id:r.id,arm,week})
 if(token!==request||!$('inspect17'))return
 detail=data;$('item17').innerHTML=data.map(x=>opt(x.sku,x.sku,sku)).join('')
 $('item17').onchange=display;display()
 }catch(e){problem(e)}}
 function display(){
 const x=detail[$('item17').selectedIndex]
 if(!x||x.sales==null){$('inspect17').innerText=tr('missing');return}
 const kv=(k,v)=>`<div><small>${k}</small><b>${v}</b></div>`
 $('inspect17').innerHTML=`<h3>${x.date}　${esc(x.sku)}　${esc(x.supplier)} · ${esc(x.coo)}　${esc(x.model)}</h3><div class="kvs">`+
 [[T('期初|期初|Opening'),num(x.opening)],[T('本週到貨|本周到货|Arrived'),num(x.received)],[tr('outstanding'),num(x.open)],[tr('forecast'),num(x.fc,2)],[tr('safety'),num(x.safety)],[tr('lead'),x.lead],[T('每箱件數|每箱件数|Case pack'),x.pack],[T('原建議箱數|原建议箱数|Rule cases'),num(x.basic)],[T('策略建議件數|策略建议件数|Proposed units'),num(x.decisionQty)],[tr('units'),num(x.units)],[T('銷量|销量|Sales'),num(x.sales)],[tr('demand'),num(x.demand)],[tr('gap'),num(x.gap)],[tr('ending'),num(x.end)],[tr('back'),num(x.back)],[tr('shipping'),cash(x.freight)],[tr('cash'),cash(x.cash)],[tr('holding'),cash(x.holding)],[tr('penalty'),cash(x.penalty)],[tr('cumulative'),cash(x.cumulative)]].map(a=>kv(...a)).join('')+'</div>'+
 note('PO · '+esc(x.po|| (x.blocked?tr('minimum'):'—'))+'　'+T('下單前預計到貨|下单前预计到货|Expected before order')+' '+(x.scheduled.map(([d,q])=>'W'+(d+x.week)+' × '+q).join(' · ')||'—'))+
 (x.review?`<form id="record17" class="tools"><label>${tr('units')}<input type="number" min="0" required name="qty" value="${x.units}"></label><label>${T('修改原因|修改原因|Reason')}<input name="reason" maxlength="220"></label><label><input type="checkbox" name="approved"> ${T('確認模擬決策|确认模拟决策|Approve simulation')}</label><button>${T('記錄回饋|记录反馈|Log review')}</button></form><small id="saved"></small>`:note(T('本週不在複核期。|本周不在复核期。|Outside review cycle.')))
 if($('record17'))$('record17').onsubmit=async e=>{
 e.preventDefault();const d=new FormData(e.target)
 if(+d.get('qty')!==x.units&&!d.get('reason').trim()){$('saved').innerText=T('請填修改原因|请填修改原因|Enter a reason');return}
 try{const result=await api('review',{id:r.id,entry:{sku:x.sku,week,arm,qty:+d.get('qty'),reason:d.get('reason'),approved:d.has('approved')}})
 if($('saved'))$('saved').innerText='✓ '+tr('learn')+' · n = '+result.n}catch(e){problem(e)}}
 }
 readWeek()
}
function riskPanel(){
 $('dynamicRisk').innerHTML=panel('TEST ONLY　'+tr('risk'),note(T('以下使用獨立演練參數。正常交期為提前方案的週數，普通方案多一週。兩者缺口均按同一截止日計。|以下使用独立演练参数。正常交期为提前方案的周数，普通方案多一周。两者缺口均按同一截止日计。|Independent drill. Lead applies to early orders, standard orders take one more week. Both use the same cut-off.'))+`<form id="risk17" class="fields">${Object.entries(riskProfile).map(([k,v])=>field(k,v,null,[0,k==='lead'?1:k==='scale'?10:0,({lead:6,delay:5,prob:100,loss:10000,scale:250,safety:4,moq:50,mov:5000,freight:99999,hold:100})[k],init.spec[k][3]])).join('')}</form><div id="be17"></div>`)
 const form=$('risk17')
 const calculate=async()=>{
 const token=++request
 $('be17').innerText='…'
 if(!form.checkValidity()){$('be17').innerText=T('請檢查範圍|请检查范围|Check range');return}
 riskProfile=unpack(form)
 try{
 const r=await api('risk',{profile:riskProfile})
 if(token!==request||!$('be17'))return
 const c=r.current
 $('be17').innerHTML=grid(['','HKD','units',T('準時缺口|准时缺口|On-time gap'),T('延誤缺口|延误缺口|Delayed gap'),T('期望成本|期望成本|Expected cost')],r.options.map((x,i)=>[tr(i?'early':'normal'),num(x.cost,2),x.units,x.on,x.late,num(i?c.early:c.normal,2)]))+
 `<h2>${tr('risk')}　HK$${num(c.threshold,2)}　${tr(c.direction)}</h2>`+note('HK$'+num(c.delta,2)+' ÷ ('+rate(c.prob)+' × '+num(c.avoided,2)+')　'+T('若準時也有缺口，兩情境加權門檻|若准时也有缺口，两情境加权门槛|Weighted threshold incl. on-time gaps')+' HK$'+num(c.weighted,2))+
 `<h3><span class="seriesKey" style="--series:${colors[0]}">A　${tr('normal')}</span> <span class="seriesKey" style="--series:${colors[1]}">B　${tr('early')}</span> · HKD</h3>`+plot(r.curve.map(x=>rate(x.prob)),[r.curve.map(x=>x.normal),r.curve.map(x=>x.early)],x=>num(x,2))+
 grid(['prob',tr('risk')+' HKD','normal','early'],r.curve.map(x=>[rate(x.prob),num(x.threshold,2),num(x.normal,2),num(x.early,2)]))
 }catch(e){if(token===request&&$('be17'))$('be17').innerText=T('條件無法計算，檢查 MOV 及整數週數。|条件无法计算，检查 MOV 和整数周数。|Infeasible. Check MOV and integer weeks.')}}
 form.oninput=calculate;form.onsubmit=e=>{e.preventDefault();calculate()};calculate()
}

function sensitivity(r){
 const mode=tab===3?'sweep':'mc'
 if(r.profile.mode!==mode){
 $('stage17').innerHTML=panel(tr(mode),`<button class="primary" id="another">${tr('run')} · ${tr(mode)}</button>`)
 $('another').onclick=()=>{$('params17').elements.mode.value=mode;start()};return}
 if(mode==='sweep'){
 const keys=[...new Set(r.sweeps.map(x=>x.field))]
 $('stage17').innerHTML=note(T('每次只改一項，重跑 C、D。色深代表同組經濟成本較高。BAEFAA 僅 MOQ 模式改用假設容量。|每次只改一项，重跑 C、D。色深代表同组经济成本较高。BAEFAA 仅 MOQ 模式改用假设容量。|Each row reruns C and D. Darker indicates higher cost within a group. MOQ-only uses assumed capacity.'))+
 grid([tr('cost')+' D',T('條件一|条件一|Case 1'),T('條件二|条件二|Case 2'),T('條件三|条件三|Case 3')],keys.map(k=>{
 const points=r.sweeps.filter(x=>x.field===k),values=points.map(x=>x.cost),min=Math.min(...values)
 return [tr(k),...points.map(x=>`<div style="background:rgba(247,159,38,${.05+.43*(x.cost-min)/(Math.max(...values)-min||1)});padding:7px">${tr(x.value)}　${cash(x.cost)}<br>${tr('fill')}　${rate(x.fill)}</div>`)]}))+
 keys.map(k=>{const pts=r.sweeps.filter(x=>x.field===k),measure=({safety:'fill',freight:'saving',review:'freight',moq:'extra',mov:'extra'})[k]||'cost'
 return panel(tr(k)+' · '+(measure==='saving'?'C − D':measure==='extra'?'Δ '+tr('units'):tr(measure==='freight'?'shipping':measure)),plot(pts.map(x=>tr(x.value)),[pts.map(x=>x[measure])],measure==='fill'?rate:measure==='extra'?num:cash,false,'D')+grid([k,'cost','fill','units','Δ '+tr('units'),'gap','bins','shipping','C − D','minimum'],pts.map(x=>[tr(x.value),cash(x.cost),rate(x.fill),num(x.units),num(x.extra),num(x.gap),x.bins,cash(x.freight),cash(x.saving),x.blocked]))) }).join('')
 }else{
 const entries=Object.entries(r.mc)
 const tableDist=k=>grid(['',T('平均|平均|Mean'),'SD','P50','P90','P95','Min','Max'],entries.map(([a,v])=>[a,...['mean','sd','p50','p90','p95','low','high'].map(j=>cash(v[k][j]))]))
 $('stage17').innerHTML=explain()+note(T('採用起點前 MA4 誤差估計波幅的 SKU|采用起点前 MA4 误差估计波幅的 SKU|SKU using pre-start MA4 residuals')+' '+(p.volatility==='prior'?r.meta.filter(x=>x.priorSigma!=null).length:0)+' · '+T('假設分布共用同週衝擊，百分位數只反映模擬波動。缺少實際交期與部分交貨分布。|假设分布共用同周冲击，百分位数只反映模拟波动。缺少实际交期与部分交货分布。|Assumed distributions with shared weekly shocks. Percentiles reflect simulation variability only. Supplier lead and partial delivery histories unavailable.'))+panel(tr('cost')+' · n = '+p.runs,tableDist('cost'))+ '<details><summary>'+T('相對基準的成本分布|相对基准的成本分布|Difference distribution vs baseline')+'</summary>'+panel('A − X · '+tr('delta'),tableDist('diff'))+'</details>'+panel(tr('mc'),grid(['',T('缺貨概率|缺货概率|P(shortage)'),'gap','fill',T('最高成本路徑|最高成本路径|Worst cost path'),'Max · '+tr('gap')],entries.map(([k,x])=>[k,rate(x.bad),num(x.gap,1),rate(x.fill),'#'+x.worst,num(x.extreme.gap)])))
 }
}
async function learning(r){
 const token=++request
 try{
 const x=await api('review',{id:r.id})
 if(token!==request||!$('stage17'))return
 $('stage17').innerHTML=panel(T('現行模型 MA4　候選模型 |现行模型 MA4　候选模型 |Incumbent MA4　Candidate ')+esc(p.model),grid(['','WAPE','cost','fill','gap'],[r.plans[4],r.plans[1]].map(v=>[v.arm,rate(v.wape),cash(v.cost),rate(v.fill),num(v.gap)]))+
 note(Object.entries(r.gate).map(([k,v])=>tr(k)+(v?' ✓':' ×')).join('　'))+
 `<b>${Object.values(r.gate).every(Boolean)?T('僅供候選覆核|仅供候选复核|Candidate for review'):T('保留原模型|保留原模型|Keep incumbent')}</b>`+note(T('只接受第 33 至 52 週時間外測試。兩者使用相同規則採購和分運，不會自動取代正式模型。|只接受第 33 至 52 周时间外测试。两者使用相同规则采购和分运，不会自动替换正式模型。|W33–52 holdout only. Both use rules and separate loads. No automatic promotion.')))+
 panel(T('人工覆核 · 模擬記錄|人工复核 · 模拟记录|Manual reviews · simulation'),x.n?note('n = '+x.n+'　'+T('修改率|修改率|Adjustment rate')+' '+rate(x.rate)+'　↑ '+x.up+'　↓ '+x.down)+grid([T('原因|原因|Reason'),'n'],Object.entries(x.reasons).map(([a,b])=>[esc(a),b]))+grid(['ID','SKU','Δ','v'],x.records.map(v=>[esc(v.recommendationID),esc(v.recommendationID.split('-').at(-1)),v.adjustment,v.revision])):note(T('未有人工覆核。可在逐週追查記錄原因。|暂无人工复核。可在逐周追查记录原因。|No reviews. Record a reason in weekly decisions.')))+note(T('實際 PO、收貨、結算及人工改單後績效待企業資料。|实际 PO、收货、结算及人工改单后绩效待企业数据。|Actual POs, receipts, invoices and post-adjustment outcomes pending.'))
 }catch(e){problem(e)}
}
})()

