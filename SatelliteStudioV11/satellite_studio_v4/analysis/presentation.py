"""Keep new scientific labels literal instead of substring-translating them."""
from PySide6.QtCore import QObject


def keep_labels(root):
    for obj in [root, *root.findChildren(QObject)]:
        obj.setProperty('localeKeep', True)
        obj.setProperty('localePresentation', True)

