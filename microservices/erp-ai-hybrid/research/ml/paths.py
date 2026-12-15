"""Import the simulator and the shared feature definition from where they live."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEVICE_SIM = REPO / "ai" / "device-sim"
PERCEPTION = REPO / "ai" / "perception-service"

for p in (DEVICE_SIM, PERCEPTION):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
