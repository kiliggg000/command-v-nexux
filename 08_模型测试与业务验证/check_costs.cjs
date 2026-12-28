const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
const b=await chromium.launch({headless:true});
try{
 const p=await b.newPage();p.setDefaultTimeout(4000)
 p.on('pageerror',e=>{console.log(e);process.exitCode=1})
 for(const width of [1360,375]){
 await p.goto('about:blank');await p.setViewportSize({width,height:940})
 await p.goto('http://127.0.0.1:8534/#costs')
 const click=name=>p.getByRole('button',{name,exact:true}).first().click()
 await p.waitForSelector('.cost-table')
 assert.deepEqual(await p.locator('tfoot td').allTextContents(),['213','467','少付 254'])
 assert.equal(await p.locator('.cost-table tbody tr').count(),8)
 await p.locator('#costs').screenshot({path:'outputs/desk/compare'+width+'.png'})
 await p.locator('#versus').selectOption({label:'提早到貨'})
 assert.equal(await p.locator('tfoot td').last().textContent(),'少付 30')
 await click('延誤保障')
 await p.locator('#versus').selectOption({label:'總成本最低'})
 assert.equal(await p.locator('tfoot td').last().textContent(),'多付 30')
 await click('English')
 assert.equal(await p.locator('tfoot td').last().textContent(),'More 30')
 assert.ok(await p.locator('.option.top').innerText().then(t=>t.includes('243')))
 assert.equal(await p.locator('.cost-bar.chosen-cost').count(),1)
 assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await p.locator('#costs').screenshot({path:'outputs/desk/compareEN'+width+'.png'})
 console.log(width,'ok')
 }
}finally{await b.close()}
})()
