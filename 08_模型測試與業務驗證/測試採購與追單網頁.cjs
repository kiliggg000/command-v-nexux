const {chromium}=require('playwright');
(async()=>{
const b=await chromium.launch({headless:true});
try{
const p=await b.newPage();p.setDefaultTimeout(3500)
p.on('pageerror',err=>{console.log(err);process.exitCode=1})
p.on('dialog',async d=>{console.log(d.message());await d.dismiss()})
for(let width of [1360,375]){
await p.setViewportSize({width,height:900})
await p.goto('http://127.0.0.1:8534')
const click=async name=>p.getByRole('button',{name}).first().click()
async function check(n){
await p.waitForSelector('h1,h2')
await p.screenshot({path:'outputs/desk/'+n+width+'.png'})
if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('overflow '+width+n)
await click('如何使用此頁');await click('關閉')
await click('English')
if(await p.evaluate(()=>/[\u3400-\u9fff]/.test(document.querySelector('main').innerText)))throw Error('English '+n)
await click('繁體中文')
}
await check('guide')
await click('開始調整');await check('edit')
await click('儲存並追查');await p.waitForSelector('.route');await check('trace')
await p.locator('#findOrder').fill('D0K1');await click('搜尋');await p.locator('#miss button').last().click();await p.locator('h2').filter({hasText:'D02'}).first().waitFor()
await p.locator('select').first().selectOption('D3')
await p.locator('select').first().selectOption('D0')
await click('前往方案');await check('plans')
await click('延誤保障')
if(!(await p.locator('.option').first().innerText()).includes('243'))throw Error('sort')
await click('核對推薦');await check('detail')
await p.locator('#why').fill('TEST ONLY');await click('確認選用');await p.waitForSelector('#reason')
console.log(width,'ok')}
}finally{await b.close()}
})()
