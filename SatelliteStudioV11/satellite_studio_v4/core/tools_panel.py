from __future__ import annotations
from satellite_studio_v4.core.folder_picker import choose_directory
from satellite_studio_v4.core.form_scroll import FormScrollArea
import json
from pathlib import Path
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QLineEdit, QListWidget,
    QPushButton, QLabel, QFormLayout, QPlainTextEdit, QCheckBox, QComboBox, QFileDialog,
    QTabWidget, QMessageBox, QGridLayout)
from .engine import RunRequest, build_arguments
from .tool_labels import label as tool_label, CATEGORIES


class ToolsPanel(QWidget):
    requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tools = []
        self.spec = None
        self.editors = {}
        layout = QVBoxLayout(self)
        title = QLabel('MintPy Tools')
        title.setObjectName('pageTitle')
        layout.addWidget(title)
        self.summary = QLabel('Connect an engine to load all tools and options from that version.')
        layout.addWidget(self.summary)
        split = QSplitter()
        left = QWidget()
        leftlayout = QVBoxLayout(left)
        self.category = QComboBox()
        self.category.addItems(CATEGORIES)
        self.category.currentTextChanged.connect(self.filter)
        leftlayout.addWidget(self.category)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search tools: velocity, correction, export...')
        self.search.textChanged.connect(self.filter)
        leftlayout.addWidget(self.search)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.selected)
        leftlayout.addWidget(self.list)
        split.addWidget(left)
        right = QWidget()
        r = QVBoxLayout(right)
        self.name = QLabel('Select a tool')
        self.name.setObjectName('pageTitle')
        r.addWidget(self.name)
        self.description = QLabel('')
        self.description.setWordWrap(True)
        r.addWidget(self.description)
        tabs = QTabWidget()
        formpage = QWidget()
        f = QVBoxLayout(formpage)
        self.option_search = QLineEdit()
        self.option_search.setPlaceholderText('Search option names or descriptions')
        self.option_search.textChanged.connect(self.filter_options)
        f.addWidget(self.option_search)
        self.scroll = FormScrollArea()
        self.scroll.setWidgetResizable(True)
        f.addWidget(self.scroll)
        tabs.addTab(formpage, 'Options')
        self.help = QPlainTextEdit()
        self.help.setReadOnly(True)
        tabs.addTab(self.help, 'Help & Examples')
        advanced = QWidget()
        av = QVBoxLayout(advanced)
        av.addWidget(QLabel('Extra arguments: one argument per line. Keep spaces in paths; do not add quotes.'))
        self.extra = QPlainTextEdit()
        self.extra.setPlaceholderText('--output\nC:\\Results\\my output.h5')
        av.addWidget(self.extra)
        tabs.addTab(advanced, 'Extra Arguments')
        r.addWidget(tabs, 1)
        cwdrow = QHBoxLayout()
        self.cwd = QLineEdit(str(Path.home()/'Documents/SatelliteStudioV11/ToolRuns'))
        cwdrow.addWidget(QLabel('Working Folder'))
        cwdrow.addWidget(self.cwd, 1)
        choose = QPushButton('Select')
        choose.clicked.connect(self.choose_cwd)
        cwdrow.addWidget(choose)
        r.addLayout(cwdrow)
        self.patch = QCheckBox('Use the HyP3 Rasterio reader on Windows')
        r.addWidget(self.patch)
        note = QLabel('Some tools modify input files. Use working copies. Blank options use MintPy defaults.')
        note.setWordWrap(True)
        r.addWidget(note)
        buttons = QGridLayout()
        for index, (label, fn) in enumerate([('Save Settings', self.save_preset), ('Load Settings', self.load_preset), ('Review Arguments', self.preview), ('Run Selected Tool', self.run)]):
            b = QPushButton(label)
            b.clicked.connect(fn)
            buttons.addWidget(b, index // 2, index % 2)
        r.addLayout(buttons)
        split.addWidget(right)
        split.setChildrenCollapsible(False)
        right.setMinimumWidth(440)
        split.setSizes([260, 850])
        layout.addWidget(split, 1)

    def bind_project(self, project):
        saved = project.data['insar_settings'].get('tool_working_folder')
        folder = project.resolve(saved) if saved else project.root / 'tool_runs'
        self.cwd.setText(str(folder))

    def set_catalog(self, data):
        self.tools = sorted(data['tools'], key=lambda t: t['name'])
        self.summary.setText(f"MintPy {data['version']} · {len(self.tools)} tools · Options loaded from the installed version.")
        self.filter()

    def filter(self, *_):
        query = self.search.text().lower()
        tags = {'correction': ['tropo', 'error', 'bias', 'tides', 'ramp', 'iono'],
                'export': ['save_'], 'timeseries': ['timeseries', 'temporal', 'tsview', 'smallbaseline']}
        needles = tags.get(query, [query])
        self.filtered = [t for t in self.tools if any(n in (t['name']+' '+t.get('description', '')).lower() for n in needles)]
        self.list.clear()
        category=self.category.currentText()
        self.filtered=[t for t in self.tools if (category=='All tools' or tool_label(t['name'])[0]==category)
                       and any(n in (t['name']+' '+t.get('description','')+' '+' '.join(tool_label(t['name']))).lower() for n in needles)]
        self.list.addItems([tool_label(t['name'])[1]+'\n'+t['name'] for t in self.filtered])
        for i,t in enumerate(self.filtered):self.list.item(i).setToolTip(t.get('description',''))
        if self.filtered:
            self.list.setCurrentRow(0)
        else:
            self.spec=None;self.name.setText('No matching tools')

    def selected(self, row):
        if row < 0 or row >= len(getattr(self, 'filtered', [])):
            return
        self.spec = self.filtered[row]
        category,title=tool_label(self.spec['name'])
        self.name.setText(title)
        self.description.setText(category+' · '+self.spec['name']+'\n'+(self.spec.get('description', '') or self.spec.get('error', '')))
        self.help.setPlainText(self.spec.get('help', ''))
        self.extra.clear()
        self.option_search.clear()
        page = QWidget()
        layout = QVBoxLayout(page)
        self.editors, self.option_rows = {}, []
        if self.spec.get('manual'):
            label = QLabel('This legacy tool has no automatic form. Read its help and use the Extra Arguments tab.')
            label.setWordWrap(True)
            layout.addWidget(label)
        group = None
        for i, action in enumerate(self.spec.get('arguments', [])):
            if group != action['group']:
                group = action['group']
                header = QLabel(group)
                header.setObjectName('groupTitle')
                layout.addWidget(header)
            rowwidget = QWidget()
            form = QVBoxLayout(rowwidget)
            form.setContentsMargins(0, 3, 0, 3)
            flags = ' / '.join(action['flags']) or action['dest']
            label = QLabel(('Required · ' if action['required'] else '')+action['dest'].replace('_',' ').title()+'  ('+flags+')')
            label.setStyleSheet('font-weight:600;')
            form.addWidget(label)
            multi = action['nargs'] not in (None, '?', 0, 1) or action['action'] == '_AppendAction'
            if action['nargs'] == 0:
                editor = QCheckBox('Enable this option')
                form.addWidget(editor)
            elif action.get('choices') and not multi:
                editor = QComboBox()
                editor.setEditable(True)
                editor.addItem('')
                editor.addItems([str(c) for c in action['choices']])
                form.addWidget(editor)
            else:
                h = QHBoxLayout()
                editor = QPlainTextEdit() if multi else QLineEdit()
                if multi:
                    editor.setMaximumHeight(78)
                    editor.setPlaceholderText('One value or path per line' + (' · Separate repeated groups with a blank line' if action['action'] == '_AppendAction' else ''))
                else:
                    editor.setPlaceholderText(f"Default: {action['default']}")
                h.addWidget(editor, 1)
                file_btn = QPushButton('File')
                file_btn.setMaximumWidth(55)
                file_btn.clicked.connect(lambda checked=False, e=editor, m=multi: self.pick_input(e, m))
                h.addWidget(file_btn)
                form.addLayout(h)
            helptext = QLabel(action.get('help', ''))
            helptext.setWordWrap(True)
            helptext.setStyleSheet('color:#627386; font-size:11px;')
            form.addWidget(helptext)
            layout.addWidget(rowwidget)
            self.editors[str(i)] = editor
            self.option_rows.append((rowwidget, (flags+' '+action.get('help', '')).lower()))
        layout.addStretch()
        old = self.scroll.takeWidget()
        if old:
            old.deleteLater()
        self.scroll.setWidget(page)

    def filter_options(self, text):
        for widget, haystack in getattr(self, 'option_rows', []):
            widget.setVisible(text.lower() in haystack)

    def pick_input(self, editor, multi):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Select Input Files')
        if paths:
            if multi:
                editor.setPlainText('\n'.join(paths))
            else:
                editor.setText(paths[0])

    def choose_cwd(self):
        path = choose_directory(self, 'Working Folder', self.cwd.text())
        if path:
            self.cwd.setText(path)

    def values(self):
        result = {}
        for key, editor in self.editors.items():
            result[key] = (editor.isChecked() if isinstance(editor, QCheckBox) else
                           editor.currentText() if isinstance(editor, QComboBox) else
                           editor.toPlainText() if isinstance(editor, QPlainTextEdit) else editor.text())
        return result

    def request(self):
        if self.spec is None:
            raise ValueError('Select an engine and tool first.')
        if not self.cwd.text().strip():
            raise ValueError('Choose a working folder.')
        args = build_arguments(self.spec, self.values(), self.extra.toPlainText().splitlines())
        return RunRequest(self.spec['name'], args, str(Path(self.cwd.text()).resolve()), self.patch.isChecked())

    def preview(self):
        try:
            req = self.request()
            dialog = QMessageBox(self)
            dialog.setWindowTitle('Review Arguments')
            dialog.setText(f'{req.tool}\nWorking Folder: {req.cwd}\nArguments are passed directly without a shell.')
            dialog.setDetailedText(json.dumps(req.args, ensure_ascii=False, indent=2))
            dialog.exec()
        except Exception as exc:
            QMessageBox.warning(self, 'Check Input', str(exc))

    def run(self):
        try:
            self.requested.emit(self.request())
        except Exception as exc:
            QMessageBox.warning(self, 'Check Input', str(exc))

    def save_preset(self):
        if not self.spec:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Save Tool Settings', 'tool.json', 'JSON (*.json)')
        if path:
            try:
                Path(path).write_text(json.dumps({'tool': self.spec['name'], 'values': self.values(),
                    'schema': [(a['dest'], a['flags'], a['nargs']) for a in self.spec['arguments']],
                    'extra': self.extra.toPlainText(), 'cwd': self.cwd.text(), 'patch': self.patch.isChecked()},
                    ensure_ascii=False, indent=2), encoding='utf-8')
            except Exception as exc:
                QMessageBox.warning(self, 'Save Error', str(exc))

    def load_preset(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Load Tool Settings', '', 'JSON (*.json)')
        if path:
            try:
                data = json.loads(Path(path).read_text(encoding='utf-8'))
                self.category.setCurrentIndex(0)
                self.search.clear()
                row = next(i for i, t in enumerate(self.filtered) if t['name'] == data['tool'])
                self.list.setCurrentRow(row)
                signature = [[a['dest'], a['flags'], a['nargs']] for a in self.spec['arguments']]
                if data.get('schema') != signature:
                    raise ValueError('The saved options differ from this tool version. Configure the options again.')
                self.extra.setPlainText(data.get('extra', ''))
                self.cwd.setText(data['cwd'])
                self.patch.setChecked(data.get('patch', False))
                for key, value in data['values'].items():
                    editor = self.editors[key]
                    if isinstance(editor, QCheckBox):
                        editor.setChecked(bool(value))
                    elif isinstance(editor, QComboBox):
                        editor.setCurrentText(str(value))
                    elif isinstance(editor, QPlainTextEdit):
                        editor.setPlainText(str(value))
                    else:
                        editor.setText(str(value))
            except Exception as exc:
                QMessageBox.warning(self, 'Settings File Error', str(exc))
