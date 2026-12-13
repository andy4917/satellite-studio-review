from satellite_studio_v4.app.chat_archive import ChatArchive


def test_canonical_rows_replace_only_provisional_suffix_and_preserve_draft(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    archive = ChatArchive()
    archive.rows.update({('A', 'user1'): ('user', 'first'), ('A', 'pending'): ('user', 'next'),
                         ('B', 'pending'): ('user', 'other project')})
    archive.drafts['A'] = 'unfinished'
    assert archive.save()
    assert archive.reconcile('A', ['pending'], {'user2': ('user', 'next'), 'msg2': ('Codex', 'answer')})
    assert archive.reconcile('A', [], {'msg2': ('Codex', 'final answer')})
    rows, draft = ChatArchive().load('A')
    assert list(rows.items()) == [('user1', ('user', 'first')), ('user2', ('user', 'next')),
                                  ('msg2', ('Codex', 'final answer'))]
    assert draft == 'unfinished'
    assert ChatArchive().load('B')[0] == {'pending': ('user', 'other project')}
