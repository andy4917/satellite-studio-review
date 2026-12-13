"""Confine legacy RNG dependencies to a reproducible, restored context."""
from contextlib import contextmanager
from threading import RLock
import numpy as np
_lock=RLock()

@contextmanager
def seeded_legacy(seed):
    with _lock:
        state=np.random.get_state()
        try:
            np.random.seed(seed)
            yield
        finally:np.random.set_state(state)
