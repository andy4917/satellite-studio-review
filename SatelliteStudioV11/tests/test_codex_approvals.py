from types import SimpleNamespace
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow, QPlainTextEdit

from satellite_studio_v4.app.codex_approvals import COMMAND, FILES, MCP, PERMISSIONS, QUESTIONS, StudioRequests, permission_prompt
from satellite_studio_v4.app.codex_request_card import RequestCard


class Session(QObject):
    project_changed = Signal(str)
    turn_finished = Signal()


@pytest.fixture
def session():
    app = QApplication.instance() or QApplication([])
    session = Session()
    session.window = QMainWindow()
    session.window.project = SimpleNamespace(data={'name': 'fixture'})
    session.process = object()
    session.thread = 'thread-a'
    session.turn = 'turn-a'
    session.state = 'busy'
    session.owns_writer = True
    session.bound_project_key = session.current_project_key = 'A'
    session.replies = []
    session._write = session.replies.append
    session._tr = lambda ko, en: ko
    session.requests = StudioRequests(session)
    session.card = RequestCard(session)
    session.window.setCentralWidget(session.card)
    yield session
    session.window.close()
    session.window.deleteLater()
    app.processEvents()


def test_command_waits_for_single_explicit_inline_approval(session):
    params = dict(threadId='thread-a', turnId='turn-a', command='Get-ChildItem', cwd='C:/project')
    assert session.requests.receive(12, COMMAND, params)
    assert session.card.uid == 12 and not session.replies
    session.card.accept.click()
    session.requests.respond(12, True)
    assert session.replies == [dict(id=12, result={'decision':'accept'})]
    assert session.card.isHidden()


@pytest.mark.parametrize('english', [False, True])
def test_command_request_only_shows_natural_language_without_raw_fields(session, english):
    if english:
        session._tr = lambda ko,en: en
    session.window.project.root = Path('C:/Users/Test User/My Project')
    path = 'C:/Users/Test User/My Project/workbook.xlsx'
    params = {'threadId':'thread-a', 'turnId':'turn-a','cwd':str(session.window.project.root),
              'command':f'Get-Content "{path}"', 'reason':'Run python -c "print(t0ken)"',
              'commandActions':[dict(type='read', path=path, command='Get-Content')]}
    session.requests.receive(70, COMMAND, params)
    texts = [label.text() for label in session.card.findChildren(QLabel)]
    assert ('Permission request' if english else '허용 요청') in texts
    summary = next(label for label in session.card.findChildren(QLabel) if label.accessibleName())
    assert summary.textFormat() == Qt.PlainText and summary.wordWrap()
    assert (summary.textInteractionFlags() & Qt.TextSelectableByMouse)
    assert summary.text() == ('Codex wants to read a file.' if english else '파일 내용을 읽으려고 합니다.')
    assert not session.card.findChildren(QPlainTextEdit)
    assert not any(t in ''.join(texts) for t in ('Get-Content','workbook.xlsx','Test User','t0ken','python'))
    assert not session.replies


def test_mixed_script_or_delete_never_described_as_a_simple_read(session):
    session._tr = lambda ko,en: en
    session.window.project.root = Path('C:/projects/active')
    for cmd in ('Get-Content report | powershell.exe', 'python worker.py', 'Get-Content report > other'):
        out = permission_prompt(session, COMMAND, dict(command=cmd,commandActions=[{'type':'read'}]))
        assert 'may change files' in out and cmd not in out and 'read a file' not in out
    out = permission_prompt(session, COMMAND, dict(command='Get-Content x; Remove-Item "D:/unrelated folder/x.txt"',
                            commandActions=[{'type':'read'}],additionalPermissions={'network':{'enabled':True}}))
    assert all(word in out for word in ('delete', 'outside the project', 'network'))
    assert 'Remove-Item' not in out and 'unrelated' not in out


def test_permissions_include_duration_reads_writes_external_location_and_unknown_grant(session):
    session._tr = lambda ko,en: en
    session.window.project.root = Path('C:/project')
    permissions = {'network':{'enabled':True}, 'fileSystem':{'read':['C:/project/inputs'],
                   'entries':[{'path':{'type':'path','path':'D:/외부'},'access':'write'}]},
                   'newProviderScope':{'opaque':'PRIVATE'}}
    p = dict(threadId='thread-a', turnId='turn-a', permissions=permissions)
    out = permission_prompt(session, PERMISSIONS, p)
    assert all(t in out for t in ('until this task ends', 'network', 'read files', 'create or change', 'outside', 'additional permissions'))
    assert all(t not in out for t in ('PRIVATE','C:/project','D:/','newProviderScope','{'))
    session.requests.receive(76, PERMISSIONS, p)
    assert session.card.accept.text() == 'Allow for this task'
    session.card.accept.click()
    assert session.replies[-1]['result'] == {'scope':'turn', 'permissions':permissions}


def test_patch_deletion_and_extended_grant_are_described_without_paths(session):
    session.window.project.root = Path('C:/project')
    session.requests._record_changes('turn-a/change', {'id':'change','changes':[
        {'kind':{'type':'delete'},'path':'D:/private/old.py','diff':'private content'}]}, False)
    session.requests.receive(75, FILES, dict(threadId='thread-a', turnId='turn-a', itemId='change',
                             grantRoot='D:/private', reason='private reason'))
    out = ' '.join(label.text() for label in session.card.findChildren(QLabel))
    assert all(t in out for t in ('삭제','프로젝트 폴더 밖','대화가 끝날 때까지'))
    assert all(t not in out for t in ('D:/','private','old.py'))
    assert session.card.accept.text() == '폴더 쓰기 허용'


