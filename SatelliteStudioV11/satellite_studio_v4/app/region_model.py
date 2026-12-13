"""Native-cell boundary editing; only fully painted enclosures become regions."""
from __future__ import annotations
import hashlib
import numpy as np
from scipy import ndimage


def brush_cells(cells, shape, size=1):
    """Square brush in original cell units, interpolated centres supplied by UI."""
    size = int(size)
    if not 1 <= size <= 31: raise ValueError('brush_size')
    result = set(); before = (size-1)//2; after = size//2
    for row, col in cells:
        row, col = int(row), int(col)
        for r in range(max(0, row-before), min(shape[0], row+after+1)):
            for c in range(max(0, col-before), min(shape[1], col+after+1)):
                result.add((r, c))
    return sorted(result)


def closed_regions(valid, boundary):
    """Eight-connected free cells must be cut off from the raster exterior.

    Missing source cells never substitute for a painted boundary. Using eight
    neighbours also rejects corner-only/diagonal gaps instead of sealing them.
    """
    valid = np.asarray(valid, bool); boundary = np.asarray(boundary, bool)
    if valid.ndim != 2 or boundary.shape != valid.shape: raise ValueError('grid_shape')
    # Missing samples are traversable, never a wall. An interior no-data hole
    # does not open an otherwise painted ring; only valid interior cells enter
    # the analysis. Users may explicitly paint a boundary on a no-data cell.
    free = ~boundary
    labels, _ = ndimage.label(free, structure=np.ones((3, 3), dtype=bool))
    exposed = np.zeros(valid.shape,bool)
    exposed[0, :] = exposed[-1, :] = True
    exposed[:, 0] = exposed[:, -1] = True
    rejected = np.unique(labels[exposed & free])
    labels[np.isin(labels, rejected)] = 0
    labels[~free | ~valid] = 0
    ids = [int(value) for value in np.unique(labels) if value]
    return [np.flatnonzero(labels.ravel() == value) for value in ids]


