from types import SimpleNamespace
from itertools import combinations

from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractButton, QComboBox, QLabel, QLineEdit, QWidget

from satellite_studio_v4.platform.spatial.workspace import SpatialWorkspace


def test_moran_settings_use_full_rows_when_narrow_and_keep_run_actions_visible():
    app = QApplication.instance() or QApplication([])
    panel = SpatialWorkspace(SimpleNamespace(viewer=None))
    panel.resize(980, 540)
    panel.show()
    panel.method.setCurrentIndex(panel.method.findData('S009'))
    panel.zero.setText('Keep genuine zero displacement')
    panel.threshold.setText('0.3')
    try:
        for width in (400, 225, 400):
            panel.splitter.setSizes([width, 980-width])
            for index in (0, 1):
                panel.controls.setCurrentIndex(index)
                QTest.qWait(35)
                page = panel.controls.currentWidget()
                viewport = page.viewport()
                assert page.widget().width() == viewport.width()
                assert page.horizontalScrollBar().maximum() == 0
                for control in page.widget().findChildren(QWidget):
                    if not isinstance(control, (QAbstractButton, QComboBox, QLabel, QLineEdit)):
                        continue
                    if control.isVisibleTo(page.widget()):
                        x = control.mapTo(viewport, QPoint()).x()
                        assert 0 <= x <= x + control.width() <= viewport.width()
                if width == 225:
                    assert page.verticalScrollBar().maximum() > 0
                # Native Windows and Fusion have different minimum button widths.
                # Either layout is valid if every action fits and remains independently usable.
                buttons = (panel.run_button, panel.cancel_button, panel.save_button)
                footer = panel.splitter.widget(0)
                for button in buttons:
                    assert button.isVisible() and footer.rect().contains(button.geometry())
                    assert button.width() >= button.minimumSizeHint().width()
                assert all(not a.geometry().intersects(b.geometry()) for a, b in combinations(buttons, 2))
        assert panel.threshold.text() == '0.3' and panel.method.currentData() == 'S009'
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
