import {s,modal,note,input,field,path,simpleTable,api} from './ui.js';
import {esc,date} from './visuals.js';
import {action,kv,rowBtns,person} from './board.js';

const states={match:'一致',mismatch:'有差异',running:'核对中',failed:'运行失败',interrupted:'已中断'};

export function numericStatus(c){
  return '分析 #'+c.rid+' · 独立数值核对 #'+c.id+' · '+states[c.status];
}

export function numericProof(c,open=false){
  const title=`<summary>${esc(numericStatus(c))} · ${esc(date(c.created))}</summary>`;
  const result=c.rows?simpleTable(['指标','主程结果','独立值','独立值 − 主程','判定'],
    c.rows.map(([k,a,b,d,label])=>[k,a,b,d,label==='MATCH'?'一致':'差异']))+
    rowBtns(`<a class="btn outline" href="/api${path('/tasks/'+c.tid+'/numeric/'+c.id)}" download>下载 SAS 核对存档</a>`):
    c.status==='failed'&&c.job?rowBtns(action('failed','查看阻断日志',c.id,'outline','',`data-job="${c.job}"`)):'';
  return `<details class="proof" ${open?'open':''}>${title}${result}
    ${kv([['复核人',person(c.uid)],['SAS 作业',c.job],['核对表 SHA-256',c.source_sha],['存档 SHA-256',c.archive_sha]])}</details>`;
}

export function checkNumbers(t,refresh){
  const base='/tasks/'+t.id+'/numeric';
  const form=modal('独立数值核对',t.output+' · 分析 #'+t.rid,
    note('本次核对覆盖 SAS numbers.tsv 中未舍入的指标。计数填写整数，连续数值按绝对容差 1e-8 核对。表格、逐行清单和图形仍需另行检查。')+
    rowBtns(`<a class="btn outline" href="/api${path(base+'.csv')}" download>下载本版空白模板</a>`)+
    field('独立程序输出 · CSV',input('file','','','type="file" accept=".csv" required'),true,
        '仅填写 value 列。保留所有指标及版本摘要，不附受试者数据。UTF-8 编码，最大 64 KB。')+
    (s.state.training?'<label class="checkline"><input type="checkbox" name="practice">使用 HZN-204 演练基准值，限原始四项预设分析</label>':'')+
    note('开始核对后，本版需要最近一次比对一致才能批准。差异和重试记录都会保留。','warn'),
    '运行 SAS 数值核对',async fd=>{
      const file=fd.get('practice')?await api(path(base+'.csv?practice=true')):fd.get('file');
      if(!file.size||file.size>65536)throw new Error('请选择不超过 64 KB 的非空 CSV 文件。');
      const c=await api(path(base+'?rid='+t.rid+'&rev='+t.rev),file,true);
      await refresh('tasks');
      const ok=c.status==='match';
      modal(ok?'核对一致':'发现数值差异',t.output+' · 分析 #'+t.rid,
        note(ok?'请继续完成同程序复算、外部质控和人工复核。':'本版暂停批准。请核实双方程序与分析口径，修订独立数值表或退回主程。',ok?'':'warn')+
        rowBtns(action('task','返回复核任务',t.id,'primary'))+numericProof(c,true),null,null,'wide');
    });
  form.dataset.loading='SAS 核对中…';
  if(s.state.training)form.elements.practice.onchange=e=>{form.elements.file.disabled=e.target.checked;};
}
