"""Render the SKATER panel on Qt's OFFSCREEN backend; never opens a desktop UI."""
import os
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
import sys, argparse, json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase,QFont
from satellite_studio_v4.analysis.plates import PlateGrid
from satellite_studio_v4.app.plate_edit import group_regions
from satellite_studio_v4.app.skater_panel import SkaterPanel
from satellite_studio_v4.app.theme import install
from satellite_studio_v4.platform.presentation import configure_app,register_surface


def main(out,timeseries=None,reference=None):
    out.mkdir(parents=True,exist_ok=True)
    if timeseries:
        import h5py
        with h5py.File(timeseries,'r') as f:
            values=f['timeseries'][:]
            dates=tuple(d.decode() for d in f['date'][:]);a=dict(f.attrs)
        data=json.loads(reference.read_text('utf-8'));lookup={b['id']:b for b in data['blocks']}
        sectors=np.zeros(values.shape[1:],int);names={}
        for n,s in enumerate([str(i)+l for l in 'ABCDEF' for i in range(1,5)],1):
            names[n]=s
            for c in lookup[s]['cells']:sectors.ravel()[c[0]]=n
        g=PlateGrid(values,sectors>0,(float(a['X_STEP']),0,float(a['X_FIRST']),0,float(a['Y_STEP']),float(a['Y_FIRST'])),
            'EPSG:'+str(a['EPSG']),dates,'m',sectors,{'component':'LOS','orbit':'ASCENDING'})
    else:
        rates=np.tile([-.1,-.1,-.1,-.13,-.13,-.13,-.18,-.18,-.18],(3,1))
        g=PlateGrid(np.array([rates*i for i in range(8)]),np.ones(rates.shape,bool),
            (20.,0.,288600.,0.,-20.,4162500.),'EPSG:32652',tuple(f'{y}0101' for y in range(2019,2027)),
            'm',source={'component':'LOS','orbit':'ASCENDING'})
        names={1:'1A'}
    result=group_regions(g,3,threshold_m=.025,start_year=2019,end_year=2025)
    install();app=QApplication.instance() or QApplication([])
    assert app.platformName()=='offscreen'
    # The Windows offscreen plugin does not enumerate desktop system fonts.
    # Register the existing Windows fonts explicitly for readable Korean QA.
    for font in ('malgun.ttf','malgunbd.ttf','segoeui.ttf','segoeuib.ttf'):
        font_path=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/font
        if font_path.exists():QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont('Malgun Gothic',10))
    configure_app(app,'dark')
    panel=SkaterPanel();register_surface(panel);panel.osm.setChecked(False)
    panel.resize(1400,900);panel.set_grid_object(g);panel.set_region_context(None,names)
    panel._done('groups',result);panel.show()
    for _ in range(5):app.processEvents()
    assert panel.start_year.value()==2019 and panel.end_year.value()==2025
    assert panel.k.value()==3 and panel.radius.value()==120
    assert panel.threshold.value()==2.5 and panel.threshold.suffix()==' cm/년'
    assert panel.merge.isChecked() and panel.mode.currentData()=='cell'
    assert len(panel._indices())==7
    panel.controls.verticalScrollBar().setValue(0)
    for _ in range(3):app.processEvents()
    assert panel.grab().save(str(out/'01_skater_years.png'))
    panel.views.setCurrentIndex(2)
    panel.controls.ensureWidgetVisible(panel.threshold,0,80)
    for _ in range(3):app.processEvents()
    assert panel.group_table.horizontalHeaderItem(3).text()=='마지막 해 평균 (cm/년)'
    for row,grow in enumerate(result['groups']):
        assert panel.group_table.item(row,3).text()==f"{grow['mean_annual_los_m_per_year']*100:.3f}"
    assert panel.grab().save(str(out/'02_skater_annual_table.png'))
    panel.views.setCurrentIndex(0);panel.map.fit_labels(g.sector_ids)
    for _ in range(3):app.processEvents()
    assert panel.grab().save(str(out/'03_skater_fit_regions.png'))
    report={'platform':app.platformName(),'size':[panel.width(),panel.height()],
        'groups':panel.group_table.rowCount(),'selected_initial_dates':[g.dates[i] for i in panel._indices()],
        'start_year':2019,'end_year':2025,'threshold_display':panel.threshold.text(),
        'threshold_engine_m_per_year':panel.threshold.value()/100,'group_table_unit':panel.group_table.horizontalHeaderItem(3).text(),
        'all_group_table_values_match_annual_means':True,'source_component':g.source['component'],
        'screenshots':['01_skater_years.png','02_skater_annual_table.png','03_skater_fit_regions.png']}
    (out/'checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    panel.close();app.processEvents()
    print(json.dumps(report,ensure_ascii=True))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--timeseries',type=Path);p.add_argument('--reference',type=Path)
    a=p.parse_args();assert bool(a.timeseries)==bool(a.reference)
    main(a.out,a.timeseries,a.reference)
