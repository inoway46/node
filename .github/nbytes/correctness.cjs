const assert = require('node:assert/strict');
function view(text,off){
  const data=Buffer.from(text,'utf16le');
  const b=Buffer.alloc(data.length+off);
  data.copy(b,off);
  return b.subarray(off);
}
let checks=0;
for (const [s,p] of [['abc','a'],['abc','bc'],['a'.repeat(4096)+'neighbouring pool','neighbouring pool'],['a'.repeat(4096),'a'.repeat(16)+'b'],['日本語漢字日本語','日本語'],['ab'.repeat(5000)+'abcdefgh','abcdefgh']]) {
  for(const h of [0,1])for(const needle of [p,view(p,0),view(p,1)]) {
    const b=view(s,h);
    const i=s.indexOf(p),r=s.lastIndexOf(p);
    assert.equal(b.indexOf(needle,0,'utf16le'),i<0?-1:i*2);
    assert.equal(b.lastIndexOf(needle,b.length,'utf16le'),r<0?-1:r*2);
    assert.equal(b.includes(needle,0,'utf16le'),i>=0);
    checks+=3;
  }
}
console.log(checks,'checks OK');
