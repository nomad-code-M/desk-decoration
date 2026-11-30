"""Public news detail cache for the Kindle dashboard.

Only text-only related-news summaries live here. Account balances, local photo
libraries and the swappable middle panel were removed; the dashboard now has a
fixed five-block layout (time, Shenzhen weather, todos, news, agenda).
"""
import copy
import hashlib
import json
import math
import re
import ssl
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path

from store import atomic_json

MAX_REMOTE = 2 * 1024 * 1024
DETAIL_LIFETIME = 48 * 3600
DETAIL_FRESH = 30 * 60
MAX_DETAILS = 100
DETAIL_TZ = timezone(timedelta(hours=8))


def plain_text(value, limit=1200):
    """Render public search snippets as text, never execute or display HTML."""
    if not isinstance(value, str):
        return ''
    class TextOnly(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts = []
            self.hidden = []
        def handle_starttag(self, tag, attrs):
            if tag in ('script', 'style', 'noscript', 'iframe'):
                self.hidden.append(tag)
            elif not self.hidden and tag in ('br', 'p', 'div', 'li'):
                self.parts.append('\n')
        def handle_endtag(self, tag):
            if self.hidden:
                if tag == self.hidden[-1]:
                    self.hidden.pop()
            elif tag in ('p', 'div', 'li'):
                self.parts.append('\n')
        def handle_data(self, data):
            if not self.hidden:
                self.parts.append(data)
    parser = TextOnly()
    parser.feed(value[:24000])
    parser.close()
    text = ''.join(parser.parts)
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]', '', text)
    text = '\n'.join(re.sub(r'\s+', ' ', line).strip() for line in text.splitlines())
    return re.sub(r'\n{3,}', '\n\n', text).strip()[:limit]


def topic_matches(topic, text):
    normalize = lambda value: re.sub(r'[^a-z0-9\u4e00-\u9fff]', '', value.lower())
    topic = normalize(topic)
    text = normalize(text)
    if len(topic) < 2:
        return False
    if topic in text:
        return True
    pairs = {topic[i:i + 2] for i in range(len(topic) - 1)}
    return len(pairs) >= 3 and sum(pair in text for pair in pairs) / len(pairs) >= .6


def safe_url(value):
    value = str(value or '')
    return value if urllib.parse.urlsplit(value).scheme in ('http', 'https') else ''


def stamp(value):
    try:
        if isinstance(value, bool):
            return None
        result = float(value)
        return result if math.isfinite(result) and 0 < result < 4102444800 else None
    except (TypeError, ValueError):
        return None


def news_summaries(raw, topic, current=None):
    current = current or time.time()
    if not isinstance(raw, dict) or raw.get('code') != 0 or not isinstance(raw.get('data'), dict):
        raise ValueError('新闻来源暂不可用，请稍后重试。')
    rows = raw['data'].get('list')
    if not isinstance(rows, list):
        raise ValueError('新闻来源暂不可用，请稍后重试。')
    result = []
    seen = set()
    for row in rows[:10]:
        if not isinstance(row, dict):
            continue
        title = plain_text(row.get('title'), 180)
        summary = plain_text(row.get('intro') or row.get('searchSummary'), 700)
        published = stamp(row.get('ctime'))
        url = safe_url(row.get('url'))
        if not published or not current - 7 * 86400 <= published <= current + 300:
            continue
        if not title or len(summary) < 20 or not url or not topic_matches(topic, title + ' ' + summary):
            continue
        fingerprint = re.sub(r'\W', '', summary).lower()
        if fingerprint in seen or url in seen:
            continue
        seen.update((fingerprint, url))
        result.append(dict(title=title, text=summary, url=url, published_at=published,
                           source=plain_text(row.get('media_show') or row.get('media'), 60) or '新浪新闻'))
        if len(result) == 3:
            break
    if not result:
        raise ValueError('暂未找到足够相关的公开新闻摘要，请稍后重试。')
    return result


