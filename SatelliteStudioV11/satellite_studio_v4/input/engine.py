import os,json,sys,uuid
from pathlib import Path
from datetime import datetime,timezone
from PySide6.QtCore import QObject,QProcess,QProcessEnvironment,Signal
from satellite_studio_v4.core.engine import engine_env,external_dll_search
from .products import batch_check

def resources():
    return Path(sys._MEIPASS) if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2]

class Engine(QObject):
    message=Signal(str)
    finished=Signal(object)
    def __init__(self,parent=None):
        super().__init__(parent);self.process=QProcess(self);self.active=False;self.cancelled=False;self.log=None
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.output);self.process.finished.connect(self.complete);self.process.errorOccurred.connect(self.error)
    def start(self,products,python,dem,root,aoi,prepare_only=False,corrections=None,dem_error=False):
        if self.active:raise ValueError('이미 분석 중입니다.')
        check=batch_check(products)
        if check['kind']!='GUNW' or not check['time_series_ready']:raise ValueError('연결된 3개 이상의 관측 날짜가 필요합니다.')
        corrections=list(corrections or [])
        if set(corrections)-{'ionosphere','troposphere','tides'}:raise ValueError('알 수 없는 보정 항목입니다.')
        if dem_error and len(check['dates'])<6:raise ValueError('DEM 잔차 추정은 관측 날짜 6개 이상이 필요합니다.')
        if not Path(python).is_file():raise ValueError('MintPy Python 실행 파일을 선택하세요.')
        if not Path(dem).is_file():raise ValueError('실제 DEM 파일이 필요합니다. GUNW는 DEM이 아닙니다.')
        if not aoi:raise ValueError('OSM 지도에서 분석 구역을 선택하세요.')
        import rasterio
        from pyproj import Transformer
        with rasterio.open(dem) as d:
            if d.crs is None:raise ValueError('DEM에 좌표계가 없습니다.')
            w,s,e,n=Transformer.from_crs(4326,d.crs,always_xy=True).transform_bounds(*aoi,densify_pts=21)
            if not (d.bounds.left<=w and d.bounds.right>=e and d.bounds.bottom<=s and d.bounds.top>=n):raise ValueError('DEM이 선택 영역 전체를 덮지 않습니다. 영역을 줄이거나 DEM을 변경하세요.')
        self.folder=Path(root)/('nisar_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]);self.folder.mkdir(parents=True)
        self.request=dict(version='2.0.0',kind='GUNW',inputs=[p.record() for p in products],dem=str(Path(dem).resolve()),
            dem_vertical_datum='ellipsoid; declared by user',aoi_wgs84=aoi,prepare_only=prepare_only,
            loader_commit='9e0d46b2593483ba89452102efd21c1575662190',frequency='A',polarization='HH',
            loader_changes=['MintPy PR 1519 azimuth convention', 'optional ionosphere layer'],
            corrections=corrections,dem_error=bool(dem_error),
            correction_policy='Native GUNW: subtract ionosphere/troposphere; add NISAR reference-minus-secondary SET screen. Selected: '+(','.join(corrections) or 'none')+'; DEM residual='+str(bool(dem_error)),
            state='running',started=datetime.now(timezone.utc).isoformat(),engine=str(Path(python).resolve()))
        layer=next(l for l in products[0].layers if l.path.endswith('/unwrappedPhase'))
        self.request['polarization']=layer.path.split('/')[-2]
        self.request['frequency']=next(part[-1] for part in layer.path.split('/') if part.startswith('frequency'))
        self.manifest=self.folder/'request.json';self.manifest.write_text(json.dumps(self.request,ensure_ascii=False,indent=2),encoding='utf-8')
        self.log=(self.folder/'engine.log').open('w',encoding='utf-8',buffering=1)
        env=QProcessEnvironment()
        for k,v in engine_env(Path(python)).items():env.insert(k,str(v))
        env.insert('PYTHONUTF8','1');self.process.setProcessEnvironment(env);self.process.setWorkingDirectory(str(self.folder))
        self.active=True;self.cancelled=False
        with external_dll_search():
            self.process.start(str(python),['-u',str(resources()/'docs'/'nisar_engine.py'),str(self.manifest)])
            self.process.waitForStarted(5000)
    def output(self):
        value=bytes(self.process.readAllStandardOutput()).decode('utf-8','replace')
        if self.log:self.log.write(value)
        self.message.emit(value)
    def error(self,error):
        if error==QProcess.ProcessError.FailedToStart:self.complete(-1,QProcess.ExitStatus.CrashExit)
    def complete(self,code,status):
        if not self.active:return
        self.output();self.active=False
        if self.log:self.log.close();self.log=None
        self.request.update(state='cancelled' if self.cancelled else 'completed' if code==0 else 'failed',exit_code=code,finished=datetime.now(timezone.utc).isoformat())
        self.manifest.write_text(json.dumps(self.request,ensure_ascii=False,indent=2),encoding='utf-8')
        self.finished.emit(dict(code=code,cancelled=self.cancelled,folder=str(self.folder)))
    def cancel(self):
        if self.active:self.cancelled=True;self.process.kill()
