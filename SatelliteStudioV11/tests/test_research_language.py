"""Exercise the real language menu without patching Qt getters in the pytest process."""
import os
from pathlib import Path
import subprocess
import sys


def test_research_language_switch(tmp_path):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', SATELLITE_STUDIO_PROJECT_ROOT=str(tmp_path),
               LOCALAPPDATA=str(tmp_path / 'user'), PYTHONIOENCODING='utf-8')
    subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)], env=env,
                   check=True, timeout=75)


def exercise(root):
    from PySide6.QtCore import QSettings, QThreadPool, Qt
    from PySide6.QtWidgets import QApplication
    from satellite_studio_v4.app.window import Window
    from satellite_studio_v4.core.main_window import MainWindow
    from satellite_studio_v4.input.language import native
    from satellite_studio_v4.platform.data_research import DataResearch
    from satellite_studio_v4.platform.project import Project

    # This test examines presentation only. Do not load a WebEngine profile or contact ASF.
    DataResearch.ensure_profile = lambda self: None
    DataResearch.refresh_downloads = lambda self, **options: None
    MainWindow.auto_connect = lambda self: None
    app = QApplication([])
    window = Window(QSettings(str(root / 'ui.ini'), QSettings.IniFormat))
    project = Project.create(root / 'project', '검증 Result', 'insar')
    window.bind(project)
    panel = window.insar.research
    scene = 'S1_TEST_Result_격자-SLC'
    metadata = dict(properties=dict(sceneName=scene, fileID=scene, processingLevel='SLC',
                                    flightDirection='ASCENDING', startTime='2020-03-01T00:00:00Z'))
    panel.native.area.setText('POINT(126.7052 37.456)')
    panel.native.fill_products(panel.native.results, [metadata])
    panel.native.status.setText('3 results. Select one reference scene to find its ASF baseline stack. · 2 s elapsed')
    panel.notice = '2 / 3 files complete and verified.'
    panel.refresh_rows()
    panel.account.setText('ASF 계정 확인됨 · Result_검색')
    for lang in ('en', 'ko', 'en'):
        window.language.actions[lang].trigger()
        app.processEvents()
        ko = lang == 'ko'
        assert native(panel.native.retry_search, 'text') == ('검색 다시 시도' if ko else 'Retry search')
        assert native(panel.export_controls.start, 'text') == ('저장 범위로 내보내기' if ko else 'Export saved area')
        assert native(panel.summary, 'text') == ('파일 3개 중 2개 다운로드 및 검증 완료.' if ko else '2 / 3 files complete and verified.')
        assert native(panel.native.status,'text') == (
            '검색 결과 3건. 기준 장면 하나를 선택하면 SBAS 스택을 찾을 수 있습니다. · 2초 경과'
            if ko else '3 results. Select one reference scene to find its ASF baseline stack. · 2 s elapsed')
        assert native(panel.account, 'text') == (('ASF 계정 확인됨 · ' if ko else 'ASF account verified · ') + 'Result_검색')
        assert native(panel.hyp3.account_label, 'text') == ('HyP3 기본 · 검색 / 처리에서 로그인하세요.' if ko
                                                            else 'HyP3 Basic · Sign in through Search / Processing.')
        assert native(window.project_switcher, 'toolTip') == (
            '열린 프로젝트를 전환합니다. 작업 화면은 메모리에 유지됩니다.' if ko
            else 'Switch between open projects. Their workspaces stay in memory.')
        assert panel.native.area.text() == 'POINT(126.7052 37.456)'
        row = panel.native.results.topLevelItem(0)
        assert row.data(0, Qt.ItemDataRole.DisplayRole) == scene
        assert row.data(0, Qt.ItemDataRole.UserRole)['properties']['sceneName'] == scene
        assert project.data['name'] == '검증 Result'
    panel.shutdown()
    QThreadPool.globalInstance().waitForDone(20000)


if __name__ == '__main__':
    source = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(source), str(source / 'vendor')]
    exercise(Path(sys.argv[1]))
