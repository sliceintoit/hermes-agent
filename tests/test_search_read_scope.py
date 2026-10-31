"""Search & Read is retrieval-only, not a restricted shell."""
from toolsets import resolve_toolset
from tui_gateway.work_modes import toolsets_for_work_mode


def test_search_read_retains_retrieval_without_execution_or_file_mutation():
    tools = set()
    for toolset in toolsets_for_work_mode('search_read') or ():
        tools.update(resolve_toolset(toolset))
    assert {'read_file', 'search_files', 'web_search', 'web_extract',
            'vision_analyze', 'skill_view', 'skills_list', 'session_search'} <= tools
    assert not tools & {'terminal', 'process', 'read_terminal', 'write_file',
                        'patch', 'execute_code', 'delegate_task', 'skill_manage',
                        'browser_cdp', 'cronjob'}


def test_other_modes_keep_execution():
    for mode in ('everyday', 'build_websites', 'automate'):
        tools = set()
        for toolset in toolsets_for_work_mode(mode) or ():
            tools.update(resolve_toolset(toolset))
        assert 'terminal' in tools
