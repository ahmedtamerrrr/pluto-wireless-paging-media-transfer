"""Bundle a local-only browser voice lab with embedded synthetic speech."""
from pathlib import Path
import base64
import sys

root=Path(__file__).resolve().parent
def read(name):
    return (root/"web"/name).read_text(encoding="utf-8-sig")

page=read("index.html")
top=page[page.index('<fieldset id="radio">'):page.index('<dialog')]
controls=page[page.index('<section id="voiceOptions"'):page.index('<section id="network"')].replace(" hidden","")
controls=controls[:controls.index('<label class="row" for="offset">')]+"""<label class="row">Residual offset<select id="offset"><option>0</option><option value="1">1 Hz</option><option value="5">5 Hz</option><option value="10">10 Hz</option></select></label></section>"""
speech=base64.b64encode((root/"speech.wav").read_bytes()).decode()
engine=read("offline.js").replace("__AUDIO__",speech)
voice=read("voice.js").replace('await api("voice",','localFrame(').replace('"input.js"','workletURL').replace("CRC or sync losses","CRC losses")
rates = "function rates(){"+read("app.js").split("function rates(){")[1].split("function prepare(){")[0]
rates = rates.replace('"coding","voiceCoding"', '"voiceCoding"')
html="""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline' blob:; worker-src blob:; connect-src 'none'">
<title>Pluto Lab · Offline voice</title><style>"""+read('style.css')+"""</style>
<header><div class="wrap bar"><div class="brand">Pluto Lab</div><span class="tag">Offline voice lab</span></div></header>
<main class="wrap"><div class="heading"><div><h1>Live voice</h1><p>Listen to simulated speech packets as you adjust the channel.</p></div></div>"""+top+"""
<div class="layout"><aside>"""+controls+"""<button id="run">Start voice</button><div role="status" id="status"></div></aside><div id="display"></div></div>
<footer>Local symbol simulation · Ideal timing and header reception · No microphone audio is stored or sent off this device.</footer></main>
<script>"""+engine+voice+"""
const workletURL=URL.createObjectURL(new Blob([`"""+read("input.js")+"""`],{type:"text/javascript"}));
const role="voice";
"""+rates+"""
$("snr").oninput=()=>{$("db").textContent=$("snr").value+" dB"};
$("run").onclick=toggleVoice;
voicePanel();
</script></html>"""
Path(sys.argv[1]).write_text(html,encoding="utf8")
