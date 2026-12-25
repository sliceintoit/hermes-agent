from unittest.mock import Mock

import pytest

from tools import approval
from tui_gateway import server


@pytest.fixture
def session(monkeypatch):
    state = dict(transport=server._detached_ws_transport, running=True, session_key='test-gap')
    monkeypatch.setitem(server._sessions, 'bg', state)
    return state


def bind(socket):
    reply = server.dispatch({'id': 1, 'jsonrpc': '2.0', 'method': 'session.rebind_running',
                             'params': {'session_id': 'bg'}}, transport=socket)
    assert reply and 'result' in reply
    return reply['result']['running'] or reply['result'].get('retry', False)


def test_rebind_only_running_detached(session):
    socket, other = Mock(), Mock()
    assert bind(socket)
    assert not bind(other)
    server._emit('message.complete', 'bg', {'text': 'delivered'})
    assert socket.write.call_args.args[0]['params']['payload']['text'] == 'delivered'
    other.write.assert_not_called()
    session.update(running=False, transport=server._detached_ws_transport)
    assert not bind(other)
    assert session['transport'] is server._detached_ws_transport


@pytest.mark.parametrize('fail_first', [False, True])
def test_missed_completion_once(session, fail_first):
    socket = Mock()
    socket.write.side_effect = [False, True] if fail_first else [True]
    session['running'] = False
    server._emit('message.complete', 'bg', {'text': 'offline'})
    if fail_first:
        assert bind(socket)  # retain tracking for the next connection
    assert not bind(socket)
    assert not bind(socket)
    assert socket.write.call_count == 1 + int(fail_first)
    assert socket.write.call_args.args[0]['params']['payload']['text'] == 'offline'


def test_recovery_keeps_order_across_turns_and_failed_write(session):
    socket = Mock()
    socket.write.side_effect = [False, True, True, True]
    server._emit('message.complete', 'bg', {'text': 'first'})
    server._emit('message.start', 'bg')
    assert bind(socket)
    assert bind(socket)
    server._emit('message.complete', 'bg', {'text': 'second'})
    events = [call.args[0]['params'] for call in socket.write.call_args_list[1:]]
    assert [e['type'] for e in events] == ['message.complete', 'message.start', 'message.complete']
    assert events[0]['payload']['text'] == 'first'


def test_live_approval_recovered_and_stale_choice_rejected(session):
    socket = Mock()
    results = []

    def notify(data):
        try:
            results.append(bind(socket))
            results.append(socket.write.call_args.args[0]['params']['payload']['trace_id'] == data['trace_id'])
            results.append(not approval.resolve_gateway_approval('test-gap', 'once', trace_id='expired'))
        finally:
            approval.resolve_gateway_approval('test-gap', 'deny')

    approval._await_gateway_decision('test-gap', notify, {'command': 'private'})
    assert results == [True, True, True]
    assert approval.pending_gateway_prompt('test-gap') is None
    socket.write.assert_called_once()
