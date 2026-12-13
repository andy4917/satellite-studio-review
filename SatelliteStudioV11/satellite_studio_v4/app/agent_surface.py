"""Semantic, app-local Qt observation and control; never desktop input capture."""
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import re
import secrets
import weakref
import hashlib
import hmac
import json

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QLabel, QLineEdit, QListWidget, QMenu, QMessageBox, QPlainTextEdit,
    QSlider, QProgressBar, QSpinBox, QTabWidget, QTextEdit, QTreeWidget, QWidget)
from shiboken6 import isValid


class SurfaceError(ValueError):
    pass


_SECRET = re.compile(r'password|passwd|secret|credential|api[ _-]?key|access[ _-]?token|auth[ _-]?token|비밀번호|인증키|암호', re.I)
_DANGEROUS = re.compile(r'\b(delete|remove|erase|purge|overwrite|reset|clear|install|submit|confirm|approve|run|start|execute|process)\b|삭제|지우|덮어|초기화|설치|제출|승인|확인|실행|처리 시작', re.I)
_LOCAL_RUN = re.compile(r'\b(run|execute|start)\b|실행|분석 시작', re.I)
_HARD_ACTION = re.compile(r'\b(delete|remove|erase|purge|overwrite|reset|clear|install|submit|confirm|approve|hyp3)\b|삭제|지우|덮어|초기화|설치|제출|승인|확인', re.I)
_SUPPORTED = (QAbstractButton, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QTabWidget,
              QTreeWidget, QListWidget, QPlainTextEdit, QTextEdit, QLabel, QProgressBar, QSlider)


def safe_text(value, maximum=1000):
    text = str(value or '')
    text = re.sub(r'(https?://)[^\s/]+@', r'\1[redacted]@', text, flags=re.I)
    text = re.sub(r'(https?://[^\s?#]+)[?#][^\s]*', r'\1?[redacted]', text, flags=re.I)
    text = re.sub(r'\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,})\b', '[redacted]', text)
    text = re.sub(r'(?i)((?:password|secret|token|api[_ -]?key)\s*[:=]\s*)[^\s;,]+', r'\1[redacted]', text)
    return text[:maximum]


def _alive(value):
    return value is not None and isValid(value)


