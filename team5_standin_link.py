"""STAND-IN radio chain for Team 5 testing. Replace with the real Team 2 / Team 3 code.

Packet (Team 4 bytes) -> CRC-32 -> [rate-1/2 K=7 convolutional code] -> BPSK
-> complex AWGN at Es/N0 = SNR (one sample per symbol) -> soft Viterbi -> CRC check.

Header (16 bytes) is always rate 1/2, as the brief requires. Payload + CRC is
uncoded or rate 1/2 depending on the mode. Generator polynomials 133/171 (octal),
the standard K=7 code. Viterbi runs on many packets at once with numpy.
"""
import zlib
from dataclasses import dataclass

import numpy as np

SYMBOL_RATE = 100_000
HEADER_BYTES = 16
K = 7
STATES = 1 << (K - 1)
G = (0o133, 0o171)


@dataclass
class LinkResult:
    rx_packet: bytes          # header + payload after decoding (CRC removed)
    crc_ok: bool
    airtime_s: float
    raw_bit_errors: int       # channel bit errors before decoding (hard decisions)
    raw_bits: int


def _parity(x):
    return bin(x).count("1") & 1


# Trellis. State = previous 6 input bits, newest in the top bit.
_OUT = np.zeros((STATES, 2, 2), dtype=np.int8)        # [state, input] -> 2 code bits
for s in range(STATES):
    for u in range(2):
        reg = (u << (K - 1)) | s
        _OUT[s, u] = [_parity(reg & g) for g in G]
# For each next state ns: input u = top bit, predecessor s = ((ns & 31) << 1) | b
_NS = np.arange(STATES)
_PREV = np.stack([((_NS & 31) << 1) | b for b in (0, 1)], axis=1)      # (64, 2)
_U = _NS >> (K - 2)
_SIGN = 1.0 - 2.0 * _OUT[_PREV, _U[:, None]]                            # (64, 2, 2)


def conv_encode(bits):
    """bits: (N,) 0/1. Adds 6 tail zeros. Returns (2*(N+6),) code bits."""
    bits = np.concatenate([bits, np.zeros(K - 1, dtype=np.uint8)])
    out = np.empty((bits.size, 2), dtype=np.uint8)
    s = 0
    for i, u in enumerate(bits):
        out[i] = _OUT[s, u]
        s = ((u << (K - 1)) | s) >> 1
    return out.ravel()


def viterbi_decode(soft):
    """soft: (B, 2*L) received values (+1 means bit 0). Returns (B, L-6) decoded bits."""
    batch, n = soft.shape
    steps = n // 2
    r = soft.reshape(batch, steps, 2)
    metric = np.full((batch, STATES), -1e18)
    metric[:, 0] = 0.0
    decisions = np.empty((steps, batch, STATES), dtype=np.uint8)
    for t in range(steps):
        branch = r[:, t, None, None, 0] * _SIGN[None, :, :, 0] + r[:, t, None, None, 1] * _SIGN[None, :, :, 1]
        cand = metric[:, _PREV] + branch                    # (B, 64, 2)
        choice = cand[:, :, 1] > cand[:, :, 0]
        decisions[t] = choice
        metric = np.where(choice, cand[:, :, 1], cand[:, :, 0])
    state = np.zeros(batch, dtype=np.int64)                # tail forces state 0
    bits = np.empty((batch, steps), dtype=np.uint8)
    rows = np.arange(batch)
    for t in range(steps - 1, -1, -1):
        bits[:, t] = state >> (K - 2)
        state = _PREV[state, decisions[t, rows, state]]
    return bits[:, :steps - (K - 1)]


def _to_bits(data):
    return np.unpackbits(np.frombuffer(bytes(data), dtype=np.uint8))


def airtime(payload_len, mode, preamble=64):
    header = 2 * (8 * HEADER_BYTES + K - 1)
    body = 8 * (payload_len + 4)
    if mode == "conv":
        body = 2 * (body + K - 1)
    return (preamble + header + body) / SYMBOL_RATE


def link(packets, snr_db, mode, rng):
    """Send a list of Team 4 packets through the stand-in chain. Returns list[LinkResult]."""
    sigma = np.sqrt(1 / (2 * 10 ** (snr_db / 10)))
    results = [None] * len(packets)
    # Group by length so equal-length packets decode together.
    groups = {}
    for i, p in enumerate(packets):
        groups.setdefault(len(p), []).append(i)
    for length, idx in groups.items():
        tx_head, tx_body = [], []
        for i in idx:
            p = packets[i]
            body = p[HEADER_BYTES:] + zlib.crc32(p).to_bytes(4, "big")
            tx_head.append(conv_encode(_to_bits(p[:HEADER_BYTES])))
            body_bits = _to_bits(body)
            tx_body.append(conv_encode(body_bits) if mode == "conv" else body_bits)
        coded = np.concatenate([np.array(tx_head), np.array(tx_body)], axis=1)
        sym = 1.0 - 2.0 * coded
        noise = rng.standard_normal(sym.shape) + 1j * rng.standard_normal(sym.shape)
        rx = (sym + sigma * noise).real                     # BPSK uses the I branch
        raw_err = ((rx < 0) != coded.astype(bool)).sum(axis=1)
        nh = tx_head[0].size
        head = viterbi_decode(rx[:, :nh])
        body = viterbi_decode(rx[:, nh:]) if mode == "conv" else (rx[:, nh:] < 0).astype(np.uint8)
        for j, i in enumerate(idx):
            data = np.packbits(np.concatenate([head[j], body[j]])).tobytes()
            pkt, crc = data[:-4], data[-4:]
            results[i] = LinkResult(pkt, zlib.crc32(pkt).to_bytes(4, "big") == crc,
                                    airtime(length - HEADER_BYTES, mode),
                                    int(raw_err[j]), coded.shape[1])
    return results


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    bits = rng.integers(0, 2, 100).astype(np.uint8)
    coded = conv_encode(bits)
    flipped = 1.0 - 2.0 * coded
    flipped[[5, 40, 90, 150]] *= -1                         # four spread-out errors
    assert np.array_equal(viterbi_decode(flipped[None])[0], bits)
    print("PASS: Viterbi corrects four spread-out bit errors.")
