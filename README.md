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
