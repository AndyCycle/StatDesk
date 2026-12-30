import {s,is,lead,staff,$,$$,btn,empty,select,path} from './ui.js';
import {icon,date,esc,roleName} from './visuals.js';
import {heading,modelLabel} from './views.js';

export const status={
  new:'待受理',clarify:'待补充',accepted:'已受理',declined:'已退回',withdrawn:'已撤销',assigned:'待开始',working:'编程中',
  blocked:'受阻',invalidated:'需重跑',running:'执行中',draft:'待提交',review:'待复核',approved:'已复核',returned:'退回修改',
  pending:'待验收',active:'使用中',superseded:'已替代',rejected:'已退回',open:'开放',released:'已冻结',queued:'排队中',
  done:'已完成',cancelled:'已取消',failed:'执行失败',interrupted:'服务中断',sent:'待签收',acknowledged:'已签收',
  disputed:'异议待处理',recalled:'请停用',retired:'已停用',answered:'已回复',resolved:'已关闭'
};
export const priorities={urgent:'紧急',high:'高',normal:'常规',low:'低'};
export const dept=role=>roleName[role]||role;
export const batch=id=>s.work.batches.find(b=>b.id===id);
export const person=id=>s.work.people.find(p=>p.id===id)?.name||'待交接';
export const own=uid=>uid===s.state.user.id;
export const keyOf=(kind,id)=>s.work[kind].find(r=>r.id===+id);
export const action=(id,label,num,cls='text',glyph='',extra='')=>btn(id,label,glyph,cls,`data-id="${num}" ${extra}`);
const badges={hot:['blocked','failed','interrupted','rejected','invalidated','returned','recalled','disputed'],
  warn:['clarify','pending','review','draft','sent','answered'],blue:['new','assigned','working','running','queued'],
  good:['accepted','approved','active','done','acknowledged','released','resolved']};
