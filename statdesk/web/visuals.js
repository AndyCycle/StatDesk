const paths = {
  desk: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  data: '<ellipse cx="12" cy="5.5" rx="8" ry="3.5"/><path d="M4 5.5v13c0 4.7 16 4.7 16 0v-13M4 12c0 4.7 16 4.7 16 0"/>',
  doc: '<path d="M5 3h9l5 5v13H5zM14 3v5h5M8 12h8m-8 4h6"/>',
  book: '<path d="M12 6c-3-2-6-2.5-10-1v14c4-1.5 7-1 10 1 3-2 6-2.5 10-1V5c-4-1.5-7-1-10 1Zm0 0v14"/>',
  history: '<path d="M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l3 2"/>',
  report: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 16v-3m4 3V8m4 8v-5"/>',
  review: '<path d="M8 5H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-3M9 3h6v4H9zM8 14l3 3 5-6"/>',
  audit: '<path d="M8 7h12M8 12h12M8 17h12M4 7h.1M4 12h.1M4 17h.1" stroke-width="2.2"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-9 16-9 16 0"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2 20c0-8 14-8 14 0m0-15a3.5 3.5 0 0 1 0 7m2 3c2 0 4 2 4 5"/>',
  settings: '<path d="M3 7h7m4 0h7M3 17h12m4 0h2"/><circle cx="12" cy="7" r="2.3"/><circle cx="17" cy="17" r="2.3"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.6 2.6 0 1 1 4.2 2c-1.7 1-1.7 1.5-1.7 2.5M12 17h.01"/>',
  plus: '<path d="M5 12h14m-7-7v14"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  next: '<path d="m9 6 6 6-6 6"/>',
  back: '<path d="m10 5-7 7 7 7M3 12h18"/>',
  arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  launch: '<path d="M6 18 18 6M7 6h11v11"/>',
  send: '<path d="M12 20V4M5 11l7-7 7 7" stroke-width="2.1"/>',
  cross: '<path d="m6 6 12 12M6 18 18 6"/>',
  check: '<path d="m4 13 5 5L20 6"/>',
  menu: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
  project: '<path d="M3 7V5q0-1 1-1h6l2 3h8q1 0 1 1v10q0 2-2 2H5q-2 0-2-2zM3 10h18"/>',
  shield: '<path d="M12 2 4 6v5c0 6 3 8 8 11 5-3 8-5 8-11V6zM8.5 12l2.5 2.5L16 9"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
  cpu: '<rect x="5" y="5" width="14" height="14" rx="3"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3M9 9h6v6H9z"/>',
  import: '<path d="M3 15v4q0 1 2 1h14q2 0 2-1v-4M12 15V3m-5 5 5-5 5 5"/>',
  export: '<path d="M3 15v4q0 1 2 1h14q2 0 2-1v-4M12 15V3m-5 7 5 5 5-5"/>',
  search: '<circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/>',
  table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M3 14h18M10 9v11"/>',
  stats: '<path d="M3 20h18M6 16V9m6 7V4m6 12v-5" stroke-width="2.3"/>',
  waves: '<path d="M2 17h3c4 0 3-12 7-12s3 12 7 12h3M3 21h18"/>',
  curve: '<path d="M3 3v18h18M4 6h6v3h5v4h3v2h3M4 10h3v3h5v4h4"/>',
  sigma: '<path d="M18 7V4H6l6 8-6 8h12v-3"/>',
  binary: '<path d="M10 3a9 9 0 1 0 11 11H10zM14 2v8h8a9 9 0 0 0-8-8Z"/>',
  checkdata: '<path d="M20 10V5H4v15h7m-7-10h16M9 10v10m5-3 3 3 5-6"/>',
  sparkle: '<path d="M10 3c.8 6.5 2 8 8 9-6 1-7.2 2.5-8 9-1-6.5-2-8-8-9 6-1 7-2.5 8-9ZM19 2v6m-3-3h6m-2 12v4m-2-2h4"/>',
  logout: '<path d="M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5"/>',
  message: '<path d="M4 4h16v13H9l-5 4zM8 9h8m-8 4h4"/>',
  attach: '<path d="M19 12 10 21C5 25-1 18 3 14L14 3c4-4 10 1 6 5L9 19c-2 2-5-1-3-3l9-9"/>',
  refresh: '<path d="M4 10a8 8 0 0 1 14-4l2 3M20 4v5h-5m5 5a8 8 0 0 1-14 4l-2-3m0 5v-5h5"/>',
  play: '<path d="M6 4 20 12 6 20Z"/>',
  code: '<path d="m7 6-5 6 5 6m10-12 5 6-5 6m-3-15-4 18"/>',
  edit: '<path d="m5 15 12-12 4 4L9 19l-6 2zM14 6l4 4"/>'
};
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
export const icon = (name, size=18) => `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${paths[name] || paths.doc}</svg>`;
export const toolInfo = {
  baseline: ['table','按组汇总人口学与基线指标','green'],
  ancova: ['stats','调整基线后的组间比较','blue'],
  mmrm: ['waves','MMRM · 多访视组间差','purple'],
  survival: ['curve','KM 曲线与 log-rank 检验','purple'],
  size: ['sigma','两独立组均值差设计','orange'],
  qc: ['checkdata','缺失、重复与分组一致性','blue'],
  welch: ['waves','独立样本 Welch t 检验','green'],
  binary: ['binary','风险差与 Fisher 精确检验','purple'],
  ae: ['shield','按安全集汇总 SOC 与 PT','orange'],
  sap: ['doc','起草并核对 SAP 关键章节','green']
};
export const tileIcon = name => `<span class="tileIcon ${toolInfo[name][2]}">${icon(toolInfo[name][0],21)}</span>`;
export const roleName = {demo:'演示空间',admin:'管理员',lead:'统计负责人',analyst:'统计分析员',reviewer:'独立复核员',
  dm:'数据管理',mw:'医学写作',pm:'项目管理',pv:'安全性',stats:'生物统计'};
