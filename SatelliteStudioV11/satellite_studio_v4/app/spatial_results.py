"""Dedicated spatial result page; never owns or changes the MintPy viewer."""
from __future__ import annotations
from satellite_studio_v4.app.agent_files import save_data_file
from collections import OrderedDict
from types import SimpleNamespace
from datetime import datetime
import csv
import numpy as np
from PySide6.QtCore import Qt, Signal, QItemSelectionModel
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QPushButton, QCheckBox, QStackedWidget, QLineEdit, QFileDialog, QSizePolicy,
    QSplitter, QListWidget, QListWidgetItem, QAbstractItemView, QMessageBox)
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from .spatial_controls import replace_choices


def _result_title(header,lang):
    """Translate generated titles only; preserve user-provided names verbatim."""
    title=header.get('title','')
    generated={('regions','Regions'):('구역 설정','Regions'),
        ('skater','SKATER'):('SKATER 그룹','SKATER groups'),
        ('comparison','Plate comparison'):('실측값 데이터 시계열 비교','Plate time-series comparison')}
    pair=generated.get((header.get('kind'),title))
    if pair:return pair[0 if lang=='ko' else 1]
    if header.get('kind')=='moran':
        from satellite_studio_v4.platform.spatial.catalog import BY_ID
        from satellite_studio_v4.platform.presentation import spatial_method_title
        from .localization import translate
        for method,spec in BY_ID.items():
            if title==method+' · '+spec['name']:
                return translate(spatial_method_title(spec),lang)
    return title


def _result_time(header):
    raw=header.get('updated',header.get('created',''))
    try:
        value=datetime.fromisoformat(raw)
        if value.tzinfo is None:return value.strftime('%Y-%m-%d %H:%M:%S')
        value=value.astimezone();offset=value.strftime('%z')
        return value.strftime('%Y-%m-%d %H:%M:%S')+' UTC'+offset[:3]+':'+offset[3:]
    except (TypeError,ValueError):return str(raw)


