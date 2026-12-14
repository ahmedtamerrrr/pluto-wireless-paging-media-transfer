"""One live 32 ms PCM frame through the same modem as the photo comparison."""
import base64
from functools import lru_cache
import numpy as np
import transfer
from waveforms import Profile
from team5_student1 import apply_frequency_offset, add_awgn


@lru_cache(maxsize=256)
def airtime(profile, mode):
    raw = transfer.build_packet(transfer.Type.AUDIO,1,2,42,0,1,bytes(256),mode)
    return len(transfer.modulate_packet(raw,profile))/profile.fs


def process(data):
    profile = Profile(data["modulation"],data["rate"],int(data["baud"]))
    mode = int(data["coding"])
    pcm = base64.b64decode(data["pcm"], validate=True)
    snr, offset = int(data["snr"]), int(data["offset"])
    if len(pcm)!=256 or not -5<=snr<=35 or abs(offset)>10000 or mode not in (0,1):
        raise ValueError("Invalid voice frame")
    seconds = airtime(profile,mode)
    if seconds > .032:
        return {"overload":True,"ms":seconds*1000}
    seq = int(data["seq"])%65535
    raw = transfer.build_packet(transfer.Type.AUDIO,1,2,42,seq,65535,pcm,mode)
    iq = transfer.modulate_packet(raw,profile)
    modem = transfer.modem
    active = (len(iq)-len(modem.RRC)+1)//modem.SPS-2*modem.GUARD_SYMBOLS
    shifted = apply_frequency_offset(iq,offset,profile.fs)
    rx = add_awgn(shifted,snr+10*np.log10(active/len(iq)))
    frame = transfer.inspect_frame(rx,profile)
    ok = not frame.error and frame.packet[:transfer.HEADER.size]==raw[:transfer.HEADER.size]
    audio = frame.packet[transfer.HEADER.size:] if ok else bytes([128])*256
    return {"ms":1000*seconds,"pcm":base64.b64encode(audio).decode(),"ok":ok}
