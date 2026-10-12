from pathlib import Path
import os
from PySide6.QtGui import QFont, QFontDatabase


def configure_fonts(app):
    font = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts/malgun.ttf'
    if font.is_file():
        QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont('Malgun Gothic', 9))
    import matplotlib
    matplotlib.rcParams['font.family'] = 'Malgun Gothic'
    matplotlib.rcParams['axes.unicode_minus'] = False
    matplotlib.rcParams.update({'figure.facecolor': '#ffffff', 'axes.facecolor': '#ffffff',
                                'axes.edgecolor': '#b8c8db', 'axes.labelcolor': '#294565',
                                'text.color': '#203755', 'xtick.color': '#526b88',
                                'ytick.color': '#526b88', 'grid.color': '#d9e3ef',
                                'axes.titlesize': 11, 'axes.labelsize': 10})
