"""
Team 3 - Modulation and synchronization (Pluto Wireless project, GUC)

Student 1 (TX):  bits -> BPSK symbols -> preamble + pulse shaping -> complex I/Q samples
Student 2 (RX):  I/Q -> coarse CFO -> matched filter -> preamble detection ->
                 timing recovery -> fine CFO/phase -> demodulation -> bits

Shared settings (from the project brief, section 5):
    symbol rate 100,000 sym/s, sample rate 1,000,000 samples/s  -> 10 samples/symbol
    BPSK with a shared preamble and pulse shaping (root-raised-cosine)

Bit mapping:  bit 0 -> +1,  bit 1 -> -1   (real axis, Q = 0)

Interface for the other teams:
    iq  = modulate(bits)                     # bits: 0/1 numpy array (from Team 2)
    res = demodulate(iq_rx, num_bits=N)      # res.bits (hard), res.soft (for soft Viterbi)
"""

from dataclasses import dataclass, field
import numpy as np

# ---------------------------------------------------------------- settings ---
FS = 1_000_000          # I/Q sample rate (samples/s)
RS = 100_000            # symbol rate (symbols/s)
SPS = FS // RS          # samples per symbol = 10
BETA = 0.35             # RRC roll-off
SPAN = 8                # RRC length in symbols (total), 81 taps


def _m_sequence(taps=(6, 1), length=63, seed=0b111111):
    """Maximal-length LFSR sequence (x^6 + x + 1). Sharp autocorrelation."""
    n = max(taps)
    state = seed
    out = []
    for _ in range(length):
        out.append(state & 1)
        fb = 0
        for t in taps:
            fb ^= (state >> (n - t)) & 1
        state = (state >> 1) | (fb << (n - 1))
    return np.array(out, dtype=np.uint8)


# Shared preamble: 63-symbol m-sequence + 1 extra symbol = 64 symbols.
PREAMBLE_BITS = np.concatenate([_m_sequence(), [0]]).astype(np.uint8)


def bits_to_symbols(bits):
    bits = np.asarray(bits, dtype=np.uint8)
    return (1.0 - 2.0 * bits).astype(np.float64)       # 0 -> +1, 1 -> -1


PREAMBLE_SYMBOLS = bits_to_symbols(PREAMBLE_BITS)


def rrc_taps(sps=SPS, beta=BETA, span=SPAN):
    """Root-raised-cosine filter taps, unit energy."""
    n = np.arange(-span * sps // 2, span * sps // 2 + 1, dtype=np.float64)
    t = n / sps
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if np.isclose(ti, 0.0):
            h[i] = 1.0 + beta * (4 / np.pi - 1)
        elif beta > 0 and np.isclose(abs(ti), 1 / (4 * beta)):
            h[i] = (beta / np.sqrt(2)) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * beta))
                                         + (1 - 2 / np.pi) * np.cos(np.pi / (4 * beta)))
        else:
            h[i] = (np.sin(np.pi * ti * (1 - beta)) + 4 * beta * ti * np.cos(np.pi * ti * (1 + beta))) \
                   / (np.pi * ti * (1 - (4 * beta * ti) ** 2))
    return h / np.sqrt(np.sum(h ** 2))


RRC = rrc_taps()
FILTER_DELAY = (len(RRC) - 1) // 2          # samples


# ------------------------------------------------------- byte/bit helpers ---
def bytes_to_bits(data: bytes) -> np.ndarray:
    return np.unpackbits(np.frombuffer(bytes(data), dtype=np.uint8))


def bits_to_bytes(bits) -> bytes:
    return np.packbits(np.asarray(bits, dtype=np.uint8)).tobytes()


# ======================================================= STUDENT 1: TX =====
GUARD_SYMBOLS = 8


def modulate(bits, amplitude=0.7, guard_symbols=GUARD_SYMBOLS):
    """
    bits -> complex64 I/Q samples at FS.

    Frame = [guard zeros][64-symbol preamble][data symbols][guard zeros],
    upsampled to SPS and shaped with the RRC filter.
    Output peak is scaled to `amplitude` (<1, safe for the Pluto DAC).
    """
    data_sym = bits_to_symbols(bits)
    guard = np.zeros(guard_symbols)
    symbols = np.concatenate([guard, PREAMBLE_SYMBOLS, data_sym, guard])

    up = np.zeros(len(symbols) * SPS)
    up[::SPS] = symbols
    shaped = np.convolve(up, RRC)               # full convolution (adds filter tail)
    shaped *= amplitude / np.max(np.abs(shaped))
    return shaped.astype(np.complex64)          # BPSK: Q is zero at the TX


