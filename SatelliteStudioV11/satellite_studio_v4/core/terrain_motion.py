"""Display-only date interpolation. Never modifies source or export meshes."""
import numpy as np
from vtkmodules.vtkCommonDataModel import vtkPolyData
from vtkmodules.util.numpy_support import vtk_to_numpy


def compatible(before, after):
    if not before or not before.get('deformed') or not after.get('deformed'):
        return False
    for key in ('source', 'dataset', 'dem', 'reference_date', 'step'):
        if before.get(key) != after.get(key):
            return False
    a, b = before['xyz'], after['xyz']
    return (a.shape == b.shape and
            np.array_equal(np.isfinite(a), np.isfinite(b)) and
            np.array_equal(before.get('base_xyz',a)[..., :2],after.get('base_xyz',b)[..., :2],equal_nan=True))


class MeshTransition:
    """Own temporary VTK buffers; endpoint meshes remain exact acquisition data."""
    def __init__(self, before, after, target, stride=1):
        self.mesh = vtkPolyData()
        self.mesh.DeepCopy(target)
        self.start = np.nan_to_num(before['xyz'][::stride, ::stride].reshape(-1, 3))
        self.end = vtk_to_numpy(target.GetPoints().GetData()).copy()
        self.points = vtk_to_numpy(self.mesh.GetPoints().GetData())
        self.start_values = before['values'][::stride, ::stride].ravel().copy()
        self.end_values = after['values'][::stride, ::stride].ravel().copy()
        self.scalars = vtk_to_numpy(self.mesh.GetPointData().GetArray('Result'))
        self.update(0)

    def update(self, fraction):
        t = float(np.clip(fraction, 0, 1))
        self.points[:] = self.start + t * (self.end - self.start)
        good = np.isfinite(self.start_values) & np.isfinite(self.end_values)
        self.scalars[:] = np.nan
        self.scalars[good] = self.start_values[good] + t * (self.end_values[good] - self.start_values[good])
        self.mesh.GetPoints().Modified()
        self.mesh.GetPointData().GetArray('Result').Modified()
        self.mesh.Modified()
