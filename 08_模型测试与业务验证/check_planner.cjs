const {chromium}=require('playwright');
(async()=>{
const b=await chromium.launch({headless:true});
try{
const p=await b.newPage({viewport:{width:1370,height:950}});p.setDefaultTimeout(4500)
p.on('pageerror',err=>{console.log(err);process.exitCode=1})
await p.goto('http://127.0.0.1:8533')
const click=async name=>p.getByRole('button',{name,exact:true}).first().click()
await p.waitForSelector('article')
await p.screenshot({path:'outputs/drill/desktop.png'})
for(let width of [1370,375]){
await p.setViewportSize({width,height:950})
async function check(){
if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('overflow '+width)
if(await p.evaluate(()=>document.documentElement.lang=='en-HK'&&/[\u3400-\u9fff]/.test(document.querySelector('main').innerText)))throw Error('English')
}
await check()
await click('預留一星期緩衝')
if(!(await p.locator('h1').innerText()).includes('1月6日'))throw Error('priority')
await click('優先慳成本')
await click('English');await check()
await click('Review recommendation →');await check()
await click('Confirm this plan');await check()
await click('Trace');await click('21 Apr');await check()
await click('Guide');await check()
await click('Inputs');await p.locator('#Bn').fill('15');await check()
await click('繁體中文')
if(await p.locator('#Bn').inputValue()!=='15')throw Error('state')
await click('重新比較 →');await p.waitForSelector('article');await check()
await click('調整條件');await click('還原演練設定');await p.waitForSelector('article')
console.log(width,'ok')}
}finally{await b.close()}
})()
