"""Exercise the shared project tools through their actual stdio/file transport."""
import json
from pathlib import Path
import subprocess
import time
from types import SimpleNamespace

from test_live_control import app, bridge, call
from satellite_studio_v4.app.codex_workflow import thread_options


def test_locate_external_input_and_use_native_check(bridge, tmp_path):
    folder = tmp_path / 'satellite images' / 'cropped_405_pairs'
    folder.mkdir(parents=True)
    (folder.parent / 'cropped405pairs.txt').touch()
    started = call(bridge, 'find_local', dict(name='cropped405pairs', root=str(tmp_path), kind='directory'))
    assert started['ok'], started
    args = {'search_id': started['result']['search_id']}
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        result = call(bridge, 'file_search_results', args)['result']
        if result['state'] == 'complete':
            break
        time.sleep(.01)
    assert result['matches'] == [dict(path=str(folder), kind='directory', exact=True)]
    clicks = []
    bridge.w.research.input_ready = SimpleNamespace(emit=bridge.w.input_path.setText)
    bridge.w.check.clicked.connect(lambda: clicks.append(True))
    assert call(bridge, 'inspect_local_input', {'path': str(folder)})['ok']
    assert bridge.w.input_path.text() == str(folder) and clicks == [True]
    assert not call(bridge, 'inspect_local_input', {'path': 'relative'})['ok']
    bridge.window.shell.currentIndex = lambda: 0
    assert not call(bridge, 'file_search_results', args)['ok']


def test_project_mcp_subprocess_and_project_switch(bridge, app, tmp_path):
    options = thread_options(bridge.window.project.root, bridge, 'test-client')
    assert options['cwd'] == str(bridge.window.project.root)
    assert options['sandbox'] == 'workspace-write' and options['approvalPolicy'] == 'on-request'
    assert options['config']['features.shell_tool'] is True
    assert options['config']['features.computer_use'] is False
    assert options['config']['plugins.unified-computer-use@openai-bundled.enabled'] is False
    assert options['config']['plugins.computer-use@openai-bundled.enabled'] is False
    mcp = options['config']['mcp_servers.satellite_studio']
    assert 'default_tools_approval_mode' not in mcp
    automatic = {name for name, rule in mcp['tools'].items() if rule == {'approval_mode': 'approve'}}
    assert {'status', 'catalog', 'select_results', 'select_stack', 'select_pairs',
            'preview_network', 'prepare_processing', 'refresh_jobs'} <= automatic
    assert automatic.isdisjoint({'confirm_processing', 'download_jobs', 'ui_invoke', 'ui_set_value',
                                 'open_project', 'read_project_text', 'run_analysis', 'install_engine'})
    command = [mcp['command'], *mcp['args']]
    assert bridge.token not in json.dumps(options)
    route = Path(command[-1])
    assert bridge.token not in route.read_text(encoding='utf-8')

    def run(args, stdin):
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        proc.stdin.write(stdin.encode('utf-8'))
        proc.stdin.close()
        deadline = time.monotonic() + 8
        while proc.poll() is None and time.monotonic() < deadline:
            app.processEvents()
            bridge.mark_inbox_dirty()
            bridge.poll()
            time.sleep(.01)
        if proc.poll() is None:
            proc.kill()
            raise TimeoutError('Project transport did not exit')
        assert proc.returncode in (0, 1), proc.stderr.read()
        return [json.loads(line) for line in proc.stdout]

    request = lambda i, method, params: json.dumps(dict(id=i, jsonrpc='2.0', method=method, params=params)) + '\n'
    result = run(command, request(1, 'initialize', {'protocolVersion': '2025-06-18'}) +
                 request(2, 'tools/call', {'name': 'read_run_log', 'arguments': {}}))
    assert result[0]['result']['protocolVersion'] == '2025-06-18'
    response = json.loads(result[1]['result']['content'][0]['text'])
    assert response['ok'] and response['result']['lines'] == []
    cli = [*command[:-2], '--studio-tool', str(route)]
    names = run([*cli, 'names'], '')[0]['commands']
    assert {'ui_snapshot', 'ui_invoke', 'read_workbook', 'spatial_status', 'run_skater'} <= set(names)
    snapshot_tool = run([*cli, 'describe', 'ui_snapshot'], '')[0]['tool']
    assert snapshot_tool['annotations']['readOnlyHint'] and snapshot_tool['inputSchema']['type'] == 'object'
    invoke = run([*cli, 'describe', 'ui_invoke'], '')[0]['tool']
    assert not invoke['annotations']['readOnlyHint']
    assert not run([*cli, 'describe', 'unknown'], '')[0]['ok']
    assert run([*cli, 'read_run_log', '--stdin'], '{"limit": 2}')[0]['ok']
    bridge.window.project.data['id'] = 'replacement'
    wrong_project = run([*cli, 'read_run_log'], '')[0]
    assert wrong_project['error_code'] == 'project_mismatch'
    bridge.window.shell.currentIndex = lambda: 0
    assert run([*cli, 'read_run_log'], '')[0]['error_code'] == 'project_editor_required'


def test_codex_actions_in_user_chosen_project(bridge, tmp_path):
    chosen = tmp_path / 'different parent' / 'my project'
    chosen.mkdir(parents=True)
    bridge.window.project.root = chosen
    assert not call(bridge, 'check_input')['ok']
    thread_options(chosen, bridge, 'test-client')
    assert call(bridge, 'list_project_results')['ok']
    bridge.window.project.data['id'] = 'different'
    assert not call(bridge, 'list_project_results')['ok']


def test_read_only_discovered_user_document(bridge, tmp_path, monkeypatch):
    import satellite_studio_v4.app.codex_workflow as workflow
    documents = tmp_path / 'Documents'
    documents.mkdir()
    doc = documents / '검사_메모.txt'
    doc.write_text('위성 확인', encoding='utf-16')
    monkeypatch.setattr(workflow, 'default_search_roots', lambda project: [documents.resolve(), Path(project).resolve()])
    assert not call(bridge, 'read_project_text', dict(path=str(doc)))['ok']
    sid = call(bridge, 'find_local', dict(name='검사메모', kind='file'))['result']['search_id']
    until = time.monotonic() + 3
    while time.monotonic() < until and not call(bridge, 'file_search_results', dict(search_id=sid))['result']['matches']:
        time.sleep(.01)
    read = call(bridge, 'read_project_text', dict(path=str(doc), search_id=sid))
    assert read['ok'] and read['result']['text'] == '위성 확인'
    assert not call(bridge, 'read_project_text', dict(path=str(doc), search_id='old'))['ok']
    assert not call(bridge, 'read_project_text', dict(path=str(doc.with_suffix('.exe')), search_id=sid))['ok']
    # A project change invalidates any earlier external file selection.
    bridge.window.project.root = bridge.root / 'new'
    assert not call(bridge, 'read_project_text', dict(path=str(doc), search_id=sid))['ok']


def test_project_read_in_observe_mode_requires_connected_editor(bridge):
    doc = bridge.window.project.root / 'report.txt'
    doc.write_text('field', encoding='utf-8')
    bridge.agent_mode = 'observe'
    args = dict(path=str(doc))
    assert call(bridge, 'read_project_text', args)['result']['text'] == 'field'
    assert call(bridge, 'read_project_text', args, client_id='someone-else')['error_code'] == 'lease_required'
    assert call(bridge, 'check_input')['error_code'] == 'observe_only'
    bridge.window.shell.currentIndex = lambda: 0
    assert call(bridge, 'read_project_text', args)['error_code'] == 'project_editor_required'
