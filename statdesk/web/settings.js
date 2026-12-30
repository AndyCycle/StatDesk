import {s,$,api,modal,dialog,busy,showError,toast,btn,empty,field,input,select,note,path,options,analyst} from './ui.js';
import {icon,esc,roleName} from './visuals.js';
import {heading,logo} from './views.js';

const loginFields=setup=>`<div class="formGrid">${field('账户名',input('name','','2 至 40 个字符','autocomplete="username" minlength="2" maxlength="40" required'),true)}
${field('口令',`<input type="password" name="password" placeholder="至少 10 个字符" autocomplete="${setup?'new-password':'current-password'}" minlength="10" maxlength="128" required>`,true)}
${setup?field('再次输入口令','<input type="password" name="repeat" autocomplete="new-password" minlength="10" maxlength="128" required>',true):''}</div>`;
function credentials(fd){
  if(fd.has('repeat')&&fd.get('password')!==fd.get('repeat'))throw new Error('两次口令不一致。');
  return {name:fd.get('name').trim(),password:fd.get('password')};
}
export function loginPage(){
  $('#root').innerHTML=`<div class="loginWrap"><form id="login" class="card login">${logo}
  <h1>登录工作区</h1><p>请使用${s.state.team?'机构团队':'本机工作区'}账户访问项目。</p>${loginFields(false)}
  <div class="formError" hidden></div><button class="btn primary" type="submit">登录</button>
  <small>${icon('lock',14)} 会话有效期为 8 小时</small></form></div>`;
  $('#login').onsubmit=async e=>{
    e.preventDefault();
    const form=e.currentTarget, b=$('button',form);
    b.disabled=true;
    try{await api('/login',credentials(new FormData(form)));location.reload();}
    catch(err){showError(err.message,form);}
    finally{b.disabled=false;}
  };
}
export function setup(after){
  modal('创建本机管理员','首次启用后，访问此工作区须登录。',loginFields(true)+note('账户只保存在本机。请妥善保管管理员口令，当前版本没有在线找回功能。'),'创建并登录',async fd=>{
    await api('/setup', credentials(fd));
    dialog.close();await after();
  });
}
export function account(){
  const u=s.state.user;
  modal('工作区账户',u.name+' · '+roleName[u.role],
    `<div class="rows">${s.state.training?btn('persona','切换角色','users'):
        btn('password','修改口令','lock')+btn('logout','退出登录','logout')}
      ${s.state.training||u.role==='admin'&&!s.state.team?btn('stop','退出程序','cross','outline'):''}</div>`);
}
export function persona(){
  modal('切换演练角色','独立演练库 · 关闭程序后数据清空。请勿录入真实数据。',`<div class="personaGrid">
    ${Object.entries(s.state.training).map(([id,name])=>btn('switchPersona',name,id==='pm'?'project':'user',
        id===s.state.user.role?'primary':'outline',`data-role="${id}"`)).join('')}</div>`);
}
export function passwordForm(uid){
  const secret=(name,autocomplete='new-password')=>input(name,'','至少 10 个字符',
    `type="password" minlength="10" maxlength="128" autocomplete="${autocomplete}" required`);
  const form=modal(uid?'重置临时口令':'修改个人口令',uid?'账户 #'+uid:s.state.user.name,
    `<div class="formGrid">${uid?'':field('当前口令',secret('current','current-password'),true)}
    ${field('新口令',secret('password'),true)}${field('再次输入',secret('repeat'),true)}</div>`+
    note(uid?'撤销旧会话并要求成员重新设置个人口令。':'成功后其他会话将退出。'),'保存',async fd=>{
      if(fd.get('password')!==fd.get('repeat'))throw new Error('两次口令不一致。');
      const password=fd.get('password');
      if(uid){
        await api('/accounts/'+uid+'/reset',{password});dialog.close();toast('已重置口令并撤销会话');
      }else{
        await api('/password',{password,current:fd.get('current')});location.reload();
      }
    });
  return form;
}
export function emptyWorkspace(){
  const change=s.state.change_password;
  $('#root').innerHTML=`<div class="loginWrap"><div class="card login">${logo}<h1>${change?'设置个人口令':'尚无可访问项目'}</h1>
    <p>${change?'修改临时口令后可进入项目。':analyst()?'创建项目，邀请成员并登记交付批次。':'请联系管理员授予项目访问权限。'}</p>
    ${change?btn('password','修改口令','lock','primary'):analyst()?btn('newProject','新建项目','plus','primary'):btn('reload','刷新项目','refresh','primary')}
    ${btn('logout','退出登录','logout','text')}</div></div>`;
  if(change)passwordForm();
}
export function projectDialog(after){
  modal('新建项目','项目中的数据、资料、分析和复核记录单独保存。',
    `<div class="formGrid">${field('项目编号',input('code','','例如，HZN-205','minlength="2" maxlength="40" pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{1,39}" required'),true,'仅使用字母、数字、句点、连字符和下划线。')}
    ${field('项目名称',input('title','','研究简称或项目名称','maxlength="120" required'),true)}</div>`+
    note('新项目默认仅管理员和创建者可见。管理员可在成员管理中添加项目成员。'),'创建项目',async fd=>{
      const data=await api('/projects',Object.fromEntries(fd));
      dialog.close();await after(data.id);
    });
}

