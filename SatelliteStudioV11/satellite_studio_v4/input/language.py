"""Presentation localization over the preserved InSAR and NISAR interfaces.

Widget getters retain canonical values so translating a choice never changes the
scientific parameter sent to an engine. Editable input and product data stay literal.
"""
import re
import time
from weakref import WeakKeyDictionary,ref
from pathlib import Path
from PySide6.QtCore import QObject,QEvent,QTimer,Qt,QTranslator,QLibraryInfo,QLocale,Signal
from PySide6.QtGui import QAction,QActionGroup
from PySide6.QtWidgets import (QApplication,QWidget,QLabel,QAbstractButton,QGroupBox,QMenu,
    QLineEdit,QComboBox,QTabWidget,QTabBar,QListWidgetItem,QTreeWidgetItem,QAbstractItemView,
    QPlainTextEdit,QTextEdit,QProgressBar,QFileDialog,QStatusBar,QSpinBox,QDoubleSpinBox,
    QPushButton,QCheckBox,QRadioButton)
from shiboken6 import isValid
from .locale_catalog import EN_KO,KO_EN

ROLE=int(Qt.ItemDataRole.UserRole)+1792
LITERAL_ROLE=ROLE+2
NATIVE={}
PATCHED=False


def active_language():
    app=QApplication.instance();reference=getattr(app,'_studio_language',None)
    language=reference() if reference else None
    return language if language is not None and isValid(language) else None


def display_text(source):
    language=active_language()
    return language.text(source) if language is not None else source


def set_label_text(label,source):
    """Translate frequent status updates before display, preventing timer flicker."""
    language=active_language()
    if language is None:label.setText(source);return
    rendered=language.text(source)
    label.setProperty('_locale_text',[source,rendered,language.lang,language.revision])
    if native(label,'text')!=rendered:native(label,'setText',rendered)


def native(obj,method,*args):
    for cls in type(obj).__mro__:
        fn=NATIVE.get((cls,method))
        if fn is not None:return fn(obj,*args)
    return getattr(obj,method)(*args)


def write_model_data(model,index,value,role):
    """Notify after Qt finishes the write, so a listener may safely reset the model.

    Emitting from inside QStandardItemModel.setData lets a resetting listener
    delete the native item while Qt is still writing to it.
    """
    from PySide6.QtCore import QModelIndex
    blocked=model.blockSignals(True)
    try:changed=model.setData(index,value,role)
    finally:model.blockSignals(blocked)
    if changed and not blocked and index.isValid():
        current=QModelIndex(index)
        model.dataChanged.emit(current,current,[int(role)])
    return changed


def patch_getters():
    global PATCHED
    if PATCHED:return
    PATCHED=True
    pairs=((QWidget,('windowTitle','toolTip','statusTip','whatsThis')),
           (QLabel,('text',)),(QAbstractButton,('text',)),(QAction,('text','toolTip','statusTip')),
           (QGroupBox,('title',)),(QMenu,('title',)),(QLineEdit,('placeholderText',)),
           (QPlainTextEdit,('placeholderText','toPlainText')),(QTextEdit,('placeholderText','toPlainText','toHtml')),
           (QProgressBar,('format',)),(QSpinBox,('prefix','suffix','specialValueText')),
           (QDoubleSpinBox,('prefix','suffix','specialValueText')))
    for cls,methods in pairs:
        for method in methods:
            original=getattr(cls,method);NATIVE[cls,method]=original
            def getter(obj,fn=original,key=method):
                raw=fn(obj);record=obj.property('_locale_'+key)
                return record[0] if record and raw==record[1] else raw
            setattr(cls,method,getter)
    for cls in (QListWidgetItem,QTreeWidgetItem):
        original=cls.text;NATIVE[cls,'text']=original
        def getter(obj,*args,fn=original):
            raw=fn(obj,*args)
            record=obj.data(*args,ROLE)
            return record[0] if isinstance(record,list) and len(record)==2 and raw==record[1] else raw
        cls.text=getter
    for cls,method in ((QComboBox,'itemText'),(QTabWidget,'tabText'),(QTabBar,'tabText')):
        original=getattr(cls,method);NATIVE[cls,method]=original
        def indexed(obj,index,fn=original,key=method):
            raw=fn(obj,index)
            record=obj.itemData(index,ROLE) if isinstance(obj,QComboBox) else (obj.property('_locale_tabs') or {}).get(str(index))
            return record[0] if record and raw==record[1] else raw
        setattr(cls,method,indexed)
    original=QComboBox.currentText;NATIVE[QComboBox,'currentText']=original
    QComboBox.currentText=lambda obj:obj.itemText(obj.currentIndex()) if obj.currentIndex()>=0 and (not obj.isEditable() or original(obj)==native(obj,'itemText',obj.currentIndex())) else original(obj)
    original_find=QComboBox.findText;NATIVE[QComboBox,'findText']=original_find
    def find(obj,text,flags=Qt.MatchFlag.MatchExactly|Qt.MatchFlag.MatchCaseSensitive):
        if flags & Qt.MatchFlag.MatchExactly == Qt.MatchFlag.MatchExactly:
            for i in range(obj.count()):
                if obj.itemText(i)==text:return i
        return original_find(obj,text,flags)
    QComboBox.findText=find
    original_set=QComboBox.setCurrentText
    def set_current(obj,text):
        index=find(obj,text)
        if index>=0:obj.setCurrentIndex(index)
        else:original_set(obj,text)
    QComboBox.setCurrentText=set_current


