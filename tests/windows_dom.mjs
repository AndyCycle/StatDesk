// Headless DOM harness for our own disposable training executable, no desktop or browser interaction.
import {createRequire} from 'node:module';
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {resolveObjectURL} from 'node:buffer';
import {resolve} from 'node:path';
import {setTimeout as delay} from 'node:timers/promises';
const {JSDOM}=createRequire(import.meta.url)('jsdom');
const [web,origin] = process.argv.slice(2);
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
const real=globalThis.fetch;
const health=await (await real(origin+'/api/health')).json();
assert.equal(health.version,'2.1.0');
assert.equal(health.training,true);
const html=await (await real(origin+'/')).text();
const {window}=new JSDOM(html,{url:origin+'/'});
const {document}=window;
const downloads=[];
const traffic=[];
let cookie='',selection;
const fetch=async(url,opts={})=>{
  const dest=new URL(url,origin);
  assert.equal(dest.origin,origin);
  const headers=new Headers(opts.headers);
  if(cookie)headers.set('cookie',cookie);
  const res=await real(dest,{...opts,headers});
  const set=res.headers.getSetCookie();
  if(set.length)cookie=set.at(-1).split(';')[0];
  traffic.push([opts.method||'GET',dest.pathname,res.status]);
  return res;
};
// Supply the downloaded workbook directly instead of opening native file dialogs.
class FormData extends window.FormData{
  get(k){return k==='file'&&selection?selection:super.get(k)}
}
Object.assign(globalThis,{window,document,location:window.location,localStorage:window.localStorage,fetch,FormData,innerWidth:1320,scrollY:0});
window.scrollTo=()=>{};
window.HTMLElement.prototype.scrollIntoView=()=>{};
window.HTMLDialogElement.prototype.showModal=function(){this.open=true};
window.HTMLDialogElement.prototype.close=function(){if(this.open){this.open=false;this.dispatchEvent(new window.Event('close'));}};
window.HTMLAnchorElement.prototype.click=function(){assert.ok(this.download);downloads.push({name:this.download,blob:resolveObjectURL(this.href)});};
const $=q=>document.querySelector(q);
const $$=q=>[...document.querySelectorAll(q)];
const modal=()=>$('#modal[open]'),title=()=>$('#modal[open] h2')?.textContent||'';
const click=q=>{assert.ok($(q),'Missing '+q);$(q).click()};
const go=id=>click('[data-do="'+id+'"]');
const wait=async(fn,label)=>{
  const until=Date.now()+30000;
  while(!fn()){
    const error=$('#modal[open] .formError:not([hidden])')||$('#toast.on.error');
    if(error)throw new Error(label+' '+error.textContent);
    if(Date.now()>until)throw new Error('Timed out '+label+' '+title());
    await delay(50);
  }
};
const send=async()=>{
  const form=$('#modalForm');
  assert.ok(form);
  await form.onsubmit(new window.Event('submit',{cancelable:true}));
  const issue=$('#modal[open] .formError:not([hidden])');
  if(issue)throw new Error(issue.textContent);
};
const enter=async(id,selector)=>{click('aside [data-do="'+id+'"]');await wait(()=>$(selector),id)};
const fields=()=>$('#modalForm').elements;

