"""Use the system's directory chooser regardless of the active UI language."""
import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog


def choose_directory(parent, caption, directory=''):
    # On Windows the static folder dialog uses the Explorer shell. Do not add
    # custom widgets or a non-native option, including after a language switch.
    if sys.platform == 'win32':
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, False)
    return QFileDialog.getExistingDirectory(
        parent, caption, str(directory or ''), QFileDialog.Option.ShowDirsOnly)
