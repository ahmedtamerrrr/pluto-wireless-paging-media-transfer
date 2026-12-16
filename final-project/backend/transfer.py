"""Software link for Teams 1-5. Run python transfer.py from the project folder."""
import argparse
from dataclasses import dataclass
import socket
import struct
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from functions.modulation.waveforms import Profile, mask
import functions.media.media as media
import functions.channel_encoding.encoder as encoder
import functions.channel_decoding.decoder as decoder
import functions.paging.paging as paging
from functions.packet_handling.packets import HEADER, Header, Receiver, Type, build_packet, parse_packet
from functions.modulation import bpsk_modem as modem

CODED = "convolutional"
HEADER_BITS = 2 * ((HEADER.size + 4) * 8 + 2)  # CRC-32 and two tail bits
SIZE = struct.Struct("!I")


def packet_bits(raw, profile=Profile()):
    header, payload = parse_packet(raw)
    bits = encoder.encode_packet(raw[:HEADER.size], CODED)
    if payload:
        if header.mode:
            coded = encoder.encode_packet(payload, CODED)
            bits.extend(np.asarray(coded)[mask(len(coded), profile.rate)].tolist())
        else:
            bits.extend(encoder.bytes_to_bits(encoder.encode_packet(payload)))
    return bits


def modulate_packet(raw, profile=Profile()):
    return profile.modulate(packet_bits(raw, profile), HEADER_BITS)


@dataclass
class Frame:
    bits: np.ndarray
    packet: bytes | None
    error: str = ""


def inspect_frame(samples, profile=Profile()):
    result = profile.demodulate(samples, HEADER_BITS)
    if not result.found or len(result.bits) < HEADER_BITS:
        return Frame(result.bits, None, "Incomplete frame")
    checked = decoder.verify_and_flag_packet(result.bits[:HEADER_BITS].tolist(), CODED)
    if not checked.crc_valid:
        return Frame(result.bits, None, "Header CRC failed")
    header = Header(*HEADER.unpack(checked.payload))
    try:
        header.validate()
    except ValueError:
        return Frame(result.bits, None, "Invalid header")
    if not header.length:
        return Frame(result.bits, checked.payload)
    count = (header.length + 4) * 8
    if header.mode:
        keep = mask(2 * (count + 2), profile.rate)
        count = int(keep.sum())
    bits = result.bits[HEADER_BITS:HEADER_BITS + count]
    if len(bits) != count:
        return Frame(result.bits, None, "Incomplete payload")
    if header.mode:
        full = np.full(len(keep), -1, dtype=np.int8)
        full[keep] = bits
        body = decoder.verify_and_flag_packet(full.tolist(), CODED)
    else:
        body = decoder.verify_and_flag_packet(modem.bits_to_bytes(bits))
    error = "" if body.crc_valid else "Payload CRC failed"
    return Frame(result.bits, checked.payload + body.payload, error)


def decode_packet(samples):
    frame = inspect_frame(samples)
    if frame.error:
        raise ValueError(frame.error)
    return frame.packet


def read_exact(sock, size):
    data = bytearray()
    while len(data) < size:
        block = sock.recv(size - len(data))
        if not block:
            raise EOFError("Peer closed the sample stream")
        data.extend(block)
    return data


class SampleLink:
    """One length-prefixed complex64 waveform per TCP message."""
    def __init__(self, sock, channel=None, observe=None, profile=Profile(), image_count=64):
        self.profile = profile
        self.image_count = image_count
        self.observe = observe
        self.sock = sock
        self.channel = channel
        self.samples_sent = 0

    def send(self, raw):
        samples = modulate_packet(raw, self.profile)
        if self.channel is not None:
            samples = self.channel(samples, self.profile.fs)
        data = np.asarray(samples, dtype="<c8").tobytes()
        self.sock.settimeout(30)
        self.sock.sendall(SIZE.pack(len(data)) + data)
        self.samples_sent += len(samples)

    def recv(self, timeout_s):
        self.sock.settimeout(timeout_s)
        try:
            first = getattr(self, "prefix", b"") or self.sock.recv(4)
            self.prefix = b""
        except socket.timeout:
            return None
        if not first:
            raise EOFError("Peer closed the sample stream")
        size, = SIZE.unpack(first + read_exact(self.sock, 4 - len(first)))
        if not 0 < size <= 8_000_000 or size % 8:
            raise ValueError("Invalid sample buffer size")
        samples = np.frombuffer(read_exact(self.sock, size), dtype="<c8")
        frame = inspect_frame(samples, self.profile)
        if self.observe:
            self.observe(frame, len(samples))
        return None if frame.error else frame.packet