SETTERS_PATCHED=False


def patch_setters():
    """Localize before paint, retaining canonical getters and append-only logs."""
    global SETTERS_PATCHED
    if SETTERS_PATCHED:return
    SETTERS_PATCHED=True
    pairs=((QWidget,('windowTitle','toolTip','statusTip','whatsThis')),
           (QLabel,('text',)),(QAbstractButton,('text',)),
           (QAction,('text','toolTip','statusTip')),(QGroupBox,('title',)),(QMenu,('title',)),
           (QLineEdit,('placeholderText',)),(QPlainTextEdit,('placeholderText',)),
           (QTextEdit,('placeholderText',)),(QProgressBar,('format',)),(QSpinBox,('prefix','suffix','specialValueText')),
           (QDoubleSpinBox,('prefix','suffix','specialValueText')))
    for cls,keys in pairs:
        for key in keys:
            setter='set'+key[0].upper()+key[1:]
            original=getattr(cls,setter);NATIVE[cls,setter]=original
            def put(obj,value,fn=original,key=key):
                language=active_language()
                if (language is None or not isinstance(value,str)
                        or obj.property('localeRawContent')
                        or (obj.property('localeKeep') and not obj.property('localePresentation'))):
                    return fn(obj,value)
                rendered=language.text(value)
                if native(obj,key)!=rendered:fn(obj,rendered)
                obj.setProperty('_locale_'+key,[value,rendered,language.lang,language.revision])
            setattr(cls,setter,put)
    # Qt text constructors bypass Python setters. Translate their initial text
    # as well so dynamically constructed parameter panels never paint the source language.
    for cls,key in ((QLabel,'text'),(QPushButton,'text'),(QCheckBox,'text'),
                    (QRadioButton,'text'),(QGroupBox,'title'),(QMenu,'title')):
        original=cls.__init__
        def create(obj,*args,fn=original,key=key,**kwargs):
            language=active_language();source=args[0] if args and isinstance(args[0],str) else None
            rendered=language.text(source) if source is not None and language else source
            fn(obj,*((rendered,*args[1:]) if source is not None else args),**kwargs)
            if source is not None and language:
                obj.setProperty('_locale_'+key,[source,rendered,language.lang,language.revision])
        cls.__init__=create
    # Append-only output is evidence, not a replaceable translated document.
    for cls,method in ((QPlainTextEdit,'appendPlainText'),(QPlainTextEdit,'insertPlainText'),
                       (QTextEdit,'append'),(QTextEdit,'insertPlainText')):
        original=getattr(cls,method);NATIVE[cls,method]=original
        def append(obj,value,fn=original):
            obj.setProperty('localeRawContent',True)
            obj.setProperty('_locale_toPlainText',None);obj.setProperty('_locale_toHtml',None)
            return fn(obj,value)
        setattr(cls,method,append)
    original=QStatusBar.showMessage;NATIVE[QStatusBar,'showMessage']=original
    def message(obj,text,timeout=0):
        language=active_language();rendered=language.text(text) if language else text
        obj.setProperty('_locale_statusMessage',[text,rendered,time.monotonic()+timeout/1000 if timeout else 0])
        return original(obj,rendered,timeout)
    QStatusBar.showMessage=message


