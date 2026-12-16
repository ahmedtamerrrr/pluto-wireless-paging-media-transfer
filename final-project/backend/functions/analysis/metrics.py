"""Team 5, Student 2: performance measurements. Run: python team5_metrics.py --help

For every SNR and coding mode, the same picture and voice note go through the link.
The script measures:

  Errors      channel BER (before decoding), residual BER (after Viterbi),
              packet error rate, CRC failures, packets rejected by Team 4,
              undetected errors (CRC passed but the data is wrong)
  Cost        media airtime, useful data rate = correct payload bits / media airtime
  Media       image tiles recovered (of 64), milliseconds of missing speech

Errors are measured after decoding, against the bytes that were sent, so a wrong
Viterbi correction is never hidden. Only packets that pass the CRC and are accepted
by Team 4's receiver count as delivered. Retries are off, as the brief requires.

Uses Team 1 (team1.py) for the media and Team 4 (packet_handling.py) for packets.
The sweep uses the same localhost paging and BPSK link as transfer.py.
"""
import argparse
import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import functions.media.media as team1
import transfer
import functions.channel_model.channel as channel_model
import functions.packet_handling.packets as team4

SYMBOL_RATE = 100_000
IQ_SAMPLE_RATE = 1_000_000
IMAGE_TILES = 64
AUDIO_CHUNKS = 157
MEDIA_TYPES = ("IMAGE", "AUDIO")
HEADER_BYTES = team4.HEADER.size
MODE_ID = {"uncoded": 0, "conv": 1}
SENDER, RECEIVER, SESSION = 1, 2, 42

COLORS = {"uncoded": "#257de0", "conv": "#f47230", "theory": "#666666"}
LABELS = {"uncoded": "Uncoded", "conv": "Rate-1/2 conv."}
TEXT, TEXT2, GRID = "#191919", "#666666", "#e5e5e5"


# ------------------------------------------------------------------ basic counts

def count_bit_errors(tx, rx):
    """Differing bits between two byte strings. Missing rx bits count as errors."""
    tx = np.frombuffer(bytes(tx), dtype=np.uint8)
    rx = np.frombuffer(bytes(rx or b""), dtype=np.uint8)
    n = min(tx.size, rx.size)
    return int(np.unpackbits(tx[:n] ^ rx[:n]).sum()) + 8 * (tx.size - n)


def airtime_from_samples(num_samples, sample_rate=IQ_SAMPLE_RATE):
    """Airtime of a real transmit buffer. Use this over the air."""
    return num_samples / sample_rate


def audio_chunk_ms(seq):
    """32 ms per chunk; the last chunk (64 samples) is 8 ms."""
    samples = min(team1.CHUNK_SIZE, team1.AUDIO_SAMPLES - seq * team1.CHUNK_SIZE)
    return samples * 1000 / team1.SAMPLE_RATE


def missing_speech_ms(good_audio_seqs):
    good = set(good_audio_seqs)
    return sum(audio_chunk_ms(s) for s in range(AUDIO_CHUNKS) if s not in good)


def bpsk_theory_ber(snr_db):
    """Uncoded BPSK in AWGN: Q(sqrt(2 Es/N0))."""
    from math import erfc, sqrt
    return 0.5 * erfc(sqrt(10 ** (snr_db / 10)))


# --------------------------------------------------------------------- the meter

@dataclass
class PacketResult:
    """One media packet. tx_payload is what was sent; rx_payload is after decoding."""
    msg_type: str
    seq: int
    tx_payload: bytes
    rx_payload: bytes | None
    crc_ok: bool
    accepted: bool            # Team 4 receiver accepted it (address, session, header)
    airtime_s: float
    raw_bit_errors: int = 0   # before decoding, if the link reports it
    raw_bits: int = 0
    frame_lost: bool = False


