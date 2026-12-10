"""
Team 3 over-the-air test with ADALM-Pluto  ("help test both Plutos")

NOT tested on hardware here: needs  pip install pyadi-iio  and the Pluto USB drivers.
Confirm CENTER_FREQ and TX_GAIN with the lab before transmitting.

Usage:
  One laptop, one Pluto (loopback, TX antenna near RX antenna):
      python pluto_test.py loopback --uri ip:192.168.2.1
  Two laptops:
      Laptop A:  python pluto_test.py tx --uri ip:192.168.2.1
      Laptop B:  python pluto_test.py rx --uri ip:192.168.2.1
  Then swap roles to test the other direction.
"""
import argparse
import time
import numpy as np

from bpsk_modem import modulate, demodulate, plot_constellation, bytes_to_bits, bits_to_bytes, FS

CENTER_FREQ = 2_400_000_000     # Hz  <-- confirm with the lab
TX_GAIN = -30                   # dB  (-89..0). Start low, increase if not detected
RX_GAIN = 40                    # dB  manual gain (or use "slow_attack")
N_BYTES = 128

# Known test payload shared by both laptops (same seed -> same bytes)
KNOWN = bytes(np.random.default_rng(1234).integers(0, 256, N_BYTES, dtype=np.uint8))
KNOWN_BITS = bytes_to_bits(KNOWN)


def open_pluto(uri):
    import adi
    sdr = adi.Pluto(uri)
    sdr.sample_rate = int(FS)
    sdr.rx_rf_bandwidth = int(FS)
    sdr.tx_rf_bandwidth = int(FS)
    sdr.rx_lo = CENTER_FREQ
    sdr.tx_lo = CENTER_FREQ
    sdr.gain_control_mode_chan0 = "manual"
    sdr.rx_hardwaregain_chan0 = RX_GAIN
    sdr.tx_hardwaregain_chan0 = TX_GAIN
    return sdr


def tx_samples():
    iq = modulate(KNOWN_BITS)
    gap = np.zeros(5000, dtype=np.complex64)          # silence between repeated frames
    return np.concatenate([iq, gap]) * 2 ** 14         # Pluto DAC scale


def capture_and_decode(sdr, tag="rx"):
    frame_len = len(tx_samples())
    sdr.rx_buffer_size = 3 * frame_len                 # guarantees one full frame
    for _ in range(3):                                 # flush old buffers
        sdr.rx()
    rx = sdr.rx().astype(np.complex64) / 2 ** 11
    res = demodulate(rx, num_bits=len(KNOWN_BITS))
    if not res.found:
        print(f"[{tag}] preamble NOT found (metric {res.detect_metric:.2f}). Raise TX_GAIN / RX_GAIN.")
        return None
    nerr = int(np.sum(res.bits != KNOWN_BITS))
    print(f"[{tag}] found at sample {res.start_sample:.1f}, metric {res.detect_metric:.2f}, "
          f"CFO {res.cfo_hz/1e3:.2f} kHz, EVM {res.evm_db:.1f} dB, bit errors {nerr}/{len(KNOWN_BITS)}, "
          f"bytes match: {bits_to_bytes(res.bits) == KNOWN}")
    plot_constellation(res, f"pluto_{tag}_constellation.png", f"Pluto over the air ({tag})")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["tx", "rx", "loopback"])
    ap.add_argument("--uri", default="ip:192.168.2.1")
    ap.add_argument("--seconds", type=float, default=60)
    a = ap.parse_args()

    sdr = open_pluto(a.uri)
    if a.mode in ("tx", "loopback"):
        sdr.tx_cyclic_buffer = True
        sdr.tx(tx_samples())
        print(f"Transmitting known frame cyclically at {CENTER_FREQ/1e6:.1f} MHz, gain {TX_GAIN} dB")
    try:
        if a.mode == "tx":
            time.sleep(a.seconds)
        else:
            for i in range(5):
                capture_and_decode(sdr, tag=f"{a.mode}{i}")
                time.sleep(0.5)
    finally:
        if a.mode in ("tx", "loopback"):
            sdr.tx_destroy_buffer()


if __name__ == "__main__":
    main()
