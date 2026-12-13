from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from satellite_studio_v4.core import result_folders as folders
from satellite_studio_v4.core.main_window import MainWindow
from satellite_studio_v4.input.workspace import Workspace
from satellite_studio_v4.platform.project import Project


@pytest.fixture
def window(tmp_path,monkeypatch):
    w = NS(project=Project(tmp_path/'project.json',dict(nisar={})),viewer=NS(info=None),
           job=NS(active=False),last_run=None,opened=[],errors=[])
    def open_url(url):
        assert url.isLocalFile()
        w.opened.append(Path(url.toLocalFile()))
        return True
    monkeypatch.setattr(folders,'QDesktopServices',NS(openUrl=open_url))
    monkeypatch.setattr(folders,'QMessageBox',NS(warning=lambda *a:w.errors.append(a[-1])))
    return w


def product(folder, name='velocity.h5', filetype='velocity'):
    folder.mkdir(parents=True,exist_ok=True)
    p = folder/name
    p.touch()
    return NS(path=str(p),attrs={'FILE_TYPE':filetype})


@pytest.mark.parametrize('method',[MainWindow.open_run,Workspace.open_run])
def test_empty_project_does_not_open_cwd_or_create_output(window,method):
    w = window
    root = w.project.root
    w.last_run = ''
    assert method(w)
    assert w.opened == [root] and not list(root.iterdir())
    (root/'analysis').mkdir()
    assert method(w) and w.opened[-1] == root/'analysis'
    w.project = None
    w.last_run = '.'
    assert not method(w) and len(w.opened) == 2 and len(w.errors) == 1


def test_insar_selected_result_beats_validation_cwd_and_job_has_priority(window):
    w = window
    root = w.project.root
    current = root/'새 결과 1 # 測定'
    run = root/'validation'
    run.mkdir()
    w.last_run = str(run)
    w.viewer.info = product(current)
    assert MainWindow.open_run(w) and w.opened[-1] == current
    w.job.active = True
    assert MainWindow.open_run(w) and w.opened[-1] == run


def test_insar_track_switch_and_fusion_selection(window):
    w = window
    asc, desc = (w.project.root/'analysis'/track/'run' for track in ('ASC','DESC'))
    w.viewer.info = product(asc)
    w.last_run = str(asc)
    desc.mkdir(parents=True)
    w.v3_tracks = NS(active='DESC',state={'DESC':dict(last_run=str(desc))})
    assert MainWindow.open_run(w) and w.opened[-1] == desc
    w.v3_results = NS(key='east')
    fusion = w.project.root/'fusion'
    w.v3_multi = NS(paths={'east':product(fusion,'timeseries_east.h5').path})
    assert MainWindow.open_run(w) and w.opened[-1] == fusion


def test_selected_document_folder(window):
    w = window
    w.viewer.info = product(w.project.root/'previous')
    path = product(w.project.root/'new'/'pic','preview.png').path
    w.v4_result_ui = NS(products=NS(companion=Path(path)))
    assert MainWindow.open_run(w) and w.opened[-1] == Path(path).parent


@pytest.mark.parametrize('method',[MainWindow.open_run,Workspace.open_run])
def test_visible_list_selection_precedes_old_viewer(window,method):
    w = window
    w.viewer.info = product(w.project.root/'old')
    path = product(w.project.root/'highlighted').path
    item = NS(isSelected=lambda:True,data=lambda role:path)
    w.results = NS(isVisible=lambda:True,currentItem=lambda:item)
    assert method(w) and w.opened[-1] == Path(path).parent
    w.results.isVisible = lambda:False
    assert method(w) and w.opened[-1] == w.project.root/'old'


def test_nisar_uses_selected_kind_and_uncorrected_comparison(window):
    w = window
    gunw = w.project.root/'analysis'/'nisar_01'
    sme = w.project.root/'analysis'/'sme2_02'
    product(sme,'soil_moisture.h5','soilMoisture')
    w.viewer.info = product(gunw/'uncorrected')
    w.project.data['nisar'].update(last_mintpy=w.project.location(gunw),
                                    last_sme2=w.project.location(sme))
    w._v6_result_kind = 'displacement'
    assert Workspace.open_run(w) and w.opened[-1] == gunw/'uncorrected'
    w._v6_result_kind = 'soil'
    assert Workspace.open_run(w) and w.opened[-1] == sme
    w.job = NS(active=True,folder=gunw)
    assert Workspace.open_run(w) and w.opened[-1] == gunw


def test_nisar_missing_file_and_invalid_project_reference(window):
    w = window
    w._v6_result_kind = 'soil'
    w._v6_results_by_kind = dict(soil=dict(path=str(w.project.root/'missing.h5')))
    w.project.data['nisar']['last_sme2'] = {'scope':'project','path':'../'}
    assert Workspace.open_run(w) and w.opened[-1] == w.project.root


def test_shell_failure_visible_without_second_launch(window,monkeypatch):
    w = window
    def rejected(url):
        w.opened.append(url)
        return False
    monkeypatch.setattr(folders,'QDesktopServices',NS(openUrl=rejected))
    assert not MainWindow.open_run(w)
    assert len(w.opened) == len(w.errors) == 1
    assert str(w.project.root) in w.errors[0]
