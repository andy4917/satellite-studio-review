"""Read-only MintPy product browser, independent of spatial result state."""
from satellite_studio_v4.core.folder_picker import choose_directory
from pathlib import Path
import zipfile
from PySide6.QtCore import QObject,Qt,QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QComboBox,QPushButton,QFileDialog,QPlainTextEdit,QScrollArea,QStackedWidget,QDoubleSpinBox
from satellite_studio_v4.core.result_files import result_products,discover_results,RASTER_SUFFIXES
from satellite_studio_v4.core.result_labels import result_label
from satellite_studio_v4.core.view_masks import available
from satellite_studio_v4.input.language import active_language, display_text

_LABEL_PARTS = int(Qt.ItemDataRole.UserRole) + 1800


class ResultProducts(QObject):
    def __init__(self,ui):
        super().__init__(ui);self.ui=ui;self.r=ui.r;self.v=ui.w.viewer
        self.context=None;self.companion=None;self.signature=None;self.root=None
        self.bar=QWidget();bar_layout=QVBoxLayout(self.bar);bar_layout.setContentsMargins(4,2,4,2)
        row=QHBoxLayout();bar_layout.addLayout(row)
        row.addWidget(QLabel('MintPy 산출물'))
        self.choice=QComboBox();self.choice.setMinimumContentsLength(24)
        # Each row mixes a literal relative path and a translatable description.
        self.choice.setProperty('localeRawContent',True)
        self.choice.view().setProperty('localeKeep',True)
        self.choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);row.addWidget(self.choice,3)
        row.addWidget(QLabel('데이터셋'));row.addWidget(self.v.dataset,1);self.v.dataset.show()
        self.scan=QPushButton('새로고침');row.addWidget(self.scan)
        self.folder=QPushButton('해석 폴더 열기…');row.addWidget(self.folder)
        self.mask_controls=QWidget();controls=QHBoxLayout(self.mask_controls);controls.setContentsMargins(0,0,0,0)
        controls.addWidget(QLabel('평균 공간 코히런스 표시 기준 (추가)'))
        self.spatial_threshold=QDoubleSpinBox();self.spatial_threshold.setRange(0,1);self.spatial_threshold.setDecimals(3);self.spatial_threshold.setSingleStep(.01);self.spatial_threshold.setValue(0.0)
        controls.addWidget(self.spatial_threshold)
        note=QLabel('격자별 간섭쌍 평균값으로 표시만 제한 · 간섭쌍 선별/역산 필터와 다름');note.setWordWrap(True);controls.addWidget(note,1)
        bar_layout.addWidget(self.mask_controls);self.mask_controls.hide()
        self.r.layout().insertWidget(1,self.bar)
        self.page=QWidget();layout=QVBoxLayout(self.page);layout.setContentsMargins(4,4,4,4)
        self.caption=QLabel();self.caption.setWordWrap(True);layout.addWidget(self.caption)
        self.docs=QStackedWidget();layout.addWidget(self.docs,1)
        self.text=QPlainTextEdit();self.text.setReadOnly(True);self.text.setProperty('localeRawContent',True);self.docs.addWidget(self.text)
        self.image=QLabel();self.image.setAlignment(Qt.AlignCenter)
        scroll=QScrollArea();scroll.setWidget(self.image);scroll.setWidgetResizable(True);self.docs.addWidget(scroll);self.image_page=scroll
        self.pdf=None;self.r.stack.addWidget(self.page)
        self.choice.currentIndexChanged.connect(self.selected)
        self.spatial_threshold.valueChanged.connect(self.spatial_changed)
        self.folder.clicked.connect(self.choose_folder)
        self.scan.clicked.connect(lambda:self.refresh(force=True))
        self.v.dataset.currentIndexChanged.connect(lambda:QTimer.singleShot(0,ui.refresh_mode))
        self.r.sources.currentIndexChanged.connect(self.source_changed)
        self.v.result_file.hide()
        from satellite_studio_v4.analysis.presentation import keep_labels
        keep_labels(self.bar);keep_labels(self.page)
        language=active_language()
        if language:language.changed.connect(self.update_labels)
        self.refresh()

    def source_changed(self,*_):
        self.companion=None;self.signature=None
        self.refresh()

    def choose_folder(self):
        folder=choose_directory(self.ui.w,'MintPy 해석 폴더',str(self.root or ''))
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
        info=self.v.info;active_mode=getattr(info,'mask_mode','')
        selected_index=-1
        for path in files:
            relative=path.relative_to(self.root) if self.root and path.is_relative_to(self.root) else path.name
            modes=available(path)
            self.add_product(relative,[result_label(path)]+(['원본 (표시 마스크 없음)'] if modes else []),str(path))
            if selected and Path(selected)==path and not active_mode:selected_index=self.choice.count()-1
            for mode,label in modes:
                if mode in ('spatial','combined'):label+=f' ≥ {self.spatial_threshold.value():g}'
                self.add_product(relative,[label],dict(path=str(path),mode=mode))
                if selected and Path(selected)==path and mode==active_mode:selected_index=self.choice.count()-1
        self.choice.setCurrentIndex(selected_index)
        self.choice.blockSignals(False)
        self.mask_controls.setVisible(active_mode in ('spatial','combined'))

    def add_product(self,relative,labels,data):
        self.choice.addItem('',data)
        index=self.choice.count()-1
        self.choice.setItemData(index,[str(relative),*labels],_LABEL_PARTS)
        self.update_label(index)

    def update_label(self,index):
        filename,*labels=self.choice.itemData(index,_LABEL_PARTS)
        self.choice.setItemText(index,' · '.join([filename,*map(display_text,labels)]))
        data=self.choice.itemData(index)
        tooltip=(data['path']+'\n'+display_text('표시 전용 · 원본 파일은 변경하지 않음') if isinstance(data,dict) else data)
        self.choice.setItemData(index,tooltip,Qt.ToolTipRole)

    def update_labels(self,*_):
        blocked=self.choice.blockSignals(True)
        try:
            for i in range(self.choice.count()):self.update_label(i)
        finally:self.choice.blockSignals(blocked)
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
            signature=(self.context,str(selected),getattr(info,'mask_mode',''),self.spatial_threshold.value())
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
        if isinstance(path,dict):self.open_path(Path(path['path']),path['mode'])
        elif path:self.open_path(Path(path))

    def spatial_changed(self,*_):
        info=self.v.info
        if info is not None and info.mask_mode in ('spatial','combined'):
            self.open_path(Path(info.path),info.mask_mode)

    def open_path(self,path,view_mode=''):
        path=Path(path).resolve();self.companion=None
        self.mask_controls.setVisible(view_mode in ('spatial','combined'))
        for i in (1,2):self.r.modes.setTabEnabled(i,True)
        self.v.play.setChecked(False);self.r.modes.setCurrentIndex(0)
        if path.suffix.lower() in RASTER_SUFFIXES:
            root,files=discover_results(path);self.root=root
            self.v.set_result_files(files,root,selected=path);self.v.open_file(str(path),view_mode,self.spatial_threshold.value())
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
