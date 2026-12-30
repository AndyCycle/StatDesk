import {s,$,$$,activeData,api,btn,empty,busy,dialog,modal,note,select,field,path,toast,simpleTable,showError} from './ui.js';
import {esc,icon,date} from './visuals.js';
import {shell,desk,dataPage,docsPage,sources,dictionary,heading,nav,historyPage,recordList} from './views.js';
import {toolsMenu,planDialog} from './analysis.js';
import {resultView} from './results.js';
import {connection,evidence,reproduce} from './sas.js';
import {members,loginPage,setup,account,projectDialog,addUser,settings,cloudTest,help,persona,passwordForm,emptyWorkspace} from './settings.js';
import {is,staff} from './ui.js';
import {workPages,wireFilters} from './board.js';
import {workActions} from './flows.js';

let currentRun, revision=0, auditPage=[], narrow=false;
const key=()=>`statdesk.project.${s.state.user.id}`;
async function start(projectId=null){
  s.state=await api('/state');
  if(!s.state.user&&s.state.training){
    await api('/training/switch',{role:'lead'});s.state=await api('/state');
  }
  if(!s.state.user){loginPage();return;}
  if(!s.state.projects.length){emptyWorkspace();return;}
  if(s.state.team||s.state.training)s.state.sas.bridge=false;
  const saved=localStorage.getItem('statdesk.engine.'+s.state.user.id);
  s.engine=saved?JSON.parse(saved):s.state.managed?{provider:'managed'}:s.state.bundled?{provider:'bundled',model:s.state.bundled}:{provider:'offline'};
  if((s.state.training||!staff())&&!['offline','bundled','managed'].includes(s.engine.provider)||s.state.team&&['ollama','openai'].includes(s.engine.provider)||(!s.state.managed&&s.engine.provider==='managed'))s.engine={provider:'offline'};
  if((!s.state.bundled&&s.engine.provider==='bundled')||(!s.state.lan&&s.engine.provider==='intranet'))s.engine={provider:'offline'};
  const pid=projectId??Number(localStorage.getItem(key()));
  const study=s.state.projects.find(p=>p.id===pid)||s.state.projects[0];
  await switchProject(study.id);
}
function clearTalk(){
  s.chat=[];s.pending=false;s.input='';s.includeDocs=false;
}
async function switchProject(pid){
  clearTalk();currentRun=null;s.work=null;s.brief=null;s.activity=null;s.inbox=[];
  s.project=s.state.projects.find(p=>p.id===pid);
  if(!s.project)return start(pid);
  s.active=null;
  localStorage.setItem(key(),String(pid));
  await refresh(s.project.demo?'desk':'board');
}
let fetchVersion=0;
const editing=()=>dialog.open||s.page==='activity'&&s.activity?.expanded||$('#briefText')?.value||$('#workSearch')?.value||$('[name=workState]')?.value||$('[name=workBatch]')?.value||$('.projectPick[open]');
async function refresh(page=s.page,background=false){
  const pid=s.project.id,load=++fetchVersion,teamPage=page in workPages||page==='result';
  const queue=[api(path(''))];
  if(!s.project.demo&&teamPage){
    queue.push(api(path('/work')),api('/inbox'));
    if(is('pm')||staff())queue.push(api(path('/brief')));
  }
  if(page==='activity')queue.push(api(path('/activity')));
  const responses=await Promise.all(queue);
  if(s.project.id!==pid||fetchVersion!==load||(background&&(s.page!==page||editing())))return;
  s.activity=page==='activity'?responses.pop():null;
  const [state,work,inbox,brief]=responses;
  if(work){s.work=work;s.inbox=inbox.items;s.inboxRevision=inbox.revision;s.brief=brief;}
  s.tables=state.files.filter(f=>f.kind==='table');s.docs=state.files.filter(f=>f.kind==='doc');
  s.runs=state.runs;s.members=state.members;
  if(!activeData(s.active)) s.active=s.tables[0]?.id??null;
  await render(page);
}
async function render(page=s.page,top=true){
  const frame=++revision;
  let view;
  if(page==='members')view=await members();
  if(page==='audit'){
    auditPage=await api(path('/audit'));
    view=auditView();
  }
  if(frame!==revision)return;
  s.page=page;
  if(page in workPages)view=workPages[page]();
  if(!view)view={desk, data:dataPage,docs:docsPage,records:()=>historyPage(),review:()=>historyPage(true),result:()=>resultView(currentRun)}[page]();
  $('#root').innerHTML=shell();
  $('#layout').classList.toggle('compact',narrow);
  $('main').innerHTML=view;
  if(page in workPages)wireFilters();
  if(top)window.scrollTo(0,0);
  if(page==='desk'){
    $('#ask').onsubmit=e=>{e.preventDefault();ask($('#prompt').value);};
    $('#prompt').oninput=e=>s.input=e.target.value;
    $('#prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('#ask').requestSubmit();}};
    if($('#dataPick'))$('#dataPick').onchange=e=>{s.active=Number(e.target.value);clearTalk();render('desk',false);};
    if($('#messages'))$('#messages').scrollTop=$('#messages').scrollHeight;
  }
  if(page==='data'&&$('[name=dictSelect]'))$('[name=dictSelect]').onchange=e=>{
    s.active=Number(e.target.value);clearTalk();$('#dictionary').innerHTML=dictionary(s.active);
  };
  if(page==='docs'){
    $('#searchDocs').onsubmit=e=>{
      e.preventDefault();
      const q=e.currentTarget.elements.q.value, target=$('#docResults');
      busy($('button',e.currentTarget),async()=>{
        const result=await api(path('/search?q='+encodeURIComponent(q)));
        target.innerHTML=result.length?sources(result):empty('没有命中','请缩短关键词或核对文件版本。');
        $$('.sources details',target).forEach(v=>v.open=true);
      });
    };
  }
  if(['records','review'].includes(page)){
    const apply=()=>{
      const str=$('#filterText').value.trim().toLowerCase(), state=$('[name=status]').value;
      $('#list').innerHTML=recordList(s.runs.filter(r=>(!state||(r.historical?'historical':r.state)===state)&&
        [r.title,s.state.tools[r.tool],'#'+r.id].some(v=>v.toLowerCase().includes(str))));
    };
    $('#filterText').oninput=apply;$('[name=status]').onchange=apply;
  }
}
async function ask(raw){
  const text=raw.trim();
  if(!text||s.pending)return;
  if(/sk-[a-z0-9_-]{15,}/i.test(text)){toast('请勿将密钥填入问题框。模拟测试请使用模型设置。',true);return;}
  const chat=s.chat;
  const history=chat.filter(m=>!m.error).slice(-4).map(m=>({role:m.role, content:m.text.slice(0,700)}));
  s.pending=true;s.input='';chat.push({role:'user',text});
  const subject=s.active, engine=s.engine;
  const payload={question:text,dataset_id:subject,engine,history,include_docs:s.includeDocs};
  const url=path('/ask');
  await render('desk',false);
  try{
    const result=await api(url,payload);
    if(s.chat!==chat)return;
    const calls=(result.choices||(result.tool==='answer'?[]:[result.tool])).map(tool=>{
      const source=tool==='mmrm'&&s.project.demo?s.tables.find(f=>f.name==='ADVS.csv'):activeData(subject);
      return {tool,table:['sap','size'].includes(tool)?'':source?.name,plan:{dataset_id:source?.id,...result.fields}};
    });
    chat.push({role:'assistant',text:result.answer,calls,model:result.model,sources:result.sources});
  }catch(e){
    chat.push({role:'assistant',text:e.message,model:'连接提示',error:true});
  }finally{
    if(s.chat===chat){
      s.pending=false;
      if(s.page==='desk'){await render('desk',false);$('#prompt').focus({preventScroll:true});}
    }
  }
}

function auditView(){
  const tools=btn('audit','刷新','refresh')+(is('lead','admin')?btn('checkTrace','核验并导出索引','shield'):'');
  return `<div class="page">${heading('操作日志','按时间倒序展示当前项目的操作。管理员同时可见工作区账户事件。','<div class="rowBtns">'+tools+'</div>')}
  <div class="card scroll"><table><thead><tr><th>序号</th><th>时间</th><th>操作人</th><th>操作</th><th>说明</th></tr></thead><tbody>
  ${auditPage.map(v=>`<tr><td>${v.id}</td><td>${date(v.created)}</td><td>${esc(v.name)}</td><td>${esc(v.action)}</td><td class="auditInfo">${esc(v.detail||'—')}
  ${v.action==='SAS 阻断'?btn('failed','查看日志','history','text',`data-job="${esc(v.detail.slice(0,16))}"`):''}</td></tr>`).join('')}</tbody></table></div>
  ${auditPage.length>=100&&auditPage.length%100===0?btn('moreAudit','加载更多','down','outline topgap'):''}</div>`;
}
async function newProject(){
  if(s.state.user.role==='demo')setup(async()=>{await start();projectDialog(start);});
  else projectDialog(start);
}
function importFile(kind){
  if(s.project.demo){
    modal('为自己的数据创建项目','内置项目仅供模拟演练。',note('新项目与演示数据分开保存。'+(s.state.user.role==='demo'?'首次使用请先创建本机管理员。':'')),
      '新建项目',newProject);return;
  }
  const table=kind==='table';
  const accepts=table?'.csv,.tsv,.xlsx,.xpt,.sas7bdat':'.pdf,.docx,.txt,.md';
  const form=modal(table?'导入分析数据':'添加项目资料',s.project.code+' · '+s.project.title,
    `<label class="fileDrop">${icon('import',27)}<strong id="fileName">选择本地文件</strong><small>${esc(accepts)} · 不超过 16 MB</small>
    <input name="file" type="file" accept="${accepts}" required></label>
    ${note(table?'请先去标识化。Excel 仅支持单张工作表与纯值，首行为列名。空白或单个英文句点按缺失处理。导入后由 SAS 生成变量字典。':'支持文字版 PDF、DOCX、TXT、Markdown。系统保留本机提取的文字片段，请自行留存原文件。','warn')}
    <label class="checkline"><input type="checkbox" name="confirmed" required>已确认文件属于本项目，已完成去标识化并获得使用授权</label>`,
    '确认导入',async fd=>{
      const file=fd.get('file');
      if(file.size>16*1024*1024)throw new Error('文件超过 16 MB。');
      const response=await api(path('/files?kind='+kind+'&name='+encodeURIComponent(file.name)),file,true);
      dialog.close();clearTalk();
      if(table)s.active=response.id;
      await refresh(table?'data':'docs');toast('文件已保存在当前项目。');
    });
  if(table)form.dataset.loading='SAS 正在生成字典…';
  form.elements.file.onchange=e=>$('#fileName',form).textContent=e.target.files[0]?.name||'选择本地文件';
}
async function preview(id,offset=0){
  const f=[...s.tables,...s.docs].find(t=>t.id===id);
  const data=await api(path('/files/'+id+'?offset='+offset));
  const table=f.kind==='table', n=offset+data.items.length;
  const records=table?simpleTable(f.info.fields.map(v=>v.name),data.items.map(r=>f.info.fields.map(c=>r[c.name])),'preview'):
    data.items.map(t=>`<article><small>${esc(t.loc)}</small><p>${esc(t.text)}</p></article>`).join('');
  modal(f.name,`#${f.id} · ${offset+1}–${n} / ${data.total} ${table?'行':'个片段'}`,`<div class="previewArea">${records}</div>
    <div class="inline pageBtns">${offset?btn('preview','上一页','back','outline',`data-id="${id}" data-offset="${offset-30}"`):''}
    ${n<data.total?btn('preview','下一页','arrow','outline',`data-id="${id}" data-offset="${n}"`):''}</div>
    <small class="hash">SHA-256 · ${f.sha}</small>`,null,null,'wide');
}
async function openResult(item){
  currentRun=item;await refresh('result');
}
function reviewDialog(submit){
  const id=currentRun.id;
  const content=submit?note('提交后需由另一名复核人填写意见。要修改分析设置，请复用参数生成新记录。'):
    `<div class="formGrid">${field('复核结论',select('action',[['','请选择'],['approved','复核通过'],['returned','退回修改']],'','required'),true)}
    ${field('复核意见','<textarea name="comment" rows="5" maxlength="1500" required placeholder="说明核对依据、独立质控记录编号和待修改项"></textarea>',true)}</div>
    <label class="checkline"><input type="checkbox" name="checked">通过前确认已核对方案、输入版本、SAS 程序和日志、统计结果与独立质控记录</label>`;
  modal(submit?'提交独立复核':'复核分析记录',`#${id} · ${currentRun.title}`,content,submit?'提交复核':'保存复核结论',async fd=>{
    const result=await api(path(`/runs/${id}/review`),submit?{action:'submit'}:{...Object.fromEntries(fd),checked:fd.has('checked')});
    dialog.close();await openResult(result);
  });
}

const actions={
  ...workActions({refresh,switchProject}),
  sync:()=>refresh(),
  moreActivity:async()=>{
    const view=s.activity;
    const older=await api(path('/activity?before='+view.next));
    if(view!==s.activity||s.page!=='activity')return;
    view.expanded=true;
    view.items.push(...older.items);
    view.next=older.next;
    $('main').innerHTML=workPages.activity();
  },
  markActivity:async({id})=>{
    const result=await api(path('/activity/read'),{through:+id});
    await refresh();
    toast(result.unread?'已记录阅读位置。还有 '+result.unread+' 条新动态。':'已更新个人阅读位置。');
  },
  checkTrace:()=>modal('核验并导出内部追溯索引',s.project.code,
    note('将核验分析存档、快照、独立复核关联和交付包。索引含项目人员、核对往来、审核意见及处理过程，限授权内部质量核查使用。','warn'),
    '开始核验',async()=>{
      const report=await api(path('/trace'));
      const a=document.createElement('a');
      a.href=URL.createObjectURL(report);a.download=s.project.code+'_INTERNAL_trace.zip';a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),30000);
      dialog.close();await refresh();toast('索引已核验并生成');
    }),
  reload:()=>location.reload(),persona,password:()=>passwordForm(),resetPassword:({id})=>passwordForm(id),
  switchPersona:async({role})=>{await api('/training/switch',{role});location.reload();},
  close:()=>dialog.close(),
  menu:()=>{
    if(innerWidth<=850)$('#layout').classList.toggle('showMenu');
    else $('#layout').classList.toggle('compact',narrow=!narrow);
  },
  project:({id})=>switchProject(+id),
  tools:toolsMenu,tool:({tool})=>planDialog(tool,openResult),
  suggest:({id,index})=>{const call=s.chat[id].calls[index];planDialog(call.tool,openResult,call.plan);},
  dataQC:({id})=>planDialog('qc',openResult,{dataset_id:+id}),
  record:async({id})=>{const result=await api(path('/runs/'+id));dialog.close();await openResult(result);},
  rerun:()=>planDialog(currentRun.tool,openResult,currentRun.plan,currentRun.id),
  sas:connection,program:()=>evidence(currentRun,'sas'),log:()=>evidence(currentRun,'log'),
  failed:({job})=>evidence(null,'log',job),reproduce:()=>reproduce(currentRun,openResult),
  replayPackage:()=>modal('导出含输入数据的复算包',s.project.code+' · #'+currentRun.id,
    note('将导出该任务使用的规范化输入表或 SAP 章节、SAS 程序与原始存档。数据包可在工作台外复算，请仅保存在已获授权的受控位置。','warn')+
    '<label class="checkline"><input type="checkbox" required>已核对权限，确认导出本次分析的输入内容</label>',
    '确认导出',async()=>{
      const file=await api(path('/runs/'+currentRun.id+'/replay-package'),{confirm_data:true});
      const link=document.createElement('a');
      link.href=URL.createObjectURL(file);
      link.download=`${s.project.code}_${currentRun.id}_WITH_DATA.zip`;
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      dialog.close();
    }),
  submit:()=>reviewDialog(true),decide:()=>reviewDialog(false),
  example:({query})=>ask(query),clearChat:()=>{clearTalk();return render('desk',false);},
  toggleDocs:()=>{s.includeDocs=!s.includeDocs;return render('desk',false);},
  newProject,setup:()=>setup(()=>start()),account,help,models:()=>settings(()=>render(s.page,false)),cloud:cloudTest,
  logout:async()=>{await api('/logout',{});location.reload();},
  stop:()=>modal('退出研衡','退出后需重新双击程序启动。',note('将关闭本机工作台和随附模型服务，所有账户需重新登录。'),'退出程序',async()=>{
    await api('/shutdown',{});dialog.close();
    $('#root').innerHTML='<div class="splash">研衡已关闭，可以关闭此页面。</div>';
  }),
  newUser:()=>addUser(()=>refresh()),
  grant:({id})=>{const grant=!s.members.includes(+id);modal(grant?'授予项目权限':'移除项目权限',s.project.code,
    note(`账户 #${id} 将${grant?'能够':'无法'}访问此项目的数据、资料和记录。`),'确认',async()=>{
      await api(path('/members'),{uid:+id,grant});dialog.close();await refresh();
    });},
  enabled:({id,enable})=>modal(enable==='true'?'启用成员':'停用成员','账户 #'+id,note('该成员现有登录会话也将失效。'),'确认',async()=>{
    await api(`/accounts/${id}/enabled?enabled=${enable}`,{});dialog.close();await refresh();
  }),
  importTable:()=>importFile('table'),importDoc:()=>importFile('doc'),
  preview:({id,offset})=>preview(+id,Number(offset||0)),
  moreAudit:async()=>{const rows=await api(path('/audit?before='+auditPage.at(-1).id));
    auditPage.push(...rows);$('main').innerHTML=auditView();if(!rows.length)$('[data-do=moreAudit]')?.remove();},
};
document.addEventListener('click',e=>{
  $$('details.projectPick[open]').forEach(d=>{if(!d.contains(e.target))d.open=false;});
  const el=e.target.closest('[data-do]');if(!el)return;
  const id=el.dataset.do;
  const action=actions[id]|| (nav[id]?()=>{dialog.close();return refresh(id);}:null);
  if(!action)return;
  e.preventDefault();
  if(el.closest('aside')&&innerWidth<=850)$('#layout').classList.remove('showMenu');
  const handler=()=>action({...el.dataset});
  if(el.tagName==='BUTTON')busy(el,handler);
  else Promise.resolve().then(handler).catch(e=>showError(e.message));
});
document.addEventListener('keydown',event=>{
  if(event.key==='Enter'&&event.target.matches('tr[data-do]'))event.target.click();
  if(event.key==='Escape')$('#layout')?.classList.remove('showMenu');
});

