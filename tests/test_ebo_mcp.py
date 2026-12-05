"""engine/ebo_mcp.py 的工具（FastMCP in-memory client，不连真机器人）。
要 fastmcp：在 engine 容器里跑（Git Bash）：
  MSYS_NO_PATHCONV=1 docker exec ebo-qwen-engine mkdir -p /tmp/mcptest
  MSYS_NO_PATHCONV=1 docker cp engine/ebo_mcp.py ebo-qwen-engine:/tmp/mcptest/
  MSYS_NO_PATHCONV=1 docker cp tests/test_ebo_mcp.py ebo-qwen-engine:/tmp/mcptest/
  MSYS_NO_PATHCONV=1 docker exec -w /tmp/mcptest ebo-qwen-engine python test_ebo_mcp.py"""
import asyncio, json, os, sys, types
from pathlib import Path

here = Path(__file__).resolve().parent
for candidate in (here.parent / 'engine', here):
    if (candidate / 'ebo_mcp.py').exists():
        sys.path.insert(0, str(candidate))
        break
os.environ['EBO_API_TOKEN'] = 'test-token'
import ebo_mcp
from fastmcp import Client

ebo_mcp.mcp.auth = None   # in-memory transport has no HTTP headers
robot = {'node': 'ebo', 'online': True, 'camera': 'on', 'state': {'charging': 'true', 'docked': 'true'}}
sent, assistant_calls = [], []


async def fake_robots():
    return [robot]


async def fake_cmd(node, suffix, payload=''):
    sent.append((node, suffix, payload))
    return 200


async def fake_assistant(method, path, **kw):
    assistant_calls.append((method, path, kw))
    if path == '/mcp/ask':
        return {'accepted': True, 'question': kw['json']['question'], 'expires_on': '2026-11-26'}
    if path == '/mcp/asks':
        return {'asks': [{'question': '晚饭吃了什么', 'status': 'asked'}]}
    return {'name': kw['params']['name'], 'times_seen': 3}


ebo_mcp._robots, ebo_mcp._cmd, ebo_mcp._assistant = fake_robots, fake_cmd, fake_assistant


def text(result):
    return result.content[0].text


async def main():
    async with Client(ebo_mcp.mcp) as client:
        tools = {t.name: t for t in await client.list_tools()}
        assert 'ebo_listen' not in tools
        for name in ('ebo_ask_mom', 'ebo_check_asks', 'ebo_seen', 'ebo_move', 'ebo_look'):
            assert name in tools, name
        assert tools['ebo_check_asks'].annotations.read_only_hint is True
        assert tools['ebo_seen'].annotations.read_only_hint is True
        assert not (tools['ebo_ask_mom'].annotations and tools['ebo_ask_mom'].annotations.read_only_hint)

        # 充电座检查真的生效（以前在 FastMCP 3+/4 上被悄悄跳过）
        ebo_mcp._last_look['ebo'] = __import__('time').time()
        r = await client.call_tool('ebo_move', {'direction': 'forward'})
        assert 'charging base' in text(r) and not sent, (text(r), sent)
        robot['state'] = {'charging': 'false', 'docked': 'false'}
        r = await client.call_tool('ebo_move', {'direction': 'forward', 'speed': 99, 'seconds': 9})
        assert sent and sent[-1][1] == 'move/vector', sent
        payload = json.loads(sent[-1][2])
        assert payload['ly'] == -ebo_mcp.MAX_SPEED and payload['hold'] == ebo_mcp.MAX_SECONDS, payload

        r = await client.call_tool('ebo_ask_mom', {'question': '晚饭吃了什么'})
        assert '晚饭吃了什么' in text(r) and assistant_calls[-1][:2] == ('POST', '/mcp/ask')
        r = await client.call_tool('ebo_check_asks', {})
        assert r.data['asks'][0]['status'] == 'asked'
        r = await client.call_tool('ebo_seen', {})
        assert assistant_calls[-1][2]['params'] == {'name': '妈妈', 'day': 'today'} and r.data['times_seen'] == 3

        # 12-05：机器人上报停了，Engine 给的是 6 小时前的“3%、没在充电”。ebo_list / ebo_state 要说出来
        now = __import__('time').time()
        robot['state'] = {'charging': 'false', 'docked': 'true', 'battery': 3, 'state_at': now - 6 * 3600}
        r = await client.call_tool('ebo_list', {})
        assert 'STALE' in text(r) and '360 min' in text(r), text(r)
        r = await client.call_tool('ebo_state', {})
        assert r.data['state_age_s'] >= 6 * 3600 - 5 and 'STALE' in r.data['state_note'], r.data
        robot['state'] = {'charging': 'true', 'docked': 'true', 'state_at': now - 1}
        assert 'STALE' not in text(await client.call_tool('ebo_list', {}))
        assert 'state_note' not in (await client.call_tool('ebo_state', {})).data

        # 12-04：一次“现场画面”其实是 90 分钟前的最后一帧。要说明，而且不算看过（不能凭旧画面开车）
        async def fake_get(path, **kw):
            return types.SimpleNamespace(status_code=200, content=b'\xff\xd8\xff\xe0jpeg')
        ebo_mcp._get = fake_get
        robot['video_health'] = {'last_frame_at': now - 90 * 60}
        ebo_mcp._last_look.clear()
        r = await client.call_tool('ebo_look', {})
        notes = [c.text for c in r.content if getattr(c, 'type', '') == 'text']
        assert any(c.type == 'image' for c in r.content) and notes and 'STALE' in notes[0] and '90 min' in notes[0], r
        assert 'ebo' not in ebo_mcp._last_look
        robot['video_health'] = {'last_frame_at': now - 1}
        r = await client.call_tool('ebo_look', {})
        assert [c.type for c in r.content] == ['image'] and 'ebo' in ebo_mcp._last_look, r

asyncio.run(main())
print('all ebo_mcp tests passed')