try{
  await import(pathToFileURL(resolve(web,'app.js')));
  const {s}=await import(pathToFileURL(resolve(web,'ui.js')));
  await wait(()=>$('#briefText'),'board');
  assert.equal(s.state.user.role,'lead');
  $('#briefText').value='各项目哪些表到期未交付？';
  go('preflight');await wait(()=>title()==='进度查询','progress');
  assert.ok(modal().textContent.includes('已到期未发出'));
  assert.ok(modal().textContent.includes('全部已授权项目'));
  click('#modal [data-do="close"]');
  console.log('Packaged DOM: cross-project register queried');
  $('#briefText').value='T14.2.1';
  go('queryProgress');await wait(()=>title()==='进度查询','read-only search');
  assert.ok(modal().textContent.includes('T14.2.1'));
  assert.ok(!modal().textContent.includes('T14.3.1'));
  click('#modal [data-do="close"]');
  $('#briefText').value='';
  go('queryProgress');await wait(()=>title()==='进度查询','project register');
  assert.ok(modal().textContent.includes('T14.3.1'));
  click('#modal [data-do="close"]');
  await enter('intake','main [data-do="register"]');
  go('register');go('exampleRegister');
  await wait(()=>downloads.length===1,'download');
  const {name,blob}=downloads[0];
  assert.ok(name.endsWith('_TRIAL.xlsx')&&blob.size>1000);
  selection=new File([blob],name,{type:blob.type});
  for(let i=0;i<2;i++){
    if(i)go('register');
    await send();
    assert.match(modal().textContent,/STATS-TRIAL-01/);
    if(i===0){
      for(const checkbox of $$('#modal input[required][type=checkbox]'))checkbox.checked=true;
      await send();
    }else{
      assert.equal(title(),'全部已有回执');
      assert.ok(!$('#modal [type=submit]'));
      click('#modal [data-do="close"]');
    }
    await wait(()=>!modal(),'registration');
    assert.equal(s.work.requests.filter(r=>r.external_id==='STATS-TRIAL-01').length,1);
  }
  go('receipts');await wait(()=>downloads.length===2,'receipts');
  assert.ok(downloads[1].blob.size>1000&&downloads[1].name.endsWith('receipts.xlsx'));
  const req=s.work.requests.find(r=>r.external_id==='STATS-TRIAL-01');
  console.log('Packaged DOM: obtained workbook bytes, confirmed once, recognized duplicate and exported receipt');
  await enter('delivery','main .batchStrip');
  click('main [data-do="newBatch"]');
  for(const [key,v] of Object.entries({code:'DOM-01',source:'SAP 1.1',shell:'TFL 1',cutoff:'2027-01-01'}))fields()[key].value=v;
  fields().require_scope.checked=true;
  await send();
  const batch=()=>s.work.batches.find(b=>b.code==='DOM-01');
  assert.ok(batch().scope.pending);
  const openBatch=async()=>{
    click('main [data-do="batch"][data-id="'+batch().id+'"]');
    await wait(()=>title().includes('DOM-01'),'batch');
  };
  await openBatch();
  go('editScope');
  fields().sourceRequest.value=String(req.id);
  go('appendScope');
  await wait(()=>fields().entries.value.includes('T14.2.3'),'add scope');
  assert.ok(fields().entries.value.includes('ancova'));
  fields().note.value='核对新交付范围';
  await send();go('scopeBack');
  assert.ok(fields().entries.value.includes('T14.2.3'));
  assert.equal(fields().note.value,'核对新交付范围');
  await send();
  for(const checkbox of $$('#modal input[required][type=checkbox]'))checkbox.checked=true;
  await send();
  assert.equal(batch().scope.differences[0].issue,'missing');
  await openBatch();
  go('publish');
  assert.match(modal().textContent,/缺少输出|待分派|没有.*输出|范围/);
  assert.ok(!$('#modal [type=submit]'));
  click('#modal [data-do="close"]');
  console.log('Packaged DOM: scope preview, back, confirmation, missing output and issue block');
  await enter('activity','main [data-do="markActivity"]');
  const rev=s.work.revision;
  go('markActivity');
  await wait(()=>s.activity.unread===0,'mark');
  assert.equal(s.work.revision,rev);
  assert.ok(!document.querySelector('main [data-do="markActivity"]'));
  assert.ok(!traffic.some(([,p,status])=>status>=400||p.endsWith('/publish')||p.endsWith('/runs')));
  console.log('Packaged DOM: personal read marker without project revision change;',traffic.length,'successful requests');
  process.exit(0);
}catch(error){
  console.error(error.message,'dialog',title(),'recent routes',traffic.slice(-6));
  console.error(error.stack.split('\n').slice(-4).join('\n'));process.exit(1);
}
