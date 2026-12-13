"""Run the selector geometry and keyboard checks from the installed Studio executable."""
import ctypes
import json
import math
import sys
import traceback

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QWidget


def check_guide(window):
    from time import monotonic
    from PySide6.QtCore import QObject, QUrl, Slot
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWebEngineCore import QWebEnginePage

    class GuideUrl(QObject):
        @Slot(QUrl)
        def receive(self, url):
            self.url = url

    def wait(values):
        limit = monotonic() + 15
        while not values and monotonic() < limit:
            QTest.qWait(20)
        assert values, 'Timed out loading the local guide'
        return values[0]

    page = QWebEnginePage()
    handler = GuideUrl()
    QDesktopServices.setUrlHandler('file', handler, 'receive')
    results = []
    try:
        for code in ('en', 'ko', 'ja'):
            window.language.set_language(code)
            handler.url = None
            window.open_guide()
            assert handler.url is not None and handler.url.isLocalFile()
            assert handler.url.fileName() == 'Guide-v11.html' and handler.url.query() == 'lang=' + code
            loaded = []
            page.loadFinished.connect(loaded.append)
            page.load(handler.url)
            assert wait(loaded)
            page.loadFinished.disconnect(loaded.append)
            data = []
            page.runJavaScript("""JSON.stringify({
                lang: document.documentElement.lang,
                title: document.title,
                heading: document.querySelector('h1').innerText,
                visible: Array.from(document.querySelectorAll('span[lang]')).filter(
                    el => getComputedStyle(el).display !== 'none').map(el => el.lang),
                images: Array.from(document.images).map(img => [img.naturalWidth, img.alt, img.dataset.altEn, img.dataset.altJa])
            })""", 0, data.append)
            record = json.loads(wait(data))
            assert record['lang'] == code
            assert record['heading'].strip()=={
                'en':'Satellite Studio 11 User Guide', 'ko':'Satellite Studio 11 사용 안내서',
                'ja':'Satellite Studio 11 ユーザーガイド'}[code],record['heading']
            assert len(record['visible']) >= 90 and set(record['visible']) == {code}
            assert len(record['images']) == 3 and all(row[0] > 0 for row in record['images'])
            for _, alt, english, japanese in record['images']:
                assert alt and english and japanese
                if code=='en': assert alt == english
                elif code=='ja': assert alt == japanese
                else: assert alt not in (english,japanese)
            results.append(dict(guide_url=handler.url.toString(), language=code, title=record['title'],
                                localized_blocks=len(record['visible']), loaded_images=len(record['images'])))
    finally:
        QDesktopServices.unsetUrlHandler('file')
        page.deleteLater()
    return results


def physical_rect(widget):
    from ctypes import wintypes
    get_rect = ctypes.windll.user32.GetWindowRect
    get_rect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    rect = wintypes.RECT()
    if not get_rect(int(widget.winId()), ctypes.byref(rect)):
        raise ctypes.WinError()
    return [rect.left, rect.top, rect.right, rect.bottom]