class RegionModel:
    def __init__(self, grid):
        self.grid = grid
        self.valid = np.asarray(grid.valid_mask, bool) & np.any(np.isfinite(grid.values), axis=0)
        self.boundary = np.zeros(grid.shape, dtype=bool)
        self.sectors = np.zeros(grid.shape, dtype=np.int64)
        self.names = {}; self.changes = []; self.next_id = 1
        self.undo_stack = []; self.redo_stack = []
        self.fingerprint = grid.fingerprint()

    def _snapshot(self):
        return (self.boundary.copy(), self.sectors.copy(), dict(self.names),
                [dict(change) for change in self.changes], self.next_id)

    def _load(self, state):
        self.boundary, self.sectors, self.names, self.changes, self.next_id = state

    def _checkpoint(self):
        self.undo_stack.append(self._snapshot()); self.redo_stack.clear()
        # At most 40 edits / 64 MiB of array snapshots, whichever is smaller.
        per_state = self.boundary.nbytes + self.sectors.nbytes
        limit = max(1, min(40, (64*1024*1024)//max(1, per_state)))
        self.undo_stack = self.undo_stack[-limit:]

    def detect(self):
        previous = self.sectors.ravel(); old_names = self.names
        old_sets = {int(i): np.flatnonzero(previous == i) for i in np.unique(previous) if i}
        signature = lambda cells: hashlib.sha256(cells.tobytes()).digest()
        exact = {signature(cells): i for i, cells in old_sets.items()}
        components = closed_regions(self.valid, self.boundary)
        overlaps = [set(int(i) for i in np.unique(previous[cells]) if i) for cells in components]
        split = {i for i in old_sets if sum(i in group for group in overlaps) > 1}
        sectors = np.zeros(self.grid.shape, dtype=np.int64); names = {}; changes = []
        for cells, ancestors in zip(components, overlaps):
            index = exact.get(signature(cells))
            if index is None:
                index = self.next_id; self.next_id += 1
                kind = 'merge' if len(ancestors) > 1 else 'split' if ancestors & split else 'changed' if ancestors else 'new'
                changes.append(dict(kind=kind, id=index, previous=sorted(ancestors)))
            sectors.ravel()[cells] = index
            names[index] = old_names.get(index, str(index))
        for old_id in old_sets:
            if not any(old_id in group for group in overlaps):
                changes.append(dict(kind='removed', id=old_id, previous=[old_id]))
        self.sectors = sectors; self.names = names; self.changes = changes

    def paint_cells(self, cells, erase=False, brush_size=1):
        cells = brush_cells(cells, self.grid.shape, brush_size)
        changed = [(r, c) for r, c in cells if self.boundary[r, c] != (not erase)]
        if not changed: return False
        self._checkpoint()
        rows, cols = zip(*changed); self.boundary[rows, cols] = not erase
        self.detect(); return True

    def diagonal_gap_cells(self):
        """Return exterior cells needed to seal corner-only painted joins.

        A thin diagonal stroke can surround cells under four-neighbour flood
        fill while leaking through its corners under the strict eight-neighbour
        detector. Only an existing pair of diagonally touching boundary cells
        is eligible. We paint the exterior side of that join, preserving every
        cell in the four-connected enclosed interior. Real edge-to-edge gaps,
        open strokes, raster edges and missing samples are never filled in.

        This is a preview only; the explicit repair operation below records one
        undo step. Missing interior cells participate in topology but a repair
        is offered only for components connected to enclosed valid samples.
        """
        free = ~self.boundary
        labels4, _ = ndimage.label(free)
        exposed = np.unique(np.concatenate((labels4[0], labels4[-1],
                                             labels4[:, 0], labels4[:, -1])))
        enclosed4 = free & ~np.isin(labels4, exposed)
        if not np.any(enclosed4 & self.valid): return []
        labels8, _ = ndimage.label(free, structure=np.ones((3, 3), bool))
        target_components = np.unique(labels8[enclosed4 & self.valid])
        interior = enclosed4 & np.isin(labels8, target_components)
        exterior = free & ~enclosed4
        additions = np.zeros(self.grid.shape, bool)
        boundary = self.boundary

        # Existing painted top-left / bottom-right corners; paint whichever
        # remaining corner is outside the enclosed four-connected interiors.
        joins = boundary[:-1, :-1] & boundary[1:, 1:]
        additions[1:, :-1] |= joins & interior[:-1, 1:] & exterior[1:, :-1]
        additions[:-1, 1:] |= joins & interior[1:, :-1] & exterior[:-1, 1:]
        # The opposite diagonal has the same rule.
        joins = boundary[:-1, 1:] & boundary[1:, :-1]
        additions[1:, 1:] |= joins & interior[:-1, :-1] & exterior[1:, 1:]
        additions[:-1, :-1] |= joins & interior[1:, 1:] & exterior[:-1, :-1]
        return [(int(row), int(col)) for row, col in np.argwhere(additions)]

    def repair_diagonal_gaps(self):
        """Explicitly seal existing diagonal joins, as one undoable edit."""
        cells = self.diagonal_gap_cells()
        if not cells: return 0
        self.paint_cells(cells)
        return len(cells)

    def rename(self, index, name):
        index = int(index); name = str(name).strip()
        if index not in self.names or not name or len(name) > 80: raise ValueError('region_name')
        if self.names[index] == name: return False
        self._checkpoint(); self.names[index] = name; return True

    def undo(self):
        if not self.undo_stack: return False
        self.redo_stack.append(self._snapshot()); self._load(self.undo_stack.pop()); return True

    def redo(self):
        if not self.redo_stack: return False
        self.undo_stack.append(self._snapshot()); self._load(self.redo_stack.pop()); return True

    def export_state(self):
        return dict(schema='SatelliteStudio.RegionPalette.v1', grid_fingerprint=self.fingerprint,
                    shape=list(self.grid.shape), boundary_indices=np.flatnonzero(self.boundary).tolist(),
                    sectors=self.sectors.ravel().tolist(), names={str(k): v for k, v in self.names.items()},
                    next_id=self.next_id)

    def restore_state(self, state):
        if state.get('schema') != 'SatelliteStudio.RegionPalette.v1' or state.get('grid_fingerprint') != self.fingerprint or state.get('shape') != list(self.grid.shape):
            raise ValueError('different_grid')
        ids = np.asarray(state.get('boundary_indices', []))
        raw = np.asarray(state.get('sectors', []))
        total = int(np.prod(self.grid.shape))
        if ids.ndim != 1 or (ids.size and (not np.issubdtype(ids.dtype, np.integer) or (ids < 0).any() or (ids >= total).any())):
            raise ValueError('invalid_state')
        if raw.shape != (total,) or not np.issubdtype(raw.dtype, np.integer) or (raw < 0).any():
            raise ValueError('invalid_state')
        boundary = np.zeros(self.grid.shape, bool); boundary.ravel()[ids.astype(int)] = True
        try:
            names = {int(k): str(v).strip() for k, v in state['names'].items()}
            next_id = int(state['next_id'])
        except (KeyError, TypeError, ValueError): raise ValueError('invalid_state') from None
        present = {int(i) for i in np.unique(raw) if i}
        if set(names) != present or any(not n or len(n) > 80 for n in names.values()) or next_id <= max(present, default=0):
            raise ValueError('invalid_state')
        detected = closed_regions(self.valid, boundary)
        sets = {tuple(np.flatnonzero(raw == index)) for index in present}
        if sets != {tuple(cells) for cells in detected}: raise ValueError('invalid_state')
        self._checkpoint()
        self.boundary = boundary; self.sectors = raw.astype(np.int64).reshape(self.grid.shape)
        self.names = names; self.next_id = next_id; self.changes = []

    def apply_payload(self):
        if not self.names or not np.any(self.sectors): raise ValueError('no_closed_regions')
        return dict(grid=self.grid, boundary=self.boundary.copy(), sectors=self.sectors.copy(), names=dict(self.names))
