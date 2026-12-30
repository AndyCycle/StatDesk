import {s,is,lead,staff,analyst,$,dialog,api,modal,note,input,field,select,btn,toast,path,simpleTable,empty,busy} from './ui.js';
import {icon,date,esc,roleName} from './visuals.js';
import {action,batch,keyOf,own,person,dept,log,kv,rowBtns,tag,priorities,status,topics,displayState} from './board.js';
import {planDialog} from './analysis.js';
import {checkNumbers,numericProof,numericStatus} from './numeric.js';
import {matchRelease,verifiedPacket} from './verify.js';

let hooks;
const grid=(...items)=>`<div class="formGrid">${items.join('')}</div>`;
const options=(obj,blank='')=>[[ '',blank||'请选择'],...Object.entries(obj)];
const text=(name,value='',hint='',rows=3,len=1200)=>`<textarea name="${name}" rows="${rows}" maxlength="${len}" placeholder="${esc(hint)}" required>${esc(value)}</textarea>`;
const reason=(hint='简述依据、变更影响和后续安排')=>field('操作说明',text('note','',hint),true);
const scheduleFields=(r={})=>field('计划日期',input('due',r.due,'','type="date" required'))+
  field('优先级',select('priority',Object.entries(priorities),r.priority||'normal'));
const people=(roles)=>[['','请选择已授权成员'],...s.work.people.filter(p=>roles.includes(p.role)).map(p=>[p.id,p.name+' · '+dept(p.role)])];
const assignment=(t={})=>field('主程',select('owner',people(['admin','analyst','lead']),t.owner,'required'))+
  field('独立复核',select('reviewer',people(['admin','lead','reviewer']),t.reviewer,'required'));
const openBatches=()=>s.work.batches.filter(b=>b.status==='open');
const chooseBatch=()=>{
  const choices=openBatches().map(b=>[b.id,b.code+' · '+b.cutoff]);
  if(choices.length>1)choices.unshift(['','请选择本轮批次']);
  return field('交付批次',select('bid',choices,'','required'));
};
const data=fd=>Object.fromEntries(fd.entries());
const decide=(label,id,route,op,k,cls='outline')=>action(route,label,id,cls,'',`data-op="${op}" data-label="${esc(k||label)}"`);
const wrap=(label,value)=>`<h3 class="subheading">${esc(label)}</h3>${value}`;
const confirm=msg=>`<label class="checkline"><input type="checkbox" required>${esc(msg)}</label>`;

async function saved(message,page=s.page){
  dialog.close();
  await hooks.refresh(page);
  toast(message);
}
async function update(url,payload,message,page){
  const result=await api(path(url),payload);
  await saved(message,page);
  return result;
}
function change(label,sub,url,base,detail='',page){
  modal(label,sub,detail+reason(),label,async fd=>update(url,{...base,...data(fd)},'操作已记录',page));
}

function availableMethods(department){
  const only=s.state.request_limits[department];
  return only?{[only]:s.state.tools[only]}:s.state.tools;
}
async function registerFile(kind,example=false){
  const project=s.project,blob=await api(path('/'+kind+'.xlsx'+(example?'?example=true':'')));
  if(s.project.id!==project.id)return;
  const link=document.createElement('a');
  link.href=URL.createObjectURL(blob);
  link.download=project.code+'_'+s.state.user.role+'_'+kind+(example?'_TRIAL':'')+'.xlsx';
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}
function register(){
  const sub=s.project.code+' · '+dept(s.state.user.role),route=path('/register.xlsx');
  modal('批量登记需求',sub,
    rowBtns(btn('registerTemplate','下载本部门模板','export'),s.state.training?btn('exampleRegister','下载演练示例表','export'):'')+
    '<p>每行一项申请，使用部门登记表中的唯一单号，保留前导零并按文本填写。保留表头，期望日期用 YYYY-MM-DD。</p>'+
    field('选择已填模板',input('file','','','type="file" accept=".xlsx" required'),true,'最多 100 行、256 KB。请使用纯值，取消合并、隐藏与筛选。')+
    '<div id="registerErrors" role="alert"></div>'+
    note('请勿录入受试者信息、个例报告或凭据。仅登记需求，不运行 SAS，不向外部系统发送资料。')+
    '<details class="proof"><summary>填写优先级与流程代号</summary>'+
    simpleTable(['优先级','含义'],Object.entries(priorities))+
    simpleTable(['流程代号（可留空）','适用流程'],Object.entries(availableMethods(s.state.user.role)))+'</details>',
    '逐行预检',async(fd,form)=>{
      const file=fd.get('file'),errors=$('#registerErrors',form);
      errors.replaceChildren();
      if(!file.size||file.size>256*1024)throw new Error('请选择 256 KB 以内的非空 XLSX 文件。');
      const result=await api(route,file,true);
      if(result.errors.length){
        errors.innerHTML=note('整表尚未提交。请在原表修正后重新选取文件。','warn')+
          simpleTable(['行号','需修正'],result.errors.map(e=>[e.line,e.message]));
        errors.scrollIntoView({block:'nearest'});
        return;
      }
      const {rows,token}=result,fresh=rows.filter(r=>r.action==='new').length;
      const preview=simpleTable(['行号','外部单号','处理','标题','期望日期','优先级','建议流程'],
        rows.map(r=>[r.line,r.external_id,r.iid?'REQ-'+r.iid+' · '+status[r.status]:'新增',r.title,r.due,priorities[r.priority],s.state.tools[r.tool]||'待确认']))+
        '<details class="proof"><summary>核对工作说明与资料编号</summary>'+
        rows.map(r=>`<h4>${esc(r.external_id)} · ${esc(r.reference||'未填依据')}</h4><p class="workText">${esc(r.body)}</p>`).join('')+'</details>'+
        note('同一项目和部门下，单号与内容一致的已有申请沿用原编号和状态，不覆盖原记录。');
      if(!fresh)return modal('全部已有回执',sub,preview,null,null,'wide');
      modal('新增 '+fresh+' 项 · 已登记 '+(rows.length-fresh)+' 项',sub,
        preview+confirm('我已核对所属项目、外部单号、需求内容和日期。'),'确认登记',async()=>{
          const result=await api(route+'?confirm='+token,file,true);
          await saved('已新增 '+result.created+' 项，沿用 '+(rows.length-result.created)+' 项。可下载登记回执。','intake');
        },'wide');
    });
}
function newRequest(message='',tool='',reference=''){
  const key=crypto.randomUUID();
  const body=grid(field('需求标题',input('title','','例如，CSR 第 11 章主要终点汇总','required maxlength="100"'),true),
    field('工作说明',text('body',message,'用途、终点、口径及期望产物，请勿输入受试者明细或凭据。',4,3000),true),
    field('建议流程',select('tool',options(availableMethods(s.state.user.role),'交由统计团队确认'),tool)),
    field('受控资料编号',input('reference',reference,'例如，SAP v1.1 第 8 节','maxlength="160"')),scheduleFields())+
    rowBtns(btn('reviewInput','用助手预检','sparkle','outline'))+'<div id="suggestions"></div>';
  const form=modal('发起需求',dept(s.state.user.role)+' · '+s.project.code,body+
    (is('pm')?note('项目管理接收状态回执。需要统计结果的，请由实际使用部门发起。'):
     is('pv')?note('仅用于汇总与核对。个例处理及限时报告继续使用机构安全性系统。','warn'):''),'提交需求',async fd=>{
    const item=await api(path('/requests'),{...data(fd),key});
    await saved('需求已登记 · REQ-'+item.id,'intake');
  });
  $('[data-do=reviewInput]',form).onclick=e=>busy(e.currentTarget,async()=>{
    const raw=form.elements.body.value.trim();
    if(!raw)throw new Error('请先填写工作说明。');
    const result=await propose(raw);
    if(!form.isConnected||form.elements.body.value.trim()!==raw)return;
    if(!form.elements.tool.value&&result.tools.length===1)form.elements.tool.value=result.tools[0];
    if(!form.elements.reference.value&&result.reference)form.elements.reference.value=result.reference;
    $('#suggestions',form).innerHTML=suggestion(result);
  });
}
const propose=(raw,progressOnly=false)=>api(path('/triage'),progressOnly?{text:raw,progress_only:true}:{text:raw,engine:s.engine});
const draftTable=rows=>simpleTable(['建议编号','待确认的统计流程'],
  rows.map(item=>[item.output||'待填写',s.state.tools[item.tool]]));
