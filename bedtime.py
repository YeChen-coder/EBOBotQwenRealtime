"""睡前陪聊：晚上像小姐妹一样陪妈妈闲聊八卦，不催睡觉。

妈妈睡得晚（12 点、一两点），就睡在客厅沙发上。三件事：
1. 每晚 20:30 准备“今晚谈资”，按日期轮着来，不让哪一类天天出现（以前每晚两条孙颖莎，开场句句是乒乓，她多半不听）：
   - 千问文字模型联网搜：本地新鲜事、老家新鲜事、应季水果、网上轻松的热门（剧、综艺、萌宠），每晚轮到两类；
     孙颖莎（她喜欢，顺带磕莎头 CP）隔一晚一条，不讲比分（比赛她自己看）；节气、传统节日当天加一条老讲究。
     前几晚聊过的标题一起给模型，别重复。过滤掉坏消息和学校/学生/家长（她是老师，晚上不想听工作的事）。
     存到 /data/bedtime/日期.json。
   - 家里写的（/data/bedtime_family.txt，不进 git，格式见 bedtime_family.example.txt，每次用都重新读）：
     姐姐捎的话（说过一晚就不再说）、聊从前的话头（大约三晚一条）、她的喜好、住在哪老家在哪、哪些人和事一句都不要提。
2. 陪聊时段（默认 21:30 到 0:30）里，客厅里最近看到过人、又没在聊天，就主动轻轻搭一句：用今晚谈资第 1 件起头，
   有姐姐捎的话就先带话。每晚只问一次，不要就不再问。
3. 陪聊时段里开始的任何一场对话都带上夜聊的口吻和今晚的谈资：她自己叫醒它也一样。
   “不要提”的人和事白天也不提（跟妈妈、或认不出是谁的时候），见 family_note。
"""
from __future__ import annotations
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import timers
from qwen_text import QwenText

LOG = logging.getLogger('ebo-bedtime')

WEEKDAYS = '一二三四五六日'
SEEN_RECENTLY = 600                    # 10 分钟内客厅里看到过人，才算她还醒着在沙发上
PREPARE_RETRY = 600
RECENT_NIGHTS = 5                      # 前几晚聊过的标题给模型，别重复
MAX_MESSAGES = 2                       # 一晚最多带几句姐姐捎的话

# 每晚轮到两类新鲜事：从 2×(日期序号) 开始连着取两个。七天一轮：老家、水果、本地各 4 晚，热门 2 晚；
# 相邻两个都不一样（包括 热门 → 老家 接回开头），所以每晚两类不重样
FRESH_CYCLE = ('老家', '水果', '本地', '老家', '水果', '本地', '热门')

# 每类单独搜一次（并行）：几类放进一次搜索，搜到的几乎全是孙颖莎，老家、水果都是空的（12-05 实测）。
# want 是要什么，search 是给搜索的那句话（搜索按用户那句去搜），fresh 是要多新
KINDS = {
    '本地': ('{city}最近的新鲜事——新开的店、地铁公交、展览活动、天气变化、街头应季的小吃之类',
             '{city}本地最近的新鲜事', '只用最近三天内的报道，旧闻不要。'),
    # 县太小，三天内常常一条新闻都没有（12-05 实测两晚都空）：按市去搜、放宽到一周，县里有就优先写县里的
    '老家': ('{name}的老家{hometown}和所在的市最近的新鲜事——天气、下雪、集市庙会、特产小吃、新变化之类；县里没有就写市里的',
             '{hometown_city}最近一周的新鲜事', '只用最近一周内的报道，旧闻不要。'),
    '水果': ('最近当季的水果——什么上市了、哪儿产的好吃、怎么挑、怎么吃（她爱吃水果）',
             '{month}月当季水果 上市', '最近一周的报道都行。'),
    '热门': ('今天网上真实在传的轻松话题——热播剧、综艺、明星八卦、萌宠、有趣的社会新闻',
             '今天网上的轻松热门话题', '只用最近三天内的报道，旧闻不要。'),
    '乒乓': ('孙颖莎最近的动态（可以顺带她和王楚钦的“莎头”CP，王楚钦只是顺带）。比赛她多半自己看过了，'
             '不讲比分和赛果，讲赛场内外的趣事、采访里有意思的话、莎头同框',
             '孙颖莎最新动态', '只用最近三天内的报道，旧闻不要。'),
    '节气': ('今天（{month}月{day}日）是{occasion}——讲讲这个节气{region}的老讲究、吃什么、老话',
             '{occasion}节气 北方习俗 吃什么', '这条不用新闻，常识就行，不要编具体的人和事。'),
    '节日': ('今天（{month}月{day}日）是{occasion}——讲讲这个节日{region}的老讲究、吃什么、老话',
             '{occasion} 北方习俗 吃什么', '这条不用新闻，常识就行，不要编具体的人和事。'),
}

