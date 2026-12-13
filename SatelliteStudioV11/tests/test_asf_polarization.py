"""ASF matches catalog polarization modes exactly, including dual-channel SLCs."""
import pytest

from satellite_studio_v4.platform import asf_provider as asf


def feature(product, polarization, scene):
    return {
        'geometry': {'type':'Polygon','coordinates':[[[126,37],[127,37],[127,38],[126,37]]]},
        'properties': dict(sceneName=scene,fileID=scene,processingLevel=product,
                           polarization=polarization,flightDirection='ASCENDING',pathNumber=127,
                           beamModeType='IW',startTime='2026-07-02T09:31:01Z',perpendicularBaseline=0,
                           temporalBaseline=0,burst={'fullBurstID':'127_270858_IW2'}),
    }


def criteria(product, polarization):
    return dict(product=product,polarization=polarization,area='126.638,37.434',
                start='2025-11-05',end='2026-11-05',limit=500)


@pytest.mark.parametrize('product,selection,query', [
    ('SLC','VV','VV,VV+VH'), ('SLC','VH','VH,VV+VH'),
    ('SLC','HH','HH,HH+HV'), ('SLC','HV','HV,HH+HV'),
    ('SLC','VV+VH','VV+VH'), ('SLC','HH+HV','HH+HV'),
    ('BURST','VV','VV'), ('BURST','VH','VH'), ('BURST','HH','HH'), ('BURST','HV','HV'),
    ('BURST','VV+VH','VV,VH'), ('BURST','HH+HV','HH,HV'),
    ('SLC','',None), ('BURST','',None),
])
def test_exact_asf_modes_match_selected_channels(monkeypatch, product, selection, query):
    modes = ('VV+VH','HH+HV','VV','HH') if product=='SLC' else ('VV','VH','HH','HV')
    catalog = [feature(product,mode,mode+'-sample') for mode in modes]

    def exact_asf_api(endpoint, params):
        assert endpoint=='param'
        assert params.get('polarization')==query
        allowed=query.split(',') if query else modes
        return [f for f in catalog if f['properties']['polarization'] in allowed]

    monkeypatch.setattr(asf, 'request_json', exact_asf_api)
    result = asf.search(criteria(product,selection))
    selected = set(selection.split('+')) if selection else set()
    expected = {mode for mode in modes
                if not selected or (selected <= set(mode.split('+')) if product=='SLC' else mode in selected)}
    assert {p['properties']['polarization'] for p in result['features']} == expected
    assert result['filters']['polarization'] == selection


@pytest.mark.parametrize('product,seed_mode,selection,candidates,expected',[
    ('SLC','VV+VH','VV',('VV+VH','VV','VH','HH+HV'), {'VV+VH','VV'}),
    ('SLC','VV+VH','VH',('VV+VH','VV','VH','HH+HV'), {'VV+VH','VH'}),
    ('SLC','VV+VH','VV+VH',('VV+VH','VV','VH'), {'VV+VH'}),
    ('BURST','VV','VV+VH',('VV','VH','HH'), {'VV'}),
    ('BURST','VH','VV+VH',('VV','VH','HH'), {'VH'}),
])
def test_baseline_keeps_the_channel_requested_in_search_and_shared_with_seed(
        monkeypatch,product,seed_mode,selection,candidates,expected):
    catalog = [feature(product,mode,mode+'-sample') for mode in candidates]
    monkeypatch.setattr(asf,'request_json',lambda endpoint,params:catalog)
    result = asf.stack(feature(product,seed_mode,'seed'), criteria(product,selection))
    assert {f['properties']['polarization'] for f in result['features']} == expected
    assert len(result['features']) + len(result['observations']) == len(catalog)
