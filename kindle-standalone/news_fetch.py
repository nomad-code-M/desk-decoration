import email.utils, html, json, re, ssl, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed # 并发抓文章页正文
from datetime import datetime, timedelta, timezone

from news_sources import NEWS_SOURCES, BOARD_SOURCES

TZ=timezone(timedelta(hours=8))              # 项目统一用北京时间
BROWSER_UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'  # 伪装浏览器，避免被站点拒绝
AI_KW=re.compile(r'\bAI\b|AIGC|AGI\b|人工智能|大模型|OpenAI|DeepSeek|ChatGPT|智能体|算力|英伟达|NVIDIA|机器人|Anthropic|黄仁勋|具身智能|商汤|智谱|月之暗面|Kimi|豆包|通义|文心|Sora|Copilot',re.I)  # AI 主题关键词，单独抓华尔街见闻时按它过滤
# HTML 源里这些导航词不是新闻，标题完全等于就丢弃
NAV_WORDS={'首页','登录','注册','搜索','订阅','更多','下一页','上一页','客户端','关于我们','版权声明','RSS订阅','视频直播','财经娱乐'}
GITHUB_PLACE='spread'     # 榜单摆放：spread 穿插 / bottom 沉底 / top 置顶
# 原抓取周期由设置 module_interval（15/30/60，默认 30）决定，见 app.news_loop

def _now(now_fn=None):
    # 统一取"当前时间"：外部注入了就用注入的，否则取本机北京时间
    return now_fn() if now_fn else datetime.now(TZ)

def fetch_wallstreetcn(root,ai_only=True,limit=20,url=None):
    # 华尔街见闻快讯：接口返回 JSON，取标题/正文/链接；ai_only 为真时只要 AI 主题
    url=url or next((src['url'] for src in NEWS_SOURCES if src['key']=='wallstreetcn'),'')
    if not url: return [] # 配置里没有这个源就不抓，避免拼出空地址
    data=json.loads(news_get(url,root))
    items=[]
    for raw in (data.get('data') or {}).get('items') or []:
        name=(raw.get('title') or raw.get('content_text') or '').strip()
        link=(raw.get('uri') or '').strip()
        if not name or not link or (ai_only and not AI_KW.search(name)): continue
        body=clean_body(raw.get('content_text') or name,'华尔街见闻')   # 兜底：去掉可能带的「华尔街见闻 xx 日讯」
        items.append({'name':name,'content':body or name,'url':link,'time':raw.get('display_time') or 0,'source':'华尔街见闻'})
        if len(items)>=limit: break
    return items


def news_get(url,root,referer=None,timeout=25):
    # 带浏览器身份请求一个网址并返回文本；证书优先用项目自带的 cacert.pem，缺文件时退回系统证书
    ca_file=root/'assets/cacert.pem'
    context=ssl.create_default_context(cafile=str(ca_file)) if ca_file.exists() else ssl.create_default_context()
    headers={'User-Agent':BROWSER_UA}
    if referer: headers['Referer']=referer
    request=urllib.request.Request(url,headers=headers)
    with urllib.request.urlopen(request,context=context,timeout=timeout) as response:
        return response.read(2*1024*1024).decode('utf-8','ignore')

