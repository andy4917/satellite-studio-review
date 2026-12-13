"""Desktop presentation only; no analysis behavior or engine dependencies."""
STYLE = '''
QWidget { background:#f3f6fc; color:#22314d; font-family:"Malgun Gothic"; font-size:12px; }
QWidget#sidebar {background:#192b3c;}
QLabel#brand {background:transparent; color:#ffffff; font-size:19px; font-weight:700; padding:14px 4px;}
QLabel#sidebarCaption {background:transparent; color:#9eb6cd; font-size:11px; padding:4px;}
QListWidget#navigation {background:transparent; border:0; color:#d0dfed; padding:0; outline:0;}
QListWidget#navigation::item {padding:16px 12px; margin:4px 0; border:0; border-radius:7px;}
QListWidget#navigation::item:selected {background:#0866ff; color:white;}
QListWidget#navigation::item:hover:!selected {background:#28435b;}
QWidget#topbar {background:#ffffff; border-bottom:1px solid #dce5f2;}
QLabel#topTitle {background:transparent; color:#172745; font-size:19px; font-weight:700;}
QLabel#engineBadge {background:#edf4ff; color:#205799; border:1px solid #d7e5fb; border-radius:12px; padding:7px 12px;}
QLabel#pageTitle {font-size:23px; font-weight:700; color:#11254b; padding:4px 0 10px 0; background:transparent;}
QLabel#groupTitle {font-size:13px; font-weight:700; color:#25568a; padding:10px 0 4px 0; background:transparent;}
QWidget#card {background:white; border-radius:10px;}
QWidget#card QLabel {background:transparent;}
QPushButton {background:#ffffff; border:1px solid #d6e1ef; border-radius:6px; padding:9px 13px; color:#253d63;}
QPushButton:hover {background:#eef5ff; border-color:#8cb6f6;}
QPushButton:pressed {background:#dceaff;}
QPushButton:disabled {background:#edf1f7; color:#94a3b7; border-color:#e1e7ef;}
QPushButton[role="primary"] {background:#0866ff; color:white; border-color:#0866ff; font-weight:700;}
QPushButton[role="primary"]:hover {background:#0056df;}
QPushButton[role="primary"]:disabled {background:#a9c5ed; border-color:#a9c5ed; color:#f6f9ff;}
QPushButton[role="danger"] {color:#b5424a; background:#fff7f7; border-color:#eed8db;}
QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox {background:white; border:1px solid #d8e3ef; border-radius:5px; padding:6px; selection-background-color:#cde1ff; selection-color:#172745;}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {border-color:#428dff;}
QListWidget {background:white; border:1px solid #dce5f2; border-radius:7px; padding:4px; outline:0;}
QListWidget::item {padding:10px 8px; border-bottom:1px solid #f0f4fa;}
QListWidget::item:selected {background:#e0edff; color:#114b9c; border-radius:4px;}
QTabWidget::pane {border:1px solid #dce5f2; background:white; border-radius:6px;}
QTabBar::tab {background:#eaf1fa; color:#56708e; padding:10px 16px; margin-right:3px; border-top-left-radius:5px; border-top-right-radius:5px;}
QTabBar::tab:selected {background:#0866ff; color:white;}
QProgressBar {background:#e8eff9; border:0; border-radius:5px; min-height:18px; text-align:center; color:#274566;}
QProgressBar::chunk {background:#69a4ff; border-radius:5px;}
QPlainTextEdit#processingLog {background:#1b2b3d; color:#c9dcef; border:0; font-family:Consolas; font-size:11px; padding:10px;}
QScrollArea {border:0; background:transparent;}
QSplitter::handle {background:#dce6f3; width:5px; height:5px;}
QStatusBar {background:#edf2f9; color:#607693; font-size:11px;}
QToolTip {background:#172b43; color:white; border:0; padding:6px;}
'''
