import {esc,icon,toolInfo,tileIcon} from './visuals.js';
import {s,$,$$,api,field,btn,input,note,options,select,modal,dialog,path,activeData,tableName,empty,analyst} from './ui.js';

const sizeFields = [
  ['delta','预期均值差绝对值',5,'min="0.0000001"'],
  ['sd','共同标准差',10,'min="0.0000001"'],
  ['alpha','双侧显著性水平 α',.05,'min=".0001" max=".2"'],
  ['power','目标把握度',.8,'min=".50001" max=".99999"'],
  ['dropout','预计脱落率',.1,'min="0" max=".99"']
];
const help = {
  mmrm:'两组连续终点长表，要求每人每访视至多一行。限定参数，按方案填写基线后访视和目标访视。使用 REML、非结构化协方差（UN）及 Kenward–Roger 自由度。',
  qc: '检查范围为所选记录。长表请同时勾选受试者、参数和访视作为联合键。',
  baseline: '连续变量按非缺失值统计。分类变量以各组全体为分母。',
  survival: '每名受试者保留一条时间记录。请根据数据字典指定事件与右删失编码。',
  ancova: '连续终点，两个独立组，调整一个连续基线协变量。请核对访视与共同斜率假设。',
  binary: '比较两独立组的风险差，同时计算双侧 Fisher 精确检验。',
  ae: '选择每人一行的受试者表作为分母，再通过受试者编号关联事件表。',
  welch: '比较两个独立组的均值。采用双侧 Welch t 检验和 95% 置信区间。',
  size: '1:1 分配，等方差两独立组，双侧 t 检验。默认值为演示参数，请按设计依据修改。',
  sap: '根据已确认的方案填写。空白章节将标记为待确认，提交复核前须补齐。'
};

export const toolsGrid = (keys)=>keys.map(k=>`<button class="tool" type="button" data-do="tool" data-tool="${k}">
  ${tileIcon(k)}<span><strong>${esc(s.state.tools[k])}</strong><small>${esc(toolInfo[k][1])}</small></span>${icon('next',16)}</button>`).join('');

export function toolsMenu(){
  modal('统计工具','选择任务并核对参数，确认后由本机 SAS 执行。', `<div class="toolgrid dialogTools">${toolsGrid(Object.keys(toolInfo))}</div>`,null,null,'wide');
}
function checks(name, columns, selected) {
  return `<div class="checks">${columns.map(c=>`<label><input type="checkbox" name="${name}" value="${esc(c)}" ${selected.includes(c)?'checked':''}>${esc(c)}</label>`).join('')}</div>`;
}
function identifiers(p,k){
  const demo=s.project.demo;
  const source=p.source??(demo?'HZN-204 演示方案 v1.0':'');
  return field('记录名称',input('title',p.title||'',s.state.tools[k],'maxlength="100"'))+
    field('输出编号',input('output_id',p.output_id||s.state.outputs[k],'','required maxlength="40"'))+
    field('依据文件及版本',input('source',source,'例如，研究方案 v1.1，第 8 节',k==='sap'?'required maxlength="160"':'maxlength="160"'),true);
}

function guess(options, ...choices) {
  for(const name of choices) {
    const val=options.find(o=>o.toUpperCase()===name?.toUpperCase());
    if(val) return val;
  }
  return '';
}
function column(table, name){
  return table?.info.fields.find(f=>f.name===name);
}
function levelInput(table, name, key, value, suggest=[], placeholder='请填写原始编码'){
  const vals=column(table,key)?.levels||[];
  if(vals.length){
    const chosen=value ?? guess(vals,...suggest);
    return select(name,[['','请选择'],...vals],chosen,'required');
  }
  return input(name,value??'',placeholder,'required maxlength="150"');
}

