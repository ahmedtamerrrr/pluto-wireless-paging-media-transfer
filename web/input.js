class SpeechInput extends AudioWorkletProcessor {
  constructor(){
    super();
    this.bytes=new Uint8Array(256);
    this.i=this.acc=this.n=this.phase=0;
  }
  process(inputs){
    const channel=inputs[0][0];
    if(channel)for(const x of channel){
      this.acc+=x;
      this.n++;
      this.phase+=8000;
      if(this.phase>=sampleRate){
        this.phase-=sampleRate;
        this.bytes[this.i++]=Math.max(0,Math.min(255,Math.round(128+128*this.acc/this.n)));
        this.acc=this.n=0;
        if(this.i===256){
          this.port.postMessage(this.bytes);
          this.i=0;
        }
      }
    }
    return true;
  }
}
registerProcessor("speech-input",SpeechInput);
