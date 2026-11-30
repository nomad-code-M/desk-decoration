import json
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kindle-standalone'))
import app, renderer as ui
from store import atomic_json


class FeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name); (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='new-feature-test',revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)
        self.current=ui.now()

    def tearDown(self): self.temp.cleanup()

    def news(self,index,age=0):
        return dict(name='测试资讯 '+str(index),content='完整内容 '+str(index),
                    url='https://example.invalid/'+str(index),source='测试',
                    time=int((self.current-timedelta(hours=age)).timestamp()))

    def test_history_merges_deduplicates_expires_and_bounds(self):
        old=[self.news(1,47),self.news(2,49)]
        fresh=[dict(self.news(1,47),content='更新的正文'),self.news(3,1)]
        history=ui.merge_news_history(old,fresh,self.current)
        self.assertEqual([x['name'] for x in history],['测试资讯 3','测试资讯 1'])
        self.assertEqual(history[-1]['content'],'更新的正文')
        for batch in range(10):
            items=[self.news(100+batch*50+i,5-batch/10) for i in range(50)]
            history=ui.merge_news_history(history,items,self.current)
        self.assertEqual(len(history),300)
        self.assertEqual(len({x['url'] for x in history}),300)
        self.assertTrue(all(x['time']>=(self.current-timedelta(hours=48)).timestamp() for x in history))

    def test_unknown_timestamp_expires_from_first_seen(self):
        item=dict(name='没有日期的资讯',url='https://example.invalid/no-date')
        first=ui.merge_news_history([], [item],self.current)
        later=ui.merge_news_history(first,[item],self.current+timedelta(hours=47))
        self.assertEqual(later[0]['seen_at'],first[0]['seen_at'])
        self.assertEqual(ui.merge_news_history(later,current=self.current+timedelta(hours=49)),[])

    def test_offline_cache_cleanup_and_read_only_preflight(self):
        payload=dict(news=[self.news(1,49),self.news(2,1)],news_at=self.current.isoformat())
        path=self.root/'data/news-cache.json'; atomic_json(path,payload)
        original=path.read_bytes()
        application=app.Application(self.root)
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual(len(application.state['news']),1)
        application.prune_news_cache()
        self.assertEqual(len(json.loads(path.read_text(encoding='utf-8'))['news']),1)
        with patch.object(ui,'now',return_value=self.current+timedelta(hours=49)):
            application.prune_news_cache()
        self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['news'],[])

    def test_fetch_preserves_previous_history_and_newer_content(self):
        self.a.state['news']=[self.news(1,2)]
        with patch.object(self.a,'fetch_news',return_value=[self.news(2,0)]):
            self.a.update_news()
        self.assertEqual(len(self.a.state['news']),2)
        self.assertEqual(len(app.Application(self.root).state['news']),2)

    def test_history_tap_pagination_detail_and_return(self):
        """首页资讯区 → 历史列表 → 分页 → 详情 → 返回。"""
        self.a.state['news']=[self.news(i,i/10) for i in range(14)]
        self.a.frame(capture=True)
        self.assertEqual(self.a.tap_action(548,452),'refresh_news')
        self.assertEqual(self.a.tap_action(200,478+8),('news',0))
        self.a.handle_action('news_history'); self.a.frame(capture=True)
        self.assertEqual(self.a.news_list_total,3)
        self.a.handle_action(self.a.tap_action(490,690)); self.a.frame(capture=True)
        chosen=self.a.shown_news[0].copy()
        self.a.state['news']=[self.news(99)]
        self.a.handle_action(self.a.tap_action(250,150))
        self.assertEqual(self.a.news_item,chosen)
        self.assertEqual(self.a.news_return,'news_history')
        self.a.handle_action(self.a.tap_action(90,747))
        self.assertEqual(self.a.mode,'news_history')
        self.a.frame(capture=True)
        self.assertEqual(self.a.news_list_page,0)

    def test_time_region_opens_current_month_calendar(self):
        """首页顶部整块时间区都打开当月月历（番茄钟已删除）。"""
        self.a.calendar_year,self.a.calendar_month=2020,1
        for point in ((120,90),(480,85),(303,40)):
            self.a.handle_action('dashboard')
            self.a.handle_action(self.a.tap_action(*point))
            self.assertEqual(self.a.mode,'calendar')
            self.assertEqual((self.a.calendar_year,self.a.calendar_month),(ui.now().year,ui.now().month))
        self.assertEqual(self.a.frame().size,(600,800))
        self.assertFalse((self.root/'data/pomodoro.json').exists())

    def test_charging_changes_redraw_and_failed_probe_clears_state(self):
        values={'battLevel':(0,'76'),'isCharging':(0,'1')}
        with patch.object(app,'command',side_effect=lambda args,**kwargs:values[args[-1]]):
            self.a.update_battery()
            self.assertTrue(self.a.state['charging']); self.assertTrue(self.a.redraw.is_set())
            # 待机大日历右上角显示充电状态；充电变化只影响头部。
            config=self.a.store.read()
            charging=ui.render_screensaver(config,self.a.state,current=ui.now()).crop((350,0,600,110)).tobytes()
            self.a.redraw.clear(); self.a.update_battery(); self.assertFalse(self.a.redraw.is_set())
            values['isCharging']=(0,'0'); self.a.update_battery()
            self.assertFalse(self.a.state['charging']); self.assertTrue(self.a.redraw.is_set())
            plain=ui.render_screensaver(config,self.a.state,current=ui.now()).crop((350,0,600,110)).tobytes()
            self.assertTrue(charging!=plain,'Charging indicator must visibly change')
            values['isCharging']=(1,'unknown'); self.a.update_battery()
            self.assertIsNone(self.a.state['charging'])


if __name__=='__main__': unittest.main(verbosity=2)
