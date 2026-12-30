import {s,$,api,btn,modal,note,path,busy} from './ui.js';
import {esc,icon} from './visuals.js';

export function connection(){
  const info=s.state.sas;
  const host=s.state.team?'共享服务器':'本机';
  const form=modal('SAS 连接',host+'统计引擎 · 独立批处理',`
    ${note(info.installed?'已找到 SAS 程序和 UTF-8 配置文件。点击下方按钮运行一项实际检验。':'未找到 SAS 9.4 或 UTF-8 配置。请检查安装路径并重启工作台。',''+(info.installed?'':'warn'))}
    <div class="helpBlock first">
      <h4>SAS 9.4 · 统计分析</h4>
      <p>批处理关闭启动画面和状态窗口，每个任务使用独立的 WORK 目录。连接测试使用 SASHELP.CLASS 和 PROC TTEST，不读取项目表。</p>
      <div class="inline connectBar">${btn('checkSas','运行连接测试','play','primary')}<small id="testStatus" role="status"></small></div>
      <div id="sasResult"></div>
      <h4>桌面 SAS · 查看程序</h4>
      <p>${s.state.team||s.state.training?'当前模式关闭桌面会话桥接。可从分析记录查看程序。':info.bridge?'已发现 sas-bridge.ps1。打开一个空闲的桌面 SAS 后，可从分析记录将程序载入编辑器。工作台不会向该会话提交程序。':'未找到 sas-bridge.ps1。可下载程序后在编辑器中查看。'}</p>
      ${info.bridge?`<div class="inline connectBar">${btn('desktop','检查桌面会话','launch','outline')}<small id="desktopState"></small></div>`:''}
    </div>
    <div class="helpBlock"><h4>配置路径</h4><p>如安装在其他位置，设置环境变量 STATDESK_SAS_EXE 和 STATDESK_SAS_CONFIG 后重启应用。需要有效的本机 SAS 授权，部分分析要求 SAS/STAT。</p></div>`);
  const check=$('[data-do=checkSas]',form);
  check.onclick=()=>busy(check,async()=>{
    $('.formError',form).hidden=true;
    $('#sasResult',form).replaceChildren();
    $('#testStatus',form).textContent='正在启动'+host+' SAS…';
    try {
      const m=await api(path('/sas/check'),{});
      $('#sasResult',form).innerHTML=note(`连接通过 · SAS ${m.version} · ${m.encoding} · 返回码 ${m.rc} · ${m.seconds} 秒`);
    }finally{$('#testStatus',form).textContent='';}
  });
  const desktop=$('[data-do=desktop]',form);
  if(desktop)desktop.onclick=()=>busy(desktop,async()=>{
    $('.formError',form).hidden=true;
    const m=await api('/sas/desktop',{});
    $('#desktopState',form).textContent=`PID ${m.pid} · ${m.busy?'运行中':'空闲'}`;
  });
}

export async function evidence(item,kind,failedJob){
  const failed=!!failedJob;
  const url=path(failed?'/failures/'+failedJob:`/runs/${item.id}/export/${kind}`);
  const text=await api(url);
  const isProgram=kind==='sas';
  const label=isProgram?'分析程序':'作业日志';
  const header=failed?'阻断作业 · '+failedJob:`#${item.id} · ${item.result.sas.job} · ${item.title}`;
  const form=modal('SAS '+label,header,`
    <div class="inline sourceActions"><a class="btn outline" href="/api${url}" download>${icon('export',16)}下载${label}</a>
    ${isProgram&&s.state.sas.bridge?btn('openInSAS','在桌面 SAS 查看','launch','outline'):''}<small id="opened"></small></div>
    ${isProgram?note('仅供审阅。程序使用独立批处理入口及临时数据文件，请通过工作台复算。'):''}
    <pre class="sourceCode" tabindex="0">${esc(text||'此作业未写出日志。请检查 SAS 配置和目录权限。')}</pre>`,null,null,'wide');
  const open=$('[data-do=openInSAS]',form);
  if(open)open.onclick=()=>busy(open,async()=>{
    $('.formError',form).hidden=true;
    await api(path('/runs/'+item.id+'/open-sas'),{});
    $('#opened',form).textContent='已在编辑器中打开，未提交。';
  });
}

export function reproduce(item,after){
  const form=modal('SAS 复算',`#${item.id} · ${item.title}`,
    note('使用相同数据快照和参数重新执行。PROC COMPARE 会逐表对照原始输出。一致时另存新记录，差异会记录在操作日志中。')+
    '<div class="helpBlock"><p>复算用于验证结果能否重现。正式分析仍需依照项目 SOP 完成独立编程或其他独立质控。</p></div>',
    '开始复算',async()=>{
      const result=await api(path('/runs/'+item.id+'/reproduce'),{});
      form.closest('dialog').close();
      await after(result);
    });
  form.dataset.loading='SAS 正在复算…';
}
