"""Protected names remain literal when a whole path or URL is protected later."""
import re
from types import SimpleNamespace

import pytest

from satellite_studio_v4.input.language import Language


@pytest.mark.parametrize('language', ['ko', 'en'])
@pytest.mark.parametrize('text,protected', [
    (r'C:\Sample\Documents\SatelliteStudioV11\Projects\Example_Burst_2021-2023',
     {'Example_Burst_2021-2023'}),
    (r'C:\Research\Result_2020\velocity.h5', {'Result_2020', 'velocity.h5'}),
    ('https://example.test/Result_2020/velocity.h5?download=true', {'Result_2020', 'velocity.h5'}),
    (r'C:\Research\Result_2020\Result_2020\velocity.h5', {'Result_2020', 'velocity.h5'}),
])
def test_nested_protected_payload_is_fully_restored(language, text, protected):
    context = SimpleNamespace(lang=language, protected=protected,
                              en_pattern=re.compile(r'(?!)'), ko_pattern=re.compile(r'(?!)'))
    rendered = Language.render_text(context, text)
    assert rendered == text
    assert '\ue000' not in rendered and '\ue001' not in rendered
