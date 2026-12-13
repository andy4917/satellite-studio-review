"""Prepare the editable map independently of the format selected for analysis."""
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QTabWidget,QLabel,QComboBox,QLineEdit,QFormLayout
from .spatial_workflow import snapshot_payload


class PalettePreparation(QWidget):
    def __init__(self, w):
        super().__init__()
        self.w=w
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        self.actions=QWidget()
        actions=QFormLayout(self.actions)
        actions.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.edit_name=QLineEdit()
        self.edit_name.setMaxLength(80)
        self.name_label=QLabel('구역 이름으로 저장')
        actions.addRow(self.name_label,self.edit_name)
        self.save_button=w.v4_palette.save_boundary
        self.open_button=QPushButton('공간분석에서 열기')
        self.open_button.setEnabled(False)
        self.saved_id=None
        actions.addRow(self.save_button)
        self.measurements_save=QPushButton('데이터 저장')
        self.measurements_save.hide()
        actions.addRow(self.measurements_save)
        self.measurements_save.clicked.connect(self.save)
        actions.addRow(self.open_button)
        self.feedback=QLabel()
        self.feedback.setWordWrap(True)
        actions.addRow(self.feedback)
        self.open_button.clicked.connect(self.open_saved)
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        self.tabs.setCornerWidget(w.v4_palette.toggle)
        self.map_actions=QVBoxLayout()
        self.map_actions.setContentsMargins(0,0,0,0)
        w.v4_palette.tools_form.insertRow(5,self.map_actions)
        self.map_actions.addWidget(self.actions)
        self.tabs.addTab(w.v4_palette,'초록 경계 편집')
        self.tabs.addTab(w.v4_plate_compare,'실측값 데이터 입력')
        w.v4_plate_compare.use_as_input()
        for widget in (w.v4_palette.apply_button,w.v4_palette.analysis_save_button,
                       w.v4_palette.results_apply_button,w.v4_plate_compare.analysis_save_button):
            widget.hide()
        w.v4_palette.edit_save_requested.connect(self.save)
        self.tabs.currentChanged.connect(self._show_input_points)

    def _show_input_points(self,index):
        self.w.v4_palette.toggle.setVisible(index==0)
        self.name_label.setVisible(index==0)
        self.edit_name.setVisible(index==0)
        self.save_button.setVisible(index==0)
        self.measurements_save.setVisible(index==1)
        target=self.layout() if index else self.map_actions
        target.addWidget(self.actions)
        self.actions.show()
        if index!=0:return
        editor=self.w.v4_plate_compare.export_settlement_state()
        if editor.get('data',{}).get('plates') and editor!=self.w.v4_palette.settlement_state:
            self.w.v4_palette.set_settlement_state(editor)

    def save(self):
        flow=self.w.v4_spatial_workflow
        if flow.busy():
            self.feedback.setText('진행 중인 작업이 끝난 뒤 저장하세요.');return
        try:
            return flow.save_format(current=True,name=self.edit_name.text() if self.tabs.currentIndex()==0 else '')
        except ValueError as exc:
            self.feedback.setText(str(exc))

    def open_saved(self):
        flow=self.w.v4_spatial_workflow
        if not self.saved_id or flow.busy():return
        self.w.v4_go('spatial')
        if not getattr(self.w,'active_format_id',None):
            flow.load_format(self.saved_id)

    def select(self,index):
        self.tabs.setCurrentIndex(index)