# ==================== 正文清洗与补全（所有源共用） ====================
# 每个源开头的「署名 + 日期 + 消息」格式不同，这里按源写死一条规则，只切这一小段，不动正文；
# 没登记的源不做前缀处理——宁可留一点噪音，也不误删正文第一句。
# 凤凰网有两种头部：A「发布方 + 完整日期时间 + 来自某地 + Updated 时间」， B「来源 + 综合报道」。用 | 二选一命中哪个切哪个。
BODY_PREFIX={
    'IT之家':   r'^\s*IT之家\s*(?:\d{4}\s*年)?\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*消息\s*[，,：:]?\s*',
    '华尔街见闻': r'^\s*(?:华尔街见闻|见闻快讯)\s*(?:\d{4}\s*年)?\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*(?:讯|消息)\s*[，,：:]?\s*',
    '钛媒体':   r'^\s*钛媒体\s*(?:App|APP)?\s*(?:\d{4}\s*年)?\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*(?:消息|讯)\s*[，,：:]?\s*',
    '凤凰网':   r'^\s*(?:(?:[^\s，。]{2,14}\s+)?(?:\d{4}\s*年)?\d{1,2}\s*月\s*\d{1,2}\s*日\s*\d{1,2}:\d{2}(?::\d{2})?\s*(?:来自[^\s，。]{2,8}\s*)?(?:Updated\s*\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*\d{1,2}:\d{2}(?::\d{2})?)?\s*|[^\s，。]{2,10}?(?:综合报道|综合消息|报道|讯)\s+)',
    '钛媒体': (r'^\s*(?:文\s*[|｜IｌlⅠ丨]\s*(?:(?:首席|资深|特约|实习|本报)?(?:记者|编辑|作者|主笔|通讯员)\s+)?[^，,\s]{1,30}(?:\s*[，,]\s*(?:作者|编辑|来源|编译|校对|责编|审核|监制|排版|制图|视觉|策划|统筹|记者|主笔)\s*[|｜IｌlⅠ丨]\s*[^，,\s]{1,30})*\s+|钛媒体(?:注|讯)[：:]\s*|本文(?:来自|首发于)钛媒体[^。\n]{0,40}[。\n]?\s*)'),

}
# 正文尾部常见的声明/引流，整段砍掉；$ 保证只在结尾匹配，不碰正文中间
BODY_TAIL=re.compile(r'(?:责任编辑\s*[：:].*|免责声明\s*[：:].*|广告声明\s*[：:].*|本文(?:来|首)自\s*[：:].*|点击(?:这里|此处|查看原文).*)$',re.S)

def clean_body(text,source=''):
    # 统一清洗：去脚本/标签、还原实体、切掉开头署名前缀、砍掉尾部声明、压缩空白
    body=str(text or '')
    body=re.sub(r'<(script|style)[^>]*>.*?</\1>',' ',body,flags=re.S)  # 先整段去掉脚本和样式
    body=re.sub(r'<[^>]+>',' ',body)                                   # 再去剩下的标签
    body=html.unescape(body)                                           # &nbsp; 之类的实体还原
    body=re.sub(r'\s+',' ',body).strip()                               # 压成单空格单行
    rule=BODY_PREFIX.get(source)
    if rule: body=re.sub(rule,'',body,count=1).strip()                 # count=1：只切开头一次
    return BODY_TAIL.sub('',body).strip()                              # 砍掉结尾的声明

# 文章页正文容器：键是 body 类型，值是「起始标记, 结束标记」
BODY_CONTAINER={
    'ifeng':   (r'class="[^"]*index_text_[^"]*"[^>]*>', r'<div[^>]*class="[^"]*(?:index_end|index_copyRight|recommend|related|advert|footer|comment)'),
    'tmtpost': (r'<article[^>]*>', r'</article>'),
}

BODY_MAX=20        # 每个源最多补几篇正文，限制总请求量（弱网可调小）
BODY_WORKERS=6     # 并发线程数；串行抓 38 篇要一分钟以上
BODY_TIMEOUT=10    # 单篇正文超时（秒），宁少不拖整轮抓取

def fetch_body(url,root,kind,timeout=BODY_TIMEOUT):
    # 抓一篇文章页，按容器切出正文；切不到返回空串，由上层保留原标题
    start_re,end_re=BODY_CONTAINER.get(kind,(None,None))
    if not start_re: return ''
    text=news_get(url,root,timeout=timeout)
    found=re.search(start_re,text)
    if not found: return ''
    rest=text[found.end():found.end()+30000]     # 从容器开头往后取一大段，够装下长文
    end=re.search(end_re,rest)
    return rest[:end.start()] if end else rest

