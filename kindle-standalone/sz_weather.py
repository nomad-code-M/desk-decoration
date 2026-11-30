"""深圳市气象局（台）天气数据 provider。

数据来源为深圳市气象局官网 weather.sz.gov.cn 实际引用的同源数据文件
（https://weather.121.com.cn/data_cache/szWeather/...）。这些文件是
JSONP 风格的 JS（try{ var NAME = {...}; }catch(e){}），这里只用标准库
json.JSONDecoder 取出对象，绝不执行任何脚本。

对外只暴露稳定的中文结构，渲染层不依赖官方字段命名；单个数据文件
失效时其余部分照常显示，整体失败由调用方回落到上一次缓存。
"""
import json
import re
from datetime import datetime, timezone, timedelta

BASE = 'https://weather.121.com.cn/data_cache/szWeather/'
SOURCE = '深圳市气象局（台）'
TZ = timezone(timedelta(hours=8))
MAX_TEXT = 256 * 1024

# key -> (相对路径, 变量名)
SOURCES = {
    'observed': ('szOssmo.js', 'SZ121_szOssmo'),
    'forecast': ('sz10day_new.js', 'SZ121_10dayWeather'),
    'alarm': ('alarm/szAlarm.js', 'SZ121_AlarmInfo'),
    'hourly': ('fenquyubao/MESISarea_ft.js', 'WF_ft'),
    'aqi': ('SZ121_AQI.js', 'SZ121_AQI'),
    'indices': ('healthIndex.js', 'SZ121_jiankangqixiang'),
}

DIRECTIONS = ('北', '东北', '东', '东南', '南', '西南', '西', '西北')
WIND_LIMITS = (0.3, 1.6, 3.4, 5.5, 8.0, 10.8, 13.9, 17.2, 20.8, 24.5, 28.5, 32.7)
CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def extract(text, name):
    """从 JS 数据文件里取出指定变量的对象，不执行脚本。"""
    if not isinstance(text, str):
        raise ValueError('天气数据不是文本。')
    if len(text) > MAX_TEXT:
        raise ValueError('天气数据过大。')
    marker = 'var ' + name + ' ='
    start = text.find(marker)
    if start < 0:
        raise ValueError('天气数据格式已变化。')
    start += len(marker)
    while start < len(text) and text[start].isspace():
        start += 1
    try:
        value, unused = json.JSONDecoder().raw_decode(text[start:])
    except (ValueError, TypeError):
        raise ValueError('天气数据无法解析。') from None
    if not isinstance(value, dict):
        raise ValueError('天气数据格式已变化。')
    return value


def text(value, limit=120):
    result = CONTROL.sub('', str(value if value is not None else ''))
    result = ' '.join(result.split())
    return result[:limit]


def number(value, low=-1e9, high=1e9, default=None):
    try:
        if isinstance(value, bool):
            return default
        result = float(value)
        if not -1e9 <= result <= 1e9 or not low <= result <= high:
            return default
        return result
    except (TypeError, ValueError, OverflowError):
        return default


def wind_direction(value):
    """气象风向度数（来向）→ 中文方位。"""
    degree = number(value, 0, 360)
    if degree is None:
        return ''
    return DIRECTIONS[int(round(degree / 45.0)) % 8] + '风'


def wind_level(value):
    """风速 m/s → 蒲福风级。"""
    speed = number(value, 0, 200)
    if speed is None:
        return ''
    for index, limit in enumerate(WIND_LIMITS):
        if speed < limit:
            return str(index) + '级'
    return '12级'


def condition_kind(label):
    """中文天气现象 → 图标类别，供墨水屏线性图标使用。"""
    value = text(label, 60)
    if not value:
        return 'cloudy'
    if '雷' in value:
        return 'thunder'
    if any(word in value for word in ('雪', '冰雹', '雨夹')):
        return 'snow'
    if '雨' in value:
        return 'rain'
    if any(word in value for word in ('雾', '霾', '浮尘', '沙尘')):
        return 'fog'
    if '阴' in value:
        return 'overcast'
    if '晴' in value and ('多云' in value or '间' in value):
        return 'partly'
    if '晴' in value:
        return 'sunny'
    if '云' in value:
        return 'partly'
    return 'cloudy'


def short_condition(label, limit=8):
    value = text(label, 80)
    for sep in ('；', ';', '，', ',', ' '):
        if sep in value:
            value = value.split(sep)[0]
    return text(value, limit)


def _date(value):
    """'2026-12-01 00:00:00' → '2026-12-01'。"""
    value = text(value, 32)
    match = re.match(r'(\d{4})-(\d{2})-(\d{2})', value)
    return match.group(0) if match else ''


def parse_observed(raw):
    if not isinstance(raw, dict):
        return None
    result = {
        'temp': number(raw.get('t'), -60, 70),
        'max': number(raw.get('maxt'), -60, 70),
        'min': number(raw.get('mint'), -60, 70),
        'humidity': number(raw.get('u'), 0, 100),
        'pressure': number(raw.get('p'), 800, 1200),
        'visibility': number(raw.get('v'), 0, 100000),
        'wind': wind_direction(raw.get('wd')),
        'wind_level': wind_level(raw.get('wf')),
        'wind_speed': number(raw.get('wf'), 0, 200),
        'rain24h': number(raw.get('r24h'), 0, 5000, 0),
        'at': text(raw.get('date'), 32),
    }
    if result['temp'] is None:
        return None
    return result