function controls(k,t,p,aeTable) {
  const C=t.info.fields.map(f=>f.name);
  const optional=(choices)=>[['','不指定'],...choices];
  const required=(choices)=>[['','请选择'],...choices];
  const subject=p.subject??guess(C,'USUBJID','SUBJID','ID','受试者编号','编号');
  const group=p.group??guess(C,k==='ae'?'TRT01A':'TRT01P','TRT','ARM','GROUP','组别','分组');
  const flag=p.flag??(k==='qc'?'':guess(C,...(k==='ae'?['SAFFL']:['FASFL','ITTFL'])));
  const important=k!=='qc';
  let html=`<div class="formGrid">
      ${field('受试者编号',select('subject',important?required(C):optional(C),subject,important?'required':''))}
      ${field('分组变量',select('group',important?required(C):optional(C),group,important?'required':''))}
      ${field('分析集标记',select('flag',k==='ae'?required(C):[['','全部记录'],...C],flag,k==='ae'?'required':''))}
      <div id="flagVal">${field('纳入值',flag?levelInput(t,'flag_value',flag,p.flag_value,['Y','1']):'<input disabled placeholder="未限定分析集">')}</div>
      </div>
      <div class="filterPanel"><div class="inline split"><strong>筛选条件</strong>${btn('addFilter','添加条件','plus','text')}</div>
      <div id="conditions"></div><small>按原始取值精确匹配，多个条件需同时满足。${k==='mmrm'?'请限定为一个参数，保留全部计划访视。':!['qc','ae'].includes(k)?'长表请限定参数和访视，使每人仅有一条记录。':''}</small></div>`;
  if(k==='qc'){
    html+=`<h4>唯一键 <small>可多选</small></h4>${checks('keys',C,p.keys??[subject,...['PARAMCD','AVISIT','AESEQ'].filter(c=>C.includes(c))])}`;
  } else if(k==='baseline'){
    html+=`<h4>连续变量</h4>${checks('continuous',C,p.continuous??['AGE','BMI','BASE','年龄'])}
      <h4>分类变量</h4>${checks('categorical',C,p.categorical??['SEX','RACE','性别'])}`;
  } else if(k==='ae'){
    html+=`<h4>关联事件数据</h4><div class="formGrid">
     ${field('不良事件表',select('ae_id',required(s.tables.filter(x=>x.id!==t.id).map(x=>[x.id,tableName(x)])),aeTable?.id,'required'),true)}
     <div class="formGrid full" id="eventFields"></div></div>`;
  } else {
    const value=p.value??guess(C,...(k==='survival'?['AVAL','TIME','生存时间']:k==='binary'?['RESP','RESPONSE','应答']:['CHG','AVAL','VALUE','变化值']));
    const censor=p.censor??guess(C,'CNSR','STATUS','EVENT');
    const code=k==='survival'?censor:value;
    const eventFirst=k==='binary'||code?.toUpperCase()!=='CNSR';
    html+=`<h4>终点与比较</h4><div class="formGrid">
      ${field(k==='survival'?'时间变量':'结局变量',select('value',required(C),value,'required'))}
      <div id="controlVal">${field('对照组',levelInput(t,'control',group,p.control,['安慰剂组','安慰剂','对照组','Placebo','Control']))}</div>
      ${['ancova','mmrm'].includes(k)?field('基线协变量',select('base',required(C),p.base??guess(C,'BASE','BASELINE','基线'),'required')):''}
      ${['ancova','welch','mmrm'].includes(k)?field('终点单位',input('unit',p.unit??(s.project.demo&&value==='CHG'?'mmHg':''),'按数据字典填写','maxlength="20"')):''}
      ${k==='mmrm'?field('访视变量',select('visit',required(C),p.visit??guess(C,'AVISIT','VISIT','AVISITN','访视'),'required'))+
        field('协方差结构',select('covariance',[['UN','UN · 非结构化']],'UN'))+
        field('基线后访视（每行一个，按时间顺序填写）',`<textarea name="visits" rows="4" required placeholder="填写 2 至 8 个访视原始值">${esc((p.visits??(s.project.demo?['第 4 周','第 8 周','第 12 周']:[])).join('\n'))}</textarea>`,true)+
        field('目标访视',input('target_visit',p.target_visit??(s.project.demo?'第 12 周':''),'与上述某行完全一致','required maxlength="100"'),true):''}
      ${k==='survival'?field('时间单位',input('unit',p.unit??(s.project.demo?'天':''),'天 / 周 / 月','maxlength="12" required'))+
        field('事件 / 删失标记',select('censor',required(C),censor,'required'),true)+
        field('在险人数报告时点',input('risk_times',p.risk_times?.join(', ')??(s.project.demo?'0, 14, 28, 42, 56, 70, 84':''),'留空使用自动刻度'),true,'从 0 开始，用逗号分隔 2 至 8 个递增时点，末次时点应覆盖最长随访。'):''}
      ${['binary','survival'].includes(k)?`<div class="formGrid full" id="eventCodes">
        ${field('事件值',levelInput(t,'event',code,p.event,eventFirst?['Y','1']:['0']))}
        ${field(k==='binary'?'非事件值':'右删失值',levelInput(t,'other',code,p.other,eventFirst?['N','0']:['1']))}
      </div>`:''}</div>
      <div class="hintLine">${icon('help',15)} ${k==='mmrm'?'组间差为另一组减去对照组。按可用观测拟合，不做单值插补。':(k==='survival'?'双侧 log-rank 检验。':'以另一组减去对照组。')+'仅分析完整病例，不插补。'}</div>`;
  }
  return html;
}

