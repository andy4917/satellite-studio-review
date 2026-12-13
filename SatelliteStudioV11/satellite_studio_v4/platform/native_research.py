"""Native ASF filter → results → baseline stack → pair selection workspace."""
from satellite_studio_v4.core.form_scroll import FormScrollArea
import json
from contextlib import ExitStack
from html import escape
from pathlib import Path
from PySide6.QtCore import Qt,QDate,QElapsedTimer,QEvent,QSignalBlocker,QTimer,Signal
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QSplitter,QScrollArea,QLabel,QLineEdit,
    QComboBox,QDateEdit,QSpinBox,QPushButton,QTreeWidget,QTreeWidgetItem,QTabWidget,QCheckBox,QFileDialog,QHeaderView,
    QStyledItemDelegate,QToolTip)
from shiboken6 import isValid
from shapely import wkt
from shapely.errors import ShapelyError
from satellite_studio_v4.core.jobs import background
from satellite_studio_v4.input.language import active_language, display_text
from . import asf_provider as asf


def ui_text(english, korean):
    return korean if getattr(active_language(), 'lang', 'en') == 'ko' else english


class CatalogDelegate(QStyledItemDelegate):
    def displayText(self, value, locale):
        if isinstance(value, str) and value in ('ASCENDING', 'DESCENDING', 'Unknown', 'Yes', 'No'):
            return display_text(value)
        return super().displayText(value, locale)

    def helpEvent(self, event, view, option, index):
        if event.type() != QEvent.Type.ToolTip or not index.isValid():
            return super().helpEvent(event, view, option, index)
        if index.column() == 0:
            # Keep the original ASF record, formatting only the row under the pointer.
            entry = index.data(Qt.ItemDataRole.UserRole)
            text = json.dumps(entry.get('properties', entry), ensure_ascii=False, indent=2)
        else:
            text = self.displayText(index.data(), view.locale())
        QToolTip.showText(event.globalPos(), f'<pre>{escape(text)}</pre>', view)
        return True


class CatalogTable(QTreeWidget):
    def __init__(self, headers):
        super().__init__()
        # The view and its header share a model. Exclude both from the global
        # row translator; scene IDs and metadata are provider data.
        self.setProperty('localeKeep', True)
        self.header().setProperty('localeKeep', True)
        self.setItemDelegate(CatalogDelegate(self))
        self._headers = headers
        self._language = None
        self.refresh_headers()
        QTimer.singleShot(0, self, self.refresh_headers)

    def refresh_headers(self, *_):
        language = active_language()
        if language is not None and self._language is not language:
            self._language = language
            language.changed.connect(self.refresh_headers)
        self.setHeaderLabels([display_text(header) for header in self._headers])
        self.viewport().update()