export function progressAnswer(r){
  const full=r.scope!=='own',cross=r.scope==='portfolio',filter=r.filters.join('，')||'当前全部有效任务';
  const rows=r.tasks.map(t=>[...(cross?[t.project+' · v'+t.revision]:[]),t.batch+' / '+t.output,'REQ-'+t.iid+' · '+t.title,t.due,status[t.status],
    t.handoff?status[t.handoff]:'未发出',...(full?[t.owner,t.reviewer,t.risks.join('、')||'—']:[])]);
  return note((cross?'全部已授权项目':full?'当前项目':'当前项目中由我接收的需求')+' · '+filter+' · '+rows.length+' 项。未列入已撤销输出。')+
    (rows.length?simpleTable([...(cross?['项目']:[]),'批次 / 编号','需求','计划日期','任务','最近交接',...(full?['主程','复核','风险']:[])],rows):
      empty('未找到匹配项','请核对当前项目、申请编号和已识别的筛选条件。'))+
    '<p class="workText">仅应用上方列明的条件。任务状态与最近交接分开展示，召回后须停用旧版。项目记录未发送给模型。</p>';
}
function suggestion(r){
  if(r.mode==='progress')return progressAnswer(r.progress);
  if(r.mode==='external')return note(r.next,'warn');
  return `<div class="proposal"><b>${esc(r.model)} · ${esc(r.tools.map(k=>s.state.tools[k]).join('、')||'待人工确认')}</b>
    <p>${esc(r.next)}</p>${r.outputs.length>1?draftTable(r.outputs):''}${r.hints.map(x=>`<p>${esc(x)}</p>`).join('')}
    ${r.evidence.length?'<h4>原文提及 · 请核对版本和用途</h4>'+simpleTable(['项目','原文'],r.evidence.map(e=>[e.label,e.text])):''}<h4>需确认</h4>
    <ul>${r.checklist.map(t=>`<li>${esc(t)}</li>`).join('')}</ul>
    ${r.conflict?note('模型原建议为'+s.state.tools[r.suggestion]+'，与明确要求或授权范围不符，未采纳。请核实方法。','warn'):
      r.suggestion?note('模型单项建议为'+(s.state.tools[r.suggestion]||'待澄清')+'。拆分清单按原文与部门权限生成。'):''}</div>`;
}
async function preflight(progressOnly=false){
  const box=$('#briefText'),raw=box.value.trim();
  if(!raw&&!progressOnly){box.focus();throw new Error('请先输入工作需求。');}
  const pid=s.project.id;
  const result=await propose(raw||'项目进度',progressOnly);
  if(s.project.id!==pid||!box.isConnected||box.value.trim()!==raw)return;
  if(result.mode==='progress'){
    const summary=result.progress;
    const sub=summary.scope==='portfolio'?'跨项目 · '+summary.date:s.project.code+' · '+summary.date+' · v'+summary.revision;
    return modal('进度查询',sub,progressAnswer(summary)+
      rowBtns(btn('tasks','交付计划','review'),btn('delivery','交付中心','export'),
        s.brief?btn('brief','项目简报','report'):'',lead()||is('pm')?btn('portfolio','跨项目总览','users'):''),
      null,null,'wide');
  }
  if(result.mode==='external')return modal('请使用机构安全性系统','未提交任何申请',suggestion(result));
  modal('需求预检','仅提供建议，尚未发起需求或运行 SAS。',suggestion(result),'带入需求单',()=>newRequest(raw,result.tools.length===1?result.tools[0]:'',result.reference));
}
function scopeSources(r){
  if(!r.sources?.length)return '';
  const entries=r.sources.flatMap((x,i)=>x.outputs.map(o=>[i?'补充回复 #'+x.event:'申请原文',o.output||'待填写',s.state.tools[o.tool]]));
  return (r.draft_warnings.length?note(r.draft_warnings.join('')+' 请逐条核对，确认后手工填写分派模板。','warn'):'')+
    (entries.length?wrap('待确认的输出来源',simpleTable(['来源','编号','建议流程'],entries)):'');
}
async function request(id){
  const r=await api(path('/requests/'+id));
  const decisions=[];
  const cmd=(op,title,cls)=>decisions.push(decide(title,id,'requestChange',op,title,cls));
  if(lead()){
    if(['new','accepted'].includes(r.status)){
      decisions.push(action('newTask','安排输出',id,'primary','plus'));
      if(openBatches().length)decisions.push(action('bulkPlan','批量分派',id,'outline','doc'));
    }
    if(r.status==='new')cmd('clarify','请补充资料');
    if(['new','clarify'].includes(r.status))cmd('decline','退回申请');
    if(!['declined','withdrawn'].includes(r.status))decisions.push(action('delegate','移交申请',id,'outline'));
  }
  if(own(r.uid)){
    if(r.status==='clarify')cmd('reply','补充资料','primary');
    if(['new','clarify'].includes(r.status))cmd('withdraw','撤销申请');
  }
  modal(r.title,['REQ-'+id,r.external_id,dept(r.department),'v'+r.rev].filter(Boolean).join(' · '),
    rowBtns(tag(r.status),...decisions)+kv([['期望日期',r.due],['优先级',priorities[r.priority]],['建议流程',s.state.tools[r.tool]],['依据',r.reference]])+
    `<p class="workText">${esc(r.body)}</p>`+scopeSources(r)+wrap('处理过程',log(r.history)),null,null,'wide');
}

function delegate(id){
  const r=keyOf('requests',id);
  const list=s.work.people.filter(p=>p.id!==r.uid&&(r.department==='stats'?['lead','admin','analyst','reviewer'].includes(p.role):p.role===r.department));
  change('移交申请',r.title,'/requests/'+id+'/delegate',{rev:r.rev},
    field('同部门新接收人',select('uid',list.map(p=>[p.id,p.name]),'','required'))+
    note('新接收人将看到申请正文与处理记录。已签发的交付仍属于原接收人。','warn'));
}
function requestChange({id,op,label}){
  const r=keyOf('requests',id);
  change(label,r.title,'/requests/'+id,{rev:r.rev,action:op},note('说明对申请人和统计团队可见。'));
}

const batchFields=(b={})=>grid(!b.id?field('批次编号',input('code','','DRY-01 或 FINAL','required maxlength="40"')):'',
  field('数据截止日期',input('cutoff',b.cutoff,'','type="date" required')),
  field('方案或 SAP 版本',input('source',b.source,'例如，SAP 1.1','required maxlength="160"')),
  field('表壳版本 / 输出规范',input('shell',b.shell,'例如，TFL 2.0','required maxlength="100"')));