class Language(QObject):
    changed = Signal(str)
    def __init__(self,window):
        super().__init__(window)
        patch_getters()
        patch_setters()
        self.window=window;self.app=QApplication.instance();self.busy=False;self.pending=False
        self.app._studio_language=ref(self)
        # Keep Windows Explorer file/folder dialogs available in all app languages.
        # Native dialog controls follow the Windows language, not our Qt translator.
        self.app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs,False)
        self.lang=str(window.state.value('language','ko'));self.lang=self.lang if self.lang in ('ko','en','ja') else 'ko'
        self.protected=set();self.qt_translators=[];self.cache={};self.revision=0
        self.model_states=WeakKeyDictionary()
        self.en_pattern=self.pattern(EN_KO,True);self.ko_pattern=self.pattern(KO_EN,False)
        menu=window.editor_menus[-1].addMenu('Language')
        self.menu=menu;self.group=QActionGroup(window);self.group.setExclusive(True)
        self.actions={}
        for code,title in (('ko','한국어'),('en','English'),('ja','日本語')):
            action=QAction(title,window);action.setProperty('localeKeep',True);action.setCheckable(True)
            action.setChecked(code==self.lang);self.group.addAction(action);menu.addAction(action)
            action.triggered.connect(lambda checked=False,c=code:self.set_language(c));self.actions[code]=action
        # The start screen also needs a language selector because its menu bar is hidden.
        self.start_selector=QComboBox(window.hub);self.start_selector.setObjectName('languageSelector')
        self.start_selector.setProperty('localeKeep',True);self.start_selector.addItem('한국어','ko');self.start_selector.addItem('English','en')
        self.start_selector.addItem('日本語','ja')
        self.start_selector.setCurrentIndex(self.start_selector.findData(self.lang))
        self.start_selector.currentIndexChanged.connect(lambda index:self.set_language(self.start_selector.itemData(index)))
        self.start_selector.resize(115,32);self.start_selector.show();window.hub.installEventFilter(self)
        self.app.installEventFilter(self)
        self.timer=QTimer(self);self.timer.setInterval(500);self.timer.timeout.connect(self.apply)  # Updates are event-driven; never rewrite the UI on a polling timer.
        self.set_language(self.lang)

    @staticmethod
    def pattern(mapping,english):
        parts=[]
        for key in sorted(mapping,key=len,reverse=True):
            escaped=re.escape(key)
            if english:escaped=r'(?<![A-Za-z0-9_])'+escaped+r'(?![A-Za-z0-9_])'
            elif len(key)<=3:escaped=r'(?<![가-힣])'+escaped+r'(?![가-힣])'
            parts.append(escaped)
        return re.compile('|'.join(parts))

    def text(self,text):
        if not isinstance(text,str) or not text:return text
        if len(text)>2048:return self.render_text(text)
        key=(self.lang,text)
        if key in self.cache:return self.cache[key]
        result=self.render_text(text)
        if len(self.cache)>=4096:self.cache.clear()
        self.cache[key]=result
        return result

    def render_text(self,text):
        if not isinstance(text,str) or not text:return text
        if self.lang=='ja':
            from ..app.localization import translate
            return translate(text,'ja',protected=self.protected)
        if self.lang=='en':
            text=re.sub(r'(GUNW|SME2) · (\d+)개 · 날짜 (\d+)개 · 격자 일치',r'\1 · \2 files · \3 acquisition dates · matching grids',text)
            text=re.sub(r'(GUNW|SME2) 입력 · (\d+) dates',r'\1 input · \2 acquisition dates',text)
        else:
            text=re.sub(r'(GUNW|SME2) 입력 · (\d+) dates',r'\1 입력 · 관측일 \2개',text)
        mapping=EN_KO if self.lang=='ko' else KO_EN
        # Translate reviewed complete messages before shielding embedded filenames.
        if text.strip() in mapping and text.strip() not in self.protected:
            return text.replace(text.strip(),mapping[text.strip()],1)
        if re.search(r'<(?:html|p|a|span|div|b|strong|table|br)(?:\s|/?>)',text,re.I):
            from html.parser import HTMLParser
            from html import escape
            localize=self.text
            class Render(HTMLParser):
                def __init__(self):super().__init__(convert_charrefs=False);self.parts=[];self.literal=0
                def handle_starttag(self,tag,attrs):
                    self.parts.append(self.get_starttag_text())
                    if tag in ('style','script','pre','code'):self.literal+=1
                def handle_endtag(self,tag):
                    self.parts.append('</'+tag+'>')
                    if tag in ('style','script','pre','code'):self.literal=max(0,self.literal-1)
                def handle_startendtag(self,tag,attrs):self.parts.append(self.get_starttag_text())
                def handle_data(self,data):self.parts.append(data if self.literal else localize(data))
                def handle_entityref(self,name):self.parts.append('&'+name+';')
                def handle_charref(self,name):self.parts.append('&#'+name+';')
                def handle_decl(self,decl):self.parts.append('<!'+decl+'>')
                def handle_comment(self,data):self.parts.append('<!--'+data+'-->')
            parser=Render();parser.feed(text);return ''.join(parser.parts)
        # Reports can repeat thousands of rows; cache unchanged lines independently.
        if len(text)>2048 and '\n' in text:
            return ''.join(self.text(line) for line in text.splitlines(keepends=True))
        keep={}
        def protect(match):
            # A protected project name can be nested in a later protected path
            # or URL. Store its literal payload so the final restore stays one pass.
            value=re.sub('\ue000[0-9]+\ue001',lambda inner:keep.get(inner.group(0),inner.group(0)),match.group(0))
            token='\ue000'+str(len(keep))+'\ue001';keep[token]=value;return token
        # Never alter user project names, paths, filenames, URLs, HTML attributes or code identifiers.
        for name in sorted(self.protected,key=len,reverse=True):
            if name:text=text.replace(name,protect(re.match(r'[\s\S]*',name))) if name in text else text
        text=re.sub(r'<[^>]+>|https?://[^\s<>]+|[A-Za-z]:[\\/][^\n<>]*|\b[\w.-]+\.(?:h5|hdf5|he5|tif|tiff|json|ini|zip|csv|png|pdf|py|exe|txt|html|vrt|nc)\b',protect,text)
        stripped=text.strip()
        if stripped in mapping:
            text=text.replace(stripped,mapping[stripped],1)
        else:
            pattern=self.en_pattern if self.lang=='ko' else self.ko_pattern
            text=pattern.sub(lambda match:mapping[match.group(0)],text)
        if self.lang=='ko':
            text=text.replace('Recent에서 삭제','최근 목록에서 삭제').replace('Recent 전체 비우기','최근 목록 전체 비우기')
        # One pass: repeated replacement rescanned the entire log once per filename.
        text=re.sub('\ue000[0-9]+\ue001',lambda match:keep.get(match.group(0),match.group(0)),text)
        return text

    def set_language(self,code):
        if code not in ('ko','en','ja'):return
        if getattr(self,'_applied_language',None)==code:return
        windows=[w for w in self.app.topLevelWidgets() if w.updatesEnabled()]
        for w in windows:w.setUpdatesEnabled(False)
        try:
            self.lang=code;self.window.state.setValue('language',code);self.window.state.sync()
            for translator in self.qt_translators:self.app.removeTranslator(translator)
            self.qt_translators=[]
            if code in ('ko','ja'):
                for name in ('qtbase_'+code,'qtwebengine_'+code):
                    translator=QTranslator(self)
                    if translator.load(name,QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
                        self.app.installTranslator(translator);self.qt_translators.append(translator)
            QLocale.setDefault(QLocale({'ko':'ko_KR','en':'en_US','ja':'ja_JP'}[code]))
            for key,action in self.actions.items():
                blocked=action.blockSignals(True);action.setChecked(key==code);action.blockSignals(blocked)
            blocked=self.start_selector.blockSignals(True)
            try:
                self.start_selector.setCurrentIndex(self.start_selector.findData(code))
                for i,title in enumerate({'ko':('한국어','영어','일본어'),'en':('Korean','English','Japanese'),'ja':('韓国語','英語','日本語')}[code]):
                    self.start_selector.setItemData(i,None,ROLE)
                    self.start_selector.setItemText(i,title)
            finally:self.start_selector.blockSignals(blocked)
            self.changed.emit(code)
            self.apply()
            self._applied_language=code
        finally:
            for w in windows:
                if isValid(w):w.setUpdatesEnabled(True)

    def eventFilter(self,obj,event):
        if not isinstance(event, QEvent) or not isValid(event):
            return False
        if obj is self.window.hub and event.type() in (QEvent.Type.Resize,QEvent.Type.Show):
            self.start_selector.move(max(8,obj.width()-135),16);self.start_selector.raise_()
        if event.type() in (QEvent.Type.Show,QEvent.Type.Polish) and not self.busy and not self.pending:
            self.pending=True;QTimer.singleShot(0,self.scheduled)
        return False

    def scheduled(self):
        self.pending=False
        callback=getattr(self,'scheduled_apply',self.apply)
        callback()

    def property_text(self,obj,getter,setter):
        raw=native(obj,getter)
        if not raw:return
        record=obj.property('_locale_'+getter)
        if record and len(record)==4 and record[1]==raw and record[2:]==[self.lang,self.revision]:return
        source=record[0] if record and record[1]==raw else raw
        rendered=self.text(source)
        if rendered!=raw:
            blocked=obj.blockSignals(True)
            native(obj,setter,rendered)
            obj.blockSignals(blocked)
        obj.setProperty('_locale_'+getter,[source,native(obj,getter),self.lang,self.revision])

    def model_dirty(self,model):
        state=self.model_states.get(model)
        if state is None:
            state={'dirty':True,'language':None};self.model_states[model]=state
            def changed(*args):
                state['dirty']=True
                if not self.busy and not self.pending:
                    self.pending=True;QTimer.singleShot(0,self.scheduled)
            for name in ('dataChanged','headerDataChanged','modelReset','layoutChanged',
                         'rowsInserted','rowsRemoved','rowsMoved','columnsInserted','columnsRemoved','columnsMoved'):
                getattr(model,name).connect(changed)
        return state

    def model(self,model,parent=None):
        from PySide6.QtCore import QModelIndex,QPersistentModelIndex
        if parent is None:parent=QModelIndex()
        elif not parent.isValid():return False
        # UI lists and tables; loaded scientific arrays themselves are never visited.
        try:columns=model.columnCount(parent)
        except TypeError:columns=1
        for row in range(min(2000,model.rowCount(parent))):
            for column in range(columns):
                # setData emits synchronous signals: a listener may clear the
                # model before the next read. A plain QModelIndex then holds a
                # dangling QStandardItem pointer (native access violation).
                if not isValid(model):return False
                index=QPersistentModelIndex(model.index(row,column,parent))
                if not index.isValid():return False
                raw=index.data(Qt.ItemDataRole.DisplayRole)
                if isinstance(raw,str) and not index.data(LITERAL_ROLE):
                    record=model.data(index,ROLE);source=record[0] if isinstance(record,list) and len(record)==2 and record[1]==raw else raw
                    rendered=self.text(source)
                    if rendered!=raw:
                        write_model_data(model,index,[source,rendered],ROLE)
                        if not index.isValid():return False
                        write_model_data(model,index,rendered,Qt.ItemDataRole.DisplayRole)
                if not index.isValid():return False
                tip=model.data(index,Qt.ItemDataRole.ToolTipRole)
                if isinstance(tip,str) and tip:
                    record=model.data(index,ROLE+1);source=record[0] if isinstance(record,list) and record[1]==tip else tip
                    rendered=self.text(source)
                    if rendered!=tip:
                        write_model_data(model,index,[source,rendered],ROLE+1)
                        if not index.isValid():return False
                        write_model_data(model,index,rendered,Qt.ItemDataRole.ToolTipRole)
                if not index.isValid():return False
            child=QPersistentModelIndex(model.index(row,0,parent))
            if not child.isValid():return False
            try:children=model.hasChildren(child)
            except TypeError:children=False
            if children and not self.model(model,child):return False
        return True

    def apply(self,objects=None):
        if self.busy:return
        self.busy=True
        try:
            protected={p.data.get('name','') for p,w in self.window.sessions.values()}
            # Recent tracking already refreshes these records. Translation must not read disk.
            files=getattr(self.window,'project_files',None)
            if files is not None:protected.update(r.get('display_name','') for r in files.index.records.values())
            if protected!=self.protected:self.cache.clear();self.protected=protected;self.revision+=1
            seen=set()
            if objects is None:
                widgets=list(self.app.allWidgets())
                actions=self.window.findChildren(QAction)
                for top in self.app.topLevelWidgets():actions.extend(top.findChildren(QAction))
                objects=widgets+actions
            for obj in objects:
                if not isValid(obj) or obj.property('localeKeep'):continue
                if isinstance(obj,QStatusBar):
                    record=obj.property('_locale_statusMessage')
                    if record and obj.currentMessage()==record[1]:
                        source,previous,deadline=record;rendered=self.text(source)
                        if rendered!=previous and (not deadline or deadline>time.monotonic()):
                            remaining=max(1,int((deadline-time.monotonic())*1000)) if deadline else 0
                            native(obj,'showMessage',rendered,remaining)
                            obj.setProperty('_locale_statusMessage',[source,rendered,deadline])
                if isinstance(obj,QWidget) and obj.property('_locale_language')!=self.lang:
                    obj.setLocale(QLocale({'ko':'ko_KR','en':'en_US','ja':'ja_JP'}[self.lang]));obj.setProperty('_locale_language',self.lang)
                for getter,setter in (('windowTitle','setWindowTitle'),('toolTip','setToolTip'),('statusTip','setStatusTip'),('whatsThis','setWhatsThis')):
                    if hasattr(obj,getter):self.property_text(obj,getter,setter)
                if isinstance(obj,(QLabel,QAbstractButton,QAction)):self.property_text(obj,'text','setText')
                if isinstance(obj,(QGroupBox,QMenu)):self.property_text(obj,'title','setTitle')
                if isinstance(obj,(QLineEdit,QPlainTextEdit,QTextEdit)):self.property_text(obj,'placeholderText','setPlaceholderText')
                if isinstance(obj,QProgressBar):self.property_text(obj,'format','setFormat')
                if isinstance(obj,(QSpinBox,QDoubleSpinBox)):
                    for key in ('prefix','suffix','specialValueText'):
                        self.property_text(obj,key,'set'+key[0].upper()+key[1:])
                if isinstance(obj,(QPlainTextEdit,QTextEdit)) and obj.isReadOnly() and obj.objectName()!='processingLog' and not obj.property('localeRawContent'):
                    # Preserve paragraph/link structure for rich help, and exact source text through getters.
                    document=obj.document();stamp=(document,document.revision(),self.lang,self.revision)
                    if getattr(obj,'_studio_locale_document',None)!=stamp:
                        if isinstance(obj,QTextEdit):
                            raw_plain=native(obj,'toPlainText');old=obj.property('_locale_toPlainText')
                            source_plain=old[0] if old and raw_plain==old[1] else raw_plain
                        self.property_text(obj,'toHtml' if isinstance(obj,QTextEdit) else 'toPlainText','setHtml' if isinstance(obj,QTextEdit) else 'setPlainText')
                        if isinstance(obj,QTextEdit):obj.setProperty('_locale_toPlainText',[source_plain,native(obj,'toPlainText')])
                        obj._studio_locale_document=(document,document.revision(),self.lang,self.revision)
                if isinstance(obj,QTabBar):
                    records=obj.property('_locale_tabs') or {}
                    for i in range(obj.count()):
                        raw=native(obj,'tabText',i);record=records.get(str(i));source=record[0] if record and raw==record[1] else raw
                        rendered=self.text(source)
                        if rendered!=raw:obj.setTabText(i,rendered)
                        records[str(i)]=[source,rendered]
                    obj.setProperty('_locale_tabs',records)
                    if isinstance(obj.parentWidget(),QTabWidget):obj.parentWidget().setProperty('_locale_tabs',records)
                if isinstance(obj,(QComboBox,QAbstractItemView)):
                    model=obj.model()
                    if model is not None and 'FileSystem' in model.metaObject().className():continue
                    if model is not None and id(model) not in seen:
                        seen.add(id(model));state=self.model_dirty(model)
                        stamp=(self.lang,self.revision)
                        if not state['dirty'] and state['language']==stamp:continue
                        blocked=obj.blockSignals(True)
                        try:complete=self.model(model)
                        finally:obj.blockSignals(blocked)
                        if not complete:continue
                        try:columns=model.columnCount()
                        except TypeError:columns=1
                        for col in range(columns):
                            raw=model.headerData(col,Qt.Orientation.Horizontal,Qt.ItemDataRole.DisplayRole)
                            if isinstance(raw,str):
                                record=model.headerData(col,Qt.Orientation.Horizontal,ROLE)
                                source=record[0] if isinstance(record,list) and record[1]==raw else raw;rendered=self.text(source)
                                if raw!=rendered:model.setHeaderData(col,Qt.Orientation.Horizontal,[source,rendered],ROLE);model.setHeaderData(col,Qt.Orientation.Horizontal,rendered)
                        state.update(dirty=False,language=stamp)
                figure=getattr(obj,'figure',None)
                if figure is not None and hasattr(figure,'findobj'):
                    from matplotlib.text import Text
                    changed=False
                    for text in figure.findobj(Text):
                        raw=text.get_text();record=getattr(text,'_studio_locale',None)
                        source=record[0] if record and raw==record[1] else raw;rendered=self.text(source)
                        if raw!=rendered:text.set_text(rendered);changed=True
                        text._studio_locale=(source,rendered)
                    if changed and figure.canvas is not None:figure.canvas.draw_idle()
        finally:self.busy=False


def install(window):
    window.language=Language(window)
