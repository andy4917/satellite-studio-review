"""Narrow, version-guarded engine fixes. Never writes into the MintPy installation."""
import importlib.metadata
import inspect


def apply(tool):
    if tool == 'spatial_average.py' and importlib.metadata.version('mintpy') == '1.6.4':
        from mintpy.utils import utils1
        source = inspect.getsource(utils1.spatial_average)
        old = 'meanList = np.nanmean(data)'
        if source.count(old) == 1:
            # MintPy indexes meanList while writing a 2D result, but nanmean returns
            # a scalar. Wrap it without changing the numerical mean or masks.
            fixed = source.replace(old, 'meanList = np.atleast_1d(np.nanmean(data))')
            fixed = fixed.replace('np.loadtxt(fname, dtype=bytes)', 'np.loadtxt(fname, dtype=bytes, ndmin=2)')
            exec(compile(fixed, '<SatelliteStudio MintPy 1.6.4 spatial_average compatibility>', 'exec'), utils1.__dict__)
            print('[Satellite Studio] Applied MintPy 1.6.4 2D spatial-average scalar compatibility fix.')
