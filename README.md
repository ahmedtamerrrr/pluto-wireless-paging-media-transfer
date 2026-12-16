# Pluto Lab final application

The current interface, one-SDR coax test, and measured 2450 MHz results are in [final-project](final-project/README.md). Run `python final-project/run_simulation.py` from this repository root.

# Pluto wireless paging and media transfer

## Quick start

Download the branch ZIP, extract it and open **PlutoLab.html** in a browser.
The Simulation and Live voice tabs work offline. Local browser runs assume
ideal timing and header recovery. Rebuild with `python build_browser_lab.py PlutoLab.html`.

Use the Python interface below for waveform processing and laptop-to-laptop transfers.

Use Python 3.10 or newer. From the repository root run:

    python -m pip install -r requirements.txt

## Pluto Lab interface

Double-click **Pluto.cmd** on Windows or run `python gui.py`. Keep the terminal
open. If the browser does not open, use the local URL printed in the terminal.
Press Ctrl+C there to close the app.

- **Simulation** starts with saved measurements for the included photo and
  synthesized voice at 18 dB and 5 kHz offset with 16-QAM and rate 2/3. Select your own media or record
  five seconds, set the channel and click **Run comparison**. The last results
  stay visible until both new passes finish. Tinted or gray tiles and silent intervals
  preserve the positions of missing packets. Save either result from its card.
- **Receive** binds TCP port 5050 on the chosen private IPv4 interface for
  one transfer. Use a trusted LAN. The sample stream is unauthenticated.
- **Send** takes the receiver's IP and waits for READY before sending media.
  To test on one machine, launch two separate instances and use 127.0.0.1.
  The media stays in memory until replaced or the process exits.

The browser interface runs the software link. It does not activate a radio.
Simulation uses seed 1 and the same noise settings as the Team 5 sweep.
Airtime excludes paging and software processing. Run `python -m unittest test_gui`
to check the data path.

## Adjusting the experiment

- Pick BPSK, QPSK, 16-QAM or 64-QAM. The raw data rate is bits per
  symbol times symbol rate. The menu spans 50 to 250 ksymbols/s with
  10 samples per symbol. Coding, synchronization, headers and errors reduce
  useful throughput. Rates 2/3 and 3/4 puncture the terminated rate-1/2 code.
- The original BPSK modem uses its timing loop. The QAM modes use known TCP
  frame boundaries, the 64-symbol preamble and one pilot per 16 data symbols
  with a final pilot. Headers remain protected BPSK. QAM is software only.
- Select a long edge of 128, 256, 320 or 512 pixels. Smaller originals retain
  their dimensions. Each RGB block uses three independent 256-byte packets.
  Use the same updated GUI on both laptops. The TCP setup carries the
  dimensions and modem profile before PAGE. The old CLI keeps its defaults.
- Live voice loops the bundled speech or your microphone through a local
  channel. Use headphones. Every 32 ms, a 256-byte PCM frame goes through
  coding, modulation, noise and decoding. Silence replaces losses. The local
  voice demonstration does not page a second caller or use a radio.
- Open PlutoVoice.html directly for a server-free alternative. This mode
  models ideal header reception and symbol timing with residual frequency
  error. It skips the Python pulse shaping and synchronization stages.
  Run `python build_offline.py PlutoVoice.html` to build it again.
- Run `python -m unittest test_gui test_profiles` for the automated checks.

## Command-line tests

    python team4_student1.py test
    python team5_metrics.py test
    python team5_metrics.py sweep --audio speech.wav --snr 5 11 3 --offset-hz 5000

The included speech.wav is synthesized test speech. The sweep runs six local TCP
transfers using Teams 1–5. Open output/team5/pictures.png and overview.png.
Compare the WAV files in output/team5/audio, then check sweep.csv and summary.txt.
See TEAM5_STUDENT2.md for the measurement definitions.

## Two laptops on one local network

On the receiver, replace the example address with its local IPv4 address.
Start the receiver first. On the sender, use the same receiver address.

    python transfer.py --listen 192.168.1.20
    python transfer.py --send 192.168.1.20 --mode coded --audio speech.wav

The receiver serves one transfer on TCP port 5050. Restart it for each run.
The reconstructed files go to output/receiver. Use --mode uncoded for the other mode.
The TCP test transports complex I/Q samples. No physical radios are needed.

# Team 1: Picture and speech

Open this folder in VS Code. Install Python and the Microsoft Python extension.
Open Terminal > New Terminal and run these PowerShell commands individually:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe team1.py demo
```

No virtual environment activation is required. In VS Code, use Ctrl+Shift+P,
Python: Select Interpreter, and select `.venv\Scripts\python.exe`.

The demo creates `output/image_complete.png`, `output/image_missing.png`,
`output/audio_complete.wav`, and `output/audio_missing.wav`.
The generated tone is test data, not the required voice note.

## Your photo and voice

Put a photo named `photo.jpg` in this folder. Record speech:

```powershell
.\.venv\Scripts\python.exe team1.py record
.\.venv\Scripts\python.exe team1.py demo --image photo.jpg --audio voice.wav
```

Speak immediately when the recording message appears. Allow microphone access
in Windows if requested. Open the output images and WAV files to compare them.
If microphone recording fails, check the Windows default input device and
microphone access for desktop apps. The generated demo still works without a mic.

## Interface for the other teams

- `split_image(path)` returns a dictionary mapping sequence numbers 0..63 to
  256-byte tile payloads. Tile order is left to right, then top to bottom.
- `rebuild_image(tiles)` returns a Pillow grayscale image. Missing tiles use 128.
- `split_audio(pcm)` accepts 40000 raw unsigned 8-bit PCM bytes: mono, 8000 Hz.
  It returns chunks 0..156. Chunks 0..155 contain 256 bytes; chunk 156 contains 64.
- `rebuild_audio(chunks)` returns exactly 40000 bytes. Missing chunks use 128,
  the midpoint representing silence in unsigned 8-bit PCM.
- `save_wav(path, pcm)` wraps raw audio in a WAV container for playback.
  Transmit PCM chunk payloads, not the WAV header.

Team 4 adds session, media type, sequence number, total packets and actual
payload length. Only pass validated payloads for the current session to these
reconstruction functions. Packet headers, CRC, coding and radio transport belong
to the other teams.

## Pair demonstration

The demo removes image tile 10 (second row, third column) and audio chunk 50
(1.600 to 1.632 seconds). It checks that the image changes only inside that tile
and that audio before and after the missing chunk remains byte-identical.
Use your photo and recorded voice for the final project demonstration.

## Integrated software test (Teams 1–4)

From the repository root, run `python transfer.py` with NumPy and Pillow installed.
This opens two localhost TCP endpoints, exchanges PAGE and READY, and sends
the sample photo and a five-second test tone in both coding modes.
Use `python transfer.py --image myphoto.jpeg --audio voice.wav` for recorded speech.
The WAV must contain 40,000 unsigned 8-bit mono samples at 8 kHz.
Check `output/uncoded` and `output/coded` for received.png and received.wav.
The clean test compares every original chunk with the recovered bytes.
