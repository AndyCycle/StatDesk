// Read the bytes only in the recipient's browser. Ask for the current release after hashing.
const packetLabel='交付包 ZIP';
export async function matchRelease(file,loadReceipt){
  const digest=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
  const hex=Array.from(new Uint8Array(digest),byte=>byte.toString(16).padStart(2,'0')).join('');
  const latest=await loadReceipt();
  if(!['sent','acknowledged'].includes(latest.status)||!latest.manifest)
    throw new Error('当前交付已暂停使用，请刷新并查看最新交接记录。');
  if(hex===latest.sha)return packetLabel;
  return Object.entries(latest.manifest.files).find(([,hash])=>hash===hex)?.[0]??null;
}

export async function verifiedPacket(url,load){
  const packet=await load(url+'/download');
  const match=await matchRelease(packet,()=>load(url));
  if(match!==packetLabel)throw new Error('交付包校验未通过，已停止保存。请联系统计负责人核对版本。');
  return packet;
}
