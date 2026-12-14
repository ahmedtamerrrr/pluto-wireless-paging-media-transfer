"""Team 4 Student 2: logical packets, before channel coding / after CRC verification."""
import struct
from dataclasses import dataclass
from enum import IntEnum

class Type(IntEnum):
    PAGE=1; READY=2; IMAGE=3; AUDIO=4; END=5

# Proposed wire format: network byte order, zero-based media sequence numbers.
HEADER = struct.Struct('!BHHIHHHB')
MAX_PAYLOAD = 256

@dataclass(frozen=True)
class Header:
    kind: Type
    source: int
    destination: int
    session: int
    sequence: int
    total: int
    length: int
    mode: int

    def validate(self):
        Type(self.kind)
        if self.mode not in (0,1): raise ValueError('Invalid coding mode')
        for value, limit in [(self.source,65535),(self.destination,65535),(self.session,4294967295),(self.sequence,65535),(self.total,65535),(self.length,256)]:
            if not isinstance(value,int) or not 0 <= value <= limit: raise ValueError('Header field out of range')
        if self.kind in (Type.IMAGE,Type.AUDIO):
            if not 0 <= self.sequence < self.total or self.length == 0: raise ValueError('Invalid media sequence or length')

    def pack(self):
        self.validate()
        return HEADER.pack(self.kind,self.source,self.destination,self.session,self.sequence,self.total,self.length,self.mode)

def build_packet(kind, source, destination, session, sequence, total, payload=b'', mode=0):
    payload=bytes(payload)
    return Header(Type(kind),source,destination,session,sequence,total,len(payload),mode).pack()+payload

def parse_packet(raw):
    if len(raw)<HEADER.size: raise ValueError('Truncated header')
    fields=HEADER.unpack_from(raw)
    h=Header(Type(fields[0]),*fields[1:]); h.validate()
    payload=raw[HEADER.size:]
    if len(payload)!=h.length: raise ValueError('Payload length mismatch')
    return h,payload

class Receiver:
    def __init__(self, user_id):
        self.user_id=user_id
        self.active=set(); self.groups={}

    def authorize(self, source, session):
        """Called by Student 1's paging logic after a valid session is established."""
        self.active.add((source,session))

    def receive(self, raw):
        """Accept only logical packets already verified by Team 2 CRC."""
        h,p=parse_packet(raw)
        if h.destination!=self.user_id or (h.source,h.session) not in self.active: return 'rejected session/address'
        if h.kind not in (Type.IMAGE,Type.AUDIO): return 'control packet'
        key=(h.source,h.session,h.kind)
        total,mode,packets=self.groups.setdefault(key,(h.total,h.mode,{}))
        if (total,mode)!=(h.total,h.mode): raise ValueError('Inconsistent group metadata')
        if h.sequence in packets:
            if packets[h.sequence]!=p: raise ValueError('Conflicting duplicate')
            return 'duplicate'
        packets[h.sequence]=p
        return 'accepted'

    def missing(self, source, session, kind, expected_total=None):
        key=(source,session,Type(kind))
        if key not in self.groups:
            if expected_total is None: raise ValueError('Unknown expected total')
            return list(range(expected_total))
        total,_,packets=self.groups[key]
        if expected_total is not None and total!=expected_total: raise ValueError('Unexpected total')
        return [i for i in range(total) if i not in packets]

    def ordered(self, source, session, kind):
        """Return indexed payloads; None preserves missing positions for Team 1."""
        total,_,packets=self.groups[(source,session,Type(kind))]
        return [packets.get(i) for i in range(total)]

    def close(self, source, session):
        self.active.discard((source,session))

def demo():
    r=Receiver(2); r.authorize(1,42)
    def packet(i,kind=Type.IMAGE,session=42,destination=2):
        return build_packet(kind,1,destination,session,i,3,bytes([i])*256)
    for raw in [packet(2),packet(0),packet(2),packet(1,Type.AUDIO),packet(1,session=41),packet(1,destination=3)]:
        print(r.receive(raw))
    assert r.missing(1,42,Type.IMAGE)==[1]
    assert r.missing(1,42,Type.AUDIO)==[0,2]
    assert r.ordered(1,42,Type.IMAGE)[1] is None
    assert r.missing(1,42,Type.AUDIO)==[0,2]
    assert r.missing(1,42,Type.IMAGE)==[1]
    h,p=parse_packet(packet(0)); assert h.length==256 and len(p)==256
    for bad in [packet(0)[:-1],b'']:
        try: parse_packet(bad)
        except ValueError: pass
        else: raise AssertionError('Malformed packet accepted')
    print('Missing IMAGE:',r.missing(1,42,Type.IMAGE))
    print('Missing AUDIO:',r.missing(1,42,Type.AUDIO))
    r.close(1,42); assert r.receive(packet(1))=='rejected session/address'
    print('All demo assertions passed.')

if __name__=='__main__': demo()