class TransferMeter:
    """Collects the packets of one transfer and computes all metrics."""

    def __init__(self):
        self.packets = []

    def add(self, result):
        if result.msg_type in MEDIA_TYPES:   # PAGE / READY / END are not media airtime
            self.packets.append(result)

    def summary(self):
        m = dict(frame_losses=0, packets_sent=len(self.packets), crc_failures=0, rejected=0,
                 undetected_errors=0, bit_errors=0, raw_bit_errors=0)
        bits = raw_bits = 0
        good = {"IMAGE": {}, "AUDIO": {}}
        for p in self.packets:
            if p.frame_lost:
                m["frame_losses"] += 1
                continue
            errors = count_bit_errors(p.tx_payload, p.rx_payload)
            m["bit_errors"] += errors
            bits += 8 * len(p.tx_payload)
            m["raw_bit_errors"] += p.raw_bit_errors
            raw_bits += p.raw_bits
            if not p.crc_ok:
                m["crc_failures"] += 1
            elif not p.accepted:
                m["rejected"] += 1
            elif errors:
                m["undetected_errors"] += 1          # delivered but wrong: never counted as good
            else:
                good[p.msg_type].setdefault(p.seq, p.rx_payload)
        delivered = len(good["IMAGE"]) + len(good["AUDIO"])
        good_bits = 8 * sum(len(v) for g in good.values() for v in g.values())
        airtime = sum(p.airtime_s for p in self.packets)
        m.update(
            packets_delivered=delivered,
            packet_error_rate=1 - delivered / m["packets_sent"] if m["packets_sent"] else float("nan"),
            compared_bits=bits, raw_bits=raw_bits,
            ber=m["bit_errors"] / bits if bits else float("nan"),
            raw_ber=m["raw_bit_errors"] / raw_bits if raw_bits else float("nan"),
            good_payload_bits=good_bits,
            media_airtime_s=airtime,
            useful_rate_bps=good_bits / airtime if airtime else 0.0,
            tiles_recovered=len(good["IMAGE"]),
            missing_speech_ms=missing_speech_ms(good["AUDIO"]),
            good_tiles=good["IMAGE"],
            good_chunks=good["AUDIO"],
        )
        return m


# ------------------------------------------------------------------------ sweep

def load_media(image=None, audio=None):
    """Team 1 tiles and chunks. Defaults: myphoto.jpeg (or a test pattern) and a 440 Hz tone."""
    from PIL import Image
    if image is None and Path("myphoto.jpeg").exists():
        image = Path("myphoto.jpeg")
    if image is None:
        y, x = np.indices((128, 128))
        image = Path("output") / "sample.png"
        image.parent.mkdir(exist_ok=True)
        Image.fromarray(((x * 2 + y) % 256).astype(np.uint8)).save(image)
    tiles = team1.split_image(image)
    if audio is None:
        t = np.arange(team1.AUDIO_SAMPLES) / team1.SAMPLE_RATE
        pcm = np.rint(128 + 60 * np.sin(2 * np.pi * 440 * t)).astype(np.uint8).tobytes()
    else:
        pcm = team1.read_wav(audio)
    chunks = team1.split_audio(pcm)
    return ([("IMAGE", s, p) for s, p in sorted(tiles.items())]
            + [("AUDIO", s, p) for s, p in sorted(chunks.items())])


def measured_transfer(media, snr_db, mode, rng, offset_hz=0, progress=None, profile=transfer.Profile()):
    """Measure one complete TCP session with noise on the media frames only."""
    tiles = {i: data for kind, i, data in media if kind == "IMAGE"}
    audio = {i: data for kind, i, data in media if kind == "AUDIO"}
    frames = []

    def impair(samples, fs):
        # Team 5 uses mean sample power. Convert Es/N0 using the number
        # of transmitted symbols, excluding filter tails and guard intervals.
        modem = transfer.modem
        active = (len(samples) - len(modem.RRC) + 1) // modem.SPS - 2 * modem.GUARD_SYMBOLS
        sample_snr = snr_db + 10 * np.log10(active / len(samples))
        shifted = channel_model.apply_frequency_offset(samples, offset_hz, fs)
        return channel_model.add_awgn(shifted, sample_snr, rng)

    def observe(frame, size):
        frames.append((frame, size))
        if progress:
            progress(mode, len(frames))

    pictures, speech, airtime = transfer.local_transfer(
        tiles, audio, MODE_ID[mode], impair, observe, SESSION, profile)
    meter = TransferMeter()
    # The TCP receiver sees PAGE, the media frames in order, and END.
    for (kind, seq, payload), (frame, size) in zip(media, frames[1:-1], strict=True):
        total = len(tiles) if kind == "IMAGE" else len(audio)
        sent = team4.build_packet(team4.Type[kind], SENDER, RECEIVER, SESSION,
                                  seq, total, payload, MODE_ID[mode])
        expected = transfer.packet_bits(sent, profile)[transfer.HEADER_BITS:]
        actual = frame.bits[transfer.HEADER_BITS:transfer.HEADER_BITS + len(expected)]
        lost = frame.packet is None or len(actual) != len(expected)
        received = None if lost else frame.packet[HEADER_BYTES:]
        group = pictures if kind == "IMAGE" else speech
        accepted = not lost and seq in group and frame.packet[:HEADER_BYTES] == sent[:HEADER_BYTES]
        meter.add(PacketResult(kind, seq, payload, received, not frame.error, accepted,
                               airtime_from_samples(size, profile.fs), 0 if lost else int(np.count_nonzero(actual != expected)),
                               0 if lost else len(expected), lost))
    summary = meter.summary()
    if not np.isclose(summary["media_airtime_s"], airtime):
        raise RuntimeError("Transmit and receive frame counts disagree")
    return summary


