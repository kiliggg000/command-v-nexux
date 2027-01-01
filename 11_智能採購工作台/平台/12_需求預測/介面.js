'use strict'
const $=id=>document.getElementById(id), esc=x=>String(x??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
let lang=0,all,q,scores,selected,view=location.hash.slice(1)||'home',search='',filter='all',dept='',page=0,h='4',lead=1,phase='test',model='',requestNo=0,last=false
const T=s=>s.split('|')[lang]??s.split('|')[0],num=(x,d=0)=>x==null?'—':x.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d}),pct=x=>x==null?'—':num(x,2)+'%',bias=x=>(x>0?'+':'')+pct(x)
const units=()=>T('件|件|units'),weeks=()=>T('週|周|weeks'),title=()=>T('需求預測|需求预测|Demand forecasting'),quality=()=>T('資料品質|数据质量|Data quality'),home=()=>T('採購首頁|采购首页|Procurement'),company=()=>T('公司預測|公司预测|Company'),sales=()=>T('實際銷量|实际销量|Sales'),forecast=()=>T('預測|预测|Forecast')
const name=m=>m==='Selected'?T('選模策略|选模策略|SKU policy'):m==='company'?company():m||'—'
const hint=()=>T('公司預測暫按一週內理解，版本及發出時間待核。|公司预测暂按一周内理解，版本及发出时间待核。|Company forecasts are provisionally treated as within one week. Issue time and version are unverified.')
const origin=()=>T('基準日為 2025 年第 52 週末。所有未來數字為該時點的推算，並非即時需求。|基准日为 2025 年第 52 周末。所有未来数字为该时点的推算，并非即时需求。|Forecasts start after 2025 W52. These are projections at that cutoff, not live demand.')
const opt=(v,s,a)=>'<option value="'+esc(v)+'" '+(String(v)===String(a)?'selected':'')+'>'+esc(s)+'</option>'
const stats=a=>'<div class="stats">'+a.map(([l,v,b])=>'<div><small>'+l+'</small><b>'+v+'</b><small>'+b+'</small></div>').join('')+'</div>'
const table=(head,rows)=>'<div class="scroll"><table><thead><tr>'+head.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map(a=>'<tr class="'+(a.chosen?'chosen':'')+'">'+a.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
const get=async url=>{let r=await fetch(url);if(!r.ok) throw Error(r.status);return r.json()}
const filters=()=>({all:T('全部商品|全部商品|All items'),missing:T('無法預測|无法预测|Unavailable'),negative:T('負銷量隔離|负销量隔离|Negative sales'),gaps:T('缺少週次|缺少周次|Missing weeks'),long:T('交期超過 16 週|交期超过 16 周|Lead over 16 weeks'),fallback:T('短歷史備用模型|短历史备用模型|Fallback model'),zero:T('曾有零銷量|曾有零销量|Zero sales recorded')})
const matches=(x,k)=>({all:true,missing:!x.model,negative:x.negative>0,gaps:x.missing>0,long:x.lead>16,fallback:x.model==='MA4*',zero:x.zero>0})[k]
function nav(){
 document.documentElement.lang=['zh-HK','zh-CN','en'][lang]
 $('nav').innerHTML=[['home',home()],['forecast',title()],['quality',quality()]].map(([v,l])=>'<button class="'+(view===v?'on':'')+'" onclick="go(\''+v+'\')">'+l+'</button>').join('')+'<a href="/demo" target="_blank" rel="noopener">'+T('採購演練|采购演练|Order demo')+' ↗</a>'
}
function go(v){if(location.hash!=='#'+v)location.hash=v;else render()}
function openList(k,sku=''){filter=k;search=sku;dept='';page=0;selected=null;go('forecast')}
function jump(k){return '<button class="link" onclick="openList(\'all\',\''+k+'\')">'+esc(k)+'</button>'}
const header=(s,b='')=>'<div class="row"><div><div class="kicker">PARKnSHOP　 /　 2025 W52　 ·　 '+T('本機分析|本机分析|LOCAL ANALYSIS')+'</div><h1>'+s+'</h1></div>'+b+'</div>'
const note=s=>'<div class="notice">'+s+'</div>'
function dashboard(){
 let r=scores.test[1],sel=r.scores.find(x=>x.model==='Selected')
 $('app').innerHTML=header(home(),'<button class="primary" onclick="openList(\'all\')">'+title()+' →</button>')+'<p>'+origin()+'</p>'+
 stats([[T('有銷量紀錄的商品|有销量记录的商品|Items with sales history'),num(q.sku),'2025 · 52 '+weeks()],[T('可推算商品|可推算商品|Forecasts available'),num(q.available),T('包含備用模型|包含备用模型|Includes fallback')+' · '+q.fallback],[T('一步預測誤差|一步预测误差|One-step WAPE'),pct(sel.wape),'W33–52 · '+num(sel.n)],[T('最長交期|最长交期|Longest lead time'),q.maxLead+' '+weeks(),num(Math.max(...all.map(x=>x.days)))+' '+T('天|天|days')]])+
 '<div class="two"><section class="panel"><h2>'+T('採購前待核事項|采购前待核事项|Review before ordering')+'</h2><p>'+T('按項目查看受影響的商品。同一商品可涉及多項。|按项目查看受影响的商品。同一商品可涉及多项。|Open a task to see the affected items. Groups may overlap.')+'</p>'+
 ['missing','negative','long','fallback','gaps'].map(k=>'<button class="task" onclick="openList(\''+k+'\')">'+filters()[k]+'<strong>'+num(all.filter(x=>matches(x,k)).length)+' SKU　→</strong></button>').join('')+
 '</section><section class="panel"><h2>'+T('成本改善機會|成本改善机会|Cost opportunities')+'</h2><p class="spaced"><span class="tag amber">'+T('等候企業資料|等待企业数据|Awaiting company inputs')+'</span></p>'+
 T('未能核算採購金額、缺貨日期或節省額。|暂时无法核算采购金额、缺货日期或节省额。|Order values, shortage dates and savings cannot yet be estimated.')+
 '<p>'+T('仍欠配送中心可用庫存、未發訂單、在途批次、報價及運費。|仍缺配送中心可用库存、未发订单、在途批次、报价及运费。|Missing DC stock, open orders, transit lots, quotes and freight rates.')+'</p><div class="spaced"><button onclick="go(\'quality\')">'+quality()+'</button></div><a class="link" href="/demo" target="_blank" rel="noopener">'+T('另開模擬訂單比較|另开模拟订单比较|Open simulated cost comparison')+' · TEST ONLY ↗</a></section></div>'+
 '<section class="panel"><h2>'+T('長交期商品｜按交期排序|长交期商品｜按交期排序|Longest supplier lead times')+'</h2>'+table(['SKU',T('供應商|供应商|Supplier'),T('交期（天）|交期（天）|Days'),T('預測週數|预测周数|Weeks'),T('未來四週（件）|未来四周（件）|Next 4 weeks')],[...all].sort((a,b)=>b.days-a.days).slice(0,6).map(x=>[jump(x.sku),esc(x.supplier),x.days,x.lead,num(x.next4)]))+'</section>'
}
function grid(r,chosen){
 let list=r.scores.map(s=>{let x=last?s.last:s,a=[name(s.model),pct(x.wape),bias(x.bias),num(x.mae,1),num(x.rmse,1)];a.chosen=s.model===chosen;return a})
 return table([T('模型|模型|Model'),'WAPE','Bias','MAE','RMSE'],list)
}
function qualityView(){
 let base=q.baseline
 $('app').innerHTML=header(quality(),'<span class="tag">'+T('來源版本核對通過|来源版本核对通过|Source version verified')+'</span>')+
 '<p>'+T('原檔修改時間|原文件修改时间|Source modified')+' '+q.modified.slice(0,19).replace('T',' ')+' HKT　·　'+T('本次更新|本次更新|Loaded')+' '+q.loaded.slice(0,19).replace('T',' ')+' HKT</p>'+
 stats([[T('原始商品週|原始商品周|Raw item-weeks'),num(q.raw),num(q.sku)+' SKU × 52 '+weeks()],[T('有效銷量|有效销量|Valid sales'),num(q.valid),num(q.complete)+' '+T('款有完整歷史|款有完整历史|complete series')],[T('缺少商品週|缺少商品周|Absent item-weeks'),num(q.missing),T('未補零|未补零|No zero filling')],[filters().negative,q.isolated.length,num(q.available)+' '+T('款可預測|款可预测|forecastable items')]])+
 '<div class="two"><section class="panel"><h2>'+T('原始基準復核|原始基准复核|Original benchmark')+'</h2><p>'+num(base[0].n)+' '+T('筆同期樣本，與選模留後期分開。|条同期样本，与选模留后期分开。|matched observations. Separate from model selection and holdout.')+'</p>'+table([T('模型|模型|Model'),'WAPE','Bias','MAE','RMSE'],base.map(a=>[name(a.model),pct(a.wape),bias(a.bias),num(a.mae,2),num(a.rmse,2)]))+'<p>'+hint()+'</p></section><section class="panel"><h2>'+filters().negative+'</h2>'+table(['SKU',weeks(),sales()],q.isolated.map(([k,w,n])=>[jump(k),'W'+w,n]))+'</section></div>'+
 '<section class="panel"><h2>'+T('欄位缺失數|字段缺失数|Blank fields by source')+'</h2><p>'+T('僅計已讀範圍。MOQ 樣本含重複表頭及不同區塊，空白不一定代表資料錯誤。核實箱規及櫃容量的商品數|仅计已读范围。MOQ 样本含重复表头及不同区块，空白不一定代表数据错误。核实箱规及柜容量的商品数|Read range only. MOQ blocks have different headers. Blanks may be structural. Items matched to case and capacity data')+' · '+q.mapped+'</p>'+
 [...q.fields,...q.blocks.map(b=>({...b,sheet:'MOQ · '+T('表頭行|表头行|Header row')+' '+b.header}))].map(f=>'<div class="spaced"><h3>'+esc(f.sheet)+' · '+num(f.rows)+'</h3><div class="nums">'+Object.entries(f.nulls).map(([a,b])=>'<span>'+esc(a)+' <b>'+num(b)+'</b></span>').join('')+'</div></div>').join('')+'<small class="wrap">SHA-256　'+q.hash+'</small></section>'
}
function browse(){
 $('app').innerHTML=header(title(),'<div class="tools"><a class="btn" href="/export/forecast?weeks=lead">'+T('匯出全部交期預測|导出全部交期预测|Export all lead forecasts')+'</a></div>')+
 '<p>'+origin()+'</p><div class="workspace"><aside class="catalog"><h2>'+T('商品目錄|商品目录|Catalogue')+'</h2><input id="search" type="search" aria-label="SKU" value="'+esc(search)+'" placeholder="'+T('搜尋 SKU、供應商或品牌碼|搜索 SKU、供应商或品牌码|SKU, supplier or brand code')+'"><select id="dept" aria-label="Department">'+opt('',T('全部部門|全部部门|All departments'),dept)+[...new Set(all.map(x=>x.dept))].sort().map(x=>opt(x,x,dept)).join('')+'</select><select id="filter" aria-label="Filter">'+Object.entries(filters()).map(([k,v])=>opt(k,v,filter)).join('')+'</select><div id="items"></div></aside><div style="min-width:0" id="detail"></div></div><section class="panel" id="compare"></section>'
 for(let id of ['search','filter','dept'])$(id).oninput=()=>{search=$('search').value;dept=$('dept').value;filter=$('filter').value;page=0;list()}
 list();compare()
}
function list(){
 let result=all.filter(x=>(!dept||x.dept===dept)&&matches(x,filter)&&[x.sku,x.supplier,x.brand,x.dept,x.coo].join(' ').toLowerCase().includes(search.trim().toLowerCase()))
 let n=Math.ceil(result.length/10),slice=result.slice(page*10,page*10+10)
 $('items').innerHTML='<div class="row spaced"><small>'+num(result.length)+' SKU</small><button class="link" onclick="openList(\'all\')">'+T('重設|重置|Reset')+'</button></div><div class="list">'+slice.map(x=>'<button class="sku" data-id="'+esc(x.sku)+'"><span><b>'+esc(x.sku)+'</b><small>'+esc(x.supplier)+' · '+esc(x.dept)+'</small></span><span class="tag '+(x.weeks<52?'amber':'neutral')+'">'+name(x.model)+'</span></button>').join('')+'</div><div class="row spaced"><button aria-label="Previous" onclick="page--;list()" '+(page?'':'disabled')+'>‹</button><small>'+ (n?page+1:0)+' / '+n+'</small><button aria-label="Next" onclick="page++;list()" '+(page+1<n?'':'disabled')+'>›</button></div>'
 for(let el of document.querySelectorAll('.sku'))el.onclick=()=>select(el.dataset.id,true)
 if(slice.length)select(slice.find(x=>x.sku===selected?.sku)?.sku||slice[0].sku)
 else{requestNo++;selected=null;$('detail').innerHTML=note(T('沒有符合條件的商品|没有符合条件的商品|No matching items'));compare()}
}
async function select(k,scroll=false){
 let token=++requestNo
 for(let el of document.querySelectorAll('.sku'))el.classList.toggle('active',el.dataset.id===k)
 if(selected?.sku!==k){
  model='';selected=null;$('detail').innerHTML='…';compare()
  let x=await get('/api/item/'+encodeURIComponent(k))
  if(token!==requestNo||view!=='forecast')return
  selected=x
 }
 drawDetail();compare()
 if(scroll&&innerWidth<760)$('detail').scrollIntoView()
}

function plot(id,series,future=false){
 const el=$(id),n=series[0][1].length,W=Math.max(260,el.clientWidth),H=future?184:248,L=W<450?44:56,R=W-16,B=H-28
 const max=Math.max(1,...series.flatMap(s=>s[1].filter(v=>v!=null)))*1.07
 const X=i=>future?L+(i+.5)*(R-L)/n:L+i*(R-L)/(n-1),Y=v=>B-(B-12)*v/max,label=i=>(future?'+':'W')+(i+1)
 let svg='<svg role="img" aria-label="'+(future?forecast():sales())+'" viewBox="0 0 '+W+' '+H+'">'
 for(let i=0;i<=4;i++){
  let y=Y(max*i/4),v=max*i/4
  svg+='<path d="M'+L+' '+y+'H'+R+'" stroke="#e6ebf1"/><text text-anchor="end" x="'+(L-7)+'" y="'+(y+4)+'" font-size="11" fill="#576984">'+(v>=10000?num(v/1000,1)+'k':num(v,v<10?1:0))+'</text>'
 }
 const gap=Math.ceil(n/Math.max(4,Math.floor((R-L)/42)))
 for(let i=0;i<n;i++)if(i===n-1||i%gap===0&&i<=n-1-gap)
  svg+='<text x="'+X(i)+'" y="'+(H-6)+'" text-anchor="middle" font-size="12" fill="#546988">'+label(i)+'</text>'
 for(let [l,vs,color,dash] of series){
  let d=''
  vs.forEach((v,i)=>{
   if(v==null)return
   if(future){
    let w=Math.min(54,(R-L)/n*.68)
    svg+='<rect x="'+(X(i)-w/2)+'" y="'+Y(v)+'" width="'+w+'" height="'+(B-Y(v))+'" rx="3" fill="'+color+'"/>'
   }else{
    d+=(i&&vs[i-1]!=null?'L':'M')+X(i)+' '+Y(v)
    if((!i||vs[i-1]==null)&&vs[i+1]==null)svg+='<circle cx="'+X(i)+'" cy="'+Y(v)+'" r="3" fill="'+color+'"/>'
   }
  })
  if(d)svg+='<path d="'+d+'" fill="none" stroke="'+color+'" stroke-linejoin="round" stroke-width="2.2" '+(dash?'stroke-dasharray="5 3"':'')+'/>'
 }
 el.innerHTML=svg+'<path class="cursor" visibility="hidden" stroke="#64748b" stroke-dasharray="3 3"/></svg><div class="tip" hidden></div>'
 let tip=el.lastElementChild,cursor=el.querySelector('.cursor')
 el.onpointermove=e=>{
  let idx=Math.min(n-1,Math.max(0,Math.round(((e.clientX-el.getBoundingClientRect().left)/el.clientWidth*W-L)/(R-L)*(future?n:n-1)-(future?.5:0))))
  cursor.setAttribute('d','M'+X(idx)+' 10 V'+B);cursor.setAttribute('visibility','visible')
  tip.innerHTML='<b>'+label(idx)+'</b><br>'+series.map(([l,vs])=>l+'　'+num(vs[idx],1)).join('<br>')
  tip.hidden=false;tip.style.left=Math.max(0,Math.min(W-tip.offsetWidth,X(idx)+10))+'px'
 }
 el.onpointerleave=()=>{tip.hidden=true;cursor.setAttribute('visibility','hidden')}
}
function charts(){
 if(!selected||!$('hist'))return
 let x=selected
 let lines=[[company(),x.company,'#c7790f',true],[model,x.historical[model],'#008875'],[sales(),x.observed,'#184bc0']]
 $('key').innerHTML=lines.map(([l,v,c])=>'<span><i style="background:'+c+'"></i>'+l+'</span>').join('')
 plot('hist',lines)
 if($('future'))plot('future',[[forecast(),x.future.slice(0,h==='lead'?x.lead:+h),'#098576']],true)
}
function drawDetail(){
 let x=selected
 model=model||(x.model==='MA4*'||!x.model?'MA4':x.model)
 let count=h==='lead'?x.lead:+h,v=x.future.slice(0,count),total=x.model?v.reduce((a,b)=>a+b,0):null
 let reason=!x.model?T('最近四週不完整，暫停推算。|最近四周不完整，暂停推算。|Recent four weeks incomplete. Forecast withheld.'):x.model==='MA4*'?T('不足八個連續週，改用最近四週遞推，僅供參考。|不足八个连续周，改用最近四周递推，仅供参考。|Fewer than eight consecutive weeks. Provisional four-week recursive fallback.'):x.calibration<8?T('選模樣本不足八筆，採用全體選模期 MAE 最低的模型。|选模样本不足八条，采用全体选模期 MAE 最低的模型。|Under eight validation samples. Using the pooled minimum-MAE model.'):T('按此商品選模期最低一步 MAE 選取。同分依模型表次序。|按此商品选模期最低一步 MAE 选取。同分依模型表次序。|Lowest one-step validation MAE for this item. Ties follow table order.')
 $('detail').innerHTML='<div class="panel" style="margin:0 0 14px"><div class="row"><div><h2 style="font-size:23px">'+esc(x.sku)+'　<span class="tag neutral">'+esc(x.dept)+'</span></h2><p>'+T('供應商|供应商|Supplier')+' '+esc(x.supplier)+'　·　'+esc(x.coo)+'　·　'+T('品牌碼|品牌码|Brand')+' '+esc(x.brand)+'</p></div><div class="tools"><select id="horizon" aria-label="Forecast horizon">'+[4,8,12,16,'lead'].map(n=>opt(n,n==='lead'?T('按交期|按交期|Lead time')+' · '+x.lead+' '+weeks():n+' '+weeks(),h)).join('')+'</select><a class="btn primary" href="/export/forecast?sku='+x.sku+'&weeks='+h+'">'+T('匯出預測|导出预测|Export forecast')+'</a></div></div></div>'+
 stats([[T('預測總量|预测总量|Projected total'),num(total,1),count+' '+weeks()+' · '+units()],[T('供應交期|供应交期|Lead time'),x.days+' '+T('天|天|days'),x.lead+' '+weeks()],[T('銷量標準差|销量标准差|Sales SD'),num(x.sd,1),T('週均|周均|Avg')+' '+num(x.mean,1)],[T('零銷量比例|零销量比例|Zero sales'),pct(x.zero),x.weeks+' / 52 '+weeks()]])+
 ((x.negative||x.missing||x.model==='MA4*'||!x.model)?note(filters().negative+' '+x.negative+'　·　'+filters().gaps+' '+x.missing+'　'+reason):'')+
 (count<x.lead?note(T('所選期間短於交期，請選「按交期」查看完整需求。|所选期间短于交期，请选「按交期」查看完整需求。|This window is shorter than the lead time. Select Lead time for full coverage.')):'')+
 '<section class="panel"><div class="row"><h2>'+T('歷史銷量與一步回測|历史销量与一步回测|Sales and one-step backtest')+'</h2><select aria-label="Compare model" id="model">'+Object.keys(x.historical).map(n=>opt(n,n,model)).join('')+'</select></div><div id="key" class="legend"></div><div class="plot" id="hist"></div><small>2025 · '+units()+'　'+T('模型從 W13 起算，斷線代表資料不足。|模型从 W13 起算，断线代表数据不足。|Model starts at W13. Gaps indicate insufficient observations.')+' '+hint()+'</small></section>'+
 '<section class="panel"><div class="row"><h2>'+T('期末以後的需求推算|期末以后的需求推算|Demand after the cutoff')+'</h2><span class="tag">'+name(x.model)+' · '+T('計算值|计算值|Calculated')+'</span></div><p>'+reason+'</p>'+
 (x.model?'<div id="future" class="plot"></div><small>'+T('相對週次 · 件。沒有假設未來促銷或跨年季節性。|相对周次 · 件。没有假设未来促销或跨年季节性。|Relative weeks · units. No assumed promotions or annual seasonality.')+'</small><details><summary>'+T('逐週預測明細|逐周预测明细|Weekly values')+'</summary><div class="nums">'+v.map((a,j)=>'<span>+'+(j+1)+'　<b>'+num(a,2)+'</b></span>').join('')+'</div></details>':'')+
 '<details><summary>'+T('選模依據|选模依据|Selection evidence')+' · W13–32 · N = '+x.calibration+'</summary>'+grid(x.validation,x.calibration>=8&&x.model!=='MA4*'?x.model:'')+'</details></section>'
 $('model').onchange=e=>{model=e.target.value;charts()}
 $('horizon').onchange=e=>{h=e.target.value;drawDetail()}
 charts()
}
let scope='all'
function compare(){
 let single=scope==='sku'&&selected&&phase==='test'
 let r=single?selected.test[lead]:scores[phase][lead], period=phase==='test'?'W33–52':'W13–32'
 $('compare').innerHTML='<div class="row"><h2>'+T('模型表現|模型表现|Model performance')+'</h2><div class="tools"><select id="phase" aria-label="Period">'+opt('test',T('留後評估|留后评估|Holdout'),phase)+opt('selection',T('選模期|选模期|Validation'),phase)+'</select><select id="scope" aria-label="Scope">'+opt('all',T('全部商品|全部商品|All items'),'all'===scope||!single?'all':'sku')+(selected&&phase==='test'?opt('sku',selected.sku,scope):'')+'</select><select aria-label="Steps" id="steps">'+[1,4,8,12,16].map(a=>opt(a,a+' '+weeks(),lead)).join('')+'</select>'+
 (lead>1?'<select id="last" aria-label="Aggregation">'+opt(0,T('累計需求|累计需求|Cumulative'),+last)+opt(1,T('末週需求|末周需求|Final week'),+last)+'</select>':'')+'</div></div>'+
 '<p>'+period+'　·　'+num(r.sku)+' SKU　·　'+num(r.n)+' '+T('個相同回測起點（商品 × 週）|个相同回测起点（商品 × 周）|matched item-origins')+'　·　MAE / RMSE ('+units()+')</p>'+
 (r.n?grid(r,phase==='test'?'Selected':''):note(T('沒有符合條件的回測樣本。|没有符合条件的回测样本。|No eligible backtest observations.')))+
 '<p>'+T('綠色標示按選模期規則選出的策略。Bias 為正代表高估。實際總量為零時百分比留空。|绿色标示按选模期规则选出的策略。Bias 为正代表高估。实际总量为零时百分比留空。|Green marks the validation-based policy. Positive bias means overforecasting. Percentages are undefined when total sales are zero.')+'</p>'+
 '<details><summary>'+T('如何比較模型？|如何比较模型？|How are models compared?')+'</summary><p>'+T('每週截數後，只用當時及之前銷量推算。各模型共用連續八週歷史及完整目標窗口。選模期逐款選最低一步 MAE，留後期固定選擇，多步遞推不讀中途實績。公司欄只作一步參照。|每周截数后，只用当时及之前销量推算。各模型共用连续八周历史及完整目标窗口。选模期逐款选最低一步 MAE，留后期固定选择，多步递推不读中途实绩。公司列只作一步参照。|Each origin uses sales through that week only. All models share eight consecutive prior weeks and complete target windows. Choices minimise validation one-step MAE and stay frozen. Recursive paths never consume intervening actuals. The company series is a one-step reference only.')+'</p><p>'+T('首次試跑已查看留後期，之後修正 Ridge-W 穩定性。仍需新期間盲測。|首次试跑已查看留后期，之后修正 Ridge-W 稳定性。仍需新期间盲测。|Ridge-W was stabilised after an initial run exposed holdout results. A fresh blind period is required.')+'</p></details>'+
 '<div class="spaced"><a class="btn" href="/export/errors?phase='+phase+'&weeks='+lead+(single?'&sku='+selected.sku:'')+'">'+T('匯出誤差明細|导出误差明细|Export errors')+' · '+(single?selected.sku:T('全部商品|全部商品|All items'))+'</a></div>'
 $('steps').onchange=e=>{lead=+e.target.value;last=false;compare()}
 $('phase').onchange=e=>{phase=e.target.value;scope='all';compare()}
 $('scope').onchange=e=>{scope=e.target.value;compare()}
 if($('last'))$('last').onchange=e=>{last=!!+e.target.value;compare()}
}
function render(){
 requestNo++;nav()
 if(view==='forecast')browse()
 else if(view==='quality')qualityView()
 else dashboard()
 $('app').insertAdjacentHTML('beforeend','<footer>Command+V　·　v'+q.version+'　·　'+T('真實歷史銷量 ｜ 模型推算 ｜ 尚未接入實際庫存或訂單|真实历史销量 ｜ 模型推算 ｜ 尚未接入实际库存或订单|Recorded sales · Model estimates · Live inventory and orders unavailable')+'</footer>')
}
function fail(){$('app').innerHTML=note(T('載入失敗，請重新整理。|加载失败，请刷新。|Unable to load data. Reload the page.'))}
window.addEventListener('unhandledrejection',fail)
Promise.all([get('/api/catalog'),get('/api/quality'),get('/api/scores')]).then(data=>{
 [all,q,scores]=data
 $('lang').onchange=e=>{lang=+e.target.value;render()}
 window.onhashchange=()=>{view=location.hash.slice(1);render();scrollTo(0,0)}
 window.onresize=charts
 render()
}).catch(fail)