# ======================================================= STUDENT 2: RX =====
@dataclass
class RxResult:
    found: bool
    bits: np.ndarray = field(default_factory=lambda: np.zeros(0, np.uint8))
    soft: np.ndarray = field(default_factory=lambda: np.zeros(0))       # +ve -> bit 0
    symbols: np.ndarray = field(default_factory=lambda: np.zeros(0, complex))      # after sync
    raw_symbols: np.ndarray = field(default_factory=lambda: np.zeros(0, complex))  # before CFO/phase fix
    start_sample: float = np.nan       # position of first preamble symbol in rx buffer
    cfo_hz: float = np.nan             # total estimated carrier frequency offset
    detect_metric: float = 0.0         # normalised preamble correlation, 0..1
    evm_db: float = np.nan
    corr: np.ndarray = field(default_factory=lambda: np.zeros(0))


def _coarse_cfo(x, max_cfo=100e3):
    """BPSK squaring: x^2 removes the +-1 modulation, leaving a tone at 2*CFO."""
    sq = x.astype(np.complex128) ** 2
    nfft = int(2 ** np.ceil(np.log2(max(len(sq) * 4, 1 << 14))))
    nfft = min(nfft, 1 << 21)
    spec = np.abs(np.fft.fft(sq, nfft))
    freqs = np.fft.fftfreq(nfft, 1 / FS)
    mask = np.abs(freqs) <= 2 * max_cfo
    k = np.flatnonzero(mask)[np.argmax(spec[mask])]
    # parabolic interpolation of the peak bin
    if 0 < k < nfft - 1:
        a, b, c = spec[k - 1], spec[k], spec[k + 1]
        denom = a - 2 * b + c
        delta = 0.5 * (a - c) / denom if denom != 0 else 0.0
    else:
        delta = 0.0
    return (freqs[k] + delta * FS / nfft) / 2


def _interp(y, t):
    """Linear interpolation of complex y at fractional index t."""
    i = int(np.floor(t))
    f = t - i
    return y[i] * (1 - f) + y[i + 1] * f


