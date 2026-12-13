"""Small, dependency-free Matplotlib date-series hover annotations.

Register the plotted samples, not resampled screen coordinates, so annotations
always report a real stored value. Disconnect before clearing a figure.
"""
from __future__ import annotations
import datetime as dt
import numpy as np
from matplotlib import dates as mdates


class SeriesHover:
    def __init__(self, canvas, tolerance=14):
        self.canvas = canvas
        self.tolerance = float(tolerance)
        self.series = []
        self.annotations = {}
        self._connection = canvas.mpl_connect('motion_notify_event', self._motion)
        self._leave_connection = canvas.mpl_connect('figure_leave_event', self._hide)

    def add_series(self, line, dates, values, name, unit='mm', kinds=None, notes=None):
        dates = np.asarray(dates)
        values = np.asarray(values, dtype=float)
        if dates.ndim != 1 or values.ndim != 1 or len(dates) != len(values):
            raise ValueError('Hover dates and values must be matching vectors.')
        parsed = np.asarray(dates, dtype='datetime64[ms]')
        x = np.asarray(mdates.date2num(parsed), dtype=float)
        n = len(values)
        def labels(value):
            if value is None: return [''] * n
            if isinstance(value, str): return [value] * n
            result = list(value)
            if len(result) != n: raise ValueError('Hover labels must match the series length.')
            return result
        self.series.append(dict(line=line, x=x, y=values, dates=parsed,
            name=str(name), unit=str(unit), kinds=labels(kinds), notes=labels(notes)))
        axis = line.axes
        if axis not in self.annotations:
            annotation = axis.annotate('', (0, 0), xytext=(12, 12), textcoords='offset points',
                fontsize=9, zorder=10000, bbox=dict(boxstyle='round,pad=0.4', fc='#fffde8', ec='#777', alpha=.97),
                color='#111', annotation_clip=False)
            annotation.set_visible(False)
            self.annotations[axis] = annotation
        return line

    def _hide(self, event=None):
        changed = False
        for annotation in self.annotations.values():
            if annotation.get_visible(): annotation.set_visible(False); changed = True
        if changed: self.canvas.draw_idle()

    def _motion(self, event):
        axes = event.inaxes
        if event.x is None or event.y is None:
            self._hide()
            return
        if axes is None:
            # MouseEvent truncates display coordinates to integer pixels.
            # A real endpoint on a fractional axes edge can land just outside.
            axes = next((ax for ax in self.annotations
                         if ax.get_visible() and ax.bbox.padded(1).contains(event.x, event.y)), None)
        if axes not in self.annotations:
            self._hide()
            return
        best = None
        hits = []
        for item in self.series:
            if item['line'].axes is not axes or not item['line'].get_visible(): continue
            valid = np.isfinite(item['x']) & np.isfinite(item['y'])
            indices = np.flatnonzero(valid)
            if not len(indices): continue
            points = axes.transData.transform(np.column_stack((item['x'][valid], item['y'][valid])))
            distances = np.hypot(points[:, 0] - event.x, points[:, 1] - event.y)
            i = int(np.argmin(distances)); distance = float(distances[i])
            if distance <= self.tolerance:
                hit = distance, item, int(indices[i])
                hits.append(hit)
                if best is None or distance <= best[0]: best = hit
        if best is None:
            # A long visible segment is also a useful hit target. Report its
            # nearest endpoint's real date/value, never invent an InSAR sample.
            for item in self.series:
                line = item['line']
                if line.axes is not axes or not line.get_visible() or str(line.get_linestyle()).lower() in ('none', '', ' '): continue
                valid = np.isfinite(item['x']) & np.isfinite(item['y'])
                starts = np.flatnonzero(valid[:-1] & valid[1:])
                if not len(starts): continue
                points = axes.transData.transform(np.column_stack((item['x'], item['y'])))
                p, q = points[starts], points[starts+1]
                vector = q-p
                length = np.einsum('ij,ij->i', vector, vector)
                fraction = np.clip(np.einsum('ij,ij->i', np.array([event.x, event.y])-p, vector) / np.maximum(length, 1e-12), 0, 1)
                nearest = p + fraction[:, None] * vector
                distance = np.hypot(nearest[:, 0]-event.x, nearest[:, 1]-event.y)
                index = int(np.argmin(distance)); candidate = float(distance[index])
                if candidate <= self.tolerance:
                    endpoint = starts[index] + (1 if fraction[index] > .5 else 0)
                    hit = candidate, item, int(endpoint)
                    hits.append(hit)
                    if best is None or candidate <= best[0]: best = hit
        if best is None:
            self._hide(); return
        _, item, index = best
        for axis, annotation in self.annotations.items():
            if axis is not axes: annotation.set_visible(False)
        annotation = self.annotations[axes]
        annotation.xy = (item['x'][index], item['y'][index])
        date = str(item['dates'][index].astype('datetime64[D]'))
        # Coincident curves must remain readable: a later-drawn plate/cell
        # must not hide an identical group mean. Only include actual registered
        # samples for the nearest hit date; do not interpolate another series.
        entries = []
        seen = {}
        for _, candidate, candidate_index in sorted(hits, key=lambda hit: hit[0]):
            candidate_date = str(candidate['dates'][candidate_index].astype('datetime64[D]'))
            if candidate_date != date: continue
            kind = str(candidate['kinds'][candidate_index] or '')
            identity = (candidate['name'], candidate_date, kind)
            if identity in seen:
                prior = seen[identity]
                old, old_index, _ = entries[prior]
                if candidate['notes'][candidate_index] and not old['notes'][old_index]:
                    entries[prior] = (candidate, candidate_index, kind)
                continue
            seen[identity] = len(entries)
            entries.append((candidate, candidate_index, kind))
        rows = [date]
        for candidate, candidate_index, kind in entries[:6]:
            label = f"{candidate['name']}: {candidate['y'][candidate_index]:,.4f} {candidate['unit']}"
            if kind: label += ' · ' + kind
            rows.append(label)
            if candidate['notes'][candidate_index]: rows.append(str(candidate['notes'][candidate_index]))
        if len(entries) > 6: rows.append(f'+ {len(entries)-6} more')
        annotation.set_text('\n'.join(rows))
        # Keep the box inside the figure when pointing near its upper/right edge.
        right = event.x > self.canvas.get_width_height()[0] * .65
        top = event.y > self.canvas.get_width_height()[1] * .65
        annotation.set_position((-12 if right else 12, -12 if top else 12))
        annotation.set_ha('right' if right else 'left')
        annotation.set_va('top' if top else 'bottom')
        annotation.set_visible(True)
        self.canvas.draw_idle()

    def disconnect(self):
        self.canvas.mpl_disconnect(self._connection)
        self.canvas.mpl_disconnect(self._leave_connection)
        self.series.clear()
        for annotation in self.annotations.values():
            try: annotation.remove()
            except (ValueError, NotImplementedError): pass
        self.annotations.clear()
