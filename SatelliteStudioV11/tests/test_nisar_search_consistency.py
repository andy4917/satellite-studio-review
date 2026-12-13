from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from satellite_studio_v4.input import research
from satellite_studio_v4.input.download import Download


@pytest.fixture
def panel(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(research.AreaMap, 'schedule', lambda self: None)
    view = research.Research(SimpleNamespace(root=tmp_path, data={}))
    view.area.setText('126.96, 36.97, 127.04, 37.03')
    yield view
    view.shutdown()
    view.deleteLater()
    app.processEvents()


def result(kind):
    filename = kind + '.h5'
    return {'features': [{'properties': {'fileName': filename, 'processingLevel': kind,
            'bytes': {filename: {'bytes': 12345}}}}]}


def test_out_of_order_queries_and_stale_selection(panel, monkeypatch):
    calls = []
    monkeypatch.setattr(research, 'background', lambda *args: calls.append(args))
    panel.find.click()
    panel.kind.setCurrentText('SME2')
    panel.find.click()
    calls[1][1](result('SME2'))
    panel.table.topLevelItem(0).setSelected(True)
    calls[0][1](result('GUNW'))
    assert panel.download.isEnabled()
    assert panel.table.selectedItems()[0].text(0) == 'SME2.h5'
    assert not panel.busy()
    panel.track.setText('132')
    assert not panel.download.isEnabled() and panel.table.topLevelItemCount() == 0
    panel.find.click()
    panel.track.setText('133')
    panel.find.click()
    calls[2][2]('old timeout')
    assert panel.searching and not panel.find.isEnabled()
    calls[3][2]('current timeout')
    assert not panel.searching and not panel.busy() and not panel.download.isEnabled()
    assert 'current timeout' in panel.status.text()


class BrowserFile(QObject):
    receivedBytesChanged = Signal()
    stateChanged = Signal()
    isPausedChanged = Signal()
    DownloadState = Download.DownloadState

    def downloadFileName(self): return 'GUNW.h5'
    def setDownloadFileName(self, name): pass
    def setDownloadDirectory(self, path): pass
    def accept(self): pass
    def totalBytes(self): return 8
    def receivedBytes(self): return 8
    def isPaused(self): return False
    def isFinished(self): return True
    def state(self): return self.DownloadState.DownloadCompleted


def test_browser_invalid_file_cannot_be_passed_to_input(panel, monkeypatch):
    calls, opened = [], []
    monkeypatch.setattr(research, 'background', lambda *args: calls.append(args))
    panel.input_ready.connect(opened.append)
    request = BrowserFile()
    panel.requested(request)
    folder = panel.project.root / 'downloads'
    folder.mkdir(exist_ok=True)
    (folder / 'GUNW.h5').write_bytes(b'\x89HDF\r\n\x1a\n')
    request.stateChanged.emit()
    panel.transfers.setCurrentItem(panel.transfers.topLevelItem(0))
    panel.use_download()
    assert panel.busy() and not opened
    work, _, failed = calls[0]
    with pytest.raises(ValueError) as exc:
        work()
    failed(str(exc.value))
    panel.use_download()
    assert not panel.busy() and not opened
    assert '입력 불가' in panel.transfers.currentItem().text(1)