def receive(link, user=2):
    pager = paging.ReceiverPager(user, link)
    receiver = Receiver(user)
    session = None
    while True:
        try:
            raw = link.recv(30)
        except EOFError:
            break
        if raw is None:
            continue
        h, payload = parse_packet(raw)
        if h.kind == Type.PAGE:
            if session is None or session == (h.source, h.session):
                if pager.handle_packet_bytes(raw):
                    session = h.source, h.session
                    receiver.authorize(*session)
            continue
        if session != (h.source, h.session) or h.destination != user:
            continue
        if h.kind == Type.END:
            break
        if h.kind in (Type.IMAGE, Type.AUDIO):
            expected = link.image_count if h.kind == Type.IMAGE else 157
            size = 64 if h.kind == Type.AUDIO and h.sequence == 156 else 256
            if h.total == expected and len(payload) == size:
                receiver.receive(raw)
    if session is None:
        raise RuntimeError("No valid page received")
    receiver.close(*session)
    def chunks(kind):
        group = receiver.groups.get((*session, kind))
        return group[2] if group else {}
    return chunks(Type.IMAGE), chunks(Type.AUDIO)


def transmit(link, tiles, audio, mode, channel=None, session_id=None):
    result = paging.SenderPager(1, link).page(2, session_id)
    if not result.success:
        raise RuntimeError(result.reason)
    print("READY received for session", result.session_id, flush=True)
    original_channel = link.channel
    if channel is not None:
        link.channel = channel
    start = link.samples_sent
    for kind, parts in [(Type.IMAGE, tiles), (Type.AUDIO, audio)]:
        for index, payload in parts.items():
            link.send(build_packet(kind, 1, 2, result.session_id, index, len(parts), payload, mode))
    link.channel = original_channel
    airtime = (link.samples_sent - start) / link.profile.fs
    link.send(build_packet(Type.END, 1, 2, result.session_id, 0, 1, mode=1))
    return airtime


def local_transfer(tiles, audio, mode, channel=None, observe=None, session_id=None, profile=Profile()):
    with socket.socket() as listener, ThreadPoolExecutor(1) as pool:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        with socket.create_connection(listener.getsockname(), timeout=30) as tx:
            rx, _ = listener.accept()
            with rx:
                future = pool.submit(receive, SampleLink(rx, observe=observe, profile=profile, image_count=len(tiles)))
                airtime = transmit(SampleLink(tx, profile=profile), tiles, audio, mode, channel, session_id)
                tx.shutdown(socket.SHUT_WR)
                pictures, speech = future.result()
    return pictures, speech, airtime


def demo(image, pcm, mode, output):
    tiles = media.split_image(image)
    audio = media.split_audio(pcm)
    pictures, speech, airtime = local_transfer(tiles, audio, mode)
    save_media(output, pictures, speech)
    print(f"{output}: {len(pictures)}/64 tiles, {len(speech)}/157 audio chunks, {airtime:.3f} s waveform")
    if pictures != tiles or speech != audio:
        raise RuntimeError("Clean transfer mismatch")


def save_media(output, pictures, speech):
    output.mkdir(parents=True, exist_ok=True)
    media.rebuild_image(pictures).save(output / "received.png")
    media.save_wav(output / "received.wav", media.rebuild_audio(speech))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path, default=Path("myphoto.jpeg"))
    parser.add_argument("--audio", type=Path)
    role = parser.add_mutually_exclusive_group()
    role.add_argument("--listen", metavar="LOCAL_IP", help="Receive one transfer on this interface")
    role.add_argument("--send", metavar="RECEIVER_IP", help="Send one transfer to this address")
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--mode", choices=["uncoded", "coded"], default="coded")
    args = parser.parse_args()
    if args.listen:
        with socket.socket() as server:
            server.bind((args.listen, args.port))
            server.listen(1)
            print("Listening on", server.getsockname(), flush=True)
            peer, address = server.accept()
            with peer:
                pictures, speech = receive(SampleLink(peer))
        save_media(Path("output/receiver"), pictures, speech)
        print(f"From {address}: {len(pictures)}/64 tiles, {len(speech)}/157 audio chunks")
        return
    if args.audio:
        pcm = media.read_wav(args.audio)
    else:
        print("Using a five-second test tone. Supply --audio voice.wav for speech.")
        time = np.arange(media.AUDIO_SAMPLES) / media.SAMPLE_RATE
        pcm = np.rint(128 + 60 * np.sin(2 * np.pi * 440 * time)).astype(np.uint8).tobytes()
    if args.send:
        tiles, audio = media.split_image(args.image), media.split_audio(pcm)
        with socket.create_connection((args.send, args.port), timeout=30) as sock:
            airtime = transmit(SampleLink(sock), tiles, audio, int(args.mode == "coded"))
        print(f"Sent {args.mode} media, waveform airtime {airtime:.3f} s")
        return
    for mode, name in enumerate(("uncoded", "coded")):
        demo(args.image, pcm, mode, Path("output") / name)


if __name__ == "__main__":
    main()
