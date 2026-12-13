import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import pytest
from PySide6.QtWidgets import QApplication,QComboBox
from satellite_studio_v4.analysis.mintpy_settings import (
    PARAMETERS,BY_KEY,parse_config,serialize_config,default_config,MintPySettingsEditor)


def options(text):
    return dict(tuple(s.strip() for s in line.split('=',1)) for line in text.splitlines())


def test_new_defaults_are_explicit_and_distinct():
    cfg=options(default_config())
    assert cfg['mintpy.network.coherenceBased']=='no'
    assert cfg['mintpy.network.minCoherence']=='0'
    assert cfg['mintpy.networkInversion.maskDataset']=='no'
    assert cfg['mintpy.networkInversion.maskThreshold']=='0'
    assert cfg['mintpy.networkInversion.minTempCoh']=='0.2'
    assert cfg['mintpy.networkInversion.weightFunc']=='var'
    assert cfg['mintpy.topographicResidual']=='yes'
    assert cfg['mintpy.deramp']=='no'
    assert cfg['mintpy.unwrapError.method']=='no'


def test_legacy_checkbox_and_explicit_config_precedence():
    values,extras=parse_config('mintpy.deramp = no\nmintpy.topographicResidual = yes',True,.2,existing=True)
    cfg=options(serialize_config(values,extras))
    assert cfg['mintpy.network.coherenceBased']=='yes'
    assert cfg['mintpy.network.minCoherence']=='0.2'
    assert cfg['mintpy.networkInversion.minTempCoh']=='0.7'
    assert cfg['mintpy.networkInversion.maskThreshold']=='0.4'
    values,extras=parse_config('mintpy.network.coherenceBased = no\nmintpy.networkInversion.minTempCoh = 0.2',True,.7,existing=True)
    cfg=options(serialize_config(values,extras))
    assert cfg['mintpy.network.coherenceBased']=='no'
    assert cfg['mintpy.networkInversion.minTempCoh']=='0.2'


def test_unsupported_settings_and_precise_values_survive_roundtrip():
    text='mintpy.deramp = linear_range\nmintpy.deramp.maskFile = C:/custom mask.h5\nmintpy.networkInversion.minTempCoh = 0.234567\nmintpy.reference.yx = 12,91'
    values,extras=parse_config(text,existing=True)
    cfg=options(serialize_config(values,extras))
    for key,value in options(text).items(): assert cfg[key]==value


def test_explicit_auto_is_not_replaced_with_app_defaults():
    text='mintpy.troposphericDelay.method = auto\nmintpy.networkInversion.minTempCoh = auto'
    values,extras=parse_config(text,existing=True)
    cfg=options(serialize_config(values,extras))
    assert cfg['mintpy.troposphericDelay.method']=='auto'
    assert cfg['mintpy.networkInversion.minTempCoh']=='auto'


def test_generated_stage_has_one_explicit_setting_per_key(tmp_path,monkeypatch):
    from satellite_studio_v4.core import workflow
    source=tmp_path/'inputs';source.mkdir()
    pair=source/'test_unw_phase.tif';pair.write_bytes(b'fixture')
    report={'root':str(source),'status':'READY','analysis_support':'ENABLED',
            'fingerprint':'unchanged','pairs':[str(pair)],'geometry':{},'dates':['20180701']}
    monkeypatch.setattr(workflow,'scan',lambda *args,**kwargs:report)
    result=workflow.stage(report,str(tmp_path/'output'),None,4,default_config(),'no')
    text=__import__('pathlib').Path(result['config']).read_text()
    cfg=options(text)
    assert len(text.splitlines())==len(cfg)
    assert cfg['mintpy.network.coherenceBased']=='no'
    assert cfg['mintpy.networkInversion.minTempCoh']=='0.2'


@pytest.mark.parametrize('value',[-1,1.1,float('nan'),float('inf')])
def test_invalid_coherence_rejected(value):
    with pytest.raises(ValueError):BY_KEY['mintpy.networkInversion.minTempCoh'].encode(value)


def test_integer_mode_and_count_validation():
    with pytest.raises(ValueError):BY_KEY['mintpy.deramp'].encode(.5)
    with pytest.raises(ValueError):BY_KEY['mintpy.unwrapError.numSample'].encode(2.5)


def test_widget_values_only_and_old_modes_visible():
    app=QApplication.instance() or QApplication([])
    editor=MintPySettingsEditor()
    editor.set_config('mintpy.deramp = linear_range\nmintpy.networkInversion.minTempCoh = 0.234567',existing=True)
    assert 'mintpy.deramp = linear_range' in editor.legacy_note.text()
    assert editor.rows['mintpy.deramp'].isHidden()
    assert options(editor.toPlainText())['mintpy.networkInversion.minTempCoh']=='0.234567'
    editor.controls['mintpy.networkInversion.minTempCoh'].setValue(.2)
    mode=editor.controls['mintpy.network.coherenceBased']
    assert isinstance(mode,QComboBox) and not mode.isEditable()
    mode.setCurrentText('yes')
    cfg=options(editor.toPlainText())
    assert cfg['mintpy.network.coherenceBased']=='yes'
    assert cfg['mintpy.deramp']=='linear_range'
    assert editor.preview.isReadOnly()
    editor.deleteLater();app.processEvents()


def test_new_zero_thresholds_do_not_replace_existing_defaults_or_values():
    values,extras=parse_config('mintpy.deramp = no',existing=True)
    cfg=options(serialize_config(values,extras))
    assert cfg['mintpy.network.minCoherence']=='0.7'
    assert cfg['mintpy.networkInversion.maskThreshold']=='0.4'
    values,extras=parse_config('mintpy.network.minCoherence = 0.35\nmintpy.networkInversion.maskThreshold = 0.25',existing=True)
    cfg=options(serialize_config(values,extras))
    assert cfg['mintpy.network.minCoherence']=='0.35'
    assert cfg['mintpy.networkInversion.maskThreshold']=='0.25'
