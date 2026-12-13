import json
from pathlib import Path
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QTabWidget, QPlainTextEdit, QPushButton, QFileDialog, QMessageBox, QWidget, QComboBox


class DataCheckDialog(QDialog):
    def __init__(self, report, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Data Check Report')
        self.resize(1000, 730)
        layout = QVBoxLayout(self)
        status='READY TO VALIDATE' if report['status']=='READY' else report['status']
        headline = QLabel(f"{status} · {report['count']} pairs · {len(report['dates'])} acquisition dates")
        headline.setStyleSheet('font-size: 22px; font-weight: bold;')
        layout.addWidget(headline)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        def tab(name, text):
            box = QPlainTextEdit()
            box.setReadOnly(True)
            box.setPlainText(text)
            tabs.addTab(box, name)
        tab('Actual MintPy Validation',json.dumps(report['engine_validation'],indent=2) if 'engine_validation' in report else 'NOT RUN')
        actions = '\n\n'.join(f"{m['severity']}: {m['message']}\nBasis: {m.get('basis','Studio observation')}\nFile: {m['file']}\nNext step: {m['action']}" for m in report['messages'])
        tab('Summary & Actions', f"Input: {report['root']}\n\nCompatibility: {report.get('compatibility', 'UNKNOWN')}\nAnalysis support: {report.get('analysis_support', 'UNKNOWN')}\n\nSelected area: {report.get('area_check', 'No saved area')}\n\n{report['verification_scope']}\n\nGrid: {report['grid']['status']}\n{report['grid']['reason']}\n\n" + (actions or 'No blocking issues found in the checks performed.'))
        detected_page = QWidget()
        detected_layout = QVBoxLayout(detected_page)
        detected = report.get('detected_data', [])
        counts = {}
        for item in detected: counts[item['format']] = counts.get(item['format'], 0) + 1
        summary = QLabel('Detected products: ' + '; '.join(f'{kind}: {count}' for kind,count in counts.items()))
        summary.setWordWrap(True)
        detected_layout.addWidget(summary)
        selector = QComboBox()
        selector.setMinimumContentsLength(45)
        selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for item in detected: selector.addItem(f"{item['format']} | {Path(item['path']).name}")
        detected_layout.addWidget(selector)
        details = QPlainTextEdit(); details.setReadOnly(True); detected_layout.addWidget(details)
        def show_product(index):
            if index < 0: return
            item = detected[index]
            details.setPlainText(f"File: {item['path']}\nData type: {item['format']}\nProcessing stage: {item['stage']}\nIdentification evidence level: {item['confidence']}\nAnalysis support: {item['analysis_support']}\n\nEvidence:\n" + '\n'.join(item['evidence']) + '\n\nFull inspection details:\n' + json.dumps(item, indent=2))
        selector.currentIndexChanged.connect(show_product)
        if detected: show_product(0)
        tabs.addTab(detected_page, 'Detected Data')
        tab('Observation Groups', '\n\n'.join(f"Group {i+1}: {g['identity']}\nPairs: {g['pair_count']}\n" + '\n'.join(f"{key.replace('_', ' ').title()}: {value}" for key, value in g['evidence'].items()) for i, g in enumerate(report['groups'])))
        def network_text(group):
            n = group['network']
            return (f"Group: {group['identity']}\nStatus: {n['status']}\nAcquisition dates: {n['acquisition_count']}\n"
                    f"Unique interferogram pairs: {n['unique_pair_count']}\nConnected components: {n['component_count']}\n"
                    f"Time between paired acquisitions: {n['temporal_baseline_days']['min']}–{n['temporal_baseline_days']['max']} days\n"
                    f"{n['scope']}\n\n" + (f"Active (not excluded) pair network: {group['active_network']['status']}, {group['active_network']['pair_count']} pairs, {group['active_network']['component_count']} components\n" if group.get('active_network') else '') + '\n\n'.join(f"{m['message']}\nFile: {m['file']}\nNext step: {m['action']}" for m in n['messages']) +
                    '\n\nDates in each connected component:\n' + '\n\n'.join(', '.join(c) for c in n['components']))
        tab('Condition Comparison', '\n\n'.join(f"Group: {g['identity']}\n" + '\n'.join(f"{key.replace('_',' ').title()}: {value['status']} — {', '.join(value['values'])}" for key,value in g.get('conditions', {}).items()) for g in report['groups']))
        tab('Date Network', '\n\n'.join(network_text(g) for g in report['groups']))
        tab('Spatial Grid', json.dumps(report['grid'], indent=2))
        tab('Raster Details', json.dumps(report['rasters'], indent=2))
        save = QPushButton('Save Full Report (JSON)')
        def export():
            path, _ = QFileDialog.getSaveFileName(self, 'Save Data Check Report', 'data_check_report.json', 'JSON (*.json)')
            if path:
                try:
                    target = Path(path).resolve()
                    source = Path(report['root']).resolve()
                    if target == source or source in target.parents:
                        raise ValueError('Save the report outside the original input folder.')
                    target.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(self, 'Report could not be saved', str(exc))
        save.clicked.connect(export)
        layout.addWidget(save)
