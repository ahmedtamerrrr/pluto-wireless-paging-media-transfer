"""Selectable payload waveforms for synchronized software simulations."""
from dataclasses import dataclass
import numpy as np
from functions.modulation import bpsk_modem as modem

WIDTH = {"BPSK": 1, "QPSK": 2, "16-QAM": 4, "64-QAM": 6}
# Keep both termination pairs. Patterns apply to (G7,G5) pairs MSB first.
PATTERN = {"1/2": [1, 1], "2/3": [1, 1, 1, 0], "3/4": [1, 1, 1, 0, 0, 1]}
BLOCK = 16


def mask(length, rate):
    return np.r_[np.resize(PATTERN[rate], length-4), np.ones(4)].astype(bool)


def map_qam(bits, width):
    """Gray-labelled square QAM with unit average energy for uniform bits."""
    k = width // 2
    words = np.pad(bits, (0, -len(bits) % width)).reshape(-1, k)
    gray = words @ (1 << np.arange(k-1, -1, -1))
    index = gray.copy()
    for shift in range(1, k):
        index ^= gray >> shift
    levels = (2*index + 1 - (1 << k)) / np.sqrt(2*((1 << width)-1)/3)
    return levels[::2] + 1j*levels[1::2]


def slice_qam(symbols, width):
    k = width // 2
    axes = np.column_stack((symbols.real, symbols.imag)).ravel()
    scale = np.sqrt(2*((1 << width)-1)/3)
    index = np.clip(np.rint((axes*scale+(1 << k)-1)/2), 0, (1 << k)-1).astype(int)
    gray = index ^ (index >> 1)
    return ((gray[:, None] >> np.arange(k-1, -1, -1)) & 1).astype(np.uint8).ravel()


@dataclass(frozen=True)
class Profile:
    modulation: str = "BPSK"
    rate: str = "1/2"
    baud: int = 100000
    track_pilots: bool = False

    def __post_init__(self):
        if self.modulation not in WIDTH or self.rate not in PATTERN or self.baud not in (50000,100000,150000,200000,250000):
            raise ValueError("Unsupported modulation, coding rate or symbol rate")

    @property
    def fs(self):
        return self.baud * modem.SPS

    def modulate(self, bits, header):
        if self.modulation == "BPSK" or len(bits) == header:
            return modem.modulate(bits)
        data = map_qam(np.asarray(bits[header:]), WIDTH[self.modulation])
        # A known symbol at the start of each block and one final phase reference.
        blocks = np.pad(data, (0, -len(data) % BLOCK)).reshape(-1, BLOCK)
        pilots = np.column_stack((np.ones(len(blocks)), blocks)).ravel()
        guard = np.zeros(modem.GUARD_SYMBOLS)
        symbols = np.r_[guard, modem.PREAMBLE_SYMBOLS, modem.bits_to_symbols(bits[:header]),
                        pilots, 1, guard]
        up = np.zeros(len(symbols)*modem.SPS, complex)
        up[::modem.SPS] = symbols
        iq = np.convolve(up, modem.RRC)
        return (iq * (.7 / np.max(np.abs(iq)))).astype(np.complex64)

    def demodulate(self, iq, header):
        start = modem.GUARD_SYMBOLS + modem.SPAN
        pre = modem.PREAMBLE_SYMBOLS
        count = len(iq)//modem.SPS - 2*modem.GUARD_SYMBOLS - modem.SPAN
        if self.modulation == "BPSK" or count <= len(pre)+header:
            return modem.demodulate(iq)
        # TCP preserves frame boundaries. Estimate CFO from the preamble,
        # then refine across the scattered pilots before hard decisions.
        def matched(x):
            y = np.convolve(x, modem.RRC)
            return y[start*modem.SPS::modem.SPS][:count]
        tone = matched(iq)[:len(pre)] * pre
        peak = np.argmax(np.abs(np.fft.fft(tone, 4096)))
        freq = np.fft.fftfreq(4096)[peak]
        t = np.arange(len(iq))/modem.SPS
        y = matched(iq*np.exp(-2j*np.pi*freq*t))
        pos = len(pre)+header
        refs = np.r_[np.arange(len(pre)), np.arange(pos, len(y), BLOCK+1)]
        known = np.r_[pre, np.ones(len(refs)-len(pre))]
        # Search a small residual frequency interval to avoid phase unwrap errors.
        fft_len = 1 << (len(y)*16-1).bit_length()
        train = np.zeros(len(y), complex)
        train[refs] = y[refs]*known
        radius = int(fft_len*.012)
        bins = np.arange(-radius, radius+1)
        best = bins[np.argmax(np.abs(np.fft.fft(train,fft_len)[bins]))]
        corrected = y*np.exp(-2j*np.pi*best*np.arange(len(y))/fft_len)
        gain = np.mean(corrected[refs]*known)
        if abs(gain) < 1e-9:
            return modem.RxResult(False)
        corrected /= gain
        head = (corrected[len(pre):pos].real < 0).astype(np.uint8)
        if self.track_pilots:
            # Track residual gain and phase using the pilots around each block.
            pilot_positions = np.arange(pos, len(corrected), BLOCK + 1)
            values = corrected[pilot_positions]
            gain_at_symbol = np.interp(np.arange(pos, len(corrected)), pilot_positions, values)
            if np.all(np.abs(gain_at_symbol) > .1):
                corrected[pos:] /= gain_at_symbol
        payload = corrected[pos:-1].reshape(-1, BLOCK+1)[:,1:].ravel()
        return modem.RxResult(True, np.r_[head, slice_qam(payload, WIDTH[self.modulation])])