export async function members(){
  const list=await api('/accounts');
  return `<div class="page">${heading('成员管理','账户属于当前工作区。项目授权只影响当前选中的项目。',btn('newUser','添加成员','plus','primary'))}
    ${s.project.demo?note('演示项目仅向本机统计团队和管理员开放。请选择其他项目设置成员访问权限。'):note('项目 '+s.project.code+' 的统计成员可以查看项目资料和分析记录。受控任务由指定主程运行、指定复核员独立复核。协作部门按岗位和交接对象访问。')}
    <div class="card scroll"><table><thead><tr><th>账户</th><th>角色</th><th>状态</th><th>项目权限</th><th>账户操作</th></tr></thead><tbody>
    ${list.map(u=>`<tr><td>${esc(u.name)}</td><td>${roleName[u.role]}</td><td>${u.enabled?'启用':'停用'}</td>
      <td>${u.role==='admin'?'已有权限':s.project.demo?(['lead','analyst','reviewer'].includes(u.role)?'已有权限':'不开放'):btn('grant',s.members.includes(u.id)?'移除权限':'授予权限','','outline',`data-id="${u.id}"`)}</td>
      <td>${u.role==='admin'?'—':btn('enabled',u.enabled?'停用账户':'启用账户','','text',`data-id="${u.id}" data-enable="${!u.enabled}"`)+btn('resetPassword','重置口令','','text',`data-id="${u.id}"`)}</td></tr>`).join('')}
     </tbody></table></div></div>`;
}
export function addUser(done){
  modal('添加工作区成员','成员创建后，请在目标项目中授予访问权限。',loginFields(true)+
    field('岗位角色',select('role',['analyst','lead','reviewer','dm','mw','pm','pv'].map(r=>[r,roleName[r]])),true)+
    (s.state.team?note('成员首次登录需更换临时口令。'):''),
    '添加成员',async fd=>{await api('/accounts',{...credentials(fd),role:fd.get('role')});dialog.close();await done();});
}
export function settings(saved){
  const u=s.state.user;
  const providers=[['offline','离线工具 · 关键词检索与 SAS 分析']];
  if(s.state.managed)providers.push(['managed','服务器本地 · '+s.state.managed]);
  if(s.state.bundled)providers.push(['bundled','随附 Qwen2.5 · 0.5B · 本机 CPU']);
  if(!s.state.team&&!s.state.training)providers.push(['ollama','Ollama · 本机'],['openai','OpenAI 兼容 · LM Studio / llama.cpp / vLLM']);
  if(!s.state.training&&s.state.lan&&u.role!=='demo')providers.push(['intranet','机构内网 · 管理员配置']);
  const cloud=s.project.demo&&['admin','demo'].includes(u.role);
  const form=modal('模型设置','模型提议分析任务，统计计算由本机 SAS 完成。',`<div class="formGrid">${field('助手模式',select('provider',providers,s.engine.provider),true)}
    <div id="connection" class="full"></div></div>
    <div class="helpBlock"><h4>数据范围</h4><p>模型会收到当前问题和最近的对话。开启「引用资料」后，检索命中时将附上列名和相关原文。系统不会自动附加数据行。请勿在问题中输入受试者身份信息。</p>
    <p>自建服务的存储、转发与日志由部署方控制。请先核实服务为本地推理。</p></div>
    ${cloud?`<div class="cloudBox"><div><strong>DeepSeek 模拟联调</strong><small>仅限内置测试题 · 需联网</small></div>${btn('cloud','打开测试','launch','outline')}</div>`:''}`,
    '应用设置',async fd=>{
      let next=getEngine();
      if(!['offline','managed'].includes(next.provider)&&!next.model)throw new Error('请选择模型或手动填写模型 ID。');
      s.engine=next;
      localStorage.setItem('statdesk.engine.'+s.state.user.id,JSON.stringify(next));
      s.chat=[];s.input='';s.includeDocs=false;
      dialog.close();await saved();toast('模型设置已应用，已开启新对话。');
    });
  const provider=()=>form.elements.provider.value;
  function getEngine(){
    const v=provider();
    if(v==='offline'||v==='managed')return {provider:v};
    if(v==='bundled')return {provider:v, model:s.state.bundled};
    const data={provider:v,model:form.elements.model.value.trim(),structured:form.elements.structured.checked};
    if(form.elements.port)data.port=Number(form.elements.port.value);
    return data;
  }
  function draw(){
    const v=provider(), same=v===s.engine.provider;
    const mode=$('#connection',form);
    if(v==='managed'){mode.innerHTML=note('使用机构指定的服务器本地模型。模型和端口由服务管理员统一设置。');return;}
    if(v==='offline'){mode.innerHTML=note('无需模型服务。可用关键词选择工具，或检索本项目资料原文。');return;}
    const bundled=v==='bundled';
    mode.innerHTML=`${bundled?note('首次请求时加载约 0.5 GB 的小模型。适合演示工具选择，专业问题请由统计师核实。'):
    `<div class="formGrid">${v!=='intranet'?field('本机端口',input('port',same?s.engine.port:(v==='ollama'?11434:1234),'','required type="number" min="1" max="65535"'),true,v==='ollama'?'http://127.0.0.1:{端口}/api':'http://127.0.0.1:{端口}/v1'):''}
      ${field('模型 ID',input('model',same?s.engine.model:'','点击获取模型列表，或手动填写','list="modelsList" maxlength="160"')+'<datalist id="modelsList"></datalist>',true)}
      <label class="checkline full"><input type="checkbox" name="structured" ${!same||s.engine.structured!==false?'checked':''}>约束 JSON 输出（服务支持 JSON Schema 时启用）</label></div>`}
      <div class="inline connectBar">${s.state.training?'':btn('detect',bundled?'加载并检查':'获取模型列表','refresh','outline')}<small id="detected"></small></div>`;
    if(s.state.training)return;
    $('[data-do="detect"]',mode).onclick=e=>busy(e.currentTarget,async()=>{
      $('.formError',form).hidden=true;
      const response=await api('/models',getEngine());
      if(!response.models.length)throw new Error('服务没有返回可用的本地模型。');
      if(!bundled){
        $('#modelsList',form).innerHTML=options(response.models);
        if(!response.models.includes(form.elements.model.value))form.elements.model.value=response.models[0];
      }
      $('#detected',form).textContent=`已连接，共 ${response.models.length} 个模型`;
    });
  }
  form.elements.provider.onchange=draw;
  draw();
}
export function cloudTest(){
  const cases=Object.entries(s.state.cases);
  const form=modal('DeepSeek 模拟联调','测试独立于项目对话，使用官方 API。',`<div class="formGrid">
    ${field('固定测试题',select('case',cases.map(([key])=>[key,s.state.tools[key]])),true)}
    <div id="question" class="sampleQuestion full">${esc(cases[0][1])}</div>
    ${field('DeepSeek API 密钥','<input type="password" autocomplete="off" name="key" required maxlength="200" placeholder="只用于这一次测试">',true)}</div>
    ${note('将向 api.deepseek.com 发送固定模拟题和虚构列名。每次至多调用一次对话，输出上限 320 tokens，费用由该密钥承担。请勿粘贴项目资料。','warn')}
    <div id="dsResult"></div>`,'发送模拟题',async(fd,form)=>{
      form.elements.key.value='';
      $('#dsResult',form).innerHTML='';
      const result=await api(path('/test-deepseek'),Object.fromEntries(fd));
      $('#dsResult',form).innerHTML=`<h4>${result.matched?'工具匹配':'工具未匹配'} · ${esc(result.model)}</h4><p>${esc(result.answer)}</p><pre>${esc(JSON.stringify(result.fields,null,2))}</pre>`;
    });
  form.elements.case.onchange=e=>{$('#question').textContent=s.state.cases[e.target.value];$('#dsResult').innerHTML='';};
}
export function help(){
  modal('使用帮助','研衡 StatDesk · v'+s.state.version,`<div class="helpBlock first">
    <h4>1　试用工作台</h4><p>先在「SAS 连接」中运行测试。选择模拟项目的 ADSL.csv，输入“做协方差分析”。核对 FASFL=Y、TRT01P、安慰剂组、CHG 和 BASE 后运行。用 ADVS.csv 时需限定 PARAMCD 和 AVISIT。</p>
    <h4>2　开始内部项目</h4><p>创建本机管理员后新建项目。导入已去标识化的表格和方案。支持单个 16 MB 以内的文件，CSV 首行为列名，Excel 请使用单张工作表并粘贴为值。请保留独立的原始文件备份。</p>
    <h4>3　连接本地模型</h4><p>在模型设置中选择本机服务并获取列表。离线工具按关键词匹配任务。更换模型或项目将清空当前对话，对话文本不保存为分析记录。</p>
    <h4>4　提交与复核</h4><p>运行后可核对 SAS 程序、日志、报表与数值。复算使用原数据和同一统计程序。管理员可在成员管理中创建并授权复核员。正式项目的分析者提交记录后，另一位获授权的复核人填写独立质控依据。退回后复用参数生成新记录，保留先前意见。</p>
    <h4>5　数据与边界</h4><p>数据库保存在 data 目录，未启用数据库级加密。请使用受控设备和磁盘加密，关闭服务后备份整个目录。软件供内部试用，尚未按贵机构流程完成计算机化系统验证，不能替代统计师审核与验证程序。</p>
    </div>${['demo','admin'].includes(s.state.user.role)?btn('stop','退出程序','logout','outline'):''}`);
}
