import logging
from tools import approval


def test_trace(caplog):
    caplog.set_level(logging.INFO)
    seen = []
    def notify(data):
        seen.append(data)
        approval.resolve_gateway_approval('test-route', 'deny')
    approval._await_gateway_decision('test-route', notify, {'command': 'private-example'})
    assert seen[0].get('trace_id')
    assert caplog.text.count(seen[0]['trace_id']) >= 2
    assert 'private-example' not in caplog.text
