// Sold numbers show with a red tag for one day after sold_at, then leave the list; the WhatsApp text carries no link.
const {chromium}=require('playwright');const fs=require('fs'),assert=require('assert');
const html=fs.readFileSync(__dirname+'/../app/src/main/assets/index.html','utf8').replace("track('app_open'","window.__ev=s=>eval(s);track('app_open'");
const J=o=>({contentType:'application/json',body:JSON.stringify(o)}),ago=h=>new Date(Date.now()-h*36e5).toISOString().slice(0,19)+'Z';
const row=(number,status,o={})=>({number,carrier:'du',price:12000,was:null,status,posted:'Jan 1',score:8,why:'',hidden:false,inrange:false,seller:'@a',posted_iso:'2027-01-01',...o});
const rows=[row('051 1111111','Available'),row('051 2222222','Sold',{sold_at:ago(1)}),row('051 3333333','Sold',{sold_at:ago(23)}),
 row('051 4444444','Sold',{sold_at:ago(25)}),row('051 5555555','Sold'),row('051 6666666','Sold',{sold_at:ago(1),price:90000}),
 row('051 7777777','Sold',{sold_at:ago(1)}),row('051 7777777','Available',{seller:'@b',price:13000}),
 row('051 8888888','Sold',{sold_at:ago(40)}),row('051 8888888','Sold',{seller:'@b',sold_at:ago(2)})];
(async()=>{const b=await chromium.launch();
 for(const [lang,word] of [['ar','مباع'],['en','Sold']]){
  const p=await b.newPage();p.on('pageerror',e=>{console.log('PAGEERR',e.message);process.exitCode=1});
  await p.route(/raw\.githubusercontent/,r=>r.fulfill(J(/numbers\.json/.test(r.request().url())?{updated:ago(1),wa:{'@a':'971500000000','@b':'971500000001'},rows}:{})));
  await p.route(/aptabase/,r=>r.abort());await p.route('https://uae-numbers.local/',r=>r.fulfill({contentType:'text/html',body:html}));
  await p.goto('https://uae-numbers.local/');await p.click(`[data-wl=${lang}]`);await p.waitForTimeout(500);
  const nums=s=>p.$$eval(s+' .num',e=>e.map(x=>x.textContent.replace(/\D/g,'').slice(3)[0]).sort().join(''));
  assert.equal(await nums('#grid .card.sold'),'2368');assert.equal(await nums('#grid .card:not(.sold)'),'17');
  assert.match(await p.textContent('#count'),/^(2 numbers|رقمان)$/,'sold numbers are not counted');
  const c=p.locator('#grid .card.sold').first();assert.equal(await c.locator('.tag.sold').textContent(),word);
  assert.equal(await c.locator('.tag.sold').evaluate(e=>getComputedStyle(e).backgroundColor),'rgb(217, 54, 59)');
  assert.equal(await c.locator('a.wa').count(),0);assert.equal(await c.locator('.wa.off').textContent(),word);
  for(const h of await p.$$eval('#grid a.wa',e=>e.map(x=>decodeURIComponent(x.href.split('?text=')[1]))))assert(!/https?:|play\.google|apps\.apple/.test(h),h);
  await p.evaluate(()=>__ev("$('lo').value=10000;$('hi').value=15000;render()"));assert.equal(await nums('#grid .card.sold'),'238','budget keeps sold numbers in its range');
  await p.evaluate(()=>__ev("$('lo').value='';$('hi').value='';$('hidesold').checked=true;render()"));assert.equal(await nums('#grid .card.sold'),'');
  console.log('ok',lang);await p.close()}
 await b.close()})().catch(e=>{console.error(e);process.exit(1)});
