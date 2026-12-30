import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const script=pathToFileURL(resolve(process.argv[2],'_internal/statdesk/web/verify.js'));
const {matchRelease,verifiedPacket}=await import(script);
const packets=JSON.parse(readFileSync(0,'utf8')).map(({department,files,manifest,sha})=>
  ({department,files,receipt:{manifest,sha,status:'sent'}}));
let count=0, mismatches=0, recalls=0;
for(const {department,files,receipt} of packets){
  for(const [name,encoded] of Object.entries(files)){
    const data=Buffer.from(encoded,'base64');
    const original=new File([data],'renamed');
    data[Math.floor(data.length/2)]^=1;
    const damaged=new File([data],name);
    assert.equal(await matchRelease(original,async()=>receipt),name==='packet.zip'?'交付包 ZIP':name);
    assert.equal(await matchRelease(damaged,async()=>receipt),null);
    for(const peer of packets.filter(p=>p.department!==department)){
      assert.equal(await matchRelease(original,async()=>peer.receipt),null);
      mismatches++;
    }
    const response=(file,status='acknowledged')=>async url=>url.endsWith('/download')?file:{...receipt,status};
    if(name==='packet.zip'){
      assert.equal(await verifiedPacket('/receipt',response(original)),original);
      await assert.rejects(verifiedPacket('/receipt',response(original,'recalled')),/暂停/);
      recalls++;
    }else await assert.rejects(verifiedPacket('/receipt',response(original)),/校验/);
    await assert.rejects(verifiedPacket('/receipt',response(damaged)),/校验/);
    count++;
  }
}
assert.deepEqual([count,mismatches,recalls],[16,32,3]);
console.log('Verified packaged handoffs:',count,'original and modified pairs,',mismatches,'receipt mismatches,',recalls,'recalls');
