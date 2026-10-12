"""Classify grids; no warp, interpolation, resize or writes are performed."""
import math


def inspect_grids(grids):
    if not grids:
        return {'status': 'BLOCKED', 'reason': 'No readable required rasters.', 'common_bounds': None}
    ref = grids[0]
    a, b, c, d, e, f = ref.transform
    counts = len({(g.crs, g.width, g.height, g.transform) for g in grids})
    result = {'reference': ref.to_dict(), 'raster_count': len(grids), 'unique_grids': counts,
              'common_bounds': None, 'mismatches': [], 'status': 'EXACT_MATCH'}
    if any(not g.crs for g in grids):
        return {**result, 'status': 'BLOCKED', 'reason': 'A required raster has no CRS.'}
    if any(not all(math.isfinite(v) for v in g.transform) or g.transform[0] <= 0 or g.transform[4] >= 0
           or abs(g.transform[1]) > 1e-10 or abs(g.transform[3]) > 1e-10 for g in grids):
        return {**result, 'status': 'BLOCKED', 'reason': 'Rotated, sheared or non-north-up grids are not supported.'}
    reprojection, fractional = [], []
    for g in grids:
        ga, _, gc, _, ge, gf = g.transform
        if g.crs != ref.crs or not math.isclose(ga, a, rel_tol=1e-10, abs_tol=1e-10) or not math.isclose(ge, e, rel_tol=1e-10, abs_tol=1e-10):
            reprojection.append(g.path)
        elif abs((gc-c)/a-round((gc-c)/a)) > 1e-6 or abs((gf-f)/e-round((gf-f)/e)) > 1e-6:
            fractional.append(g.path)
        if (g.crs, g.width, g.height, g.transform) != (ref.crs, ref.width, ref.height, ref.transform):
            result['mismatches'].append(g.path)
    if reprojection:
        return {**result, 'status': 'REPROJECT_REQUIRED', 'reason': 'CRS or pixel spacing differs; automatic phase resampling is not enabled.', 'reprojection_files': reprojection}
    left = max(g.bounds[0] for g in grids); bottom = max(g.bounds[1] for g in grids)
    right = min(g.bounds[2] for g in grids); top = min(g.bounds[3] for g in grids)
    result['union_bounds'] = [min(g.bounds[0] for g in grids), min(g.bounds[1] for g in grids),
                              max(g.bounds[2] for g in grids), max(g.bounds[3] for g in grids)]
    if left >= right or bottom >= top:
        return {**result, 'status': 'BLOCKED', 'reason': 'Required rasters have no common spatial coverage.'}
    if fractional:
        return {**result, 'status': 'ALIGNMENT_REQUIRED', 'common_bounds': [left, bottom, right, top],
                'reason': 'Pixel origins are not on the same integer lattice; lossless window cropping alone is insufficient.',
                'fractional_origin_files': fractional}
    # Snap inward on a single reference lattice; tolerance absorbs numeric roundoff only.
    x0 = math.ceil((left-c)/a-1e-7); x1 = math.floor((right-c)/a+1e-7)
    y0 = math.ceil((top-f)/e-1e-7); y1 = math.floor((bottom-f)/e+1e-7)
    if x1 <= x0 or y1 <= y0:
        return {**result, 'status': 'BLOCKED', 'reason': 'No complete common pixels remain after inward snapping.'}
    return {**result, 'status': 'EXACT_MATCH' if not result['mismatches'] else 'CROP_ONLY',
            'common_bounds': [c+x0*a, f+y1*e, c+x1*a, f+y0*e],
            'width': x1-x0, 'height': y1-y0, 'pixel_window': [x0, y0, x1-x0, y1-y0],
            'resolution': [a, -e], 'snap_policy': 'INWARD',
            'reason': 'All required raster grids match.' if not result['mismatches'] else
                      'Same CRS, spacing and integer pixel lattice. Lossless common-area cropping is possible. Select and save an analysis area, then run Check Data again.'}
