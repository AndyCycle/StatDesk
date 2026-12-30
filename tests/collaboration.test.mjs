import {test} from 'node:test';
import assert from 'node:assert/strict';

// Render the real page functions without driving a user's desktop or opening a file dialog.
globalThis.document={querySelector:()=>({addEventListener(){}})};
const {s}=await import('../statdesk/web/ui.js');
const {workPages,snapshotsMatch}=await import('../statdesk/web/board.js');
const {shell}=await import('../statdesk/web/views.js');
const {progressAnswer}=await import('../statdesk/web/flows.js');

function project(role){
  s.project={id:2,code:'VAL',title:'验收'};
  s.state={projects:[s.project],user:{id:2,role,name:'user'},tools:{ancova:'协方差'},sas:{installed:true}};
  s.work={batches:[{id:1,code:'FINAL'}],tasks:[{id:3,iid:4,bid:1,output:'T14.2.1',title:'<title>'}],
    requests:[{id:4,uid:2,department:'mw',external_id:'MW-017',title:'<外部标题>',author:'user',status:'new',priority:'normal'}],
    transfers:[{id:5,bid:1,alias:'ADSL'}],handoffs:[{id:6,batch:'FINAL',uid:8,output:'T14.2.1'}],
    jobs:[],people:[],queries:[],revision:13,activity:{read:10,unread:2}};
  s.brief=null;
  s.activity={...s.work.activity,revision:13,next:9,items:[
    {id:13,entity:'task',target:3,label:'调整排期',schedule:{old_due:'2027-05-01',new_due:'2027-05-03',old_priority:'normal',new_priority:'urgent'}},
    {id:11,entity:'request',target:4,label:'提交需求'},
    {id:10,entity:'transfer',target:5,label:'退回数据'},
    {id:9,entity:'handoff',target:6,label:'已召回，请立即停用'}
  ].map(x=>({...x,created:'2027-03-01T00:00:00Z',role:'lead',author:'林统计'}))};
  s.page='activity';
}
test('mismatched project and personal read snapshots must not look current',()=>{
  project('mw');
  assert.ok(snapshotsMatch());
  s.activity.revision=12;
  assert.equal(snapshotsMatch(),false);
  assert.doesNotMatch(workPages.activity(),/已同步/);
  s.activity.revision=13;
  s.work.activity.read=11;
  assert.equal(snapshotsMatch(),false);
  s.activity=null;
  assert.ok(snapshotsMatch());
  s.brief={revision:12};
  assert.equal(snapshotsMatch(),false);
});
test('upgraded tasks use the same visible status in badges, filters and row matching',()=>{
  project('pm');
  Object.assign(s.work.tasks[0],{status:'approved',needs_rerun:true,priority:'normal'});
  const view=workPages.tasks();
  assert.match(view,/data-state="invalidated"/);
  assert.match(view,/value="invalidated"/);
  assert.doesNotMatch(view,/value="approved"/);
});
test('a former requester can reach the issued package without opening a reassigned request',()=>{
  project('mw');
  s.work.requests=[];
  Object.assign(s.work.handoffs[0],{tid:3,uid:2,status:'sent'});
  const view=workPages.tasks();
  assert.match(view,/data-do="handoff" data-id="6"/);
  assert.doesNotMatch(view,/data-do="request"/);
});
test('the read marker is attached to the displayed snapshot and only permitted actions are linked',()=>{
  project('pm');
  s.work.requests[0].uid=8;
  const page=workPages.activity();
  assert.match(page,/data-do="markActivity"[^>]+data-id="13"/);
  assert.match(page,/data-do="moreActivity"/);
  assert.match(page,/2027-05-01 → 2027-05-03.*常规 → 紧急/);
  assert.match(page,/data-do="schedule"/);
  assert.match(page,/data-do="transfers"/);
  assert.match(page,/data-do="delivery"/);
  assert.doesNotMatch(page,/data-do="(request|handoff|transfer|task)"/);
  assert.equal(page.match(/class="miniCount"/g).length,2);
  assert.match(shell(),/项目动态<b>2<\/b>/);
});
test('owner can reconcile external IDs and open their own request, without markup injection',()=>{
  project('mw');
  s.activity.items=s.activity.items.slice(0,2);
  const page=workPages.activity();
  assert.match(page,/data-do="tasks"/);
  assert.match(page,/data-do="request"/);
  assert.doesNotMatch(page,/<外部标题>|<title>/);
  const requests=workPages.intake();
  assert.match(requests,/MW-017/);
  assert.match(requests,/data-do="register"/);
  assert.match(requests,/data-do="receipts"/);
  assert.doesNotMatch(requests,/<外部标题>/);
  s.activity.items=[];
  s.activity.unread=0;
  assert.doesNotMatch(workPages.activity(),/data-do="markActivity"/);
});
test('project information is scoped and all displayed values are text',()=>{
  project('mw');
  const data={scope:'own',filters:['近七天'],tasks:[{batch:'FINAL',output:'T14.2.1',iid:4,title:'<script>private</script>',
    due:'2027-04-05',status:'approved',handoff:'sent',owner:'internal-analyst',reviewer:'internal-qa',risks:[]}]};
  assert.doesNotMatch(progressAnswer(data),/internal-|<script>/);
  assert.match(progressAnswer(data),/待签收/);
  assert.match(progressAnswer({...data,scope:'project'}),/internal-analyst/);
  assert.match(progressAnswer({...data,tasks:[]}),/未找到匹配项/);
});