def check_combo(app, combo, expected='below'):
    combo.setFocus()
    QTest.keyClick(combo, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
    app.processEvents()
    popup = combo.view().window()
    assert QTest.qWaitForWindowExposed(popup, 2000)
    rect = popup.frameGeometry()
    top = combo.mapToGlobal(QPoint(0, 0))
    work = combo.screen().availableGeometry()
    assert work.adjusted(-1, -1, 1, 1).contains(rect), (work, rect)
    # Qt shares one border pixel between the list and the control.
    assert abs(rect.left() - top.x()) <= 1, (top, rect)
    if expected == 'below':
        assert abs(rect.top() - top.y() - combo.height()) <= 1, (top, combo.height(), rect)
    else:
        assert rect.bottom() <= top.y() + 1, (top, rect)
    result = dict(combo=combo.objectName(), placement=expected, qt_popup=rect.getRect())
    if sys.platform == 'win32' and app.platformName() == 'windows':
        control, menu = physical_rect(combo), physical_rect(popup)
        tolerance = math.ceil(combo.devicePixelRatioF())
        assert abs(control[0] - menu[0]) <= tolerance, (control, menu)
        if expected == 'below':
            assert abs(menu[1] - control[3]) <= tolerance, (control, menu)
        else:
            assert menu[3] <= control[1] + tolerance, (control, menu)
        result.update(physical_control=control, physical_popup=menu, dpr=combo.devicePixelRatioF())
    return result


def _check_focus(app, combo):
    """On a non-foreground Windows QA run, focus is stored on the window."""
    QTest.qWait(80)
    window = combo.window()
    focus = window.focusWidget()
    assert not combo.view().isVisible()
    assert focus is combo, (focus, combo, window.isActiveWindow(), app.focusWidget())
    if window.isActiveWindow():
        assert combo.hasFocus(), (focus, app.focusWidget())


def start(app, window, out):
    checks = []
    status = 'failed'
    error = ''
    edge_window = None
    try:
        work = window.screen().availableGeometry()
        window.move(work.topLeft() + QPoint(20, 25))
        for index in (1, 0):
            window.shell.setCurrentIndex(0)
            window.update_actions()
            window.language.set_language(('ko', 'en')[index])
            app.processEvents()
            combo = window.language.start_selector
            checks.append(check_combo(app, combo))
            QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
            _check_focus(app, combo)
            assert combo.currentIndex() == index, (combo.currentIndex(), index)
            window.shell.setCurrentIndex(1)
            window.update_actions()
            window.theme_picker.setCurrentIndex(index)
            app.processEvents()
            combo = window.theme_picker
            checks.append(check_combo(app, combo))
            QTest.keyClick(combo.view(), Qt.Key.Key_Home if index else Qt.Key.Key_End)
            QTest.keyClick(combo.view(), Qt.Key.Key_Return)
            app.processEvents()
            _check_focus(app, combo)
            assert combo.currentIndex() == 1 - index, (combo.currentIndex(), index)

        submenu = window.language.menu
        parent = submenu.parentWidget()
        window.menuBar().show()
        bar = window.menuBar()
        app.processEvents()
        help_row = bar.actionGeometry(parent.menuAction())
        assert help_row.isValid() and parent.menuAction().isVisible(), help_row
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=help_row.center())
        assert QTest.qWaitForWindowExposed(parent, 2000)
        help_anchor = bar.mapToGlobal(help_row.bottomLeft())
        assert abs(parent.pos().x() - help_anchor.x()) <= 2
        assert abs(parent.pos().y() - help_anchor.y()) <= 4
        checks.append(dict(combo='Help menu', qt_anchor=help_anchor.toTuple(), qt_popup=parent.frameGeometry().getRect()))
        parent.setActiveAction(submenu.menuAction())
        QTest.keyClick(parent, Qt.Key.Key_Right)
        app.processEvents()
        assert QTest.qWaitForWindowExposed(submenu, 2000)
        row = parent.actionGeometry(submenu.menuAction())
        expected = parent.mapToGlobal(row.bottomLeft() + QPoint(0, 1))
        assert (submenu.pos() - expected).manhattanLength() <= 2, (submenu.pos(), expected)
        checks.append(dict(combo='Help / Language', qt_anchor=expected.toTuple(), qt_popup=submenu.frameGeometry().getRect()))
        QTest.keyClick(submenu, Qt.Key.Key_Left)
        parent.hide()
        window.menuBar().setActiveAction(None)

        edge_window = QWidget(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        edge_window.setGeometry(work.center().x(), work.bottom() - 38, 180, 38)
        combo = QComboBox(edge_window)
        combo.setObjectName('long-list-at-screen-edge')
        combo.setGeometry(0, 3, 180, 32)
        combo.addItems([str(i) for i in range(60)])
        combo.setCurrentIndex(42)
        edge_window.show()
        app.processEvents()
        checks.append(check_combo(app, combo, expected='above'))
        assert combo.view().verticalScrollBar().maximum() > 0
        QTest.keyClick(combo.view(), Qt.Key.Key_End)
        QTest.keyClick(combo.view(), Qt.Key.Key_Return)
        assert combo.currentIndex() == 59
        checks.extend(check_guide(window))
        status = 'passed'
    except Exception:
        error = traceback.format_exc()
    finally:
        if edge_window is not None:
            edge_window.close()
        (out/'report.json').write_text(json.dumps(dict(status=status, checks=checks, error=error),
                                                  ensure_ascii=False, indent=2), encoding='utf-8')
        app.setProperty('qaFailure', status != 'passed')
        window.close()
