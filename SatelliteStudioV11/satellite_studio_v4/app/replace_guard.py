"""Explicit consent before replacing native-cell region edits."""
import hashlib
import numpy as np
from PySide6.QtWidgets import QMessageBox


def palette_edit_token(palette):
    model=getattr(palette,'model',None)
    if model is None:return None
    boundary=np.asarray(model.boundary);sectors=np.asarray(model.sectors)
    undo=getattr(model,'undo_stack',[]);redo=getattr(model,'redo_stack',[])
    if not (model.names or np.any(boundary) or np.any(sectors) or undo or redo):return None
    digest=hashlib.sha256()
    for values in (boundary,sectors):digest.update(np.ascontiguousarray(values).tobytes())
    digest.update(repr(sorted(model.names.items())).encode('utf-8'))
    return (id(model),digest.digest(),len(undo),len(redo))


def confirm_palette_replacement(parent,palette,english=False):
    if palette_edit_token(palette) is None:return True
    dialog=QMessageBox(parent)
    dialog.setIcon(QMessageBox.Warning)
    dialog.setWindowTitle('Replace region work?' if english else '기존 구역 작업을 바꾸시겠습니까?')
    dialog.setText('Discard the current regions and edits and load a new InSAR result?' if english
                   else '현재 만들어둔 구역과 편집 내용을 버리고 새 InSAR 결과를 불러오겠습니까?')
    dialog.setInformativeText('Saved analysis results will be kept.' if english else '별도로 저장한 분석 결과는 유지됩니다.')
    keep=dialog.addButton('Keep current work' if english else '기존 작업 유지',QMessageBox.RejectRole)
    replace=dialog.addButton('Discard and load' if english else '버리고 불러오기',QMessageBox.DestructiveRole)
    dialog.setDefaultButton(keep);dialog.setEscapeButton(keep);dialog.exec()
    return dialog.clickedButton() is replace