export const statusName = {draft:'草稿',pending:'待复核',approved:'已复核',returned:'已退回'};
export const tag = state => `<span class="status ${state}">${statusName[state]}</span>`;
export function date(iso) {
  return new Intl.DateTimeFormat('sv-SE',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).format(new Date(iso));
}
export function mesh() {
  const lines = [], dots = [];
  const point = (i,j)=>{
    const u=i/60, v=j/20;
    const x=520*u+144*v;
    const y=89+76*v-(83+13*Math.cos(v*6))*Math.exp(-((u-.6+.16*v)**2)/.023)-39*Math.exp(-((u-.93+.13*v)**2)/.009)+10*Math.sin(u*8+v*4);
    return [x.toFixed(1),y.toFixed(1)];
  };
  for (let j=0;j<=20;j++) {
    const pts=[];
    for(let i=0;i<=60;i++){
      const p=point(i,j);
      pts.push(p.join(','));
      if(i%4===0&&j%4===0) dots.push(`<circle cx="${p[0]}" cy="${p[1]}" r="1.7"/>`);
    }
    lines.push(`<polyline points="${pts.join(' ')}"/>`);
  }
  for(let i=0;i<=60;i+=2) lines.push(`<polyline points="${Array.from({length:21},(_,j)=>point(i,j).join(',')).join(' ')}"/>`);
  return `<svg class="mesh" viewBox="0 0 664 176" aria-hidden="true"><defs><linearGradient id="fade"><stop stop-color="white" stop-opacity="0"/><stop offset=".42" stop-color="white" stop-opacity=".95"/><stop offset="1" stop-color="white" stop-opacity=".3"/></linearGradient><mask id="cloud"><rect width="700" height="180" fill="url(#fade)"/></mask></defs><g mask="url(#cloud)"><g fill="none" stroke="#209d88" stroke-width=".8" opacity=".4">${lines.join('')}</g><g fill="#109378" opacity=".75">${dots.join('')}</g></g></svg>`;
}