function batchRules(b){
  return kv([['独立数值核对',b.require_numeric?'每项须通过 SAS 数值核对':'按项目质控计划执行，启动后须通过'],
    ['签发人',b.separate_signer?'不得兼任批次内的主程或复核人':'不得兼任批次内的主程']]);
}
function newBatch(){
  modal('新建批次','在同一项目内区分试跑、中期和最终交付。',
    batchFields()+wrap('附加复核要求 · 建立后固定',
      `<label class="checkline"><input type="checkbox" name="require_scope" value="true" ${s.state.team?'checked':''}>签发前必须确认交付范围清单</label>`+
      '<label class="checkline"><input type="checkbox" name="require_numeric" value="true">每项输出批准前必须通过 SAS 独立数值核对</label>'+
      '<label class="checkline"><input type="checkbox" name="separate_signer" value="true">签发人还须独立于本批次的所有复核人</label>')+
      note('所有批次都要求主程与复核人分开、同版复算和登记独立质控报告。请按质控计划选择，先确认可用人员。盲态和非盲态须分项目授权。'),'建立批次',
    fd=>update('/batches',data(fd),'批次已建立','delivery'));
}
function newTask(id){
  if(!openBatches().length)return modal('先创建交付批次','用于冻结数据截止日和分析依据。',note('创建后请回到申请安排输出。'),'新建批次',newBatch);
  const items=s.work.requests.filter(r=>['new','accepted'].includes(r.status));
  if(!items.length)return modal('没有可分派的需求','已退回或待补充的申请暂不可分派。',note('请先发起一项工作需求。'),'发起需求',()=>newRequest());
  const first=keyOf('requests',id)||(items.length===1?items[0]:{});
  const choices=items.map(r=>[r.id,'REQ-'+r.id+' · '+dept(r.department)+' · '+r.title]);
  if(!first.id)choices.unshift(['','请选择申请及接收部门']);
  const form=modal('安排输出','同一申请可拆分多项输出，每个编号独立执行和复核。',
    grid(field('需求',select('iid',choices,first.id,'required'),true),
         chooseBatch(),field('分析流程',select('tool',options(s.state.tools),first.tool,'required')),
         field('输出编号',input('output','','T14.2.1','required maxlength="40"')),field('输出名称',input('title',first.title,'','required maxlength="100"')),
         field('分析人群',input('population','','如 FAS','maxlength="60"')),field('主表代号',input('primary','','ADSL','maxlength="40"')),
         field('事件表代号',input('secondary','ADAE','','maxlength="40"')),assignment(),scheduleFields(first))+
         note('已授权项目成员才会出现在名单中。主表代号与数据交接时填写的代号对应。'),
    '确认分派',async fd=>{
      const v=data(fd),r=keyOf('requests',v.iid);
      await update('/tasks',{...v,rev:r.rev,batch_rev:batch(+v.bid).rev},'已安排任务','tasks');
    },'wide');
  const f=form.elements;
  function toolChange(){
    const k=f.tool.value,noInput=['sap','size'].includes(k);
    f.output.value=s.state.outputs[k]||'';
    f.primary.value=k==='mmrm'?'ADVS':'ADSL';
    f.population.value=k==='ae'?'安全集':k==='qc'?'全部记录':'';
    for(const el of [f.population,f.primary,f.secondary]){
      el.disabled=noInput||el===f.secondary&&k!=='ae';
      el.closest('label').hidden=el.disabled;
      el.required=!el.disabled;
    }
  }
  f.iid.onchange=()=>{
    const r=keyOf('requests',f.iid.value)||{priority:'normal'};
    for(const key of ['title','tool','due','priority'])f[key].value=r[key]||'';
    toolChange();
  };
  f.tool.onchange=toolChange;
  toolChange();
  const applyScope=()=>{
    const department=keyOf('requests',f.iid.value)?.department;
    const allowed=s.state.request_limits[department];
    for(const opt of f.tool.options)opt.disabled=!!allowed&&opt.value!==allowed;
    if(allowed){f.tool.value=allowed;toolChange();}
  };
  f.iid.addEventListener('change',applyScope);
  applyScope();
}

