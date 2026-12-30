import {s,$,api,btn,empty,field,input,select,note,options,simpleTable,analyst,tableName,activeData,path,is,staff} from './ui.js';
import {esc,icon,mesh,tag,tileIcon,toolInfo,roleName,date} from './visuals.js';
import {toolsGrid} from './analysis.js';

export const projectPages={board:['协作总览','desk'],activity:['项目动态','history'],intake:['需求受理','message'],tasks:['交付计划','review'],
  transfers:['数据交接','data'],queries:['部门核对','checkdata'],jobs:['SAS 作业','code'],delivery:['交付中心','export']};
export const nav = {...projectPages,desk:['统计工作台','sparkle'],data:['数据集','data'],docs:['项目资料','book'],
  records:['分析记录','report'],review:['复核队列','review'],audit:['操作日志','history'],members:['成员管理','users']};
export const logo=`<div class="brand"><img src="/static/mark.svg" alt="" width="36" height="36"><strong>研衡</strong><span>StatDesk</span></div>`;
const activate=(id, label, glyph, badge='')=>`<button data-do="${id}" class="navLink ${s.page===id?'chosen':''}">${icon(glyph,19)}${label}${badge}</button>`;

export function modelLabel(){
  switch(s.engine.provider){
    case 'managed': return '机构 · '+s.state.managed;
    case 'bundled': return 'Qwen2.5 · 本机';
    case 'ollama': return 'Ollama · '+s.engine.model;
    case 'intranet': return '内网 · '+s.engine.model;
    case 'openai': return '本机 · '+s.engine.model;
    default:return '离线工具';
  }
}
export function shell(){
  const u=s.state.user, p=s.project, n=s.runs.filter(r=>r.state==='pending'&&!r.historical).length;
  const pages=Object.keys(nav).filter(id=>{
    if(id==='members')return is('admin');
    if(id in projectPages)return !p.demo && (id!=='jobs'||staff()) && (id!=='transfers'||staff()||is('dm','pm'));
    return staff();
  });
  const badges={review:n,board:s.inbox?.length,activity:s.work?.activity.unread,
    jobs:s.work?.jobs.filter(j=>['queued','running'].includes(j.status)).length};
  const bar=pages.map(id=>(id==='desk'?'<div class="navLabel">统计与质量</div>':'')+
    activate(id,...nav[id],badges[id]?`<b>${badges[id]}</b>`:'')).join('');
  const pick=s.state.projects.map(v=>`<button type="button" data-do="project" data-id="${v.id}"><span><b>${esc(v.code)}</b>
    <small>${esc(v.title)}</small></span>${v.id===p.id?icon('check'):''}</button>`).join('');
  return `<div id="layout"><div class="curtain" data-do="menu"></div><aside>
    ${logo}
    <div class="sidebarMain">${!p.demo?btn('newRequest','发起需求','plus','primary newRun'):analyst()?btn('tools','新建分析','plus','primary newRun'):''}
      ${!p.demo?'<div class="navLabel">项目协作</div>':''}${bar}
    </div><div class="sidebarEnd">
      ${(staff()?activate('sas','SAS 连接','code')+activate('models','模型设置','cpu'):'')+activate(p.demo?'help':'guide','使用帮助','help')}
      <button class="profile" data-do="${u.role==='demo'?'setup':'account'}">
        <span class="avatar">${u.role==='demo'?icon('user',20):esc(u.name.slice(0,1).toUpperCase())}</span>
        <span><strong>${esc(u.name)}</strong><small>${u.role==='demo'?'创建本机账户':roleName[u.role]}</small></span>${icon('next',15)}
      </button></div></aside><div class="main">
      <header><button class="square menu" title="切换侧栏" aria-label="切换侧栏" data-do="menu">${icon('menu',19)}</button>
      <div class="sep"></div>
      <details class="projectPick"><summary>${icon('project',17)}<b>${esc(p.code)}</b>${p.demo?'<span class="demo">模拟项目</span>':''}${icon('down',14)}</summary>
        <div class="pop"><div class="popTitle">切换项目</div>${pick}${analyst()&&!s.state.training?btn('newProject','新建项目','plus','text'):''}</div></details>
      <span class="slash">/</span><span class="crumb">${nav[s.page]?.[0]||'分析详情'}</span>
      <div class="spacer"></div>
      ${s.state.training?btn('persona','演练 · '+roleName[u.role],'users','practiceBtn'):''}
      ${staff()?`<button data-do="sas" class="secure" title="检测 SAS 连接">${icon('shield',16)}${s.state.sas.installed?'SAS 9.4 · '+(s.state.team?'服务端':'本机'):'SAS 未配置'}</button>
        <button class="modelPill" data-do="models" title="设置模型"><span></span><b>${esc(modelLabel())}</b>${icon('down',14)}</button>`:
        `<span class="deptName">${icon('shield',16)}${roleName[u.role]}</span>`}
      </header><main></main></div></div>`;
}
export function heading(title, sub, button=''){
  return `<div class="heading"><div><h1>${esc(title)}</h1><p>${esc(sub)}</p></div>${button}</div>`;
}
export const sources = items=>items?.length?`<div class="sources">${items.map((item,i)=>`<details><summary>${icon('doc',15)}<span>[${i+1}] ${esc(item.name)} · ${esc(item.loc)}</span>${icon('down',14)}</summary>
      <p>${esc(item.text)}</p><small>文件 #${item.id} · SHA-256 ${esc(item.sha.slice(0,12))}</small></details>`).join('')}</div>`:'';
