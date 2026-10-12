"""Read-only MintPy product browser, independent of spatial result state."""
from pathlib import Path
import zipfile
from PySide6.QtCore import QObject,Qt,QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QComboBox,QPushButton,QFileDialog,QPlainTextEdit,QScrollArea,QStackedWidget
from satellite_studio_v4.core.result_files import result_products,discover_results,RASTER_SUFFIXES
from satellite_studio_v4.core.result_labels import result_label


class ResultProducts(QObject):
    def __init__(self,ui):
        super().__init__(ui);self.ui=ui;self.r=ui.r;self.v=ui.w.viewer
        self.context=None;self.companion=None;self.signature=None;self.root=None
        self.bar=QWidget();row=QHBoxLayout(self.bar);row.setContentsMargins(4,2,4,2)
        row.addWidget(QLabel('MintPy 산출물'))
        self.choice=QComboBox();self.choice.setMinimumContentsLength(24)
        self.choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);row.addWidget(self.choice,3)
        row.addWidget(QLabel('데이터셋'));row.addWidget(self.v.dataset,1);self.v.dataset.show()
        self.scan=QPushButton('새로고침');row.addWidget(self.scan)
        self.folder=QPushButton('해석 폴더 열기…');row.addWidget(self.folder)
        self.r.layout().insertWidget(1,self.bar)
        self.page=QWidget();layout=QVBoxLayout(self.page);layout.setContentsMargins(4,4,4,4)
        self.caption=QLabel();self.caption.setWordWrap(True);layout.addWidget(self.caption)
        self.docs=QStackedWidget();layout.addWidget(self.docs,1)
        self.text=QPlainTextEdit();self.text.setReadOnly(True);self.text.setProperty('localeRawContent',True);self.docs.addWidget(self.text)
        self.image=QLabel();self.image.setAlignment(Qt.AlignCenter)
        scroll=QScrollArea();scroll.setWidget(self.image);scroll.setWidgetResizable(True);self.docs.addWidget(scroll);self.image_page=scroll
        self.pdf=None;self.r.stack.addWidget(self.page)
        self.choice.currentIndexChanged.connect(self.selected)
        self.folder.clicked.connect(self.choose_folder)
        self.scan.clicked.connect(lambda:self.refresh(force=True))
        self.v.dataset.currentIndexChanged.connect(lambda:QTimer.singleShot(0,ui.refresh_mode))
        self.r.sources.currentIndexChanged.connect(self.source_changed)
        self.v.result_file.hide()
        from satellite_studio_v4.analysis.presentation import keep_labels
        keep_labels(self.bar);keep_labels(self.page)
        self.refresh()

    def source_changed(self,*_):
        self.companion=None;self.signature=None
        self.refresh()

    def choose_folder(self):
        folder=QFileDialog.getExistingDirectory(self.ui.w,'MintPy 해석 폴더',str(self.root or ''))
        if not folder:return
        files=result_products(folder)
        first=next((p for p in files if p.suffix.lower() in RASTER_SUFFIXES),None)
        if first is None:
            self.root=Path(folder);self.context=('current',str(self.root));self.fill(files)
            if files:self.open_path(files[0])
            return
        self.r.key='current';self.r.refresh_sources();self.open_path(first)

    def fill(self,files,selected=None):
        self.choice.blockSignals(True);self.choice.clear()
        for path in files:
            relative=path.relative_to(self.root) if self.root and path.is_relative_to(self.root) else path.name
            self.choice.addItem(f'{relative} · {result_label(path)}',str(path))
            self.choice.setItemData(self.choice.count()-1,str(path),Qt.ToolTipRole)
        self.choice.setCurrentIndex(self.choice.findData(str(selected)) if selected else -1)
        self.choice.blockSignals(False)

    def refresh(self,force=False):
        combined=self.r.key in ('up','east');mode=self.r.modes.currentIndex()
        self.bar.setVisible(mode==0 and not combined)
        if combined:
            self.companion=None
            for i in (1,2):self.r.modes.setTabEnabled(i,True)
            self.enable_raster_actions(True)
            return
        info=self.v.info
        root=getattr(self.v,'result_root',None)
        if root:
            context=(self.r.key,str(root))
            if self.context!=context:
                self.companion=None;self.signature=None;self.root=Path(root);self.context=context
            selected=self.companion or (Path(info.path) if info else None)
            # Refresh only on source changes, explicit refresh or file-open events.
            signature=(self.context,str(selected))
            if force or signature!=self.signature:
                files=result_products(self.root)
                if selected and selected not in files:files.append(selected)
                self.fill(files,selected);self.signature=signature
        for i in (1,2):self.r.modes.setTabEnabled(i,self.companion is None)
        self.enable_raster_actions(self.companion is None)
        self.v.dataset.setEnabled(self.companion is None and info is not None)
        if self.companion:
            self.r.stack.setCurrentWidget(self.page);self.ui.timeline.hide()

    def enable_raster_actions(self,enabled):
        self.ui.point_button.setEnabled(enabled);self.ui.toggle.setEnabled(enabled)
        for key in ('timeseries','csv','tiff','earth'):self.ui.actions[key].setEnabled(enabled)
        if not enabled:self.ui.toggle.setChecked(False)

    def selected(self,*_):
        path=self.choice.currentData()
        if path:self.open_path(Path(path))

    def open_path(self,path):
        path=Path(path).resolve();self.companion=None
        for i in (1,2):self.r.modes.setTabEnabled(i,True)
        self.v.play.setChecked(False);self.r.modes.setCurrentIndex(0)
        if path.suffix.lower() in RASTER_SUFFIXES:
            root,files=discover_results(path);self.root=root
            self.v.set_result_files(files,root,selected=path);self.v.open_file(str(path))
            self.r.apply_mode();return
        self.companion=path;self.caption.setText(str(path));self.docs.setCurrentWidget(self.text)
        try:
            if path.suffix.lower() in ('.png','.jpg','.jpeg'):
                pixmap=QPixmap(str(path))
                if pixmap.isNull():raise ValueError('이미지를 읽을 수 없습니다.')
                self.image.setPixmap(pixmap);self.docs.setCurrentWidget(self.image_page)
            elif path.suffix.lower()=='.pdf':
                if self.pdf is None:
                    from PySide6.QtPdf import QPdfDocument
                    from PySide6.QtPdfWidgets import QPdfView
                    self.pdf_doc=QPdfDocument(self);self.pdf=QPdfView()
                    self.pdf.setDocument(self.pdf_doc);self.pdf.setPageMode(QPdfView.PageMode.MultiPage)
                    self.pdf.setZoomMode(QPdfView.ZoomMode.FitToWidth);self.docs.addWidget(self.pdf)
                self.pdf_doc.close();self.pdf_doc.load(str(path));self.docs.setCurrentWidget(self.pdf)
            else:
                if path.suffix.lower()=='.kmz':
                    with zipfile.ZipFile(path) as z:
                        name=next(n for n in z.namelist() if n.lower().endswith('.kml'))
                        with z.open(name) as f:content=f.read(2_000_001)
                else:
                    with path.open('rb') as f:content=f.read(2_000_001)
                self.text.setPlainText(content[:2_000_000].decode('utf-8-sig','replace'))
                if len(content)>2_000_000:self.caption.setText(str(path)+' · 미리보기: 처음 2 MB')
            self.ui.context.setText('MintPy 산출물 · '+path.name)
        except Exception as exc:
            self.caption.setText('파일 표시 오류: '+str(exc));self.text.clear();self.docs.setCurrentWidget(self.text)
        self.r.stack.setCurrentWidget(self.page);self.refresh();self.ui.timeline.hide()