class SearchMapPage(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.map_view = None
        self.fit_pending = True
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.map_slot = QWidget()
        self.map_layout = QVBoxLayout(self.map_slot)
        self.map_layout.setContentsMargins(0, 0, 0, 0)
        self.splitter.addWidget(self.map_slot)
        scroll = FormScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(owner.filters)
        self.splitter.addWidget(scroll)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([800, 290])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(self.splitter)
        self.hide()

    def showEvent(self, event):
        super().showEvent(event)
        if self.map_view is None:
            from .research_area import ResearchAreaView
            self.map_view = ResearchAreaView(self.owner.area.text(), self.map_slot)
            self.map_layout.addWidget(self.map_view)
            self.map_view.area_selected.connect(self.owner.set_map_area)
        self.map_view.map.basemap = True
        self.map_view.set_area(self.owner.area.text())
        QTimer.singleShot(0, self, self._resume)

    def _resume(self):
        if not self.isVisible() or not self.map_view:
            return
        if self.fit_pending:
            self.map_view.fit_area()
            self.fit_pending = False
        else:
            self.map_view.map.schedule()

    def hideEvent(self, event):
        if self.map_view is not None:
            self.map_view.map.pause()
        super().hideEvent(event)

    def project_changed(self):
        self.fit_pending = True
        if self.map_view is not None:
            self.map_view.map.pause(reset=True)
            self.map_view.set_area(self.owner.area.text())
            if self.isVisible():
                self.map_view.map.basemap = True
                QTimer.singleShot(0, self, self._resume)


class NativeResearch(QWidget):
    show_results_requested = Signal()
    download_requested=Signal(object)
    processing_requested=Signal(object,object,object)
    def __init__(self,parent=None):
        super().__init__(parent);self.project=None;self.search_result=None;self.stack_result=None;self.network=None;self.busy=False
        self._request_serial = 0
        self._loading_filters = False
        self.project_writable = True
        outer=QVBoxLayout(self);outer.setContentsMargins(4,4,4,4);outer.setSpacing(5)
        self.filters=QWidget();settings=QVBoxLayout(self.filters)
        settings.setContentsMargins(12,8,8,8)
        form=QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        settings.addLayout(form)
        self.product=QComboBox();self.product.addItem('Sentinel-1 SLC','SLC');self.product.addItem('Sentinel-1 Bursts','BURST')
        self.direction=QComboBox();self.direction.addItems(['Any direction','ASCENDING','DESCENDING'])
        self.polarization_label = QLabel()
        self.polarization = QComboBox()
        self.polarization.addItem('Any polarization', '')
        for channel in ('VV', 'VV+VH', 'HH', 'HH+HV', 'VH', 'HV'):
            self.polarization.addItem(channel, channel)
        self.product.currentIndexChanged.connect(self.sync_polarization_labels)
        self.sync_polarization_labels()
        self.track=QLineEdit();self.track.setPlaceholderText('Any track');self.track.setMaximumWidth(90)
        self.start=QDateEdit(QDate.currentDate().addYears(-1));self.end=QDateEdit(QDate.currentDate())
        for field in (self.start,self.end):field.setCalendarPopup(True);field.setDisplayFormat('yyyy-MM-dd')
        self.limit=QSpinBox();self.limit.setRange(1,10000);self.limit.setValue(500);self.limit.setToolTip('Maximum search results, not a scientific threshold. Increase if the result list is capped.')
        self.area=QLineEdit();self.area.setPlaceholderText('lon, lat  |  west, south, east, north  |  WKT polygon')
        self.search_button=QPushButton('Search ASF');self.search_button.setProperty('role','primary');self.search_button.clicked.connect(self.search)
        self.track.setMaximumWidth(16777215)
        for label,field in (('Product',self.product),('Direction',self.direction),(self.polarization_label,self.polarization),
                            ('Track',self.track),('From',self.start),('To',self.end),('Result limit',self.limit)):
            form.addRow(label,field)
        settings.addWidget(QLabel('Area (WGS84)'))
        settings.addWidget(self.area)
        settings.addWidget(self.search_button)
        self.map_feedback=QLabel()
        self.map_feedback.setWordWrap(True)
        settings.addWidget(self.map_feedback)
        settings.addStretch()
        self.map_page = SearchMapPage(self)
        self.area.editingFinished.connect(self.save_manual_area)
        self.pages=QTabWidget();outer.addWidget(self.pages,1)
        self.results,self.results_page=self.make_table('Search Results',['Scene / product','Acquired UTC','Track','Direction','Polarization','Size'])
        row=QHBoxLayout();self.stack_button=self.button(row,'Find SBAS Stack',self.find_stack)
        self.button(row,'Select All',self.results.selectAll);self.button(row,'Download Raw Sources',self.download_results)
        self.results_page.layout().addLayout(row)
        self.stack_table,self.stack_page=self.make_table('Compatible Stack',['Scene / product','Acquired UTC','Track','Direction','Polarization','Baseline (m)'])
        row=QHBoxLayout();self.button(row,'Select All Scenes',self.stack_table.selectAll)
        self.stack_download_button=self.button(row,'Download Raw Scenes',self.download_stack)
        self.exclusions=self.button(row,'Show Stack Observations',self.show_observations)
        self.stack_page.layout().addLayout(row)
        self.pair_toggle=QPushButton('Create Interferograms · SBAS Pair Settings');self.pair_toggle.setCheckable(True)
        self.stack_page.layout().addWidget(self.pair_toggle)
        self.pair_options=QWidget();self.pair_toggle.toggled.connect(self.pair_options.setVisible)
        controls=QHBoxLayout();self.days=QLineEdit();self.days.setPlaceholderText('Max days');self.days.setToolTip('Maximum temporal separation in days');self.days.setMaximumWidth(85)
        self.metres=QLineEdit();self.metres.setPlaceholderText('Max metres');self.metres.setToolTip('Maximum perpendicular baseline difference in metres');self.metres.setMaximumWidth(95)
        self.channel=QComboBox();self.channel.addItem('Channel…');self.channel.addItems(['VV','VH','HH','HV'])
        self.overlap=QCheckBox('Require overlap');self.overlap.setToolTip('Optional user filter: require positive footprint intersection area. No overlap threshold is imposed by default.')
        for widget in (QLabel('Pair limits'),self.days,self.metres,self.channel,self.overlap):controls.addWidget(widget)
        self.pair_button=self.button(controls,'Build Pairs & Process',lambda:self.build_pairs(True))
        controls.setContentsMargins(0,0,0,0);self.pair_options.setLayout(controls)
        self.stack_page.layout().addWidget(self.pair_options);self.pair_options.hide()
        self.processing_options=QWidget();processing=QHBoxLayout(self.processing_options);processing.setContentsMargins(0,0,0,0)
        self.looks=QComboBox();self.looks.addItem('Looks: HyP3 default',None)
        for value in ('20x4','10x2'):self.looks.addItem(value,value)
        self.geometry=QCheckBox('Include DEM, incidence and look vectors (SLC)');self.geometry.setChecked(True)
        self.product.currentIndexChanged.connect(self.sync_processing_options)
        self.water_mask=QCheckBox('Water mask')
        for widget in (self.looks,self.geometry,self.water_mask):processing.addWidget(widget)
        self.button(processing,'Preview Pairs Only',lambda:self.build_pairs(False))
        self.stack_page.layout().addWidget(self.processing_options);self.processing_options.hide()
        self.pair_toggle.toggled.connect(self.processing_options.setVisible)
        self.submit_note=QLabel('Build Pairs & Process submits all generated pairs to HyP3 and uses ASF credits. Preview first to process a subset.')
        self.submit_note.setWordWrap(True);self.stack_page.layout().addWidget(self.submit_note)
        self.pairs,self.pair_page=self.make_table('SBAS Pairs',['First date','Second date','Days','Baseline Δ (m)','Overlap','Scene IDs'])
        row=QHBoxLayout();self.button(row,'Select All Pairs',self.pairs.selectAll)
        self.process_selected_button=self.button(row,'Process Selected Pairs',self.process_selected)
        self.download_button=self.button(row,'Download Raw Pair Sources',self.download_pairs)
        self.button(row,'Save Pair Plan',self.export_plan);self.pair_page.layout().addLayout(row)
        self.status=QLabel('Choose filters and an area, then Search ASF.');self.status.setWordWrap(True);outer.insertWidget(0,self.status)
        self._elapsed = QElapsedTimer()
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(1000)
        self._progress_timer.timeout.connect(self._show_elapsed)
        note=QLabel('Pair candidates use ASF baselines and your limits. Raw sources require interferogram processing before MintPy.');note.setWordWrap(True);note.setObjectName('muted');note.setStyleSheet('font-size:11px;');outer.addWidget(note)
        self.retry_search = QPushButton(ui_text('Retry search', '검색 다시 시도'))
        self.retry_search.clicked.connect(self.search)
        outer.insertWidget(1, self.retry_search, 0, Qt.AlignmentFlag.AlignLeft)
        self.retry_search.hide()
        self.results.itemSelectionChanged.connect(self.invalidate_stack)
        self.stack_table.itemSelectionChanged.connect(self.invalidate_pairs)
        for field in (self.days,self.metres):field.textChanged.connect(self.invalidate_pairs)
        self.channel.currentIndexChanged.connect(self.invalidate_pairs);self.overlap.toggled.connect(self.invalidate_pairs)
        self.pairs.itemSelectionChanged.connect(self.update_buttons)
        for field in (self.area,self.track):field.textChanged.connect(self.invalidate_search)
        for field in (self.product,self.direction,self.polarization):field.currentIndexChanged.connect(self.invalidate_search)
        self.start.dateChanged.connect(self.invalidate_search);self.end.dateChanged.connect(self.invalidate_search);self.limit.valueChanged.connect(self.invalidate_search)
        self.update_buttons()

    def sync_polarization_labels(self):
        is_burst = self.product.currentData() == 'BURST'
        self.polarization_label.setText('Burst polarization' if is_burst else 'Polarization (contains)')
        for dual, burst_label in (('VV+VH', 'VV or VH (separate bursts)'), ('HH+HV', 'HH or HV (separate bursts)')):
            self.polarization.setItemText(self.polarization.findData(dual), burst_label if is_burst else dual)

    def make_table(self,title,headers):
        page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,3,0,0)
        table=CatalogTable(headers)
        table.setRootIsDecorated(False);table.setAlternatingRowColors(True)
        table.setUniformRowHeights(True);table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.header().setStretchLastSection(True)
        layout.addWidget(table,1);self.pages.addTab(page,title)
        return table,page

    def button(self,row,text,fn):
        button=QPushButton(text);button.clicked.connect(fn);row.addWidget(button);return button

    def selected(self,table):return [item.data(0,Qt.ItemDataRole.UserRole) for item in table.selectedItems()]

    def update_buttons(self):
        self.search_button.setEnabled(not self.busy and not self._loading_filters)
        self.stack_button.setEnabled(not self.busy and len(self.results.selectedItems())==1)
        self.stack_download_button.setEnabled(not self.busy and bool(self.stack_result) and bool(self.stack_table.selectedItems()))
        self.pair_button.setEnabled(not self.busy and bool(self.stack_result) and len(self.stack_table.selectedItems())>=2)
        self.download_button.setEnabled(not self.busy and bool(self.network) and bool(self.pairs.selectedItems()))
        self.process_selected_button.setEnabled(not self.busy and bool(self.network) and bool(self.pairs.selectedItems()))

    def invalidate_pairs(self,*args):
        self.network=None;self.pairs.clear();self.update_buttons()

    def invalidate_stack(self):
        self.stack_result = None
        self.stack_table.clear()
        self.invalidate_pairs()

    def invalidate_search(self,*args):
        self._request_serial += 1
        self._loading_filters = False
        if self.busy:
            self._end_request()
        self.search_result=None;self.stack_result=None;self.network=None
        self.retry_search.hide()
        self.map_feedback.clear()
        for table in (self.results,self.stack_table,self.pairs):table.clear()
        self.status.setText('Filters changed. Search again to update results.');self.update_buttons()

    def set_map_area(self, geometry):
        try:
            self._save_search_area(geometry)
        except Exception as exc:
            self.map_feedback.setText(str(exc))
            return
        self.area.setText(geometry)
        self.map_page.map_view.set_area(geometry)
        self.map_feedback.setText(self.area_feedback())

    def area_feedback(self):
        if self.project_writable:
            return ui_text('Area selected. Press Search ASF.', '영역을 선택했습니다. 검색을 누르세요.')
        return ui_text('Another window manages this project. This search area is local to this window.',
                       '다른 창에서 이 프로젝트를 관리하고 있어 검색 영역은 이 창에서만 사용합니다.')

    def save_manual_area(self):
        text = self.area.text().strip()
        try:
            geometry = asf.area_wkt(text) if text else ''
            self._save_search_area(geometry)
        except Exception as exc:
            self.map_feedback.setText(str(exc))
            return
        if self.map_page.map_view is not None:
            self.map_page.map_view.set_area(geometry)
        if not self.project_writable:
            self.map_feedback.setText(self.area_feedback())

    def _save_search_area(self, geometry, filters=None):
        if self.project is None or not self.project_writable:
            return
        research = self.project.data.setdefault('research', {})
        values = {'search_aoi': geometry}
        if filters is not None:
            values['search_filters'] = dict(filters)
        if all(research.get(key) == value for key, value in values.items()):
            return
        previous = {key: research[key] for key in values if key in research}
        research.update(values)
        try:
            self.project.save()
        except Exception:
            for key in values:
                if key in previous:
                    research[key] = previous[key]
                else:
                    research.pop(key, None)
            raise

    def criteria(self):
        track=self.track.text().strip()
        if track and (not track.isdigit() or not 1<=int(track)<=175):raise ValueError('Sentinel-1 relative orbit must be 1–175, or blank.')
        return dict(product=self.product.currentData(),area=asf.area_wkt(self.area.text()),start=self.start.date().toString('yyyy-MM-dd'),end=self.end.date().toString('yyyy-MM-dd'),
            limit=self.limit.value(),relativeOrbit=track,flightDirection=self.direction.currentText() if self.direction.currentIndex() else '',
            polarization=self.polarization.currentData())

    def _elapsed_text(self):
        seconds = self._elapsed.elapsed() // 1000
        return ui_text(f'{seconds} s elapsed', f'{seconds}초 경과')

    def _show_elapsed(self):
        self.status.setText(f'{self._progress_message} · {self._elapsed_text()}')

    def _end_request(self):
        self._progress_timer.stop()
        self.busy = False
        self.filters.setEnabled(True)
        self.pages.setEnabled(True)
        self.update_buttons()

    def task(self, message, work, done, table_result=False, retry_search=False):
        if self.busy:
            return
        self.busy = True
        self._request_serial += 1
        serial = self._request_serial
        self.filters.setEnabled(table_result)
        self.pages.setEnabled(False)
        self._elapsed.start()
        self._progress_message = message
        self._show_elapsed()
        self._progress_timer.start()
        self.update_buttons()

        def current():
            return isValid(self) and serial == self._request_serial

        def apply_result(result):
            if not current():
                return
            try:
                done(result)
                self.store()
                if table_result:
                    self.status.setText(f'{self.status.text()} · {self._elapsed_text()}')
            except Exception as exc:
                self.status.setText(str(exc))
            finally:
                self._end_request()

        def complete(result):
            if not current():
                return
            if table_result:
                count = len(result['features'])
                self._progress_message = ui_text(f'Displaying {count:,} ASF results…',
                                                 f'ASF 응답 {count:,}건을 표에 표시하는 중…')
                self._show_elapsed()
                QTimer.singleShot(0, self, lambda: apply_result(result))
            else:
                apply_result(result)

        def failed(error):
            if not current():
                return
            self.status.setText(f'ASF: {error} · {self._elapsed_text()}')
            self.retry_search.setVisible(retry_search)
            self._end_request()

        background(work, complete, failed)

    def fill_products(self,table,features,baseline=False):
        rows=[]
        for feature in features:
            p=asf.properties(feature);size=p.get('bytes')
            last=str(p.get('perpendicularBaseline','Unknown')) if baseline else (f'{int(size)/1024**3:.2f} GiB' if str(size).isdigit() else 'Unknown')
            row=QTreeWidgetItem([str(p.get('sceneName','Unknown')),str(p.get('startTime','')),str(p.get('pathNumber','')),str(p.get('flightDirection','')),str(p.get('polarization','')),last])
            row.setData(0,Qt.ItemDataRole.UserRole,feature)
            rows.append(row)
        table.clear()
        table.addTopLevelItems(rows)

    def search(self):
        if self.busy or self._loading_filters:return
        try:
            filters=self.criteria()
            if filters['start'] > filters['end']:
                raise ValueError('Start date must not be after end date.')
            self._save_search_area(filters['area'], filters)
        except Exception as exc:
            self.map_feedback.setText(str(exc))
            self.status.setText(str(exc))
            return
        self.retry_search.hide()
        self.map_feedback.clear()
        self.pages.setCurrentWidget(self.results_page)
        self.show_results_requested.emit()
        def done(result):
            self.invalidate_stack()
            self.search_result=result;self.fill_products(self.results,result['features']);self.pages.setCurrentWidget(self.results_page)
            count = len(result['features'])
            if count:
                message = ui_text(f'{count:,} results. Select one reference scene to find its ASF baseline stack.',
                                  f'검색 결과 {count:,}건. 기준 장면 하나를 선택하면 SBAS 스택을 찾을 수 있습니다.')
            else:
                message = ui_text('ASF returned 0 scenes for these filters. Review the area, dates, orbit and polarization in Map search.',
                                  'ASF 검색 결과 0건. 지도 검색에서 영역, 기간, 궤도, 편파 조건을 확인하세요.')
            if result['limited']:
                message += ui_text(' Result limit reached. Refine the filters or increase the limit.',
                                   ' 결과 상한에 도달했습니다. 검색 조건이나 결과 상한을 조정하세요.')
            self.status.setText(message)
        self.task(ui_text('Searching the ASF catalog…', 'ASF 카탈로그 검색 중…'),
                  lambda:asf.search(filters),done,table_result=True,retry_search=True)

    def find_stack(self):
        if self.busy:return
        selected=self.selected(self.results)
        if len(selected)!=1 or not self.search_result:return
        seed=selected[0];filters=dict(self.search_result['filters'])
        def done(result):
            current = self.selected(self.results)
            if len(current) != 1 or asf.identity(current[0]) != asf.identity(seed):
                return
            self.invalidate_pairs()
            self.stack_result=result;self.fill_products(self.stack_table,result['features'],True);self.stack_table.selectAll()
            self.pages.setCurrentWidget(self.stack_page)
            count = len(result['features'])
            excluded = len(result['observations'])
            self.status.setText(ui_text(
                f'{count:,} compatible scenes. Select scenes to create interferograms or download raw sources. '
                f'See stack observations for {excluded:,} excluded entries.',
                f'호환 장면 {count:,}건. 장면을 선택해 간섭쌍을 만들거나 원본을 내려받을 수 있습니다. '
                f'제외된 {excluded:,}건은 스택 관측 내역에서 확인하세요.'))
        self.task(ui_text('Fetching the ASF baseline stack…', 'ASF 기준 장면의 SBAS 스택 조회 중…'),
                  lambda:asf.stack(seed,filters),done,table_result=True)

    def build_pairs(self,submit=True):
        if not self.stack_result:return
        if submit and not self.can_process_channel():return
        try:days=float(self.days.text());metres=float(self.metres.text())
        except ValueError:self.status.setText('Enter your maximum temporal baseline (days) and perpendicular baseline (metres).');return
        features=self.selected(self.stack_table);channel=self.channel.currentText();overlap=self.overlap.isChecked()
        def done(network):
            self.network=network;self.pairs.clear()
            dates = {asf.identity(f): asf.acquired(f).date().isoformat() for f in features}
            rows = []
            for pair in network['pairs']:
                a,b=pair['reference'],pair['secondary']
                row=QTreeWidgetItem([dates[a],dates[b],f"{pair['days']:g}",f"{pair['metres']:g}",'Yes' if pair['overlap'] else 'No',a+' → '+b])
                row.setData(0,Qt.ItemDataRole.UserRole,pair)
                rows.append(row)
            self.pairs.addTopLevelItems(rows)
            self.pages.setCurrentWidget(self.pair_page)
            self.status.setText(f"{len(network['pairs'])} candidate pairs · {len(network['products'])} unique sources · {len(network['components'])} connected components · {len(network['isolated'])} isolated scenes · {len(network['unused_channel'])} outside chosen channel. Processing progress and result downloads appear in InSAR Jobs.")
            if submit and network['pairs']:self.processing_requested.emit(network,features,self.processing_parameters())
        self.task('Building pairs using your limits…',lambda:asf.pair_network(features,days,metres,channel,overlap),done)

    def sync_processing_options(self):
        is_burst = self.product.currentData() == 'BURST'
        index = self.looks.findData('5x1')
        if is_burst and index < 0:
            self.looks.addItem('5x1', '5x1')
        elif not is_burst and index >= 0:
            if self.looks.currentIndex() == index:
                self.looks.setCurrentIndex(0)
            self.looks.removeItem(index)
        self.geometry.setEnabled(not is_burst)

    def can_process_channel(self):
        if self.channel.currentText() in ('VV', 'HH'):
            return True
        self.status.setText(ui_text(
            'Choose VV or HH for HyP3 InSAR processing. VH and HV are available for pair preview and raw download.',
            'HyP3 간섭쌍 처리는 VV 또는 HH를 선택하세요. VH와 HV는 간섭쌍 미리보기와 원본 다운로드에 사용할 수 있습니다.'))
        return False

    def processing_parameters(self):
        return dict(looks=self.looks.currentData(),include_geometry=self.geometry.isChecked(),apply_water_mask=self.water_mask.isChecked())

    def process_selected(self):
        if not self.network or not self.stack_result or not self.can_process_channel():return
        pairs=self.selected(self.pairs)
        if pairs:self.processing_requested.emit({**self.network,'pairs':pairs},self.stack_result['features'],self.processing_parameters())

    def download_results(self):
        self.send_sources(self.selected(self.results))

    def download_stack(self):
        if self.busy or not self.stack_result:return
        features=self.selected(self.stack_table)
        if not features:self.status.setText('Select scenes in Compatible Stack first.');return
        self.store(selected_scenes=[asf.identity(f) for f in features])
        self.send_sources(features)

    def download_pairs(self):
        if not self.network or not self.stack_result:return
        pairs=self.selected(self.pairs);ids={p[k] for p in pairs for k in ('reference','secondary')}
        features=[f for f in self.stack_result['features'] if asf.identity(f) in ids]
        self.store(selected_pairs=pairs);self.send_sources(features)

    def send_sources(self,features):
        try:
            if not features:raise ValueError('Select scenes or pairs first.')
            tasks=asf.downloads(features);self.download_requested.emit(tasks)
        except Exception as exc:self.status.setText(str(exc))

    def show_observations(self):
        from PySide6.QtWidgets import QDialog,QPlainTextEdit
        dialog=QDialog(self);dialog.setWindowTitle('ASF stack observations');dialog.resize(800,500);layout=QVBoxLayout(dialog)
        text=QPlainTextEdit();text.setReadOnly(True);text.setPlainText(json.dumps((self.stack_result or {}).get('observations',[]),indent=2));layout.addWidget(text);dialog.exec()

    def store(self,selected_pairs=None,selected_scenes=None):
        if not self.project or not self.project_writable:return
        state=dict(search=self.search_result,stack=self.stack_result,network=self.network)
        if selected_pairs is not None:state['download_selected_pairs']=selected_pairs
        if selected_scenes is not None:state['download_selected_scenes']=selected_scenes
        path=self.project.root/'working/research-plan.json';temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps(state,ensure_ascii=False,separators=(',',':')),encoding='utf-8');temporary.replace(path)

    def _restore_search_form(self, snapshot, area, *, legacy=False):
        today = QDate.currentDate()
        product, direction, polarization, track = 'SLC', '', '', ''
        start, end, limit = today.addYears(-1), today, 500
        restored = False
        if isinstance(snapshot, dict):
            try:
                source_area = asf.area_wkt(snapshot['area'])
                source_product = self.product.findData(snapshot['product'])
                source_polarization = self.polarization.findData(snapshot.get('polarization', ''))
                source_direction = snapshot.get('flightDirection', '')
                source_track = str(snapshot.get('relativeOrbit', ''))
                source_start = QDate.fromString(snapshot['start'], 'yyyy-MM-dd')
                source_end = QDate.fromString(snapshot['end'], 'yyyy-MM-dd')
                source_limit = snapshot.get('limit', 500)
                valid = (source_product >= 0 and source_polarization >= 0
                         and source_direction in ('', 'ASCENDING', 'DESCENDING')
                         and (not source_track or source_track.isascii() and source_track.isdigit() and 1 <= int(source_track) <= 175)
                         and source_start.isValid() and source_end.isValid()
                         and self.start.minimumDate() <= source_start <= source_end <= self.end.maximumDate()
                         and type(source_limit) is int and self.limit.minimum() <= source_limit <= self.limit.maximum())
                # A legacy result may predate an explicitly changed or cleared map area.
                if valid and legacy and area is not None:
                    valid = bool(area) and wkt.loads(asf.area_wkt(area)).equals(wkt.loads(source_area))
                if valid:
                    product, direction = snapshot['product'], source_direction
                    polarization, track = snapshot.get('polarization', ''), source_track
                    start, end, limit = source_start, source_end, source_limit
                    if area is None:
                        area = source_area
                    restored = True
            except (KeyError, TypeError, AttributeError, ValueError, ShapelyError):
                pass
        area_changed = self.area.text() != (area or '')
        with ExitStack() as blocked:
            for field in (self.product, self.direction, self.polarization, self.track, self.start, self.end, self.limit, self.area):
                blocked.enter_context(QSignalBlocker(field))
            self.product.setCurrentIndex(self.product.findData(product))
            self.direction.setCurrentIndex(self.direction.findText(direction) if direction else 0)
            self.sync_polarization_labels()
            self.polarization.setCurrentIndex(self.polarization.findData(polarization))
            self.track.setText(track)
            self.start.setDate(start)
            self.end.setDate(end)
            self.limit.setValue(limit)
            self.area.setText(area or '')
        self.sync_processing_options()
        if not legacy or area_changed:
            self.map_page.project_changed()
        if restored:
            self.status.setText(ui_text('Search filters restored. Press Search ASF to update the results.',
                                        '저장된 검색 조건을 복원했습니다. 검색을 눌러 결과를 갱신하세요.'))
        else:
            self.status.setText(ui_text('Select a search area on the map or enter coordinates.',
                                        '지도에서 검색 영역을 선택하거나 경도·위도를 입력하세요.'))
        return restored

    def bind_project(self, project):
        if self.project is project:
            return
        self.project = project
        self.invalidate_search()
        research = project.data.get('research', {}) if project else {}
        if not isinstance(research, dict):
            research = {}
        area = research.get('search_aoi')
        if area is not None and not isinstance(area, str):
            area = ''
        if self._restore_search_form(research.get('search_filters'), area) or not project:
            return
        path = project.root / 'working' / 'research-plan.json'
        if not path.is_file() or area == '':
            return
        # Older plans contain the full ASF response and can be several megabytes.
        # Read in the background, without loading stale rows or issuing a new query.
        serial = self._request_serial
        self._loading_filters = True
        self.status.setText(ui_text('Reading saved search filters…', '저장된 검색 조건을 읽는 중…'))
        self.update_buttons()
        def read_legacy_filters():
            with path.open(encoding='utf-8') as stream:
                return (json.load(stream).get('search') or {}).get('filters')
        def finish(snapshot):
            if not isValid(self) or self._request_serial != serial:
                return
            self._loading_filters = False
            self._restore_search_form(snapshot, area, legacy=True)
            self.update_buttons()
        background(read_legacy_filters, finish, lambda error: finish(None))

    def export_plan(self):
        if not self.network:self.status.setText('Build pairs before saving a plan.');return
        path,_=QFileDialog.getSaveFileName(self,'Save SBAS pair plan',str(self.project.root/'exports/sbas-pairs.json'),'JSON (*.json)')
        if path:Path(path).write_text(json.dumps(dict(stack=self.stack_result,network=self.network,selected_pairs=self.selected(self.pairs)),indent=2),encoding='utf-8');self.status.setText('Pair plan saved: '+path)