PACK_SYSTEM = """你在给家里的陪伴机器人准备今晚陪{name}睡前闲聊的“谈资”，要联网搜索。
{prefs}这次只准备一类，最多 1 条；搜不到可信的内容就输出 {{"items": []}}：
- {kind}：{want}
只输出 JSON：{{"items": [{{"kind": "{kind}", "date": "搜到的报道日期", "topic": "一句话标题", "story": "..."}}]}}
- {fresh}
- 老老实实讲那件事本身，不要硬扯孙颖莎、莎头，不要自己加梗。
- 一切以搜索结果为准，搜不到的不要编。拿不准的细节（谁说了什么、谁转发了）不要写，
  热搜排名、播放量、点赞数、价格这类数字不要写。
- story 两三句，用第三人称客观转述这件事，不要写“我今早路过”“我刷到”这种第一人称经历。
- 不要：灾难、事故、犯罪、死亡、疾病和健康恐吓、政治、战争、国际冲突、吵架撕扯的负面新闻；
  不要学校、学生、家长、老师、考试、教育相关的（她是老师，晚上不想听工作的事）。{recent}"""

NIGHT_RULES = """
现在是晚上，{name}在客厅沙发上歇着，一天忙完了，她一般十二点到一两点在沙发上睡。这段时间你是陪她晚上闲聊的小伙伴，像小姐妹聊八卦一样轻松：
- 语气放轻、放慢，每次一两句，别长篇大论。她白天说了一天话、嗓子累：多是你讲、她听；
  要问就问一句话能答的家常，比如今天吃了什么水果、晚饭吃的啥。
- 可以聊下面“今晚的谈资”，一次只说一件，看她感不感兴趣：感兴趣就顺着多聊几句、问问她怎么看；
  不感兴趣就换一件，或者听她聊她想聊的。她喜欢孙颖莎，但乒乓球一晚上聊一回就够了，别老往乒乓上扯。
- 网上看来的谈资：说的时候用“我听说”“好像是”，不报具体数字和排名；她问细节你不知道，就说不太清楚。
- 【家里】是姐姐托你带的话：用“姐姐让我跟你说……”照原意带到，不添油加醋、不编细节。
- 【回忆】是聊她从前的话头：轻轻问一句，她愿意讲就听着、顺着接两句；不想讲就换话题。不要自己编她从前的事。
- 不要主动提学校、学生、家长、上课这些工作上的事（就算你记得她工作上的事，晚上也不提）。
  她自己吐槽起学生、家长、学校：只回一句站在她这边的体贴话（比如“这么晚了还为他们闹心，不值当”），
  然后在同一句回答里直接讲一件今晚谈资里还没聊过的事，把话题换走（不要只说“跟你说个好玩的”就停下）。
  绝对不要问是谁、怎么回事、发生了什么，
  不要让她再讲一遍糟心事；她要是还想说，就安静听着、简单附和，不分析、不出主意。
- 不要催她睡觉，不要说“你该睡了”“早点休息”“别熬夜”。她回话越来越短、像是困了，你就少问问题、简单应和，让她安静下来。
- 她说要睡了，就轻轻道声晚安，不再开新话题。
"""

FAMILY_FACTS = '家里人告诉你的{name}的事（聊到了自然地用，不要一股脑全说出来）：\n{facts}\n'

# 白天晚上都带（runtime.start：跟妈妈、或认不出是谁的时候）
FAMILY_NOTE = ('\n家里人特意交代：下面这些人和事一句都不要提（不要主动说，也不要拿来举例、打比方、开玩笑）；'
               '对方自己提起，只轻轻应一声，不追问、不评价，接着换个轻松的话题：\n{avoid}\n')

