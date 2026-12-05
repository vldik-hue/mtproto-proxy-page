const HOUR=3600000, WEEK=7*24*HOUR;
export function endpoint(p) {
  return (p.protocol||'mtproto')+':'+String(p.server||'').toLowerCase().replace(/\.$/,'');
}
function fresh(at,now) {
  const age=now-Date.parse(at);
  return Number.isFinite(age)&&age>=-5*60000&&age<=2*HOUR;
}
export function skipEndpoint(state,p,now) {
  const next=Object.fromEntries(Object.entries(state||{}).filter(([,t])=>now-Number(t)<WEEK));
  next[endpoint(p)]=now;return next;
}
export function chooseNext(items,state,now,protocol='mtproto') {
  return items.find(p=>(p.protocol||'mtproto')===protocol&&fresh(p.verifiedAt,now)&&fresh(p.regionAt,now)&&
    !(Number(state?.[endpoint(p)])>0&&now-Number(state[endpoint(p)])<WEEK))||null;
}