def parse_forecast(raw):
    """today + daynew(9) 组成华为天气风格的十天预报。"""
    if not isinstance(raw, dict):
        return None, [], '', ''
    today_raw = raw.get('today') if isinstance(raw.get('today'), dict) else {}
    days = raw.get('daynew') if isinstance(raw.get('daynew'), list) else []
    today = {
        'date': _date(today_raw.get('reportTime')),
        'condition': short_condition(today_raw.get('report') or today_raw.get('reportEn'), 12),
        'min': number(today_raw.get('minT'), -60, 70),
        'max': number(today_raw.get('maxT'), -60, 70),
        'humidity': (str(int(number(today_raw.get('minU'), 0, 100, 0))) + '-' +
                     str(int(number(today_raw.get('maxU'), 0, 100, 0))) + '%'),
        'wind': text(today_raw.get('wd'), 12) + '风',
        'wind_level': text(today_raw.get('ws'), 12) + '级',
        'pub_time': text(today_raw.get('pubTime'), 32),
    }
    forecast = []
    for row in days[:10]:
        if not isinstance(row, dict):
            continue
        forecast.append({
            'date': _date(row.get('reportTime') or row.get('reporttime')),
            'condition': short_condition(row.get('report') or row.get('reportEn'), 12),
            'min': number(row.get('minT'), -60, 70),
            'max': number(row.get('maxT'), -60, 70),
            'humidity': (str(int(number(row.get('minU'), 0, 100, 0))) + '-' +
                         str(int(number(row.get('maxU'), 0, 100, 0))) + '%'),
            'wind': text(row.get('wd'), 12) + '风',
            'wind_level': text(row.get('ws'), 12) + '级',
            'pub_time': text(row.get('pubTime'), 32),
        })
    return today, forecast[:10], text(raw.get('today', {}).get('trend') if isinstance(raw.get('today'), dict) else '', 300), text(today_raw.get('ctime'), 40)


def parse_alarm(raw):
    if not isinstance(raw, dict):
        return []
    result = []
    rows = raw.get('subAlarm') if isinstance(raw.get('subAlarm'), list) else []
    for row in rows[:6]:
        if not isinstance(row, dict):
            continue
        result.append({
            'type': text(row.get('alarmType'), 20),
            'color': text(row.get('alarmColor'), 12),
            'area': text(row.get('alarmArea'), 30),
            'text': text(row.get('str'), 220),
            'at': text(row.get('date'), 32),
        })
    return result


def parse_hourly(raw):
    if not isinstance(raw, dict):
        return [], None
    rows = raw.get('hoursweather') if isinstance(raw.get('hoursweather'), list) else []
    hourly = []
    for row in rows[:24]:
        if not isinstance(row, dict):
            continue
        hourly.append({
            'time': text(row.get('forecasttime') or row.get('reportTime'), 32)[11:16],
            'condition': short_condition(row.get('state') or row.get('report'), 10),
            'temp': number(row.get('minT'), -60, 70),
            'rain': text(row.get('r'), 12),
            'humidity': number(row.get('h') or row.get('maxh'), 0, 100),
        })
    day = raw.get('dayreport') if isinstance(raw.get('dayreport'), dict) else {}
    area = text(day.get('areaName') or day.get('area'), 20)
    return hourly, area


def parse_aqi(raw):
    if not isinstance(raw, dict):
        return None
    forecast = raw.get('forecast') if isinstance(raw.get('forecast'), dict) else {}
    row = forecast.get('24') if isinstance(forecast.get('24'), dict) else {}
    live = raw.get('live') if isinstance(raw.get('live'), dict) else {}
    value = text(row.get('value') or live.get('value'), 20)
    level = text(row.get('aqiText') or row.get('evaluate') or live.get('aqiText'), 20)
    if not value and not level:
        return None
    return {'value': value, 'level': level, 'desc': text(row.get('aqi_des') or live.get('aqi_des'), 80),
            'at': text(row.get('ddatetime') or live.get('ddatetime'), 40)}


def parse_indices(raw):
    if not isinstance(raw, dict):
        return []
    result = []
    for unused, row in list(raw.items())[:8]:
        if not isinstance(row, dict):
            continue
        result.append({'name': text(row.get('mingcheng'), 12),
                       'level': text(row.get('dengji'), 8),
                       'text': text(row.get('wenxintishi'), 160)})
    return result


def build(payloads, current=None):
    """payloads: {key: 文本或已解析 dict}，返回统一天气结构（可 JSON 序列化）。"""
    errors = {}
    parsed = {}
    for key, (unused_path, name) in SOURCES.items():
        value = payloads.get(key)
        if value is None:
            continue
        try:
            parsed[key] = value if isinstance(value, dict) else extract(value, name)
        except ValueError as error:
            errors[key] = str(error)
    observed = parse_observed(parsed.get('observed'))
    today, forecast, trend, trend_at = parse_forecast(parsed.get('forecast'))
    hourly, area = parse_hourly(parsed.get('hourly'))
    result = {
        'source': SOURCE,
        'observed': observed,
        'today': today,
        'forecast': forecast,
        'hourly': hourly,
        'hourly_area': area or '',
        'alarm': parse_alarm(parsed.get('alarm')),
        'aqi': parse_aqi(parsed.get('aqi')),
        'indices': parse_indices(parsed.get('indices')),
        'trend': trend,
        'trend_at': trend_at,
        'errors': errors,
    }
    if observed is None and today is None and not forecast:
        raise ValueError('深圳市气象局暂未返回可用天气数据。')
    return result


def urls(keys=None):
    keys = keys or tuple(SOURCES)
    return {key: BASE + SOURCES[key][0] for key in keys if key in SOURCES}


def fetch(fetch_text, keys=None, current=None):
    """调用方提供带 CA 与超时的 fetch_text(url)，返回统一天气结构。"""
    payloads = {}
    for key, url in urls(keys).items():
        try:
            payloads[key] = fetch_text(url)
        except Exception:
            continue  # 单个文件失败不影响其余数据
    return build(payloads, current=current)
