"""Owner-scoped deferred calls that retain their callable until delivery."""
from PySide6.QtCore import QTimer

def defer(owner, milliseconds, callback):
    # The context/callable singleShot overload mishandles compiled bound methods
    # in PySide6 6.8.3. An owned timer keeps lifetime and cancellation explicit.
    timer=QTimer(owner)
    timer.setSingleShot(True)
    def fire():
        try:callback()
        finally:timer.deleteLater()
    timer.timeout.connect(fire)
    timer.start(milliseconds)
    return timer