export function recordList(rows){
  return rows.length?`<div class="card scroll"><table class="records"><thead><tr><th>分析名称</th><th>分析者</th><th>生成时间</th><th>状态</th><th></th></tr></thead><tbody>
    ${rows.map(r=>`<tr data-do="record" data-id="${r.id}" tabindex="0"><td><div class="runName">${tileIcon(r.tool)}<div><strong>${esc(r.title)}</strong>
      <small>#${String(r.id).padStart(3,'0')} · ${esc(s.state.tools[r.tool])} · ${r.task_id?'任务 #'+r.task_id:s.project.demo?'演示':'内部校对'}</small></div></div></td>
    <td>${esc(r.author)}</td><td class="num">${date(r.created)}</td><td>${r.historical?'历史 · 已退出交付':tag(r.state)}</td><td>${icon('next',16)}</td></tr>`).join('')}
    </tbody></table></div>`:empty('暂无记录','当前筛选范围内没有分析记录。',analyst()?btn('tools','新建分析','plus'):'');
}

function dialogue(){
  return `<div id="messages">${s.chat.map((m,i)=>m.role==='user'?`<div class="userMsg">${esc(m.text)}</div>`:
  `<div class="agentMsg"><span class="botIcon">${icon('sparkle',18)}</span><div>
  <div class="inline"><b>研衡助手</b><small>${esc(m.model)}</small></div><p>${esc(m.text)}</p>
  ${analyst()?(m.calls||[]).map((call,j)=>`<button class="suggest" data-do="suggest" data-id="${i}" data-index="${j}">${tileIcon(call.tool)}<span><strong>${esc(s.state.tools[call.tool])}</strong>
  <small>${call.table?esc(call.table):'检查分析配置'} · 待确认</small></span><b>设置参数 ${icon('arrow',16)}</b></button>`).join(''):''}
  ${sources(m.sources)}${m.error?btn('models','模型设置','settings','text'):''}
  </div></div>`).join('')}
  ${s.pending?`<div class="agentMsg"><span class="botIcon">${icon('sparkle')}</span><p class="thinking">正在处理问题…</p></div>`:''}</div>`;
}
export function desk(){
  const d=activeData(s.active), hasTalk=s.chat.length>0;
  const picker=s.tables.length?`<label class="pick" title="选择上下文数据集">${icon('data',16)}<span>${esc(d?.name)}</span>${icon('down',13)}
    <select id="dataPick" aria-label="当前数据集">${options(s.tables.map(t=>[t.id,tableName(t)]),s.active)}</select></label>`:
    btn('importTable','导入数据','import','text');
  const attach=s.docs.length?`<button type="button" data-do="toggleDocs" class="docPick ${s.includeDocs?'selected':''}" title="将命中的资料片段加入模型上下文" aria-pressed="${s.includeDocs}">${icon('book',16)}<span>引用资料</span>${s.includeDocs?icon('check',14):''}</button>`:'';
  const hero=`<section class="hero ${hasTalk?'hasTalk':''}">${hasTalk?'':mesh()}
    <div class="heroTitle"><h1><span class="botIcon">${icon('sparkle',22)}</span>生物统计助手</h1>
    ${hasTalk?btn('clearChat','新对话','plus','outline'):''}</div>
    ${hasTalk?dialogue():`<p>描述分析需求，或查阅项目方案。确认参数后，由本机 SAS 执行统计分析。</p>`}
    <form id="ask" class="ask">
      <textarea id="prompt" rows="2" autocomplete="off" aria-label="输入统计问题" maxlength="2000" placeholder="例如，按治疗组汇总全分析集的年龄、性别和 BMI，生成基线特征表…">${esc(s.input)}</textarea>
      <div class="askBar">${picker}${s.engine.provider==='offline'?btn('docs','项目资料','book','text muted'):attach}
      <span class="spacer"></span><small>Enter 发送</small>
      <button aria-label="发送" class="send" type="submit" ${s.pending?'disabled':''}>${icon('send',20)}</button></div>
    </form>
    ${!hasTalk?`<div class="examples"><span>试试</span>${['检查数据质量','做协方差分析','查找主要终点定义'].map(text=>btn('example',text,'','chip',`data-query="${text}"`)).join('')}</div>`:''}
    </section>`;
  const cardBtn=analyst()?btn('importTable','导入数据','import','outline'):'';
  return `<div class="page deskPage">
  <div class="studyLine"><div><h2>${esc(s.project.title)}</h2><p>${s.tables.length} 个数据集<span>·</span>${s.docs.length} 份项目资料<span>·</span>${s.runs.length} 条分析记录</p></div>
    <div class="inline">${cardBtn}${analyst()?btn('newProject','新建项目','plus','outline'):''}</div></div>
  ${hero}
  ${s.state.sas.installed?'':`<div class="inline">${note('未发现本机 SAS 9.4 或 UTF-8 配置，暂无法导入数据和运行统计分析。','warn')}${btn('sas','检查配置','settings')}</div>`}
  ${analyst()?`<section><div class="sectionTop"><h2>常用分析</h2>${btn('tools','全部工具','arrow','text after')}</div>
  <div class="toolgrid">${toolsGrid(['baseline','ancova','survival','size'])}</div></section>`:''}
  ${s.runs.length||!s.tables.length?`<section><div class="sectionTop"><h2>最近分析</h2>${btn('records','查看全部','arrow','text after')}</div>${recordList(s.runs.slice(0,4))}</section>`:
    `<section><div class="sectionTop"><h2>项目数据</h2>${btn('data','变量字典','arrow','text after')}</div>
    <div class="card">${s.tables.slice(0,4).map(f=>`<div class="fileRow"><span class="tileIcon green">${icon('data',19)}</span>
      <div><strong>${esc(f.name)}</strong><small>SAS · ${f.info.n.toLocaleString()} 行 · ${f.info.p} 列</small></div><span class="spacer"></span>
      ${btn('preview','查看数据','table','text',`data-id="${f.id}"`)}
      ${analyst()?btn('dataQC','质控','checkdata','outline',`data-id="${f.id}"`):''}</div>`).join('')}</div></section>`}
  </div>`;
}

