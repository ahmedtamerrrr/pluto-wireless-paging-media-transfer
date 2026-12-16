const $ = id => document.getElementById(id);
const tabs = [...document.querySelectorAll("nav button")];
let role = "simulate", playing, sample, image, pcm, results, busy = false;
let originalPhoto;
let stamp = $("stamp").textContent;
const png = bytes => "data:image/png;base64," + bytes;
const wav = bytes => "data:audio/wav;base64," + bytes;
const statusText = (text, error=false) => {
  $("status").textContent = text;
  $("status").classList.toggle("error",error);
};
async function api(path, data) {
  const res = await fetch("/"+path, data ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)} : {});
  if(!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw Error(detail.error || "Could not complete request. Check the Pluto Lab window.");
  }
  return res.json();
}
function player(container, src, label) {
  container.innerHTML = '<button aria-label="Play '+label+'">▶</button><canvas width="660" height="80" title="Click to seek"></canvas><span>0:05</span>';
  const [button, canvas, time] = container.children;
  const audio = new Audio(wav(src));
  const ctx = canvas.getContext("2d");
  const raw = atob(src).slice(-40000);
  const peaks = Array.from({length:100},(_,i)=>{
    let peak = 0;
    for(let j=i*400;j<(i+1)*400;j++) peak=Math.max(peak,Math.abs(raw.charCodeAt(j)-128));
    return peak;
  });
  function draw(){
    ctx.clearRect(0,0,660,80);
    ctx.fillStyle=getComputedStyle(container).color;
    peaks.forEach((p,i)=>{
      ctx.globalAlpha=i<audio.currentTime*20 ? 1 : .53;
      const h=Math.max(4,76*Math.sqrt(p/128));
      ctx.fillRect(i*6.6,40-h/2,4,h);
    });
    time.textContent="0:0"+Math.ceil(5-audio.currentTime);
  }
  canvas.onclick=e=>{ audio.currentTime=5*e.offsetX/canvas.clientWidth; };
  button.onclick=async()=>{
    if(!audio.paused) return audio.pause();
    playing?.pause();
    playing=audio;
    try {await audio.play()} catch(e){statusText(e.message,true)}
  };
  audio.onplay=()=>{button.textContent="Ⅱ";button.setAttribute("aria-label","Pause "+label)};
  audio.onpause=()=>{button.textContent="▶";button.setAttribute("aria-label","Play "+label)};
  audio.ontimeupdate=draw;
  audio.onended=()=>{audio.currentTime=0;draw()};
  draw();
}
function card(item, title, badge, kind) {
  const node=document.createElement("article");
  node.className=kind;
  const stat=(name,value)=>'<div><small>'+name+'</small><b>'+value+'</b></div>';
  const row=(name,value)=>'<div class="row"><span>'+name+'</span><b>'+value+'</b></div>';
  node.innerHTML='<div class="row"><h2>'+title+'</h2><span class="badge">'+badge+'</span></div>'+
    '<img class="picture" alt="'+title+' reconstruction"><div class="player"></div>'+
    '<div class="stats">'+stat("Image packets",item.tiles+" / "+item.total)+stat("Speech lost",item.missing+" ms")+
    (kind==="received"?"":stat("Useful rate",(item.useful_rate_bps/1000).toFixed(1)+" kb/s")+stat("Airtime",item.media_airtime_s.toFixed(2)+" s"))+'</div>';
  node.querySelector("img").src=png(item.image);
  if(kind!=="received"){
    node.innerHTML+='<details><summary>Packet details</summary>'+
      row("Delivered",item.packets_delivered+" / "+(item.total+157))+
      row("Packet error rate",(item.packet_error_rate*100).toFixed(1)+"%")+
      row("Payload BER",item.ber===null?"Unavailable":item.ber.toExponential(2))+
      row("CRC failures",item.crc_failures)+'</details>';
  }
  node.insertAdjacentHTML("beforeend",'<details><summary>Save media</summary><div class="row"><a download="'+kind+'.png">Picture</a><a download="'+kind+'.wav">Speech</a></div></details>');
  const links=node.querySelectorAll("a");
  links[0].href=png(item.image);
  links[1].href=wav(item.audio);
  const picture=node.querySelector("img");
  zoomable(picture,title);
  picture.insertAdjacentHTML("afterend",'<div class="caption">'+item.width+' × '+item.height+' · '+(item.color?"RGB":"Grayscale")+'</div>');
  $("display").append(node);
  player(node.querySelector(".player"),item.audio,title+" speech");
}
function showResults(){
  playing?.pause();
  $("display").replaceChildren();
  $("stamp").textContent=stamp;
  card(results[0],"Uncoded","Rate 1","uncoded");
  card(results[1],"Coded","Rate "+results[1].rate,"coded");
  $("display").insertAdjacentHTML("beforeend",'<p class="note">Missing color channels turn gray or tinted. Lost speech becomes silence. Useful rate counts only successfully recovered media.</p>');
}
function switchView(next){
  if (!["simulate","rf"].includes(next)) return;
  playing?.pause();
  role=next;
  const rf=role==="rf";
  tabs.forEach(t=>t.setAttribute("aria-pressed",String(t.dataset.role===role)));
  $("title").textContent=rf?"1 SDR Test":"Channel simulation";
  $("intro").textContent=rf?"Send a packet through the Pluto’s RF ports and inspect the measured result.":"Compare the same picture and speech with and without error correction.";
  $("stamp").hidden=rf;
  $("simulation").hidden=rf;
  $("rf-test").hidden=!rf;
  updateRates();
}
tabs.forEach(t=>t.onclick=()=>switchView(t.dataset.role));
$("snr").oninput=()=>{$("db").textContent=$("snr").value+" dB"};
function disable(value){
  busy=value;
  $("radio").disabled=$("controls").disabled=$("run").disabled=value;
  tabs.forEach(t=>t.disabled=value);
}
function zoomable(img,title){
  img.tabIndex=0;
  img.title="Enlarge "+title;
  img.onclick=()=>{
    $("expanded").src=img.src;
    $("zoomTitle").textContent=title+" · "+img.naturalWidth+" × "+img.naturalHeight+" px";
    $("zoom").showModal();
  };
  img.onkeydown=e=>{if(e.key==="Enter") img.click()};
}
$("closeZoom").onclick=()=>$("zoom").close();
zoomable($("thumb"),"Transmitted picture");
const widthBits=()=>({"BPSK":1,"QPSK":2,"16-QAM":4,"64-QAM":6}[$("mod").value]);
function rates(){
  const old=$("gross").selectedIndex;
  $("gross").replaceChildren();
  for(const baud of [50,100,150,200,250]){
    const gross=baud*widthBits();
    $("gross").append(new Option(gross+" kb/s",gross));
  }
  $("gross").selectedIndex=old<0?1:old;
  updateRates();
}
function updateRates(){
  $("gross").options[0].disabled=role==="rf";
  if(role==="rf" && $("gross").selectedIndex===0) $("gross").selectedIndex=1;
  const gross=Number($("gross").value);
  const [a,b]=$("rate").value.split("/").map(Number);
  $("symbols").textContent=(gross/widthBits())+" ksym/s · "+widthBits()+" bits/symbol";
  $("net").textContent=(gross*a/b).toLocaleString("en",{maximumFractionDigits:1})+" kb/s before overhead";
}
$("mod").onchange=rates;
for(const key of ["rate","gross"]) $(key).onchange=updateRates;
rates();
function prepare(){
  const color=$("format").value==="Color";
  const w=originalPhoto.width, h=originalPhoto.height;
  const scale=Math.min(1,Number($("edge").value)/Math.max(w,h));
  const canvas=document.createElement("canvas");
  const width=canvas.width=Math.max(1,Math.round(w*scale));
  const height=canvas.height=Math.max(1,Math.round(h*scale));
  const ctx=canvas.getContext("2d");
  ctx.imageSmoothingQuality="high";
  if(!color)ctx.filter="grayscale(1)";
  ctx.drawImage(originalPhoto,0,0,width,height);
  $("thumb").src=canvas.toDataURL();
  image={image:$("thumb").src.split(",")[1],width,height,color};
  const count=Math.ceil(width/16)*Math.ceil(height/16)*(color?3:1);
  $("dimensions").textContent=width+" × "+height+" px";
  $("cost").textContent=count+" image packets · "+(count/4).toFixed(1)+" KiB + speech";
}
$("edge").onchange=$("format").onchange=prepare;
let campus;
function reset(){
  playing?.pause();
  image=pcm=null;
  originalPhoto=campus;
  prepare();
  $("photoName").textContent="Campus photo";
  $("audioName").textContent="Speech";
  player($("original"),sample.audio,"source speech");
}
$("original").className="player";
$("reset").onclick=reset;
async function audioInput(blob,name){
  const ctx=new OfflineAudioContext(1,40000,8000);
  const input=ctx.createBufferSource();
  input.buffer=await ctx.decodeAudioData(await blob.arrayBuffer());
  input.connect(ctx.destination);
  input.start();
  const samples=(await ctx.startRendering()).getChannelData(0);
  const bytes=Uint8Array.from(samples,x=>Math.max(0,Math.min(255,Math.round(128+x*128))));
  const binary=String.fromCharCode(...bytes);
  pcm=btoa(binary);
  $("audioName").textContent=name;
  player($("original"),btoa(atob(sample.audio).slice(0,44)+binary),"source speech");
}
for(const key of ["photo","audio"]){
  $(key+"Btn").onclick=()=>$(key).click();
  $(key).onchange=async e=>{
    const file=e.target.files[0];
    if(!file)return;
    e.target.value="";
    disable(true);
    playing?.pause();
    try {
      if(file.size>25000000)throw Error("Choose a file under 25 MB.");
      if(key==="photo"){
        originalPhoto=await createImageBitmap(file);
        prepare();
        $("photoName").textContent=file.name;
      }else await audioInput(file,file.name);
      statusText(key==="audio"?"Speech trimmed or padded to 5 seconds.":"Picture ready.");
    }catch(e){statusText(e.message,true)}finally{disable(false)}
  };
}
$("record").onclick=async()=>{
  let stream;
  disable(true);
  playing?.pause();
  try{
    stream=await navigator.mediaDevices.getUserMedia({audio:true});
    const recorder=new MediaRecorder(stream);
    const parts=[];
    recorder.ondataavailable=e=>parts.push(e.data);
    const finished=new Promise((resolve,reject)=>{recorder.onstop=resolve;recorder.onerror=reject});
    recorder.start();
    statusText("Recording for 5 seconds…");
    setTimeout(()=>recorder.stop(),5000);
    await finished;
    await audioInput(new Blob(parts,{type:recorder.mimeType}),"Recording");
    statusText("Recording ready.");
  }catch(e){statusText("Recording unavailable. Check microphone access or upload audio.",true)}
  finally{stream?.getTracks().forEach(t=>t.stop());disable(false)}
};
$("stop").onclick=()=>api("stop",{}).catch(e=>statusText(e.message,true));
async function poll(){
  try{
    let state;
    do{
      await new Promise(resolve=>setTimeout(resolve,400));
      state=await api("state");
      $("stop").textContent="Stop comparison";
      $("stop").hidden=!state.busy;
      $("meter").hidden=!state.busy;
      $("meter").value=state.percent;
      statusText(state.message);
    }while(state.busy);
    if(state.error)throw Error(state.error);
      results=state.result;
      stamp=state.message+" · "+results[1].modulation+" · "+results[1].baud/1000+" ksym/s";
      showResults();
  }catch(e){statusText(e.message,true)}
  finally{disable(false);$("meter").hidden=$("stop").hidden=true}
}
$("run").onclick=async()=>{
  if(busy)return;
  disable(true);
  playing?.pause();
  statusText("Preparing…");
  try{
    await api("start",{role,...image,pcm,modulation:$("mod").value,rate:$("rate").value,baud:Number($("gross").value)*1000/widthBits(),snr:$("snr").value,offset:$("offset").value});
    await poll();
  }catch(e){disable(false);statusText(e.message,true)}
};
async function init(){
  disable(true);
  try{
    [sample,results,campus]=await Promise.all([api("source"),api("color.json"),fetch("/campus.jpg").then(r=>r.blob()).then(b=>createImageBitmap(b))]);
    reset();
    showResults();
    const state=await api("state");
    if(state.busy){switchView(state.role);await poll()}
    else disable(false);
  }catch(e){statusText("Start run_simulation.py and open the address it prints. "+e.message,true)}
}
init();
