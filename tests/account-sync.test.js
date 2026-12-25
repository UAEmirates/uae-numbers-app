// Two phones, one fake Firestore; checks merging, conflicts, sign-out, delete.
const {chromium}=require('playwright');const fs=require('fs'),assert=require('assert');
const html=fs.readFileSync(__dirname+'/../app/src/main/assets/index.html','utf8').replace("track('app_open'","window.__ev=s=>eval(s);track('app_open'");
const J=(o,s=200)=>({status:s,contentType:'application/json',body:JSON.stringify(o)});
const docs={};let v=0,offline=false,conflictOnce=null,writes=0;
const data=u=>docs[u]&&JSON.parse(docs[u].fields.data.stringValue);
async function phone(b,lang='ar',canSign=true){const c=await b.newContext();const p=await c.newPage();p.on('pageerror',e=>{console.log('PAGEERR',e.message);process.exitCode=1});
 await p.route(/raw\.githubusercontent|aptabase/,r=>r.abort());
 await p.route(/firestore\.googleapis/,async r=>{const q=r.request(),u=new URL(q.url()),id=u.pathname.split('/').pop(),m=q.method();if(offline)return r.abort();
  assert.equal(q.headers().authorization,'Bearer tok');
  if(m==='GET')return r.fulfill(docs[id]?J(docs[id]):J({},404));
  if(m==='DELETE'){delete docs[id];return r.fulfill(J({}))}
  if(m==='PATCH'){if(conflictOnce){conflictOnce();conflictOnce=null}
   const t=u.searchParams.get('currentDocument.updateTime');if(t?(!docs[id]||docs[id].updateTime!==t):docs[id])return r.fulfill(J({},t?400:409));
   writes++;docs[id]={...JSON.parse(q.postData()),updateTime:'t'+(++v)};return r.fulfill(J(docs[id]))}
  r.fulfill(J({}))});
 await p.route('https://uae-numbers.local/',r=>r.fulfill({contentType:'text/html',body:html}));
 await p.addInitScript(cs=>{const f=()=>{};window.calls=[];const c=n=>(...a)=>{window.calls.push([n,...a])};window.NativeUI={version:()=>'1.4',setLang:f,saveAlerts:c('saveAlerts'),askNotify:f,canNotify:()=>true,shareImage:f,setBars:f,canSignIn:()=>cs,authState:c('authState'),getToken:id=>setTimeout(()=>window.__token(id,'tok')),signIn:c('signIn'),signOut:c('signOut'),reauth:c('reauth'),deleteUser:c('deleteUser')}},canSign);
 await p.goto('https://uae-numbers.local/');await p.click(`[data-wl=${lang}]`);return p}
