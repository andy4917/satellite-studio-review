"""Co-located settlement plate and LOS time series in the spatial workspace."""
from collections import defaultdict
from datetime import date
import math
from pathlib import Path

import numpy as np
from .settlement_data import plate_cell
from scipy.stats import rankdata
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from PySide6.QtCore import QDate, QSignalBlocker
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                               QDateEdit, QDoubleSpinBox, QTabWidget, QTableWidget, QTableWidgetItem,
                               QAbstractItemView, QHeaderView, QPushButton, QSplitter, QFormLayout)
from .plate_compare import _day, _insar_mm
from .spatial_controls import replace_choices
from .period_settings import PeriodSettings,QUANTITIES
from ..analysis.calendar_series import Series,windows

TITLE = '실측·InSAR 비교'
FONT = {'family': ['Malgun Gothic', 'Yu Gothic']}


def mapped_plates(grid, data):
    for plate in data.get('plates', []):
        location = plate_cell(plate, grid)
        if location is not None:
            yield plate, *location


def observed_plate(plate, data):
    sign = -1 if data.get('input_positive', 'down') == 'up' else 1
    points = []
    for record in plate.get('records', []):
        if record.get('actual') is False or record.get('is_actual') is False:
            continue
        try:
            day, value = _day(record['date']), float(record['value_mm'])
        except (KeyError, ValueError, TypeError):
            continue
        if np.isfinite(value):
            points.append((day, sign * value))
    points.sort()
    return (np.array([p[0] for p in points], dtype='datetime64[D]'),
            np.array([p[1] for p in points], dtype=float))


def mean_angle(grid):
    from satellite_studio_v4.core import raster
    from .slope_data import incidence_for, component
    path = (grid.source or {}).get('path')
    if not path or not Path(path).is_file() or Path(path).suffix.lower() not in ('.h5', '.he5', '.hdf5'):
        return None, '입사각 자료 없음'
    info = raster.inspect(path)
    if component(info) not in ('los','line_of_sight'):
        raise ValueError('LOS 시계열을 선택하세요.')
    angles, origin = incidence_for(info)
    if angles is not None and np.ndim(angles) == 2 and angles.shape == grid.shape:
        valid = grid.valid_mask & np.isfinite(angles) & (angles > 0) & (angles < 90)
        if valid.any():
            return float(np.mean(angles[valid], dtype=float)), f'유효 격자 {valid.sum():,}개 평균'
    # A single generic incidence attribute may describe one pixel or scene centre.
    return None, '정합된 입사각 격자 없음'


def interpolate(days, values, target):
    """Use bracketed observations only, leaving missing source samples missing."""
    return np.interp(np.asarray(target, dtype='datetime64[D]').astype('int64'),
                     days.astype('int64'), values, left=np.nan, right=np.nan)


def sample_dates(start,end,align):
    granularity='M' if align=='monthly' else 'Y'
    ticks=np.arange(start.astype('datetime64['+granularity+']'),end.astype('datetime64['+granularity+']')+1)
    values=ticks.astype('datetime64[D]')
    return values[(values>=start)&(values<=end)]


def aligned_pair(ground, satellite, dates, gap):
    g=np.asarray([ground.at(d,gap) for d in dates],dtype=float)
    s=np.asarray([satellite.at(d,gap) for d in dates],dtype=float)
    use=np.isfinite(g) & np.isfinite(s)
    return Series(dates,np.where(use,g,np.nan)),Series(dates,np.where(use,s,np.nan))