async function bulkPlan(id){
  const r=await api(path('/requests/'+id));
  const draft=r.outputs.length&&r.outputs.length<=100;
  const url=bid=>path('/requests/'+id+'/tasks.xlsx?bid='+bid);
  const form=modal('按 Excel 批量分派','REQ-'+id+' · '+r.title,grid(chooseBatch(),
    '<div class="rowBtns"><a class="btn outline" id="template" download>下载本批次模板</a>'+
    (draft?'<a class="btn outline" id="draft" download>下载拆分草稿</a>':'')+'</div>',
    field('填写后的模板',input('file','','','type="file" accept=".xlsx" required'),true,'不超过 100 项、256 KB，不使用公式，不含试验数据。'))+
    scopeSources(r)+(draft?note('按申请原文与补充回复提取 '+r.outputs.length+' 项。请核对遗漏与冲突，按表壳填写标题、人群、输入表及责任人。'):'')+
    note('每行一个输出。保留表头，计划日期用 YYYY-MM-DD。请从表内下拉项选择流程、主程、复核和优先级。')+
    '<details class="proof"><summary>查看流程代号与填表说明</summary>'+
    simpleTable(['流程代号','用途'],Object.entries(availableMethods(r.department)))+
    '<p>样本量和 SAP 无需填表代号。其他流程填写分析人群和主表，不良事件汇总另填事件表。</p></details>',
    '预览分派',async fd=>{
      const bid=+fd.get('bid'),file=fd.get('file'),route=url(bid);
      if(!file.size||file.size>256*1024)throw new Error('请选择 256 KB 以内的非空 Excel 模板。');
      const {rows,sha}=await api(route,file,true);
      modal('核对 '+rows.length+' 项输出',batch(bid).code+' · REQ-'+id+' · '+r.title,
        simpleTable(['编号','输出名称','流程','人群','数据表','主程','复核','日期','优先级'],
          rows.map(t=>[t.output,t.title,s.state.tools[t.tool],t.population,[t.primary,t.secondary].filter(Boolean).join(' / '),t.owner,t.reviewer,t.due,priorities[t.priority]]))+
        note('确认后整批创建任务。任一行未通过检查时整批不写入。本次操作不会执行 SAS。')+
        confirm('已核对需求范围、批次、主程、复核和计划日期。'),'确认批量分派',async()=>{
          await api(route+'&confirm='+sha,file,true);
          await saved('已分派 '+rows.length+' 项输出','tasks');
        },'wide');
    });
  const f=form.elements,a=$('#template',form),d=$('#draft',form);
  f.bid.onchange=()=>{
    f.file.value='';
    f.file.disabled=a.hidden=!f.bid.value;
    a.href=f.bid.value?'/api'+url(f.bid.value):'';
    if(d){d.hidden=a.hidden;d.href=f.bid.value?a.href+'&draft=true':'';}
  };
  f.bid.onchange();
}
function schedule(id){
  const t=keyOf('tasks',id),locked=batch(t.bid).status!=='open'||t.status==='withdrawn';
  if(locked)return modal(t.title,t.output,tag(t.status)+kv([['主程',person(t.owner)],['复核',person(t.reviewer)],['日期',t.due],['优先级',priorities[t.priority]]]));
  change('调整排期',t.output+' · '+t.title,'/tasks/'+id,{action:'schedule',rev:t.rev},grid(scheduleFields(t)));
}
function taskChange({id,op,label}){
  const t=keyOf('tasks',id);
  const detail=op==='reassign'?grid(assignment(t)):'';
  change(label,t.output+' · '+t.title,'/tasks/'+id,{rev:t.rev,action:op},
    detail+(['withdraw','reopen','reassign'].includes(op)?note('原分析记录保留，当前选择将清除，须重新执行及复核。','warn'):''));
}
async function task(id){
  const data=await api(path('/tasks/'+id));
  const t=keyOf('tasks',id);
  if(t.rev!==data.rev){dialog.close();await hooks.refresh();return task(id);}
  const b=batch(t.bid),mine=own(t.owner),reviewer=own(t.reviewer),ops=[],inputs=[t.input_key,t.event_key].filter(Boolean);
  const missing=inputs.filter(k=>!t.inputs[k]),locked=b.status!=='open';
  const latest=data.numeric.find(c=>c.rid===t.rid);
  const needsCheck=t.status==='review'&&b.require_numeric&&!latest;
  const hold=needsCheck||latest&&latest.status!=='match';
  const cmd=(op,label)=>ops.push(decide(label,id,'taskChange',op));
  if(t.rid)ops.push(action('record','分析 #'+t.rid,t.rid,'primary','report'));
  if(!locked){
    if(t.status!=='withdrawn'&&(lead()||mine||reviewer))ops.push(action('newQuery','发起核对',id,'outline','message'));
    if(mine&&['assigned','working','draft','returned','invalidated'].includes(t.status)&&!missing.length&&!t.pending.length&&!t.unassigned.length){
      ops.push(action('taskPlan',t.status==='draft'?'重新运行':'配置 SAS',id,'primary','play'));
    }
    if(t.status==='draft'&&mine&&!t.needs_rerun)ops.push(decide('提交复核',id,'quality','submit',null,'primary'));
    if(t.status==='review'&&reviewer&&!t.needs_rerun){
      if(latest?.status!=='running')ops.push(action('checkNumbers','独立数值核对',id,'outline','checkdata'));
      if(!hold)ops.push(decide('独立复核',id,'quality','approve',null,'primary'));
      ops.push(decide('退回修改',id,'quality','return'));
    }
    if(t.status==='running')ops.push(btn('jobs','查看队列','code'));
    if(mine||lead()){
      if(['assigned','returned','invalidated'].includes(t.status))cmd('start','开始编程');
      if(['assigned','working','returned','invalidated'].includes(t.status))cmd('block','登记阻塞');
      if(t.status==='blocked')cmd('resume','解除阻塞');
    }
    if(lead()){
      if(!['withdrawn','running'].includes(t.status)){
        ops.push(action('schedule','调整排期',id,'outline'));
        cmd('reassign','重新指派');
        cmd('withdraw','撤销输出');
      }
      if(['withdrawn','approved','review','draft'].includes(t.status))cmd('reopen','重开任务');
    }
  }
  ops.push(action('batch','查看批次',b.id,'text'));
  const holds=s.work.queries.filter(q=>q.tid===t.id&&q.status!=='resolved');
  for(const q of holds)ops.push(action('query','核对单 Q-'+q.id,q.id));
  const warnings=[missing.length?'尚未验收 '+missing.join('、'):'',
    t.needs_rerun?'历史版本的分析与审批已保留。请负责人重开已送审或已复核的任务，由主程重新运行并再次独立复核':'',
    needsCheck?'本批次须先通过独立数值核对':hold?numericStatus(latest)+'，暂停批准':'',
    t.pending.length?'待处理的传输 '+t.pending.join('、'):'',t.unassigned.length?'相关成员未授权，请先交接':'',
    holds.length?'未关闭核对将阻止复核通过与签发':''].filter(Boolean);
  modal(t.output+' · '+t.title,b.code+' · 需求 #'+t.iid+' · v'+t.rev,
    rowBtns(tag(displayState(t)),...ops)+(warnings.length?note(warnings.join('。'),'warn'):'')+
    kv([['主程 / 复核',person(t.owner)+' / '+person(t.reviewer)],['计划日期',t.due],['依据',b.source+' · '+b.shell],
      ['数据截止',b.cutoff],['分析人群',t.population],['已选快照',inputs.map(k=>k+' '+(t.inputs[k]?'#'+t.inputs[k]:'待交接')).join(' / ')]])+
    data.numeric.map(c=>numericProof(c,c===latest&&hold)).join('')+
    data.reviews.map(q=>`<details class="proof"><summary>分析 #${q.rid} · 质控证据${q.rid===t.rid?'':'（历史）'}</summary>
      ${kv([['复算记录','#'+q.compare_id],['独立程序',q.program],['报告',q.reference],['差异',q.resolution],['报告 SHA-256',q.qc_sha]])}</details>`).join('')+
    wrap('处理过程',log(data.history)),null,null,'wide');
}
async function taskPlan(id){
  const t=keyOf('tasks',id),b=batch(t.bid);
  const prior=t.rid?(await api(path('/runs/'+t.rid))).plan:{};
  const fixed={title:t.title,output_id:t.output,source:b.source,cutoff:b.cutoff,population:t.population,
    dataset_id:t.inputs[t.input_key],ae_id:t.inputs[t.event_key]};
  const init=s.state.training?{
    ancova:{subject:'USUBJID',group:'TRT01P',flag:'FASFL',flag_value:'Y',base:'BASE',value:'CHG',control:'安慰剂组',unit:'mmHg'},
    qc:{subject:'USUBJID',group:'TRT01P',keys:['USUBJID']},
    ae:{subject:'USUBJID',group:'TRT01A',flag:'SAFFL',flag_value:'Y',ae_subject:'USUBJID',teae:'TRTEMFL',
        teae_value:'Y',soc:'AEBODSYS',term:'AEDECOD'}
  }[t.tool]:{};
  planDialog(t.tool,j=>saved('已加入队列，作业 #'+j.id,'jobs'),{...init,...prior,...fixed},null,
    {tid:t.id,rev:t.rev,key:crypto.randomUUID(),fixed});
}
async function quality({id,op,label}){
  const t=keyOf('tasks',id);
  const proofInfo=op==='approve'?await api(path('/tasks/'+id)):null;
  const latest=proofInfo?.numeric.find(c=>c.rid===t.rid);
  if(proofInfo&&(proofInfo.rev!==t.rev||latest&&latest.status!=='match'))return task(+id);
  const practice=s.state.training&&latest?.status==='match';
  const extra=op==='approve'?grid(
    field('本版 SAS 复算',select('compare',[['','选择本人复算记录'],...s.runs.filter(r=>r.parent===t.rid&&own(r.uid)).map(r=>[r.id,'#'+r.id+' · '+date(r.created)])],'','required')),
    rowBtns(btn('repeatProof','运行 SAS 复算','checkdata','outline')),
    field('独立程序版本及位置',input('program',practice?'模拟核对 · numeric_check.sas':'','受控位置或登记编号','maxlength="240" required')),
    field('独立质控报告编号',input('reference',practice?'HZN-204 演练核对 #'+latest.id:'','仅登记受控引用','maxlength="240" required')),
    practice?confirm('仅限演练，使用已生成的 SAS 数值核对存档作为模拟质控报告。'):
      field('选择本版独立质控报告',input('proof','','','type="file" required'),true,'浏览器只计算并提交 SHA-256，原件留在机构受控位置。'),
    field('差异与关闭依据',text('resolution','','注明关闭记录，或确认未见差异',2,500),true)
  )+(latest?numericProof(latest):'')+note('同程序复算用于检查一致性。独立复核仍需按方案另行验证，系统无法判断外部报告内容。')+
    confirm('已核对方案、输入版本、程序日志、表图和独立验证证据，无未关闭差异。'):'';
  const form=modal(label,t.output+' · 分析 #'+t.rid+' · v'+t.rev,extra+reason(op==='return'?'请指出返工项与依据':'记录核对范围及结论'),label,async fd=>{
    const change={rev:t.rev,rid:t.rid,action:op,note:fd.get('note')};
    if(op==='approve'){
      let qc_sha=practice?latest.archive_sha:null;
      if(!practice){
        const proof=fd.get('proof');
        if(!proof.size||proof.size>32*1024*1024)throw new Error('请选择非空的质控报告，文件上限为 32 MB。');
        const digest=await crypto.subtle.digest('SHA-256',await proof.arrayBuffer());
        qc_sha=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
      }
      Object.assign(change,{confirmed:true,program:fd.get('program'),reference:fd.get('reference'),resolution:fd.get('resolution'),
         compare:+fd.get('compare'),qc_sha});
    }
    await update('/tasks/'+id+'/review',change,'复核状态已更新','tasks');
  });
  if(op==='approve'){
    const run=$('[data-do=repeatProof]',form);
    run.onclick=()=>busy(run,async()=>{
      run.textContent='正在复算…';
      try{
        const proof=await api(path('/runs/'+t.rid+'/reproduce'),{});
        const choice=new Option('#'+proof.id+' · PROC COMPARE 一致',proof.id,true,true);
        form.elements.compare.add(choice,0);
        form.elements.compare.value=String(proof.id);
        toast('复算一致，已关联记录 #'+proof.id);
      }finally{run.textContent='运行 SAS 复算';}
    });
  }
}
function transferForm(){
  if(!openBatches().length)return modal('没有开放批次','请先联系统计负责人确认本轮交付。',note('每次传输均须对应一个批次。'),lead()?'新建批次':null,newBatch);
  const link=analyst()&&s.tables.length;
  const form=modal('数据交接','相同代号的新版验收后将替换本批次关联快照。',grid(
    chooseBatch(),field('数据表代号',input('alias','','ADSL、ADAE 等','required maxlength="40"')),
    field('数据传输编号',input('reference','','例如 DM-TR-01','required maxlength="120"'),true),
    link?field('来源',select('fid',[['','上传新文件'],...s.tables.map(d=>[d.id,d.name+' · #'+d.id+' · '+d.sha.slice(0,10)])]),true):'',
    field('去标识化文件',input('file','','','type="file" accept=".csv,.tsv,.xlsx,.xpt,.sas7bdat" required'),true,'16 MB 以内，导入时由 SAS 生成数据字典。'))+
    confirm('已核对项目、数据截止日和授权范围，资料已完成去标识化。'),'提交验收',async fd=>{
      const b=batch(+fd.get('bid')),alias=fd.get('alias'),reference=fd.get('reference'),fid=fd.get('fid');
      const url='/batches/'+b.id;
      if(fid)return update(url+'/link',{fid,alias,reference,rev:b.rev},'已提交数据快照','transfers');
      const file=fd.get('file');
      if(file.size>16*1024*1024)throw new Error('交接文件上限 16 MB。');
      const query=new URLSearchParams({name:file.name,alias,reference,rev:b.rev});
      await api(path(url+'/transfers?'+query),file,true);
      await saved('数据已送交统计负责人验收','transfers');
    });
  form.dataset.loading='正在核对传输…';
  if(link)form.elements.fid.onchange=e=>{
    const f=form.elements.file;
    f.disabled=f.closest('label').hidden=!!e.target.value;
  };
}
function transfer(id){
  const r=keyOf('transfers',id),b=batch(r.bid);
  const affected=s.work.tasks.filter(t=>t.bid===b.id&&[t.input_key,t.event_key].includes(r.alias)&&t.status!=='withdrawn');
  const ops=[tag(r.status)];
  if(lead()&&r.status==='pending'){
    if(!own(r.uid))ops.push(decide('验收通过',id,'transferDecision','accept',null,'primary'));
    ops.push(decide('退回传输',id,'transferDecision','reject'));
  }
  if(staff())ops.push(action('preview','预览数据',r.fid,'outline'));
  modal(r.alias+' · '+r.reference,b.code+' · 截止 '+b.cutoff,rowBtns(...ops)+
    kv([['文件',r.filename],['提交人',r.sender],['时间',date(r.created)],['快照','#'+r.fid],['文件 SHA-256',r.sha],['规范化快照 SHA-256',r.snapshot_sha],['验收回复',r.response]])+
    (staff()?note('当前关联输出 '+(affected.map(t=>t.output).join('、')||'暂无')):''));
}
function transferDecision({id,op,label}){
  const t=keyOf('transfers',id);
  change(label,t.alias+' · '+t.reference,'/transfers/'+id,{action:op,rev:t.rev},op==='accept'?
    note('请核对数据字典、批次与版本。启用后，相关在途作业不再采纳，旧结果退出交付。','warn'):'');
}