def detail_body(item, detail=None, loading=False, error=''):
    title = plain_text(item.get('name'), 150)
    lines = [title, '', '相关新闻摘要']
    if detail and detail.get('articles'):
        for index, article in enumerate(detail['articles'], 1):
            when = datetime.fromtimestamp(article['published_at'], DETAIL_TZ).strftime('%m-%d %H:%M')
            lines += ['', str(index) + '. ' + article['title'], '来源：' + article['source'] + ' · ' + when, article['text']]
        checked = datetime.fromtimestamp(detail['checked_at'], DETAIL_TZ).strftime('%m-%d %H:%M')
        lines += ['', '摘要保存于 ' + checked, '来自公开新闻检索，非微博原文。']
        if error:
            lines += ['更新暂不可用，显示已保存摘要。']
        elif loading:
            lines += ['正在检查更新…']
    elif loading:
        lines += ['', '正在加载文字内容…', '加载期间可以返回。']
    else:
        lines += ['', error or '暂未找到相关报道。', '点右上角刷新图标重试。']
    return '\n'.join(lines)


class ModuleManager:
    """Bounded, text-only cache for related news behind a hot-search item."""
    def __init__(self, root):
        self.root = Path(root)
        self.data = self.root / 'data'
        self.lock = threading.RLock()
        details = self._read('weibo-detail-cache.json', {})
        self.details = details if isinstance(details, dict) else {}

    def detail_key(self, item):
        return hashlib.sha256(str(item.get('name', '')).strip().encode('utf-8')).hexdigest()

    def _prune_details(self):
        current = time.time()
        valid = {key: value for key, value in self.details.items() if isinstance(value, dict)
                 and isinstance(value.get('checked_at'), (float, int)) and stamp(value.get('checked_at'))
                 and 0 <= current - value['checked_at'] < DETAIL_LIFETIME
                 and isinstance(value.get('articles'), list) and 1 <= len(value['articles']) <= 3
                 and all(isinstance(row, dict) and isinstance(row.get('published_at'), (float, int)) and stamp(row.get('published_at'))
                         and all(isinstance(row.get(field), str) and len(row[field]) <= 1200 for field in ('title', 'text', 'source', 'url'))
                         for row in value['articles'])}
        valid = dict(sorted(valid.items(), key=lambda pair: pair[1]['checked_at'], reverse=True)[:MAX_DETAILS])
        changed = valid != self.details
        self.details = valid
        return changed

    def weibo_detail(self, item):
        with self.lock:
            if self._prune_details():
                atomic_json(self.data / 'weibo-detail-cache.json', self.details)
            return copy.deepcopy(self.details.get(self.detail_key(item)))

    def load_weibo_detail(self, item):
        topic = plain_text(item.get('name'), 150)
        query = urllib.parse.urlencode(dict(q=topic, tp='news', sort=0, page=1, size=10, time='w',
                                            **{'from': 'search_result'}))
        raw = self.request_json('https://search.sina.com.cn/api/news?' + query)
        articles = news_summaries(raw, topic)
        value = dict(title=topic, articles=articles, checked_at=time.time())
        with self.lock:
            self.details[self.detail_key(item)] = value
            self._prune_details()
            atomic_json(self.data / 'weibo-detail-cache.json', self.details)
        return copy.deepcopy(value)

    def prune(self):
        with self.lock:
            return self._prune_details()

    def _read(self, name, default):
        try:
            return json.loads((self.data / name).read_text(encoding='utf-8'))
        except (ValueError, OSError):
            return copy.deepcopy(default)

    def request_json(self, url, headers=None):
        context = ssl.create_default_context(cafile=str(self.root / 'assets/cacert.pem'))
        request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json', **(headers or {})})
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), NoRedirect())
        with opener.open(request, timeout=18) as response:
            payload = response.read(MAX_REMOTE + 1)
        if len(payload) > MAX_REMOTE:
            raise ValueError('数据过大。')
        return json.loads(payload.decode('utf-8'))
