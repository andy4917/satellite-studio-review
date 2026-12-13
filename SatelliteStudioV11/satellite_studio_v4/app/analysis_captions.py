"""Translate analysis captions while preserving identifiers, dates and numeric precision."""
import re
from functools import lru_cache


@lru_cache(maxsize=1)
def _rules():
    import json
    from .interface_locale import locale_directory
    data=json.loads((locale_directory()/'analysis.json').read_text(encoding='utf8'))
    return data['labels'],[(re.compile(pattern),en,ja) for pattern,en,ja in data['formats']]


@lru_cache(maxsize=1)
def _condition_keys():
    return sorted(_rules()[0],key=len,reverse=True)


def render(value,code):
    if code not in ('en','ja'):
        return None
    labels,rules=_rules()
    index=0 if code=='en' else 1
    if value in labels:
        return labels[value][index]
    if not re.search('[가-힣]',value) and not value.startswith('Storage location  '):
        return None
    for pattern,en,ja in rules:
        match=pattern.fullmatch(value)
        if match:
            if pattern.pattern.startswith('실측값 데이터 ') and 'raw' in match.groupdict():
                from .interface_locale import _catalog
                if value in _catalog()[0]:return None
            # A named "raw" field can contain user-entered project/region/point names.
            fields={key:(text if key.startswith('raw') else render(text,code) or text)
                    for key,text in match.groupdict().items()}
            return (en if code=='en' else ja).format(**fields)
    if value.startswith('자료 ') and '  ·  ' in value:
        elements=[]
        for item in value.split('  ·  '):
            key=next((term for term in _condition_keys() if item.startswith(term+' ')),item.partition(' ')[0])
            space=' '
            content=item[len(key):].lstrip()
            custom_region = key == '구역' and not re.fullmatch(r'현재 구역 \(\d+개\)', content)
            shown = content if custom_region else render(content,code) or content
            elements.append((render(key,code) or key)+space+shown)
        return '  ·  '.join(elements)
    if ' · ' in value and '\n' not in value:
        fields=value.split(' · ')
        translated=[render(v,code) or v for v in fields]
        if translated!=fields:return ' · '.join(translated)
    if '\n' in value:
        lines=value.split('\n')
        output=[render(line,code) or line for line in lines]
        if output!=lines:return '\n'.join(output)
    return None


def localize_figure(figure):
    """Localize newly recreated axes as well as existing plots during a switch."""
    from satellite_studio_v4.input.language import active_language
    language = active_language()
    return figure_text(figure, language) if language is not None else False


def figure_text(figure,language):
    """Keep plot data, tick formatters and site IDs untouched."""
    changed=False
    for axis in figure.axes:
        labels=[axis.title,axis.xaxis.label,axis.yaxis.label,*axis.texts]
        legend=axis.get_legend()
        if legend:labels.extend(legend.get_texts())
        for label in labels:
            if getattr(language, 'lang', None) == 'ja':
                if not hasattr(label, '_studio_font'):
                    label._studio_font = label.get_fontfamily()
                families = ['Yu Gothic', *label._studio_font]
                if label.get_fontfamily() != families:
                    label.set_fontfamily(families)
                    changed = True
            elif hasattr(label, '_studio_font'):
                label.set_fontfamily(label._studio_font)
                del label._studio_font
                changed = True
            raw=label.get_text()
            previous=getattr(label,'_studio_locale',None)
            source=previous[0] if previous and raw==previous[1] else raw
            translated=language.text(source)
            if translated!=raw:
                label.set_text(translated)
                changed=True
            label._studio_locale=(source,translated)
    return changed