const user=(u='u1')=>({user:{uid:u,name:'Test',provider:'google',project:'x'}});
const wait=(p,ms=2200)=>p.waitForTimeout(ms);
const st=p=>p.evaluate(()=>({favs:JSON.parse(localStorage.favs||'[]').sort(),pfavs:JSON.parse(localStorage.pfavs||'[]').sort(),alerts:JSON.parse(localStorage.alerts||'[]').map(a=>a.id),bud:JSON.parse(localStorage.budget||'null'),lang:JSON.parse(localStorage.lang),theme:JSON.parse(localStorage.theme||'null'),acct:JSON.parse(localStorage.acct||'null')}));
const setFavs=(p,a)=>p.evaluate(a=>__ev('fav.clear();'+JSON.stringify(a)+'.forEach(x=>fav.add(x));saveFavs()'),a);
(async()=>{const b=await chromium.launch();
 const g=await phone(b,'en',false);assert(await g.locator('#signin').isHidden());assert(await g.locator('#acbox').isHidden());console.log('ok off without config');
 const A=await phone(b);assert(await A.locator('#signin').isVisible());assert.equal(await A.textContent('#si_h'),'أرقام الإمارات');assert.match(await A.textContent('#siver'),/1\.4/);
 await A.reload();await A.waitForTimeout(300);assert(await A.locator('#signin').isVisible(),'page returns if app closed before choosing');
 await A.click('#siguest');assert(await A.locator('#signin').isHidden());await A.reload();await A.waitForTimeout(300);assert(await A.locator('#signin').isHidden());console.log('ok guest');
 await setFavs(A,['n1','n2']);assert(await A.locator('#nudge').isVisible());await setFavs(A,['n1']);
 await A.evaluate(()=>{__ev("store.set('budget',{lo:'100',hi:'900'});alerts.push({id:'a1',q:'777',re:'777',max:0,label:'777'});syncAlerts()")});
 await A.click('#nudgego');await A.click('#signin [data-si=google]');assert.deepEqual(await A.evaluate(()=>calls.filter(c=>c[0]==='signIn')),[['signIn','google']]);
 await A.evaluate(()=>window.__auth({error:'cancel'}));assert(await A.locator('#signin .sib').first().isEnabled());
 await A.evaluate(()=>window.__auth({error:'net'}));assert(await A.locator('#signin .sierr').isVisible());
 await A.evaluate(u=>window.__auth(u),user());await wait(A,800);assert(await A.locator('#signin').isHidden());assert.deepEqual(data('u1').favs,['n1']);console.log('ok guest favorites uploaded');
 const B=await phone(b,'en');await B.click('#siguest');await setFavs(B,['n9']);await B.evaluate(u=>window.__auth(u),user());await wait(B,800);
 let s=await st(B);assert.deepEqual(s.favs,['n1','n9']);assert.deepEqual(s.alerts,['a1']);assert.deepEqual(s.bud,{lo:'100',hi:'900'});assert.equal(s.lang,'en');assert.equal(await B.inputValue('#hi'),'900');console.log('ok second phone merged');
 await wait(B,300);await A.evaluate(()=>__ev('syncNow()'));s=await st(A);assert.deepEqual(s.favs,['n1','n9']);
 // delete on B while A adds offline
 await setFavs(B,['n9']);await wait(B);await A.evaluate(()=>{__ev("fav.add('n5');saveFavs()")});await wait(A);s=await st(A);assert.deepEqual(s.favs,['n5','n9']);assert.deepEqual(data('u1').favs,['n5','n9']);console.log('ok removal + add both survive');
 // write race
 conflictOnce=()=>{const d=data('u1');d.favs=[...d.favs,'race'].sort();docs.u1={fields:{data:{stringValue:JSON.stringify(d)}},updateTime:'t'+(++v)}};
 await A.evaluate(()=>{__ev("fav.add('n6');saveFavs()")});await wait(A);assert.deepEqual(data('u1').favs,['n5','n6','n9','race']);console.log('ok write race');
 const w=writes;await A.evaluate(()=>__ev('syncNow()'));assert.equal(writes,w,'no needless writes');
 // offline: change kept, sign-out refused
 offline=true;await A.evaluate(()=>{__ev("fav.add('off');saveFavs()")});await wait(A);await A.click('#tabbar [data-tab=set]');await A.click('[data-ac=out]');await A.click('#acgo');await wait(A,400);
 assert((await st(A)).acct);assert(await A.locator('#acsh_e').isVisible());offline=false;await A.click('#acgo');await wait(A,700);s=await st(A);assert.equal(s.acct,null);assert.deepEqual(s.favs,[]);assert.equal(s.bud,null);assert(data('u1').favs.includes('off'));await wait(A);assert(data('u1').favs.length===5);
 assert(await A.evaluate(()=>calls.some(c=>c[0]==='signOut')));console.log('ok sign out');
 // other account on the same phone does not get the first one's data
 await A.evaluate(u=>window.__auth(u),user('u2'));await wait(A,700);assert.deepEqual(data('u2').favs,[]);await A.evaluate(u=>window.__auth(u),user('u1'));await wait(A,700);
 // delete on A
 await A.click('[data-ac=del]');await A.click('#acgo');assert(await A.evaluate(()=>calls.some(c=>c[0]==='reauth')));await A.evaluate(()=>window.__auth({reauthed:true}));await wait(A,500);assert(!docs.u1);assert(await A.evaluate(()=>calls.some(c=>c[0]==='deleteUser')));await A.evaluate(()=>window.__auth({deleted:true}));s=await st(A);assert.equal(s.acct,null);assert(s.favs.length===5);await wait(A);assert(!docs.u1);console.log('ok delete account');
 await b.close()})().catch(e=>{console.error(e);process.exit(1)});