function attachControls(form,k,t,p,aeTable){
  const el=n=>form.elements.namedItem(n);
  el('flag').onchange=e=>{
    $('#flagVal').innerHTML=field('纳入值',e.target.value?levelInput(t,'flag_value',e.target.value,null,['Y','1']):'<input disabled placeholder="未限定分析集">');
  };
  if($('#controlVal')) el('group').onchange=e=>{
    $('#controlVal').innerHTML=field('对照组',levelInput(t,'control',e.target.value,null,['安慰剂组','对照组','Placebo','Control']));
  };
  if($('#eventCodes')){
    el(k==='survival'?'censor':'value').onchange=e=>{
      const value=e.target.value;
      $('#eventCodes').innerHTML=field('事件值',levelInput(t,'event',value,''))+field(k==='binary'?'非事件值':'右删失值',levelInput(t,'other',value,''));
    };
  }
  if(k==='ae'){
    const updateEventFields=(a,vals)=>{
      if(!a){ $('#eventFields').innerHTML='';return; }
      const names=a.info.fields.map(c=>c.name);
      const columnSelect=(key,value)=>select(key,[['','请选择'],...names],vals[key]??guess(names,value),'required');
      const teae=vals.teae??guess(names,'TRTEMFL');
      $('#eventFields').innerHTML=field('事件表受试者编号',columnSelect('ae_subject','USUBJID'))+
        field('系统器官分类 SOC',columnSelect('soc','AEBODSYS'))+field('首选术语 PT',columnSelect('term','AEDECOD'))+
        field('治疗期间事件标记',columnSelect('teae','TRTEMFL'))+
        `<div id="teaeVal">${field('治疗期间标记值',levelInput(a,'teae_value',teae,vals.teae_value,['Y','1']))}</div>`;
      el('teae').onchange=e=>$('#teaeVal').innerHTML=field('治疗期间标记值',levelInput(a,'teae_value',e.target.value,null,['Y','1']));
    };
    updateEventFields(aeTable,p);
    el('ae_id').onchange=e=>updateEventFields(activeData(e.target.value),{});
  }
  const addRow=(key='',val='')=>{
    const parent=$('#conditions');
    if(parent.children.length>=4)return;
    const entry=document.createElement('div');
    entry.className='condition';
    entry.innerHTML=select('where_col',[['','选择变量'],...t.info.fields.map(f=>f.name)],key,'required')+
      '<span>＝</span><div>'+levelInput(t,'where_val',key,val)+'</div><button class="square" type="button" title="移除条件">'+icon('cross')+'</button>';
    $('button',entry).onclick=()=>entry.remove();
    $('select',entry).onchange=e=>$('div',entry).innerHTML=levelInput(t,'where_val',e.target.value,'');
    parent.appendChild(entry);
  };
  $('[data-do="addFilter"]',form).onclick=()=>addRow();
  Object.entries(p.where??(k==='mmrm'&&s.project.demo&&t.name==='ADVS.csv'?{PARAMCD:'SBP'}:{})).forEach(([key,v])=>addRow(key,v));
}