def run_transfer(media, link, snr_db, mode, rng):
    """One transfer. link(packets, snr_db, mode, rng) returns one result per packet
    with .rx_packet, .crc_ok, .airtime_s (and optionally .raw_bit_errors, .raw_bits).
    """
    totals = {k: sum(1 for m in media if m[0] == k) for k in MEDIA_TYPES}
    packets = [team4.build_packet(team4.Type[k], SENDER, RECEIVER, SESSION, seq, totals[k],
                                  payload, MODE_ID[mode]) for k, seq, payload in media]
    receiver = team4.Receiver(RECEIVER)
    receiver.authorize(SENDER, SESSION)      # in the full system: after a valid READY
    meter = TransferMeter()
    for (kind, seq, payload), r in zip(media, link(packets, snr_db, mode, rng)):
        accepted = False
        if r.crc_ok:
            try:
                accepted = receiver.receive(r.rx_packet) in ("accepted", "duplicate")
            except ValueError:
                pass                         # header passed CRC but is malformed
        rx_payload = r.rx_packet[HEADER_BYTES:] if r.rx_packet is not None else None
        meter.add(PacketResult(kind, seq, payload, rx_payload, r.crc_ok, accepted, r.airtime_s,
                               getattr(r, "raw_bit_errors", 0), getattr(r, "raw_bits", 0)))
    return meter.summary()


def run_sweep(media, link, snrs, modes=("uncoded", "conv"), seed=1, offset_hz=0):
    """Same media at every point. Noise is seeded by (seed, SNR), so results repeat
    exactly and both modes face the same noise generator at each SNR."""
    rows = []
    for snr in snrs:
        for mode in modes:
            rng = np.random.default_rng([seed, int(round(snr * 1000)) % (2**32)])
            if link is None:
                row = measured_transfer(media, snr, mode, rng, offset_hz)
            else:
                row = run_transfer(media, link, snr, mode, rng)
            row.update(snr_db=float(snr), coding_mode=mode)
            rows.append(row)
            print(f"  {snr:5.1f} dB  {mode:8s} PER {row['packet_error_rate']:.3f}  "
                  f"tiles {row['tiles_recovered']:2d}/64", flush=True)
    return rows


# ---------------------------------------------------------------------- results

COLUMNS = ["snr_db", "offset_hz", "seed", "coding_mode", "raw_ber", "ber", "bit_errors", "compared_bits", "raw_bits", "frame_losses", "packets_sent",
           "packets_delivered", "packet_error_rate", "crc_failures", "rejected",
           "undetected_errors", "good_payload_bits", "media_airtime_s", "useful_rate_bps",
           "tiles_recovered", "missing_speech_ms"]


def write_csv(rows, path):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def first_snr(rows, mode, condition):
    """Lowest SNR from which the condition holds at every higher SNR."""
    pts = sorted((r for r in rows if r["coding_mode"] == mode), key=lambda r: r["snr_db"])
    for i, r in enumerate(pts):
        if all(condition(q) for q in pts[i:]):
            return r["snr_db"]
    return None


