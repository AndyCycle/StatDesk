import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {matchRelease,verifiedPacket} from '../statdesk/web/verify.js';

const sha=data=>createHash('sha256').update(data).digest('hex');
const current={id:17,status:'acknowledged',sha:sha('zip'),manifest:{files:{'T14.2.1.docx':sha('document')}}};

test('recipient can identify renamed packets and reports by bytes without sending the file',async()=>{
  for(const [body,expected] of [['zip','交付包 ZIP'],['document','T14.2.1.docx'],['changed',null]]){
    const file=new File([body],'not-the-real-name.xlsx');
    const match=await matchRelease(file,async(...args)=>{
      assert.equal(args.length,0);
      return current;
    });
    assert.equal(match,expected);
  }
});
test('recheck the current handoff after reading the file and refuse unresolved or recalled copies',async()=>{
  for(const status of ['disputed','recalled','retired']){
    let read=false;
    const file={async arrayBuffer(){read=true;return new TextEncoder().encode('zip');}};
    await assert.rejects(matchRelease(file,async()=>{
      assert.equal(read,true);
      return {...current,status};
    }),/暂停/);
  }
});
test('an access failure never produces a positive match',async()=>{
  await assert.rejects(matchRelease(new Blob(['document']),async()=>{throw Error('请重新登录');}),/登录/);
});

test('download returns only the ZIP from this receipt after checking its latest state',async()=>{
  const body=new Blob(['zip']);
  const roles=[];
  const load=async path=>{
    roles.push(path);
    return path.endsWith('/download')?body:current;
  };
  const url='/projects/1/handoffs/17';
  assert.equal(await verifiedPacket(url,load),body);
  assert.deepEqual(roles,[url+'/download',url]);
  for(const value of ['zip edited','document']){
    await assert.rejects(verifiedPacket(url,async path=>path===url?current:new Blob([value])),/校验/);
  }
  await assert.rejects(verifiedPacket(url,async path=>path===url?{...current,status:'recalled'}:body),/暂停/);
  await assert.rejects(verifiedPacket(url,async path=>{if(path===url)throw Error('会话已撤销');return body;}),/撤销/);
});
