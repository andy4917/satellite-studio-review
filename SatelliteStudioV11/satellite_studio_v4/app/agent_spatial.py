"""Project-bound calls into the same spatial editors used by the Studio workspace."""
from pathlib import Path

import numpy as np
from PySide6.QtCore import QSignalBlocker

from .live_control import CommandError, _bounded_path, _keys, require_project_editor


SPATIAL_TASKS = {
    'configure_analysis_period': ('해석조건 설정','Configure analysis period','Set dates, temporal resolution and quantity for a design analysis or comparison. Optionally set selected interval, maximum interpolation gap, minimum OLS samples, comparison alignment, or SKATER SSE objective. Then explicitly run the analysis.'),
    'run_insar_comparison': ('실측·InSAR 비교 연산','Compute comparison','Apply current comparison controls to both series. Read spatial_status.comparison for units, selected conditions, count and RMSE.'),
    'inspect_palette_map': ('구역팔레트 지도 읽기','Inspect palette map','Read the visible project palette map as an image with its pixel-to-EPSG:3857 transform, source grid and imagery status. Navigate to palette first. Use the native row and column grid for paint_boundary_cells.'),
    'save_palette_format': ('이 형식 저장','Save palette format','Provide name to save a selectable named edit or use apply_current=true to commit edits directly to this project and spatial analysis. Omit it to archive a format. Poll spatial_status for the saved id.'),
    'load_palette_format': ('형식 불러오기','Load palette format','Load the chosen saved palette format into spatial analysis. Poll spatial_status.active_format_id.'),
    'select_result_pixel': ('결과 픽셀 시계열','Result pixel series','Read a native MintPy viewer pixel by row/column. Poll spatial_status.viewer for its selection and result.'),
    'select_slope_cells': ('기울기 지점 선택','Select slope cells','Set the two source cells or inclusive bounding rectangle for the native slope editor. Configure its visible parameters and execute.'),
    'open_design_panel': ('분석 화면 열기', 'Open Design Panel', 'Open a v11 design panel; then inspect ui_snapshot for its current settings.'),
    'run_design': ('공간분석 계산', 'Run Design', 'Run the visible analysis with the current settings and SKATER split objective. Poll spatial_status.design and saved_results.'),
    'apply_palette_regions': ('현재 경계 적용', 'Apply Palette Regions', 'Apply the currently painted closed palette regions to the v11 design workspace.'),
    'select_design_cell': ('분석 격자 선택', 'Select Design Cell', 'Pick the native grid cell for the current Moran reference or SKATER group.'),
    'open_design_run': ('분석 기록 열기', 'Open Design Run', 'Restore a saved v11 design run by its saved result ID. Poll spatial_status.'),

    'spatial_status': ('공간분석 상태', 'Spatial analysis status', 'Read the visible palette, native SKATER status, current settings, actual group counts, measured plates and saved spatial result IDs. Poll after loading, grouping and saving.'),
    'paint_boundary_cells': ('초록 경계 추가', 'Add green boundary cells', 'Paint additional green boundary cells on the currently loaded region palette. For map-based zoning, convert mapped coordinates to zero-based native [row, column] cells using the affine transform from spatial_status. Supply the same grid_fingerprint. Add a complete outline per call. Existing boundary cells are retained; native undo and closed-region detection apply.'),
    'load_spatial_input': ('공간분석 입력 열기', 'Load spatial input', 'Open the active InSAR time series in the region palette, a project-relative time series path, or a saved spatial record by saved_id. Read spatial_status after loading. Reuse existing edited regions.'),
    'run_skater': ('SKATER 그룹화 실행', 'Run native SKATER', 'Apply the current palette sectors and run the native last-year displacement SSE grouping worker. total_groups is a total over the grid; groups_per_sector means per existing sector. Use sector_counts for an explicit unequal allocation. Exact requested counts disable optional post-merge. Poll spatial_status for completion and actual counts.'),
    'link_settlement_workbook': ('실측값 데이터 엑셀 연결', 'Link settlement workbook', 'Import the given Studio settlement plate Excel workbook or CSV into the measured plate editor. Optional mapping_path supplies a coordinate mapping CSV. Show measured plates with coordinates on the native map and report missing locations.'),
    'save_spatial_result': ('공간분석 결과 저장', 'Save spatial result', 'Save current SKATER grouping and linked measured plates, or palette regions, through the native project workflow. Poll for the returned ID in spatial_status.saved_results.'),
}