def paired_series(grid, data, angle, period=None,config=None):
    if str((grid.source or {}).get('component','LOS')).lower() not in ('los','line_of_sight'):
        raise ValueError('원본 LOS 누적변위 시계열을 선택하세요.')
    if not 0 < angle < 90:
        raise ValueError('0°와 90° 사이의 평균 입사각이 필요합니다.')
    dates = np.array([_day(d) for d in grid.dates])
    order = np.argsort(dates)
    dates = dates[order]
    if len(np.unique(dates)) != len(dates):
        raise ValueError('위성 관측일이 중복됩니다.')
    factor = math.cos(math.radians(angle))
    configured=windows(grid.dates,config) if config else None
    selected = {}
    for plate, row, col in mapped_plates(grid, data):
        pdays, ground = observed_plate(plate, data)
        los = -_insar_mm(grid.values[:, row, col], grid.unit)[order]
        finite = np.isfinite(los)
        if len(pdays) < 2 or len(np.unique(pdays)) != len(pdays) or finite.sum() < 2:
            continue
        start = max(pdays[0], dates[finite][0])
        end = min(pdays[-1], dates[finite][-1])
        if period is not None:
            start=max(start, period[0])
            end=min(end, period[1])
        if start >= end:
            continue
        raw_los=los.copy();raw_ground=ground.copy()
        baseline = interpolate(dates, los, start)
        last = interpolate(dates, los, end)
        if not np.isfinite(baseline) or not np.isfinite(last):
            common = dates[finite & (dates >= start) & (dates <= end)]
            if len(common) < 2:
                continue
            start, end = common[0], common[-1]
            baseline = interpolate(dates, los, start)
        los = los - baseline
        ground = ground - interpolate(pdays, ground, start)
        vertical = los / factor
        def rate_pair(first, final):
            # mm/day * 100 days / 10 mm per cm
            scale = 10 / int((final-first)/np.timedelta64(1,'D'))
            a, b = interpolate(pdays, ground, [first, final])
            x, y = interpolate(dates, vertical, [first, final])
            return (b-a)*scale, (y-x)*scale
        years = {}
        ranges={}
        if config:
            survey=Series(pdays,raw_ground);satellite=Series(dates,raw_los/factor)
            aligned=config.get('alignment')
            if aligned in ('monthly','annual','satellite'):
                x=dates[(dates>=start)&(dates<=end)] if aligned=='satellite' else sample_dates(start,end,aligned)
                # Regress the same common dates in both series. A survey pulse
                # between acquisitions must not enter the satellite-aligned fit.
                survey, satellite = aligned_pair(survey, satellite, x, config['gap'])
                # Statistics on an aligned calendar only use boundaries present on that calendar.
                available=set(x)
            else:available=None
            for key,a,b in configured:
                if aligned in ('monthly','annual') and (a not in available or b not in available or
                        (config['quantity']=='cumulative' and np.datetime64(config['start']) not in available)):continue
                if not start<=a<=b<=end:continue
                interval=(key,a,b)
                pair=np.array([survey.evaluate(interval,config),satellite.evaluate(interval,config)],float)
                if config['quantity'] in ('rate','ols'):pair/=36.525
                if np.isfinite(pair).all():
                    years[key]=tuple(pair);ranges[key]=(str(a),str(b))
        else:
            for year in range(start.astype(object).year, end.astype(object).year+1):
                first, final = (np.datetime64(date(y,1,1)) for y in (year, year+1))
                if start <= first and final <= end:
                    rates = rate_pair(first, final)
                    if np.isfinite(rates).all():
                        years[year] = rates;ranges[year]=(str(first),str(final))
        selected[str(plate['id'])] = dict(row=row,col=col,start=start,end=end,
            dates=dates,los=los,vertical=vertical,pdays=pdays,ground=ground,
            years=years,ranges=ranges,raw_los=raw_los,raw_ground=raw_ground)
    return selected


def correlation(x,y):
    if len(x)<2 or np.ptp(x)==0 or np.ptp(y)==0:
        return float('nan')
    return float(np.corrcoef(x,y)[0,1])


def errors(pairs):
    arr = np.asarray(pairs,dtype=float)
    delta = arr[:,0]-arr[:,1]
    return np.sqrt(np.mean(delta**2)), np.mean(np.abs(delta)), np.mean(delta)


def fmt(value):
    return f'{value:.3f}' if np.isfinite(value) else '—'