def fill_bodies(items,root,kind,max_items=BODY_MAX):
    # 并发给条目补正文；某篇失败只跳过它自己，不影响整轮抓取
    targets=[it for it in items if it.get('url')][:max_items]
    if not targets: return items
    with ThreadPoolExecutor(max_workers=BODY_WORKERS) as pool:
        jobs={pool.submit(fetch_body,it['url'],root,kind):it for it in targets}
        for job in as_completed(jobs):
            item=jobs[job]
            try: raw=job.result()
            except Exception: raw=''             # 单篇超时/被拦，当作没抓到
            body=clean_body(raw,item.get('source') or '')
            if len(body)>len(item.get('content') or ''): item['content']=body   # 只有更长才替换，避免倒退
    return items

def parse_rss(text,name,limit):
    # 解析 RSS 2.0 和 Atom 两种格式，统一成 {name,content,url,time,source}
    import xml.etree.ElementTree as ET
    feed=ET.fromstring(text.encode('utf-8'))   # 用 feed 命名，避免和其他函数的路径参数 root 混淆
    atom='{http://www.w3.org/2005/Atom}'
    entries=feed.findall('.//item') or feed.findall('.//'+atom+'entry')
    items=[]
    for entry in entries:
        def field(tag):
            node=entry.find(tag)
            if node is None: node=entry.find(atom+tag)
            return (node.text or '').strip() if node is not None else ''
        title=field('title'); link=field('link')
        if not link:  # Atom 把链接写在属性里
            node=entry.find(atom+'link')
            if node is not None: link=(node.get('href') or '').strip()
        if not title or not link: continue
        stamp=0
        raw_time=field('pubDate') or field('published') or field('updated')  # RSS 用 pubDate，Atom 用 published/updated
        if raw_time:
            try: stamp=int(email.utils.parsedate_to_datetime(raw_time).timestamp())
            except (TypeError,ValueError):
                try: stamp=int(datetime.fromisoformat(raw_time.replace('Z','+00:00')).timestamp())
                except (TypeError,ValueError): stamp=0
        body=field('description') or field('summary') or ''
        content=clean_body(body,name)   # 统一清洗去标签、署名等前缀
        items.append({'name':title,'content':content or title,'url':link,'time':stamp,'source':name})
        if len(items)>=limit: break
    return items


def parse_cn_time(raw,now_fn=None):
    # 把网页上的中文时间换成时间戳；认不出来的返回 0，表示"没有发布时间"
    # 支持：刚刚 / 36分钟前 / 2小时前 / 今天 16:47 / 昨天 23:10 / 11-12 08:30
    raw=(raw or '').strip()
    if not raw: return 0
    current=_now(now_fn)
    found=re.search(r'(\d+)\s*分钟前',raw)
    if found: return int((current-timedelta(minutes=int(found.group(1)))).timestamp())
    found=re.search(r'(\d+)\s*小时前',raw)
    if found: return int((current-timedelta(hours=int(found.group(1)))).timestamp())
    if '刚刚' in raw: return int(current.timestamp())
    found=re.search(r'(?:(\d{4})-)?(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})',raw)  # 没写年份就按今年算
    if found:
        year=int(found.group(1) or current.year)
        try: return int(datetime(year,int(found.group(2)),int(found.group(3)),int(found.group(4)),int(found.group(5)),tzinfo=TZ).timestamp())
        except ValueError: return 0
    found=re.search(r'(今天|昨天)?\s*(\d{1,2}):(\d{2})',raw)
    if found:
        base=current-timedelta(days=1) if found.group(1)=='昨天' else current
        try: return int(base.replace(hour=int(found.group(2)),minute=int(found.group(3)),second=0,microsecond=0).timestamp())
        except ValueError: return 0
    return 0