def prepare_statistics_input(store,rid,grid):
    """Adapt an immutable format to the NISAR statistics engine's HDF5 input."""
    import h5py
    import numpy as np
    from rasterio.crs import CRS
    import tempfile
    from pathlib import Path
    a,b,x,d,e,y=grid.transform
    crs=CRS.from_user_input(grid.crs);epsg=crs.to_epsg()
    if b or d or not epsg:
        return None
    folder=store.root/'formats';folder.mkdir(exist_ok=True,parents=True)
    target=folder/(rid+'.h5')
    if target.is_file():return target
    with tempfile.NamedTemporaryFile(dir=folder,suffix='.tmp',delete=False) as handle:
        temp=Path(handle.name)
    try:
        with h5py.File(temp,'w') as output:
            attrs=dict(X_FIRST=x,Y_FIRST=y,X_STEP=a,Y_STEP=e,EPSG=epsg,UNIT=grid.unit,
                       FILE_TYPE='timeseries',COMPONENT=(grid.source or {}).get('component','LOS'))
            if crs.is_projected and crs.linear_units_factor[1]==1:attrs.update(X_UNIT='m',Y_UNIT='m')
            output.attrs.update(attrs)
            output['date']=np.array([str(day).replace('-','') for day in grid.dates],dtype='S8')
            cube=output.create_dataset('timeseries',shape=grid.values.shape,dtype=grid.values.dtype)
            for i,layer in enumerate(grid.values):cube[i]=np.where(grid.valid_mask,layer,np.nan)
        temp.replace(target)
    finally:temp.unlink(missing_ok=True)
    return target


def apply_format(w,header,payload):
    grid=payload.get('palette_grid') or payload['grid']
    state=snapshot_payload(payload.get('settlement_state',{}))
    studio=getattr(w,'v10_studio',None)
    if studio is not None:
        studio.set_format_measurements(state)
        studio.accept_regions(dict(grid=grid,sectors=payload['sectors'],names=payload.get('names',{})),
                              header['id'],header['title'])
    if 'statistics_input' in payload:
        source=payload.get('statistics_input')
        panel=w.spatial
        panel.follow_latest=False;panel.mask_auto=False;panel.quality_auto=False
        panel.mask.clear();panel.quality.clear();panel.threshold.clear()
        panel.path.setText(str(source) if source else '')
        panel.invalidate()
        if source:panel.probe()
        else:panel.status.setText('이 격자의 회전 또는 좌표계는 Moran 파일 입력에서 지원하지 않습니다.')
        w.analysis_format_grid=grid
        w.analysis_format_state=state
        if w.plate_comparison.isVisible():w.plate_comparison.prepare_inputs()
    if studio is not None:studio.comparison_page.prepare_inputs()
    planner=w.v3_plates
    planner.set_grid_object(payload['grid'])
    planner.set_region_context(payload['boundary'],payload.get('names',{}))
    planner.map.show_measured_plates(state)
    w.active_format_id=header['id']


def format_entries(store):
    records=[r for r in store.records() if r['kind']=='regions']
    from collections import Counter
    names=Counter(r['title'] for r in records if r['id'].startswith('edit_'))
    choices=[]
    if (store.root/'palette_current.npz').is_file():
        choices.append(('현재 프로젝트 편집본','palette_current'))
    for record in records:
        rid=record['id']
        stamp=record['created'][:19].replace('T',' ')
        label=stamp+' · '+rid[-6:]
        if rid.startswith('edit_'):
            title=record['title']
            label=title if names[title]==1 else title+' · '+label
        choices.append((label,rid))
    return choices


def set_format_choices(choice,entries,selected):
    from .spatial_controls import replace_choices
    from ..input.language import LITERAL_ROLE
    replace_choices(choice,entries,selected)
    for index,(_,rid) in enumerate(entries):
        literal=bool(rid and rid.startswith('edit_'))
        if bool(choice.itemData(index,LITERAL_ROLE))!=literal:
            choice.setItemData(index,literal,LITERAL_ROLE)


def add_format_selector(w,layout):
    row=QHBoxLayout();choice=QComboBox();button=QPushButton('구역 불러오기')
    row.addWidget(choice,1);row.addWidget(button);layout.addLayout(row)
    def refresh():
        entries=format_entries(w.v4_spatial_workflow.store)
        set_format_choices(choice,entries,getattr(w,'active_format_id',None))
    def load():
        if choice.currentData():
            w.v4_spatial_workflow.load_format(choice.currentData())
    button.clicked.connect(load)
    w.refresh_format_choices=refresh
