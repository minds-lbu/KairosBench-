"""Research plane — training, evaluation and export of the C2 small multimodal model.

Never deployed. Torch and TensorFlow live here and only here; the runtime image of
ai/perception-service runs the exported weights in numpy.
"""
from ml import paths  # noqa: F401  (sys.path side effect)