def summarize(rows):
    modes = [m for m in ("uncoded", "conv") if any(r["coding_mode"] == m for r in rows)]
    lines = ["Team 5 measurement summary", "=" * 26, ""]
    if "offset_hz" in rows[0]:
        lines.append(f"Media Es/N0 sweep, offset {rows[0]['offset_hz']:g} Hz, seed {rows[0]['seed']}.")
        lines.append("PAGE, READY and END use a clean software channel.")
    need = {}
    for mode in modes:
        pts = [r for r in rows if r["coding_mode"] == mode]
        need[mode] = first_snr(rows, mode, lambda r: r["packet_error_rate"] <= 0.01)
        full = first_snr(rows, mode, lambda r: r["tiles_recovered"] == 64 and r["missing_speech_ms"] == 0)
        lines += [f"{LABELS[mode]}:",
                  f"  media airtime per transfer   {pts[0]['media_airtime_s'] * 1000:8.1f} ms",
                  f"  best useful data rate        {max(r['useful_rate_bps'] for r in pts) / 1000:8.1f} kbit/s",
                  f"  SNR for packet loss <= 1 %   {_db(need[mode])}",
                  f"  SNR for complete media       {_db(full)}",
                  f"  undetected errors (total)    {sum(r['undetected_errors'] for r in pts):8d}", ""]
    if len(modes) == 2 and None not in need.values():
        gain = need["uncoded"] - need["conv"]
        cost = (next(r for r in rows if r["coding_mode"] == "conv")["media_airtime_s"]
                / next(r for r in rows if r["coding_mode"] == "uncoded")["media_airtime_s"])
        lines += [f"Difference between tested 1 % loss thresholds: {gain:.1f} dB for {cost:.2f}x the airtime."]
    lines.append("Thresholds use only the sampled Es/N0 points. BER excludes unmeasurable frames.")
    return "\n".join(lines)


def _db(v):
    return f"{v:8.1f} dB" if v is not None else "  not reached"


# ----------------------------------------------------------------------- figures

def _style(ax, title, ylabel):
    ax.set_title(title, color=TEXT, fontsize=11, loc="left")
    ax.set_xlabel("SNR, Es/N0 (dB)", color=TEXT2)
    ax.set_ylabel(ylabel, color=TEXT2)
    ax.grid(True, which="major", color=GRID, linewidth=0.8)
    ax.tick_params(colors=TEXT2)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bbbbbb")


def _series(rows, mode, key, floor=None):
    pts = sorted((r for r in rows if r["coding_mode"] == mode), key=lambda r: r["snr_db"])
    x = np.array([r["snr_db"] for r in pts])
    y = np.array([r[key] for r in pts], dtype=float)
    if floor is not None:
        y = np.where(y > 0, y, np.nan)       # log axis: zero errors are not plotted
    return x, y


