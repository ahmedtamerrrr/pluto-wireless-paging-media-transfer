let cancelled=false;
$("stop").onclick=()=>{cancelled=true};
async function trial(coding){
  const {width,height,color}=image;
  const config={coding,rate:$("rate").value,baud:Number($("gross").value)*1000/widthBits(),
    offset:$("offset").value,snr:$("snr").value,comparison:true};
  const canvas=document.createElement("canvas");
  canvas.width=width;canvas.height=height;
  const ctx=canvas.getContext("2d");
  await $("thumb").decode();
  ctx.drawImage($("thumb"),0,0);
  const pixels=ctx.getImageData(0,0,width,height);
  const planes=color?3:1,total=Math.ceil(width/16)*Math.ceil(height/16)*planes;
  const speech=Uint8Array.from(pcm?atob(pcm):atob(sample.audio).slice(-40000),ch=>ch.charCodeAt(0));
  let sent=0,tiles=0,missing=0,errors=0,seconds=0,failures=0,goodBytes=0;
  async function packet(bytes){
    if(cancelled)throw Error("Comparison stopped.");
    const r=localFrame({...config,pcm:btoa(String.fromCharCode(...bytes))});
    seconds+=r.ms/1000;
    errors+=r.errors;
    if(r.ok)goodBytes+=bytes.length;else failures++;
    if(++sent%48===0){
      $("meter").value=50*(Number(coding)+sent/(total+157));
      statusText((coding==="1"?"Coded":"Uncoded")+" · "+sent+" / "+(total+157)+" packets");
      await new Promise(resolve=>setTimeout(resolve,0));
    }
    return r;
  }
  for(let y=0;y<height;y+=16)for(let x=0;x<width;x+=16)for(let c=0;c<planes;c++){
    const bytes=new Uint8Array(256).fill(128);
    const indices=[];
    for(let j=0;j<16&&j+y<height;j++)for(let i=0;i<16&&x+i<width;i++){
      const index=4*((y+j)*width+x+i)+c;
      bytes[16*j+i]=pixels.data[index];indices.push(index);
    }
    const frame=await packet(bytes);
    if(frame.ok)tiles++;
    else for(const index of indices)pixels.data.fill(128,index,index+(color?1:3));
  }
  for(let i=0;i<speech.length;i+=256){
    const bytes=speech.subarray(i,i+256);
    const r=await packet(bytes);
    if(!r.ok){missing+=bytes.length/8;bytes.fill(128)}
  }
  ctx.putImageData(pixels,0,0);
  return {width,height,color,total,tiles,missing,rate:config.rate,modulation:$("mod").value,baud:config.baud,
    image:canvas.toDataURL().split(",")[1],audio:btoa(atob(sample.audio).slice(0,44)+String.fromCharCode(...speech)),
    packets_delivered:sent-failures,crc_failures:failures,packet_error_rate:failures/sent,
    ber:errors/(8*(total*256+40000)),media_airtime_s:seconds,useful_rate_bps:goodBytes*8/seconds};
}
$("run").onclick=async()=>{
  if(busy)return;
  if(role==="voice")return toggleVoice();
  disable(true);playing?.pause();cancelled=false;
  $("meter").hidden=$("stop").hidden=false;
  $("stop").textContent="Stop comparison";
  try{
    results=[await trial("0"),await trial("1")];
    stamp=results[1].modulation+" · "+$("snr").value+" dB · "+$("offset").value+" Hz · "+results[1].baud/1000+" ksym/s";
    showResults();statusText("Comparison complete");
  }catch(e){statusText(e.message,true)}
  finally{disable(false);$("meter").hidden=$("stop").hidden=true}
};
async function startBrowserLab(){
  disable(true);
  try{
    campus=new Image();
    campus.src="data:image/jpeg;base64,"+campusData;
    await campus.decode();
    reset();showResults();disable(false);
  }catch(e){statusText(e.message,true)}
}
startBrowserLab();