STRING = {'type': 'string'}
COUNT = {'type': 'integer', 'minimum': 1, 'maximum': 100000}
YEAR = {'type': 'integer', 'minimum': 1900, 'maximum': 2200}


class SpatialCommands:
    schemas = {
        'select_result_pixel': ({'row':{'type':'integer'},'column':{'type':'integer'}}, ['row','column']),
        'select_slope_cells': ({'mode':{'enum':['pair','range']},'cells':{'type':'array','minItems':2,'maxItems':2,
                                'items':{'type':'array','minItems':2,'maxItems':2,'items':{'type':'integer'}}}}, ['mode','cells']),
        'inspect_palette_map': ({}, []),
        'configure_analysis_period': ({'panel':{'enum':['skater','moran','rank','cover','comparison','slope']},
            'start':STRING,'end':STRING,'unit':{'enum':['observed','weekly','monthly','quarterly','annual','total']},
            'quantity':{'enum':['change','cumulative','rate','ols','stored']},'selected':{'type':['string','integer']},
            'gap':{'type':'integer','minimum':0,'maximum':36525},'minimum':{'type':'integer','minimum':2,'maximum':9999},
            'alignment':{'enum':['actual','monthly','annual','satellite']},'objective':{'enum':['all','last']},'cut':{'enum':['change','cumulative']}},['panel']),
        'run_insar_comparison': ({}, []),
        'save_palette_format': ({'apply_current':{'type':'boolean'},'name':{'type':'string','maxLength':80}}, []),
        'load_palette_format': ({'saved_id':STRING}, ['saved_id']),
        'open_design_panel': ({'panel': {'enum': ['palette','skater','moran','rank','cover','plates','slope','comparison']}}, ['panel']),
        'run_design': ({'panel': {'enum': ['skater','moran','rank','cover','slope']}}, ['panel']),
        'apply_palette_regions': ({}, []),
        'select_design_cell': ({'row': {'type':'integer'}, 'column': {'type':'integer'},
                                'grid_fingerprint': STRING}, ['row','column','grid_fingerprint']),
        'open_design_run': ({'saved_id': STRING}, ['saved_id']),
        'spatial_status': ({}, []),
        'paint_boundary_cells': ({
            'grid_fingerprint': STRING,
            'cells': {'type': 'array', 'minItems': 1, 'maxItems': 100000,
                      'items': {'type': 'array', 'minItems': 2, 'maxItems': 2,
                                'items': {'type': 'integer', 'minimum': 0}}},
        }, ['grid_fingerprint', 'cells']),
        'load_spatial_input': ({'path': STRING, 'saved_id': STRING}, []),
        'run_skater': ({'total_groups': COUNT, 'groups_per_sector': COUNT,
                        'sector_counts': {'type':'object', 'additionalProperties': COUNT},
                        'start_year': YEAR, 'end_year': YEAR}, []),
        'link_settlement_workbook': ({'path': STRING, 'mapping_path': STRING}, ['path']),
        'save_spatial_result': ({'kind': {'type':'string','enum':['skater','regions']}}, ['kind']),
    }

    def __init__(self, bridge):
        self.bridge = bridge
        self.commands = {name: getattr(self, name) for name in self.schemas}

    def workspace(self, *, idle=False):
        require_project_editor(self.bridge.window)
        self.bridge.project()
        w = self.bridge.w
        if not getattr(w, 'v4_spatial_workflow', None):
            raise CommandError('Open a project with the native spatial workspace.')
        if idle:
            self.bridge.idle()
            flow = w.v4_spatial_workflow
            if flow.busy() or w.v3_plates.worker is not None or flow.catalog.pending_reads:
                raise CommandError('A spatial operation is still active. Poll spatial_status.')
        return w

    def inspect_palette_map(self,args,_id):
        _keys(args,())
        from PySide6.QtCore import QBuffer,QIODevice,QPointF,Qt
        import base64
        palette=self.workspace().v4_palette
        canvas=palette.canvas
        if not canvas.isVisible() or palette.model is None or not canvas.geo:
            raise CommandError('Open the region palette and load a georeferenced grid first.')
        view=canvas.viewport()
        img=view.grab().toImage().scaled(1280,960,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        inverse,valid=canvas.viewportTransform().inverted()
        if img.isNull() or not valid:raise CommandError('The map is not ready.')
        def world(x,y):
            pt=inverse.map(QPointF(x*view.width()/img.width(),y*view.height()/img.height()))
            return (pt.x(),-pt.y())
        x0,y0=world(0,0);x1,y1=world(1,0);x2,y2=world(0,1)
        buffer=QBuffer();buffer.open(QIODevice.WriteOnly)
        if not img.save(buffer,'JPEG',88):raise CommandError('Map image capture failed.')
        grid=palette.grid
        return dict(image_jpeg=base64.b64encode(bytes(buffer.data())).decode('ascii'),
                    width=img.width(),height=img.height(),
                    pixel_to_epsg3857=[x1-x0,x2-x0,x0,y1-y0,y2-y0,y0],
                    grid_transform=list(grid.transform),grid_crs=str(grid.crs),shape=list(grid.shape),
                    grid_fingerprint=palette.model.fingerprint,
                    provider=canvas.provider,basemap_visible=bool(canvas.basemap),
                    tiles_ready=bool(canvas.wanted) and canvas.wanted.issubset(canvas.tiles),
                    attribution=canvas.attribution())

    def spatial_status(self, args, _id):
        _keys(args, ())
        w = self.workspace()
        flow, panel, palette = w.v4_spatial_workflow, w.v3_plates, w.v4_palette
        data = w.v4_plate_compare.settlement_state.get('data', {})
        plates = data.get('plates', [])
        grouping = panel.grouping or {}
        grid = panel.grid
        studio = getattr(w,'v10_studio',None)
        return dict(
            loading=flow.loading or bool(flow.catalog.pending_reads), saving=flow.writer is not None or bool(flow.queue),
            ready_for_command=not (w.job.active or getattr(w, "preparing", False) or getattr(w, "analyzing", False) or w.checking or flow.busy()
                                   or flow.catalog.pending_reads or panel.worker is not None or (studio and any(studio._busy.values()))
                                   or (studio and studio._embedded.get('slope') and studio._embedded['slope'].busy())),
            active_format_id=getattr(w,"active_format_id",None), workflow_message=flow.status.text(),
            catalog_message=flow.catalog.status.text() if not flow.catalog.status.isHidden() else '',
            viewer=dict(selected=getattr(w.viewer,'selected',None), message=w.viewer.status.text()),
            design=(dict(panel=studio.fn,grid_fingerprint=studio.design_grid_fingerprint(), busy=[k for k,v in studio._busy.items() if v],
                         state=studio._state(), message=studio.status.text()) if studio else None),
            comparison=self.comparison_summary(w, studio),
            palette_source=palette.grid.source if palette.grid else None,
            palette_grid=(dict(grid_fingerprint=palette.model.fingerprint, shape=list(palette.grid.shape),
                               transform=list(palette.grid.transform), crs=str(palette.grid.crs))
                          if palette.model else None),
            palette_regions=dict(palette.model.names) if palette.model else {},
            scope='palette_regions' if palette.model and palette.model.names else 'source_sectors',
            skater_source=grid.source if grid else None, skater_input_sectors=list(panel._override_spins),
            grouping_active=panel.worker is not None, grouping_state=panel._status_key,
            grouping_message=panel.report.toPlainText(), groups=len(grouping.get('groups', [])),
            groups_before_merge=len(grouping.get('before_groups', [])), groups_per_sector=panel.k.value(),
            sector_overrides=panel._overrides(), merge_enabled=panel.merge.isChecked(),
            start_year=panel.start_year.value(), end_year=panel.end_year.value(),
            observations=list(grid.dates) if grid else [],
            plate_file=str(w.v4_plate_compare.csv_path or ''), measured_plates=len(plates),
            located_plates=sum(bool(w.v4_plate_compare._valid_location(p)) for p in plates),
            saved_results=[dict(id=r['id'], kind=r['kind'], title=r.get('title','')) for r in flow.store.records()],
        )

    @staticmethod
    def comparison_summary(w, studio):
        page = getattr(studio,'comparison_page',None) or getattr(w,'plate_comparison',None)
        if page is None or not page.isVisible():
            return None
        from .plate_insar_comparison import errors
        pairs = [v for item in page.results.values() for v in item['years'].values()]

        cfg=page.computed or {}
        rmse=float(errors(pairs)[0]) if pairs else None
        annual=cfg.get('quantity')=='rate' and cfg.get('unit')=='annual'
        return dict(message=page.info.text(),plate=page.plate.currentData(),plates=len(page.results),
                    settings=cfg,pending=not page.export.isEnabled(),pairs=len(pairs),rmse=rmse,
                    unit='cm/100 days' if cfg.get('quantity') in ('ols','rate') else 'mm',
                    annual_pairs=len(pairs) if annual else None,annual_rmse_cm_per_100_days=rmse if annual else None)

    def select_result_pixel(self, args, _id):
        _keys(args, ('row','column'), ('row','column'))
        w = self.workspace(idle=True)
        viewer = w.viewer
        row, col = args['row'], args['column']
        if viewer.data is None or type(row) is not int or type(col) is not int or not (0 <= row < viewer.data.shape[0] and 0 <= col < viewer.data.shape[1]):
            raise CommandError('Select a valid pixel in the loaded result.')
        w.v4_go('results')
        viewer.select_native_pixel(row, col)
        return dict(requested=[row,col])

    def select_slope_cells(self, args, _id):
        _keys(args, ('mode','cells'), ('mode','cells'))
        w = self.design_workspace()
        slope = w.v10_studio._embedded.get('slope')
        if slope is None or slope.data is None or slope.busy():
            raise CommandError('Load the slope input before selecting cells.')
        mode, cells = args['mode'], args['cells']
        if mode not in ('pair','range') or not isinstance(cells,list) or len(cells)!=2:
            raise CommandError('Supply two native cells and pair or range mode.')
        rows, cols = slope.data.shape
        for cell in cells:
            if (not isinstance(cell,list) or len(cell)!=2 or any(type(v) is not int for v in cell)
                    or not (0<=cell[0]<rows and 0<=cell[1]<cols)):
                raise CommandError('Slope selection is outside the source grid.')
        if cells[0]==cells[1]:
            raise CommandError('Select two distinct cells.')
        w.v4_go('slope')
        slope.show_setup()
        slope.set_selection_mode(mode)
        slope.clear_selection()
        if mode=='range':
            slope.select_bounds(*cells)
        else:
            for row,col in cells:
                slope.pick_cell(row,col)
        return dict(mode=mode,cells=cells)

    def design_workspace(self):
        w = self.workspace(idle=True)
        if not hasattr(w, 'v10_studio'):
            raise CommandError('The v11 design workspace requires an InSAR or NISAR project.')
        if any(w.v10_studio._busy.values()):
            raise CommandError('A design calculation is active. Poll spatial_status.')
        return w

    def configure_analysis_period(self,args,_id):
        from ..analysis.calendar_series import day,windows
        _keys(args,('panel','start','end','unit','quantity','gap','minimum','selected','alignment','objective','cut'),('panel',))
        panel=args['panel'];w=self.workspace(idle=True);studio=getattr(w,'v10_studio',None)
        if panel=='comparison':
            w.v4_go('comparison')
            page=studio.comparison_page if studio else w.plate_comparison
            page.prepare_inputs();control=page.periods
        elif studio and panel=='slope':
            w.v4_go('slope')
            control=studio._embedded['slope'].periods
        elif studio and panel in studio.periods:
            w.v4_go('spatial');studio.show_function(panel);control=studio.periods[panel]
        else:raise CommandError('Choose a supported analysis panel in this project.')
        if not control.dates:raise CommandError('Load a saved format first.')
        cfg=control.config()
        cfg.update({k:v for k,v in args.items() if k in cfg})
        try:
            low,high=min(map(day,control.dates)),max(map(day,control.dates))
            if not low<=day(cfg['start'])<day(cfg['end'])<=high:raise ValueError()
            if control.quantity.findData(cfg['quantity'])<0 or control.unit.findData(cfg['unit'])<0:raise ValueError()
            if cfg['quantity']=='stored' and cfg['unit']!='observed':raise ValueError()
            if type(cfg['gap'])!=int or not 0<=cfg['gap']<=36525 or type(cfg['minimum'])!=int or not 2<=cfg['minimum']<=9999:raise ValueError()
            if 'cut' in args and (panel!='skater' or args['cut'] not in ('change','cumulative')):raise ValueError()
            if panel in ('skater','rank') and any(k in args for k in ('start','end','unit')):
                cfg['scope']=None
            options=[label for label,a,b in windows(control.dates,cfg)]
            if 'selected' in args and args['selected'] not in options:raise ValueError()
            if 'alignment' in args and (panel!='comparison' or page.alignment.findData(args['alignment'])<0):raise ValueError()
            if 'objective' in args and (panel!='skater' or studio.sk_objective.findData(args['objective'])<0):raise ValueError()
        except (TypeError,ValueError):raise CommandError('Invalid date range, unit, quantity, interval, or panel-specific condition.')
        control.restore(cfg)
        if 'alignment' in args:page.alignment.setCurrentIndex(page.alignment.findData(args['alignment']))
        if 'objective' in args:studio.sk_objective.setCurrentIndex(studio.sk_objective.findData(args['objective']))
        return dict(panel=panel,conditions=control.config(),intervals=options,next='Run the calculation to apply these settings.')

    def run_insar_comparison(self,args,_id):
        _keys(args,())
        w=self.workspace(idle=True)
        w.v4_go('comparison')
        studio=getattr(w,'v10_studio',None)
        page=studio.comparison_page if studio is not None else w.plate_comparison
        page.calculate.click()
        if not page.results:raise CommandError(page.info.text())
        return self.comparison_summary(w,studio)

    def save_palette_format(self,args,_id):
        _keys(args,('apply_current','name'))
        w=self.workspace(idle=True)
        return dict(saved_id=w.v4_spatial_workflow.save_format(current=bool(args.get('name')) or args.get('apply_current',False),name=args.get('name','')))

    def load_palette_format(self,args,_id):
        _keys(args,('saved_id',),('saved_id',))
        w=self.workspace(idle=True)
        rid=args['saved_id']
        if not ((rid=='palette_current' and w.v4_spatial_workflow.store._path(rid).is_file()) or any(r['id']==rid and r['kind']=='regions' for r in w.v4_spatial_workflow.store.records())):
            raise CommandError('Select a saved palette format.')
        w.v4_go('spatial')
        if not w.v4_spatial_workflow.load_format(rid):raise CommandError('A spatial calculation is active.')
        return dict(loading=rid)

    def open_design_panel(self, args, _id):
        _keys(args, ('panel',), ('panel',))
        w = self.design_workspace()
        panel = args['panel']
        studio = w.v10_studio
        if panel != 'palette' and panel not in studio.settings_pages:
            raise CommandError('Unknown spatial design panel.')
        w.v4_go('spatial')
        if panel == 'palette':
            studio.show_palette()
        else:
            studio.show_function(panel)
        return dict(opened=panel)

    def run_design(self, args, request_id):
        methods = {'skater':'run_skater', 'moran':'run_moran', 'rank':'run_rank', 'cover':'run_cover'}
        if args.get('panel')=='slope':
            self.open_design_panel(args,request_id)
            slope=self.bridge.w.v10_studio._embedded['slope']
            slope.run.click()
            if not slope.loading:raise CommandError(slope.status.text() or 'Load slope data and select cells first.')
            return dict(started='slope')
        if args.get('panel') not in methods:
            raise CommandError('Choose a supported design calculation.')
        self.open_design_panel(args, request_id)
        studio = self.bridge.w.v10_studio
        buttons={'skater':studio.sk_run,'moran':studio.mo_run,'rank':studio.rk_run,'cover':studio.cv_run}
        buttons[args['panel']].click()
        if not studio._busy.get(args['panel']):
            raise CommandError(studio.status.text() or 'Calculation did not start.')
        return dict(started=args['panel'], next='Poll spatial_status.design and saved_results.')

    def apply_palette_regions(self, args, _id):
        _keys(args, ())
        w = self.design_workspace()
        if w.v4_palette.model is None or not w.v4_palette.model.names:
            raise CommandError('The palette needs closed regions.')
        w.v4_palette.apply_regions()
        return dict(regions=len(w.v4_palette.model.names))

    def select_design_cell(self, args, _id):
        _keys(args, ('row','column','grid_fingerprint'), ('row','column','grid_fingerprint'))
        studio = self.design_workspace().v10_studio
        grid = studio.grid
        if grid is None or studio.design_grid_fingerprint() != args['grid_fingerprint']:
            raise CommandError('Choose a cell on the current design grid.')
        r,c = args['row'],args['column']
        if type(r) is not int or type(c) is not int or not (0<=r<grid.shape[0] and 0<=c<grid.shape[1]):
            raise CommandError('Cell outside current grid.')
        if studio.fn == 'skater':
            if not studio.skater or studio._labels_for(studio.skater)[0][r,c] <= 0:
                raise CommandError('Select a cell in a computed group.')
        elif studio.fn != 'moran':
            raise CommandError('Open the Moran or SKATER panel first.')
        studio._cell_clicked(r,c)
        return dict(row=r,column=c, panel=studio.fn)

    def open_design_run(self, args, _id):
        from .spatial_studio import RUN_KINDS
        from PySide6.QtCore import Qt
        _keys(args, ('saved_id',), ('saved_id',))
        w = self.design_workspace()
        studio = w.v10_studio
        rid = args['saved_id']
        header = next((r for r in w.v4_spatial_workflow.store.records() if r['id']==rid), {})
        panel = next((k for k,v in RUN_KINDS.items() if v==header.get('kind')), None)
        if panel is None:
            raise CommandError('Choose a saved v11 design run from spatial_status.')
        w.v4_go('spatial')
        studio.show_function(panel)
        for index in range(studio.history.count()):
            item = studio.history.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == rid:
                studio._open_record(item)
                return dict(loading=rid)
        raise CommandError('Saved run is unavailable in the current panel.')

    def paint_boundary_cells(self, args, _id):
        _keys(args, ('grid_fingerprint', 'cells'), ('grid_fingerprint', 'cells'))
        workspace = self.workspace(idle=True)
        palette = workspace.v4_palette
        model = palette.model
        if model is None or args['grid_fingerprint'] != model.fingerprint:
            raise CommandError('Read spatial_status and use the current palette grid fingerprint.')
        cells = args['cells']
        if not isinstance(cells, list) or not 1 <= len(cells) <= 100000:
            raise CommandError('Provide a nonempty list of up to 100000 boundary cells.')
        rows, cols = model.boundary.shape
        for cell in cells:
            if (not isinstance(cell, list) or len(cell) != 2
                    or any(type(value) is not int for value in cell)
                    or not (0 <= cell[0] < rows and 0 <= cell[1] < cols)):
                raise CommandError('Every cell must be a zero-based [row, column] inside the palette grid.')
        before = int(np.count_nonzero(model.boundary))
        workspace.v4_go('palette')
        palette._paint(cells, False, 1)
        after = int(np.count_nonzero(model.boundary))
        return dict(added_cells=after-before, boundary_cells=after,
                    closed_regions=len(model.names), regions=dict(model.names))

    def load_spatial_input(self, args, _id):
        _keys(args, ('path','saved_id'))
        w = self.workspace(idle=True)
        project, flow = self.bridge.project(), w.v4_spatial_workflow
        if 'saved_id' in args:
            if 'path' in args:
                raise CommandError('Choose either a time series path or a saved spatial result.')
            catalog = flow.catalog
            index = catalog.choice.findData(args['saved_id'])
            record = next((row for row in flow.store.records() if row['id'] == args['saved_id']), None)
            if index < 0 or not record or record['kind'] not in ('regions', 'skater', 'plates'):
                raise CommandError('Choose an existing saved result ID from spatial_status.')
            self._protect_edits(w.v4_palette)
            with QSignalBlocker(catalog.choice):
                catalog.choice.setCurrentIndex(index)
            catalog.resume()
            return dict(accepted=True, saved_id=args['saved_id'])
        palette = w.v4_palette
        if 'path' not in args and palette.grid is not None:
            w.v4_go('palette')
            return dict(loaded=True, source=palette.grid.source)
        if 'path' in args:
            path = _bounded_path(args['path'], project.root)
            if not path.is_file() or path.suffix.lower() not in ('.h5','.he5','.hdf5','.npz'):
                raise CommandError('Select a project InSAR time series file.')
            if palette.grid is not None and palette.grid.source.get('path') and Path(palette.grid.source['path']).resolve() == path:
                w.v4_go('palette')
                return dict(loaded=True, source=palette.grid.source)
            self._protect_edits(palette)
            flow.load_file(path)
        else:
            info = w.viewer.info
            if (w.v3_results.key in ('up', 'east') and w.v3_multi.result is not None
                    or info and any(len(shape) == 3 for shape in info.shapes.values())):
                flow.load_current()
            else:
                path = self._project_series(project, info)
                flow.load_file(path)
        if not flow.loading and palette.grid is None:
            raise CommandError(flow.status.text() + ' Select the appropriate time series using list_project_results and load_spatial_input(path).')
        return dict(loading=flow.loading, source=palette.grid.source if palette.grid else None, message=flow.status.text())

    @staticmethod
    def _protect_edits(palette):
        from .replace_guard import palette_edit_token
        if palette_edit_token(palette) is not None:
            raise CommandError('The palette contains edits. Reuse them by omitting path and saved_id, or complete the replacement in the Studio editor.')

    @staticmethod
    def _project_series(project, info):
        from ..core.result_files import final_timeseries
        registered = set()
        for record in project.data.get('results', []):
            location = record.get('location', {})
            if location.get('scope') == 'project':
                path = project.resolve(location)
                if path.is_file() and (path.name == 'velocity.h5' or path == final_timeseries(path.parent)):
                    registered.add(path.resolve())
        if info:
            directories = {Path(info.path).resolve().parent}
        else:
            directories = {path.parent for path in registered}
        candidates = []
        for folder in sorted(directories):
            if not folder.is_relative_to(project.root.resolve()):
                continue
            path = final_timeseries(folder)
            if path is not None and path.resolve().is_relative_to(project.root.resolve()):
                candidates.append(path)
        if len(candidates) != 1:
            found = ', '.join(str(p.relative_to(project.root)) for p in candidates[:20])
            raise CommandError('Select a cumulative time series with load_spatial_input(path). ' + (found or 'No unique project time series is available.'))
        return candidates[0]

    @staticmethod
    def _integer(value, low, high, label):
        if type(value) is not int or not low <= value <= high:
            raise CommandError(f'{label} must be an integer from {low} to {high}.')
        return value

    def run_skater(self, args, _id):
        _keys(args, self.schemas['run_skater'][0])
        w = self.workspace(idle=True)
        panel, palette, flow = w.v3_plates, w.v4_palette, w.v4_spatial_workflow
        grid = palette.grid if palette.grid is not None else panel.grid
        if grid is None:
            raise CommandError('Load a cumulative InSAR time series with load_spatial_input first.')
        model = palette.model
        use_regions = bool(model and model.names)
        if model and np.any(model.boundary) and not use_regions:
            raise CommandError('The current palette boundary contains no closed regions. Finish or correct the palette before grouping.')
        sectors = model.sectors if use_regions else grid.sector_ids
        ids = sorted(int(x) for x in np.unique(sectors) if x > 0)
        if not ids:
            raise CommandError('The selected spatial source has no eligible sectors.')
        requested = [name for name in ('total_groups','groups_per_sector','sector_counts') if name in args]
        if len(requested) > 1:
            raise CommandError('Specify a total, a per-sector count, or separate sector counts.')
        k = None
        overrides = {}
        if requested:
            mode = requested[0]
            if mode == 'sector_counts':
                counts = args[mode]
                if not isinstance(counts, dict) or set(counts) != {str(i) for i in ids}:
                    raise CommandError(f'Supply a count for each input sector: {ids}.')
                overrides = {i: self._integer(counts[str(i)],1,100000,'Sector count') for i in ids}
            else:
                k = self._integer(args[mode],1,100000,'Group count')
                if mode == 'total_groups':
                    if k % len(ids):
                        raise CommandError(f'The total cannot be divided equally between the {len(ids)} existing sectors. Specify sector_counts.')
                    k //= len(ids)
        start = self._integer(args.get('start_year', panel.start_year.value()),1900,2200,'First year')
        end = self._integer(args.get('end_year', panel.end_year.value()),1900,2200,'Last year')
        if end < start:
            raise CommandError('Choose a last year at or after the first year.')

        same_source = panel.grid is grid
        if use_regions and panel.grid is not None:
            # A palette may be edited on top of an already grouped grid.
            # Keep the previous editor state only when it represents these same cells.
            same_native_grid = same_source or (
                grid.source.get('path') and panel.grid.source == grid.source
                and panel.grid.shape == grid.shape and panel.grid.dates == grid.dates
                and panel.grid.transform == grid.transform and panel.grid.crs == grid.crs)
            same_source = (same_native_grid and np.array_equal(panel.grid.sector_ids, sectors)
                           and panel.names == model.names and np.array_equal(panel.boundary, model.boundary))
        if not same_source:
            if use_regions:
                flow.apply_regions(model.apply_payload())
            else:
                panel.set_grid_object(grid)
        panel.start_year.setValue(start)
        panel.end_year.setValue(end)
        if requested:
            panel.reuse.setChecked(False)
            panel.merge.setChecked(False)
            if k is not None:
                panel.k.setValue(k)
            for sector, spin in panel._override_spins.items():
                spin.setValue(overrides.get(sector,0))
        panel.map.show_measured_plates(palette.settlement_state)
        w.v4_go('plates')
        panel.run_grouping()
        if panel.worker is None:
            raise CommandError(panel.report.toPlainText())
        return dict(accepted=True, objective='last-calendar-year LOS change SSE', scope='palette_regions' if use_regions else 'source_sectors',
                    input_sectors=ids, groups_per_sector=panel.k.value(),
                    overrides=panel._overrides(), merge=panel.merge.isChecked(),
                    next='Poll spatial_status.grouping_active and read grouping_state, grouping_message and groups.')

    def link_settlement_workbook(self, args, _id):
        _keys(args, self.schemas['link_settlement_workbook'][0], ('path',))
        w = self.workspace(idle=True)
        def resolve_file(value, extensions):
            if not isinstance(value,str) or not value.strip():
                raise CommandError('Choose an existing settlement data file.')
            path = Path(value).expanduser()
            path = (path if path.is_absolute() else _bounded_path(path,self.bridge.project().root)).resolve()
            if not path.is_file() or path.suffix.lower() not in extensions:
                raise CommandError(f'Expected an existing {", ".join(extensions)} file.')
            return path
        path = resolve_file(args['path'], ('.xls','.xlsx','.csv'))
        mapping = resolve_file(args['mapping_path'], ('.csv',)) if 'mapping_path' in args else None
        panel = w.v4_plate_compare
        w.v4_go('plate_compare')
        if not panel.load_file(path):
            raise CommandError(panel.status.text())
        mapping_error = ''
        if mapping is not None and not panel.load_mapping(mapping):
            mapping_error = panel.status.text()
        plates = panel.settlement_state['data']['plates']
        located = sum(bool(panel._valid_location(p)) for p in plates)
        # Copy the entire newly selected workbook, including measurements that
        # have no position yet. The maps omit those records automatically.
        w.v4_spatial_workflow.apply_settlement(panel.export_settlement_state())
        w.v3_plates.map.show_measured_plates(w.v4_palette.settlement_state)
        if mapping_error:
            raise CommandError('Measurements imported with workbook coordinates; coordinate mapping failed. ' + mapping_error)
        return dict(path=str(path), measured_plates=len(plates), located_plates=located,
                    unmapped_plates=len(plates)-located, palette_overlay_applied=bool(located))

    def save_spatial_result(self, args, _id):
        _keys(args, ('kind',), ('kind',))
        w = self.workspace(idle=True)
        flow = w.v4_spatial_workflow
        if args['kind'] == 'skater':
            record_id = flow.save_skater()
        elif args['kind'] == 'regions':
            record_id = flow.save_regions()
        else:
            raise CommandError('Supported spatial result kinds are skater and regions.')
        if not record_id:
            raise CommandError('No completed spatial result was available to save. ' + flow.status.text())
        return dict(accepted=True, result_id=record_id, next='Wait for this ID in spatial_status.saved_results.')
