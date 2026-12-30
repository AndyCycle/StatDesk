import {s,btn,analyst,note,simpleTable,path} from './ui.js';
import {icon,esc,tag,date,tileIcon} from './visuals.js';

function plot(item){
  const label=item.result.figure;
  if(!label)return '';
  const url='/api'+path('/runs/'+item.id+'/export/png');
  return `<section class="card graph"><div class="sectionTop"><h3>${esc(label)} · SAS SGPLOT</h3>
    <a href="${url}" download="${esc(item.code)}_${item.id}.png" class="btn text">${icon('export',15)}下载 PNG</a></div>
    <img class="sasGraph" src="${url}" alt="${esc(label)}，SAS 原始统计图"></section>`;
}

export function resultView(item){
  const r=item.result,u=s.state.user,sas=r.sas;
  const safe=(j)=>esc(JSON.stringify(j,null,2));
  const actions=[];
  if(item.control){
    actions.push(btn('task','返回交付任务','review','primary',`data-id="${item.control.tid}"`));
  }else{
    if(!item.demo&&analyst()&&item.uid===u.id&&item.state==='draft'&&!sas.compared)actions.push(btn('submit','内部复核','review','primary'));
    if(item.state==='pending'&&u.id!==item.uid&&['reviewer','admin'].includes(u.role))actions.push(btn('decide','填写复核意见','review','primary'));
    if(analyst())actions.push(btn('rerun','复用参数','refresh','outline'));
  }
  actions.push(btn('reproduce','SAS 复算','checkdata','outline'));
  const link=(type,label)=>`<a class="btn ghost" href="/api${path('/runs/'+item.id+'/export/'+type)}" download>${icon('export',15)}${label}</a>`;
  const restrict=!item.demo&&!['admin','lead'].includes(u.role)&&item.uid!==u.id&&
    (item.state==='draft'||(item.control&&(!item.control.current||item.control.reviewer!==u.id)));
  const exports=restrict?[]:['rtf','docx','xlsx','json'].map((type,i)=>link(type,['RTF','Word','Excel','JSON'][i]));
  return `<div class="page result">
    <div class="resultTop">${btn('records','分析记录','back','text muted')}<span>/</span><span class="num">#${item.id}</span>${tag(item.state)}
    <span class="spacer"></span>${actions.join('')}</div>
    <div class="heading"><div><h1>${esc(item.title)}</h1><p>${esc(sas.output_id)} · ${esc(item.author)} · ${date(item.created)} ${item.parent?'· 基于 #'+item.parent:''}</p></div>
    <div class="exports">${exports.join('')}</div></div>
    ${item.demo?'':item.control?note(item.control.current?'当前任务输出 · '+item.control.code+' · '+item.control.shell+'。请回到交付任务操作。':'该记录已退出交付，历史审批仅供追溯。','warn'):
      note('内部分析，仅供校对。跨部门交付请从交付计划的任务发起。')}
    <div class="card sasReport">
    <div class="inline"><span class="tileIcon green">${icon('checkdata',20)}</span><div><strong>SAS · PROC ${esc(sas.procedure)}</strong>
    <small>${esc(sas.version)} · ${sas.seconds} s · ${sas.errors} 错误 · ${sas.warnings} 警告${item.demo?' · 模拟数据':''}</small></div></div>
    <div class="inline">${btn('program','程序','code','text')}${btn('log','日志','history','text')}
    ${link('html','SAS 报表')}${link('zip','SAS 存档')}</div></div>
    ${sas.compared?note(`基于 #${item.parent} 的同程序复算。PROC COMPARE 核对的 ${sas.compared.length} 份输出均一致，仍需独立质控。`):''}
    ${r.crosscheck?note('SAS 交叉核对通过 · PROC '+r.crosscheck.method+' · '+r.crosscheck.units+
      (r.tool==='ae'?' 个分组单元的分母、发生人数和次数完全一致。':' 项组别人数与模型统计量，模型绝对容差 '+r.crosscheck.tolerance+'。')+
      '两套计算共用输入与参数，仍需独立质控。'):''}
    ${item.plan.population||item.plan.source||item.plan.cutoff?`<p class="scope">${[item.plan.population,item.plan.source,item.plan.cutoff?'数据截止 '+item.plan.cutoff:''].filter(Boolean).map(esc).join('　 / 　')}</p>`:''}
    ${item.reviewer?`<div class="card opinion"><strong>${esc(item.reviewer_name)} · ${date(item.reviewed)}</strong><p>${esc(item.comment)}</p></div>`:''}
    <div class="card metrics">${r.metrics.map(m=>`<div><span>${esc(m.label)}</span><strong>${esc(m.value)}</strong></div>`).join('')}</div>
    ${plot(item)}
    ${r.tables.map(t=>`<section class="card resultTable"><h3>${esc(t.title)}</h3>${simpleTable(t.headers,t.rows,'statTable')}</section>`).join('')}
    <section class="card notes"><h3>统计口径与方法</h3><ol>${r.notes.map(n=>`<li>${esc(n)}</li>`).join('')}</ol></section>
    <details class="card trace"><summary>参数与版本追溯 ${icon('down',16)}</summary>
      <p>工作台 · StatDesk ${esc(item.version)}　统计引擎 · SAS ${esc(sas.version)} / ${esc(sas.encoding)}　作业 · ${esc(sas.job)}
      <br>记录 SHA-256 <code>${esc(item.digest)}</code><br>程序 SHA-256 <code>${esc(sas.program_sha)}</code>
      <br>日志 SHA-256 <code>${esc(sas.log_sha)}</code><br>存档 SHA-256 <code>${esc(item.archive_sha)}</code></p>
      ${item.inputs.map(i=>`<p>文件 #${i.id} · ${esc(i.name)} · ${i.n} 行 × ${i.p} 列<br> 输入 SHA-256 <code>${esc(i.sha)}</code><br> 快照 SHA-256 <code>${esc(i.snapshot_sha)}</code></p>`).join('')}
      <h4>运行参数</h4><pre>${safe(item.plan)}</pre><h4>SAS 数值输出</h4><pre>${safe(r.numbers)}</pre>
      <h4>日志标记与复算</h4><pre>${safe(sas)}</pre>
      <p>SAS 存档保留程序、日志、报告与输出表，不含原始输入表。请按项目权限管理文件，日志和报告内含项目信息。</p>
      ${analyst()?btn('replayPackage','导出受控复算包（含输入）','export','outline topgap'):''}
    </details></div>`;
}
