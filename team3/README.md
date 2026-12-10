# Team 3 — Modulation and Synchronization

Settings: BPSK, 100,000 sym/s, 1 MS/s (10 samples/symbol), RRC roll-off 0.35,
64-symbol m-sequence preamble. Bit 0 -> +1, bit 1 -> -1.

| File | What it is |
|---|---|
| `bpsk_modem.py` | `modulate(bits)` (Student 1) and `demodulate(iq, num_bits)` (Student 2) |
| `pair_test.py` | Pair test: unknown start, CFO, clock offset, BER vs Es/N0 + plots |
| `pluto_test.py` | Over-the-air test with ADALM-Pluto (tx / rx / loopback) |

RX chain: coarse CFO (squaring + FFT) -> RRC matched filter -> preamble correlation
(frame start) -> Gardner timing loop -> fine CFO (symbol-rate squaring) + phase from
preamble -> Costas loop -> hard bits + soft values (`res.soft`, for Team 2's soft Viterbi).

Run: `pip install numpy scipy matplotlib` then `python pair_test.py`.
For Pluto: `pip install pyadi-iio`, confirm carrier/gain with the lab, then
`python pluto_test.py loopback` (or `tx` on one laptop and `rx` on the other).