async function portfolio(){
  const data=await api('/portfolio');
  const rows=data.projects.map(p=>[p.code,p.planned,p.open,p.blocked,p.overdue,p.due||'—',p.accepted]);
  const people=data.people.map(p=>[p.name,p.primary,p.review,p.ready,p.soon,p.overdue]);
  modal('跨项目总览','授权范围内 · '+data.date,
    wrap('交付排期',simpleTable(['项目','计划','未复核通过','需协调','超期','最早计划日','签收'],rows))+
    rowBtns(...data.projects.filter(p=>p.id!==s.project.id).map(p=>action('openStudy','进入 '+p.code,p.id,'outline')))+
    wrap('人员任务负荷',people.length?simpleTable(['成员','主程待办','计划复核','已送审','七日内','已超期'],people):'<p>暂无未完成任务。</p>')+
    note('按未复核通过的输出数计，不代表工时。已送审后只计复核人的任务。七日内为今天至 '+data.through+'，超期单列。')+
    note('需协调包括数据交接、待验收、退回、待重跑、部门核对、人员交接和交付异议。可在各项目进度简报中查看明细。'),
    null,null,'wide');
}
async function brief(){
  const b=await api(path('/brief'));
  const rows=b.batches.map(r=>[r.code,r.expected??'未确认',r.planned,r.compiled,r.approved,r.issued,r.accepted,r.issues,r.withdrawn]);
  const gaps=b.batches.flatMap(r=>(r.scope_issues||[]).map(x=>r.code+' · '+x));
  const attention=b.tasks.filter(t=>b.blocked.includes(t.id)||b.overdue.includes(t.id));
  const summary=b.batches.map(r=>`${r.code}　计划 ${r.planned}，复核通过 ${r.approved}，签收 ${r.accepted}，异议 ${r.issues}。`);
  const risk=t=>[...t.risks,...(b.overdue.includes(t.id)?['超期']:[])].join(' · ');
  const report=[s.project.code+' · '+b.date+' · v'+b.revision,...summary,...gaps,...attention.map(t=>t.batch+' / '+t.output+' · '+status[t.status]+' · '+t.owner+' · '+t.due+' · '+risk(t))].join('\n');
  const form=modal('项目进度简报',s.project.code+' · '+b.date+' · v'+b.revision,
    simpleTable(['批次','应交','计划','已编程','已复核','已发出','已签收','异议','撤销'],rows)+
    (gaps.length?note('交付范围待核对。'+gaps.join('、'),'warn'):'')+
    note('按当前计划输出计数，剔除已撤销项。待提交、待复核和通过计入已编程。计划日期早于今天且未通过复核的输出标为超期。')+
    wrap('需协调事项',attention.length?simpleTable(['批次 / 编号','状态','主程','日期','风险'],attention.map(t=>[t.batch+' / '+t.output,status[t.status],t.owner,t.due,risk(t)])):'<p>暂无超期或受阻输出。</p>')+
    rowBtns(`<a class="btn primary" href="/api${path('/brief.xlsx')}" download>${icon('export',16)}导出进度表</a>`,
      btn('copyReport','复制简报','doc')),null,null,'wide');
  $('[data-do=copyReport]',form).onclick=e=>busy(e.currentTarget,async()=>{await navigator.clipboard.writeText(report);toast('简报已复制');});
}
function checklist(b,items){
  return simpleTable(['输出','依据','主程','复核','接收人','状态'],items.map(t=>[
    t.output,t.rid?'记录 #'+t.rid:'—',person(t.owner),person(t.reviewer),person(t.applicant),t.needs_rerun?'升级后需重跑':status[t.status]]));
}
const scopeIssues={missing:'缺少输出',extra:'清单外输出',mismatch:'需求或方法不符',recipient:'接收人变更',supplement:'确认后收到补充资料'};
const asRow=x=>['REQ-'+x.iid,x.output,x.tool].join('\t');
function scopeView(b,tasks){
  const report=b.scope;
  if(report?.pending)return note('本批次签发前必须确认交付范围清单，请先核对已批准的表壳。','warn');
  if(!report)return note('尚未确认独立的范围清单。请逐项对照批准的表壳，系统目前只检查已安排的输出。','warn');
  const {differences,items,basis_changed}=report;
  const expected=new Map(items.map(i=>[i.output,i]));
  const planned=new Map(tasks.filter(t=>t.status!=='withdrawn').map(t=>[t.output,t]));
  const issue=new Map(differences.map(d=>[d.output,d.issue]));
  const title=(x,uid)=>x?['REQ-'+x.iid,s.state.tools[x.tool],person(uid)].join(' · '):'—';
  const rows=[...new Set([...expected.keys(),...planned.keys()])].map(code=>{
    const e=expected.get(code),t=planned.get(code);
    return [code,title(e,e?.recipient),title(t,t?.applicant),scopeIssues[issue.get(code)]||'一致'];
  });
  return (basis_changed?note('批次依据已修订，请逐项核对并重新确认范围。','warn'):'')+
    (differences.length?note(differences.map(d=>d.output+' '+scopeIssues[d.issue]).join('、'),'warn'):'')+
    '<details class="proof"><summary>交付范围 #'+report.event+' · 应交 '+items.length+' 项 · 输出差异 '+differences.length+' 项</summary>'+
    simpleTable(['编号','确认范围','当前计划','比对'],rows)+'</details>';
}
function editScope(id){
  const b=batch(+id),tasks=s.work.tasks.filter(t=>t.bid===b.id);
  const eligible=s.work.requests.filter(r=>['accepted','new'].includes(r.status));
  if(!eligible.length)throw new Error('请先登记有效需求或完成需求澄清。');
  const prior=b.scope?.items||[],initial=prior.map(asRow).join('\n');
  const form=modal('确认交付范围',b.code+' · '+b.source+' · '+b.shell+' · '+b.cutoff,
    note('请从已批准的表壳逐项填写或粘贴三列。首次确认后，这份清单将参与签发检查。修订保留旧版与说明。')+
    grid(field('添加申请中有明确编号的建议',select('sourceRequest',eligible.map(r=>[r.id,'REQ-'+r.id+' · '+r.title]))),
         rowBtns(btn('appendScope','从申请提取','plus')))+
    field('申请编号、输出编号、流程代号',text('entries',initial,'REQ-12   T14.1.1   baseline\nREQ-12   T14.2.1   ancova',7,92000),true,
      '每行一项，用空格或制表符分隔。省略旧版中的行代表从交付范围移除。')+
    '<details class="proof"><summary>查看流程代号</summary>'+simpleTable(['代号','名称'],Object.entries(s.state.tools))+'</details>'+
    reason('注明批准的表壳版本、交付范围和变更依据'),
    '预览清单',async fd=>{
      const raw=fd.get('entries'),items=[];
      const seen=new Set();
      raw.split(/\r?\n/).forEach((line,i)=>{
        if(!line.trim())return;
        const parts=line.trim().split(/\s+/);
        const [key,code,tool]=parts,r=eligible.find(a=>'REQ-'+a.id===key.toUpperCase());
        if(parts.length!==3||!r||!Object.hasOwn(availableMethods(r.department),tool))throw new Error('第 '+(i+1)+' 行请核对申请编号、输出编号与流程。');
        const output=code.toUpperCase();
        if(seen.has(output))throw new Error('第 '+(i+1)+' 行输出编号重复。');
        seen.add(output);
        items.push({iid:r.id,request_rev:r.rev,output,tool});
      });
      if(!items.length)throw new Error('至少需要一项应交输出。');
      const removed=prior.filter(x=>!seen.has(x.output)).map(x=>x.output);
      const versions=Object.fromEntries(tasks.map(t=>[t.id,t.rev]));
      const rows=items.map(x=>{
        const r=keyOf('requests',x.iid),old=prior.find(y=>y.output===x.output);
        const change=!old?'新增':old.iid!==x.iid||old.tool!==x.tool||old.recipient!==r.uid?'变更':'沿用';
        return [x.output,'REQ-'+r.id,r.title,s.state.tools[x.tool],r.author,change];
      });
      const noteText=fd.get('note');
      modal('核对 '+items.length+' 项应交输出',b.code+' · '+b.source+' · '+b.shell+' · '+b.cutoff,
        simpleTable(['编号','申请','标题','方法','接收人','范围变动'],rows)+
        (removed.length?note('本次从范围移除 '+removed.join('、'),'warn'):'')+note(noteText)+
        btn('scopeBack','返回编辑','doc')+
        confirm('已逐项核实批准依据、申请、编号、方法、接收人和本次变更。'),
        '确认交付范围',()=>update('/batches/'+id+'/scope',{rev:b.rev,versions,items,note:noteText},'已记录交付范围，请核对批次差异。','delivery'),'wide');
      $('[data-do=scopeBack]',dialog).onclick=()=>{
        const previous=editScope(id);
        previous.elements.entries.value=raw;
        previous.elements.note.value=noteText;
      };
    },'wide');
  $('[data-do=appendScope]',form).onclick=e=>busy(e.currentTarget,async()=>{
    const r=await api(path('/requests/'+form.elements.sourceRequest.value));
    if(!form.isConnected)return;
    const rows=r.outputs.filter(x=>x.output);
    if(r.draft_warnings.length||!rows.length)throw new Error('本申请无可直接提取的明确清单或含更正。请核对原文并手工填写。');
    const target=form.elements.entries;
    target.value=[target.value.trim(),...rows.map(x=>asRow({...x,iid:r.id}))].filter(Boolean).join('\n');
    toast('已添加 '+rows.length+' 项建议。'+(rows.length<r.outputs.length?'另有未标号建议未添加。':'')+'请逐项核对。');
  });
  return form;
}
async function batchDetail(id){
  const detail=await api(path('/batches/'+id)),b=batch(+id);
  if(b.rev!==detail.rev){dialog.close();await hooks.refresh();return batchDetail(id);}
  const tasks=s.work.tasks.filter(t=>t.bid===b.id);
  const ops=[tag(b.status)];
  if(lead()){
    if(b.status==='open')ops.push(action('publish','核对并签发',id,'primary','checkdata'),
      action('editScope',b.scope&&!b.scope.pending?'修订交付范围':'确认交付范围',id,'outline','doc'),action('amend','修订依据',id,'outline'));
    else ops.push(action('recall','召回交付',id,'outline'));
  }
  modal('交付批次 · '+b.code,b.source+' · '+b.shell+' · 截止 '+b.cutoff+' · v'+b.rev,
    rowBtns(...ops)+batchRules(b)+scopeView(b,tasks)+wrap('计划输出',tasks.length?checklist(b,tasks):empty('待分派任务','从需求受理或交付计划开始。'))+
    wrap('批次变更记录',log(detail.history)),null,null,'wide');
}
function publish(id){
  const b=batch(+id),tasks=s.work.tasks.filter(t=>t.bid===b.id);
  const versions=Object.fromEntries(tasks.map(t=>[t.id,t.rev]));
  const issues=tasks.filter(t=>t.needs_rerun||!['approved','withdrawn'].includes(t.status)||t.unassigned.length&&t.status!=='withdrawn');
  const pending=s.work.transfers.filter(t=>t.bid===b.id&&t.status==='pending');
  const active=tasks.filter(t=>t.status!=='withdrawn');
  const queries=s.work.queries.filter(q=>q.bid===b.id&&q.status!=='resolved');
  const recalls=s.work.handoffs.filter(h=>h.bid===b.id&&h.status==='recalled');
  const reviewerConflict=b.separate_signer&&active.some(t=>own(t.reviewer));
  const mismatch=b.scope&&(b.scope.pending||b.scope.basis_changed||b.scope.differences.length);
  const blocked=mismatch||recalls.length||queries.length||issues.length||pending.length||!active.length||reviewerConflict||active.some(t=>own(t.owner));
  const problem=mismatch?'请核实范围，补齐计划或按批准依据修订清单。':
    recalls.length?'请先核实旧版文件已停用，待处理交接单 '+recalls.map(h=>'#'+h.id).join('、'):
    issues.length?'请先完成复核或成员交接 '+issues.map(t=>t.output).join('、'):
    queries.length?'待关闭核对单 '+queries.map(q=>'Q-'+q.id).join('、'):pending.length?'尚有待验收数据':!active.length?'尚无计划输出':
    reviewerConflict?'请由未担任本批次主程或复核人的负责人签发':'请由未担任本批次主程的负责人签发';
  modal('核对并签发',b.code+' · '+b.source+' · '+b.shell+' · '+b.cutoff,batchRules(b)+scopeView(b,tasks)+checklist(b,tasks)+
    (blocked?note(problem,'warn'):note('签发后冻结批次，按接收人单独提供交付包。项目经理只收进度回执。后续更正需召回并重跑。')+
      reason('说明放行依据、交付目的和范围')+confirm('已核对所有版本、接收范围、盲态、质控依据和数据授权。')),
    blocked?null:'冻结并签发',fd=>update('/batches/'+id+'/publish',{versions,rev:b.rev,note:fd.get('note')},'批次已冻结并送达指定收件箱','delivery'),'wide');
}
async function handoff(id){
  const h=keyOf('handoffs',id),info=await api(path('/handoffs/'+id));
  if(h.rev!==info.rev){dialog.close();await hooks.refresh();return handoff(id);}
  const ops=[tag(h.status)];
  const inUse=info.uses.filter(c=>!c.closed);
  const cmd=(op,label,cls)=>ops.push(decide(label,id,'receipt',op,label,cls));
  if(info.evidence)ops.push(btn('downloadPacket','校验并下载交付包','export','primary'));
  if(own(h.uid)){
    if(h.status==='sent')cmd('ack','确认签收');
    if(['sent','acknowledged'].includes(h.status))cmd('issue','提出异议');
    if(h.status==='acknowledged'&&info.evidence)ops.push(action('newUse','登记引用',id,'outline','doc'));
    if(h.status==='recalled'&&!inUse.length)cmd('confirm_recall','确认停用','primary');
  }else if(lead()&&h.status==='disputed')cmd('resolve','答复异议','primary');
  const departed=lead()&&h.status==='recalled'&&!s.work.people.some(p=>p.id===h.uid);
  if(departed&&!own(h.issuer))cmd('offline_recall','登记离岗处置','primary');
  const e=info.evidence,m=info.manifest;
  const verify=`<details class="fileCheck"><summary>核对本地文件</summary>
    ${field('选择交付包或包内原文件','<input id="releaseFile" type="file" accept=".zip,.docx,.rtf,.xlsx,.png,.json">',true,
      '浏览器本地计算 SHA-256，仅向服务器查询当前交接单。文件和本地摘要不会上传。')}
    <div id="releaseMatch" role="status"></div></details>`;
  const summary=e?'<div id="packetState" role="status"></div>'+
    kv([['分析依据',m.source],['截止日期',m.cutoff],['表壳版本',m.shell],['分析记录','#'+h.rid],['交付包 SHA-256',h.sha]])+
    verify+
    rowBtns(btn('copyEvidence','复制指标与出处','doc','outline'))+
    simpleTable(['SAS 指标','签发值'],e.metrics.map(v=>[v.label,v.value]))+
    e.tables.map(t=>wrap(t.title,simpleTable(t.headers,t.rows))).join('')+e.notes.map(n=>`<p class="workText">${esc(n)}</p>`).join(''):
    note(h.status==='disputed'?'正在处理异议，请暂停使用已下载的文件。':['recalled','retired'].includes(h.status)?
      '已召回，请停止引用和分发本版文件，核实本地副本处置后反馈。':'项目管理接收状态回执，不附统计结果。','warn');
  const uses=info.uses.map(c=>kv([['引用 #'+c.id,c.reference],['位置',c.section],['登记时间',date(c.created)],
    ...(c.closed?[['停用时间',date(c.closed)],['处置记录',c.disposition]]:[['状态','尚未登记停用']])])+
    (own(h.uid)&&!c.closed?rowBtns(action('retireUse','登记停用 #'+c.id,id,'outline','',`data-cid="${c.id}"`)):'' )).join('');
  const form=modal(h.output+' · '+h.title,h.batch+' · '+h.recipient+' · 交接单 #'+id,rowBtns(...ops)+
    (inUse.length&&h.status==='recalled'?note('还有 '+inUse.length+' 处引用待处理。请逐项登记停用，再确认本版处置。','warn'):'')+
    (uses?wrap('下游引用',uses):'')+summary+
    (departed?note('接收人已停用或失去项目权限。请由原签发人以外的负责人核对机构线下处置凭据并登记。','warn'):'')+
    wrap('交接记录',log(info.history)),null,null,'wide');
  if(e)$('[data-do=downloadPacket]',form).onclick=ev=>busy(ev.currentTarget,async()=>{
    const result=$('#packetState',form);
    result.textContent='正在校验交付包及签发状态…';
    try{
      const packet=await verifiedPacket(path('/handoffs/'+id),api);
      if(!form.isConnected)return;
      const link=document.createElement('a');
      link.href=URL.createObjectURL(packet);
      link.download=`StatDesk_${h.batch}_${h.output}_${h.id}.zip`;
      link.click();
      setTimeout(()=>URL.revokeObjectURL(link.href),30000);
      result.innerHTML=note('交付包与当前签发记录一致。已请求浏览器保存，请核对下载状态。');
    }catch(error){
      result.innerHTML=note('本次未保存交付包。'+error.message,'warn');
    }
  });
  if(e)$('#releaseFile',form).onchange=ev=>{
    const picker=ev.currentTarget,file=picker.files[0],result=$('#releaseMatch',form);
    result.textContent='';
    if(!file)return;
    busy(picker,async()=>{
      const url=path('/handoffs/'+id);
      result.textContent='正在核对文件及签发状态…';
      try{
        const match=await matchRelease(file,()=>api(url));
        result.innerHTML=match?note('与当前签发的 '+match+' 内容一致。请另行核对引用位置和用途。'):
          note('与本交接单的签发文件均不一致。请暂停引用，核对版本或提出异议。','warn');
      }catch(error){
        result.innerHTML=note('未完成核对。'+error.message,'warn');
      }
    });
  };
  if(e)$('[data-do=copyEvidence]',form).onclick=ev=>busy(ev.currentTarget,async()=>{
    const fresh=await api(path('/handoffs/'+id));
    if(!fresh.evidence)throw new Error('当前版本已暂停使用。');
    await navigator.clipboard.writeText([m.project+' / '+m.batch+' / '+h.output+' / #'+h.rid+' / '+m.source+' / '+m.cutoff,
      ...e.metrics.map(v=>v.label+'　'+v.value),'SHA-256 '+m.digest].join('\n'));
    toast('已复制签发指标与版本出处');
  });
}
function newUse({id}){
  const h=keyOf('handoffs',id);
  modal('登记引用',h.output+' · '+h.batch+' · 交接单 #'+id,
    grid(field('受控文件及版本',input('reference','','如 CSR v0.4','maxlength="160" required')),
         field('章节或引用位置',input('section','','如 11.2 主要终点','maxlength="160" required')))+
    note('每处引用单独登记，便于版本变更时核对。请勿输入正文、个例或受试者资料。'),
    '保存引用',fd=>update('/handoffs/'+id+'/uses',{rev:h.rev,...data(fd)},'已登记下游引用','delivery'));
}
function retireUse({id,cid}){
  const h=keyOf('handoffs',id);
  change('登记停用',h.output+' · '+h.batch+' · 引用 #'+cid,'/handoffs/'+id+'/uses/'+cid+'/retire',{rev:h.rev},
    confirm('已核对该处引用已移除或停止使用，并记录处置依据。'),'delivery');
}
function receipt({op,id,label}){
  const h=keyOf('handoffs',id);
  change(label,h.output+' · '+h.batch,'/handoffs/'+id,{action:op,rev:h.rev},
    op==='offline_recall'?field('机构线下处置凭据编号',input('reference','','受控登记号','maxlength="160" required'))+
    confirm('已核对离岗交接、全部下游引用及旧版副本处置依据。所有未结引用将按此次凭据登记停用，记录归在本人名下。'):
    op==='issue'?note('提交后暂停下载。请注明差异位置，不要填写受试者身份信息。','warn'):'');
}