class PlateInsarComparison(QWidget):
    def __init__(self, grid_source, plate_source):
        super().__init__()
        self.grid_source, self.plate_source = grid_source, plate_source
        self.grid = None
        self.results = {}
        self.auto_angle = None
        self.angle_note = ''
        layout = QVBoxLayout(self)
        self.tools=QWidget()
        form=QFormLayout(self.tools)
        self.plate=QComboBox()
        self.plate.setProperty('localeRawContent',True)
        form.addRow('실측값 데이터',self.plate)
        self.angle=QDoubleSpinBox()
        self.angle.setDecimals(4);self.angle.setRange(0,89.9999)
        self.angle.setSpecialValueText('입력 필요');self.angle.setSuffix('°')
        self.angle.setKeyboardTracking(False)
        form.addRow('평균 입사각',self.angle)
        self.periods=PeriodSettings('comparison');form.addRow('해석조건값',self.periods)
        self.start_date,self.end_date=self.periods.start,self.periods.end
        self.alignment=QComboBox()
        for label,key in [('실제 관측일 연결','actual'),('월간 선형보간 · 매월 1일','monthly'),('연간 선형보간 · 매년 1월 1일','annual'),('위성 관측일 · 실측 선형보간','satellite')]:
            self.alignment.addItem(label,key)
        form.addRow('시계열 날짜 정렬',self.alignment)
        self.calculate=QPushButton('비교 연산');form.addRow('연산',self.calculate)
        self.calculate.clicked.connect(self.refresh)
        self.export=QPushButton('비교 CSV 저장');form.addRow(self.export)
        layout.addWidget(self.tools)
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        self.figures, self.canvases = [], []
        for title in ('지점 시계열','연간속도 · RMSE'):
            page = QWidget()
            column = QVBoxLayout(page)
            figure = Figure(figsize=(7,4), constrained_layout=True)
            canvas = FigureCanvasQTAgg(figure)
            from ..platform.presentation import theme_canvas
            theme_canvas(canvas)
            split=QSplitter();column.addWidget(split,1);split.addWidget(canvas)
            self.figures.append(figure)
            self.canvases.append(canvas)
            table=QTableWidget()
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            split.addWidget(table);split.setStretchFactor(0,3);split.setStretchFactor(1,2)
            split.setSizes([550,380])
            if len(self.figures)==1:
                self.series_table=table
            else:
                self.year_table=table
                self.annual_note=QLabel();self.annual_note.setWordWrap(True)
                column.addWidget(self.annual_note)
            self.tabs.addTab(page,title)
        self.plate.currentIndexChanged.connect(self.draw_plate)
        self.angle.valueChanged.connect(self.pending)
        self.periods.changed.connect(self.pending)
        self.alignment.currentIndexChanged.connect(self.pending)
        self.export.setEnabled(False)
        self.cached_series=[];self.computed=None
        self.export.clicked.connect(self.save_csv)

    def showEvent(self,event):
        super().showEvent(event)
        self.prepare_inputs()

    def pending(self,*_):
        self.export.setEnabled(False)
        self.info.setText('설정 변경 · 비교 연산을 눌러 결과를 갱신하세요.' if self.computed else '조건을 설정하고 비교 연산을 누르세요.')

    def prepare_inputs(self):
        grid=self.grid_source()
        data=self.plate_source() or {}
        if grid is self.grid and data==getattr(self,'_current_data',None):return
        self._current_data=data
        points=[(p['id'],p['id']) for p in data.get('plates',[])]
        replace_choices(self.plate,points)
        self.calculate.setEnabled(grid is not None and bool(points))
        self.grid=grid;self.computed=None;self.results={}
        self.draw_plate();self.draw_rates()
        self.auto_angle=None;self.angle_note=''
        with QSignalBlocker(self.angle),QSignalBlocker(self.periods):
            self.angle.setValue(0)
            if grid is not None:
                self.periods.bind(grid.dates)
                try:self.auto_angle,self.angle_note=mean_angle(grid)
                except (OSError,ValueError,KeyError) as exc:self.angle_note=str(exc)
                self.angle.setValue(self.auto_angle or 0)
        self.angle.setEnabled(self.auto_angle is None)
        self.pending()

    def refresh(self,*_):
        self.prepare_inputs()
        grid = self.grid_source()
        self.results = {}
        data = self.plate_source() or {}
        try:
            if grid is None:
                raise ValueError('공간분석에 LOS 시계열을 불러오세요.')
            if not data.get('plates'):
                raise ValueError('실측값 데이터 입력에서 실측값과 좌표를 저장하세요.')
            angle=self.auto_angle if self.auto_angle is not None else self.angle.value()
            if not angle:
                raise ValueError('정합된 입사각 격자가 없습니다. 이 자료의 평균 입사각을 입력하세요.')
            period=tuple(np.datetime64(w.date().toPython()) for w in (self.start_date,self.end_date))
            if period[0]>=period[1]:
                raise ValueError('종료일을 시작일 다음 날짜로 설정하세요.')
            self.computed=dict(self.periods.config(),alignment=self.alignment.currentData(),angle=angle)
            self.results=paired_series(grid,data,angle,period,self.computed)
            if not self.results:
                raise ValueError('같은 위치에 공통 관측기간이 있는 실측값 데이터가 없습니다. 좌표와 날짜를 확인하세요.')
            self.tabs.setTabText(1,QUANTITIES[self.computed['quantity']]+' · RMSE')
            origin=self.angle_note if self.auto_angle is not None else '입력한 평균 입사각'
            self.info.setText(f'{origin} {angle:.4f}° · 수평 이동 0 가정 · 수직 = LOS / cos(평균 입사각) · 침하 + · 비교 가능 {len(self.results)}/{len(data["plates"])}개소')
        except (OSError,ValueError,KeyError,TypeError) as exc:
            self.info.setText(str(exc))
        if self.results:replace_choices(self.plate,[(k,k) for k in self.results])
        self.export.setEnabled(bool(self.results))
        self.draw_plate()
        self.draw_rates()

    def draw_plate(self,*_):
        fig=self.figures[0]
        fig.clear()
        upper,lower=fig.subplots(2,1,sharex=True)
        item=self.results.get(self.plate.currentData())
        rows=[]
        if item:
            cfg=self.computed;align=cfg['alignment']
            sl,sg=Series(item['dates'],item['raw_los']),Series(item['pdays'],item['raw_ground'])
            factor=math.cos(math.radians(cfg['angle']))
            start,end=item['start'],item['end']
            if align=='actual':
                x=item['dates'];px=item['pdays']
                y=item['raw_los'];py=item['raw_ground']
                note='실제 관측일 · 각 자료의 원래 기준'
            else:
                if align=='satellite':x=item['dates'][(item['dates']>=start)&(item['dates']<=end)]
                else:
                    x=sample_dates(start,end,align)
                px=x
                ground_aligned, los_aligned=aligned_pair(sg,sl,x,cfg['gap'])
                y=los_aligned.values-sl.at(start,cfg['gap'])
                py=ground_aligned.values-sg.at(start,cfg['gap'])
                note='공통 기준일 '+str(start)
            shown=[]
            for axis,ds,vs,label in ((upper,x,y,'원본 LOS'),(lower,x,y/factor,'수직 환산'),(lower,px,py,'실측값 데이터')):
                mask=(ds>=start)&(ds<=end)
                axis.plot(ds[mask],vs[mask],'.-',label=label)
                shown.append(dict(zip(ds[mask],vs[mask])))
            self.cached_series=shown
            upper.set_title(f"행 {item['row']} · 열 {item['col']} · {note}",**FONT)
            upper.set_xlim(item['start'],item['end'])
            for axis in (upper,lower):
                axis.set_ylabel('누적변위 (mm)',**FONT);axis.legend(prop=FONT);axis.grid(alpha=.25)
            rows=[(str(day),*(fmt(seq.get(day,np.nan)) for seq in shown)) for day in sorted(set().union(*shown))]
        self.fill(self.series_table,['날짜','LOS (mm)','수직 (mm)','실측 (mm)'],rows)
        from .analysis_captions import localize_figure
        localize_figure(fig)
        self.canvases[0].draw_idle()

    def draw_rates(self):
        cfg=self.computed or {};unit='cm/100일' if cfg.get('quantity','rate') in ('rate','ols') else 'mm'
        by_year=defaultdict(list)
        for item in self.results.values():
            for year,rates in item['years'].items():
                by_year[year].append(rates)
        years=sorted(by_year)
        annual=[]
        for year in years:
            a,b=np.array(by_year[year]).T
            rmse,mae,bias=errors(by_year[year])
            annual.append([year,len(a),fmt(a.mean()),fmt(b.mean()),fmt(bias),fmt(rmse),fmt(mae),fmt(correlation(rankdata(a),rankdata(b)))])
        self.fill(self.year_table,['집계 구간','쌍','실측값 데이터 평균','수직 평균','편향','RMSE','MAE','Spearman ρ'],annual)
        all_pairs=[v for year in years for v in by_year[year]]
        site_r=[]
        for item in self.results.values():
            if len(item['years'])>=2:
                a,b=np.array(list(item['years'].values())).T
                r=correlation(a,b)
                if np.isfinite(r):
                    site_r.append(r)
        if all_pairs:
            a,b=np.asarray(all_pairs).T
            relative=100*(a-b).mean()/a.mean() if abs(a.mean())>1e-12 else np.nan
            median_r=np.median(site_r) if site_r else np.nan
            self.annual_note.setText(f'전체 평균 대비 편향 {fmt(relative)}% · 지점별 Pearson r 중앙값 {fmt(median_r)} ({len(site_r)}개소) · 단위 {unit}')
        else:
            self.annual_note.setText('선택한 구간을 두 자료가 모두 포함해야 합니다.')
        fig=self.figures[1];fig.clear()
        trend,scatter=fig.subplots(2,1)
        pairs=[pair for y in years for pair in by_year[y]]
        if years:
            a,b=np.array([np.mean(by_year[y],axis=0) for y in years]).T
            trend.plot(years,a,'o-',label='실측값 데이터')
            trend.plot(years,b,'s-',label='수직 환산')
            trend.legend(prop=FONT)
            trend.set_ylabel(f'평균 ({unit})',**FONT)
        trend.set_title(QUANTITIES.get(cfg.get('quantity'),'집계 결과'),**FONT)
        if pairs:
            a,b=np.array(pairs).T
            scatter.scatter(a,b,s=15)
            limits=[min(a.min(),b.min()),max(a.max(),b.max())]
            scatter.plot(limits,limits,'--',color='gray')
            rmse,mae,bias=errors(pairs)
            scatter.set_title(f'n={len(a)} · RMSE {fmt(rmse)} · MAE {fmt(mae)}\n편향(실측-수직) {fmt(bias)} · Pearson r {fmt(correlation(a,b))}',fontsize=9,**FONT)
        else:
            scatter.text(.5,.5,'공통 기간의 유효 자료가 없습니다.',transform=scatter.transAxes,ha='center',**FONT)
        scatter.set_xlabel(f'실측값 데이터 ({unit})',**FONT)
        scatter.set_ylabel(f'수직 환산 ({unit})',**FONT)
        from .analysis_captions import localize_figure
        localize_figure(fig)
        self.canvases[1].draw_idle()


    @staticmethod
    def fill(table,headers,rows):
        table.setColumnCount(len(headers))
        from ..input.language import active_language,ROLE
        language=active_language()
        titles=[language.text(header) for header in headers] if language else headers
        table.setHorizontalHeaderLabels(titles)
        for index,(header,title) in enumerate(zip(headers,titles)):
            table.horizontalHeaderItem(index).setData(ROLE,[header,title])
        table.setRowCount(len(rows))
        model=table.model()
        # Keep Qt's row/column notifications intact. Publish the values as one
        # rectangle so auto-sized headers measure the finished table only once.
        with QSignalBlocker(model):
            for i,row in enumerate(rows):
                for j,value in enumerate(row):
                    table.setItem(i,j,QTableWidgetItem(str(value)))
        if rows and headers:
            model.dataChanged.emit(model.index(0,0),model.index(len(rows)-1,len(headers)-1),[])

    def save_csv(self):
        from .agent_files import save_data_file
        import csv
        path,_=save_data_file(self,'실측·InSAR 비교 CSV 저장','plate-insar-rates.csv','CSV (*.csv)')
        if path:
            try:
                with open(path,'w',encoding='utf-8-sig',newline='') as stream:
                    writer=csv.writer(stream)
                    if self.tabs.currentIndex()==0:
                        pid=self.plate.currentData()
                        item=self.results[pid]
                        writer.writerow(['실측값 데이터','날짜','자료','하향 + (mm)','시계열 정렬','평균 입사각(도)'])
                        for seq,label in zip(self.cached_series,('LOS','수직환산','실측값 데이터')):
                            for day,val in seq.items():
                                if np.isfinite(val):writer.writerow([pid,str(day),label,val,self.computed['alignment'],self.computed['angle']])
                        return
                    cfg=self.computed
                    unit='cm/100일' if cfg['quantity'] in ('ols','rate') else 'mm'
                    writer.writerow(['실측값 데이터','집계 단위','분석값','기준일','시작일','종료일',f'실측({unit})',f'수직({unit})','실측−수직','평균 입사각(도)'])
                    for pid,item in self.results.items():
                        for period,(a,b) in item['years'].items():
                            writer.writerow([pid,cfg['unit'],cfg['quantity'],cfg['start'],*item['ranges'][period],a,b,a-b,cfg['angle']])
            except OSError as exc:
                self.info.setText(str(exc))
