"""One Pluto, using its external TX and RX ports."""
import base64
from contextlib import ExitStack
from dataclasses import replace
import math
import secrets

import numpy as np

from functions.modulation.waveforms import Profile
from functions.packet_handling.packets import MAX_PAYLOAD
from functions.hardware.pluto_driver import load_adi
from transfer import Type, build_packet, inspect_frame, modem, modulate_packet, parse_packet


MAX_TRANSFER_BYTES = 32 * 1024
MAX_TILED_PHOTO_BYTES = 256 * 256 * 3
RGB_TILE_BYTES = 8 * 8 * 3
GRAY_TILE = bytes([128]) * RGB_TILE_BYTES

def recover_frame(samples, transmit, frame_length, profile):
    """Find a preamble in an unaligned RX buffer, then decode the packet."""
    if len(samples) < frame_length:
        return None
    samples = samples - np.mean(samples)
    prefix = transmit[:(modem.GUARD_SYMBOLS + len(modem.PREAMBLE_SYMBOLS)) * modem.SPS]
    size = 1 << (len(samples) + len(prefix) - 1).bit_length()
    correlation = np.fft.ifft(np.fft.fft(samples, size) * np.conj(np.fft.fft(prefix, size)))
    candidates = abs(correlation[:len(samples) - frame_length + 1])
    best = None
    pilot_profile = replace(profile, track_pilots=True) if profile.modulation == "64-QAM" else None
    for _ in range(min(8, len(candidates))):
        start = int(np.argmax(candidates))
        if candidates[start] == 0:
            break
        # A correlation peak can land a few samples from the best symbol timing.
        # Keep the timing that passes the CRC rather than trusting the peak alone.
        for offset in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5):
            aligned = start + offset
            if not 0 <= aligned < len(candidates):
                continue
            frame = inspect_frame(samples[aligned:aligned + frame_length], profile)
            if not frame.error:
                return frame
            if frame.error == "Payload CRC failed" and pilot_profile is not None:
                corrected = inspect_frame(samples[aligned:aligned + frame_length], pilot_profile)
                if not corrected.error:
                    return corrected
            if best is None or (best.error != "Payload CRC failed" and frame.error == "Payload CRC failed"):
                best = frame
        candidates[max(0, start - frame_length // 2):start + frame_length // 2] = 0
    return best


def run_rf_test(settings):
    if settings.get("confirmed") is not True:
        raise ValueError("Confirm the TX-to-RX cable and permitted test frequency.")
    profile = Profile(settings["modulation"], settings["rate"], int(settings["baud"]))
    if profile.baud < 100000:
        raise ValueError("Use at least 100 ksym/s for the Pluto RF test.")
    frequency = float(settings["mhz"])
    if not math.isfinite(frequency) or not 325 <= frequency <= 3800:
        raise ValueError("Enter an approved frequency in MHz between 325 and 3800.")
    center = round(frequency * 1e6)
    payload = base64.b64decode(settings["payload"], validate=True)
    tiled = settings.get("tiled_image") is True
    limit = MAX_TILED_PHOTO_BYTES if tiled else MAX_TRANSFER_BYTES
    if not 1 <= len(payload) <= limit:
        raise ValueError("Use a tiled photo up to 256 × 256 pixels." if tiled else "Choose data up to 32 KiB.")
    if tiled and len(payload) % RGB_TILE_BYTES:
        raise ValueError("Tiled RGB input must contain full 8 × 8 tiles.")
    chunk_size = RGB_TILE_BYTES if tiled else MAX_PAYLOAD

    radio = load_adi().Pluto(uri="ip:192.168.2.1")
    radio._ctx.set_timeout(2500)
    phy = radio._ctrl
    tx_power = phy.find_channel("altvoltage1", True).attrs["powerdown"]
    rx_power = phy.find_channel("altvoltage0", True).attrs["powerdown"]
    original_loopback = int(radio.loopback)
    if original_loopback not in (0, 1):
        raise RuntimeError("Disable the radio's current RF loopback mode first.")
    chunks = [payload[start:start + chunk_size] for start in range(0, len(payload), chunk_size)]
    session = secrets.randbits(32)
    kind = Type.IMAGE if settings.get("image") is True else Type.AUDIO
    # Keep the packet away from DC leakage while preserving its RF center.
    if_hz = profile.fs // 8
    attempts, peak = 0, 0.0
    received = []
    missing = []
    first_error = None
    detail = "Preamble not found"
    with ExitStack() as restore:
        for name in ("loopback", "sample_rate", "rx_rf_bandwidth", "tx_rf_bandwidth",
                     "tx_lo", "rx_lo", "tx_hardwaregain_chan0", "gain_control_mode_chan0", "rx_hardwaregain_chan0"):
            restore.callback(setattr, radio, name, getattr(radio, name))
        # Restore RX gain after manual mode has been selected, even if it started in AGC.
        restore.callback(setattr, radio, "gain_control_mode_chan0", "manual")
        restore.callback(setattr, rx_power, "value", rx_power.value)
        restore.callback(setattr, tx_power, "value", "1")
        restore.callback(radio.rx_destroy_buffer)
        restore.callback(radio.tx_destroy_buffer)
        tx_power.value = "1"
        radio.loopback = 0
        if int(radio.loopback) != 0:
            raise RuntimeError("Could not disable internal loopback.")
        radio.sample_rate = profile.fs
        radio.rx_rf_bandwidth = radio.tx_rf_bandwidth = profile.fs
        radio.rx_lo = radio.tx_lo = center - if_hz
        radio.tx_hardwaregain_chan0 = -55
        if not float(radio.tx_hardwaregain_chan0) <= -54:
            raise RuntimeError("TX attenuation readback failed. RF stays off.")
        radio.gain_control_mode_chan0 = "manual"
        radio.rx_hardwaregain_chan0 = 45
        radio.tx_cyclic_buffer = True
        rx_power.value = "0"
        tx_power.value = "0"
        for index, chunk in enumerate(chunks):
            packet = build_packet(kind, 1, 2, session, index, len(chunks), chunk, 1)
            frame = modulate_packet(packet, profile)
            waveform = np.concatenate((frame, np.zeros(1024, np.complex64)))
            phase = 2j * np.pi * if_hz / profile.fs
            tx_samples = waveform * np.exp(phase * np.arange(len(waveform)))
            radio.rx_buffer_size = 3 * len(waveform)
            detail = "Preamble not found"
            try:
                radio.tx(tx_samples * 2**14)
                for _ in range(4):
                    attempts += 1
                    samples = np.asarray(radio.rx(), dtype=np.complex64) / 2048
                    peak = max(peak, float(np.max(abs(samples))))
                    samples -= np.mean(samples)
                    baseband = samples * np.exp(-phase * np.arange(len(samples)))
                    recovered = recover_frame(baseband, waveform, len(frame), profile)
                    if recovered is None:
                        continue
                    if not recovered.error and recovered.packet == packet:
                        received.append(parse_packet(recovered.packet)[1])
                        break
                    detail = recovered.error or "Decoded packet did not match the transmitted packet"
            finally:
                radio.tx_destroy_buffer()
                radio.rx_destroy_buffer()
            if len(received) != index + 1:
                missing.append(index)
                if first_error is None:
                    first_error = detail
                if not tiled:
                    break
                received.append(GRAY_TILE)
    passed = not missing and len(received) == len(chunks)
    result = b"".join(received) if passed or tiled else None
    if passed:
        detail = "CRC passed and payload matched exactly"
    elif tiled:
        detail = f"{len(missing)} tiles missing · {first_error}"
    else:
        detail = f"Packet {missing[0] + 1} of {len(chunks)}: {first_error}"
    return dict(passed=passed, detail=detail, attempts=attempts,
                frequency_hz=center, modulation=profile.modulation, rate=profile.rate,
                baud=profile.baud, tx_bytes=len(payload), packets_passed=len(received) - len(missing) if tiled else len(received), missing_tiles=missing,
                packets_total=len(chunks), peak_dbfs=round(20 * math.log10(max(peak, 1e-12)), 1),
                received=base64.b64encode(result).decode() if result is not None else None)
