"""V4-only neutral dark surfaces; retain the baseline light theme and data colors."""
import re

# Reference image: main surface #181818, sidebar #1b1b1c, divider #323232.
# Keep each baseline token distinct so light/dark conversion remains reversible.
DARK_COLORS={
    '#0e1b2e':'#181818', '#091424':'#1b1b1c', '#132238':'#212121',
    '#17283e':'#252525', '#182b43':'#2a2a2a', '#203b5a':'#383838',
    '#2c405a':'#323232', '#526e8e':'#656565', '#315b89':'#555555',
    '#3e6c9c':'#626262', '#86abd5':'#b4b4b4', '#e4edf8':'#e7e7e7',
    '#f3f6fc':'#f5f5f5', '#a1b3ca':'#b0b0b0', '#72849d':'#808080',
    '#21405c':'#383838', '#e4f3ff':'#f5f5f5', '#294059':'#323232',
    '#80b9d5':'#b0b0b0', '#a6bcd2':'#b0b0b0',
}

def neutralize(text):
    return re.sub(r'#[0-9a-fA-F]{6}\b',lambda m:DARK_COLORS.get(m[0].lower(),m[0]),text)

def style(text):
    from satellite_studio_v4.platform.presentation import current_theme
    return neutralize(text) if current_theme()=='dark' else text

def apply_list_style(widget,navigation=False):
    from satellite_studio_v4.platform.presentation import theme_color
    template=('QListWidget { background:transparent; border:0; padding:0; outline:0; font-size:13px; }'
        'QListWidget::item { padding:13px 10px; margin:2px 0; border:0; border-left:3px solid transparent; border-radius:0; background:transparent; }'
        'QListWidget::item:selected { background:#203b5a; color:#f3f6fc; border-left:3px solid #86abd5; }'
        'QListWidget::item:hover:!selected { background:#182b43; }'
        if navigation else
        'QListWidget { background:#132238; border:1px solid #2c405a; padding:4px; outline:0; }'
        'QListWidget::item { padding:10px; margin:0; border:1px solid transparent; border-radius:3px; }')
    if not navigation:
        template+=('QListWidget::item:selected { background:#203b5a; color:#e4edf8; border:1px solid #526e8e; }'
                   'QListWidget::item:hover:!selected { background:#182b43; }')
    widget.setStyleSheet(re.sub(r'#[0-9a-fA-F]{6}\b',lambda m:theme_color(m[0]),template))
    widget.setProperty('v4ListStyle','navigation' if navigation else 'cloud')

def install():
    from satellite_studio_v4.platform import presentation as p
    if getattr(p,'_v4_neutral_dark',False):return
    p._v4_neutral_dark=True
    # The compiled baseline reads these public theme tokens at runtime. No
    # native library or V3 installation is rewritten.
    original_light=dict(p.LIGHT_COLORS)
    p.STYLE=neutralize(p.STYLE)
    for old,new in DARK_COLORS.items():
        if old in original_light:p.LIGHT_COLORS[new]=original_light[old]
    original_color=p.theme_color
    def theme_color(value,mode=None):
        result=original_color(value,mode)
        return DARK_COLORS.get(result.lower(),result) if (mode or p.current_theme())=='dark' else result
    p.theme_color=theme_color
