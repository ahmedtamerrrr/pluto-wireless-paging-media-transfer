# Pluto wireless paging and media transfer

Install the simulation dependencies with `python -m pip install -r backend/requirements.txt`.
Run `python run_simulation.py` and open the local address printed in the terminal.
The Simulation tab uses a software channel. The 1 SDR Test tab uses the physical Pluto.

Run `python run_simulation.py --loopback --software` for a packet round trip in software.
On a host with compatible Analog Devices libiio drivers and pyadi-iio installed, run
`python run_simulation.py --loopback` for one Pluto's internal digital TX-to-RX loopback.
Use `--uri` to change the default USB Ethernet address. The test uses BPSK and verifies
a CRC and exact payload match. It powers down the TX oscillator during the test.
The test covers the digital path. An RF test requires a separate approved bench setup.

`frontend` contains the browser interface and demo media. `backend/functions`
groups the processing steps. Each test uses a short text packet by default.

## 1 SDR Test

Open the local app, then select **1 SDR Test**. Use the shared modulation, code
rate and raw data rate controls. Enter a message or upload a file up to 32 KiB.
Larger supported photos are resized to JPEG in the browser before sending. The app
sends numbered 256-byte packets and offers a preview and download after the
complete transfer passes CRC and byte-for-byte verification. Connect the Pluto TX and RX with a 50 Ω SMA cable. The app verifies the −55 dB TX setting before enabling RF. Enter the approved bench center frequency and
confirm the setup. This uses the external RF path with digital loopback off.

The result shows the CRC and exact payload check, RX buffer reads and the
measured digital RX peak in dBFS. Save the recovered file from the result.
The simulation channel settings apply only to the Simulation tab.

For photos, leave **Use gray tiles** checked to send independent 8 × 8 RGB
tiles. The app displays the received photo even when some packets fail their
CRC. Missing tiles are filled with gray. Clear the checkbox to transfer a
complete image file and require every packet before showing its preview.

**2450 MHz photo sweep** shows the prepared original and the twelve images
received through the Pluto's coax link at 100 ksym/s.

Choose 64, 128, 192 or 256 pixels square for tiled photos. These sizes send
64, 256, 576 or 1,024 packets. The 32 KiB limit applies to ordinary file transfers.

## Pluto hardware driver

Install compatible Analog Devices libiio drivers and run
`python -m pip install pyadi-iio` with the same Python used to launch the app.
On the original Windows project laptop the app also finds the existing
`Project/Pluto-Project-2/.venv` driver bundle automatically. For a bundle in
another location, set `PLUTO_DRIVER_ROOT` to the directory containing
`radio`, `iio026`, and `native`.