class AgentSurface(QObject):
    def __init__(self, control):
        super().__init__(control.window)
        self.control = control
        self.window = control.window
        self.prefix = secrets.token_hex(4)
        self.serial = 0
        self.by_id = {}
        # QListWidgetItem wrappers are unhashable. Index by Python identity while
        # retaining only weak references, checking identity before reuse.
        self.identities = {}
        self.watched = weakref.WeakSet()
        self.events = deque(maxlen=500)
        self.sequence = 0
        self.revision = 0
        self.observation_error = None
        self.origin = None
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.observe)
        self.timer.start()
        self.observe()

    @contextmanager
    def agent_action(self):
        previous = self.origin
        self.origin = 'agent'
        try:
            yield
        finally:
            self.origin = previous

    def identity(self, widget):
        key = id(widget)
        entry = self.identities.get(key)
        if entry is not None and entry[0]() is widget:
            return entry[1]
        self.serial += 1
        value = self.prefix + '-' + str(self.serial)
        def expired(reference):
            if self.identities.get(key, (None,))[0] is reference:
                self.identities.pop(key, None)
            self.by_id.pop(value, None)
        reference = weakref.ref(widget, expired)
        self.identities[key] = (reference, value)
        self.by_id[value] = reference
        return value

    def label(self, widget):
        if isinstance(widget, QAction):
            return safe_text(widget.text(), 160)
        name = widget.accessibleName() or widget.objectName()
        if isinstance(widget, (QAbstractButton, QLabel)):
            name = widget.text() or name
        if not name:
            name = self.form_label(widget)
        if not name and isinstance(widget, QLineEdit):
            name = widget.placeholderText()
        return safe_text(name, 160)

    def form_label(self, widget):
        parent = widget.parentWidget()
        while parent is not None:
            layout = parent.layout()
            if layout is not None and hasattr(layout, 'labelForField'):
                label = layout.labelForField(widget)
                if isinstance(label, QLabel):
                    return label.text()
            for label in parent.findChildren(QLabel, options=Qt.FindChildOption.FindDirectChildrenOnly):
                if label.buddy() is widget:
                    return label.text()
            parent = parent.parentWidget()
        return ''

    def is_secret(self, widget):
        if isinstance(widget, QLineEdit) and widget.echoMode() != QLineEdit.EchoMode.Normal:
            return True
        current = widget
        while current is not None:
            if any(bool(current.property(key)) for key in ('agentSecret', 'sensitive', 'secret')):
                return True
            current = current.parent()
        labels = [widget.objectName()]
        if isinstance(widget, QWidget):
            labels += [widget.accessibleName(), widget.toolTip(), self.form_label(widget)]
        if isinstance(widget, QLineEdit):
            labels.append(widget.placeholderText())
        return any(_SECRET.search(label or '') for label in labels)

    def value(self, widget):
        if self.is_secret(widget):
            return '[redacted]'
        if isinstance(widget, (QLineEdit, QLabel, QAbstractButton)):
            if isinstance(widget, QAbstractButton) and widget.isCheckable():
                return widget.isChecked()
            return safe_text(widget.text())
        if isinstance(widget, (QPlainTextEdit, QTextEdit)):
            return safe_text(widget.toPlainText(), 2000)
        if isinstance(widget, (QSpinBox, QDoubleSpinBox, QProgressBar, QSlider)):
            return widget.value()
        if isinstance(widget, QComboBox):
            return {'index': widget.currentIndex(), 'text': safe_text(widget.currentText(), 240)}
        if isinstance(widget, QTabWidget):
            return {'index': widget.currentIndex(), 'text': safe_text(widget.tabText(widget.currentIndex()), 240)}
        if isinstance(widget, QTreeWidget):
            return [safe_text(item.text(0), 240) for item in widget.selectedItems()[:300]]
        if isinstance(widget, QListWidget):
            return [safe_text(item.text(), 240) for item in widget.selectedItems()[:300]]
        return None

    def record(self, widget, event, source='application'):
        try:
            self._record(widget, event, source)
        except Exception:
            self.observation_error = 'A native UI observation was unavailable.'

    def _record(self, widget, event, source='application'):
        if not self.control.enabled or not _alive(widget):
            return
        if self.origin != 'agent':
            self.revision += 1
        self.sequence += 1
        item = dict(seq=self.sequence, time=datetime.now(timezone.utc).isoformat(),
                    origin=self.origin or source, event=event, id=self.identity(widget),
                    type=type(widget).__name__, label=self.label(widget))
        if self.is_secret(widget):
            item['redacted'] = True
        else:
            item['value'] = self.value(widget)
        self.events.append(item)

    def connect_signal(self, widget, signal, event, source='application'):
        reference = weakref.ref(widget)
        signal.connect(lambda *unused: self.record(reference(), event, source))

    def observe(self):
        try:
            self._observe()
        except Exception:
            self.observation_error = 'Some native UI controls could not be observed.'

    def revision_changed(self, *_):
        # Observe only a revision counter while text is edited, never its text or
        # individual keys. This protects an uncommitted human edit from AI writes.
        if self.control.enabled and self.origin != 'agent':
            self.revision += 1

    def _observe(self):
        if not self.control.enabled:
            return
        for widget in [self.window, *self.window.findChildren(QWidget)]:
            if widget in self.watched or not isinstance(widget, _SUPPORTED):
                continue
            self.watched.add(widget)
            self.identity(widget)
            if isinstance(widget, QAbstractButton):
                self.connect_signal(widget, widget.clicked, 'invoked', 'user')
            elif isinstance(widget, QComboBox):
                self.connect_signal(widget, widget.activated, 'selected', 'user')
                self.connect_signal(widget, widget.currentIndexChanged, 'selection_changed')
            elif isinstance(widget, QLineEdit):
                self.connect_signal(widget, widget.editingFinished, 'value_committed', 'user')
                widget.textEdited.connect(self.revision_changed)
            elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                self.connect_signal(widget, widget.editingFinished, 'value_committed', 'user')
                widget.valueChanged.connect(self.revision_changed)
            elif isinstance(widget, QTabWidget):
                self.connect_signal(widget, widget.tabBarClicked, 'tab_selected', 'user')
                self.connect_signal(widget, widget.currentChanged, 'page_changed')
            elif isinstance(widget, (QTreeWidget, QListWidget)):
                self.connect_signal(widget, widget.itemClicked, 'item_selected', 'user')
                self.connect_signal(widget, widget.itemActivated, 'item_activated', 'user')
                widget.itemSelectionChanged.connect(self.revision_changed)
            elif isinstance(widget, (QPlainTextEdit, QTextEdit)) and not widget.isReadOnly():
                widget.textChanged.connect(self.revision_changed)
        for action in self.window.findChildren(QAction):
            if action not in self.watched:
                self.watched.add(action); self.identity(action)
                self.connect_signal(action, action.triggered, 'invoked', 'user')

    def history(self, args):
        if set(args) - {'after', 'limit'}:
            raise SurfaceError('Unknown history argument.')
        after, limit = args.get('after', 0), args.get('limit', 100)
        if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 200:
            raise SurfaceError('Use an integer history cursor and a limit from 1 to 200.')
        events = [event for event in self.events if event['seq'] > after][:limit]
        return dict(events=events, cursor=events[-1]['seq'] if events else after,
                    latest=self.sequence, retained_from=self.events[0]['seq'] if self.events else 0)

    def snapshot(self, args):
        if set(args) - {'limit', 'include_history'}:
            raise SurfaceError('Unknown snapshot argument.')
        limit = args.get('limit', 500)
        if type(limit) is not int or not 1 <= limit <= 800 or type(args.get('include_history', False)) is not bool:
            raise SurfaceError('Use a widget limit from 1 to 800 and a boolean history choice.')
        self.observe()
        records = []
        for widget in self.window.findChildren(QWidget):
            if not widget.isVisible() or not isinstance(widget, _SUPPORTED):
                continue
            row = dict(id=self.identity(widget), type=type(widget).__name__, name=safe_text(widget.objectName(), 120),
                       label=self.label(widget), visible=True, enabled=widget.isEnabled(), value=self.value(widget),
                       redacted=self.is_secret(widget), actions=[])
            blocked = self.block_reason(widget)
            if blocked:
                row['blocked_reason'] = blocked
                if self.local_run(widget) and self.block_reason(widget, allow_local_run=True) is None:
                    row['actions'] = ['prepare_ui_action']
            elif isinstance(widget, QAbstractButton):
                row['actions'] = ['ui_invoke'] + (['ui_set_value'] if widget.isCheckable() else [])
            elif isinstance(widget, (QComboBox, QTabWidget, QTreeWidget, QListWidget)):
                row['actions'] = ['ui_select']
            elif isinstance(widget, QSlider):
                row.update(actions=['ui_set_value'], minimum=widget.minimum(), maximum=widget.maximum())
            elif isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox)) and not widget.isReadOnly():
                row['actions'] = ['ui_set_value']
            if isinstance(widget, QComboBox):
                row['items'] = [{'index': i, 'text': safe_text(widget.itemText(i), 240)} for i in range(min(widget.count(), 300))]
            elif isinstance(widget, QTabWidget):
                row['items'] = [{'index': i, 'text': safe_text(widget.tabText(i), 240), 'enabled': widget.isTabEnabled(i)} for i in range(widget.count())]
            elif isinstance(widget, (QTreeWidget, QListWidget)):
                row['items'] = self.item_rows(widget)
            if row['redacted']:
                row.pop('items', None)
            records.append(row)
            if len(records) >= limit:
                break
        actions = []
        for action in self.window.findChildren(QAction):
            if not action.isVisible() or not self.action_visible(action):
                continue
            blocked = self.block_reason(action)
            actions.append(dict(id=self.identity(action), type='QAction', label=self.label(action),
                                enabled=action.isEnabled(), checked=action.isChecked(),
                                actions=['prepare_ui_action'] if blocked and self.local_run(action) and
                                    self.block_reason(action, allow_local_run=True) is None else [] if blocked else ['ui_invoke'],
                                blocked_reason=blocked))
            if len(actions) >= 150:
                break
        result = dict(widgets=records, menu_actions=actions, history_cursor=self.sequence, revision=self.revision,
                      observation_error=self.observation_error, truncated=len(records) >= limit,
                      observation='Native Qt widgets only; embedded web documents and global input are not observed.')
        if args.get('include_history'):
            result['history'] = list(self.events)[-50:]
        return result

    def item_rows(self, widget):
        rows = []
        queue = [(widget.topLevelItem(i), [i]) for i in range(widget.topLevelItemCount())] if isinstance(widget, QTreeWidget) else [(widget.item(i), [i]) for i in range(widget.count())]
        while queue and len(rows) < 300:
            item, path = queue.pop(0)
            if item.isHidden():
                continue
            columns = [safe_text(item.text(i), 240) for i in range(widget.columnCount())] if isinstance(widget, QTreeWidget) else [safe_text(item.text(), 240)]
            rows.append(dict(id=self.identity(item), path=path, text=columns, selected=item.isSelected()))
            if isinstance(widget, QTreeWidget) and item.isExpanded():
                queue[0:0] = [(item.child(i), path + [i]) for i in range(item.childCount())]
        return rows

    def action_visible(self, action):
        for owner in action.associatedObjects():
            if isinstance(owner, QWidget) and (owner is self.window or self.window.isAncestorOf(owner)):
                if owner.isVisible():
                    return True
                if isinstance(owner, QMenu):
                    menu = owner
                    while isinstance(menu.parentWidget(), QMenu):
                        menu = menu.parentWidget()
                    if menu.parentWidget() is not None and menu.parentWidget().isVisible():
                        return True
        return False

    def resolve(self, identity, *, allow_local_run=False):
        if not isinstance(identity, str) or identity not in self.by_id:
            raise SurfaceError('Unknown or stale UI ID. Read a fresh UI snapshot.')
        widget = self.by_id[identity]()
        if not _alive(widget):
            raise SurfaceError('This UI target was destroyed. Read a fresh UI snapshot.')
        if isinstance(widget, QWidget):
            if not self.window.isAncestorOf(widget) or not widget.isVisible() or not widget.isEnabled():
                raise SurfaceError('This UI target is hidden, disabled, or outside the current application window.')
        elif isinstance(widget, QAction):
            if not widget.isEnabled() or not widget.isVisible() or not self.action_visible(widget):
                raise SurfaceError('This menu action is not currently available.')
        else:
            raise SurfaceError('This ID identifies a list item, not a control.')
        blocked = self.block_reason(widget, allow_local_run=allow_local_run)
        if blocked:
            raise SurfaceError(blocked)
        return widget

    def local_run(self, widget):
        return isinstance(widget, (QAbstractButton, QAction)) and bool(_LOCAL_RUN.search(self.label(widget))) and not _HARD_ACTION.search(self.label(widget))

    def block_reason(self, widget, *, allow_local_run=False):
        if self.is_secret(widget):
            return 'Secret controls require the dedicated credential command.'
        parent = widget.parent()
        while parent is not None:
            if isinstance(parent, QFileDialog):
                return 'Use a project-scoped file command or select this file directly in Studio.'
            parent = parent.parent()
        w = self.window.insar
        if w is not None:
            gated = [getattr(w, name, None) for name in ('start', 'install_button', 'validate_button')]
            research = getattr(w, 'research', None)
            if research is not None:
                review = research.hyp3.review
                gated += [review.with_download, review.only]
            if any(widget is item for item in gated if item is not None):
                return 'Use the dedicated reviewed workflow command for this action.'
        if isinstance(widget, (QAbstractButton, QAction)):
            text = self.label(widget)
            if _DANGEROUS.search(text) and not (allow_local_run and self.local_run(widget)):
                return 'This action requires its dedicated workflow or native confirmation.'
            if isinstance(widget, QAbstractButton):
                parent = widget.parentWidget()
                while parent is not None:
                    if isinstance(parent, QDialogButtonBox) and parent.buttonRole(widget) in (
                            QDialogButtonBox.ButtonRole.AcceptRole, QDialogButtonBox.ButtonRole.YesRole,
                            QDialogButtonBox.ButtonRole.ApplyRole, QDialogButtonBox.ButtonRole.DestructiveRole):
                        return 'Generic control cannot approve a native confirmation dialog.'
                    if isinstance(parent, QMessageBox) and parent.buttonRole(widget) in (
                            QMessageBox.ButtonRole.AcceptRole, QMessageBox.ButtonRole.YesRole,
                            QMessageBox.ButtonRole.ApplyRole, QMessageBox.ButtonRole.DestructiveRole):
                        return 'Generic control cannot approve a native confirmation dialog.'
                    parent = parent.parentWidget()
        return None

    def invoke(self, args):
        if set(args) not in ({'id', 'expected_revision'}, {'id', 'expected_revision', 'digest', 'confirm'}):
            raise SurfaceError('ui_invoke requires a control ID and expected_revision.')
        self.check_revision(args)
        widget = self.resolve(args['id'], allow_local_run=args.get('confirm') is True)
        if self.local_run(widget):
            if args.get('confirm') is not True or not isinstance(args.get('digest'), str) or not hmac.compare_digest(args['digest'], self.action_digest(widget)):
                raise SurfaceError('Review this local action with prepare_ui_action before confirming its current digest.')
        if isinstance(widget, QAbstractButton):
            widget.click()
        elif isinstance(widget, QAction) and widget.menu() is None:
            widget.trigger()
        else:
            raise SurfaceError('Only supported native buttons or leaf menu actions can be invoked.')
        return {'accepted': True, 'id': args['id']}

    def action_digest(self, widget):
        values = [(self.identity(field), self.value(field)) for field in self.window.findChildren(QWidget)
                  if field.isVisible() and isinstance(field, (QLineEdit, QPlainTextEdit, QTextEdit, QComboBox,
                     QSpinBox, QDoubleSpinBox, QAbstractButton, QTreeWidget, QListWidget))
                  and not self.is_secret(field) and not (isinstance(field, (QPlainTextEdit, QTextEdit)) and field.isReadOnly())]
        data = dict(id=self.identity(widget), label=self.label(widget), revision=self.revision, values=values,
                    token=self.control.token, client=self.control.client_id)
        return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()

    def prepare_action(self, args):
        if set(args) != {'id', 'expected_revision'}:
            raise SurfaceError('Supply a control ID and expected_revision for the local action review.')
        self.check_revision(args)
        widget = self.resolve(args['id'], allow_local_run=True)
        if not self.local_run(widget):
            raise SurfaceError('Only supported local run or execute actions use this review command.')
        return dict(id=args['id'], label=self.label(widget), expected_revision=self.revision,
                    digest=self.action_digest(widget), confirmation_required=True,
                    note='Runs the visible native local tool with its current settings. No action has run yet.')

    def set_value(self, args):
        if set(args) != {'id', 'value', 'expected_revision'}:
            raise SurfaceError('ui_set_value requires a control ID, value and expected_revision.')
        self.check_revision(args)
        widget, value = self.resolve(args['id']), args['value']
        if isinstance(widget, QAbstractButton) and widget.isCheckable() and type(value) is bool:
            if widget.isChecked() != value:
                widget.click()
        elif isinstance(widget, QSlider):
            if type(value) is not int or not widget.minimum() <= value <= widget.maximum():
                raise SurfaceError('Choose an integer within the slider range.')
            widget.setValue(value)
        elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not widget.minimum() <= value <= widget.maximum():
                raise SurfaceError('Numeric value is outside the control range.')
            if isinstance(widget, QSpinBox) and type(value) is not int:
                raise SurfaceError('This control requires an integer.')
            if widget.isReadOnly():
                raise SurfaceError('This control is read-only.')
            widget.setValue(value); widget.editingFinished.emit()
        elif isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit)):
            if widget.isReadOnly() or not isinstance(value, str) or len(value) > 8000:
                raise SurfaceError('Use bounded plain text in an editable control.')
            label = self.label(widget) + ' ' + widget.objectName()
            if re.search(r'\b(path|folder|directory|location|output|filename)\b|경로|폴더|저장 위치', label, re.I) or re.match(r'^(?:[A-Za-z]:[\\/]|[/\\]|\.\.[/\\])', value):
                project = self.control.project()
                target = Path(value).expanduser()
                if not target.is_absolute(): target = Path(project.root) / target
                if not target.resolve().is_relative_to(Path(project.root).resolve()):
                    raise SurfaceError('File paths must stay inside the approved current project.')
            if isinstance(widget, QLineEdit):
                widget.setText(value); widget.editingFinished.emit()
            else:
                widget.setPlainText(value)
                self.record(widget, 'value_committed', 'agent')
        else:
            raise SurfaceError('This native control does not accept a direct value.')
        return {'accepted': True, 'id': args['id']}

    def select(self, args):
        if set(args) not in ({'id', 'index', 'expected_revision'}, {'id', 'ids', 'expected_revision'}):
            raise SurfaceError('Use a control ID and expected_revision with either index or item IDs.')
        self.check_revision(args)
        widget = self.resolve(args['id'])
        if isinstance(widget, (QComboBox, QTabWidget)) and 'index' in args:
            index = args['index']
            if type(index) is not int or not 0 <= index < widget.count():
                raise SurfaceError('The selected index is outside the current control.')
            if isinstance(widget, QTabWidget) and not widget.isTabEnabled(index):
                raise SurfaceError('This tab is disabled.')
            widget.setCurrentIndex(index)
            if isinstance(widget, QComboBox):
                widget.activated.emit(index)
        elif isinstance(widget, (QTreeWidget, QListWidget)) and 'ids' in args:
            ids = args['ids']
            if not isinstance(ids, list) or len(ids) > 1000 or any(not isinstance(value, str) for value in ids):
                raise SurfaceError('Supply at most 1000 current item IDs.')
            items = []
            for value in ids:
                reference = self.by_id.get(value)
                item = reference() if reference else None
                owner = item.treeWidget() if _alive(item) and hasattr(item, 'treeWidget') else item.listWidget() if _alive(item) and hasattr(item, 'listWidget') else None
                if owner is not widget or item.isHidden() or not item.flags() & Qt.ItemFlag.ItemIsEnabled:
                    raise SurfaceError('A selected item is stale, hidden, disabled or belongs to another control.')
                items.append(item)
            widget.clearSelection()
            for item in items:
                item.setSelected(True)
            if items:
                widget.setCurrentItem(items[-1])
            self.record(widget, 'selection_changed', 'agent')
        else:
            raise SurfaceError('This control does not support the requested selection form.')
        return {'accepted': True, 'id': args['id']}

    def check_revision(self, args):
        if type(args.get('expected_revision')) is not int or args['expected_revision'] != self.revision:
            raise SurfaceError('The user or application changed this UI. Read a fresh snapshot before editing.')
