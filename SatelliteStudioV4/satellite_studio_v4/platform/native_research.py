"""Native ASF filter → results → baseline stack → pair selection workspace."""
import json
from pathlib import Path
from PySide6.QtCore import Qt,QDate,Signal
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QLineEdit,
    QComboBox,QDateEdit,QSpinBox,QPushButton,QTreeWidget,QTreeWidgetItem,QTabWidget,QCheckBox,QFileDialog,QHeaderView)
from satellite_studio_v4.core.jobs import background
from . import asf_provider as asf

class NativeResearch(QWidget):
    download_requested=Signal(object)
    processing_requested=Signal(object,object,object)
    def __init__(self,parent=None):
        super().__init__(parent);self.project=None;self.search_result=None;self.stack_result=None;self.network=None;self.busy=False
        outer=QVBoxLayout(self);outer.setContentsMargins(4,4,4,4);outer.setSpacing(5)
        self.filters=QWidget();form=QGridLayout(self.filters);form.setContentsMargins(0,0,0,0)
        self.product=QComboBox();self.product.addItem('Sentinel-1 SLC','SLC');self.product.addItem('Sentinel-1 Bursts','BURST')
        self.direction=QComboBox();self.direction.addItems(['Any direction','ASCENDING','DESCENDING'])
        self.polarization=QComboBox();self.polarization.addItems(['Any polarization','VV','VV+VH','HH','HH+HV','VH','HV'])
        self.track=QLineEdit();self.track.setPlaceholderText('Any track');self.track.setMaximumWidth(90)
        self.start=QDateEdit(QDate.currentDate().addYears(-1));self.end=QDateEdit(QDate.currentDate())
        for field in (self.start,self.end):field.setCalendarPopup(True);field.setDisplayFormat('yyyy-MM-dd')
        self.limit=QSpinBox();self.limit.setRange(1,10000);self.limit.setValue(500);self.limit.setToolTip('Maximum search results, not a scientific threshold. Increase if the result list is capped.')
        self.area=QLineEdit();self.area.setPlaceholderText('lon, lat  |  west, south, east, north  |  WKT polygon')
        self.search_button=QPushButton('Search ASF');self.search_button.setProperty('role','primary');self.search_button.clicked.connect(self.search)
        self.direction.setMinimumWidth(150)
        self.track.setMaximumWidth(150)
        for column,(label,widget) in enumerate([('Product',self.product),('Direction',self.direction),('Polarization',self.polarization),('Track',self.track),('Result limit',self.limit)]):
            form.addWidget(QLabel(label),0,column)
            form.addWidget(widget,1,column)
            form.setColumnStretch(column,1)
        dates=QHBoxLayout();dates.setContentsMargins(0,0,0,0)
        dates.addWidget(QLabel('From'));dates.addWidget(self.start,1);dates.addWidget(QLabel('To'));dates.addWidget(self.end,1)
        form.addLayout(dates,2,0,1,2)
        form.addWidget(QLabel('Area (WGS84)'),3,0)
        form.addWidget(self.area,3,1,1,3)
        form.addWidget(self.search_button,3,4)
        outer.addWidget(self.filters)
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
        for value in ('20x4','10x2','5x1'):self.looks.addItem(value,value)
        self.geometry=QCheckBox('Include DEM + incidence (SLC)');self.geometry.setChecked(True)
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
        self.status=QLabel('Choose filters and an area, then Search ASF.');self.status.setWordWrap(True);outer.addWidget(self.status)
        note=QLabel('Pair candidates use ASF baselines and your limits. Raw sources require interferogram processing before MintPy.');note.setWordWrap(True);note.setObjectName('muted');note.setStyleSheet('font-size:11px;');outer.addWidget(note)
        self.results.itemSelectionChanged.connect(self.update_buttons)
        self.stack_table.itemSelectionChanged.connect(self.invalidate_pairs)
        for field in (self.days,self.metres):field.textChanged.connect(self.invalidate_pairs)
        self.channel.currentIndexChanged.connect(self.invalidate_pairs);self.overlap.toggled.connect(self.invalidate_pairs)
        self.pairs.itemSelectionChanged.connect(self.update_buttons)
        for field in (self.area,self.track):field.textChanged.connect(self.invalidate_search)
        for field in (self.product,self.direction,self.polarization):field.currentIndexChanged.connect(self.invalidate_search)
        self.start.dateChanged.connect(self.invalidate_search);self.end.dateChanged.connect(self.invalidate_search);self.limit.valueChanged.connect(self.invalidate_search)
        self.update_buttons()

    def make_table(self,title,headers):
        page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,3,0,0)
        table=QTreeWidget();table.setHeaderLabels(headers);table.setRootIsDecorated(False);table.setAlternatingRowColors(True)
        table.setUniformRowHeights(True);table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        table.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        table.header().setStretchLastSection(True)
        layout.addWidget(table,1);self.pages.addTab(page,title)
        return table,page

    def button(self,row,text,fn):
        button=QPushButton(text);button.clicked.connect(fn);row.addWidget(button);return button

    def selected(self,table):return [item.data(0,Qt.ItemDataRole.UserRole) for item in table.selectedItems()]

    def update_buttons(self):
        self.search_button.setEnabled(not self.busy)
        self.stack_button.setEnabled(not self.busy and len(self.results.selectedItems())==1)
        self.stack_download_button.setEnabled(not self.busy and bool(self.stack_result) and bool(self.stack_table.selectedItems()))
        self.pair_button.setEnabled(not self.busy and bool(self.stack_result) and len(self.stack_table.selectedItems())>=2)
        self.download_button.setEnabled(not self.busy and bool(self.network) and bool(self.pairs.selectedItems()))
        self.process_selected_button.setEnabled(not self.busy and bool(self.network) and bool(self.pairs.selectedItems()))

    def invalidate_pairs(self,*args):
        self.network=None;self.pairs.clear();self.update_buttons()

    def invalidate_search(self,*args):
        self.search_result=None;self.stack_result=None;self.network=None
        for table in (self.results,self.stack_table,self.pairs):table.clear()
        self.status.setText('Filters changed. Search again to update results.');self.update_buttons()

    def criteria(self):
        track=self.track.text().strip()
        if track and (not track.isdigit() or not 1<=int(track)<=175):raise ValueError('Sentinel-1 relative orbit must be 1–175, or blank.')
        return dict(product=self.product.currentData(),area=asf.area_wkt(self.area.text()),start=self.start.date().toString('yyyy-MM-dd'),end=self.end.date().toString('yyyy-MM-dd'),
            limit=self.limit.value(),relativeOrbit=track,flightDirection=self.direction.currentText() if self.direction.currentIndex() else '',
            polarization=self.polarization.currentText() if self.polarization.currentIndex() else '')

    def task(self,message,work,done):
        if self.busy:return
        self.busy=True;self.filters.setEnabled(False);self.pages.setEnabled(False);self.status.setText(message);self.update_buttons()
        def complete(result):
            self.busy=False;self.filters.setEnabled(True);self.pages.setEnabled(True)
            try:done(result);self.store()
            except Exception as exc:self.status.setText(str(exc))
            self.update_buttons()
        def failed(error):self.busy=False;self.filters.setEnabled(True);self.pages.setEnabled(True);self.status.setText('ASF: '+error);self.update_buttons()
        background(work,complete,failed)

    def fill_products(self,table,features,baseline=False):
        table.clear()
        for feature in features:
            p=asf.properties(feature);size=p.get('bytes')
            last=str(p.get('perpendicularBaseline','Unknown')) if baseline else (f'{int(size)/1024**3:.2f} GiB' if str(size).isdigit() else 'Unknown')
            row=QTreeWidgetItem([str(p.get('sceneName','Unknown')),str(p.get('startTime','')),str(p.get('pathNumber','')),str(p.get('flightDirection','')),str(p.get('polarization','')),last])
            row.setData(0,Qt.ItemDataRole.UserRole,feature);row.setToolTip(0,json.dumps(p,indent=2))
            for column in range(1,table.columnCount()):row.setToolTip(column,row.text(column))
            table.addTopLevelItem(row)

    def search(self):
        try:filters=self.criteria()
        except Exception as exc:self.status.setText(str(exc));return
        self.invalidate_search()
        def done(result):
            self.search_result=result;self.fill_products(self.results,result['features']);self.pages.setCurrentWidget(self.results_page)
            self.status.setText(f"{len(result['features'])} results. Select ONE reference scene to find its ASF baseline stack."+(' Result limit reached: refine filters or increase the limit.' if result['limited'] else ''))
        self.task('Searching the ASF catalog…',lambda:asf.search(filters),done)

    def find_stack(self):
        selected=self.selected(self.results)
        if len(selected)!=1 or not self.search_result:return
        seed=selected[0];filters=dict(self.search_result['filters']);self.stack_result=None;self.invalidate_pairs()
        def done(result):
            self.stack_result=result;self.fill_products(self.stack_table,result['features'],True);self.stack_table.selectAll()
            self.pages.setCurrentWidget(self.stack_page)
            self.status.setText(f"{len(result['features'])} compatible scenes. Select scenes and open Create Interferograms to build/process pairs. Download Raw Scenes only retrieves source acquisitions. {len(result['observations'])} provider entries outside these criteria or incomplete; see observations.")
        self.task('Fetching the reference scene’s ASF baseline stack…',lambda:asf.stack(seed,filters),done)

    def build_pairs(self,submit=True):
        if not self.stack_result:return
        try:days=float(self.days.text());metres=float(self.metres.text())
        except ValueError:self.status.setText('Enter your maximum temporal baseline (days) and perpendicular baseline (metres).');return
        features=self.selected(self.stack_table);channel=self.channel.currentText();overlap=self.overlap.isChecked()
        def done(network):
            self.network=network;self.pairs.clear();lookup={asf.identity(f):f for f in features}
            for pair in network['pairs']:
                a,b=(lookup[pair[k]] for k in ('reference','secondary'))
                row=QTreeWidgetItem([asf.acquired(a).date().isoformat(),asf.acquired(b).date().isoformat(),f"{pair['days']:g}",f"{pair['metres']:g}",'Yes' if pair['overlap'] else 'No',pair['reference']+' → '+pair['secondary']])
                row.setData(0,Qt.ItemDataRole.UserRole,pair);self.pairs.addTopLevelItem(row)
            self.pages.setCurrentWidget(self.pair_page)
            self.status.setText(f"{len(network['pairs'])} candidate pairs · {len(network['products'])} unique sources · {len(network['components'])} connected components · {len(network['isolated'])} isolated scenes · {len(network['unused_channel'])} outside chosen channel. Processing progress and result downloads appear in InSAR Jobs.")
            if submit and network['pairs']:self.processing_requested.emit(network,features,self.processing_parameters())
        self.task('Building pairs using your limits…',lambda:asf.pair_network(features,days,metres,channel,overlap),done)

    def processing_parameters(self):
        return dict(looks=self.looks.currentData(),include_geometry=self.geometry.isChecked(),apply_water_mask=self.water_mask.isChecked())

    def process_selected(self):
        if not self.network or not self.stack_result:return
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
        if not self.project:return
        state=dict(search=self.search_result,stack=self.stack_result,network=self.network)
        if selected_pairs is not None:state['download_selected_pairs']=selected_pairs
        if selected_scenes is not None:state['download_selected_scenes']=selected_scenes
        path=self.project.root/'working/research-plan.json';temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps(state,indent=2),encoding='utf-8');temporary.replace(path)

    def bind_project(self,project):self.project=project

    def export_plan(self):
        if not self.network:self.status.setText('Build pairs before saving a plan.');return
        path,_=QFileDialog.getSaveFileName(self,'Save SBAS pair plan',str(self.project.root/'exports/sbas-pairs.json'),'JSON (*.json)')
        if path:Path(path).write_text(json.dumps(dict(stack=self.stack_result,network=self.network,selected_pairs=self.selected(self.pairs)),indent=2),encoding='utf-8');self.status.setText('Pair plan saved: '+path)
