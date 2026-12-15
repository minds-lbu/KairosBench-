# Rootdir marker. The agent runs the perception package where it lives (ai/perception-service),
# exactly as the Dockerfile copies it in — never a fork of it.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ai" / "perception-service"))
