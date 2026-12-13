"""Official spatial regression adapters with explicit design and support."""
import numpy as np
from .common import number, result, mapped
from .core import weights, cancelled
IDS = {56}

def run(code, layer, p, event=None):
    if code not in IDS:
        raise ValueError('Analysis is not included in Version 1.0.')
    from .registry import weight_options
    report = {}
    arrays = {}
    units = {}
    W = None
    W, ids, wi = weights(layer, **weight_options(p))
    n = len(ids)
    if n > 1500:
        raise ValueError('RESOURCE_LIMIT: exact symmetric eigenanalysis supports 1,500 cells.')
    A = (W.toarray() + W.T.toarray()) / 2
    A -= A.mean(axis=0)[None, :]
    A -= A.mean(axis=1)[:, None]
    # H A H also has a trivial constant eigenvector. Solve only on 1-perp,
    # retaining genuine, nonconstant zero modes even for a disconnected graph.
    from scipy.linalg import helmert
    basis = helmert(n, full=False)
    vals, reduced = np.linalg.eigh(basis @ A @ basis.T)
    vecs = basis.T @ reduced
    k = number(p, 'clusters', 3, minimum=1, maximum=n - 1, integer=True)
    order = np.argsort(vals)[::-1][:k]
    E = vecs[:, order]
    for j in range(k):
        pivot = np.argmax(np.abs(E[:, j]))
        E[:, j] *= 1 if E[pivot, j] >= 0 else -1
        arrays[f'map_eigenvector_{j + 1}'] = mapped(layer, ids, E[:, j])
        units[f'map_eigenvector_{j + 1}'] = '1'
    if not np.allclose(E.mean(0), 0, atol=1e-12) or not np.isfinite(E).all() or np.any(E.std(0) <= 0):
        raise ValueError('Invalid spatial eigenvectors.')
    report.update(max_abs_mean=float(np.max(np.abs(E.mean(0)))), variant='centered symmetric Moran operator H ((W+W.T)/2) H; not PCNM distance truncation', weights=wi, eigenvalues=vals[order].tolist(), eigen_residual_norm=float(np.linalg.norm(A @ E - E * vals[order])), orthogonality_error=float(np.linalg.norm(E.T @ E - np.eye(k))), selection='largest algebraic eigenvalues; no response-based selection or fitted causal effects')
    cancelled(event)
    out = result(f'S{code:03d}', arrays, units, **report)
    out['weights'] = W
    return (layer, out)