def parse_html(text,name,item_re,base,limit,time_re=None,now_fn=None):
    # 用正则从网页挖出 (链接, 标题)；只适合列表结构固定的站
    # time_re 可选：给一个能抓到"时间文字"的正则，就能拿到真实发布时间，抓不到就是 0
    items=[]; seen=set()
    matches=list(re.finditer(item_re,text,re.S))
    for index,match in enumerate(matches):
        link,raw_title=match.group(1),match.group(2)
        title=re.sub(r'\s+',' ',re.sub(r'<[^>]+>','',raw_title)).strip()
        if not title or title in NAV_WORDS or len(title)<4: continue
        if not link.startswith('http'): link=base+link
        link=link.replace('http://','https://',1) if link.startswith('http://') else link
        if link in seen: continue
        seen.add(link)
        stamp=0
        if time_re:
            # 时间文字在"本条标题"到"下一条标题"之间的 HTML 里，去这段里找
            end=matches[index+1].start() if index+1<len(matches) else len(text)
            found=re.search(time_re,text[match.end():end],re.S)
            if found: stamp=parse_cn_time(re.sub(r'<[^>]+>',' ',found.group(1)),now_fn)
        items.append({'name':title,'content':title,'url':link,'time':stamp,'source':name})
        if len(items)>=limit: break
    return items

def parse_github(text, name, limit=20, now_fn=None):
    def plain(s):
        s = re.sub(r'<!--.*?-->', '', s, flags=re.S)
        s = re.sub(r'<[^>]+>', ' ', s)
        return re.sub(r'\s+', ' ', html.unescape(s)).strip()

    items = []
    for block in re.findall(r'<div class="repo-item".*?(?=<div class="repo-item"|</section>)', text, re.S):
        hit = re.search(r'href="https://github\.com/([^/"?]+)/([^/"?]+)"', block)
        if not hit:
            continue
        owner, repo = hit.group(1), hit.group(2)
        if owner in ('trending', 'topics', 'features', 'collections'):
            continue   # 站内导航链接和仓库链接同形状，必须排除
        desc = ''
        found = re.search(r'<div[^>]*class="[^"]*\bline-clamp-\d\b[^"]*"[^>]*>(.*?)</div>', block, re.S)
        if found:
            desc = plain(found.group(1))
        if not desc:
            # 少数新上榜仓库站点还没生成中文总结，正文位置放的是英文原文
            para = re.search(r'<div class="body">.*?<p[^>]*>(.*?)</p>', block, re.S)
            if para:
                # 段首的 #分类# 标签在 <a> 里，连标签一起去掉
                desc = plain(re.sub(r'<a\b[^>]*>.*?</a>', ' ', para.group(1), flags=re.S))
        label = ''
        stamp = re.search(r'</svg>\s*<!-- -->([\d,]+)<!-- -->\s*<!-- -->(?:今天|昨天|本周|本月|\d+\s*天前)', block)
        if stamp:
            label = '+' + stamp.group(1)
        items.append({'name': repo,
                      'content': desc or repo,
                      'url': 'https://github.com/%s/%s' % (owner, repo),
                      'time': 0,
                      'source': name,
                      'date_label': label})
        if len(items) >= limit:
            break
    return items


