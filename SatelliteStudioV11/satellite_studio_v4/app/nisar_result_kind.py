"""Separate displacement and surface-moisture result navigation, sharing one canvas."""
from pathlib import Path
from types import MethodType
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel


def kind_for_info(info):
    if info and (info.attrs.get('FILE_TYPE')=='soilMoisture' or info.attrs.get('SOURCE')=='NISAR SME2'
        or str(info.attrs.get('UNIT','')).replace(' ','') in ('m^3/m^3','m3/m3','m³/m³')):return 'soil'
    return 'displacement'


def folder_for(w,kind):
    value=w.project.data.get('nisar',{}).get('last_sme2' if kind=='soil' else 'last_mintpy')
    return w.project.resolve(value) if value else None


def update_result_visibility(w):
    kind=getattr(w,'_v6_result_kind',None)
    if kind is None:return
    source=w.result_mode.currentIndex()==0
    expected='SME2' if kind=='soil' else 'GUNW'
    ready=any(p.kind==expected for p in w.native.products) if source else bool(w.viewer.info and kind_for_info(w.viewer.info)==kind)
    w.result_tabs.setVisible(ready);w.v6_results_empty.setVisible(not ready)
    if not ready:
        name='SME2 표층수분' if kind=='soil' else 'GUNW LOS 변위'
        w.v6_results_empty.setText(name+(' 원본 제품이 없습니다. 데이터 입력에서 해당 제품을 추가하세요.' if source
            else ' 결과를 불러오는 중입니다.' if getattr(w,'_v6_loading_result',False)
            else ' 분석 결과가 없습니다. 데이터 입력에서 분석을 완료하면 이곳에 표시됩니다.'))
    w.result_choice.setVisible(kind=='displacement' and not source and bool(getattr(w,'show_comparison',False)))


def native_products(w,kind):
    expected='SME2' if kind=='soil' else 'GUNW'
    products=[p for p in w.products if p.kind==expected]
    if products:return products
    folder=folder_for(w,kind)
    if folder is None:return []
    # Existing inspection results remain valid only for the same source files.
    cached=w._v6_native_by_kind.get(kind)
    if cached and cached[0]==str(folder):
        try:
            for product in cached[1]:product.unchanged()
            return cached[1]
        except (OSError,ValueError):pass
    manifest=folder/('provenance.json' if kind=='soil' else 'request.json')
    if not manifest.is_file():return []
    try:
        data=json.loads(manifest.read_text(encoding='utf-8'));records=data.get('inputs',[])
        from satellite_studio_v4.input.products import inspect
        paths=[item.get('file') if isinstance(item,dict) else item for item in records]
        products=[inspect(path) for path in paths if path and Path(path).is_file()]
        products=[p for p in products if p.kind==expected]
        w._v6_native_by_kind[kind]=(str(folder),products)
        return products
    except (OSError,ValueError,KeyError):return []


def activate_result_kind(w,kind):
    if kind not in ('soil','displacement'):raise ValueError('Unsupported NISAR result kind')
    previous=getattr(w,'_v6_result_kind',None)
    if previous!=kind and previous:
        state=w._v6_results_by_kind.setdefault(previous,{})
        state['mode']=w.result_mode.currentIndex()
        if w.viewer.info and kind_for_info(w.viewer.info)==previous:
            state['path']=str(w.viewer.info.path)
            state['mask_mode']=w.viewer.info.mask_mode;state['threshold']=w.viewer.info.mask_threshold
    w._v6_result_kind=kind
    state=w._v6_results_by_kind.setdefault(kind,{})
    w.v6_result_caption.setText('NISAR · 토양수분 결과' if kind=='soil' else 'NISAR · LOS 변위 결과')
    products=native_products(w,kind)
    if [p.file for p in products]!=[p.file for p in w.native.products]:w.native.set_products(products)
    folder=folder_for(w,kind)
    path=Path(state['path']) if state.get('path') else None
    if not (path and path.is_file()):
        names=('soil_moisture.h5','latest_soil_moisture.tif') if kind=='soil' else ('timeseries.h5','velocity.h5')
        path=next((folder/name for name in names if folder and (folder/name).is_file()),None)
    current=w.viewer.info
    if current and kind_for_info(current)==kind and (previous==kind or path is None):path=Path(current.path)
    w.result_mode.setCurrentIndex(state.get('mode',1))
    if path and not (current and Path(current.path)==path):
        w.viewer.set_result_files([path],path.parent,selected=path)
        w.viewer.open_file(str(path),state.get('mask_mode',''),state.get('threshold',0.0))
    elif path is None:
        w.viewer.generation+=1;w.viewer.info=w.viewer.data=None;w.viewer.v2_map.payload=None
        w.viewer.v2_map.canvas.clear_data();w.v4_result_ui.invalidate_series()
        w._v6_loading_result=False
    update_result_visibility(w)
    return w.v6_result_page


