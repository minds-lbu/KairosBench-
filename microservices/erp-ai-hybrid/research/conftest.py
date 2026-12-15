# Marks research/ as the pytest rootdir. ml.paths puts ai/device-sim and
# ai/perception-service on sys.path so the simulator, the oracle and the shared feature
# definition are imported from where they live — never copied.
import ml.paths  # noqa: F401
