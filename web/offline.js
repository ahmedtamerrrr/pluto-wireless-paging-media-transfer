// Offline symbol-level voice demonstration. No network API or external dependencies.
const $=id=>document.getElementById(id);
const sample={audio:"__AUDIO__"};
const widthBits=()=>({"BPSK":1,"QPSK":2,"16-QAM":4,"64-QAM":6}[$("mod").value]);
function statusText(text){$("status").textContent=text}
function crc32(bytes){
  let crc=-1;
  for(const byte of bytes){
    crc^=byte;
    for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);
  }
  return (~crc)>>>0;
}
const steps=2082;
function fec(bits,mask){
  let state=0;
  const tx=[];
  for(let i=0;i<steps;i++){
    const bit=bits[i]||0, second=bit^(state&1);
    if(i>=2080||mask[2*i%mask.length])tx.push(second^(state>>1));
    if(i>=2080||mask[(2*i+1)%mask.length])tx.push(second);
    state=(bit<<1)|(state>>1);
  }
  return tx;
}
function viterbi(rx,mask){
  let current=[0,1e8,1e8,1e8],next=[0,0,0,0],j=0;
  const history=new Uint8Array(steps*4);
  for(let i=0;i<steps;i++){
    const a=i>=2080||mask[2*i%mask.length]?rx[j++]:-1;
    const b=i>=2080||mask[(2*i+1)%mask.length]?rx[j++]:-1;
    next.fill(1e8);
    for(let state=0;state<4;state++){
      for(let bit=0;bit<=1;bit++){
        const second=bit^(state&1), first=second^(state>>1),dest=(bit<<1)|(state>>1);
        const cost=current[state]+(a<0?0:a^first)+(b<0?0:b^second);
        if(cost<next[dest]){
          next[dest]=cost;
          history[4*i+dest]=state;
        }
      }
    }
    const swap=current;current=next;next=swap;
  }
  let state=0;
  const bits=new Uint8Array(steps);
  for(let i=steps-1;i>=0;i--){
    bits[i]=state>>1;
    state=history[4*i+state];
  }
  return bits;
}
function symbolChannel(bits,width,snr,offset,baud){
  const k=width===1?1:width/2,levels=1<<k;
  const norm=width===1?1:Math.sqrt(2*(levels*levels-1)/3);
  const noise=Math.sqrt(.5*10**(-snr/10));
  const out=new Uint8Array(bits.length);
  function axis(index){
    let g=0;
    for(let i=0;i<k;i++)g=2*g+(bits[index+i]||0);
    let value=g;
    for(let n=1;n<k;n++)value^=g>>n;
    return (2*value+1-levels)/norm;
  }
  function slice(value,index){
    const level=Math.max(0,Math.min(levels-1,Math.round((value*norm+levels-1)/2)));
    const gray=level^(level>>1);
    for(let i=0;i<k;i++)out[index+i]=(gray>>(k-i-1))&1;
  }
  for(let i=0;i<bits.length;i+=width){
    const x=axis(i),y=width===1?0:axis(i+k);
    const phi=2*Math.PI*offset*i/(width*baud);
    const c=Math.cos(phi),s=Math.sin(phi);
    const r=noise*Math.sqrt(-2*Math.log(1-Math.random())),t=2*Math.PI*Math.random();
    slice(x*c-y*s+r*Math.cos(t),i);
    if(width>1)slice(x*s+y*c+r*Math.sin(t),i+k);
  }
  return out;
}
function localFrame(data){
  const input=Uint8Array.from(atob(data.pcm),x=>x.charCodeAt(0));
  const bytes=new Uint8Array(260);
  bytes.set(input);
  new DataView(bytes.buffer).setUint32(256,crc32(input));
  const bits=Uint8Array.from({length:2080},(_,i)=>(bytes[i>>3]>>(7-i%8))&1);
  const mask={"1/2":[1,1],"2/3":[1,1,1,0],"3/4":[1,1,1,0,0,1]}[data.rate];
  const tx=data.coding==="1"?fec(bits,mask):bits;
  const width=widthBits(), n=Math.ceil(tx.length/width);
  // Team 4 header = 16 bytes, four checksum bytes and two termination bits.
  const symbols=88+324+(width===1?n:17*Math.ceil(n/16)+1);
  const ms=symbols*1000/data.baud;
  if(ms>32)return {overload:true,ms};
  const hard=symbolChannel(tx,width,Number(data.snr),Number(data.offset),data.baud);
  const rx=data.coding==="1"?viterbi(hard,mask):hard;
  const result=new Uint8Array(260);
  for(let i=0;i<2080;i++)result[i>>3]|=rx[i]<<(7-i%8);
  const audio=result.subarray(0,256);
  const ok=crc32(audio)===new DataView(result.buffer).getUint32(256);
  if(!ok)audio.fill(128);
  return {ms,ok,pcm:btoa(String.fromCharCode(...audio))};
}