export function planDialog(k,complete,p={},parent=null,task=null){
  if(!analyst()) throw new Error('复核员仅可查看和复核记录。');
  if(!toolInfo[k])throw new Error('未知工具。');
  const needData=!['size','sap'].includes(k);
  if(needData&&(!s.tables.length||(k==='ae'&&s.tables.length<2))){
    modal('先准备分析数据',s.state.tools[k],empty('缺少输入数据',k==='ae'?'需要受试者表和事件表各一份。':'请先导入一张已去标识化的分析表。',btn('importTable','导入数据','import','primary')));
    return;
  }
  const current=activeData(p.dataset_id??s.active) || s.tables[0];
  const t=k==='mmrm'&&s.project.demo&&!parent ? s.tables.find(x=>x.name==='ADVS.csv')||current :
    k==='ae'&&!p.dataset_id ? s.tables.find(x=>/^ADSL\b/i.test(x.name))||current : current;
  const aeTable=k==='ae'?(activeData(p.ae_id)||s.tables.find(x=>x.id!==t.id&&/^ADAE\b/i.test(x.name))):null;
  let body=note(help[k])+`<div class="formGrid topgap">${identifiers(p,k)}`;
  if(k==='size'){
    for(const [key,label,defaultValue,attrs] of sizeFields)body+=field(label,input(key,p[key]??defaultValue,'',`type="number" step="any" required ${attrs}`));
    body+='</div>';
  } else if(k==='sap'){
    body+=Object.entries(s.state.sections).map(([key,label],i)=>field(`${i+1}. ${label}`,
      `<textarea rows="2" name="sap_${key}" maxlength="2500" placeholder="待确认">${esc(p.sap?.[key]||'')}</textarea>`,true)).join('')+'</div>';
  } else {
    body+=field('分析人群说明',input('population',p.population??'','如全分析集 FAS','maxlength="60"'))+
      field('数据截止日期',input('cutoff',p.cutoff??'','','type="date"'))+
      field(k==='ae'?'受试者表':'分析数据集',select('dataset_id',s.tables.map(x=>[x.id,tableName(x)]),t.id,'required'),true)+'</div>';
    body+=`<div id="controls">${controls(k,t,p,aeTable)}</div>`;
  }
  body+=note(s.project.demo?'演示项目仅供演练。每次运行都将保存新的 SAS 记录。':'确认后由本机 SAS 执行。提交复核需核对输出编号和方案版本，涉及数据时还需填写人群说明与截止日期。');
  const caption=task?`任务 #${task.tid} · 已锁定批次依据与输入版本`:parent?`基于记录 #${parent} 创建新版`:'SAS 9.4 · 核对分析参数与输出信息';
  const form=modal(s.state.tools[k],caption,body,task?'提交 SAS 队列':k==='sap'?'用 SAS 生成草稿':'确认并运行 SAS',async fd=>{
    const data={tool:k};
    for(const [key,val] of fd.entries()){
      if(['continuous','categorical','keys'].includes(key))data[key]=fd.getAll(key);
      else if(key==='visits')data.visits=val.split(/\r?\n/).map(v=>v.trim()).filter(Boolean);
      else if(key==='risk_times')data.risk_times=val.trim()?val.trim().split(/[，,\s]+/):[];
      else if(key.startsWith('sap_'))(data.sap??={})[key.substring(4)]=val;
      else if(!key.startsWith('where_'))data[key]=val;
    }
    const where=fd.getAll('where_col');
    if(where.length!==new Set(where).size)throw new Error('筛选列重复，请每列只设一个条件。');
    if(where.length)data.where=Object.fromEntries(where.map((col,i)=>[col,fd.getAll('where_val')[i]]));
    const context=s.project.id;
    const result=task?await api(path('/jobs'),{tid:task.tid,rev:task.rev,key:task.key,plan:{...data,...task.fixed}}):
      await api(path('/runs'+(parent?'?parent='+parent:'')),data);
    if(s.project.id!==context)return;
    dialog.close();
    await complete(result);
  },'planDialog');
  form.dataset.loading=task?'正在提交队列…':'SAS 正在运行…';
  if(task)for(const name of Object.keys(task.fixed)){
    if(form.elements[name])form.elements[name].disabled=true;
  }
  if(needData){
    attachControls(form,k,t,p,aeTable);
    form.elements.dataset_id.onchange=e=>{
      const chosen=activeData(e.target.value);
      const ae=s.tables.find(x=>x.id!==chosen.id&&/^ADAE\b/i.test(x.name));
      $('#controls').innerHTML=controls(k,chosen,{},ae);
      attachControls(form,k,chosen,{},ae);
    };
  }
}