async function synchronize(){
  if(document.hidden||!s.project||s.project.demo||!s.work)return;
  const pid=s.project.id;
  try{
    const latest=await api(path('/work/version'));
    if(latest.uid!==s.state.user.id){location.reload();return;}
    if(s.project.id!==pid||!(s.page in workPages))return;
    const sync=$('#sync');
    if(latest.revision===s.work.revision&&latest.read===s.work.activity.read&&latest.inbox===s.inboxRevision&&(!s.brief||s.brief.revision===latest.revision)){
      if(sync)sync.textContent='已同步 · v'+latest.revision;
      return;
    }
    if(editing()){
      if(sync)sync.textContent='有新版本 · v'+latest.revision;
      return;
    }
    const y=scrollY,page=s.page;
    await refresh(page,true);
    if(s.page===page&&!editing())window.scrollTo(0,y);
  }catch(e){
    if(e.status===403&&s.project?.id===pid){location.reload();return;}
    if($('#sync'))$('#sync').textContent='同步中断，请刷新';
  }
}
async function watch(){
  await synchronize();
  setTimeout(watch,s.page==='jobs'?3000:12000);
}
start().then(()=>setTimeout(watch,6000)).catch(e=>{ $('#root').innerHTML=`<div class="splash">${esc(e.message)}</div>`; });
