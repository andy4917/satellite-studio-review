"""Local, reversible history cleanup. Never delete source or result files."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu, QAbstractItemView


def install_history_menu(table, eligible, erase, restore, has_erased):
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    table.setToolTip('Drag or use Shift/Ctrl to select rows. Right-click to erase finished records. Saved files are kept.')

    def show(position):
        item = table.itemAt(position)
        if item is not None and not item.isSelected():
            table.clearSelection()
            item.setSelected(True)
        count = len(eligible())
        menu = QMenu(table)
        action = menu.addAction(f'Erase Selected Records ({count})')
        action.setEnabled(count > 0)
        action.triggered.connect(lambda: erase())
        action = menu.addAction('Restore Erased Records')
        action.setEnabled(bool(has_erased()))
        action.triggered.connect(lambda: restore())
        menu.exec(table.viewport().mapToGlobal(position))

    table.customContextMenuRequested.connect(show)
