"""深圳市气象局数据文件的离线解析回归（不联网）。

fixtures/sz_weather/ 保存的是官网同源数据文件的公开样本快照，
用于验证字段容错与结构稳定性；运行时始终实时抓取。
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kindle-standalone'))

import sz_weather  # noqa: E402

FIXTURES = ROOT / 'tests' / 'fixtures' / 'sz_weather'
FILES = {
    'observed': ('observed.js', 'SZ121_szOssmo'),
    'forecast': ('forecast.js', 'SZ121_10dayWeather'),
    'alarm': ('alarm.js', 'SZ121_AlarmInfo'),
    'hourly': ('hourly.js', 'WF_ft'),
    'aqi': ('aqi.js', 'SZ121_AQI'),
    'indices': ('indices.js', 'SZ121_jiankangqixiang'),
}


def payloads():
    return {key: (FIXTURES / name).read_text(encoding='utf-8') for key, (name, unused) in FILES.items()}


class ShenzhenWeatherTests(unittest.TestCase):
    def test_extract_does_not_execute_script(self):
        raw = (FIXTURES / 'observed.js').read_text(encoding='utf-8')
        value = sz_weather.extract(raw, 'SZ121_szOssmo')
        self.assertAlmostEqual(value['t'], 26.0)
        self.assertIn('try{', raw)
        with self.assertRaises(ValueError):
            sz_weather.extract('var OTHER = {"x":1};', 'SZ121_szOssmo')
        with self.assertRaises(ValueError):
            sz_weather.extract('var SZ121_szOssmo = not-json;', 'SZ121_szOssmo')

    def test_build_unified_structure(self):
        state = sz_weather.build(payloads())
        self.assertEqual(state['source'], '深圳市气象局（台）')
        self.assertAlmostEqual(state['observed']['temp'], 26.0)
        self.assertEqual(state['observed']['humidity'], 59)
        self.assertEqual(state['observed']['wind'], '南风')
        self.assertTrue(state['observed']['wind_level'].endswith('级'))
        self.assertEqual(state['today']['condition'], '多云间晴天')
        self.assertGreaterEqual(len(state['forecast']), 8)
        self.assertTrue(all(row['date'] for row in state['forecast']))
        self.assertGreaterEqual(len(state['hourly']), 12)
        self.assertGreaterEqual(len(state['alarm']), 1)
        self.assertEqual(state['alarm'][0]['color'], '黄色')
        self.assertEqual(state['aqi']['level'], '良')
        self.assertGreaterEqual(len(state['indices']), 4)
        self.assertTrue(state['trend'])
        self.assertEqual(state['errors'], {})
        json.dumps(state, ensure_ascii=False)  # 缓存必须可序列化

    def test_partial_and_broken_sources_are_tolerated(self):
        partial = {'observed': payloads()['observed']}
        state = sz_weather.build(partial)
        self.assertAlmostEqual(state['observed']['temp'], 26.0)
        self.assertEqual(state['forecast'], [])
        self.assertEqual(state['alarm'], [])
        broken = payloads()
        broken['forecast'] = 'var SZ121_10dayWeather = broken;'
        state = sz_weather.build(broken)
        self.assertIn('forecast', state['errors'])
        self.assertAlmostEqual(state['observed']['temp'], 26.0)
        with self.assertRaises(ValueError):
            sz_weather.build({'forecast': broken['forecast']})

    def test_missing_fields_do_not_crash(self):
        state = sz_weather.build({'observed': {'t': 21.5}, 'forecast': {'today': {'report': '晴'}, 'daynew': [{'report': '阴', 'minT': 18, 'maxT': 25}]}})
        self.assertAlmostEqual(state['observed']['temp'], 21.5)
        self.assertEqual(state['observed']['humidity'], None)
        self.assertEqual(state['forecast'][0]['condition'], '阴')
        self.assertIsNone(state['aqi'])

    def test_condition_kind_and_wind(self):
        cases = {'晴': 'sunny', '多云': 'partly', '多云间晴天': 'partly', '阴': 'overcast',
                 '小雨': 'rain', '雷阵雨': 'thunder', '雾': 'fog', '小雪': 'snow', '': 'cloudy'}
        for label, expected in cases.items():
            self.assertEqual(sz_weather.condition_kind(label), expected, label)
        self.assertEqual(sz_weather.wind_direction(0), '北风')
        self.assertEqual(sz_weather.wind_direction(90), '东风')
        self.assertEqual(sz_weather.wind_level(2.1), '2级')
        self.assertEqual(sz_weather.wind_level(0.1), '0级')

    def test_fetch_uses_injected_fetcher(self):
        calls = []

        def fake(url):
            calls.append(url)
            for key, (unused_name, unused_var) in FILES.items():
                if url.endswith(sz_weather.SOURCES[key][0]):
                    return (FIXTURES / FILES[key][0]).read_text(encoding='utf-8')
            return 'var EMPTY = {};'

        state = sz_weather.fetch(fake)
        self.assertEqual(len(calls), len(sz_weather.SOURCES))
        self.assertTrue(all(url.startswith('https://weather.121.com.cn/') for url in calls))
        self.assertAlmostEqual(state['observed']['temp'], 26.0)


if __name__ == '__main__':
    unittest.main()