class SpatialResultView(QWidget):
    analysis_save_requested=Signal(object)
    def __init__(self, parent=None):
        super().__init__(parent)
        self.lang='ko'; self.payload=None; self.header=None; self.grid=None
        self._geometry=None
        self._group_means=OrderedDict()
        self._series_hover=None; self._comparison_hover=None; self._selected_cell=None
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(4)
        bar=QHBoxLayout();self.layer=QComboBox();self.layer.setMinimumWidth(160)
        self.layer.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.layer.setMinimumContentsLength(16)
        self.layer.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);bar.addWidget(self.layer,1)
        self.osm=QCheckBox();self.osm.setChecked(True);bar.addWidget(self.osm)
        self.lines=QCheckBox();self.lines.setChecked(True);bar.addWidget(self.lines)
        self.boundaries=QCheckBox();self.boundaries.setChecked(True);bar.addWidget(self.boundaries)
        self.labels=QCheckBox();self.labels.setChecked(True);bar.addWidget(self.labels)
        self.fit=QPushButton();bar.addWidget(self.fit);self.png=QPushButton('PNG');bar.addWidget(self.png)
        self.csv=QPushButton('CSV');bar.addWidget(self.csv);layout.addLayout(bar)
        measured_bar=QHBoxLayout()
        self.insar_visible=QCheckBox();self.insar_visible.setChecked(True);measured_bar.addWidget(self.insar_visible)
        self.measured_visible=QCheckBox();self.measured_visible.setChecked(True);measured_bar.addWidget(self.measured_visible)
        self.radii_visible=QCheckBox();self.radii_visible.setChecked(True);measured_bar.addWidget(self.radii_visible)
        self.plate_choice=QComboBox();self.plate_choice.setMinimumWidth(190);measured_bar.addWidget(self.plate_choice,1)
        self.save_view=QPushButton();measured_bar.addWidget(self.save_view)
        layout.addLayout(measured_bar)
        self.stack=QStackedWidget();layout.addWidget(self.stack,1)
        from .spatial_canvas import SpatialCanvas
        self.canvas=SpatialCanvas();self.stack.addWidget(self.canvas)
        from .map_controls import ProviderControls
        self.provider_controls=ProviderControls(self.canvas);layout.insertWidget(1,self.provider_controls)
        page=QWidget();pl=QVBoxLayout(page);pl.setContentsMargins(0,0,0,0)
        self.figure=Figure(layout='constrained');self.plot=FigureCanvasQTAgg(self.figure)
        self.plot_toolbar=NavigationToolbar2QT(self.plot,self)
        pl.addWidget(self.plot_toolbar);pl.addWidget(self.plot,1);self.stack.addWidget(page)
        from satellite_studio_v4.platform.plot_navigation import install as install_plot_navigation
        self.plot_navigation=install_plot_navigation(self.plot,self.plot_toolbar)
        self.context=QLabel();self.context.setWordWrap(True);layout.addWidget(self.context)
        self.moran_legend=QLabel();self.moran_legend.setWordWrap(True);layout.addWidget(self.moran_legend);self.moran_legend.hide()
        self.attribution=QLabel();self.attribution.setOpenExternalLinks(True);layout.addWidget(self.attribution)
        self.detail=QLabel();self.detail.setWordWrap(True);layout.addWidget(self.detail)
        self.series_figure=Figure(figsize=(7,2),layout='constrained');self.series=FigureCanvasQTAgg(self.series_figure)
        self.series_navigation=install_plot_navigation(self.series)
        self.series.setMaximumHeight(210);layout.addWidget(self.series);self.series.hide()
        self.close_series=QPushButton();layout.addWidget(self.close_series);self.close_series.hide()
        self.close_series.clicked.connect(lambda:(self.series.hide(),self.close_series.hide()))
        self.layer.currentIndexChanged.connect(self.render)
        self.osm.toggled.connect(self.canvas.set_basemap);self.lines.toggled.connect(self.canvas.set_grid)
        self.boundaries.toggled.connect(self.render);self.labels.toggled.connect(self.render)
        self.insar_visible.toggled.connect(self.canvas.set_insar_visible)
        self.measured_visible.toggled.connect(self.render);self.radii_visible.toggled.connect(self.render)
        self.plate_choice.currentIndexChanged.connect(self._plate_selected)
        self.save_view.clicked.connect(lambda:self.analysis_save_requested.emit(self.export_view_snapshot()))
        self.fit.clicked.connect(self.canvas.fit);self.canvas.cell_clicked.connect(self.point)
        self.canvas.point.connect(self._moran_point)
        self.canvas.attribution_changed.connect(self.attribution.setText)
        self.png.clicked.connect(self.save_png);self.csv.clicked.connect(self.save_csv)
        self.set_language('ko')

    def tr_text(self, ko, en):return ko if self.lang=='ko' else en

    def set_language(self, code):
        self.lang=code
        for widget,ko,en in ((self.osm,'배경지도','Basemap'),(self.lines,'격자','Grid'),(self.boundaries,'초록 경계','Green boundaries'),
            (self.insar_visible,'InSAR 데이터','InSAR data'),(self.measured_visible,'실측값 데이터','Measured plates'),
            (self.radii_visible,'실측값 데이터 반경','Plate radii'),
            (self.save_view,'표시 상태 저장','Save view state'),
            (self.labels,'번호·이름','IDs / names'),(self.fit,'전체 보기','Fit'),(self.close_series,'시계열 닫기','Close time series')):
            widget.setText(self.tr_text(ko,en))
        if self.payload is not None:self.populate_layers()

    def show_record(self, header, payload):
        if header.get('kind') == 'comparison' and payload.get('comparison') and not payload['comparison'].get('raw_components'):
            # Recompute older angular-converted caches from the archived raw inputs.
            from .plate_compare import compare_common_series
            insar = payload.get('insar') or {}
            settings = payload.get('settings', {})
            records = [r for r in payload.get('records', []) if r.get('gauge_id') == settings.get('gauge_id')]
            if records and insar:
                try:
                    result = compare_common_series(insar['dates'], insar['values'], records,
                        unit=insar.get('unit', 'm'), component=insar.get('component', 'LOS'),
                        insar_positive=settings.get('insar_positive', 'up'), plate_positive=settings.get('plate_positive', 'down'),
                        include_interpolated=not settings.get('actual_only', True), reference_date=settings.get('reference_date'))
                    payload = dict(payload, comparison=result, settings=dict(settings, convert_los=False, incidence_deg=None))
                except (ValueError, KeyError, TypeError):
                    payload = dict(payload, comparison=None)
        old_method=(self.payload or {}).get('result',{}).get('report',{}).get('method_id')
        new_method=payload.get('result',{}).get('report',{}).get('method_id')
        if old_method!=new_method or (self.header or {}).get('kind')!=header.get('kind'):
            self.layer.blockSignals(True);self.layer.setCurrentIndex(-1);self.layer.blockSignals(False)
        self.header=header;self.payload=payload;self.grid=payload.get('grid')
        self._group_means.clear()
        self._geometry=None
        self._selected_cell=None
        state=payload.get('settlement_state') or payload.get('palette_state',{}).get('settlement_state',{})
        display=payload.get('palette_state',{}).get('display',{})
        self.canvas.restore_provider(display.get('provider'))
        visible=state.get('visible',{})
        for widget,value in ((self.osm,display.get('osm',True)),(self.lines,display.get('grid',True)),
            (self.insar_visible,display.get('insar',True)),(self.measured_visible,visible.get('plates',True)),
            (self.radii_visible,visible.get('radii',True)),(self.boundaries,display.get('boundaries',True)),
            (self.labels,display.get('names',True))):
            widget.blockSignals(True);widget.setChecked(bool(value));widget.blockSignals(False)
        self.canvas.set_basemap(self.osm.isChecked());self.canvas.set_grid(self.lines.isChecked())
        self.canvas.set_insar_visible(self.insar_visible.isChecked())
        self.plate_choice.blockSignals(True);self.plate_choice.clear();self.plate_choice.blockSignals(False)
        self.series.hide();self.close_series.hide();self.detail.clear()
        self.populate_layers()
        saved=payload.get('view_state',{})
        layer_index=self.layer.findData(saved.get('layer'))
        if layer_index>=0:self.layer.setCurrentIndex(layer_index)
        if self.grid is not None and saved.get('cell') is not None:
            row,col=saved['cell'];self.point(int(row),int(col))
            index=self.plate_choice.findData(saved.get('plate_id'))
            if index>=0:self.plate_choice.setCurrentIndex(index)

    def populate_layers(self):
        previous=self.layer.currentData();entries=[]
        kind=self.header['kind'];p=self.payload
        if kind=='moran':
            maps=p.get('map_names',{})
            entries.append((self.tr_text('통계 요약','Statistical summary'),'__summary__'))
            entries.append((self.tr_text('분석 그래프','Analysis graph'),'__graph__'))
            arrays=p['result'].get('arrays',{})
            if isinstance(arrays.get('simulation'),np.ndarray):
                if arrays['simulation'].size:entries.append((self.tr_text('순열 검정 분포','Permutation distribution'),'__simulation__'))
            entries.append((self.tr_text('분석 입력 지도','Analysis input map'),'__input__'))
            for key,array in p['result'].get('arrays',{}).items():
                if isinstance(array,np.ndarray) and array.ndim==2 and array.shape==p['layer']['values'].shape:
                    entries.append((maps.get(key,key),key))
        elif kind=='comparison':
            if not p.get('comparison'):
                state=p.get('settlement_state',{})
                entries=[(f"{plate['id']} · {plate.get('name','')}",plate['id']) for plate in state.get('data',{}).get('plates',[])]
                if not entries:entries=[(self.tr_text('실측값 데이터','Plate data'),'__raw__')]
            else:entries=[(self.tr_text('실측값 데이터 · InSAR 시계열','Plate / InSAR time series'),'__comparison__'),
                (self.tr_text('차이 시계열','Residual time series'),'__residual__'),
                (self.tr_text('비교 통계 요약','Comparison summary'),'__summary__')]
        else:
            choices=[('regions','구역 설정','Regions')]
            if p.get('grouping') is not None:
                choices += [('groups','최종 SKATER 그룹','Final SKATER groups')]
                if p['grouping'].get('before_labels') is not None or p['grouping'].get('initial') is not None:choices += [('initial','병합 전 그룹','Before merge')]
            if p.get('grouping') is not None and (kind=='plates' or p.get('plan') is not None or p.get('stations')):
                choices += [('coverage','실측값 데이터 · 커버 범위','Plates / coverage')]
            for key,ko,en in choices:entries.append((self.tr_text(ko,en),key))
        keys=[key for _,key in entries]
        if previous not in keys:
            previous=('map_cluster' if 'map_cluster' in keys else '__input__') if kind=='moran' else '__comparison__' if kind=='comparison' else keys[-1]
            if kind=='comparison' and not p.get('comparison'):
                previous=self.settlement_state().get('settings',{}).get('gauge_id')
                if previous not in keys:previous=keys[0]
        replace_choices(self.layer,entries,previous);self.render()

    def render(self,*_):
        if self.payload is None:return
        self.plot_navigation.finish()
        p=self.payload;key=self.layer.currentData();kind=self.header['kind']
        self.context.setText(_result_title(self.header,self.lang)+' · '+_result_time(self.header))
        moran=kind=='moran'
        moran_map=moran and key not in ('__summary__','__graph__','__simulation__')
        chart=kind=='comparison' or (moran and not moran_map)
        for widget in (self.osm,self.provider_controls,self.lines,self.fit):widget.setVisible(not chart)
        for widget in (self.boundaries,self.labels,self.insar_visible):widget.setVisible(not chart and not moran)
        self.moran_legend.setVisible(moran_map)
        measured=bool(self.settlement_state().get('data',{}).get('plates'))
        for widget in (self.measured_visible,self.radii_visible):widget.setVisible(not chart and not moran and measured)
        self.plate_choice.setVisible(not chart and not moran and measured and self._selected_cell is not None)
        self.save_view.setVisible(not chart and not moran and measured)
        self.attribution.setVisible(not chart)
        if kind=='comparison':
            self.render_comparison(key);return
        if moran:
            from satellite_studio_v4.platform.spatial import figures
            self.stack.setCurrentIndex(1);self.figure.clear()
            arrays=p['result'].get('arrays',{});report=p['result'].get('report',{})
            if key=='__summary__':
                ax=self.figure.add_subplot(111);ax.axis('off')
                stats=[f'{name}: {value}' for name,value in report.items() if isinstance(value,(str,int,float,bool)) and name not in ('conditions','formula','representative_equation','p_definition','null')]
                import textwrap
                lines='\n'.join(textwrap.fill(line,95) for line in stats)
                ax.text(.02,.98,lines or self.tr_text('통계 요약이 없습니다.','No statistical summary available.'),va='top',transform=ax.transAxes,fontsize=10)
            elif key=='__graph__':
                figures.graph(self.figure,SimpleNamespace(**p['layer']),p['result'])
            elif key=='__simulation__':
                ax=self.figure.add_subplot(111);values=np.asarray(arrays['simulation']);ax.hist(values[np.isfinite(values)],bins='auto')
                if isinstance(report.get('I'),(int,float)):ax.axvline(report['I'],color='#d66060',label=f"Observed I = {report['I']:.6g}");ax.legend()
                ax.set(xlabel="Moran's I",ylabel='Permutation count',title='Permutation distribution')
            else:
                layer=dict(p['layer']);layer.setdefault('intrinsic',layer['valid'])
                figures.map_figure(self.figure,SimpleNamespace(**layer),p['result'],None if key=='__input__' else key)
                self._render_moran_map(SimpleNamespace(**layer))
            self.csv.setEnabled(True)
            if key=='map_cluster' and not np.any(np.asarray(arrays[key])[np.asarray(p['layer']['valid'],dtype=bool)]>0):
                self.detail.setText(self.tr_text('현재 유의수준·다중검정 보정에서 유의한 군집이 없습니다. 회색은 비유의 격자입니다.','No significant clusters under the current significance level and correction. Gray cells are not significant.'))
            elif moran_map:self.detail.setText(self.tr_text('드래그 이동 · 휠 확대/축소 · 클릭 지점 값','Drag to pan · wheel to zoom · click for a cell value'))
            else:self.detail.clear()
            if not moran_map:self.plot_toolbar.update();self.plot.draw_idle()
            return
        self.csv.setEnabled(key!='coverage' or 'covered' in (p.get('plan') or {}))
        self.stack.setCurrentIndex(0)
        if self.grid is None:return
        grid=self.grid
        geometry=(grid.shape,tuple(grid.transform),grid.crs)
        changed=geometry!=self._geometry
        # Display controls only change overlays. Rebuilding the same immutable
        # PlateGrid repeats raster coloring, projection and tile navigation.
        if self.canvas.plate_grid is not grid:
            self.canvas.set_plate_grid(grid,reset=changed)
        self._geometry=geometry
        values=self.layer_labels()
        stations=p.get('stations') or (p.get('plan') or {}).get('stations',[])
        if key!='coverage':stations=[]
        self.canvas.show_layers(labels=values,boundary=p.get('boundary') if self.boundaries.isChecked() else None,
            names=p.get('names',{}) if self.labels.isChecked() and key=='regions' else {},stations=stations,
            sector_labels=grid.sector_ids)
        state=dict(self.settlement_state());state['visible']=dict(plates=self.measured_visible.isChecked(),radii=self.radii_visible.isChecked())
        self.canvas.show_measured_plates(state)
        self.canvas.set_insar_visible(self.insar_visible.isChecked())
        if changed:self.canvas.fit_labels(values)
        plan=p.get('plan') or {}
        if key=='coverage' and 'covered' in plan:
            covered=np.asarray(plan['covered']);total=int(np.count_nonzero(p['grouping']['labels']))
            self.canvas.show_coverage(covered,p['grouping']['labels']>0)
            self.detail.setText(self.tr_text('실측값 데이터 {n}개 · 피복 {c}/{t} 격자','{n} plates · coverage {c}/{t} cells').format(n=len(stations),c=np.count_nonzero(covered),t=total))
        elif key=='coverage':self.detail.setText(self.tr_text('실측값 데이터 편집 상태 · 피복 계산 대기','Plate edit · coverage calculation pending'))
        else:self.detail.clear()
        if self._selected_cell is not None and getattr(self,'_series_layer',None)!=key:
            self.point(*self._selected_cell,refresh_choices=False)

    def _render_moran_map(self, layer):
        """Use the scientific figure's exact mask and colours in the free map."""
        from satellite_studio_v4.input.spatial_payload import figure_payload
        converted=figure_payload(layer,self.figure)
        if converted is None:return
        payload,title,unit=converted
        geometry=('moran',payload['values'].shape,tuple(payload['transform']) if payload.get('transform') is not None else None,payload.get('crs'))
        changed=geometry!=self._geometry
        if self.canvas.plate_grid is not None:self.canvas.clear_data()
        self.canvas.set_mode('pan')
        self.canvas.color_limits=(None,None)
        self.stack.setCurrentIndex(0)
        self.canvas.set_data(payload,reset=changed)
        self.canvas.set_insar_visible(True)
        self._geometry=geometry;self._moran_unit=unit
        artist=next(ax.images[0] for ax in self.figure.axes if ax.images)
        self._moran_values=np.ma.asarray(artist.get_array()).astype(float).filled(np.nan)
        self.moran_legend.setText(payload.get('legend',''))
        self.context.setText(_result_title(self.header,self.lang)+' · '+_result_time(self.header)+' · '+title.replace('\n',' · '))

    def _moran_point(self,row,col):
        if (self.header or {}).get('kind')!='moran' or self.stack.currentIndex()!=0:return
        values=getattr(self,'_moran_values',None)
        if values is None or not (0<=row<values.shape[0] and 0<=col<values.shape[1]):return
        value=values[row,col]
        if not np.isfinite(value):
            self.detail.setText(self.tr_text(f'격자 [{row}, {col}] · 현재 지도에서 제외된 값',f'Cell [{row}, {col}] · masked in the current map'))
            return
        self.detail.setText(self.tr_text(f'격자 [{row}, {col}]',f'Cell [{row}, {col}]')+f' · {value:.10g} {self._moran_unit}')
        self.canvas.mark(row,col)

    def comparison_context(self):
        p=self.payload;result=p['comparison'];settings=p.get('settings',{});insar=p.get('insar') or {}
        source=insar.get('metadata') or {};metrics=result.get('metrics')
        point=', '.join(f'{key}={source[key]}' for key in ('row','col','lat','lon') if key in source)
        lines=[self.tr_text('실측값 데이터','Plate')+': '+str(settings.get('gauge_id','')),
            self.tr_text('기준일','Reference date')+': '+str(result.get('reference_date','')),
            self.tr_text('원본 부호 유지, mm · 각도 환산 없음','Original signs, mm · no angular conversion')]
        if point:lines.append('InSAR: '+point)
        if 'LOS' in str(insar.get('component','')).upper():
            lines.append(self.tr_text('InSAR LOS와 실측값 데이터 수직의 누적변위 비교 · 방향 차이이며 정확도 오차가 아님',
                'Cumulative InSAR LOS versus plate vertical · distinct directions, not an accuracy error'))
        else:lines.append(self.tr_text('InSAR '+str(insar.get('component',''))+' / 실측값 데이터 수직', 'InSAR '+str(insar.get('component',''))+' / plate vertical'))
        lines.append(self.tr_text('실측값 데이터 실제 {a} / 보간 {i} / 구분 없음 {u}개',
            'Plate rows: {a} actual / {i} interpolated / {u} unknown').format(
                a=result.get('actual_count',0),i=result.get('interpolated_ground_count',0),u=result.get('unknown_ground_count',0)))
        if result.get('alignment')=='plate_linear_at_insar_dates':
            lines.append(self.tr_text('InSAR 원래 관측일 유지 · 실측값 데이터 구간별 선형보간 · 외삽 없음',
                'Original InSAR dates retained · plate intervalwise linear interpolation · no extrapolation'))
        else:lines.append(self.tr_text('InSAR 날짜 보간 {i}개 · 기간 밖 제외 {o}개','InSAR interpolated dates: {i} · excluded outside period: {o}').format(
            i=result.get('insar_interpolated_count',0),o=result.get('excluded_outside_count',0)))
        if metrics:
            corr=metrics.get('correlation')
            correlation=f'{corr:.3f}' if corr is not None else self.tr_text('정의 불가','undefined')
            lines.append(f"n={metrics['n']} · RMSE {metrics['rmse_mm']:.2f} mm · MAE {metrics['mae_mm']:.2f} mm · "+
                self.tr_text('편향','Bias')+f" {metrics['bias_mm']:+.2f} mm · r {correlation}")
        else:lines.append(self.tr_text('공통 관측 3개 미만 · 비교 통계 산출 안 함','Fewer than 3 common observations; metrics unavailable'))
        return lines

    def render_comparison(self,key):
        if not self.payload.get('comparison'):
            self.render_plate_input(key);return
        from .series_hover import SeriesHover
        if self._comparison_hover:self._comparison_hover.disconnect()
        result=self.payload['comparison'];self.stack.setCurrentIndex(1);self.figure.clear();self.csv.setEnabled(True)
        self._comparison_hover=SeriesHover(self.plot)
        ax=self.figure.add_subplot(111);lines=self.comparison_context()
        dates=np.asarray(result['dates'],dtype='datetime64[D]')
        if key=='__summary__':
            ax.axis('off');ax.text(.02,.98,'\n\n'.join(lines),va='top',transform=ax.transAxes,fontsize=10)
            self.detail.clear()
        else:
            if key=='__residual__':
                curve,=ax.plot(dates,result['residual_mm'],'o-',color='#8660bb',markersize=5,
                    label=self.tr_text('InSAR - 실측값 데이터 (상향 +)','InSAR - plate (upward +)'))
                self._comparison_hover.add_series(curve,dates,result['residual_mm'],curve.get_label(),kinds=self.tr_text('공통 관측일 차이','Common-date residual'))
                ax.axhline(0,color='#808080',linewidth=.8)
                ax.set_ylabel(self.tr_text('InSAR - 실측값 데이터 · 상향 + (mm)','InSAR - plate, upward + (mm)'))
            elif result.get('alignment')=='plate_linear_at_insar_dates':
                name=str(self.payload.get('settings',{}).get('gauge_id','Plate'))
                curve_dates=np.asarray(result.get('insar_curve_dates',dates),dtype='datetime64[D]')
                curve_values=result.get('insar_curve_mm',result['insar_mm'])
                curve,=ax.plot(curve_dates,curve_values,'o-',markersize=5,color='#239db2',label='InSAR '+str((self.payload.get('insar') or {}).get('component','')))
                self._comparison_hover.add_series(curve,curve_dates,curve_values,'InSAR',kinds=[self.tr_text('InSAR 관측','InSAR observation') if d in dates else self.tr_text('기준일 선형보간','Interpolated reference') for d in curve_dates])
                ad=np.asarray(result.get('actual_dates',[]),dtype='datetime64[D]');av=np.asarray(result.get('actual_mm',[]),float)
                ground=np.asarray(result['ground_mm'],float)
                union=np.asarray(result.get('plate_curve_dates',np.concatenate((dates,ad))),dtype='datetime64[D]');vals=np.asarray(result.get('plate_curve_mm',np.concatenate((ground,av))));order=np.argsort(union,kind='stable')
                ax.plot(union[order],vals[order],color='#e89638',lw=1.3,label=name)
                common,=ax.plot(dates,ground,'o',color='#e89638',markersize=5,markerfacecolor='none')
                actual,=ax.plot(ad,av,'D',color='#e89638',markersize=3,zorder=6)
                self._comparison_hover.add_series(common,dates,ground,name,kinds=[self.tr_text('공통 관측일 · 실측','Common date · observed') if d in ad else self.tr_text('공통 관측일 · 선형보간','Common date · interpolated') for d in dates],notes=result.get('target_notes'))
                self._comparison_hover.add_series(actual,ad,av,name,kinds=[self.observation_kind(f) for f in result.get('actual_flags',[True]*len(ad))],notes=result.get('actual_notes'))
                if len(dates)>1:ax.set_xlim(dates[0],dates[-1])
                ax.set_ylabel(self.tr_text('누적변위 · 원본 부호 (mm)','Cumulative displacement, original sign (mm)'))
            else:
                curve_dates=np.asarray(result.get('insar_curve_dates',[]),dtype='datetime64[D]')
                ax.plot(curve_dates,result.get('insar_curve_mm',[]),color='#239db2',label='InSAR '+str((self.payload.get('insar') or {}).get('component','')))
                ax.plot(dates,result['insar_mm'],'o',color='#239db2',markersize=3,
                    label=self.tr_text('실측값 데이터 관측일의 InSAR','InSAR at plate dates'))
                flags=result.get('flags',[None]*len(dates));ground=np.asarray(result['ground_mm'])
                for flag,ko,en,style in ((True,'실측값 데이터 실제 관측','Plate observations','o-'),
                    (False,'실측값 데이터 보간','Plate interpolated','o--'),(None,'실측값 데이터 관측 구분 없음','Plate unknown observation type','s:')):
                    selected=np.array([value is flag or (flag is not None and value is not None and bool(value)==flag) for value in flags])
                    if selected.any():
                        ax.plot(dates[selected],ground[selected],style,color='#e89638',markersize=4,
                            markerfacecolor='none' if flag is False else '#e89638',label=self.tr_text(ko,en))
                ax.set_ylabel(self.tr_text('누적변위 · 원본 부호 (mm)','Cumulative displacement, original sign (mm)'))
                for curve in ax.lines:
                    self._comparison_hover.add_series(curve,curve.get_xdata(),curve.get_ydata(),curve.get_label())
            ax.set_xlabel(self.tr_text('날짜','Date'));ax.grid(alpha=.2);ax.legend(fontsize=8)
            self.figure.autofmt_xdate();self.detail.setText(' · '.join(lines))
        if self.lang=='ko':
            from .spatial_ui import _korean_font
            from matplotlib.text import Text
            font=_korean_font()
            for text in self.figure.findobj(match=Text):text.set_fontproperties(font)
        self.plot.draw_idle()

    def layer_labels(self):
        """Use the displayed layer for both inspection and export."""
        p=self.payload;key=self.layer.currentData()
        if key in ('groups','coverage'):return np.asarray(p['grouping']['labels'])
        if key=='initial':
            grouping=p['grouping'];values=grouping.get('before_labels')
            if values is None:values=(grouping.get('initial') or {}).get('labels')
            return np.asarray(values)
        return np.asarray(p.get('sectors',self.grid.sector_ids))

    def settlement_state(self):
        p=self.payload or {}
        return p.get('settlement_state') or p.get('palette_state',{}).get('settlement_state',{})

    def observation_kind(self, flag):
        if flag is True:return self.tr_text('실측값 데이터','Plate observation')
        if flag is False:return self.tr_text('입력된 보간값','Imported interpolated value')
        return self.tr_text('실측 여부 미지정','Observation type unspecified')

    def export_view_snapshot(self):
        from copy import deepcopy
        # Immutable source grids and computed result arrays are already owned
        # by the loaded snapshot. The workflow freezes arrays on enqueue;
        # only the editable display dictionaries need copying here.
        p=dict(self.payload or {})
        p['palette_state']=deepcopy(p.get('palette_state',{}))
        state=deepcopy(self.settlement_state())
        state['visible']=dict(plates=self.measured_visible.isChecked(),radii=self.radii_visible.isChecked())
        p['settlement_state']=state
        palette=p.setdefault('palette_state',{});palette['settlement_state']=deepcopy(state)
        display=palette.setdefault('display',{});display.update(osm=self.osm.isChecked(),provider=self.canvas.provider,grid=self.lines.isChecked(),insar=self.insar_visible.isChecked(),
            boundaries=self.boundaries.isChecked(),names=self.labels.isChecked())
        p['view_state']=dict(cell=list(self._selected_cell) if self._selected_cell else None,plate_id=self.plate_choice.currentData(),layer=self.layer.currentData())
        return p

    def _plate_selected(self):
        if self._selected_cell is not None:self.point(*self._selected_cell, refresh_choices=False)

    def _group_mean(self, row, col, labels, key):
        """Reuse reductions of the immutable loaded result while selecting plates.

        Selecting another plate changes its ground series, not the native InSAR
        group average. Retain source references to avoid object-id reuse, bound
        the cache, and clear it whenever a result is loaded (even the same grid).
        """
        grid=self.grid;code=int(labels[row,col])
        if code<=0:return None
        # Editable region/group arrays must be recomputed on every selection.
        # Native PlateGrid arrays and archived snapshots are explicitly frozen.
        cacheable=not any(a.flags.writeable for a in (grid.values,grid.sector_ids,labels))
        sector=int(grid.sector_ids[row,col]) if key!='regions' else None
        cache_key=(id(grid),id(grid.values),id(grid.sector_ids),id(labels),key,code,sector)
        entry=self._group_means.get(cache_key) if cacheable else None
        if (entry is not None and entry[0] is grid and entry[1] is grid.values
                and entry[2] is grid.sector_ids and entry[3] is labels):
            self._group_means.move_to_end(cache_key)
            return entry[4]
        mask=labels==code
        if sector is not None:mask &= grid.sector_ids==sector
        data=grid.values[:,mask];count=np.isfinite(data).sum(axis=1)
        mean=np.divide(np.nansum(data,axis=1),count,out=np.full(len(count),np.nan),where=count>0)
        mean.setflags(write=False)
        if cacheable:
            self._group_means[cache_key]=(grid,grid.values,grid.sector_ids,labels,mean)
            if len(self._group_means)>32:self._group_means.popitem(last=False)
        return mean

    def point(self,row,col,refresh_choices=True):
        if self.grid is None or not (0<=row<self.grid.shape[0] and 0<=col<self.grid.shape[1]):return
        grid=self.grid;labels=self.layer_labels();key=self.layer.currentData()
        self._series_layer=key
        state=self.settlement_state()
        from .settlement_data import plate_cell
        # Keep the legacy SKATER overlay when viewing a saved SKATER run.
        records = state.get('data',{}).get('plates',[]) if self.header['kind']=='skater' else []
        candidates=[p for p in records if plate_cell(p,grid)==(row,col)]
        self._selected_cell=(row,col)
        if refresh_choices:
            previous=self.plate_choice.currentData()
            entries=[(self.tr_text('이 격자의 모든 실측값 데이터','All plates in this cell'),None)]+[(p['id'],p['id']) for p in candidates]
            self.plate_choice.blockSignals(True);self.plate_choice.clear()
            for title,value in entries:self.plate_choice.addItem(title,value)
            index=self.plate_choice.findData(previous);self.plate_choice.setCurrentIndex(max(0,index));self.plate_choice.blockSignals(False)
        self.plate_choice.setVisible(bool(candidates))
        selected=self.plate_choice.currentData()
        plates=[p for p in candidates if selected is None or p['id']==selected]
        if self._series_hover:self._series_hover.disconnect()
        self.series_figure.clear()
        code=int(labels[row,col]);mean=None;title=''
        if code>0:
            mean=self._group_mean(row,col,labels,key)
            title=self.tr_text(f'구역 {code} 평균',f'Region {code} mean') if key=='regions' else self.tr_text(
                f'구역 {grid.sector_ids[row,col]} / 그룹 {code} 평균',f'Region {grid.sector_ids[row,col]} / group {code} mean')
        from .settlement_plot import prepare_series
        from .series_hover import SeriesHover
        try:prepared=prepare_series(grid,row,col,mean,plates,state.get('settings',{}))
        except ValueError as exc:self.detail.setText(str(exc));return
        ax=self.series_figure.add_subplot(211 if prepared['separate'] else 111)
        ground_ax=self.series_figure.add_subplot(212,sharex=ax) if prepared['separate'] else ax
        self._series_hover=SeriesHover(self.series)
        dates=prepared['dates'];names=[self.tr_text(f'격자 [{row}, {col}]',f'Cell [{row}, {col}]')]
        if mean is not None:names.append(title)
        for values,name in zip(prepared['values'],names):
            line,=ax.plot(dates,values,'o-',markersize=5,lw=1.3,label=name)
            self._series_hover.add_series(line,dates,values,name,unit=prepared['unit'],kinds=self.tr_text('InSAR 관측','InSAR observation'))
        for item in prepared['ground']:
            name=item['id'];line,=ground_ax.plot(item['line_dates'],item['line_values'],lw=1.1,label=name)
            observed={str(d):(self.observation_kind(flag),note) for d,flag,note in zip(item['actual_dates'],item['actual_flags'],item['notes'])}
            self._series_hover.add_series(line,item['line_dates'],item['line_values'],name,unit='mm',
                kinds=[observed.get(str(d),(self.tr_text('선형보간','Linear interpolation'),''))[0] for d in item['line_dates']],
                notes=[observed.get(str(d),('',''))[1] for d in item['line_dates']])
            color=line.get_color()
            common,=ground_ax.plot(dates,item['common'],'o',color=color,markersize=5,markerfacecolor='none')
            kinds=[self.observation_kind(item['actual_flags'][list(item['actual_dates']).index(d)]) if d in item['actual_dates'] else
                self.tr_text('공통 관측일 · 선형보간','Common InSAR date · linear interpolation') for d in dates]
            actual,=ground_ax.plot(item['actual_dates'],item['actual'],'D',color=color,markersize=3,zorder=6)
            self._series_hover.add_series(common,dates,item['common'],name,unit='mm',kinds=kinds)
            self._series_hover.add_series(actual,item['actual_dates'],item['actual'],name,unit='mm',kinds=[self.observation_kind(f) for f in item['actual_flags']],notes=item['notes'])
        from .spatial_ui import _korean_font
        font=_korean_font()
        ax.set_ylabel(self.tr_text('누적변위 · 원본 부호 (mm)','Cumulative displacement, original sign (mm)') if prepared['comparable'] else f"{prepared['component']} ({prepared['unit']})")
        for axes in {ax,ground_ax}:axes.legend(prop=font,fontsize=8);axes.grid(alpha=.2)
        if prepared['separate']:ground_ax.set_ylabel(self.tr_text('실측값 데이터 (mm)','Plate (mm)'))
        if len(dates)>1:ax.set_xlim(dates[0],dates[-1])
        message=prepared['message']
        if prepared['reference']:message=self.tr_text('공통 기준일: ','Common reference: ')+prepared['reference']
        message+=' · '+prepared.get('direction_note','')
        if prepared['empty_ids']:message+=' · '+', '.join(prepared['empty_ids'])+self.tr_text(': 측정기록 없음',': no measurements')
        self.detail.setText(message)
        from matplotlib.text import Text
        if self.lang=='ko':
            for text in self.series_figure.findobj(match=Text):text.set_fontproperties(font)
        self.series.setMaximumHeight(350 if prepared['separate'] else 260)
        self.series_figure.autofmt_xdate();self.series.show();self.close_series.show();self.series.draw_idle()
        self.canvas.mark(row,col)

    def render_plate_input(self,key):
        from .series_hover import SeriesHover
        from .settlement_plot import day
        if self._comparison_hover:self._comparison_hover.disconnect()
        self.stack.setCurrentIndex(1);self.figure.clear();ax=self.figure.add_subplot(111)
        self._comparison_hover=SeriesHover(self.plot)
        plates=self.settlement_state().get('data',{}).get('plates',[])
        plate=next((p for p in plates if p['id']==key),plates[0] if plates else None)
        if plate:
            settings=self.settlement_state().get('settings',{})
            records=sorted([r for r in plate.get('records',[]) if not settings.get('actual_only',True) or r.get('actual') is not False],key=lambda r:r['date'])
            dates=np.array([day(r['date']) for r in records])
            values=[r['value_mm'] for r in records]
            line,=ax.plot(dates,values,'D-',markersize=3,label=plate['id'])
            self._comparison_hover.add_series(line,dates,values,plate['id'],kinds=[self.observation_kind(r.get('actual',True)) for r in records],notes=[r.get('note','') for r in records])
            ax.legend();ax.set_ylabel(self.tr_text('누적변위 · 원본 부호 (mm)','Cumulative displacement, original sign (mm)'));ax.grid(alpha=.2);self.figure.autofmt_xdate()
            self.detail.setText(f"{plate['id']} · {plate.get('name','')} · {plate.get('note','')}")
        if self.lang=='ko':
            from .spatial_ui import _korean_font
            from matplotlib.text import Text
            for text in self.figure.findobj(match=Text):text.set_fontproperties(_korean_font())
        self.csv.setEnabled(False);self.plot.draw_idle()

    def save_png(self):
        path,_=save_data_file(self,self.tr_text('현재 공간분석 그림 저장','Save spatial view'),'','PNG (*.png)')
        if not path:return
        if self.header['kind']=='comparison' or (self.header['kind']=='moran' and self.stack.currentIndex()==1):self.figure.savefig(path,dpi=180)
        else:self.grab().save(path)

    def save_csv(self):
        if self.payload is None:return
        if self.layer.currentData()=='coverage' and 'covered' not in (self.payload.get('plan') or {}):return
        path,_=save_data_file(self,self.tr_text('격자 결과 저장','Save cell results'),'','CSV (*.csv)')
        if not path:return
        p=self.payload;key=self.layer.currentData()
        if self.header['kind']=='comparison':
            try:self.export_comparison_csv(path)
            except (OSError,ValueError) as exc:
                self.detail.setText(self.tr_text('CSV 저장 실패: ','CSV export failed: ')+str(exc))
            return
        if self.header['kind']=='moran':
            arrays=p['result'].get('arrays',{});report=p['result'].get('report',{})
            if key in ('__summary__','__graph__','__simulation__'):
                with open(path,'w',encoding='utf-8-sig',newline='') as stream:
                    writer=csv.writer(stream)
                    if key=='__simulation__':
                        writer.writerow(['permutation','statistic'])
                        writer.writerows(enumerate(arrays['simulation'],1))
                    elif key=='__graph__' and all(k in arrays for k in ('z','lag')):
                        z=np.asarray(arrays['z']);lag=np.asarray(arrays['lag'])*len(z)/report['weights']['S0']
                        writer.writerow(['z','normalized_spatial_lag']);writer.writerows(zip(z,lag))
                    elif key=='__graph__' and all(k in arrays for k in ('scatter_x','scatter_y')):
                        writer.writerow(['primary','secondary']);writer.writerows(zip(arrays['scatter_x'],arrays['scatter_y']))
                    elif key=='__graph__' and all(k in arrays for k in ('curve_x','curve_y')):
                        writer.writerow([report.get('x_label','x'),report.get('y_label','y')]);writer.writerows(zip(arrays['curve_x'],arrays['curve_y']))
                    elif report.get('rows'):
                        rows=report['rows'];columns=list(dict.fromkeys(k for row in rows for k in row))
                        writer.writerow(columns);writer.writerows([[row.get(k,'') for k in columns] for row in rows])
                    else:
                        writer.writerow(['statistic','value']);writer.writerows((k,v) for k,v in report.items() if not isinstance(v,(dict,list)))
                return
            values=p['layer']['values'] if key=='__input__' else p['result']['arrays'][key];mask=p['layer']['valid']
        else:
            values=self.layer_labels()
            mask=np.asarray(values)>0
            if key=='coverage':values=np.asarray(p['plan']['covered'],dtype=np.uint8)
        with open(path,'w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.writer(stream);writer.writerow(['row','column',key,'unit'])
            for row,col in zip(*np.where(mask)):
                unit=(p['layer']['unit'] if key=='__input__' else p['result'].get('map_units',{}).get(key,'1')) if self.header['kind']=='moran' else 'class'
                writer.writerow([int(row),int(col),values[row,col],unit])

    def export_comparison_csv(self,path):
        """Export the selected saved snapshot without consulting the live editor."""
        from pathlib import Path
        p=self.payload;result=p['comparison'];settings=p.get('settings',{});insar=p.get('insar') or {}
        metadata=insar.get('metadata') or {};path=Path(path).resolve()
        sources=[p.get('csv_path'),metadata.get('source'),metadata.get('path')]
        if any(path==Path(source).resolve() for source in sources if isinstance(source,(str,Path)) and str(source)):
            raise ValueError(self.tr_text('원자료 파일을 덮어쓸 수 없습니다.','Source files cannot be overwritten.'))
        provenance=dict(saved_result_id=self.header['id'],gauge_id=settings.get('gauge_id',''),
            comparison_unit='mm',comparison_positive='series shown with original signs; residual and metrics upward-positive',reference_date=result.get('reference_date',''),
            insar_component=insar.get('component',''),insar_input_unit=insar.get('unit',''),
            insar_input_positive=settings.get('insar_positive',''),plate_input_positive=settings.get('plate_positive',''),
            los_to_vertical=0,incidence_deg='',
            include_interpolated_plate=int(not settings.get('actual_only',True)),
            insar_interpolation='reference baseline only if between observations; no extrapolation',
            comparison_note='Original InSAR component versus plate vertical; distinct directions; not an accuracy error',
            plate_csv_source=p.get('csv_path',''),insar_source=metadata.get('source',metadata.get('path','')),
            **{f'insar_{key}':metadata.get(key,'') for key in ('row','col','lat','lon')})
        provenance.update(result.get('metrics') or {})
        from .plate_compare import _day
        exact_dates={str(_day(date)) for date,value in zip(insar.get('dates',[]),insar.get('values',[])) if np.isfinite(value)}
        fields=['date','insar_settlement_mm','plate_settlement_mm','residual_insar_minus_plate_mm','is_actual','insar_date_interpolated',*provenance]
        with path.open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
            for date,insar_value,ground,residual,actual in zip(result['dates'],result['insar_mm'],result['ground_mm'],result['residual_mm'],result['flags']):
                writer.writerow(dict(provenance,date=str(date),insar_settlement_mm=float(insar_value),plate_settlement_mm=float(ground),
                    residual_insar_minus_plate_mm=float(residual),is_actual='' if actual is None else int(bool(actual)),
                    insar_date_interpolated=int(str(date) not in exact_dates)))
        return path


class ResultCatalog(QWidget):
    restore_requested=Signal(object,object)
    records_deleted=Signal(object)
    def __init__(self, results, store):
        super().__init__(results);self.store=store;self.load_record=store.load;self.lang='ko';self.token=0;self.pending_reads=0
        old=results.layout();self.base=QWidget();base_layout=QVBoxLayout(self.base)
        base_layout.setContentsMargins(0,0,0,0);base_layout.setSpacing(old.spacing())
        self.empty_label=QLabel();base_layout.addWidget(self.empty_label)
        stretches=[old.stretch(i) for i in range(old.count())]
        while old.count():
            item=old.takeAt(0)
            if item.widget():base_layout.addWidget(item.widget())
            elif item.layout():
                nested=item.layout();nested.setParent(None);base_layout.addLayout(nested)
            else:base_layout.addItem(item)
        for i,stretch in enumerate(stretches):base_layout.setStretch(i,stretch)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(4)
        self.toolbar=QWidget();bar=QHBoxLayout(self.toolbar);bar.setContentsMargins(0,0,0,0)
        self.caption=QLabel();bar.addWidget(self.caption)
        self.choice=QComboBox();self.choice.setMinimumContentsLength(18)
        self.choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);bar.addWidget(self.choice,1)
        self.refresh_button=QPushButton();bar.addWidget(self.refresh_button)
        self.edit=QPushButton();bar.addWidget(self.edit)
        self.manager_toggle=QPushButton();self.manager_toggle.setCheckable(True);self.manager_toggle.setChecked(True)
        bar.addWidget(self.manager_toggle);layout.addWidget(self.toolbar)
        self.status=QLabel();self.status.setWordWrap(True);layout.addWidget(self.status);self.status.hide()
        status_policy=self.status.sizePolicy();status_policy.setRetainSizeWhenHidden(True);self.status.setSizePolicy(status_policy)
        self.status.setMinimumHeight(self.status.fontMetrics().height())
        self.stack=QStackedWidget();self.stack.addWidget(self.base)
        self.spatial=SpatialResultView();self.stack.addWidget(self.spatial)
        self.placeholder=QWidget();self.stack.addWidget(self.placeholder)
        self.splitter=QSplitter(Qt.Horizontal);self.splitter.addWidget(self.stack)
        self.manager=QWidget();self.manager.setMinimumWidth(270);self.manager.setMaximumWidth(460)
        manager_layout=QVBoxLayout(self.manager);manager_layout.setContentsMargins(8,0,0,0);manager_layout.setSpacing(6)
        heading=QHBoxLayout();self.manager_heading=QLabel();heading.addWidget(self.manager_heading,1)
        self.manager_close=QPushButton('×');self.manager_close.setFixedWidth(28);heading.addWidget(self.manager_close)
        manager_layout.addLayout(heading)
        self.manager_list=QListWidget();self.manager_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.manager_list.setProperty('localeKeep',True)
        self.manager_list.setWordWrap(False);self.manager_list.setUniformItemSizes(True)
        manager_layout.addWidget(self.manager_list,1)
        buttons=QHBoxLayout();self.manager_open=QPushButton();self.manager_delete=QPushButton()
        buttons.addWidget(self.manager_open);buttons.addWidget(self.manager_delete);manager_layout.addLayout(buttons)
        self.manager_status=QLabel();self.manager_status.setWordWrap(True);manager_layout.addWidget(self.manager_status)
        self.splitter.addWidget(self.manager);self.splitter.setStretchFactor(0,1);self.splitter.setStretchFactor(1,0)
        self.splitter.setCollapsible(0,False);self.splitter.setCollapsible(1,False);self.splitter.setSizes([900,320])
        layout.addWidget(self.splitter,1)
        self._manager_width=320;self._manager_feedback=None;self._deleting=False
        old.addWidget(self,1)
        self.choice.currentIndexChanged.connect(self.selected)
        self.refresh_button.clicked.connect(self.refresh);self.edit.clicked.connect(self.resume)
        self.manager_toggle.toggled.connect(self.set_manager_visible)
        self.manager_close.clicked.connect(lambda:self.set_manager_visible(False))
        self.manager_list.itemSelectionChanged.connect(self.manager_selection_changed)
        self.manager_list.itemDoubleClicked.connect(lambda item:self.open_manager_result(item))
        self.manager_open.clicked.connect(lambda:self.open_manager_result())
        self.manager_delete.clicked.connect(lambda:self.delete_selected())
        self._loaded=None;self.set_language('ko')

    def set_language(self,code):
        self.lang=code;ko=code=='ko'
        self.caption.setText('저장된 분석결과' if ko else 'Saved analysis results')
        self.refresh_button.setText('새로고침' if ko else 'Refresh')
        self.empty_label.setText('공간분석에서 «분석결과 저장»을 누르면 이 목록에서 선택할 수 있습니다.\nMintPy 산출물은 목차의 «MintPy 결과 보기»에서 확인합니다.' if ko else
            'Use “Save analysis result” in spatial analysis, then select the saved result here.\nMintPy outputs are available under “MintPy results” in the navigation.')
        self.edit.setText('공간분석에서 이어서 작업' if ko else 'Continue in spatial analysis')
        self.manager_toggle.setText('분석결과 관리' if ko else 'Analysis result manager')
        self.manager_heading.setText('분석결과 관리' if ko else 'Analysis result manager')
        self.manager_close.setToolTip('결과 관리 닫기' if ko else 'Close result manager')
        self.manager_open.setText('결과 열기' if ko else 'Open result')
        self.manager_delete.setText('선택 삭제' if ko else 'Delete selected')
        self.manager_list.setToolTip('결과를 두 번 클릭하면 열립니다. Ctrl/Shift로 여러 결과를 선택할 수 있습니다.' if ko else
            'Double-click to open a result. Use Ctrl/Shift to select multiple results.')
        self.update_manager_status()
        self.spatial.set_language(code);self.refresh()

    def set_manager_visible(self,visible):
        visible=bool(visible)
        if not visible and not self.manager.isHidden():
            sizes=self.splitter.sizes()
            if sizes[1]>0:self._manager_width=sizes[1]
        self.manager.setVisible(visible)
        self.manager_toggle.blockSignals(True);self.manager_toggle.setChecked(visible);self.manager_toggle.blockSignals(False)
        if visible:
            width=max(self.splitter.width(),self._manager_width+320)
            self.splitter.setSizes([max(1,width-self._manager_width),self._manager_width])

    def manager_selection_changed(self):
        selected=self.manager_list.selectedItems()
        self.manager_open.setEnabled(bool(selected) and not self._deleting)
        self.manager_delete.setEnabled(bool(selected) and not self._deleting)

    def refresh_manager(self,entries,headers,active_id):
        selected={item.data(Qt.UserRole) for item in self.manager_list.selectedItems()}
        current=self.manager_list.currentItem();current_id=current.data(Qt.UserRole) if current else None
        scroll=self.manager_list.verticalScrollBar().value()
        self.manager_list.blockSignals(True);self.manager_list.setUpdatesEnabled(False)
        try:
            self.manager_list.clear();current_item=None;active_item=None
            for (text,record_id),header in zip(entries[1:],headers):
                stamp=_result_time(header)
                item=QListWidgetItem(text.replace(' · '+stamp,'\n'+stamp,1))
                item.setData(Qt.UserRole,record_id);item.setToolTip(_result_title(header,self.lang)+'\n'+record_id)
                font=item.font();font.setBold(record_id==active_id);item.setFont(font)
                self.manager_list.addItem(item);item.setSelected(record_id in selected)
                if record_id==current_id:current_item=item
                if record_id==active_id:active_item=item
            if current_item is None:current_item=active_item
            if current_item is not None:self.manager_list.setCurrentItem(current_item,QItemSelectionModel.NoUpdate)
            if not self.manager_list.selectedItems() and active_item is not None:active_item.setSelected(True)
            self.manager_list.verticalScrollBar().setValue(scroll)
        finally:
            self.manager_list.blockSignals(False);self.manager_list.setUpdatesEnabled(True)
        self.manager_selection_changed()

    def open_manager_result(self,item=None):
        if item is None:
            item=self.manager_list.currentItem()
            if item is None or not item.isSelected():
                items=self.manager_list.selectedItems();item=items[0] if items else None
        if item is None:return
        index=self.choice.findData(item.data(Qt.UserRole))
        if index<0:return
        if index!=self.choice.currentIndex():self.choice.setCurrentIndex(index)
        elif self._loaded is None:self.selected()

    def update_manager_status(self):
        if not self._manager_feedback:self.manager_status.clear();return
        deleted,failures,retained=self._manager_feedback
        if self.lang=='ko':
            text=f'삭제 완료 {deleted}개'
            if failures:text+=f' · 삭제 실패 {len(failures)}개\n'+'\n'.join(failures)
            if retained:text+='\n이전에 내보낸 분석 파일은 보존했습니다.'
        else:
            text=f'Deleted {deleted} result(s)'
            if failures:text+=f' · {len(failures)} failed\n'+'\n'.join(failures)
            if retained:text+='\nPreviously exported analysis files were retained.'
        self.manager_status.setText(text)

    def delete_selected(self,confirm=True):
        ids=[item.data(Qt.UserRole) for item in self.manager_list.selectedItems()]
        outcome={'deleted':[],'failed':{},'retained_files':[]}
        if not ids or self._deleting:return outcome
        if confirm:
            title='분석결과 삭제' if self.lang=='ko' else 'Delete analysis results'
            message=(f'선택한 분석결과 {len(ids)}개를 프로젝트에서 삭제할까요?\n삭제한 결과는 되돌릴 수 없습니다. 원자료와 이전에 내보낸 파일은 유지됩니다.' if self.lang=='ko' else
                f'Delete {len(ids)} selected analysis result(s) from this project?\nDeleted results cannot be restored. Source data and previously exported files are retained.')
            if QMessageBox.question(self,title,message,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return outcome
        active=self.choice.currentData();self.token+=1;self._deleting=True;self.manager_selection_changed()
        try:
            for record_id in ids:
                try:
                    result=self.store.delete(record_id)
                    outcome['deleted'].append(record_id)
                    if isinstance(result,dict):outcome['retained_files'].extend(result.get('retained_files',[]))
                except Exception as exc:outcome['failed'][record_id]=str(exc)
            if active in outcome['deleted']:self._loaded=None
            self.refresh(select_id=active)
            if outcome['deleted']:self.records_deleted.emit(outcome['deleted'])
            self._manager_feedback=(len(outcome['deleted']),list(outcome['failed'].values()),bool(outcome['retained_files']))
            self.update_manager_status()
        finally:self._deleting=False;self.manager_selection_changed()
        return outcome

    def refresh(self,*_,select_id=None):
        selected=self.choice.currentData()
        prompt = {'ko':'공간분석 결과를 선택하세요', 'ja':'空間解析結果を選択'}.get(self.lang,'Select a spatial result')
        entries=[(prompt,None)]
        kinds={'regions':('구역 설정','Regions'),'skater':('SKATER 그룹','SKATER groups'),
               'plates':('실측값 데이터 배치','Plate placement'),'moran':('Moran / 공간통계','Moran / spatial statistics'),
               'comparison':('실측값 데이터 시계열 비교','Plate time-series comparison')}
        records=self.store.records()
        visible=sorted(records,key=lambda h:h.get('updated',h['created']),reverse=True)
        for header in visible:
            pair=kinds.get(header['kind'],(header['kind'],header['kind']))
            label=pair[0 if self.lang=='ko' else 1]
            if self.lang == 'ja':
                label = {'regions':'区域設定', 'skater':'SKATERグループ', 'plates':'実測値データの配置',
                         'moran':'Moran・空間統計', 'comparison':'実測値時系列の比較'}.get(header['kind'],label)
            if header['id']=='workspace':
                label={'ko':'현재 저장 작업', 'ja':'現在の保存済み作業'}.get(self.lang,'Current saved work')+' · '+label
            title=_result_title(header,self.lang)
            if title and title!=label:label+=' · '+title
            text=label+' · '+_result_time(header)
            text+=' · '+header['id'][-8:]
            entries.append((text,header['id']))
        available={header['id'] for header in visible}
        target=select_id if select_id in available else selected if selected in available else visible[0]['id'] if visible else None
        replace_choices(self.choice,entries,target)
        for i,header in enumerate(visible,1):self.choice.setItemData(i,_result_title(header,self.lang)+'\n'+header['id'],Qt.ToolTipRole)
        record_id=self.choice.currentData()
        self.refresh_manager(entries,visible,record_id)
        self.edit.setEnabled(bool(self._loaded and self._loaded[0]['id']==record_id and self._loaded[0]['kind']!='moran'))
        loaded=self._loaded[0] if self._loaded else None
        current=next((h for h in records if h['id']==record_id),None)
        changed=bool(loaded and current and loaded.get('updated',loaded['created'])!=current.get('updated',current['created']))
        if selected!=record_id or changed or select_id or (record_id and not self._loaded and not self.pending_reads):self.selected()

    def select_basic(self):
        # Legacy callbacks from MintPy must not reset the spatial selection.
        pass

    def selected(self,*_,resume=False):
        record_id=self.choice.currentData();self.token+=1;token=self.token
        for i in range(self.manager_list.count()):
            item=self.manager_list.item(i);font=item.font();font.setBold(item.data(Qt.UserRole)==record_id);item.setFont(font)
        self.edit.setEnabled(False);self._loaded=None
        if record_id is None:
            self.spatial.payload=None;self.spatial.header=None;self.spatial.grid=None;self.spatial._geometry=None
            self.spatial.canvas.clear_data();self.spatial.figure.clear();self.spatial.series_figure.clear()
            self.spatial.context.clear();self.spatial.detail.clear();self.spatial.series.hide();self.spatial.close_series.hide()
            self.spatial.layer.blockSignals(True);self.spatial.layer.clear();self.spatial.layer.blockSignals(False)
            self.stack.setCurrentIndex(0);self.status.hide();return
        self.status.setText('저장 결과 불러오는 중…' if self.lang=='ko' else 'Loading saved result…');self.status.show()
        self.stack.setCurrentWidget(self.placeholder)
        from satellite_studio_v4.core.jobs import background
        from shiboken6 import isValid
        self.pending_reads+=1
        def done(result):
            self.pending_reads-=1
            if not isValid(self) or token!=self.token:return
            header,payload=result
            updates=self.updatesEnabled();self.setUpdatesEnabled(False)
            try:
                self.spatial.show_record(header,payload);self.stack.setCurrentIndex(1);self.status.hide();self._loaded=result
                self.layout().activate()
            except Exception as exc:
                self._loaded=None;self.status.setText(('결과 표시 오류: ' if self.lang=='ko' else 'Result display error: ')+str(exc));self.status.show();return
            finally:self.setUpdatesEnabled(updates)
            self.edit.setEnabled(header['kind']!='moran')
            if resume:self.restore_requested.emit(header,payload)
        def failed(error):
            self.pending_reads-=1
            if isValid(self) and token==self.token:self.status.setText(str(error))
        background(lambda:self.load_record(record_id),done,failed)

    def resume(self):
        if self.choice.currentData() is not None:self.selected(resume=True)
