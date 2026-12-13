"""Exercise three UI languages without touching user projects or running MintPy."""
from pathlib import Path
import json
import re
import sys
import time
import traceback


def start(app, window, out):
    from PySide6.QtCore import Qt,QModelIndex
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (QWidget, QLabel, QComboBox, QTabWidget,
                                  QPlainTextEdit, QSpinBox, QDoubleSpinBox, QAbstractItemView, QProgressBar,
                                  QAbstractButton, QLineEdit, QGroupBox, QMenu, QFileDialog)
    from shiboken6 import isValid
    from satellite_studio_v4.input.language import native,set_label_text
    from satellite_studio_v4.platform.project import Project
    from .workflow import STEPS
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    import faulthandler
    fault_log=(out/'fault.log').open('w');faulthandler.enable(file=fault_log,all_threads=False)
    checks = []; errors = []; inventory = []; originals = {}
    old_hook = sys.excepthook
    sys.excepthook = lambda *args: errors.append(''.join(traceback.format_exception(*args)))

    def events(seconds=.02):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents(); time.sleep(.002)
        if errors: raise AssertionError(errors)

    def collect(code, page):
        rows = []
        for obj in [window, *window.findChildren(QWidget), *window.findChildren(QAction)]:
            if not isValid(obj): continue
            for method in ('text','title','windowTitle','toolTip','placeholderText','format',
                           'prefix','suffix','specialValueText'):
                if not hasattr(obj, method): continue
                if method=='title' and not isinstance(obj,(QGroupBox,QMenu)):continue
                if method=='format' and not isinstance(obj,QProgressBar):continue
                if method in ('prefix','suffix','specialValueText') and not isinstance(obj,(QSpinBox,QDoubleSpinBox)):continue
                if method=='text' and not isinstance(obj,(QLabel,QAbstractButton,QLineEdit,QAction,QSpinBox,QDoubleSpinBox)):continue
                try: value = native(obj, method)
                except TypeError: continue
                if isinstance(value,str) and value.strip():
                    rows.append(dict(type=type(obj).__name__,name=obj.objectName(),property=method,text=value))
            if isinstance(obj,QComboBox):
                for i in range(obj.count()):
                    rows.append(dict(type='choice',name=obj.objectName(),property=str(i),text=native(obj,'itemText',i)))
            if isinstance(obj,QAbstractItemView):
                model=obj.model()
                if model is not None:
                    # File names and OS-supplied file metadata are external data.
                    if 'FileSystem' in model.metaObject().className():continue
                    try:columns=model.columnCount()
                    except TypeError:columns=1
                    for ri in range(min(300,model.rowCount())):
                        for ci in range(columns):
                            value=model.index(ri,ci).data(Qt.DisplayRole)
                            if isinstance(value,str):rows.append(dict(type='model',name=obj.objectName(),property=str((ri,ci)),text=value))
            if isinstance(obj,QTabWidget):
                for i in range(obj.count()):
                    rows.append(dict(type='tab',name=obj.objectName(),property=str(i),text=native(obj,'tabText',i)))
        inventory.append(dict(language=code,page=page,rows=rows))
        return rows

    try:
        assert not app.testAttribute(Qt.AA_DontUseNativeDialogs)
        for code in ('en','ja','ko'):
            window.language.set_language(code);events(.05)
            assert not app.testAttribute(Qt.AA_DontUseNativeDialogs)
            collect(code,'start');window.grab().save(str(out/(code+'-start.png')))
        project = Project.create(out/'project', 'Language verification', 'insar')
        window.bind(project); window.resize(1700,1050)
        assert not app.testAttribute(Qt.AA_DontUseNativeDialogs)
        checks.append('application_and_workspace_allow_windows_native_file_dialogs')
        w = window.insar
        w.viewer.v2_map.canvas.set_basemap(False) if hasattr(w.viewer.v2_map.canvas,'set_basemap') else None
        events(.2)
        baseline = 'MintPy raw log\nreference_date = 20150110\n입력 파일: 원본.h5\n'
        w.log.setPlainText(baseline)
        log_revision = w.log.document().revision()
        settings = (w.reference_date.currentData(),w.extra_cfg.toPlainText(),w.endstep.currentData(),w.memory.value())
        appended = QPlainTextEdit(window); appended.setReadOnly(True)
        appended.appendPlainText('Reading inputs: 원본.h5'); appended.appendPlainText('Done')
        appended_revision = appended.document().revision(); appended_value = native(appended,'toPlainText')
        combo_events=[]; w.reference_date.currentIndexChanged.connect(lambda *_:combo_events.append('index'))
        w.reference_date.currentTextChanged.connect(lambda *_:combo_events.append('text'))
        for code, help_menu, agent_name in (
            ('en', '&Help', 'AI Agent Disconnected'),
            ('ja', 'ヘルプ(&H)', 'AIエージェント未接続'),
            ('ko', '도움말(&H)', 'AI 에이전트 미연결'),
        ):
            window.resize(1366, 768)
            window.language.set_language(code)
            events(.65)
            assert native(window.menuBar().actions()[-1], 'text') == help_menu
            engine_badge = window.engine_connection_badge
            agent_badge = window.agent_connection_badge
            assert engine_badge.accessibleName() in native(engine_badge, 'text')
            assert native(engine_badge, 'toolTip').startswith(engine_badge.accessibleName())
            assert native(agent_badge, 'text') == '● ' + agent_name
            assert agent_badge.accessibleName() == agent_name
            for badge in (engine_badge, agent_badge):
                assert badge.visibleRegion().boundingRect().width() >= badge.sizeHint().width(), (
                    code, badge.objectName(), badge.visibleRegion().boundingRect(), badge.sizeHint())
        checks.append('menu_and_connection_badges_after_timer_at_1366x768')
        window.resize(1700,1050)
        for cycle, code in enumerate(('en','ja','ko','en','ja','ko')):
            window.language.set_language(code); events()
            assert not app.testAttribute(Qt.AA_DontUseNativeDialogs)
            for key,_ in STEPS:
                w.v4_go(key); events()
                collect(code,key)
                if cycle < 3: window.grab().save(str(out/(code+'-'+key+'.png')))
            assert native(w.log,'toPlainText') == baseline
            assert w.log.document().revision() == log_revision
            assert native(appended,'toPlainText') == appended_value
            assert appended.document().revision() == appended_revision
            assert settings == (w.reference_date.currentData(),w.extra_cfg.toPlainText(),w.endstep.currentData(),w.memory.value())
        assert not combo_events, combo_events
        checks.append('six_language_switches_preserve_logs_parameters_and_reference_date_signals')
        # Every spatial method constructs a different parameter panel.
        for code in ('en','ja','ko'):
            window.language.set_language(code); w.v4_go('spatial')
            for index in range(w.spatial.method.count()):
                w.spatial.method.setCurrentIndex(index); window.language.apply(); events()
                collect(code,'moran-'+str(w.spatial.method.currentData()))
                print('METHOD',code,w.spatial.method.currentData(),flush=True)
        checks.append('all_ten_moran_parameter_panels_in_three_languages')
        # Repeated status updates must already be translated before event processing.
        label=QLabel(window)
        for code,source,expected in [('en','데이터 검사 중','Checking data'),('ja','데이터 검사 중','データを確認中'),('ko','Checking data','데이터 검사 중')]:
            window.language.set_language(code)
            for _ in range(30):
                label.setText(source)
                assert native(label,'text')==expected,(code,native(label,'text'))
                events(.002)
                assert native(label,'text')==expected
        checks.append('ninety_dynamic_status_updates_localized_before_paint')
        for code in ('en','ko','en','ko'):
            window.language.set_language(code)
            for source in ('확인된 궤도  ASC · 상승궤도','확인된 궤도  DESC · 하강궤도'):
                set_label_text(w.v4_input.orbit_label,source)
                assert w.v4_input.orbit_label.text()==source
                rendered=native(w.v4_input.orbit_label,'text')
                assert (not re.search('[가-힣]',rendered)) if code=='en' else rendered==source
        w.v4_input.update_state()
        checks.append('detected_orbit_labels_translate_and_retain_canonical_getters')
        status=window.statusBar();status.showMessage('데이터 검사 중')
        window.language.set_language('en');assert status.currentMessage()=='Checking data'
        window.language.set_language('ko');assert status.currentMessage()=='데이터 검사 중'
        status.clearMessage()
        checks.append('status_bar_follows_language_without_restarting_jobs')
        assert not window.language.timer.isActive()
        unchanged=w.log.document().revision(); events(1.1)
        assert w.log.document().revision()==unchanged
        checks.append('no_periodic_translation_or_log_replacement')
        # A manual text change while editing remains literal, including Korean filenames.
        assert w.extra_cfg.toPlainText()==settings[1]
        language_keys=[w.v4_navigation.item(i).data(Qt.UserRole) for i in range(w.v4_navigation.count())]
        assert language_keys==[key for key,_ in STEPS]
        checks.append('navigation_keys_and_engine_configuration_unchanged')
        from satellite_studio_v4.core.data_check_dialog import DataCheckDialog
        from satellite_studio_v4.platform.smooth_map import SmoothAreaDialog
        fixture=dict(status='READY',count=1,dates=['20150110','20150510'],root=str(out),messages=[],
                     verification_scope='Input metadata inspection',groups=[],pairs=['fixture.tif'],
                     grid=dict(status='MATCH',reason='',common_bounds=[135,34,135.01,34.01],
                               reference=dict(crs='EPSG:4326')),
                     rasters=[dict(path='fixture.tif',bounds=[135,34,135.01,34.01],crs='EPSG:4326')])
        # Deliberate Qt-only translation fixture for this offscreen inventory.
        # Production dialogs use the Windows native chooser.
        file_dialog=QFileDialog(window,'Qt translation fixture',str(out));file_dialog.setOption(QFileDialog.DontUseNativeDialog,True)
        dialogs=[DataCheckDialog(fixture,window),SmoothAreaDialog(fixture,parent=window,tiles=False),file_dialog]
        for dialog in dialogs:
            dialog.show()
            for code in ('en','ja','ko','en'):
                window.language.set_language(code);events(.05);collect(code,type(dialog).__name__)
                dialog.grab().save(str(out/(code+'-'+type(dialog).__name__+'.png')))
            dialog.reject();dialog.deleteLater();events()
        assert not app.testAttribute(Qt.AA_DontUseNativeDialogs)
        checks.append('data_check_analysis_area_and_explicit_qt_translation_fixture_in_three_languages')
        import h5py, numpy as np, hashlib
        result=out/'timeseries.h5'
        with h5py.File(result,'w') as f:
            f.create_dataset('timeseries',data=np.arange(3*20*24,dtype=np.float32).reshape(3,20,24)/100000)
            f.create_dataset('date',data=np.array(['20150110','20150323','20150510'],dtype='S8'))
            f.attrs.update(FILE_TYPE='timeseries',UNIT='m',REF_DATE='20150110',EPSG=32653,
                           X_FIRST=520000,Y_FIRST=3810000,X_STEP=20,Y_STEP=-20,LENGTH=20,WIDTH=24)
        digest=hashlib.sha256(result.read_bytes()).hexdigest()
        w.viewer.open_file(str(result));deadline=time.monotonic()+30
        while w.viewer.info is None or w.viewer.data is None or getattr(w.viewer,'v2_pending',0):
            events(.02)
            if time.monotonic()>deadline:raise TimeoutError('Load fixture')
        w.viewer.slider.setValue(2);events(.1)
        frame_index=w.viewer.slider.value()
        for code in ('en','ja','ko','en','ja','ko'):
            window.language.set_language(code);w.v4_go('results');events(.05)
            assert w.viewer.slider.value()==frame_index
            assert Path(w.viewer.info.path)==result
            assert native(w.log,'toPlainText')==baseline
            collect(code,'loaded-results')
            if code in ('en','ja','ko'):window.grab().save(str(out/(code+'-loaded-results.png')))
        assert hashlib.sha256(result.read_bytes()).hexdigest()==digest
        checks.append('loaded_timeseries_date_selection_file_and_log_preserved')
        from .result_products import ResultProducts
        products=window.findChild(ResultProducts)
        preview=out/'preview-fixture.txt';preview_value='원본 결과 내용\nREADY / 입력 자료\n'
        preview.write_text(preview_value,encoding='utf-8');products.open_path(preview)
        for code in ('en','ja','ko'):
            window.language.set_language(code);events()
            assert native(products.text,'toPlainText')==preview_value
        products.open_path(out/'missing-preview.txt')
        for code,prefix in (('en','File display error: '),('ko','파일 표시 오류: ')):
            window.language.set_language(code);events()
            assert native(products.caption,'text').startswith(prefix)
            collect(code,'preview-error')
        checks.append('result_preview_contents_preserved_and_error_caption_translated')
        print('CORE_LOCALE_CHECKS_DONE',flush=True)
        (out/'inventory-before-nisar.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2),encoding='utf-8')
        nisar=Project.create(out/'nisar-project','NISAR verification','insar');nisar.data['module']='nisar';nisar.save()
        print('BIND_NISAR',flush=True)
        window.bind(nisar);events(.1)
        assert not app.testAttribute(Qt.AA_DontUseNativeDialogs)
        print('BOUND_NISAR',flush=True)
        for code in ('en','ja','ko'):
            window.language.set_language(code);events()
            print('NISAR_LANGUAGE',code,flush=True)
            collect(code,'nisar');print('NISAR_COLLECTED',code,flush=True);window.grab().save(str(out/(code+'-nisar.png')))
        checks.append('nisar_workspace_in_three_languages')
    except Exception:
        errors.append(traceback.format_exc())
    finally:
        (out/'inventory.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2),encoding='utf-8')
        # Product names, paths, units, identifiers and raw engine logs are intentionally literal.
        korean_in_english=sorted({r['text'] for frame in inventory if frame['language']=='en'
                                 for r in frame['rows'] if re.search('[가-힣]',r['text'])})
        if korean_in_english:errors.append('Untranslated UI text in English mode: '+repr(korean_in_english))
        korean_in_japanese=sorted({r['text'] for frame in inventory if frame['language']=='ja'
                                  for r in frame['rows'] if re.search('[가-힣]',r['text'])})
        if korean_in_japanese:errors.append('Untranslated UI text in Japanese mode: '+repr(korean_in_japanese))
        from .localization import translate
        candidates={r['text'] for frame in inventory if frame['language']=='ko' for r in frame['rows']
                    if re.search('[a-zA-Z]',r['text']) and not re.search('[가-힣]',r['text'])}
        english_in_korean=sorted(text for text in candidates if re.search('[가-힣]',translate(text,'ko')))
        if english_in_korean:errors.append('Untranslated known UI text in Korean mode: '+repr(english_in_korean))
        (out/'remaining-en.txt').write_text('\n'.join(korean_in_english),encoding='utf-8')
        (out/'report.json').write_text(json.dumps(dict(status='failed' if errors else 'passed',
            checks=checks,errors=errors,frames=len(inventory),remaining_english_mode=korean_in_english,
            remaining_korean_mode=english_in_korean,remaining_japanese_mode=korean_in_japanese),
            ensure_ascii=False,indent=2),encoding='utf-8')
        sys.excepthook=old_hook; app.setProperty('qaFailure',bool(errors));window.close()

