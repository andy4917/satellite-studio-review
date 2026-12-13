"""Opt-in browser/download packaging check; no credentials or scientific downloads."""
import io
import json
import threading
import time
import zipfile
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from PySide6.QtCore import QTimer, QUrl
from .project import Project
from .data_research import DataResearch

def start(app, output):
    out=Path(output).resolve();out.mkdir(parents=True,exist_ok=True)
    project=Project.create(out/('project-'+str(time.time_ns())),'Research runtime check')
    widget=DataResearch();widget.bind_project(project);widget.resize(1350,950);widget.show()
    body=io.BytesIO()
    with zipfile.ZipFile(body,'w') as z:z.writestr('product/metadata.txt','Runtime test only; not satellite data')
    payload=body.getvalue()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200);self.send_header('Content-Type','application/zip')
            self.send_header('Content-Length',str(len(payload)))
            self.send_header('Content-Disposition','attachment; filename="test-product.zip"')
            self.end_headers();self.wfile.write(payload)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    started=time.monotonic();state={'phase':0};evidence={}
    def finish(code):
        timer.stop();widget.shutdown()
        (out/'checks.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        QTimer.singleShot(500,lambda:app.exit(code))
    def page_text(text):
        (out/'vertex-text.txt').write_text(text,encoding='utf-8')
        evidence['sentinel_search_visible']='Sentinel-1' in text and 'Search for a location' in text
        evidence['login_control_visible']='Sign In' in text
        state['phase']=2
        for _ in range(2):
            widget.browser.page().download(QUrl(f'http://127.0.0.1:{server.server_port}/product.zip'),'test-product.zip')
    def expanded_check():
        evidence['expanded_search']=bool(widget.expanded and widget.expanded.active and widget.browser.window() is widget)
        widget.grab().save(str(out/'workspace.png'))
        widget.grab().save(str(out/'expanded-search.png'))
        widget.expanded.restore()
        evidence['search_restored']=widget.browser.window() is widget
        widget.browser.page().runJavaScript('document.body.innerText',page_text)
    def tick():
        if state['phase']==0 and widget.loaded and time.monotonic()-started>18:
            evidence['vertex_connected']=True;state['phase']=1
            evidence['sentinel_preset_url']='SENTINEL-1' in widget.browser.url().toString()
            widget.grab().save(str(out/'vertex.png'))
            widget.expand_search();QTimer.singleShot(500,expanded_check)
        elif state['phase']==2 and len(widget.records)==2 and all(r['status']=='Complete' for r in widget.records):
            evidence['downloads_verified']=all(Path(r['path']).read_bytes()==payload and r.get('sha256') for r in widget.records)
            evidence['duplicate_names_preserved']=len({r['path'] for r in widget.records})==2
            widget.grab().save(str(out/'downloads.png'))
            finish(0 if all(evidence.values()) else 1)
        elif time.monotonic()-started>70:
            evidence['timeout']=widget.connection.text();finish(1)
    timer=QTimer(widget);timer.timeout.connect(tick);timer.start(250)
    widget.connect_vertex()
    # Keep the widget and callbacks alive for the event loop.
    app.research_check=widget
