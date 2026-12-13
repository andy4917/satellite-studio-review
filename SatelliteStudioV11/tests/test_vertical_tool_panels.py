from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QBoxLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from satellite_studio_v4.core.form_scroll import FormCheckBox, FormScrollArea


def test_narrow_settings_reflow_without_clipping_or_changing_values():
    app = QApplication.instance() or QApplication([])
    area = FormScrollArea()
    area.setAttribute(Qt.WA_DontShowOnScreen)
    form = QWidget()
    layout = QVBoxLayout(form)
    buttons = QHBoxLayout()
    choices = [QPushButton('Choose reference image'), QPushButton('Download selected files')]
    for button in choices:
        buttons.addWidget(button)
    layout.addLayout(buttons)
    label = QLabel('C:/' + 'project-name' * 9)
    layout.addWidget(label)
    caption = 'Merge adjacent groups using the annual displacement in the final analysis year'
    check = FormCheckBox(caption)
    check.setChecked(True)
    layout.addWidget(check)
    for i in range(12):
        layout.addWidget(QLabel(str(i)))
    area.setWidget(form)
    area.resize(225, 190)
    area.show()
    for _ in range(5): app.processEvents()
    assert buttons.direction() == QBoxLayout.TopToBottom
    assert area.horizontalScrollBar().maximum() == 0
    assert area.verticalScrollBar().maximum() > 0
    assert area.viewport().width() >= choices[1].mapTo(area.viewport(), QPoint(choices[1].width(),0)).x()
    assert check.wrapped(check.width())[1] >= 2
    assert check.height() >= check.heightForWidth(check.width())
    area.resize(700, 320)
    for _ in range(5): app.processEvents()
    assert buttons.direction() == QBoxLayout.LeftToRight
    assert check.text() == caption and check.isChecked()
    area.close()