def fetch_source(src,root,now_fn=None):
    # 按配置里的 kind 选一种抓取方式，统一返回同样的字段结构
    kind=src['kind']; name=src['name']; limit=src.get('limit',20)
    if kind=='wallstreetcn': return fetch_wallstreetcn(root,ai_only=False,limit=limit,url=src['url'])   # 地址统一从配置传入，函数不再写死
    if kind=='json_weibo':
        # 微博热搜：跳过广告位；没有发布时间，热度放进 date_label 给界面右列显示
        raw=json.loads(news_get(src['url'],root,referer='https://weibo.com/'))
        items=[]
        for row in (raw.get('data') or {}).get('realtime') or []:
            if not isinstance(row,dict) or row.get('is_ad'): continue
            title=str(row.get('word') or row.get('note') or '').strip()[:150]
            if not title: continue
            rank=len(items)+1
            try: heat=int(row.get('num') or 0)
            except (TypeError,ValueError): heat=0
            if heat>=100000000: label=('%.1f'%(heat/1e8)).rstrip('0').rstrip('.')+'亿'  # 热度换成人看的"亿/万"
            elif heat>=10000: label=('%.1f'%(heat/10000)).rstrip('0').rstrip('.')+'万'
            elif heat>0: label=str(heat)
            else: label='#'+str(rank)
            items.append({'name':title,'content':title+'\n热度：'+(str(heat) if heat else '—'),
                          'url':'https://s.weibo.com/weibo?q='+urllib.parse.quote('#'+title+'#'),
                          'time':0,'source':name,'date_label':label[:20]})
            if len(items)>=limit: break
        return items
    text=news_get(src['url'],root)
    if kind=='rss': items=parse_rss(text,name,limit)
    elif kind=='html': items=parse_html(text,name,src['item_re'],src.get('base',''),limit,src.get('time_re'),now_fn)
    elif kind=='github': items=parse_github(text,name,limit,now_fn)
    else: return []
    # 配了 body 的源没有正文，这里并发去文章页补齐
    if src.get('body'): items=fill_bodies(items,root,src['body'])
    return items

def fetch_news(store,root,ai_only=True,now_fn=None,log=None):
    # 把所有开启的源抓一遍，合并去重后按时间倒序返回；ai_only 保留但不再用（热点全量）
    config=store.read()
    settings=config.get('settings',{})
    merged=[]; errors=[]; ok=0
    def info(*args):
        if log: log.info(*args)  # 不传 log 就静默，方便测试直接调用
    for src in NEWS_SOURCES:
        if not settings.get('news_'+src['key'],True): continue  # 关掉的源不抓
        try:
            items=fetch_source(src,root,now_fn)
            if items: ok+=1
            merged.extend(items)
            info('NEWS_SRC %s=%s',src['name'],len(items))
        except Exception as error:
            errors.append(src['name']+'：'+type(error).__name__)
            info('NEWS_SRC_FAIL %s %s',src['name'],error)
    # 去重：链接（去掉 ?# 参数和末尾斜杠）或标题（去空白取前 30 字）重复只留一条
    seen_url=set(); seen_title=set(); uniq=[]
    for item in merged:
        url_key=re.sub(r'[?#].*$','',item.get('url') or '').rstrip('/').lower()
        title_key=re.sub(r'\s+','',item.get('name') or '')[:30].lower()
        if not title_key or url_key in seen_url or title_key in seen_title: continue
        seen_url.add(url_key); seen_title.add(title_key); uniq.append(item)
    # 排序：有发布时间的排前面且新的在前；无时间的榜单（time=0）排后面
    uniq.sort(key=lambda row:(1 if int(row.get('time') or 0) else 0,int(row.get('time') or 0)),reverse=True)
    info('NEWS_MERGE raw=%s uniq=%s sources_ok=%s',len(merged),len(uniq),ok)
    if uniq: return uniq
    if errors: raise ValueError('资讯获取失败（'+'，'.join(errors)+'）')
    return []


def place_github(items):
    # 榜单源没有发布时间，按时间排会全沉底；这里把它们均匀穿插进新闻里
    if GITHUB_PLACE=='bottom': return items
    board=[item for item in items if item.get('source') in BOARD_SOURCES]
    news=[item for item in items if item.get('source') not in BOARD_SOURCES]
    if not board or not news: return items
    if GITHUB_PLACE=='top': return board+news
    mixed=[]; queues={name:[] for name in BOARD_SOURCES}
    for item in board: queues[item.get('source')].append(item)
    while any(queues.values()):
        for name in BOARD_SOURCES:  # 两个榜单交替取，避免开头全是同一个源
            if queues[name]: mixed.append(queues[name].pop(0))
    step=max(1,len(news)//len(mixed))   # 每隔多少条新闻插一条榜单
    out=[]; index=0
    for order,item in enumerate(news):
        out.append(item)
        if index<len(mixed) and (order+1)%step==0:
            out.append(mixed[index]); index+=1
    out.extend(mixed[index:])
    return out
