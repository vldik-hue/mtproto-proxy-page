import assert from 'node:assert/strict';
import {chooseNext,skipEndpoint,validSaved,savedLink} from './simple_pool.js';
const now=Date.parse('2026-12-05T10:00:00Z'),stamp=new Date(now).toISOString();
const a={id:'a',server:'example.org',port:443,protocol:'mtproto',verifiedAt:stamp,regionAt:stamp};
const b={...a,id:'b',port:8443},c={...a,id:'c',server:'other.example'};
assert.equal(chooseNext([a,b,c],{},now).id,'a');
const s=skipEndpoint({},a,now);
assert.equal(chooseNext([a,b,c],s,now).id,'c');
assert.equal(chooseNext([a,b],s,now),null);
assert.equal(chooseNext([{...a,regionAt:'2020-01-01'}],{},now),null);
assert.equal(chooseNext([a],{},now+3*3600000),null);
assert.equal(chooseNext([{...a,protocol:'socks5'}],{},now),null);
assert.equal(chooseNext([{...a,protocol:'socks5'}],{},now,'socks5').id,'a');
const later=now+HOUR_FOR_TEST();
function HOUR_FOR_TEST(){return 3600000;}
const refreshed={...a,verifiedAt:new Date(later).toISOString(),regionAt:new Date(later).toISOString()};
assert.equal(chooseNext([refreshed],s,later).id,'a');
assert.equal(chooseNext([refreshed],s,later,'mtproto',s),null);
assert.equal(chooseNext([{...refreshed,regionAt:stamp}],s,later),null);
assert.equal(chooseNext([{...refreshed,verifiedAt:stamp}],s,later),null);
console.log('One candidate, host exclusion, expiry and transport tests OK');

const saved={...a,secret:'ab'.repeat(16),confirmedAt:stamp};
assert.equal(validSaved(saved,now+9*3600000),true);
assert.equal(chooseNext([a],{},now+9*3600000),null);
assert.equal(validSaved(saved,now+8*24*3600000),false);
assert.equal(validSaved({...saved,secret:'bad'},now),false);
assert.match(savedLink(saved),/^tg:\/\/proxy\?server=example\.org&port=443&secret=/);
console.log('Personal confirmation survives pool expiry; invalid and expired saved items excluded');
