import fs from 'node:fs/promises'
import {Workbook,SpreadsheetFile,FileBlob} from '@oai/artifact-tool'
import {gunzipSync} from 'node:zlib'
import assert from 'node:assert/strict'
const [, ,dir,out]=process.argv
const r=JSON.parse(await fs.readFile(dir+'/result.json','utf8')),p=r.profile
const b=Workbook.create({defaultFont:'Helvetica Neue'}),tabs=[]
const hkd='#,##0.00;[Red](#,##0.00);0.00',percent='0.00%'
function sheet(name,heads,data,formats={},widths={}){
 const s=b.worksheets.add(name),n=data.length,m=heads.length
 tabs.push([name,n,m]);s.showGridLines=false
 s.getRange('A1:A5').format.columnWidth=2
 const all=s.getRangeByIndexes(1,1,n+4,m)
 all.format.font={name:'Helvetica Neue',size:10,color:'#142E50'}
 all.format.verticalAlignment='center'
 all.format.rowHeight=19
 all.format.columnWidth=19
 const title=s.getRangeByIndexes(1,1,1,m)
 title.format.borders={bottom:{style:'thin',color:'#9BB8D6'}}
 title.format.font={size:14,bold:true,color:'#142E50',name:'Helvetica Neue'}
 title.format.rowHeight=26
 s.getRange('B2').values=[['Hybrid Simulation     2025 W'+p.start+' – W'+p.end+'     HKD']]
 s.getRange('B3').values=[[name]]
 const header=s.getRangeByIndexes(4,1,1,m)
 header.values=[heads]
 header.format={fill:'#123565',font:{name:'Helvetica Neue',size:10,bold:true,color:'#FFFFFF'},verticalAlignment:'center',horizontalAlignment:'center',rowHeight:30,wrapText:true}
 s.getRange('A5').values=[['x']];s.getRange('A5').format.font.color='#CCD9E5'
 if(n)s.getRangeByIndexes(5,1,n,m).values=data.map(row=>row.map(v=>typeof v==='string'&&v.startsWith('=')?"'"+v:v??null))
 for(const [j,format] of Object.entries(formats))s.getRangeByIndexes(5,+j+1,n,1).setNumberFormat(format)
 for(const [j,w] of Object.entries(widths))s.getCell(4,+j+1).format.columnWidth=w
 if(n>10)s.freezePanes.freezeRows(5)
 return s
}
const names=['公司預測及規則採購','模型預測及規則採購','調整採購及分運','調整採購及同週合運','MA4 對照組']
const summary=sheet('方案比較',['組別','採購方案','經濟成本','採購支出','運費','需求件數','未滿足件數','即時滿足率','WAPE','訂單數','估計櫃數','期末存貨','未交件數','未交貨值','期末貨值','中斷商品'],r.plans.map((x,i)=>[x.arm,names[i],null,x.cash/100,x.freight/100,x.demand,x.gap,null,x.wape,x.orders,x.bins,x.end,x.outstanding,x.commitments/100,x.inventoryValue/100,x.retired]),{2:hkd,3:hkd,4:hkd,7:percent,8:percent,13:hkd,14:hkd},{0:11,1:28})
const cost=sheet('成本核對',['組別','採購支出','存貨及承諾調整','運費','持貨費','缺貨費','期末風險準備','經濟成本','與引擎差額','引擎成本'],r.plans.map(x=>[x.arm,x.cash/100,x.adjust/100,x.freight/100,x.holding/100,x.penalty/100,x.provision/100,null,null,x.cost/100]),Object.fromEntries([1,2,3,4,5,6,7,8].map(k=>[k,hkd])))
const pairs=sheet('順序歸因',['組別','經濟成本差額','減少缺口件數','限制節省判讀的因素'],r.bridge.map(x=>[x.pair,null,x.gap,x.reasons.map(k=>({reserve:'期末缺口較大',missing:'資料中斷',service:'未達服務目標',gap:'缺口增加',back:'欠單增加',minimum:'訂貨門檻'})[k]||k).join('、')||'—']),{1:hkd},{3:55})
const inputs=sheet('參數及來源',['參數','輸入及識別碼','單位或說明'],[
 ['實驗',r.id,'Hybrid Simulation'],['建立時間',new Date(r.created.slice(0,19)+'Z'),'香港時間'],['執行秒數',r.seconds,'含週次明細寫入'],['版本',r.version,'週期模擬'],['模型',r.modelVersion,'需求預測'],['計算程式',r.code,'SHA-256'],['參數版本',r.assumptions,'以下為假設參數'],['資料版本',r.source,'2025 Forecast vs Sales Table、Item Master、MOQ Sample'],
 ['需求代理','觀察銷量可能受缺貨限制','公司預測產生時間未核實。兩種預測皆平推一週值。'],['成本範圍','由供應商至 DC，費率為假設。','缺少實際報價、損耗、提貨與裝櫃驗證。'],['商品數',r.scope,'資料不足未進場 '+(r.excluded.history||0)],['逐項明細','大型實驗請另下載同批 ZIP','原始輸出金額以港仙記錄。'],...Object.entries(p).map(([k,v])=>[k,v===''?'全部':v,r.units[k]||'情境設定'])],{},{0:26,1:78,2:68})