def demodulate(rx, num_bits=None, max_cfo=100e3, detect_threshold=0.3,
               timing_loop=True, phase_loop=True):
    """
    Recover bits from received complex I/Q samples (unknown start, unknown CFO/phase).

    num_bits: number of data bits to return. None -> everything until end of buffer.
    """
    rx = np.asarray(rx, dtype=np.complex128)
    n = np.arange(len(rx))

    # 1) coarse frequency offset (squaring + FFT)
    cfo_coarse = _coarse_cfo(rx, max_cfo)
    x = rx * np.exp(-2j * np.pi * cfo_coarse * n / FS)

    # 2) matched filter, remove filter delay so index ~ symbol centre
    y = np.convolve(x, RRC)[FILTER_DELAY:FILTER_DELAY + len(x)]

    # 3) preamble detection: correlate symbol-spaced samples with known preamble
    L = len(PREAMBLE_SYMBOLS)
    tmpl = np.zeros((L - 1) * SPS + 1)
    tmpl[::SPS] = PREAMBLE_SYMBOLS
    if len(y) < len(tmpl) + SPS:
        return RxResult(found=False)
    corr = np.correlate(y, tmpl, mode="valid")              # corr[n] = sum p_k y[n+k*SPS]
    energy = np.convolve(np.abs(y) ** 2, (tmpl != 0).astype(float), mode="valid")
    metric = np.abs(corr) / (np.sqrt(L) * np.sqrt(energy) + 1e-12)
    best = metric.max()
    if best < detect_threshold:
        return RxResult(found=False, detect_metric=float(best), corr=metric, cfo_hz=cfo_coarse)
    # earliest strong peak (handles cyclic Pluto buffers with several frames)
    cand = np.flatnonzero(metric >= max(detect_threshold, 0.8 * best))
    k0 = cand[0]
    k0 = k0 + np.argmax(metric[k0:k0 + SPS])
    # fractional refinement (parabolic)
    if 0 < k0 < len(metric) - 1:
        a, b, c = metric[k0 - 1], metric[k0], metric[k0 + 1]
        d = a - 2 * b + c
        frac = 0.5 * (a - c) / d if d != 0 else 0.0
    else:
        frac = 0.0
    t0 = k0 + float(np.clip(frac, -0.5, 0.5))

    # 4) symbol timing: Gardner TED loop (tracks sample-clock drift between Plutos)
    max_syms = int((len(y) - 2 - t0) // SPS)
    n_syms = L + (int(np.ceil(num_bits)) if num_bits is not None else max_syms - L)
    n_syms = min(n_syms, max_syms)
    if n_syms <= L:
        return RxResult(found=False, detect_metric=float(best), corr=metric)

    syms = np.empty(n_syms, dtype=np.complex128)
    t = t0
    step = float(SPS)
    prev = None
    kp, ki = 0.008, 0.00004              # PI loop gains (in samples per unit error)
    integ = 0.0
    for k in range(n_syms):
        cur = _interp(y, t)
        syms[k] = cur
        if timing_loop and prev is not None and k > 1:
            mid = _interp(y, t - step / 2)
            e = np.real(np.conj(mid) * (prev - cur)) / (np.abs(cur) ** 2 + np.abs(prev) ** 2 + 1e-12)
            integ += ki * e
            adj = kp * e + integ
        else:
            adj = 0.0
        prev = cur
        t_next = t + step + adj * SPS
        if t_next + 2 >= len(y):
            syms = syms[:k + 1]
            break
        t = t_next

    raw = syms.copy()

    # 5) fine CFO + absolute phase from the known preamble (resolves 180 deg ambiguity)
    # 5a) residual CFO from the whole frame: squaring at symbol rate (very fine resolution)
    sq = syms ** 2
    nfft = int(2 ** np.ceil(np.log2(len(sq) * 8)))
    spec = np.abs(np.fft.fft(sq, nfft))
    kpk = int(np.argmax(spec))
    if 0 < kpk < nfft - 1:
        a, b, c = spec[kpk - 1], spec[kpk], spec[kpk + 1]
        d = a - 2 * b + c
        kf = kpk + (0.5 * (a - c) / d if d != 0 else 0.0)
    else:
        kf = kpk
    w2 = 2 * np.pi * kf / nfft
    if w2 > np.pi:
        w2 -= 2 * np.pi
    slope = w2 / 2                                           # rad/symbol
    # 5b) absolute phase from the known preamble (resolves the 180 deg ambiguity)
    pre = syms[:L] * PREAMBLE_SYMBOLS
    intercept = np.angle(np.sum(pre * np.exp(-1j * slope * np.arange(L))))
    cfo_fine = slope * RS / (2 * np.pi)
    syms = syms * np.exp(-1j * (intercept + slope * np.arange(len(syms))))

    # amplitude normalisation using preamble
    gain = np.mean(np.real(syms[:L]) * PREAMBLE_SYMBOLS)
    syms /= gain if gain != 0 else 1.0

    # 6) decision-directed Costas loop for residual phase drift on long frames
    if phase_loop:
        theta, freq = 0.0, 0.0
        a1, a2 = 0.05, 0.001
        for k in range(L, len(syms)):
            s = syms[k] * np.exp(-1j * theta)
            syms[k] = s
            err = np.imag(s) * np.sign(np.real(s))
            freq += a2 * err
            theta += a1 * err + freq

    data = syms[L:]
    if num_bits is not None:
        data = data[:num_bits]
    soft = np.real(data)
    bits = (soft < 0).astype(np.uint8)
    ideal = np.where(soft >= 0, 1.0, -1.0)
    evm = np.sqrt(np.mean(np.abs(data - ideal) ** 2)) if len(data) else np.nan

    return RxResult(found=True, bits=bits, soft=soft, symbols=data, raw_symbols=raw[L:L + len(data)],
                    start_sample=t0, cfo_hz=cfo_coarse + cfo_fine, detect_metric=float(best),
                    evm_db=20 * np.log10(evm + 1e-12), corr=metric)


# ======================================================= plotting ==========
def plot_constellation(res: RxResult, path="constellation.png", title="Received constellation"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(10, 4.6))
    for a, s, name in [(ax[0], res.raw_symbols, "Before fine CFO/phase correction"),
                       (ax[1], res.symbols, "After synchronization")]:
        a.scatter(np.real(s), np.imag(s), s=3, alpha=0.5)
        a.axhline(0, color="gray", lw=0.5); a.axvline(0, color="gray", lw=0.5)
        a.set_title(name); a.set_xlabel("I"); a.set_ylabel("Q"); a.set_aspect("equal")
        lim = 1.6 * max(np.max(np.abs(s)) if len(s) else 1, 1e-9) / (1 if a is ax[0] else 1)
        if a is ax[1]:
            lim = 2.0
        a.set_xlim(-lim, lim); a.set_ylim(-lim, lim); a.grid(alpha=0.3)
    fig.suptitle(f"{title}  |  CFO est {res.cfo_hz/1e3:.2f} kHz, EVM {res.evm_db:.1f} dB")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path
