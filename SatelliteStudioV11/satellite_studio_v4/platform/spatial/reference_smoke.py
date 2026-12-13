"""Opt-in archived Moran table reproduction through source or packaged UI.

Caller supplies an evidence manifest in the QA output directory. This path is
only entered by the explicit --spatial-real-test command, never normal use.
"""
import csv,json,hashlib,traceback
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PySide6.QtCore import QTimer
from .workspace import SpatialWorkspace
from .data import fingerprint,unchanged
from .storage import clean_json

def start(app,output,source):
    from ..project import Project
    root=Path(output).resolve();source=Path(source).resolve()
    spec=json.loads((root/'reference-input.json').read_text(encoding='utf-8'))
    table=Path(spec['reference_csv']);mask=Path(spec['mask_path'])
    before=[fingerprint(p) for p in (source,mask,table)]
    references=list(csv.DictReader(table.open(encoding='utf-8-sig')))[:6]
    w=SpatialWorkspace(SimpleNamespace(viewer=SimpleNamespace(info=SimpleNamespace(path=source))))
    app._reference_qa=w;w.bind_project(Project.create(root/'project','Archived Moran reproduction'));w.resize(1500,940);w.show()
    evidence=dict(reference_csv=str(table),input_files=before,reference_I=float(references[0]['moran_I']),
        comparison='Exact archived support and neighbours; full numerical differences reported; displayed I compared at four decimal places.')
    def ok(name,value):
        evidence[name]=bool(value)
        if not value:raise AssertionError(name)
    def choose(key,value):w.fields[key].setCurrentIndex(w.fields[key].findData(value))
    def data():
        w.use_current();w.mask.setText(str(mask));w.zero.setChecked(spec['keep_zero']);w.check_button.click()
    def global_run():
        ok('archived_support_exact',hashlib.sha256(w.checked_layer.valid.tobytes()).hexdigest()==spec['mask_sha256'])
        ok('archived_valid_count',int(w.checked_layer.valid.sum())==spec['valid_count'])
        choose('input_map','selected');choose('kind','square');choose('normalization','row')
        w.fields['radius'].setText('20');w.fields['inner'].setText('0');w.fields['permutations'].setText('0');w.run_button.click()
    def global_done():
        from esda import Moran
        from .autocorrelation import pysal_weights
        ok('global_button_completed',w.result is not None and w.result['report']['method_id']=='S008')
        r=w.result['report'];oracle=Moran(w.layer.values[w.layer.valid],pysal_weights(w.result['weights']),transformation='R',permutations=0)
        evidence.update(actual_I=r['I'],absolute_difference=abs(r['I']-evidence['reference_I']),pysal_I=float(oracle.I),global_report=r)
        ok('matches_independent_PySAL',np.isclose(r['I'],oracle.I,rtol=0,atol=1e-12))
        ok('matches_reference_to_four_decimals',round(r['I'],4)==round(evidence['reference_I'],4))
        ok('same_neighbour_count',abs(r['weights']['neighbours_mean']-float(references[0]['mean_available_neighbors']))<1e-12)
        line=w.graph.axes[0].lines[0];slope=np.diff(line.get_ydata())[0]/np.diff(line.get_xdata())[0]
        ok('visible_slope_equals_I',np.isclose(slope,r['I'],rtol=0,atol=1e-12))
        w.graph_canvas.draw();w.grab().save(str(root/'archived-moran.png'));w.save_button.click()
    def rings_run():
        w.method.setCurrentIndex(w.method.findData('S009'));choose('geometry','square');choose('normalization','row');choose('bin_type','ring')
        w.fields['radii'].setText(','.join(row['distance_m'] for row in references));w.fields['permutations'].setText('0');w.run_button.click()
    def rings_done():
        ok('rings_button_completed',w.result is not None and w.result['report']['method_id']=='S009')
        rows=w.result['report']['rows'];comparison=[]
        for r,ref in zip(rows,references):
            expected=float(ref['moran_I']);comparison.append(dict(distance_m=r['radius_m'],reference_I=expected,actual_I=r['I'],absolute_difference=abs(r['I']-expected)))
        evidence['ring_comparison']=comparison
        ok('all_six_rings_match_to_four_decimals',len(comparison)==6 and all(round(r['actual_I'],4)==round(r['reference_I'],4) for r in comparison))
        w.graph_canvas.draw();w.grab().save(str(root/'archived-rings.png'));unchanged(before);ok('reference_sources_unchanged',True)
        (root/'reference-checks.json').write_text(json.dumps(clean_json(evidence),ensure_ascii=False,indent=2),encoding='utf-8');w.close();app.exit(0)
    steps=[data,global_run,global_done,rings_run,rings_done]
    def tick():
        try:
            if not w.running and steps:steps.pop(0)()
            if steps or w.running:QTimer.singleShot(150,tick)
        except Exception:
            (root/'error.txt').write_text(traceback.format_exc(),encoding='utf-8');app.exit(1)
    QTimer.singleShot(100,tick);QTimer.singleShot(180000,lambda:app.exit(2))
