let call=null;
function voicePanel(){
  $("display").innerHTML='<section class="guide"><div class="row"><h2>Decoded voice</h2><span class="tag" id="air">Ready</span></div><p>Local loopback · 8 kHz mono · 64 kb/s</p><canvas id="scope" width="960" height="145" aria-label="Decoded speech waveform"></canvas><div class="stats"><div><small>Decoded frames</small><b id="decoded">0 / 0</b></div><div><small>CRC or sync losses</small><b id="lost">0</b></div><div><small>Late or skipped</small><b id="late">0</b></div><div><small>Frame airtime</small><b id="duration">—</b></div></div><p>Each packet carries 32 ms of speech. Change noise or modulation while listening. Damaged and late frames play as silence.</p></section>';
}
function stopVoice(){
  const c=call;
  if(!c)return;
  call=null;
  clearInterval(c.timer);
  c.stream?.getTracks().forEach(track=>track.stop());
  c.input?.disconnect();
  c.ctx.close();
  $("voiceSource").disabled=false;
  $("run").textContent="Start voice";
  $("air").textContent="Stopped";
}
window.addEventListener("pagehide",stopVoice);
function drawWave(bytes){
  const ctx=$("scope").getContext("2d");
  ctx.clearRect(0,0,960,145);
  ctx.beginPath();
  ctx.strokeStyle="#087669";
  ctx.lineWidth=3;
  bytes.forEach((x,i)=>ctx.lineTo(i*960/255,72+(x-128)*.55));
  ctx.stroke();
}
async function sendFrame(c,bytes){
  if(c!==call)return;
  const seq=c.seq++;
  const when=c.start+seq*.032;
  if(c.pending>=3 || when<c.ctx.currentTime){
    $("late").textContent=++c.late;
    return;
  }
  c.pending++;
  try{
    const r=await api("voice",{seq,pcm:btoa(String.fromCharCode(...bytes)),snr:$("snr").value,
      offset:$("offset").value,coding:$("voiceCoding").value,rate:$("rate").value,
      baud:Number($("gross").value)*1000/widthBits(),modulation:$("mod").value});
    if(c!==call)return;
    $("duration").textContent=r.ms.toFixed(2)+" ms";
    if(r.overload)throw Error("Frame exceeds 32 ms. Increase the raw data rate or reduce redundancy.");
    if(when<c.ctx.currentTime){$("late").textContent=++c.late;return}
    const decoded=Uint8Array.from(atob(r.pcm),x=>x.charCodeAt(0));
    drawWave(decoded);
    if(r.ok)c.good++;else c.lost++;
    $("decoded").textContent=c.good+" / "+(c.good+c.lost);
    $("lost").textContent=c.lost;
    const buffer=c.ctx.createBuffer(1,256,8000);
    buffer.getChannelData(0).set(Float32Array.from(decoded,x=>(x-128)/128));
    const source=c.ctx.createBufferSource();
    source.buffer=buffer;
    source.connect(c.ctx.destination);
    source.start(when);
  }catch(e){
    if(c===call){stopVoice();statusText(e.message,true)}
  }finally{c.pending--}
}
async function toggleVoice(){
  if(call)return stopVoice();
  playing?.pause();
  statusText("");
  voicePanel();
  const c=call={ctx:new AudioContext(),seq:0,good:0,lost:0,late:0,pending:0};
  $("voiceSource").disabled=true;
  $("run").textContent="Stop voice";
  $("air").textContent="Starting";
  try{
    await c.ctx.resume();
    if(call!==c)return;
    if($("voiceSource").value==="Microphone"){
      await c.ctx.audioWorklet.addModule("input.js");
      if(call!==c)return;
      const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true}});
      if(call!==c){stream.getTracks().forEach(t=>t.stop());return}
      c.stream=stream;
      c.input=new AudioWorkletNode(c.ctx,"speech-input");
      c.input.port.onmessage=e=>{
        if(!c.start)c.start=c.ctx.currentTime+.18;
        sendFrame(c,e.data);
      };
      c.ctx.createMediaStreamSource(stream).connect(c.input);
      c.input.connect(c.ctx.destination);
    }else{
      const pcm=Uint8Array.from(atob(sample.audio).slice(-40000),x=>x.charCodeAt(0));
      c.start=c.ctx.currentTime+.18;
      c.timer=setInterval(()=>{
        if(c.ctx.currentTime>c.start+c.seq*.032+.3){
          const skipped=Math.ceil((c.ctx.currentTime-c.start)/.032)-c.seq;
          c.late+=skipped;c.seq+=skipped;
        }
        while(c.start+c.seq*.032<c.ctx.currentTime+.19){
          const bytes=Uint8Array.from({length:256},(_,i)=>pcm[(c.seq*256+i)%pcm.length]);
          sendFrame(c,bytes);
        }
      },16);
    }
    $("air").textContent="Streaming";
  }catch(e){if(call===c){stopVoice();statusText(e.message,true)}}
}
