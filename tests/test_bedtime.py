"""睡前陪聊的谈资要轮着来：乒乓隔一晚一条、每晚两类新鲜事轮换、节气节日自己算、前几晚聊过的不再搜；
家里写的资料（捎的话说过就不再说、回忆话头、不要提的人和事）从 data/ 里读，村名这些不能写进公开的代码。"""
import json, re, sys, tempfile, types
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.modules.setdefault('qwen_text', types.ModuleType('qwen_text'))
sys.modules['qwen_text'].QwenText = object

import bedtime
from bedtime import Bedtime, load_family, family_places, plan_kinds, solar_terms, occasion

TZ = ZoneInfo('Asia/Shanghai')

# --- 节气：寿星公式 + 修正表，对几个查得到的日子 ---
terms = {f'{year}{name}': day for year in (2025, 2026, 2027, 2028) for day, name in solar_terms(year)}
for key, want in {'2025冬至': date(2025, 12, 21), '2026小寒': date(2026, 1, 5), '2026立春': date(2026, 2, 4),
                  '2026雨水': date(2026, 2, 18), '2026清明': date(2026, 4, 5), '2026立秋': date(2026, 8, 7),
                  '2026立冬': date(2026, 11, 7), '2026小雪': date(2026, 11, 22), '2026大雪': date(2026, 12, 7),
                  '2026冬至': date(2026, 12, 22), '2027小寒': date(2027, 1, 5), '2027大寒': date(2027, 1, 20),
                  '2027立春': date(2027, 2, 4), '2027春分': date(2027, 3, 21), '2027夏至': date(2027, 6, 21),
                  '2028清明': date(2028, 4, 4)}.items():
    assert terms[key] == want, (key, terms[key], want)
for year in (2026, 2027, 2028):
    days = [d for d, _ in solar_terms(year)]
    assert len(days) == 24 and days == sorted(days), year

# 只在当天：节日优先于节气
assert occasion(date(2026, 12, 7)) == ('大雪', '节气')
assert occasion(date(2026, 12, 6)) is None and occasion(date(2026, 12, 8)) is None
assert occasion(date(2026, 12, 22)) == ('冬至', '节气')
assert occasion(date(2027, 1, 15)) == ('腊八', '节日')
assert occasion(date(2027, 2, 4)) == ('立春', '节气') and occasion(date(2027, 2, 5)) == ('除夕', '节日')

# --- 轮换：两周里看 ---
ALL = {'老家', '水果', '本地', '热门'}
start = date(2026, 12, 1)
nights = [plan_kinds(start + timedelta(days=k), ALL) for k in range(14)]
for kinds in nights:
    fresh = [k for k in kinds if k in ALL]
    assert len(fresh) == 2 and len(set(fresh)) == 2, kinds
    assert kinds.count('乒乓') <= 1, kinds
pingpong = [('乒乓' in kinds) for kinds in nights]
assert sum(pingpong) == 7 and not any(a and b for a, b in zip(pingpong, pingpong[1:])), pingpong   # 隔一晚
counts = {k: sum(k in kinds for kinds in nights) for k in ALL}
assert counts == {'老家': 8, '水果': 8, '本地': 8, '热门': 4}, counts
assert '节气' in plan_kinds(date(2026, 12, 7), ALL) and '节气' not in plan_kinds(date(2026, 12, 6), ALL)
assert sum('节气' in plan_kinds(date(2026, 12, 1) + timedelta(days=i), ALL) for i in range(31)) == 2   # 大雪、冬至
# 没写住在哪、老家在哪：只剩水果和热门
assert all(set(k for k in plan_kinds(start + timedelta(days=i), {'水果', '热门'}) if k in ALL) == {'水果', '热门'}
           for i in range(7))

# --- 家里写的资料 ---
tmp = Path(tempfile.mkdtemp())
family_file = tmp / 'bedtime_family.txt'
family_file.write_text('\ufeff# 注释\n【地方】\n住在：甲市\n老家:乙省丁市丙县\n\n【喜好】\n- 喜欢吃水果\n喜欢孙颖莎\n'
                       '【回忆话头】\n- 话头一\n- 话头二\n【捎的话】\n# 一行一句\n- 姐姐那边下雪了\n'
                       '【不要提】\n- 某某人\n', encoding='utf-8')
family = load_family(family_file)
assert family['喜好'] == ['喜欢吃水果', '喜欢孙颖莎'] and family['捎的话'] == ['姐姐那边下雪了'], family
assert family_places(family) == {'住在': '甲市', '老家': '乙省丁市丙县'}
assert load_family(tmp / 'missing.txt') == {}