OFFER_PROMPT = (
    '现在是晚上，{name}在客厅沙发上歇着。你主动轻轻跟她搭句话：{opener}'
    '一两句话就好，语气轻，像小伙伴凑过去说悄悄话。'
    '她要是说不用、不想听、在忙，就说一声“好嘞，那我安静陪着你”，之后别再提、别再问；她想听就顺着往下聊。'
)
OPENERS = {
    '家里': '先把姐姐托你带的话带到（今晚谈资第 1 件：“姐姐让我跟你说……”，照原意说），再问她要不要听你说说今天听来的新鲜事。',
    '回忆': '用今晚谈资第 1 件起个头，轻轻问她一句。',
    'news': '用今晚谈资第 1 件起头，只提一句、吊个胃口，别展开，问她要不要听；她想听就从那件开始讲。',
    'none': '问她要不要听你说说今天听来的新鲜事，或者就陪她聊聊天。',
}

# 二十四节气，寿星公式：日 = [Y×0.2422 + C] − L（Y 年份后两位，L 闰年数，1、2 月用 Y−1 算），C 是 21 世纪的值
SOLAR_TERMS = (('小寒', 5.4055), ('大寒', 20.12), ('立春', 3.87), ('雨水', 18.73), ('惊蛰', 5.63), ('春分', 20.646),
               ('清明', 4.81), ('谷雨', 20.1), ('立夏', 5.52), ('小满', 21.04), ('芒种', 5.678), ('夏至', 21.37),
               ('小暑', 7.108), ('大暑', 22.83), ('立秋', 7.5), ('处暑', 23.13), ('白露', 7.646), ('秋分', 23.042),
               ('寒露', 8.318), ('霜降', 23.438), ('立冬', 7.438), ('小雪', 22.36), ('大雪', 7.18), ('冬至', 21.94))
TERM_FIX = {(2008, '小满'): 1, (2016, '小暑'): 1, (2019, '小寒'): -1, (2021, '冬至'): -1, (2026, '雨水'): -1,
            (2082, '大寒'): 1, (2084, '春分'): 1, (2089, '霜降'): 1, (2089, '立冬'): 1}

# 农历节日的公历日期（12-05 查万年历核对过；腊八、小年按北方腊月廿三）。只到 2028 年元宵，之后要补
FESTIVALS = {
    date(2027, 1, 15): '腊八', date(2027, 1, 30): '小年', date(2027, 2, 5): '除夕', date(2027, 2, 6): '春节',
    date(2027, 2, 20): '元宵节', date(2027, 6, 9): '端午节', date(2027, 8, 8): '七夕', date(2027, 9, 15): '中秋节',
    date(2028, 1, 4): '腊八', date(2028, 1, 19): '小年', date(2028, 1, 25): '除夕', date(2028, 1, 26): '春节',
    date(2028, 2, 9): '元宵节',
}

def _minutes(text: str) -> int:
    hour, _, minute = text.strip().partition(':')
    return int(hour) * 60 + int(minute or 0)


def parse_window(text: str) -> tuple[int, int]:
    """'21:30-0:30' -> 一天里的分钟数（开始, 结束），可以跨午夜；也认 '23-2'"""
    start, _, end = (text or '21:30-0:30').partition('-')
    return _minutes(start), _minutes(end)


def solar_terms(year: int) -> list[tuple[date, str]]:
    """这一年二十四节气的公历日期（2001~2099 年）"""
    y = year % 100
    days = []
    for n, (name, c) in enumerate(SOLAR_TERMS):
        month = n // 2 + 1
        leap = (y - 1) // 4 if month <= 2 else y // 4
        days.append((date(year, month, int(y * 0.2422 + c) - leap + TERM_FIX.get((year, name), 0)), name))
    return days


def occasion(day: date) -> tuple[str, str] | None:
    """今天是不是传统节日或节气：(名字, '节日'|'节气')，节日优先。只在当天带一晚（“今天冬至，吃饺子了没”）"""
    if day in FESTIVALS:
        return FESTIVALS[day], '节日'
    return next(((name, '节气') for when, name in solar_terms(day.year) if when == day), None)


def plan_kinds(day: date, available: set[str]) -> list[str]:
    """今晚联网搜哪几类：轮到的两类新鲜事 + 节气/节日（当天才有）+ 乒乓（隔一晚）"""
    n = day.toordinal()
    cycle = [k for k in FRESH_CYCLE if k in available]
    kinds: list[str] = []
    for step in range(len(cycle)):
        kind = cycle[(2 * n + step) % len(cycle)]
        if kind not in kinds:
            kinds.append(kind)
        if len(kinds) == 2:
            break
    today = occasion(day)
    if today:
        kinds.append(today[1])
    if n % 2 == 0:
        kinds.append('乒乓')
    return kinds


