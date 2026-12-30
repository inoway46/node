const raw=require('fs').readFileSync('benchmark/fixtures/alice.html','utf8');
const out={};
for(const enc of ['utf8','ucs2']){
  const h=Buffer.from(raw,enc);
  for(const p of ['Gryphon','neighbouring pool','aaaaaaaaaaaaaaaaa']){
    for(const op of ['indexOf','lastIndexOf']){
      for(const type of enc==='ucs2' ? ['string','buffer']:['string']){
        const n=type==='string'?p:Buffer.from(p,enc);
        const start=op==='indexOf'?0:h.length;
        let want=raw[op](p);
        if(want!==-1)want=Buffer.byteLength(raw.slice(0,want),enc);
        function batch(){
          let sum=0;
          if(op==='indexOf')for(let i=0;i<64;i++) sum+=h.indexOf(n,start,enc);
          else for(let i=0;i<64;i++) sum+=h.lastIndexOf(n,start,enc);
          if(sum!==want*64)throw Error([enc,op,type,p,want,sum]);
        }
        for(let i=0;i<4;i++)batch();
        const t=process.hrtime.bigint();let ns,count=0;
        do{batch();count+=64;ns=Number(process.hrtime.bigint()-t)}while(ns<20000000);
        out[[enc,op,type,p].join('/')]=ns/count;
      }
    }
  }
}
console.log(JSON.stringify(out));