class Client:
    """每类一个请求：按 system 里要的那一类给答案；答案是异常就抛出来"""
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def chat_json_first(self, models, system, user, max_tokens, temperature=0, search=False):
        kind = re.search(r'"kind": "(.+?)"', system).group(1)
        self.calls.append((kind, system, user, search))
        answer = self.answers.get(kind)
        if isinstance(answer, tuple):          # 一次次不一样：按顺序给
            answer, self.answers[kind] = answer[0], answer[1:] or ([],)
        if isinstance(answer, Exception):
            raise answer
        return models[0], {'items': answer or []}


def make(answers=None, family_path=family_file):
    config = types.SimpleNamespace(
        qwen_api_key='', qwen_region='cn', home_timezone='Asia/Shanghai', bedtime_hours='21:30-0:30',
        bedtime_prepare_time='20:30', bedtime_dir=str(tmp / 'bedtime'), bedtime_family_path=str(family_path),
        bedtime_name='妈妈', bedtime_model='qwen-plus', timers_path='', weather_city='天气城')
    return Bedtime(config, offer=lambda prompt, context: True, client=Client(answers or {}))


def story(kind, topic):
    return {'kind': kind, 'date': '2026-12-06', 'topic': topic, 'story': f'{topic}的两三句。'}


# 12-18 晚上：轮到 老家+水果，偶数晚有乒乓，也是三晚一次的回忆
night = datetime(2026, 12, 18, 20, 30, tzinfo=TZ)
assert plan_kinds(night.date(), ALL) == ['老家', '水果', '乒乓'] and night.date().toordinal() % 3 == 0
old = tmp / 'bedtime' / '2026-12-17.json'
old.parent.mkdir(parents=True)
old.write_text(json.dumps({'items': [story('乒乓', '昨晚的乒乓')]}, ensure_ascii=False), encoding='utf-8')
b = make({'乒乓': [story('乒乓', '莎莎一'), story('乒乓', '莎莎二')], '老家': [story('热门', '标错类的老家事')],
          '水果': [{'kind': '水果', 'story': ''}, story('水果', '砂糖橘上市')], '热门': [story('热门', '没轮到')]})
items = b.prepare(night)
# 每类最多一条，按请求的类记（模型标错类也算那类），没轮到的类根本不搜
assert [(i['kind'], i['topic']) for i in items] == [('老家', '标错类的老家事'), ('水果', '砂糖橘上市'), ('乒乓', '莎莎一')], items
calls = {kind: (system, user, search) for kind, system, user, search in b.client.calls}
assert sorted(calls) == sorted(['老家', '水果', '乒乓']) and all(c[2] for c in calls.values())
system, user, _ = calls['老家']
assert '2026年12月18日' in user and '请搜索：乙省丁市最近一周的新鲜事' in user, user
assert '乙省丁市丙县' in system and '昨晚的乒乓' in system and '喜欢吃水果' in system and '最近一周' in system, system
assert '最近一周' in calls['水果'][0] and '最近三天' in calls['乒乓'][0] and '孙颖莎' in calls['乒乓'][1] and '孙颖莎' not in calls['老家'][1]
saved = json.loads((tmp / 'bedtime' / '2026-12-18.json').read_text(encoding='utf-8'))
assert saved['kinds'] == ['老家', '水果', '乒乓'] and len(saved['items']) == 3
# 12-19 轮到 本地+热门：一类出错不耽误另一类；全都没有才算失败（10 分钟后重试）
night19 = datetime(2026, 12, 19, 20, 30, tzinfo=TZ)
partial = make({'本地': RuntimeError('boom'), '热门': [story('热门', '萌宠')]}).prepare(night19)
assert [(i['kind'], i['topic']) for i in partial] == [('热门', '萌宠')], partial
try:
    make({'本地': RuntimeError('boom'), '乒乓': [story('乒乓', '单数晚上没有乒乓')]}).prepare(night19)
    raise AssertionError('should have failed')
except RuntimeError as exc:
    assert 'no items' in str(exc)
(tmp / 'bedtime' / '2026-12-19.json').unlink()
flaky = make({'本地': ([], [story('本地', '第二次才搜到')]), '热门': []})
assert [(i['kind'], i['topic']) for i in flaky.prepare(night19)] == [('本地', '第二次才搜到')]
assert [c[0] for c in flaky.client.calls].count('热门') == 2      # 空的再搜一次，就一次
(tmp / 'bedtime' / '2026-12-19.json').unlink()

