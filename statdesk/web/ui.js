import {icon, esc} from './visuals.js';

export const $ = (selector, node=document) => node.querySelector(selector);
export const $$ = (selector, node=document) => Array.from(node.querySelectorAll(selector));
export const dialog = $('#modal');
export const btn = (id, label, glyph='', cls='outline', extra='') => `<button type="button" data-do="${id}" class="btn ${cls}" ${extra}>${glyph ? icon(glyph,16) : ''}${esc(label)}</button>`;
export const closeBtn = '<button class="square" type="button" data-do="close" title="关闭" aria-label="关闭">'+icon('cross',20)+'</button>';
export const options = (choices, value='') => choices.map(item=>{
  const [key, label] = Array.isArray(item) ? item : [item,item];
  return `<option value="${esc(key)}" ${String(value)===String(key)?'selected':''}>${esc(label)}</option>`;
}).join('');
export const field = (label, input, full=false, hint='') => `<label class="field ${full?'full':''}"><span>${esc(label)}</span>${input}${hint?`<small>${esc(hint)}</small>`:''}</label>`;
export const input = (name, value='', placeholder='', attrs='') => `<input name="${name}" placeholder="${esc(placeholder)}" value="${esc(value)}" ${attrs}>`;
export const select = (name, choices, value='', attrs='') => `<select name="${name}" ${attrs}>${options(choices,value)}</select>`;
export const note = (text, type='') => `<div class="note ${type}">${icon(type==='warn'?'help':'shield',16)}<span>${esc(text)}</span></div>`;
export const empty = (text, body, buttons='')=>`<div class="empty">${icon('project',30)}<h3>${esc(text)}</h3><p>${esc(body)}</p>${buttons}</div>`;
export const simpleTable = (headers, rows, cls='') => `<div class="scroll"><table class="${cls}"><thead><tr>${headers.map(v=>`<th>${esc(v)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(v=>`<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
export function toast(text, bad=false) {
  const el = $('#toast');
  clearTimeout(el.timer);
  el.className = bad ? 'on error':'on';
  el.innerHTML = icon(bad?'help':'check',17)+esc(text);
  el.timer=setTimeout(()=>el.className='',bad?6500:3000);
}
export async function api(url, body, binary=false) {
  const config = {cache:'no-store', headers:{'X-StatDesk':'1'}};
  if(body!==undefined){
    config.method='POST';
    config.headers['Content-Type']=binary?'application/octet-stream':'application/json';
    config.body=binary ? body : JSON.stringify(body);
  }
  let r;
  try { r=await fetch('/api'+url,config); }
  catch { throw new Error('本地服务未响应，请检查研衡是否仍在运行。'); }
  const type = r.headers.get('Content-Type')||'';
  const data = type.includes('application/json') ? await r.json() : type.includes('text/plain') ? await r.text() : null;
  if(!r.ok){
    if(r.status===401 && url!=='/login') location.reload();
    throw new Error(data?.error || `服务返回 ${r.status}，操作未完成。`);
  }
  if(type.includes('application/zip'))return r.blob();
  return data;
}
export function showError(message, container=dialog) {
  const block=$('.formError',container);
  if(block && (container!==dialog || dialog.open)){
    block.textContent=message;
    block.hidden=false;
    block.scrollIntoView({block:'nearest'});
  } else toast(message,true);
}
export async function busy(el, callback) {
  if(el?.disabled) return;
  if(el){el.disabled=true;el.classList.add('loading');}
  try {return await callback();}
  catch(e){showError(e.message); }
  finally {if(el){el.disabled=false;el.classList.remove('loading');}}
}
export function modal(title, sub, body, submit, action, cls='') {
  dialog.className=cls;
  dialog.innerHTML=`<form id="modalForm"><div class="modalTop"><div><h2>${esc(title)}</h2>${sub?`<p>${esc(sub)}</p>`:''}</div>${closeBtn}</div>
    <div class="modalBody">${body}<div class="formError" hidden></div></div>
    ${submit?`<div class="modalFoot">${btn('close','取消','','ghost')}<button class="btn primary" type="submit">${esc(submit)}</button></div>`:''}</form>`;
  if(!dialog.open) dialog.showModal();
  $('.modalBody',dialog).scrollTop=0;
  const form = $('#modalForm');
  form.onsubmit=async e=>{
    e.preventDefault();
    if(!action||form.hasAttribute('aria-busy')) return;
    $('.formError',form).hidden=true;
    const send=$('[type=submit]',form);
    if(!send)return;
    const original=send.textContent;
    form.setAttribute('aria-busy','true');
    $('.modalBody',form).inert=true;
    if(form.dataset.loading)send.textContent=form.dataset.loading;
    try{
      await busy(send, async()=>action(new FormData(form),form));
    }finally{
      form.removeAttribute('aria-busy');
      $('.modalBody',form).inert=false;
      send.textContent=original;
    }
  };
  return form;
}
dialog.addEventListener('click',e=>{
  if($('[aria-busy]',dialog)&&e.target.closest('[data-do="close"]'))e.stopPropagation();
  if(e.target===dialog&&!$('[aria-busy]',dialog))dialog.close();
});
dialog.addEventListener('cancel',e=>{ if($('[aria-busy]',dialog))e.preventDefault(); });
dialog.addEventListener('close',()=>{if(!dialog.open) dialog.replaceChildren();});
export const s = {state:null, project:null, tables:[], docs:[], runs:[], members:[], active:null,
  page:'desk', chat:[], input:'', includeDocs:false, engine:{provider:'offline'}, pending:false};
export const path = trail=>`/projects/${s.project.id}${trail}`;
export const activeData = id=>s.tables.find(x=>x.id===Number(id));
export const analyst = ()=> s.state.user.role!=='reviewer';
export const tableName = d=>`${d.name}  ·  ${d.info.n.toLocaleString()} 行  ·  #${d.id}`;
export const fdate = t=>new Date(t).toLocaleString('zh-CN',{hour12:false});
