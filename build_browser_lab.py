"""Bundle the two local simulation tabs. No server, peer or hardware access."""
from pathlib import Path
import sys, base64, json
root=Path(__file__).resolve().parent
def read(name):
    return (root/"web"/name).read_text(encoding="utf-8-sig")
def binary(name):
    return base64.b64encode((root/name).read_bytes()).decode()
page=read("index.html").split('<script src=')[0]
page=page.replace('<button data-role="send">Send</button><button data-role="receive">Receive</button>',"")
page=page.replace('Software link','Browser simulation').replace('Example · 16-QAM','Python example · 16-QAM')
page=page.replace('<link rel="stylesheet" href="style.css">','''<meta http-equiv="Content-Security-Policy" content="default-src 'none'; connect-src 'none'; script-src 'unsafe-inline' blob:; worker-src blob:; style-src 'unsafe-inline'; img-src data:; media-src data: blob:"><style>'''+read("style.css")+'</style>')
page=page[:page.index('Frequency offset<select')]+'''Residual offset<select id="offset"><option value="0">0 Hz</option><option value="1">1 Hz</option><option value="5">5 Hz</option><option value="10">10 Hz</option></select></label>
'''+page[page.index('</section>',page.index('Frequency offset<select')):]
page=page.replace("Protected BPSK header · CRC-32","Browser runs use ideal timing and header recovery · CRC-32")
app=read('app.js').split('$("stop").onclick')[0]
app=app[:app.index("async function api(")]+app[app.index("function player("):]
engine=read("offline.js")
engine=engine[engine.index('function crc32'):]
engine=engine.replace("if(ms>32)","if(!data.comparison && ms>32)").replace('  if(!ok)audio.fill(128);','''  let errors=0;
  if(data.comparison)for(let i=0;i<input.length*8;i++)errors+=bits[i]^rx[i];
  if(!ok)audio.fill(128);''').replace('return {ms,ok,pcm','return {ms,ok,errors,pcm')
engine=engine.replace('const bytes=new Uint8Array(260);','const bytes=new Uint8Array(input.length+4);').replace('setUint32(256,','setUint32(input.length,').replace('length:2080','length:bytes.length*8').replace('new Uint8Array(260)','new Uint8Array(bytes.length)').replace('i<2080','i<bits.length').replace('subarray(0,256)','subarray(0,input.length)').replace('getUint32(256)','getUint32(input.length)')
engine=engine.replace("const steps=2082;","").replace("function fec(bits,mask){","function fec(bits,mask){\n  const steps=bits.length+2;").replace("function viterbi(rx,mask){","function viterbi(rx,mask,steps){").replace("viterbi(hard,mask)","viterbi(hard,mask,bits.length+2)").replace("i>=2080","i>=steps-2")
voice=read("voice.js").replace('await api("voice",','localFrame(').replace('"input.js"','workletURL').replace("CRC or sync losses","CRC losses")
data='const workletURL=URL.createObjectURL(new Blob(['+json.dumps(read('input.js'))+'],{type:"text/javascript"}));\n'
data+='const campusData="'+binary("myphoto.jpeg")+'";sample={audio:"'+binary("speech.wav")+'"};results='+read('color.json')+';\n'
Path(sys.argv[1]).write_text(page+'<script>\n'+'\n'.join([app,engine,voice,data,read("browser_lab.js")])+'</script></html>',encoding="utf8")