inputs.getRange('C7').setNumberFormat("yyyy-mm-dd hh:mm:ss")
inputs.getRange('C8').setNumberFormat('0.000')
sheet('逐週明細',['組別','週次','銷量代理','訂購件數','訂單數','櫃數','未滿足件數','期末庫存','欠單','未交件數','採購支出','運費','持貨費','缺貨費','期末風險準備','累計成本','累計滿足率'],Object.entries(r.weeks).flatMap(([a,ws])=>ws.map(x=>[a,x.week,x.demand,x.units,x.orders,x.bins,x.gap,x.end,x.back,x.outstanding,...['cash','freight','holding','penalty','provision','cumulative'].map(k=>x[k]/100),x.fill])),{10:hkd,11:hkd,12:hkd,13:hkd,14:hkd,15:hkd,16:percent})
const master=Object.fromEntries(r.meta.map(x=>[x.sku,x]))
sheet('商品差異',['SKU','供應商','產地','A 成本','D 成本','A 減 D','減少缺口件數','A 採購件數','D 採購件數','A 訂購次數','D 訂購次數','原表箱規','原表櫃容量','交期週數'],r.ranking.map(x=>{const m=master[x.sku];return [x.sku,m.supplier,m.coo,x.a.cost/100,x.d.cost/100,x.delta/100,x.gap,x.a.units,x.d.units,x.a.n,x.d.n,m.casePack,m.capacity,m.lead]}),{3:hkd,4:hkd,5:hkd})
if(r.scope*r.weeks.A.length<=1000){
 const data=[]
 for(const [a,ws] of Object.entries(r.weeks))for(const x of ws){
  for(const v of JSON.parse(gunzipSync(await fs.readFile(dir+'/'+a+x.week+'.gz'))))data.push([a,x.week,v.sku,v.supplier,v.coo,v.opening,v.received,v.open,v.fc,v.safety,v.boxes,v.units,v.sales,v.demand,v.gap,v.end,v.outstanding,v.cost/100,v.po])
 }
 if(data.length)sheet('決策記錄',['組別','週','SKU','供應商','產地','期初','到貨','原未交','預測','安全庫存','箱數','採購件數','銷量','需求','缺口','期末','未交','當週成本變動','模擬訂單'],data,{8:hkd,17:hkd},{18:32})
}
if(r.sweeps.length)sheet('敏感度',['參數','設定值','成本','運費','合運差額','滿足率','訂購件數','估計櫃數'],r.sweeps.map(x=>[x.field,x.value,x.cost/100,x.freight/100,x.saving/100,x.fill,x.units,x.bins]),{2:hkd,3:hkd,4:hkd,5:percent})
if(r.samples.length)sheet('風險分布',['組別','平均成本','標準差','P50','P90','P95','缺貨概率','平均缺口','平均滿足率','最差成本','平均成本差額'],Object.entries(r.mc).map(([k,x])=>[k,x.cost.mean/100,x.cost.sd/100,x.cost.p50/100,x.cost.p90/100,x.cost.p95/100,x.bad,x.gap,x.fill,x.cost.high/100,x.diff.mean/100]),{1:hkd,2:hkd,3:hkd,4:hkd,5:hkd,6:percent,7:hkd,8:percent,9:hkd,10:hkd})
if(r.samples.length)sheet('隨機路徑',['路徑','組別','成本','缺口','滿足率','A 減本組'],r.samples.flatMap((s,i)=>Object.entries(s).map(([a,v])=>[i+1,a,v.cost/100,v.gap,v.fill,(s.A.cost-v.cost)/100])),{2:hkd,4:percent,5:hkd})
for(let i=6;i<=10;i++){
 cost.getRange('I'+i).formulas=[['=SUM(C'+i+':H'+i+')']]
 cost.getRange('K'+i).values=[[r.plans[i-6].cost/100]]
 cost.getRange('J'+i).formulas=[['=ROUND(I'+i+'-K'+i+',2)']]
 summary.getRange('D'+i).formulas=[["='成本核對'!I"+i]]
 summary.getRange('I'+i).formulas=[['=IF(G'+i+'=0,"n.a.",1-H'+i+'/G'+i+')']]
}
cost.getRange('K5').format.columnWidth=21;cost.getRange('K6:K10').setNumberFormat(hkd)
for(const [j,k,l] of [[6,6,7],[7,7,8],[8,8,9],[9,6,9]])pairs.getRange('C'+j).formulas=[["='方案比較'!D"+k+"-'方案比較'!D"+l]]
summary.getRange('B12').values=[['此表為情境回測。櫃數由容量比例估算，不能當作實際節省。調整參數後請在網站重跑。']]
summary.getRange('B13').values=[['組別 E 為獨立 MA4 對照。金額正差代表後者成本較低。']]
b.recalculate()
const file=out+'/歷史採購績效.xlsx'
await fs.mkdir(out,{recursive:true})
const book=await SpreadsheetFile.exportXlsx(b)
await book.save(file)
const saved=await SpreadsheetFile.importXlsx(await FileBlob.load(file))
for(const [name,n,m] of tabs){
 const s=saved.worksheets.getItem(name)
 assert(s.getCell(n+4,1).values[0][0]!=null)
 if(process.env.PREVIEW){
 const image=await b.render({sheetName:name,range:'A1:H10',scale:.8,format:'png'})
 await fs.writeFile(out+'/'+name+'.png',new Uint8Array(await image.arrayBuffer()))
 }}
for(const [i,x] of r.plans.entries()){
 const price=saved.worksheets.getItem('方案比較').getCell(5+i,3).values[0][0]
 assert(Math.abs(price-x.cost/100)<.005)
}
console.log((await saved.inspect({kind:'table',range:'方案比較!B5:J10',include:'values,formulas',maxChars:360})).ndjson)
console.log((await saved.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!',options:{useRegex:true,maxResults:8}})).ndjson)
