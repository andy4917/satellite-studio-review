"""Opt-in real ASF query + controlled queue test. Never downloads satellite products."""
import io,json,time,threading,zipfile,hashlib
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from PySide6.QtCore import QTimer,QSettings,QDate
from PySide6.QtGui import QPalette,QColor
from . import asf_provider
from .window import PlatformWindow

def start(app,output):
    out=Path(output).resolve();out.mkdir(parents=True,exist_ok=True)
    palette=app.palette()
    palette.setColor(QPalette.ColorRole.AlternateBase,QColor('#292929'))
    app.setPalette(palette)
    window=PlatformWindow(state=QSettings(str(out/'test.ini'),QSettings.Format.IniFormat))
    window.create_project('Guided runtime '+str(time.time_ns()),str(out));window.show_research();window.show()
    r=window.insar.research;n=r.native;r.tabs.setCurrentWidget(n.map_page);app.guided_check=window
    n.area.setText('126.65,37.58');n.start.setDate(QDate(2025,1,1));n.end.setDate(QDate(2025,3,1));n.track.setText('127');n.direction.setCurrentText('ASCENDING')
    body=io.BytesIO()
    with zipfile.ZipFile(body,'w') as z:z.writestr('TEST-ONLY.txt',b'Runtime test data. '*120000)
    payload=body.getvalue()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200);self.send_header('Content-Type','application/zip');self.send_header('Content-Length',str(len(payload)));self.end_headers()
            try:
                for i in range(0,len(payload),65536):self.wfile.write(payload[i:i+65536]);time.sleep(.05)
            except (BrokenPipeError,ConnectionResetError):pass
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
    original_check=asf_provider.safe_download_url
    def test_url(url):
        if url.startswith(f'http://127.0.0.1:{server.server_port}/'):return url
        return original_check(url)
    asf_provider.safe_download_url=test_url
    n.download_requested.disconnect(r.queue_catalog)
    evidence={};state={'phase':0};started=time.monotonic()
    def controlled_download(tasks):
        ids={t['product_id'] for t in tasks}
        evidence['stack_selection_exact']=ids==state['expected_ids']
        if state.get('subset_probe'):return
        evidence['direct_download_without_pair_limits']=n.network is None and not n.days.text() and not n.metres.text()
        r.queue_catalog([dict(catalog_url=f'http://127.0.0.1:{server.server_port}/{i}.zip',name='runtime-test-source.zip',product_id='TEST-'+str(i),file_kind='zip',md5=hashlib.md5(payload).hexdigest()) for i in range(2)])
    n.download_requested.connect(controlled_download)
    def finish(code):
        timer.stop();asf_provider.safe_download_url=original_check
        (out/'checks.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        if code:
            (out/'failure.json').write_text(json.dumps(dict(status=n.status.text(),records=r.records),indent=2),encoding='utf-8')
        window.insar.viewer.terrain.shutdown();r.shutdown();QTimer.singleShot(500,lambda:app.exit(code))
    def tick():
        phase=state['phase']
        if phase==0 and not n.busy and n.search_result:
            evidence['native_search']=len(n.search_result['features'])>0
            window.grab().save(str(out/'native-results.png'));n.results.topLevelItem(0).setSelected(True);n.find_stack();state['phase']=1
        elif phase==1 and not n.busy and n.stack_result:
            evidence['asf_baseline_stack']=len(n.stack_result['features'])>1
            n.stack_table.clearSelection();app.processEvents()
            evidence['download_disabled_without_selection']=not n.stack_download_button.isEnabled()
            evidence['light_alternating_rows']=all(n.stack_table.palette().color(g,QPalette.ColorRole.AlternateBase).lightness()>200 for g in (QPalette.ColorGroup.Active,QPalette.ColorGroup.Inactive,QPalette.ColorGroup.Disabled))
            window.grab().save(str(out/'compatible-light-rows.png'))
            n.stack_table.topLevelItem(0).setSelected(True)
            state['subset_probe']=True;state['expected_ids']={asf_provider.identity(n.stack_result['features'][0])}
            n.stack_download_button.click();evidence['subset_download_exact']=evidence['stack_selection_exact']
            n.stack_table.selectAll();state['subset_probe']=False
            state['expected_ids']={asf_provider.identity(f) for f in n.stack_result['features']}
            n.stack_download_button.click();state['phase']=3
        elif phase==3 and r.records and r.records[0]['status']=='Downloading':
            row=r.rows[r.records[0]['id']];row.setSelected(True);r.pause_selected();state['paused_at']=time.monotonic();state['phase']=4
            evidence['queued_and_live']=r.records[1]['status']=='Queued'
        elif phase==4 and time.monotonic()-state['paused_at']>.6:
            evidence['pause']=r.requests[r.records[0]['id']].isPaused();r.resume_selected();state['phase']=5
        elif phase==5 and len(r.records)==2 and all(x['status']=='Complete' for x in r.records):
            r.refresh_button.click();r.tabs.setCurrentWidget(r.downloads_page)
            evidence['verified_downloads']=all(Path(x['path']).read_bytes()==payload for x in r.records)
            evidence['no_overwrite']=len({x['path'] for x in r.records})==2
            evidence['manual_refresh']='✓' in r.refresh_button.text()
            window.grab().save(str(out/'downloads.png'));window.resize(1080,740);r.tabs.setCurrentWidget(n)
            n.pair_toggle.setChecked(True);n.days.setText('36');n.metres.setText('200');n.channel.setCurrentText('VV');n.build_pairs(False);state['phase']=6
        elif phase==6 and not n.busy and n.network:
            evidence['optional_pair_network']=len(n.network['pairs'])>0 and len(n.network['components'])==1
            window.grab().save(str(out/'native-pairs.png'));n.pages.setCurrentWidget(n.stack_page);n.pair_toggle.setChecked(False);n.stack_table.clearSelection()
            state['phase']=7;state['compact_at']=time.monotonic()
        elif phase==7 and time.monotonic()-state['compact_at']>.5:
            window.grab().save(str(out/'native-compact.png'));finish(0 if all(evidence.values()) else 1)
        if time.monotonic()-started>110:evidence['timeout']=True;finish(1)
    timer=QTimer(window);timer.timeout.connect(tick);timer.start(100);n.search()