export function dataPage(){
  return `<div class="page">${heading('数据集','每次导入保存为独立版本，文件内容由 SHA-256 标识。',analyst()?btn('importTable','导入数据','import','primary'):'')}
    ${s.project.demo?note('此项目使用内置模拟数据。创建新项目后即可导入已去标识化的统计数据。'):''}
    ${s.tables.length?`<div class="dataCards">${s.tables.map(t=>`<div class="card dataCard">
      <div class="inline split"><div class="inline"><span class="tileIcon green">${icon('data',20)}</span><div><h3>${esc(t.name)}</h3><small>#${t.id} · ${date(t.created)}</small></div></div>
      ${analyst()?btn('dataQC','质控','checkdata','outline',`data-id="${t.id}"`):''}</div>
      <div class="dataStats">${[[t.info.n,'记录'],[t.info.p,'变量'],[t.info.missing,'缺失单元格']].map(([n,l])=>`<div><b>${n.toLocaleString()}</b><small>${l}</small></div>`).join('')}</div>
      <div class="inline split"><small class="num" title="${t.sha}">SHA-256 · ${t.sha.slice(0,12)}</small>
      ${btn('preview','查看数据','arrow','text after',`data-id="${t.id}"`)}</div>
      ${t.info.sas?`<a class="btn text" href="/api${path('/files/'+t.id+'/sas')}" download>${icon('export',15)} SAS 字典程序与日志</a>`:''}</div>`).join('')}</div>`:empty('尚未导入数据','支持 CSV、TSV、XLSX、XPT 和 SAS7BDAT。')}
    <div class="sectionTop"><h2>变量字典</h2>${s.tables.length?select('dictSelect',s.tables.map(t=>[t.id,tableName(t)]),s.active,'aria-label="选择数据集"'):''}</div>
    ${s.tables.length?`<div class="card" id="dictionary">${dictionary(s.active)}</div>`:''}</div>`;
}
export function dictionary(id){
  const t=activeData(id);
  return simpleTable(['变量','推断类型','不同值','缺失数','缺失率','水平示例'],t.info.fields.map(f=>[f.name,f.numeric?'数值':f.unique?'字符':'空列',f.unique,f.missing,f.missing_rate.toFixed(1)+'%',f.levels.length<=8?f.levels.slice(0,5).join('、'):'—']));
}
export function docsPage(){
  return `<div class="page">${heading('项目资料','检索本项目的研究方案、SAP 和操作规程。每条引文可定位到导入版本。',analyst()?btn('importDoc','添加资料','import','primary'):'')}
    <form id="searchDocs" class="searchRow">${icon('search') }<input name="q" placeholder="检索关键词，如主要终点、缺失处理、FAS" aria-label="检索词" maxlength="180" required><button class="btn primary">检索</button></form>
    <div id="docResults"></div>
    <div class="sectionTop"><h2>资料库</h2><small>${s.docs.length} 份文件</small></div>
    ${s.docs.length?`<div class="card">${s.docs.map(d=>`<div class="fileRow"><span class="tileIcon blue">${icon('doc',20)}</span>
    <div><strong>${esc(d.name)}</strong><small>文件 #${d.id} · ${d.info.chunks} 个片段 · ${date(d.created)}</small></div><span class="spacer"></span>
    ${btn('preview','查看原文','book','outline',`data-id="${d.id}"`)}</div>`).join('')}</div>`:empty('资料库为空','支持文字版 PDF、Word 文档、TXT 和 Markdown。')}
    </div>`;
}

export function historyPage(review=false){
  const selected=review?'pending':'';
  return `<div class="page">${heading(review?'复核队列':'分析记录',review?'由独立复核人核对输入版本、统计口径和输出，再填写意见。':'查看分析结果、复用参数或导出文件。',!review&&analyst()?btn('tools','新建分析','plus','primary'):'')}
    <div class="filters"><div class="filterSearch">${icon('search',16)}<input id="filterText" placeholder="搜索分析名称或编号" aria-label="搜索分析"></div>
    ${select('status',[['','全部状态'],['pending','待复核'],['approved','已复核'],['returned','已退回'],['draft','草稿'],['historical','已退出交付']],selected,'aria-label="状态"')}</div>
    <div id="list">${recordList(s.runs.filter(r=>!selected||(!r.historical&&r.state===selected)))}</div></div>`;

}
