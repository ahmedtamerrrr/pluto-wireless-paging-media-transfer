"""Load pyadi-iio, including this project's local Windows driver bundle."""
from importlib import import_module, util
import os
from pathlib import Path
import sys


_dll_directory = None


def load_adi():
    global _dll_directory
    bundle = os.getenv("PLUTO_DRIVER_ROOT")
    if bundle:
        driver_root = Path(bundle)
    else:
        project = Path(__file__).resolve().parents[3]
        driver_root = project.parent / "Project" / "Pluto-Project-2" / ".venv"

    if (bundle or util.find_spec("adi") is None) and (driver_root / "radio" / "adi").is_dir():
        bindings = [driver_root / "iio026", driver_root / "radio"]
        for path in reversed(bindings):
            if str(path) not in sys.path:
                sys.path.insert(0, str(path))
        native = driver_root / "native" / "Windows-VS-2019-x64"
        if os.name == "nt" and native.is_dir() and _dll_directory is None:
            _dll_directory = os.add_dll_directory(str(native))
            os.environ["PATH"] = str(native) + os.pathsep + os.environ.get("PATH", "")
    try:
        return import_module("adi")
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            "Pluto driver unavailable. Install pyadi-iio and compatible Analog Devices libiio "
            "drivers, or set PLUTO_DRIVER_ROOT to the local driver bundle. See the README."
        ) from exc
