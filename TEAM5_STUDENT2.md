# Team 5, Student 2: Measurements

Needs `team1.py` and Team 4's `team4_packets.py` in the same folder, plus matplotlib.

```powershell
.\.venv\Scripts\python.exe -m pip install matplotlib
.\.venv\Scripts\python.exe team5_metrics.py test
.\.venv\Scripts\python.exe team5_metrics.py sweep
.\.venv\Scripts\python.exe team5_metrics.py sweep --image photo.jpg --audio voice.wav --snr -5 25 1
```

`sweep` sends the same picture and speech at every SNR in both coding modes,
with retries off and repeatable noise, and writes to `output/team5/`:

- `overview.png`: BER, packet loss, useful data rate, tiles recovered, missing speech and airtime against SNR
- `pictures.png`: the received picture at the most informative SNRs, uncoded vs coded
- `audio/`: received speech at the same SNRs (listen to the gaps)
- `sweep.csv`: every number, one row per SNR and mode
- `summary.txt`: SNR needed for 1 % packet loss and complete media, coding gain,
  airtime cost and the SNR where uncoded overtakes coded in useful data rate

## What is measured

| Metric | Meaning |
|---|---|
| Channel BER | hard-decision errors before Viterbi |
| BER after decoding | payload compared with what was sent; wrong Viterbi corrections show up here |
| Packet error rate | media packets not delivered (CRC failed, rejected by Team 4, or wrong data) |
| Undetected errors | CRC passed but the data is wrong; never counted as useful |
| Useful data rate | correctly received payload bits / media airtime (PAGE, READY, END excluded) |
| Tiles recovered, missing speech | from the packets Team 4's receiver accepted |

`test` checks known answers: losing tiles 10, 20, 30 and audio chunks 50 and 156,
with one wrong-but-CRC-passing packet and one stale-session packet, must give
61/64 tiles, 40 ms of missing speech, 3 CRC failures, 1 rejection and 1 undetected error.

## Stand-in radio chain

Teams 2 and 3 have not delivered yet, so `team5_standin_link.py` provides
CRC-32, a rate-1/2 K=7 (133, 171) convolutional code with soft Viterbi decoding,
BPSK and complex AWGN at Es/N0 = SNR, one sample per symbol. The header is always
rate 1/2. To use the real chain, pass your own function to `run_sweep`:

```python
link(packets, snr_db, mode, rng) -> list of results with
    .rx_packet (header + payload after decoding), .crc_ok, .airtime_s,
    optional .raw_bit_errors and .raw_bits (channel errors before decoding)
```

Over the air, use `airtime_from_samples(len(tx_iq))` for airtime and repeat the
measurement at each TX power setting instead of an SNR value.