def load_family(path: str | Path) -> dict[str, list[str]]:
    """家里写的资料：【标题】下面一行一条（开头的 - 可有可无），# 开头是注释。读不到就当没有"""
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeDecodeError):
        return {}
    family: dict[str, list[str]] = {}
    section = ''
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('【') and '】' in line:
            section = line[1:line.index('】')].strip()
            continue
        item = line.lstrip('-－·•* ').strip()
        if section and item:
            family.setdefault(section, []).append(item)
    return family


def family_places(family: dict[str, list[str]]) -> dict[str, str]:
    """【地方】里的“住在：……”“老家：……” -> {'住在': ..., '老家': ...}"""
    places = {}
    for line in family.get('地方', []):
        key, sep, value = line.replace('：', ':').partition(':')
        if sep and value.strip():
            places[key.strip()] = value.strip()
    return places


class Bedtime:
    def __init__(self, config, offer: Callable[[str, str], bool],
                 someone_here: Callable[[float], bool] | None = None, client: QwenText | None = None):
        self.config = config
        self.offer = offer   # offer(开场提示, 夜聊说明) -> 是否开口了（忙、安静模式时返回 False）
        self.someone_here = someone_here   # someone_here(秒) -> 这么久内客厅里看到过人；None = 不看
        self.client = client or QwenText(config.qwen_api_key, config.qwen_region, timeout=120)
        self.tz = ZoneInfo(config.home_timezone) if config.home_timezone else None
        self.window_start, self.window_end = parse_window(config.bedtime_hours)
        self.prepare_at = _minutes(config.bedtime_prepare_time)
        self.dir = Path(config.bedtime_dir)
        self.family_path = Path(config.bedtime_family_path)
        self.said_path = self.dir / 'said.txt'   # 带到过的捎的话：“晚上日期<Tab>原话”
        self.name = config.bedtime_name
        self.next_prepare_try = 0.0
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def _now(self) -> datetime:
        return datetime.now(self.tz)

    @staticmethod
    def evening(now: datetime) -> datetime:
        """凌晨 1 点还算“昨晚”"""
        return now - timedelta(days=1) if now.hour < 12 else now

    def in_hours(self, now: datetime | None = None) -> bool:
        now = now or self._now()
        minute = now.hour * 60 + now.minute
        if self.window_start <= self.window_end:
            return self.window_start <= minute < self.window_end
        return minute >= self.window_start or minute < self.window_end

    def _preparing(self, now: datetime) -> bool:
        """从准备时间到陪聊结束（可以跨午夜）"""
        minute = now.hour * 60 + now.minute
        if self.prepare_at <= self.window_end:
            return self.prepare_at <= minute < self.window_end
        return minute >= self.prepare_at or minute < self.window_end

    def _path(self, now: datetime) -> Path:
        return self.dir / (self.evening(now).strftime('%Y-%m-%d') + '.json')

    def family(self) -> dict[str, list[str]]:
        return load_family(self.family_path)

    def _places(self, family: dict[str, list[str]]) -> tuple[str, str]:
        """(住在哪, 老家在哪)：住在哪没写就用天气播报的城市"""
        places = family_places(family)
        return places.get('住在') or getattr(self.config, 'weather_city', ''), places.get('老家', '')

    def stored(self, now: datetime | None = None) -> list[dict]:
        """联网准备好的今晚谈资"""
        try:
            return json.loads(self._path(now or self._now()).read_text(encoding='utf-8'))['items']
        except (OSError, ValueError, KeyError):
            return []

    def _said(self) -> dict[str, str]:
        """带到过的捎的话 -> 哪天晚上带的"""
        try:
            lines = self.said_path.read_text(encoding='utf-8').splitlines()
        except OSError:
            return {}
        said: dict[str, str] = {}
        for line in lines:
            day, sep, text = line.partition('\t')
            if sep and text:
                said.setdefault(text, day)
        return said

    def messages(self, now: datetime | None = None, family: dict | None = None) -> list[str]:
        """姐姐捎的话：以前的晚上带到过的不再带；今晚带过的还留着（她再问能接上）"""
        tonight = self.evening(now or self._now()).strftime('%Y-%m-%d')
        said = self._said()
        family = self.family() if family is None else family
        return [m for m in family.get('捎的话', []) if said.get(m, tonight) >= tonight][:MAX_MESSAGES]

    def mark_said(self, now: datetime | None = None):
        """主动开口以后，今晚的捎的话就算带到了"""
        now = now or self._now()
        said = self._said()
        new = [m for m in self.messages(now) if m not in said]
        if new:
            self.dir.mkdir(parents=True, exist_ok=True)
            tonight = self.evening(now).strftime('%Y-%m-%d')
            with self.said_path.open('a', encoding='utf-8') as file:
                file.writelines(f'{tonight}\t{m}\n' for m in new)

    def memory_hook(self, now: datetime | None = None, family: dict | None = None) -> str:
        """聊从前的话头：大约三晚一条，轮着用"""
        n = self.evening(now or self._now()).date().toordinal()
        hooks = (self.family() if family is None else family).get('回忆话头', [])
        return hooks[(n // 3) % len(hooks)] if hooks and n % 3 == 0 else ''

    def items(self, now: datetime | None = None) -> list[dict]:
        """今晚的谈资：姐姐捎的话在最前，然后是联网准备的，最后是聊从前的话头"""
        now = now or self._now()
        family = self.family()
        hook = self.memory_hook(now, family)
        return ([{'kind': '家里', 'topic': m, 'story': ''} for m in self.messages(now, family)]
                + self.stored(now)
                + ([{'kind': '回忆', 'topic': hook, 'story': ''}] if hook else []))

    def recent_topics(self, now: datetime) -> list[str]:
        """前几晚准备过的标题"""
        tonight = self._path(now).name
        topics = []
        for path in sorted(p for p in self.dir.glob('*.json') if p.name < tonight)[-RECENT_NIGHTS:]:
            try:
                topics += [i['topic'] for i in json.loads(path.read_text(encoding='utf-8'))['items']]
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return topics

    def pack_requests(self, now: datetime) -> list[tuple[str, str, str]]:
        """今晚要搜的几类，每类一个请求：[(类, system, user)]"""
        day = self.evening(now).date()
        family = self.family()
        city, hometown = self._places(family)
        available = {'水果', '热门'} | ({'本地'} if city else set()) | ({'老家'} if hometown else set())
        today = occasion(day)
        fill = dict(name=self.name, city=city, hometown=hometown, month=day.month, day=day.day,
                    hometown_city=hometown[:hometown.index('市') + 1] if '市' in hometown else hometown,
                    region=f'北方（{hometown}一带）' if hometown else '北方', occasion=today[0] if today else '')
        prefs = '；'.join(family.get('喜好', []))
        recent = self.recent_topics(now)
        requests = []
        for kind in plan_kinds(day, available):
            want, search, fresh = (text.format(**fill) for text in KINDS[kind])
            system = PACK_SYSTEM.format(
                name=self.name, kind=kind, want=want, fresh=fresh,
                prefs=f'{self.name}的喜好（家里人说的）：{prefs}\n' if prefs else '',
                recent=('\n- 最近几晚已经准备过下面这些，同一件事别再写，换新的：\n' + '\n'.join(f'  · {t}' for t in recent))
                if recent else '')
            user = f'今天是{day.year}年{day.month}月{day.day}日，星期{WEEKDAYS[day.weekday()]}。请搜索：{search}'
            requests.append((kind, system, user))
        return requests

    def _search(self, request: tuple[str, str, str]) -> tuple[str, str, dict | None]:
        """搜一类：(类, 模型, 第一条)；搜不到或出错是 None，不耽误别的类。
        同一句话每次搜到的不一样（老家实测 4 次里 1 次空）：空的再搜一次"""
        kind, system, user = request
        model = ''
        for attempt in (1, 2):
            try:
                model, result = self.client.chat_json_first(
                    tuple(m.strip() for m in self.config.bedtime_model.split(',') if m.strip()),
                    system, user, 1000, temperature=0.3, search=True)
            except Exception as exc:
                LOG.warning('Bedtime topic search for %s failed: %s', kind, exc)
                return kind, model, None
            for i in result.get('items') or []:
                if isinstance(i, dict) and str(i.get('story', '')).strip():
                    return kind, model, {'kind': kind, 'date': str(i.get('date', '')).strip(),
                                         'topic': str(i.get('topic', '')).strip(),
                                         'story': str(i.get('story', '')).strip()}
            LOG.info('No bedtime topic for %s (try %d)', kind, attempt)
        return kind, model, None

    def prepare(self, now: datetime | None = None) -> list[dict]:
        """联网搜今晚的谈资（每类一个请求，一起发），存到 /data/bedtime/日期.json"""
        now = now or self._now()
        day = self.evening(now)
        requests = self.pack_requests(now)
        with ThreadPoolExecutor(max_workers=len(requests), thread_name_prefix='bedtime-search') as pool:
            answers = list(pool.map(self._search, requests))
        kinds = [kind for kind, _, _ in requests]
        items = [item for _, _, item in answers if item]
        if not items:
            raise RuntimeError('no items in the answers')
        model = next(m for _, m, item in answers if item)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._path(now).write_text(json.dumps({'model': model, 'kinds': kinds, 'items': items},
                                              ensure_ascii=False, indent=1), encoding='utf-8')
        for old in sorted(self.dir.glob('*.json'))[:-14]:  # 只留两周
            old.unlink(missing_ok=True)
        LOG.info('Bedtime topics for %s (%s, planned %s): %s', day.strftime('%Y-%m-%d'), model, '/'.join(kinds),
                 ' | '.join(f'[{i["kind"]}] {i["topic"]}' for i in items))
        return items

    @staticmethod
    def _line(item: dict) -> str:
        if item['kind'] == '家里':
            return f'【家里】姐姐托你带的话：“{item["topic"]}”'
        if item['kind'] == '回忆':
            return f'【回忆】聊从前的话头：{item["topic"]}'
        return f'【{item["kind"]}】{item["topic"]}：{item["story"]}'

    def night_context(self, now: datetime | None = None) -> str:
        """加进整场对话说明里的夜聊口吻、家里人说的背景和今晚谈资"""
        items = self.items(now)
        family = self.family()
        facts = family.get('老家和从前', []) + family.get('喜好', [])
        topics = '\n'.join(f'{n}. {self._line(i)}' for n, i in enumerate(items, 1))
        return (NIGHT_RULES.format(name=self.name)
                + (FAMILY_FACTS.format(name=self.name, facts='\n'.join(f'- {f}' for f in facts)) if facts else '')
                + (f'今晚的谈资：\n{topics}\n' if topics
                   else '今晚没准备到新鲜谈资：就陪她聊她想聊的，或者问问她今天吃了什么水果。\n'))

    def family_note(self) -> str:
        """家里交代一句都不要提的人和事（白天晚上都带）"""
        avoid = self.family().get('不要提', [])
        return FAMILY_NOTE.format(avoid='\n'.join(f'- {a}' for a in avoid)) if avoid else ''

    def offer_prompt(self, now: datetime | None = None) -> str:
        items = self.items(now)
        kind = items[0]['kind'] if items else 'none'
        return OFFER_PROMPT.format(name=self.name, opener=OPENERS.get(kind, OPENERS['news']))

    def try_now(self) -> dict:
        """看板“试试睡前聊天”：谈资没准备就先准备，然后马上主动问一次（不管几点、今晚问没问过）"""
        with self.lock:
            if not self.stored():
                self.prepare()
        if not self.offer(self.offer_prompt(), self.night_context()):
            raise RuntimeError('busy')
        self.mark_said()
        return {'topics': [f'[{i["kind"]}] {i["topic"]}' for i in self.items()]}

    def tick(self):
        now = self._now()
        evening = self.evening(now)
        if not self._preparing(now):
            return
        if not self._path(now).exists() and time.monotonic() >= self.next_prepare_try:
            try:
                with self.lock:
                    self.prepare(now)
            except Exception as exc:  # 搜不到也照样问、照样聊，只是没有新鲜谈资
                LOG.warning('Preparing bedtime topics failed (retrying in 10 min): %s', exc)
                self.next_prepare_try = time.monotonic() + PREPARE_RETRY
        key = 'bedtime_offered'
        if not self.in_hours(now) or timers.remaining(self.config.timers_path, key) > 0:
            return
        if self.someone_here is not None and not self.someone_here(SEEN_RECENTLY):
            return
        if self.offer(self.offer_prompt(now), self.night_context(now)):
            LOG.info('Offered bedtime chat')
            self.mark_said(now)
            noon = (evening + timedelta(days=1)).replace(hour=12, minute=0, second=0, microsecond=0)
            timers.save(self.config.timers_path, key, noon.timestamp())

    def run(self):
        while not self.stop_event.wait(20):
            try:
                self.tick()
            except Exception:
                LOG.exception('Bedtime tick failed')

    def start(self):
        LOG.info('Bedtime chat: topics at %02d:%02d, chat window %02d:%02d-%02d:%02d (%s); family notes %s',
                 *divmod(self.prepare_at, 60), *divmod(self.window_start, 60), *divmod(self.window_end, 60),
                 self.config.home_timezone or 'local time',
                 'found' if self.family_path.exists() else f'missing ({self.family_path})')
        self.thread = threading.Thread(target=self.run, name='bedtime', daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
