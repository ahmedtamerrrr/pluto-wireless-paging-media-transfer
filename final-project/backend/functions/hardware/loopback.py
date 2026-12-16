"""Single-Pluto digital loopback. RF antenna operation is not selected."""
import argparse
import numpy as np
from functions.hardware.pluto_driver import load_adi
from transfer import Type, build_packet, modulate_packet, inspect_frame, parse_packet, modem


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--uri", default="ip:192.168.2.1")
    parser.add_argument("--software", action="store_true")
    parser.add_argument("--text", default="Hello GUC from Pluto")
    args = parser.parse_args()
    data = args.text.encode()
    if not 1 <= len(data) <= 256:
        parser.error("Use 1 to 256 UTF-8 bytes")
    packet = build_packet(Type.AUDIO, 1, 2, 42, 0, 1, data, 1)
    iq = np.concatenate((modulate_packet(packet),np.zeros(1024,np.complex64)))
    print("TX:", args.text, "| BPSK, rate 1/2, CRC-32")
    def check(rx):
        frame = inspect_frame(rx)
        if frame.error or frame.packet != packet:
            print("Failed:", frame.error or "packet mismatch")
            return False
        print("RX:", parse_packet(frame.packet)[1].decode(), "| CRC passed, exact match")
        return True

    if args.software:
        print("Software check only")
        for offset in (0, 117, len(iq)//2, len(iq)-1):
            if not check(np.tile(iq,4)[offset:offset+3*len(iq)]):
                raise SystemExit(1)
        return

    radio = load_adi().Pluto(uri=args.uri)
    previous = radio.loopback
    if int(previous) not in (0, 1):
        raise RuntimeError("Disable the current RF loopback mode before running this test.")
    tx_power = radio._ctrl.find_channel("altvoltage1", True).attrs["powerdown"]
    saved_power = tx_power.value
    gain = radio.tx_hardwaregain_chan0
    fs = radio.sample_rate
    try:
        tx_power.value = "1"
        if tx_power.value.strip() != "1":
            raise RuntimeError("TX oscillator power-down could not be confirmed.")
        radio.tx_hardwaregain_chan0 = -89
        radio.sample_rate = int(modem.FS)
        radio.loopback = 1
        if int(radio.loopback) != 1:
            raise RuntimeError("Digital loopback not confirmed. Stopping.")
        radio.rx_buffer_size = 3*len(iq)
        radio.tx_cyclic_buffer = True
        try:
            radio.tx(iq*2**14)
            for attempt in range(4):
                if check(np.asarray(radio.rx(),dtype=np.complex64)/2048):
                    print("Pluto digital loopback passed")
                    return
            raise SystemExit("No valid hardware packet")
        finally:
            radio.tx_destroy_buffer()
            radio.rx_destroy_buffer()
    finally:
        radio.loopback = previous
        radio.sample_rate = fs
        radio.tx_hardwaregain_chan0 = gain
        tx_power.value = saved_power


if __name__ == "__main__":
    main()
