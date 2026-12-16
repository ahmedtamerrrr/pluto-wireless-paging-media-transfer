"""Team 5 (Student 1): Channel simulation (AWGN + frequency offset) at 1 MS/s."""

import argparse
from pathlib import Path
import numpy as np

SAMPLE_RATE_IQ = 1_000_000


def apply_frequency_offset(iq: np.ndarray, freq_offset_hz: float, fs: float = SAMPLE_RATE_IQ) -> np.ndarray:
    """Apply carrier frequency offset (CFO) in Hz to complex I/Q samples."""
    x = np.asarray(iq, dtype=np.complex128)
    n = np.arange(x.size, dtype=np.float64)
    return x * np.exp(1j * 2.0 * np.pi * freq_offset_hz * n / fs)


def add_awgn(
    iq: np.ndarray,
    snr_db: float,
    rng: np.random.Generator | None = None,
) -> np.ndarray:
    """Add complex white Gaussian noise for a target SNR (in dB) relative to signal power."""
    x = np.asarray(iq, dtype=np.complex128)
    if x.size == 0:
        return x.copy()

    gen = rng if rng is not None else np.random.default_rng()
    signal_power = float(np.mean(np.abs(x) ** 2))
    if signal_power == 0.0:
        return x.copy()

    snr_linear = 10.0 ** (snr_db / 10.0)
    noise_power = signal_power / snr_linear
    noise_std_per_branch = np.sqrt(noise_power / 2.0)

    noise = noise_std_per_branch * (
        gen.standard_normal(x.shape) + 1j * gen.standard_normal(x.shape)
    )
    return x + noise


def simulate_channel(
    iq: np.ndarray,
    snr_db: float,
    freq_offset_hz: float = 0.0,
    fs: float = SAMPLE_RATE_IQ,
    seed: int | None = None,
) -> np.ndarray:
    """Apply frequency offset followed by AWGN at the specified SNR (dB)."""
    rng = np.random.default_rng(seed)
    shifted = apply_frequency_offset(iq, freq_offset_hz=freq_offset_hz, fs=fs)
    return add_awgn(shifted, snr_db=snr_db, rng=rng)


def run_snr_sweep(
    iq: np.ndarray,
    freq_offset_hz: float = 5000.0,
    snr_values_db: tuple[float, ...] = (5.0, 10.0, 15.0, 20.0, 25.0),
    fs: float = SAMPLE_RATE_IQ,
    seed: int = 42,
) -> dict[float, np.ndarray]:
    """Generate channel-impaired I/Q arrays across SNR values from 5 to 25 dB."""
    results: dict[float, np.ndarray] = {}
    for idx, snr in enumerate(snr_values_db):
        results[snr] = simulate_channel(
            iq,
            snr_db=snr,
            freq_offset_hz=freq_offset_hz,
            fs=fs,
            seed=seed + idx,
        )
    return results


def _make_test_iq(num_samples: int = 100_000, fs: float = SAMPLE_RATE_IQ, tone_hz: float = 25_000.0) -> np.ndarray:
    """Create a synthetic complex tone test signal when no I/Q file is provided."""
    t = np.arange(num_samples, dtype=np.float64) / fs
    return np.exp(1j * 2.0 * np.pi * tone_hz * t)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="Optional .npy file containing 1D complex I/Q samples")
    parser.add_argument("--offset-hz", type=float, default=5000.0, help="Frequency offset in Hz (default: 5000)")
    parser.add_argument("--snr-min", type=float, default=5.0, help="Minimum SNR in dB (default: 5)")
    parser.add_argument("--snr-max", type=float, default=25.0, help="Maximum SNR in dB (default: 25)")
    parser.add_argument("--snr-step", type=float, default=5.0, help="SNR step in dB (default: 5)")
    parser.add_argument("--plot-out", type=Path, help="Optional path to save a summary plot PNG")
    args = parser.parse_args()

    if args.input is not None:
        iq = np.load(args.input)
    else:
        iq = _make_test_iq()

    snrs = tuple(np.arange(args.snr_min, args.snr_max + 1e-9, args.snr_step))
    sweep = run_snr_sweep(iq, freq_offset_hz=args.offset_hz, snr_values_db=snrs)

    for snr, noisy_iq in sweep.items():
        noise_est = noisy_iq - apply_frequency_offset(iq, args.offset_hz)
        measured_snr_db = 10.0 * np.log10(np.mean(np.abs(iq) ** 2) / np.mean(np.abs(noise_est) ** 2))
        print(f"Target SNR: {snr:5.1f} dB | Measured SNR: {measured_snr_db:5.2f} dB | Offset: {args.offset_hz} Hz")

    if args.plot_out is not None:
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(10, 4))
        axes[0].plot(np.real(iq[:200]), label="I (orig)")
        axes[0].plot(np.imag(iq[:200]), label="Q (orig)", alpha=0.75)
        axes[0].set_title("Input I/Q (first 200 samples)")
        axes[0].legend()

        sample_snr = snrs[0]
        impaired = sweep[sample_snr]
        axes[1].scatter(np.real(impaired[:2000]), np.imag(impaired[:2000]), s=4, alpha=0.5)
        axes[1].set_aspect("equal", "box")
        axes[1].set_title(f"I/Q Constellation @ {sample_snr:.0f} dB, {args.offset_hz:.0f} Hz")
        fig.tight_layout()
        args.plot_out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(args.plot_out, dpi=150)
        print(f"Saved plot to {args.plot_out}")


if __name__ == "__main__":
    main()