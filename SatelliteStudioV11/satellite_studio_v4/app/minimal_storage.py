"""Project-local snapshots, including previously exported Moran run bundles."""
from PySide6.QtGui import QAction,QKeySequence
from .spatial_store import SpatialStore
import json


class SessionStore(SpatialStore):
    def __init__(self,root,project=None):
        super().__init__(root);self.project=project

    def save_palette_edit(self,title,payload,rid):
        """Keep the survey separate from shareable region definitions.
        Replacing the current edit is the commit point for the two inputs.
        """
        import hashlib
        measurements=payload.get('settlement_state',{})
        raw=json.dumps(measurements,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)
        reference='survey_'+hashlib.sha256(raw.encode('utf8')).hexdigest()[:48]
        if not self._path(reference).exists():
            self.save('draft','실측값 데이터',{'settlement_state':measurements},reference)
        geometry={k:v for k,v in payload.items() if k not in ('settlement_state','selected_region_id','measurements_only','editor_name')}
        if 'palette_state' in geometry:
            geometry['palette_state']={k:v for k,v in geometry['palette_state'].items() if k!='settlement_state'}
        current=dict(geometry,measurement_record=reference,editor_name=payload.get('editor_name',''),selected_region_id=payload.get('selected_region_id') or rid)
        named=rid.startswith('edit_')
        if named:
            header=self.save('regions',title,geometry,rid)
        try:
            latest=self.save('draft','편집 저장',current,'palette_current')
        except Exception:
            if named:self.delete(rid)
            raise
        return header if named else latest

    def records(self):
        records=super().records()
        return records+[header for header,_ in self.saved_moran()]

    def saved_moran(self):
        # Moran's explicit Save already has a durable run bundle. Present that
        # same bundle here instead of creating a second copy or another save path.
        records=[]
        for run in (self.project.data.get('spatial',{}).get('runs',[]) if self.project else []):
            try:
                path=self.project.resolve(run['location']);manifest=json.loads(path.read_text(encoding='utf-8'))
                record_id='saved_moran_'+manifest['id']
                records.append((dict(id=record_id,kind='moran',title=manifest['result']['method'],
                    created=manifest['created'],updated=manifest['created']),path))
            except (OSError,ValueError,KeyError):continue
        return records

    def load(self,record_id):
        if record_id.startswith('saved_moran_'):
            header,path=next((h,p) for h,p in self.saved_moran() if h['id']==record_id)
            from satellite_studio_v4.platform.spatial.storage import open_run
            layer,result,_=open_run(path)
            return header,dict(layer=vars(layer),result=result,map_names={})
        return super().load(record_id)

    def header(self,record_id):
        for header,_ in self.saved_moran():
            if header['id']==record_id:return header
        return super().header(record_id)

    def delete(self,record_id):
        if not record_id.startswith('saved_moran_'):
            return super().delete(record_id)
        matches=[(header,path) for header,path in self.saved_moran() if header['id']==record_id]
        if not matches or self.project is None:
            raise FileNotFoundError('Saved Moran result was not found: '+record_id)
        # Older Moran runs are exported bundles. Remove their project/history
        # registrations, while retaining those exports and every input source.
        paths={path.resolve() for _,path in matches}
        def selected(location):
            try:return self.project.resolve(location).resolve() in paths
            except (OSError,ValueError,KeyError,TypeError):return False
        previous=self.project.data['spatial']
        remaining=[run for run in previous.get('runs',[]) if not selected(run.get('location'))]
        if len(remaining)==len(previous.get('runs',[])):
            raise ValueError('Saved Moran result has no matching project registration.')
        updated=dict(previous,runs=remaining)
        if selected(previous.get('last_run')):
            if remaining:updated['last_run']=remaining[-1]['location']
            else:updated.pop('last_run',None)
        previous_updated=self.project.data.get('updated')
        self.project.data['spatial']=updated
        try:self.project.save()
        except Exception:
            self.project.data['spatial']=previous
            if previous_updated is None:self.project.data.pop('updated',None)
            else:self.project.data['updated']=previous_updated
            raise
        return dict(matches[0][0],removed_files=[],retained_files=sorted(str(path) for path in paths),unregistered_only=True)


def hide_project_save_actions(window):
    for action in window.findChildren(QAction):
        shortcut=action.shortcut().toString()
        text=action.text().replace('&','').strip().lower()
        if (shortcut in ('Ctrl+S','Ctrl+Shift+S','Ctrl+Alt+S') or
            text in ('save','save all','save as…','save as...','저장','모두 저장','전체 저장','다른 이름으로 저장…','다른 이름으로 저장')):
            action.setEnabled(False);action.setVisible(False);action.setShortcut(QKeySequence())
            action.setProperty('v4RemovedSave',True)
    action=window.project_files.save_action
    action.setVisible(False);action.setEnabled(False);action.setShortcut(QKeySequence())
    try:action.triggered.disconnect()
    except RuntimeError:pass
    window.project_files.save_as=lambda:None
