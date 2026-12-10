"""Team 1 media preparation. Run: python team1.py --help"""
import argparse
import wave
from pathlib import Path

import numpy as np
from PIL import Image

IMAGE_SIZE = 128
TILE_SIZE = 16
SAMPLE_RATE = 8000
AUDIO_SAMPLES = 40000
CHUNK_SIZE = 256


def split_image(path):
    """Return {sequence: bytes}; tiles numbered 0..63, row by row."""
    with Image.open(path) as source:
        pixels = np.array(source.convert("L").resize((128, 128), Image.Resampling.LANCZOS))
    return {
        row * 8 + col: pixels[row * 16:(row + 1) * 16, col * 16:(col + 1) * 16].tobytes()
        for row in range(8) for col in range(8)
    }


def rebuild_image(tiles):
    """Missing tiles stay gray; malformed tiles are rejected."""
    pixels = np.full((128, 128), 128, dtype=np.uint8)
    for sequence, payload in tiles.items():
        if not 0 <= sequence < 64 or len(payload) != 256:
            raise ValueError("Image tile needs sequence 0..63 and exactly 256 bytes")
        row, col = divmod(sequence, 8)
        pixels[row * 16:(row + 1) * 16, col * 16:(col + 1) * 16] = np.frombuffer(payload, dtype=np.uint8).reshape(16, 16)
    return Image.fromarray(pixels)


def split_audio(pcm):
    """Input: exactly five seconds of unsigned 8-bit, mono, 8 kHz PCM."""
    if len(pcm) != AUDIO_SAMPLES:
        raise ValueError("Expected exactly 40000 PCM bytes")
    return {i // 256: pcm[i:i + 256] for i in range(0, len(pcm), 256)}


def rebuild_audio(chunks):
    """Missing chunks become silence (128), preserving duration and position."""
    pcm = bytearray([128]) * AUDIO_SAMPLES
    for sequence, payload in chunks.items():
        if not 0 <= sequence < 157:
            raise ValueError("Audio sequence must be 0..156")
        expected = min(CHUNK_SIZE, AUDIO_SAMPLES - sequence * CHUNK_SIZE)
        if len(payload) != expected:
            raise ValueError(f"Audio chunk {sequence} needs {expected} bytes")
        start = sequence * CHUNK_SIZE
        pcm[start:start + expected] = payload
    return bytes(pcm)


def save_wav(path, pcm):
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(1)
        output.setframerate(SAMPLE_RATE)
        output.writeframes(pcm)


def read_wav(path):
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1, 1, 8000, "NONE"):
            raise ValueError("WAV must be uncompressed mono, unsigned 8-bit PCM at 8000 Hz")
        pcm = source.readframes(source.getnframes())
    if len(pcm) != AUDIO_SAMPLES:
        raise ValueError("WAV must contain exactly five seconds (40000 samples)")
    return pcm


def record(path):
    import sounddevice as sd
    print("Recording for five seconds. Speak now...")
    samples = sd.rec(AUDIO_SAMPLES, samplerate=SAMPLE_RATE, channels=1, dtype="float32")
    sd.wait()
    pcm = np.clip(np.rint(samples[:, 0] * 128 + 128), 0, 255).astype(np.uint8).tobytes()
    save_wav(path, pcm)
    print(f"Saved {path}")


def demo(image_path, audio_path, output):
    output.mkdir(parents=True, exist_ok=True)
    if image_path is None:
        # Generated pattern lets you test before choosing your own photo.
        y, x = np.indices((128, 128))
        Image.fromarray(((x * 2 + y) % 256).astype(np.uint8)).save(output / "sample.png")
        image_path = output / "sample.png"
    tiles = split_image(image_path)
    rebuild_image(tiles).save(output / "image_complete.png")
    remaining_tiles = dict(tiles)
    del remaining_tiles[10]
    rebuild_image(remaining_tiles).save(output / "image_missing.png")
    # Smooth display previews; transmission tiles remain 128 x 128.
    for name, received in (("complete", tiles), ("missing", remaining_tiles)):
        preview = rebuild_image(received).resize((768, 768), Image.Resampling.LANCZOS)
        if name == "missing":
            # Keep the missing tile an exact gray square after interpolation.
            preview.paste(128, (192, 96, 288, 192))
        preview.save(output / f"image_{name}_preview.png")

    if audio_path is None:
        t = np.arange(AUDIO_SAMPLES) / SAMPLE_RATE
        pcm = np.rint(128 + 60 * np.sin(2 * np.pi * 440 * t)).astype(np.uint8).tobytes()
        print("Using a test tone. Use record for your required voice recording.")
    else:
        pcm = read_wav(audio_path)
    chunks = split_audio(pcm)
    assert rebuild_audio(chunks) == pcm
    remaining_chunks = dict(chunks)
    del remaining_chunks[50]
    missing = rebuild_audio(remaining_chunks)
    start = 50 * CHUNK_SIZE
    assert missing[:start] == pcm[:start]
    assert missing[start:start + 256] == bytes([128]) * 256
    assert missing[start + 256:] == pcm[start + 256:]
    expected = np.array(rebuild_image(tiles))
    expected[16:32, 32:48] = 128
    assert np.array_equal(np.array(rebuild_image(remaining_tiles)), expected)
    save_wav(output / "audio_complete.wav", pcm)
    save_wav(output / "audio_missing.wav", missing)
    print("PASS: 64 image tiles; 157 audio chunks; final audio chunk = 64 bytes.")
    print("PASS: missing tile 10 and audio chunk 50 preserve later content.")
    print(f"Results: {output.resolve()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo_parser = commands.add_parser("demo", help="Run the required missing-piece demonstration")
    demo_parser.add_argument("--image", type=Path)
    demo_parser.add_argument("--audio", type=Path)
    demo_parser.add_argument("--out", type=Path, default=Path("output"))
    record_parser = commands.add_parser("record", help="Record a five-second voice note")
    record_parser.add_argument("--out", type=Path, default=Path("voice.wav"))
    args = parser.parse_args()
    if args.command == "record":
        record(args.out)
    else:
        demo(args.image, args.audio, args.out)


if __name__ == "__main__":
    main()