def install_result_routing(w):
    w._v6_results_by_kind={};w._v6_native_by_kind={};w._v6_result_kind=None;w._v6_loading_result=False
    w.v6_results_empty=QLabel();w.v6_results_empty.setWordWrap(True);w.v6_results_empty.setAlignment(Qt.AlignCenter)
    w.v6_results_empty.setStyleSheet('padding:32px;');w.v6_results_empty.hide()
    w.v6_result_page.layout().addWidget(w.v6_results_empty,1)
    def result_context(workspace,path):
        from satellite_studio_v4.core import raster
        info=raster.inspect(str(path));kind=kind_for_info(info);wet=kind=='soil'
        folder=folder_for(workspace,'displacement')
        workspace.show_comparison=bool(not wet and folder and (folder/'uncorrected/velocity.h5').is_file())
        workspace.result_choice.setVisible(workspace.result_tabs.currentIndex()==1 and workspace.show_comparison)
        if wet!=getattr(workspace,'viewing_moisture',None):
            workspace.viewer.cmap.setCurrentText('YlGnBu' if wet else 'RdBu_r')
            workspace.viewer.v2_map.cmap.setCurrentText('YlGnBu' if wet else 'RdBu_r')
        workspace.viewing_moisture=wet;workspace._v6_opening_kind=kind
        return info
    w.result_context=MethodType(result_context,w)
    old_open=w.viewer.open_file
    def open_file(viewer,path,*args,**kwargs):
        # The retained NISAR open wrapper already inspects metadata for its
        # product context. Do not scan a large HDF5 structure a second time.
        w._v6_loading_result=True
        try:old_open(path,*args,**kwargs)
        except Exception:
            w._v6_loading_result=False;update_result_visibility(w);raise
        kind=w._v6_opening_kind
        state=w._v6_results_by_kind.setdefault(kind,{})
        state.update(path=str(path),mask_mode=args[0] if args else kwargs.get('view_mode',''),
            threshold=args[1] if len(args)>1 else kwargs.get('spatial_threshold',0.0))
        update_result_visibility(w)
    w.viewer.open_file=MethodType(open_file,w.viewer)
    old_opened=w.viewer.opened
    def opened(viewer,info,token):
        old_opened(info,token)
        if viewer.info is info:
            w._v6_loading_result=False;kind=kind_for_info(info);w._v6_opening_kind=kind
            if w.pages.currentWidget() is w.v6_result_page and w._v6_result_kind!=kind:
                w._v6_results_by_kind.setdefault(kind,{})['mode']=1
                w.v4_go('soil_results' if kind=='soil' else 'results')
            w.v4_result_ui.refresh_mode()
            update_result_visibility(w)
    w.viewer.opened=MethodType(opened,w.viewer)
    w.result_mode.currentIndexChanged.connect(lambda *_:update_result_visibility(w))
    w.v6_show_result_kind=lambda kind:activate_result_kind(w,kind)
