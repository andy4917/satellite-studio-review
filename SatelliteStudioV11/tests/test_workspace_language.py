"""Exercise actual Qt labels, plots and product model during English/Korean switches."""
import os
import subprocess
import sys
from pathlib import Path


def test_workspace_language_roundtrip(tmp_path):
    # Language installs application-wide Qt hooks. Isolate them from other UI tests.
    root=Path(__file__).resolve().parents[1]
    env=dict(os.environ,QT_QPA_PLATFORM='offscreen',PYTHONPATH=str(root),PYTHONUTF8='1')
    result=subprocess.run([sys.executable,__file__,str(tmp_path)],env=env,cwd=root,
                          capture_output=True,encoding='utf-8',timeout=70)
    assert result.returncode==0,result.stdout+result.stderr


def check_widgets(folder):
    from types import SimpleNamespace
    from PySide6.QtCore import QSettings,Qt,QObject
    from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QPushButton,
                                   QComboBox,QTabWidget,QStackedWidget,QLabel)
    from satellite_studio_v4.input.language import Language,native
    from satellite_studio_v4.app.localization import install
    from satellite_studio_v4.analysis.mintpy_settings import MintPySettingsEditor,PARAMETERS
    from satellite_studio_v4.app.nisar_input import NisarInput
    from satellite_studio_v4.app.slope_view import PairView
    from satellite_studio_v4.app.result_products import ResultProducts
    from satellite_studio_v4.platform.spatial.workspace import SpatialWorkspace
    from satellite_studio_v4.app.workspace_locale import KO_EN
    app=QApplication.instance() or QApplication([])
    window=QMainWindow()
    window.state=QSettings(str(folder/'ui.ini'),QSettings.IniFormat)
    window.sessions={}
    window.editor_menus=[window.menuBar().addMenu('File')]
    window.hub=QWidget()
    window.setCentralWidget(window.hub)
    window.language=Language(window)
    install(window)
    settings=MintPySettingsEditor(window)
    spec=settings.toPlainText()
    empty=lambda:None
    workspace=SimpleNamespace(project=SimpleNamespace(root=folder),choose_files=empty,choose_folder=empty,
        remove_files=empty,show_research=empty,data_tabs=QTabWidget(),setup_tabs=QTabWidget(),
        check_button=QPushButton(),run_mintpy=QPushButton(),run_sme=QPushButton(),input_status=QLabel(),
        area_status=QLabel(),readiness=QLabel())
    nisar=NisarInput(workspace);nisar.setParent(window)
    plot=PairView(window)
    moran=SpatialWorkspace(SimpleNamespace(viewer=None))
    moran.setParent(window)
    ax=moran.graph.add_subplot(111)
    ax.set_title('Moran scatterplot',loc='left')
    ax.set_xlabel('Standardized LOS displacement z')
    ax.scatter([-1,1],[-.5,.5])
    ax.set_xlim(-1.2,.8)
    ui=QObject(window)
    ui.r=QWidget(window)
    QVBoxLayout(ui.r)
    ui.r.stack=QStackedWidget(ui.r);ui.r.sources=QComboBox(ui.r)
    ui.refresh_mode=empty
    ui.w=SimpleNamespace(viewer=SimpleNamespace(dataset=QComboBox(ui.r),result_file=QComboBox(ui.r),
                                                 info=SimpleNamespace(mask_mode='combined')))
    # Only the chooser is needed; no backend or actual SAR inversion is involved.
    original_refresh=ResultProducts.refresh
    ResultProducts.refresh=lambda *_:None
    try:products=ResultProducts(ui)
    finally:ResultProducts.refresh=original_refresh
    products.root=folder
    raw=folder/'timeseries_자료 Search.h5'
    for f in (raw,folder/'maskTempCoh.h5',folder/'avgSpatialCoh.h5'):f.touch()
    products.fill([raw],raw)
    maskdata=products.choice.currentData()
    assert maskdata=={'path':str(raw),'mode':'combined'}
    status=QLabel(window)
    for code in ('en','ko','en'):
        window.language.set_language(code)
        window.language.apply()
        status.setText('유효 사면 2 / 5 · 경사각 0.200° ~ 4.000°')
        expected=('Valid slopes 2 / 5 · Slope angle 0.200° ~ 4.000°' if code=='en' else '유효 사면 2 / 5 · 경사각 0.200° ~ 4.000°')
        assert native(status,'text')==expected,native(status,'text')
        assert native(workspace.run_sme,'text')==('2  Start soil moisture analysis' if code=='en' else '2  표층수분 분석 시작')
        assert plot.ax.get_ylabel()==('Height Y (m)' if code=='en' else '높이 Y (m)')
        assert ax.get_title(loc='left')==('Moran scatterplot' if code=='en' else 'Moran 산점도')
        assert ax.get_xlabel()==('Standardized LOS displacement z' if code=='en' else '표준화 LOS 변위 z')
        assert ax.get_xlim()==(-1.2,.8)
        assert settings.toPlainText()==spec
        for p in PARAMETERS:
            control=settings.controls[p.key]
            help_text=native(control,'toolTip').splitlines()
            assert help_text[:2]==[KO_EN[p.label] if code=='en' else p.label,p.key],help_text
            if p.modes:
                assert [native(control,'itemText',i) for i in range(control.count())]==list(p.modes)
        assert products.choice.currentData()==maskdata
        wording=native(products.choice,'itemText',products.choice.currentIndex())
        assert wording.startswith(raw.name+' · '),wording
        assert ('Temporal and mean spatial coherence display masks' if code=='en' else '시간 + 평균 공간 표시 마스크') in wording,wording
        assert products.choice.itemData(1,Qt.ToolTipRole).startswith(str(raw)+'\n')
    window.close()


if __name__=='__main__':
    check_widgets(Path(sys.argv[1]))
