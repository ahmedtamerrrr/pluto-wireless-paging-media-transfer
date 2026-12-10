"""
Team 3 pair test (from the brief):
  "Recover known bits from a waveform with an unknown start time.
   Repeat with a frequency offset and help test both Plutos."

Run:  python pair_test.py
Outputs: PNG plots + a printed summary.
"""
import numpy as np
from scipy.special import erfc
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from bpsk_modem import (modulate, demodulate, plot_constellation, bytes_to_bits, bits_to_bytes,
                        FS, RS, SPS)

rng = np.random.default_rng(2026)   # repeatable
TX_OFFSET = 8 * SPS + 40   # guard symbols + RRC delay: where the 1st preamble symbol sits in tx


def channel(tx, esn0_db=None, cfo_hz=0.0, phase=0.0, delay=0, sro_ppm=0.0, rng=rng):
    """Test channel: unknown start (noise before/after), CFO, phase, sample-rate offset, AWGN.
    esn0_db is symbol energy / N0 (per symbol after the matched filter)."""
    x = tx.astype(np.complex128)
    if sro_ppm:
        n_out = int(len(x) / (1 + sro_ppm * 1e-6))
        t = np.arange(n_out) * (1 + sro_ppm * 1e-6)
        x = np.interp(t, np.arange(len(x)), x.real) + 1j * np.interp(t, np.arange(len(x)), x.imag)
    x = np.concatenate([np.zeros(delay), x, np.zeros(3000)])
    n = np.arange(len(x))
    x = x * np.exp(1j * (2 * np.pi * cfo_hz * n / FS + phase))
    if esn0_db is not None:
        # signal energy per symbol, measured on the shaped waveform
        es = np.sum(np.abs(tx) ** 2) / (np.count_nonzero(np.abs(tx) > 1e-9) / SPS)
        n0 = es / 10 ** (esn0_db / 10)
        x = x + np.sqrt(n0 / 2) * (rng.standard_normal(len(x)) + 1j * rng.standard_normal(len(x)))
    return x.astype(np.complex64)


def run_case(name, bits, **ch):
    tx = modulate(bits)
    rx = channel(tx, **ch)
    res = demodulate(rx, num_bits=len(bits))
    if not res.found:
        print(f"{name:<48} NOT FOUND (metric {res.detect_metric:.2f})")
        return res, None
    nerr = int(np.sum(res.bits != bits))
    print(f"{name:<44} start={res.start_sample:8.1f} (true {ch.get('delay',0)+TX_OFFSET:>5})  "
          f"CFO={res.cfo_hz/1e3:7.2f} kHz (true {ch.get('cfo_hz',0)/1e3:6.2f})  "
          f"errors={nerr}/{len(bits)}  EVM={res.evm_db:5.1f} dB")
    return res, nerr


if __name__ == "__main__":
    print("Settings: Rs = %d sym/s, Fs = %d S/s, %d samples/symbol, BPSK + RRC(0.35)\n" % (RS, FS, SPS))

    # Known test data: a 256-byte payload, like one full packet
    msg = bytes(rng.integers(0, 256, 256, dtype=np.uint8))
    bits = bytes_to_bits(msg)

    # Test 1: unknown start time
    d = int(rng.integers(500, 20000))
    r1, e1 = run_case("1) Unknown start, clean", bits, delay=d)
    assert bits_to_bytes(r1.bits) == msg, "Bytes mismatch"
    r1b, _ = run_case("1b) Unknown start, random phase, Es/N0=10dB", bits,
                      delay=int(rng.integers(500, 20000)), phase=rng.uniform(0, 2*np.pi), esn0_db=10)

    # Test 2: frequency offset (Pluto at 2.4 GHz with +-10 ppm -> up to +-24 kHz each, both ends)
    r2, _ = run_case("2) CFO +25 kHz, unknown start, clean", bits,
                     delay=int(rng.integers(500, 20000)), cfo_hz=25e3, phase=1.0)
    r2b, _ = run_case("2b) CFO -40 kHz, Es/N0=10dB", bits,
                      delay=int(rng.integers(500, 20000)), cfo_hz=-40e3, phase=2.3, esn0_db=10)
    r2c, _ = run_case("2c) CFO +18 kHz, 20 ppm clock offset, 10dB", bits,
                      delay=int(rng.integers(500, 20000)), cfo_hz=18e3, sro_ppm=20, phase=0.4, esn0_db=10)
    # longer frame stresses the timing loop
    long_bits = rng.integers(0, 2, 8000).astype(np.uint8)
    r2d, _ = run_case("2d) 8000 bits, CFO 30k, 40 ppm, 12dB", long_bits,
                      delay=3000, cfo_hz=30e3, sro_ppm=40, phase=0.4, esn0_db=12)

    plot_constellation(r1b, "constellation_no_cfo.png", "Unknown start + phase, Es/N0 10 dB")
    plot_constellation(r2b, "constellation_cfo.png", "CFO -40 kHz, Es/N0 10 dB")

    # Preamble correlation plot (shows how the frame start is found)
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.plot(r2b.corr, lw=0.8)
    ax.axvline(r2b.start_sample, color="r", ls="--", label=f"detected start = {r2b.start_sample:.1f}")
    ax.set_xlabel("sample"); ax.set_ylabel("normalised correlation"); ax.legend()
    ax.set_title("Preamble detection (CFO -40 kHz, Es/N0 10 dB)")
    fig.tight_layout(); fig.savefig("preamble_correlation.png", dpi=130); plt.close(fig)

    # Test 3: BER vs Es/N0 against BPSK theory (sanity check for Team 5)
    snrs = np.arange(-2, 11, 1)
    ber = []
    for s in snrs:
        errs, tot, miss = 0, 0, 0
        for _ in range(25):
            b = rng.integers(0, 2, 2048).astype(np.uint8)
            rx = channel(modulate(b), esn0_db=s, cfo_hz=rng.uniform(-40e3, 40e3),
                         phase=rng.uniform(0, 2*np.pi), delay=int(rng.integers(100, 5000)),
                         sro_ppm=rng.uniform(-20, 20))
            res = demodulate(rx, num_bits=len(b))
            if not res.found or len(res.bits) != len(b):
                miss += 1; errs += len(b) // 2; tot += len(b); continue
            errs += np.sum(res.bits != b); tot += len(b)
        ber.append(max(errs / tot, 1e-6))
        print(f"   Es/N0 = {s:3d} dB  BER = {errs/tot:.2e}  theory = {0.5*erfc(np.sqrt(10**(s/10))):.2e}  missed frames = {miss}")
    fig, ax = plt.subplots(figsize=(6.5, 4.5))
    ax.semilogy(snrs, ber, "o-", label="Simulated (with random CFO, phase, start)")
    sf = np.linspace(-2, 10, 100)
    ax.semilogy(sf, 0.5 * erfc(np.sqrt(10 ** (sf / 10))), "k--", label="BPSK theory")
    ax.set_xlabel("Es/N0 (dB)"); ax.set_ylabel("BER"); ax.grid(True, which="both", alpha=0.3)
    ax.set_ylim(1e-6, 0.5); ax.legend(); ax.set_title("Uncoded BPSK BER")
    fig.tight_layout(); fig.savefig("ber_vs_snr.png", dpi=130); plt.close(fig)
    print("\nSaved: constellation_no_cfo.png, constellation_cfo.png, preamble_correlation.png, ber_vs_snr.png")