const contacts={data:'dm',writing:'mw',safety:'pv',schedule:'pm'};
function newQuery(id){
  const t=keyOf('tasks',id);
  const choices=s.work.people.filter(p=>Object.values(contacts).includes(p.role));
  if(!choices.length)throw new Error('请联系管理员先授权本项目协作人员。');
  modal('发起部门核对',t.output+' · '+t.title,
    grid(field('部门与指定联系人',select('target',[['','请选择'],...choices.map(p=>[p.id,dept(p.role)+' · '+p.name])],'','required')),
    field('期望回复',input('due',t.due,'','type="date" required')))+reason('请使用受控文件编号、变量和位置说明问题，不输入受试者明细。')+
    note('发起后将暂停关联输出复核通过和批次签发，直至统计负责人关闭核对。','warn'),'发送核对单',fd=>{
      const role=choices.find(p=>p.id===+fd.get('target')).role;
      const topic=Object.keys(contacts).find(k=>contacts[k]===role);
      return update('/queries',{...data(fd),topic,tid:t.id,rev:t.rev},'核对单已送入指定成员待办','queries');
    });
}
async function query(id){
  const q=keyOf('queries',id),info=await api(path('/queries/'+id)),ops=[];
  const cmd=(op,label,cls)=>ops.push(decide(label,id,'answerQuery',op,label,cls));
  if(q.status==='open'&&own(q.target))cmd('answer','回复核对','primary');
  if(lead()&&q.status==='answered'){cmd('resolve','评估并关闭','primary');cmd('further','要求补充');}
  if(lead()&&q.status!=='resolved')cmd('handover','移交核对');
  if(staff())ops.push(action('task','关联任务',q.tid,'text'));
  modal('Q-'+q.id+' · '+q.output,topics[q.topic]+' · '+q.assignee+' · 期望回复 '+q.due,
    rowBtns(...ops)+wrap('往来与影响评估',log(info.history)));
}
function answerQuery({id,label,op}){
  const q=keyOf('queries',id);
  const detail=op==='resolve'?field('对交付输出的影响',select('impact',[['','请选择'],['rerun','需重跑并重新复核'],['none','核对一致，无需重跑']],'','required')):
    op==='handover'?field('指定同部门联系人',select('target',people([contacts[q.topic]]).filter(([v])=>v!==q.target),'','required')):'';
  change(label,'Q-'+q.id+' · '+q.output,'/queries/'+id,{action:op,rev:q.rev},detail);
}
function guide(){
  modal('使用帮助','按照岗位与项目权限显示功能。',
    `<div class="helpBlock"><h4>发起需求</h4><p>用研衡助手预检工作说明，按用途、资料编号和日期发起申请。已有部门台账时，在「需求受理 → 批量登记」下载本部门模板。确认登记后导出回执，核对外部单号与申请编号。</p>
    <h4>统计负责人</h4><p>建立批次，登记 SAP、表壳版本和截止日期。核对申请原文与补充回复，按批准的表壳确认交付范围。在「需求受理」安排输出，指定主程和独立复核人。签发前逐项处理范围差异。</p>
    <h4>数据管理</h4><p>在数据交接中提交去标识化文件和传输编号。负责人验收后启用，替换数据会令相关输出退出交付。</p>
    <h4>统计编程与复核</h4><p>主程配置 SAS，核对结果后送审。复核员从任务打开「独立数值核对」，使用本版模板提交独立程序的原始数值。演练版可勾选模拟基准。回到「独立复核」执行 SAS 复算并登记质控证据。</p>
    <h4>交付与接收</h4><p>负责人核对清单后冻结批次。医学写作和安全性人员仅接收指定内容，引用前核对版本和用途，若有疑问可在交付中心提出异议。个例安全报告继续使用机构专用系统。</p>
    <h4>项目管理</h4><p>向研衡助手提问“各项目哪些表到期未交付？”，核对筛选口径和版本。点击交付计划中的任务调整排期，导出进度简报。</p>
    <h4>跟进变更</h4><p>在「项目动态」查看改期、交接和召回。标为已读只更新自己的阅读位置。补充回复、复核或签收请到对应记录办理。</p></div>`+
    note('只在机构已批准的环境与授权范围内使用。演练项目只用虚构数据，退出程序后全部清除。','warn'));
}
export function workActions(callbacks){
  hooks=callbacks;
  return {
    portfolio,openStudy:({id})=>{dialog.close();return hooks.switchProject(+id);},
    preflight:()=>preflight(),queryProgress:()=>preflight(true),guide,brief,register,receipts:()=>registerFile('receipts'),registerTemplate:()=>registerFile('register'),
    exampleRegister:()=>registerFile('register',true),
    newRequest:()=>newRequest(),request:({id})=>request(+id),requestChange,delegate:({id})=>delegate(id),
    newTask:({id})=>newTask(id),bulkPlan:({id})=>bulkPlan(id),task:({id})=>task(+id),schedule:({id})=>schedule(id),taskChange,quality,taskPlan:({id})=>taskPlan(id),
    transferForm,transfer:({id})=>transfer(id),transferDecision,
    query:({id})=>query(id),newQuery:({id})=>newQuery(id),answerQuery,
    jobCancel:({id})=>change('取消作业','作业 #'+id,'/jobs/'+id+'/cancel',{},note('已启动的 SAS 批处理会在后台收尾，结果不再入库。')),
    newBatch,batch:({id})=>batchDetail(id),editScope:({id})=>editScope(id),publish:({id})=>publish(id),
    amend:({id})=>change('修订批次依据',batch(+id).code,'/batches/'+id,{rev:batch(+id).rev},
        batchFields(batch(+id))+note('本批次已生成的输出退出交付，需重新运行和复核。更改截止日还须重新交接并验收数据。','warn')),
    recall:({id})=>change('召回交付',batch(+id).code,'/batches/'+id+'/recall',{rev:batch(+id).rev},
        note('所有接收人将收到停用通知。已下载副本无法远程删除，须逐项跟踪接收人确认。全部关联输出需重跑。','warn')),
    handoff:({id})=>handoff(+id),receipt,newUse,retireUse,
    checkNumbers:({id})=>checkNumbers(keyOf('tasks',id),hooks.refresh),
    inboxItem:async({index})=>{
      const x=s.inbox[index];
      if(x.pid!==s.project.id)await hooks.switchProject(x.pid);
      if(x.entity==='task'&&!staff())return schedule(x.target);
      return ({request,task,query,batch:batchDetail,transfer,handoff})[x.entity](x.target);
    },
  };
}