def plot_overview(rows, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    modes = [m for m in ("uncoded", "conv") if any(r["coding_mode"] == m for r in rows)]
    fig, axes = plt.subplots(2, 3, figsize=(15, 8.5))
    kw = dict(linewidth=2, markersize=5)

    ax = axes[0, 0]
    x = np.array(sorted({r["snr_db"] for r in rows}))
    theory = np.array([bpsk_theory_ber(s) for s in x])
    ax.semilogy(x, np.where(theory > 1e-7, theory, np.nan), "--", color=COLORS["theory"],
                linewidth=1.5, label="BPSK theory")
    for mode in modes:
        ax.semilogy(*_series(rows, mode, "ber", 0), "o-", color=COLORS[mode],
                    label=f"{LABELS[mode]}, after decoding", **kw)
    if "conv" in modes:
        ax.semilogy(*_series(rows, "conv", "raw_ber", 0), "s:", color=COLORS["conv"], alpha=0.6,
                    linewidth=1.5, markersize=4, label="Conv., channel (before Viterbi)")
    ax.set_ylim(1e-6, 1)
    _style(ax, "Bit error rate", "BER")
    ax.legend(fontsize=8, frameon=False)

    ax = axes[0, 1]
    for mode in modes:
        ax.plot(*_series(rows, mode, "packet_error_rate"), "o-", color=COLORS[mode],
                    label=LABELS[mode], **kw)
    ax.axhline(0.01, color=COLORS["theory"], linewidth=1, linestyle="--")
    ax.text(0.99, 0.012, "1 %", color=TEXT2, fontsize=8, ha="right", va="bottom",
            transform=ax.get_yaxis_transform())
    ax.set_ylim(-0.04, 1.04)
    _style(ax, "Packet loss", "Packet error rate")
    ax.legend(fontsize=8, frameon=False)

    ax = axes[0, 2]
    for mode in modes:
        sx, sy = _series(rows, mode, "useful_rate_bps")
        ax.plot(sx, sy / 1000, "o-", color=COLORS[mode], label=LABELS[mode], **kw)
    ax.set_ylim(bottom=0)
    _style(ax, "Useful data rate", "Correct payload kbit/s of airtime")
    ax.legend(fontsize=8, frameon=False)

    ax = axes[1, 0]
    for mode in modes:
        ax.plot(*_series(rows, mode, "tiles_recovered"), "o-", color=COLORS[mode], label=LABELS[mode], **kw)
    ax.set_ylim(0, 66)
    _style(ax, "Picture: tiles recovered", "Tiles (of 64)")
    ax.legend(fontsize=8, frameon=False)

    ax = axes[1, 1]
    for mode in modes:
        ax.plot(*_series(rows, mode, "missing_speech_ms"), "o-", color=COLORS[mode], label=LABELS[mode], **kw)
    ax.set_ylim(0, 5200)
    _style(ax, "Speech: missing time", "Missing speech (ms of 5000)")
    ax.legend(fontsize=8, frameon=False)

    ax = axes[1, 2]
    air = [next(r for r in rows if r["coding_mode"] == m)["media_airtime_s"] * 1000 for m in modes]
    bars = ax.bar([LABELS[m] for m in modes], air, color=[COLORS[m] for m in modes], width=0.5)
    for b, v in zip(bars, air):
        ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.0f} ms", ha="center", va="bottom", color=TEXT, fontsize=9)
    _style(ax, "Cost: media airtime per transfer", "Airtime (ms)")
    ax.set_xlabel("")
    ax.grid(False, axis="x")

    for ax in axes.flat[:5]:
        ax.set_xlim(x[0] - 0.5, x[-1] + 0.5)
    undetected = sum(r["undetected_errors"] for r in rows)
    fig.suptitle(f"Team 5 measurements: same picture and speech, retries off   "
                 f"(undetected errors: {undetected})", color=TEXT, fontsize=13, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(path, dpi=130, facecolor="white")
    plt.close(fig)


def pick_gallery_snrs(rows, count=6):
    """SNRs where the picture is partly received in at least one mode, plus neighbours."""
    snrs = sorted({r["snr_db"] for r in rows})
    partial = [s for s in snrs if any(0 < r["tiles_recovered"] < 64 for r in rows if r["snr_db"] == s)]
    if len(partial) >= count:
        idx = np.linspace(0, len(partial) - 1, count).round().astype(int)
        return [partial[i] for i in sorted(set(idx))]
    picked = set(partial)
    for s in partial:                        # add neighbours until full
        for n in (snrs.index(s) - 1, snrs.index(s) + 1):
            if len(picked) < count and 0 <= n < len(snrs):
                picked.add(snrs[n])
    return sorted(picked) or snrs[:count]


def plot_gallery(rows, snrs, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    modes = [m for m in ("uncoded", "conv") if any(r["coding_mode"] == m for r in rows)]
    fig, axes = plt.subplots(len(modes), len(snrs), figsize=(2.3 * len(snrs), 2.8 * len(modes) + 0.4), squeeze=False)
    for i, mode in enumerate(modes):
        for j, snr in enumerate(snrs):
            r = next(q for q in rows if q["coding_mode"] == mode and q["snr_db"] == snr)
            ax = axes[i, j]
            ax.imshow(team1.rebuild_image(r["good_tiles"]), cmap="gray", vmin=0, vmax=255)
            ax.set_xticks([]); ax.set_yticks([])
            ax.set_title(f"{snr:g} dB: {r['tiles_recovered']}/64", fontsize=9, color=TEXT)
            if j == 0:
                ax.set_ylabel(LABELS[mode], color=COLORS[mode], fontsize=10)
    fig.suptitle("Received picture (gray = missing tile)", color=TEXT, fontsize=12, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(path, dpi=130, facecolor="white")
    plt.close(fig)


def save_outputs(rows, out, gallery_count=6):
    out.mkdir(parents=True, exist_ok=True)
    write_csv(rows, out / "sweep.csv")
    plot_overview(rows, out / "overview.png")
    snrs = pick_gallery_snrs(rows, gallery_count)
    plot_gallery(rows, snrs, out / "pictures.png")
    audio_dir = out / "audio"
    audio_dir.mkdir(exist_ok=True)
    for r in rows:
        if r["snr_db"] in snrs:
            team1.save_wav(audio_dir / f"{r['coding_mode']}_{r['snr_db']:+g}dB.wav",
                           team1.rebuild_audio(r["good_chunks"]))
    text = summarize(rows)
    (out / "summary.txt").write_text(text + "\n")
    return text


# ------------------------------------------------------------------------ checks

class _FakeResult:
    def __init__(self, rx_packet, crc_ok, airtime_s=0.01):
        self.rx_packet, self.crc_ok, self.airtime_s = rx_packet, crc_ok, airtime_s


def selftest():
    """Known-answer checks that need no radio and no other team's coding."""
    assert count_bit_errors(b"\x00\xff", b"\x01\xff") == 1
    assert count_bit_errors(b"\x00\x00", None) == 16
    assert audio_chunk_ms(0) == 32 and audio_chunk_ms(156) == 8
    assert missing_speech_ms([]) == 5000 and missing_speech_ms(range(157)) == 0

    media = load_media()
    for mode in MODE_ID:
        # A full image header is required by the receiver. Use a full tile set.
        sample = media[:IMAGE_TILES]
        clean = measured_transfer(sample, 35, mode, np.random.default_rng(7), 5000)
        assert clean["tiles_recovered"] == IMAGE_TILES and clean["ber"] == 0
        assert clean["raw_ber"] == 0 and clean["frame_losses"] == 0
    print("PASS: coded and uncoded picture through paging, BPSK, CFO and AWGN.")
    lose = {("IMAGE", 10), ("AUDIO", 50), ("AUDIO", 156)}

    def faulty_link(packets, snr, mode, rng):
        results = []
        for p in packets:
            h, payload = team4.parse_packet(p)
            key = (h.kind.name, h.sequence)
            if key in lose:                                  # CRC failure
                results.append(_FakeResult(p, False))
            elif key == ("IMAGE", 20):                       # wrong correction, CRC fooled
                bad = bytearray(p); bad[-1] ^= 1
                results.append(_FakeResult(bytes(bad), True))
            elif key == ("IMAGE", 30):                       # stale session
                results.append(_FakeResult(team4.build_packet(h.kind, h.source, h.destination, 41,
                                                              h.sequence, h.total, payload, h.mode), True))
            else:
                results.append(_FakeResult(p, True))
        return results

    s = run_transfer(media, faulty_link, 10, "uncoded", None)
    assert s["crc_failures"] == 3 and s["undetected_errors"] == 1 and s["rejected"] == 1
    assert s["tiles_recovered"] == 61                        # tiles 10, 20, 30 missing
    assert s["missing_speech_ms"] == 40                      # 32 ms + 8 ms
    assert s["bit_errors"] == 1 and s["packets_delivered"] == 221 - 5
    assert s["good_payload_bits"] == 8 * (61 * 256 + 155 * 256)
    assert abs(s["useful_rate_bps"] - s["good_payload_bits"] / (221 * 0.01)) < 1e-6
    print("PASS: bit counting, missing speech (40 ms), tiles (61/64).")
    print("PASS: CRC failures, stale-session rejection and one undetected error counted separately.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("test", help="Known-answer checks")
    s = sub.add_parser("sweep", help="SNR sweep, both coding modes, graphs and summary")
    s.add_argument("--image", type=Path, help="photo (default: myphoto.jpeg)")
    s.add_argument("--audio", type=Path, help="5 s, 8 kHz, 8-bit WAV (default: test tone)")
    s.add_argument("--snr", type=float, nargs=3, default=(5, 11, 3), metavar=("MIN", "MAX", "STEP"))
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--out", type=Path, default=Path("output") / "team5")
    s.add_argument("--offset-hz", type=float, default=0)
    args = parser.parse_args()
    if args.command == "test":
        selftest()
        return
    lo, hi, step = args.snr
    if not np.isfinite([lo, hi, step, args.offset_hz]).all() or step < 0.001 or hi < lo:
        parser.error("Use finite ascending SNR limits and a step of at least 0.001 dB")
    snrs = np.round(np.arange(lo, hi + 1e-8, step), 3)
    print("Integrated BPSK link | media Es/N0 in dB | clean paging")
    rows = run_sweep(load_media(args.image, args.audio), None, snrs,
                     seed=args.seed, offset_hz=args.offset_hz)
    print()
    for row in rows:
        row.update(offset_hz=args.offset_hz, seed=args.seed)
    print(save_outputs(rows, args.out))
    print(f"\nResults in {args.out.resolve()}: overview.png, pictures.png, sweep.csv, summary.txt, audio/")


if __name__ == "__main__":
    main()
