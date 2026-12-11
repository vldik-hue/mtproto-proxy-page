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
export function freshCandidates(items,now,protocol='mtproto') {
  return items.filter(p=>(p.protocol||'mtproto')===protocol&&fresh(p.verifiedAt,now)&&fresh(p.regionAt,now));
}
export function chooseNext(items,state,now,protocol='mtproto',bad={}) {
  return freshCandidates(items,now,protocol).find(p=>{
    const k=endpoint(p), skipped=Number(state?.[k])||0, failed=Number(bad?.[k])||0;
    if(failed>0&&now-failed<WEEK)return false;
    // A skip is not a failure: allow a new verified observation after a cooldown.
    return !skipped||now-skipped>=WEEK||(now-skipped>=HOUR&&Date.parse(p.verifiedAt)>skipped&&Date.parse(p.regionAt)>skipped);
  })||null;
}

// A personally confirmed proxy is not a fresh network check. Keep it separately.
export function validSaved(p,now) {
  if (!p || p.protocol!=='mtproto' || !/^[a-z0-9.-]+$/i.test(p.server||'') || !Number.isInteger(Number(p.port)) || Number(p.port)<1 || Number(p.port)>65535 || !/^[0-9a-f]{32,512}$/i.test(p.secret||'')) return false;
  const age=now-Date.parse(p.confirmedAt);
  return Number.isFinite(age)&&age>=-5*60000&&age<=WEEK;
}
export function savedLink(p) {
  return 'tg://proxy?'+new URLSearchParams({server:p.server,port:String(p.port),secret:p.secret}).toString();
}