# 今晚：捎的话在最前，回忆在最后；开场先带话
late = datetime(2026, 12, 18, 22, 0, tzinfo=TZ)
kinds = [i['kind'] for i in b.items(late)]
assert kinds == ['家里', '老家', '水果', '乒乓', '回忆'], kinds
context = b.night_context(late)
assert '1. 【家里】姐姐托你带的话：“姐姐那边下雪了”' in context and '【回忆】聊从前的话头：话头' in context
assert '喜欢孙颖莎' in context and '某某人' not in context          # 不要提的单独放在 family_note
assert '姐姐让我跟你说' in b.offer_prompt(late)
b.mark_said(late)
b.mark_said(late)                                                  # 同一晚问两次不重复记
assert (tmp / 'bedtime' / 'said.txt').read_text(encoding='utf-8') == '2026-12-18\t姐姐那边下雪了\n'
after_midnight = datetime(2026, 12, 19, 0, 20, tzinfo=TZ)          # 还算 12-18 晚上：她再问能接上
assert b.messages(after_midnight) == ['姐姐那边下雪了']
next_night = datetime(2026, 12, 19, 22, 0, tzinfo=TZ)
assert b.messages(next_night) == [] and b.memory_hook(next_night) == ''    # 带过的不再带；回忆三晚一次
# 没有捎的话：用第一件谈资吊胃口
assert '吊个胃口' in b.offer_prompt(next_night) or '陪她聊聊天' in b.offer_prompt(next_night)

# 不要提：白天晚上都带
note = b.family_note()
assert '某某人' in note and '一句都不要提' in note
no_family = make(family_path=tmp / 'missing.txt')
assert no_family.family_note() == '' and no_family.messages(late) == [] and no_family.memory_hook(late) == ''
requests = no_family.pack_requests(datetime(2026, 12, 14, 20, 30, tzinfo=TZ))   # 那晚轮到本地
assert any('天气城' in user for _, _, user in requests) and '老家' not in [k for k, _, _ in requests]      # 没写住哪就用天气城市；没写老家就不搜老家
assert '今晚没准备到新鲜谈资' in make(family_path=tmp / 'missing.txt').night_context(
    datetime(2026, 12, 20, 22, 0, tzinfo=TZ))

# 公开仓库：家里的地名、不要提的人只在 data/ 里。拿本机的家庭资料来对（不把那些词写进这个测试）；没有这个文件就跳过
source = (ROOT / 'bedtime.py').read_text(encoding='utf-8') + (ROOT / 'bedtime_family.example.txt').read_text(
    encoding='utf-8')
real = load_family(ROOT / 'data' / 'bedtime_family.txt')
private = {line.split('（')[0].strip() for line in real.get('不要提', [])}
for value in family_places(real).values():
    private |= {part for part in re.split('[省市县区]', value) if len(part) >= 2}
for line in real.get('老家和从前', []) + real.get('回忆话头', []):
    private |= {w for w in re.findall('([一-鿿]{2})[村县镇]', line) if not set(w) & set('个两一这那同本')}  # 不要“两个村”
for word in private:
    assert word not in source, f'a private word from data/bedtime_family.txt is in public code: {len(word)} chars'

# 对话说明里带上 family_note
for name in ('asr_realtime', 'audio_utils', 'config', 'qwen_realtime', 'ebo_transport', 'standby_voice', 'state'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules['asr_realtime'].RealtimeTranscriber = object
sys.modules['audio_utils'].EndOfTurnDetector = lambda **k: None
sys.modules['audio_utils'].resample_24k_to_16k = lambda pcm: pcm
sys.modules['config'].Config = sys.modules['config'].Profile = object
sys.modules['qwen_realtime'].QwenRealtimeClient = sys.modules['qwen_realtime'].QwenConfig = object
sys.modules['ebo_transport'].Speaker = sys.modules['ebo_transport'].TranscriptStore = object
sys.modules['ebo_transport'].AssistantOutputStore = object
sys.modules['standby_voice'].has_wake_word = sys.modules['standby_voice'].loose_wake_word = lambda *a: False
sys.modules['standby_voice'].valid_reply_text = lambda t: bool(t)
sys.modules['standby_voice'].collapse_repeats = lambda t: t
sys.modules['state'].RuntimeState = object
from conversation import Conversation

conv = Conversation.__new__(Conversation)
conv.config = types.SimpleNamespace(instructions='你是猫猫。')
conv.profile = types.SimpleNamespace(id='mother', display_name='妈妈')
conv.memory_context = conv.night_context = conv.opening_prompt = conv.spoken_first = conv.spoken_first_note = ''
conv.family_note = note
assert '某某人' in conv._instructions()
conv.family_note = ''
assert '某某人' not in conv._instructions()

print('bedtime ok')
