"""Start the Pluto simulation, or check one Pluto in digital loopback."""
import runpy
import sys
from pathlib import Path

backend = Path(__file__).resolve().parent / "backend"
sys.path.insert(0, str(backend))

if "--loopback" in sys.argv[1:]:
    sys.argv.remove("--loopback")
    runpy.run_module("functions.hardware.loopback", run_name="__main__")
else:
    runpy.run_module("server", run_name="__main__")