def test_mcp_request_hides_wire_payload_and_command_without_accept_is_not_actionable(session):
    session._tr = lambda ko,en: en
    summary = permission_prompt(session, MCP, dict(serverName='satellite_studio',
        message='code {"raw":"private file"}', _meta={'tool_name':'read_workbook','tool_params':{'path':'D:/private/file'}}))
    assert 'excel' in summary.lower() and 'private' not in summary and '{' not in summary
    session.requests.receive(74, COMMAND, dict(threadId='thread-a', turnId='turn-a', availableDecisions=['cancel']))
    assert not session.card.accept.isEnabled() and not session.replies


def test_provider_form_keeps_normal_labels_without_rendering_technical_content(session):
    p = dict(threadId='thread-a', turnId='turn-a', mode='form', serverName='Example',
             message='Choose the report format.', requestedSchema={'type':'object','properties':{
                 'category':{'type':'string','title':'Report category','description':'Read C:/secrets/key.json',
                             'oneOf':[{'const':'high','title':'High-resolution'},
                                      {'const':'machine','title':'Get-Content -Path C:/private'}]}},'required':['category']})
    session.requests.receive(79, MCP, p)
    labels = ' '.join(w.text() for w in session.card.findChildren(QLabel))
    assert 'Choose the report format.' in labels and 'Report category' in labels and 'secrets' not in labels
    combo = session.card.inputs['category'][0]
    assert combo.itemText(0) == 'High-resolution' and combo.itemData(0) == 'high'
    assert 'Get-Content' not in combo.itemText(1) and not combo.model().item(1).isEnabled()


def test_switch_project_cannot_approve_old_permissions(session):
    params = dict(threadId='thread-a', turnId='turn-a', permissions={'network':{'enabled':True}})
    assert session.requests.receive(13, PERMISSIONS, params)
    session.current_project_key = 'B'
    session.project_changed.emit('B')
    session.requests.respond(13, True)
    assert session.replies == [dict(id=13, result={'scope':'turn','permissions':{}})]


def test_foreign_thread_is_declined_without_card(session):
    assert session.requests.receive(14, COMMAND, {'threadId':'thread-b', 'turnId':'turn-b'})
    assert session.card.isHidden()
    assert session.replies == [dict(id=14,result={'decision':'decline'})]


def test_project_mcp_and_remote_resolution(session):
    params = dict(threadId='thread-a', turnId='turn-a', serverName='satellite_studio',
                  mode='form', requestedSchema={'type':'object','properties':{}}, message='Allow navigate?')
    assert session.requests.receive(16, MCP, params)
    session.requests.resolved('other', 16)
    assert session.card.uid == 16
    session.requests.resolved('thread-a',16)
    assert session.card.isHidden() and not session.replies


def test_external_provider_form_preserves_types_and_bounds(session):
    schema = {'type': 'object', 'properties': {
        'enabled': {'type': 'boolean'}, 'spacing': {'type': 'integer', 'minimum': 1, 'maximum': 5},
        'note': {'type': 'string', 'minLength': 3},
        'sheet': {'type': 'string', 'oneOf': [{'const': 'all', 'title': 'All sheets'}]}},
        'required': ['enabled', 'spacing', 'sheet']}
    session.requests.receive(19, MCP, dict(threadId='thread-a', turnId=None, serverName='demo_provider',
                                         mode='form', requestedSchema=schema, message='Choose layout'))
    card = session.card
    assert not card.accept.isEnabled()
    card.inputs['enabled'][0].setCurrentIndex(1)
    card.inputs['spacing'][1].setText('6')
    card.inputs['sheet'][0].setCurrentIndex(0)
    assert not card.accept.isEnabled()
    card.inputs['spacing'][1].setText('5')
    assert card.accept.isEnabled()
    card.accept.click()
    assert session.replies == [{'id': 19, 'result': {'action': 'accept', 'content': {
        'enabled': False, 'spacing': 5, 'sheet': 'all'}}}]


def test_provider_verification_cannot_be_answered_as_an_ordinary_form(session):
    params = dict(threadId='thread-a', turnId='turn-a', serverName='demo_provider',
                  mode='openai/userVerification', challenge='opaque')
    session.requests.receive(20, MCP, params)
    assert session.card.accept.isHidden()
    session.requests.respond(20, True, {})
    assert not session.replies
    session.requests.respond(20, False)
    assert session.replies == [{'id': 20, 'result': {'action': 'decline', 'content': None}}]


def test_choice_and_text_require_all_answers_and_original_request_id(session):
    params = dict(threadId='thread-a', turnId='turn-a', questions=[
        dict(id='format', header='Output', question='Choose format', isOther=True,
             options=[{'label':'CSV','description':'Table'}]),
        dict(id='title', header='Title', question='Enter title', isSecret=False)], isBlocking=True)
    session.requests.receive(18, QUESTIONS, params)
    card = session.card
    assert not card.accept.isEnabled()
    combo, freeform = card.inputs['format']
    combo.setCurrentIndex(0)
    card.inputs['title'][1].setText('Site A')
    assert card.accept.isEnabled()
    combo.setCurrentIndex(1)
    assert not card.accept.isEnabled()
    freeform.setText('GeoJSON')
    card.accept.click()
    assert session.replies == [{'id':18,'result':{'answers':{
        'format':{'answers':['GeoJSON']},'title':{'answers':['Site A']}}}}]