export const tag=k=>`<span class="phase ${Object.keys(badges).find(g=>badges[g].includes(k))||''}">${status[k]||esc(k)}</span>`;
export const rowBtns=(...items)=>`<div class="rowBtns">${items.filter(Boolean).join('')}</div>`;
export const kv=rows=>`<dl class="properties">${rows.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(v||'—')}</dd></div>`).join('')}</dl>`;
export const log=rows=>`<div class="chronology">${[...rows].reverse().map(r=>`<article><b>${esc(r.label)}</b>
  <small>${esc(r.author)} · ${date(r.created)}${r.label==='补充资料'?' · #'+r.id:''}</small><p>${esc(r.note)}</p></article>`).join('')}</div>`;
const priority=k=>`<span class="priority ${k}">${priorities[k]}</span>`;
export const snapshotsMatch=()=>(!s.brief||s.brief.revision===s.work.revision)&&
  (!s.activity||s.activity.revision===s.work.revision&&s.activity.read===s.work.activity.read);
const stamp=()=>`<button data-do="sync" class="sync" id="sync" title="刷新当前页面">${icon('refresh',13)}${snapshotsMatch()?'已同步':'版本有变化，请刷新'} · v${s.work.revision}</button>`;
export const displayState=t=>t.needs_rerun?'invalidated':t.status;
const table=(labels,rows)=>`<div class="scroll"><table class="register"><thead><tr>${labels.map(l=>`<th>${l}</th>`).join('')}</tr></thead>
  <tbody>${rows.join('')}</tbody></table></div>`;
const row=(cells,kind,r)=>`<tr data-state="${displayState(r)}" data-bid="${r.bid||''}" ${kind?`data-do="${kind}" data-id="${r.id}" tabindex="0"`:''}>
  ${cells.map(c=>`<td>${c}</td>`).join('')}</tr>`;
const label=(a,b)=>`<div class="workTitle"><strong>${esc(a)}</strong><small>${esc(b)}</small></div>`;
const due=t=>`<span class="num ${s.brief?.overdue.includes(t.id)?'overdue':''}">${esc(t.due)}</span>`;
const section=(title,body,side='')=>`<section class="card panel"><div class="panelHead"><h3>${title}</h3>${side}</div>${body}</section>`;
function filtered(title,sub,actions,items,list,canBatch=true){
  const filter=items.length?`<div class="registerFilter"><label>${icon('search',16)}<input type="search" id="workSearch" aria-label="筛选" placeholder="按编号、名称或成员搜索"></label>
    ${canBatch?select('workBatch',[['','全部批次'],...s.work.batches.map(b=>[b.id,b.code])],'','aria-label="批次"'):''}
    ${select('workState',[['','全部状态'],...[...new Set(items.map(displayState))].map(k=>[k,status[k]])],'','aria-label="状态"')}</div>`:'';
  return `<div class="page teamPage">${heading(title,sub,rowBtns(actions,stamp()))}
    <section class="card worklist">${filter}${list}<p id="noMatch" hidden>没有匹配的记录，请调整筛选条件。</p></section></div>`;
}
export function wireFilters(){
  const box=$('#workSearch');
  if(!box)return;
  const apply=()=>{
    const keyword=box.value.toLowerCase().trim(),state=$('[name="workState"]').value,bid=$('[name="workBatch"]')?.value;
    const rows=$$('.worklist tbody tr');
    for(const tr of rows)tr.hidden=!!((state&&tr.dataset.state!==state)||(bid&&tr.dataset.bid!==bid)||!tr.textContent.toLowerCase().includes(keyword));
    $('#noMatch').hidden=rows.some(t=>!t.hidden);
  };
  box.oninput=apply;
  $$('.registerFilter select').forEach(el=>el.onchange=apply);
}

export const briefButton=()=>staff()||is('pm')?btn('brief','进度简报','report','outline'):'';
function cards(){
  const active=s.work.tasks.filter(t=>t.status!=='withdrawn');
  const received=s.work.handoffs.filter(h=>h.status==='acknowledged').length;
  const risks=active.filter(t=>['blocked','invalidated','returned'].includes(displayState(t))||s.brief?.blocked.includes(t.id)).length;
  const waiting=s.work.requests.filter(r=>['new','clarify'].includes(r.status)).length;
  const values=[
    ['intake','message',waiting,'待处理需求','待受理或待补充','blue'],
    ['tasks','review',active.length,'计划输出','已剔除撤销项','green'],
    ['tasks','history',risks,'需协调任务','阻塞、返工或交接','orange'],
    ['delivery','checkdata',received,'已签收','按本人可见范围','purple']
  ];
  return `<div class="scorecards">${values.map(([id,glyph,v,title,sub,color])=>`<button data-do="${id}" class="card score">
     <span class="scoreIcon ${color}">${icon(glyph,20)}</span><span>${title}</span><strong>${v}</strong><small>${sub}</small></button>`).join('')}</div>`;
}
function myItems(){
  if(!s.inbox.length)return empty('当前没有待办','收到新申请、复核或交接时，这里会显示下一步。');
  return `<div class="inboxRows">${s.inbox.map((item,i)=>`<button data-do="inboxItem" data-index="${i}" class="inboxItem">
    <span class="workMarker ${item.entity}">${icon({task:'review',query:'checkdata',request:'message',batch:'project',handoff:'export',transfer:'data'}[item.entity],18)}</span>
    ${label(item.title,item.code+'  ·  '+item.label)}
    <time class="num ${item.due&&item.due<s.brief?.date?'overdue':''}">${item.due||''}</time>${icon('next',16)}</button>`).join('')}</div>`;
}
function helper(){
  const hint={pm:'整理本周交付进度和阻塞项',mw:'准备 CSR 的第 12 周 ANCOVA 结果',pv:'按 SOC 和 PT 汇总治疗期不良事件',
    dm:'核查 ADSL 的重复键和缺失率'}[s.state.user.role]||'规划基线特征表和第 12 周 ANCOVA 分析';
  return `<section class="card teamAssistant">
    <h3>${icon('sparkle',19)}研衡助手</h3><p>${is('pv')?'个例报告请直接使用机构安全性系统。':''}查进度可填表号，留空查看本项目，无需调用模型。</p>
    <textarea id="briefText" aria-label="工作需求" placeholder="${esc(hint)}" maxlength="3000" rows="3"></textarea>
    <div><small>${esc(modelLabel())}</small><span class="rowBtns">${btn('queryProgress','查进度','search')}${btn('preflight','预检需求','arrow','primary')}</span></div>
  </section>`;
}
function batchSummary(){
  if(!s.work.batches.length)return empty('尚无批次',lead()?'建立一个交付批次，指定分析依据。':'等待统计负责人登记批次。',lead()?btn('newBatch','建立批次','plus'):'');
  return `<div class="batchRows">${s.work.batches.map(b=>{
    const active=s.work.tasks.filter(t=>t.bid===b.id&&t.status!=='withdrawn');
    const complete=active.filter(t=>t.status==='approved'&&!t.needs_rerun).length;
    return `<button data-do="${staff()?'batch':'tasks'}" data-id="${b.id}" class="batchRow"><div><b>${esc(b.code)}</b>${tag(b.status)}</div>
      <progress max="${active.length||1}" value="${complete}" aria-label="复核进度"></progress>
      <div><small>已复核 ${complete} / ${active.length}</small><small>截至 ${esc(b.cutoff)}</small></div>
      ${b.scope?.pending?'<small class="overdue">交付范围待确认</small>':b.scope?`<div><small>应交 ${b.scope.items.length} 项</small>${b.scope.basis_changed||b.scope.differences.length?'<small class="overdue">范围待核对</small>':'<small>范围一致</small>'}</div>`:''}</button>`;
  }).join('')}</div>`;
}
function board(){
  const title=staff()?'项目协作':dept(s.state.user.role)+'协作';
  const extra=s.state.training?' · 独立演练，退出即清空':'';
  const act=rowBtns(lead()||is('pm')?btn('portfolio','跨项目总览','users'):'',briefButton(),is('dm')?btn('transferForm','交接数据','import','primary'):'',stamp());
  const active=s.work.tasks.filter(t=>t.status!=='withdrawn');
  return `<div class="page teamPage board">
    ${heading(title,s.project.title+extra,act)}
    ${cards()}
    <div class="boardGrid"><div>
      ${section('我的待办 <span class="miniCount">'+s.inbox.length+'</span>',myItems(),'<small>跨项目</small>')}
      ${section('近期交付',taskTable(active.slice(0,6),true),btn('tasks','全部任务','arrow','text'))}
    </div><div>${helper()}${section('批次进度',batchSummary(),lead()?btn('newBatch','新批次','plus','text'):'')}</div></div>
  </div>`;
}
function intake(){
  const items=s.work.requests;
  const list=items.length?table(['需求','发起部门','优先级','期望日期','状态',''],items.map(r=>{
    const detail=staff()||own(r.uid);
    return row([label(r.title,['REQ-'+r.id,r.external_id,s.state.tools[r.tool]||'待确认'].filter(Boolean).join(' · ')),label(dept(r.department),r.author),
      priority(r.priority),esc(r.due),tag(r.status),detail?icon('next',16):''],detail?'request':'',r);
  })):empty('暂无申请','发起首条需求，注明用途、期望日期和已有资料。',btn('newRequest','发起需求','plus'));
  const actions=rowBtns(items.some(r=>r.external_id)?btn('receipts','登记回执','export'):'',
    btn('register','批量登记','import'),btn('newRequest','发起需求','plus','primary'));
  return filtered('需求受理','按申请人和统计团队权限展示正文，项目管理可跟踪排期。',actions,items,list,false);
}
function taskTable(items,compact=false){
  if(!items.length)return empty('暂无计划输出','受理申请后，统计负责人可将一项需求拆分成多张表或图。',btn('intake','查看需求','message'));
  const rich=(staff()||is('pm'))&&!compact;
  const heads=['交付物',...(rich?['主程 / 复核','优先级']:[]),'计划日期','状态',''];
  return table(heads,items.map(t=>{
    const packet=!staff()&&!is('pm')&&s.work.handoffs.find(h=>h.tid===t.id&&!['recalled','retired'].includes(h.status));
    const open=staff()?'task':is('pm')?'schedule':packet?'handoff':'request';
    return row([label(t.title,t.output+' · '+batch(t.bid)?.code),
      ...(rich?[label(person(t.owner),person(t.reviewer)),priority(t.priority)]:[]),due(t),
      tag(displayState(t))+(t.unassigned?.length?'<small class="overdue">待交接</small>':''),icon('next',15)],open,
      packet?{...t,id:packet.id}:open==='request'?{...t,id:t.iid}:t);
  }));
}
function tasks(){
  return filtered('交付计划','同批次的每个编号只计一次。点击任务可查看分工、排期或进入下一步。',
    rowBtns(briefButton(),lead()?btn('newTask','分派任务','plus','primary'):''),s.work.tasks,taskTable(s.work.tasks));
}
function transfers(){
  const items=s.work.transfers;
  const act=!is('pm','reviewer')?btn('transferForm','交接数据','import','primary'):'';
  const list=items.length?table(['数据 / 批次',...(is('pm')?[]:['传输批号','提交人','SHA-256']),'提交时间','状态',''],
    items.map(t=>row([label(t.alias,batch(t.bid).code),...(is('pm')?[]:[esc(t.reference),esc(t.sender),`<code>${t.sha.slice(0,10)}</code>`]),
      date(t.created),tag(t.status),!is('pm')?icon('next',16):''],is('pm')?'':'transfer',t))):
      empty('尚无数据交接','指定批次和数据表名后上传版本，或由统计团队引用已导入的快照。',act);
  return filtered('数据交接','统计负责人验收通过后才会启用。待验收期间暂停关联输出与批次签发。',act,items,list);
}
function jobs(){
  const items=s.work.jobs;
  const list=items.length?table(['作业 / 编号','主程','提交时间','结束时间','状态','操作'],items.map(j=>{
    const canCancel=['queued','running'].includes(j.status)&&(own(j.uid)||lead());
    return row([label('#'+j.id+' · '+j.output,batch(keyOf('tasks',j.tid)?.bid)?.code),esc(j.author),date(j.created),
      j.finished?date(j.finished):'—',tag(j.status),rowBtns(j.rid?action('record','查看结果',j.rid):'',
        j.log_id?btn('failed','日志','history','text',`data-job="${esc(j.log_id)}"`):'',
        canCancel?action('jobCancel','取消',j.id):'',action('task','任务',j.tid))+
        (j.message?`<small class="jobMsg">${esc(j.message)}</small>`:'')],'',j);
  })):empty('当前没有作业','从分配给自己的任务提交作业。工作台中的探索分析单独保存在分析记录。',btn('tasks','查看交付计划','review'));
  return filtered('SAS 作业','受控输出按队列通过本机 SAS 执行。最近 100 条作业优先展示排队和执行中的项目。',btn('jobs','刷新','refresh'),items,list,false);
}
function delivery(){
  const items=s.work.handoffs;
  const list=items.length?table(['批次 / 输出','接收方','发出时间','回执状态',''],items.map(h=>{
    const see=own(h.uid)||lead();
    return row([label(h.output,h.batch),label(dept(h.department),h.recipient),date(h.created),tag(h.status),see?icon('next',16):''],see?'handoff':'',h);
  })):empty('暂无已签发交付','签发后，指定接收人在此查看交付物、提出异议和确认签收。');
  const panels=staff()?`<section class="batchStrip">${s.work.batches.map(b=>`<button class="card" data-do="batch" data-id="${b.id}">
     ${icon('project',19)}<span>${esc(b.code)}<small>${esc(b.source)} · ${esc(b.cutoff)}</small></span>${tag(b.status)}${icon('next',16)}</button>`).join('')}</section>`:'';
  return filtered('交付中心','只使用已签发版本。异议或召回后，暂停下载并通知持有副本的成员。',
    lead()?btn('newBatch','新建批次','plus','primary'):'',items,panels+list);
}
export const topics={data:'数据管理',writing:'医学写作',safety:'安全性',schedule:'项目管理'};
function queries(){
  const items=s.work.queries;
  const list=items.length?table(['核对单 / 输出','部门','发起人','指派给','期望回复','状态',''],items.map(q=>
    row([label('Q-'+q.id,q.output),topics[q.topic],esc(q.author),esc(q.assignee),esc(q.due),
      q.status==='open'?'<span class="phase blue">待回复</span>':tag(q.status),icon('next',15)],'query',q))):
    empty('暂无核对单',staff()?'从交付任务发起核对，指定一个已授权的部门联系人。':'需要你核对的事项会出现在这里和我的待办中。');
  return filtered('部门核对','核对单未关闭时，关联输出不能通过独立复核或签发。',staff()?btn('tasks','选择任务','review'):'',items,list,false);
}
function activitySubject({entity,target}){
  if(entity==='member')return [person(target)+' · #'+target,''];
  const item=keyOf(entity==='batch'?'batches':entity==='query'?'queries':entity+'s',target);
  if(!item)return ['#'+target,''];
  switch(entity){
    case 'request':return [['REQ-'+target,item.external_id,item.title].filter(Boolean).join(' · '),staff()||own(item.uid)?'request':''];
    case 'task':return [batch(item.bid).code+' · '+item.output+' · '+item.title,staff()?'task':is('pm')?'schedule':'tasks'];
    case 'batch':return [item.code,staff()?'batch':'delivery'];
    case 'transfer':return [batch(item.bid).code+' · '+item.alias+' #'+target,is('pm')?'transfers':'transfer'];
    case 'handoff':return [item.batch+' · '+item.output+' · 交接单 #'+target,lead()||own(item.uid)?'handoff':'delivery'];
    case 'query':return ['Q-'+target+' · '+item.output,'query'];
  }
}
function activity(){
  const {items,next,read,unread}=s.activity;
  const mark=unread&&items.length?action('markActivity','将这批及更早的动态标为已读',items[0].id,'outline','check'):'';
  const header=heading('项目动态',s.project.code+' · '+unread+' 条未读。阅读位置仅自己可见，签收、核对和复核须另行处理。',rowBtns(mark,stamp()));
  const feed=items.map(e=>{
    const [subject,open]=activitySubject(e),d=e.schedule;
    const change=d?`<p>${esc(d.old_due)} → ${esc(d.new_due)}　${priorities[d.old_priority]} → ${priorities[d.new_priority]}</p>`:'';
    const who=[e.author,dept(e.role)].filter(Boolean).join(' · ');
    return `<article class="activityItem ${e.id>read?'fresh':''}">
      <div class="workTitle"><strong>${esc(e.label)}${e.id>read?'<span class="miniCount">未读</span>':''}</strong>
      <p>${esc(subject)}</p>${change}<small>${date(e.created)} · ${esc(who)}</small></div>
      ${open?action(open,'查看',e.target,'text','next'):''}</article>`;
  }).join('');
  return `<div class="page teamPage">${header}<section class="card worklist">
    ${feed||empty('暂无项目动态','这里会列出你有权查看的需求、任务和交接变更。')}
    ${next?'<div class="older">'+btn('moreActivity','查看更早的动态','down')+'</div>':''}</section></div>`;
}
export const workPages={board,activity,intake,tasks,transfers,queries,jobs,delivery};
