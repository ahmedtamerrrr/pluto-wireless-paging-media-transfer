# Team 5, Student 2: Measurements

Needs `team1.py` and Team 4's `packet_handling.py` in the same folder, plus matplotlib.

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
  airtime cost and tested loss thresholds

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

## Integrated link

The sweep starts a fresh local PAGE/READY session for each mode and Es/N0 point.
Control frames use clean BPSK. Team 5 applies the carrier offset and complex
Gaussian noise to complete media waveforms, including preambles and headers.
Es/N0 is energy per active BPSK symbol divided by complex noise power per sample.
The simulator converts this to sample SNR using active symbols / frame samples.
The code uses Team 2's terminated K=3 (7,5) convolutional encoder and hard
Viterbi decoder, Team 3's synchronization and Team 4's session checks.
The historical stand-in is unused by the integrated sweep.

Frame losses include missing synchronization, unusable headers and truncated
payloads. They count toward packet loss and are excluded from BER. Raw BER
includes payload CRC and coding bits, excluding the protected header.
Residual BER compares decoded media bytes before CRC rejection. Airtime counts
all transmitted media samples, including guards, headers and preambles.
The threshold estimates depend on the chosen grid and random seed.
