"""MintPy tool outputs stay project-local and retain explicit working folders."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.core.tools_panel import ToolsPanel
from satellite_studio_v4.platform.insar_adapter import InSARWorkspace
from satellite_studio_v4.platform.project import Project


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    widget = ToolsPanel()
    yield widget
    widget.close()
    widget.deleteLater()
    app.processEvents()


def test_legacy_projects_without_tool_setting_get_separate_output_folders(panel, tmp_path):
    first = Project.create(tmp_path / 'first', 'First', 'insar')
    second = Project.create(tmp_path / 'second', 'Second', 'insar')
    panel.bind_project(first)
    first_folder = Path(panel.cwd.text())
    panel.bind_project(second)
    second_folder = Path(panel.cwd.text())
    assert first_folder == first.root / 'tool_runs'
    assert second_folder == second.root / 'tool_runs'
    assert first_folder != second_folder


def test_explicit_working_folder_survives_workspace_capture_and_reopen(panel, tmp_path):
    project = Project.create(tmp_path / 'project', 'Tools', 'insar')
    panel.bind_project(project)
    chosen = tmp_path / 'chosen folder'
    panel.cwd.setText(str(chosen))
    spatial = SimpleNamespace(capture=lambda: None)
    workspace = SimpleNamespace(
        project=project, tools=panel, spatial=spatial,
        input_path=SimpleNamespace(text=lambda: ''),
        output_path=SimpleNamespace(text=lambda: str(project.root / 'analysis')),
        reference_date=SimpleNamespace(currentData=lambda: 'auto'),
        endstep=SimpleNamespace(currentData=lambda: 'velocity'),
        memory=SimpleNamespace(value=lambda: 4),
        extra_cfg=SimpleNamespace(toPlainText=lambda: ''),
        saved_area=lambda: None,
        nav=SimpleNamespace(currentRow=lambda: 1),
        pages=SimpleNamespace(currentWidget=lambda: None),
        research=object(), viewer=SimpleNamespace(info=None), last_run=None,
    )
    InSARWorkspace.capture(workspace)
    reopened = Project.open(project.path)
    assert reopened.data['insar_settings']['tool_working_folder'] == {
        'scope': 'external', 'path': str(chosen.resolve())}
    panel.bind_project(reopened)
    assert Path(panel.cwd.text()) == chosen.resolve()


def test_project_relative_tool_folder_follows_project_location(panel, tmp_path):
    project = Project.create(tmp_path / 'project', 'Tools', 'insar')
    project.data['insar_settings']['tool_working_folder'] = {
        'scope': 'project', 'path': 'custom_tool_runs'}
    panel.bind_project(project)
    assert Path(panel.cwd.text()) == project.root / 'custom_tool_runs'


def test_standalone_default_uses_v7_namespace(panel):
    assert Path(panel.cwd.text()) == Path.home() / 'Documents/SatelliteStudioV11/ToolRuns'
