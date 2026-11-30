"""设置页两页签、首页资讯路由、详情页布局与被动 Wi-Fi 状态回归。

账户余额、我的图片、自选模块、原生输入相关界面已删除。
"""
import io, json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import Mock, patch
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app, modules, phone, renderer as ui
from store import atomic_json


class DetailLayout(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
        (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='detail-test',revision=0,events=[],todos=[]))
        self.a=app.Application(self.root)
    def tearDown(self): self.temp.cleanup()

    def test_settings_two_tabs_render_and_cycle(self):
        """设置页只有「内容 / 设备」两页签，均可渲染，轮换设置生效。"""
        self.assertEqual(tuple(ui.SETTINGS_TABS),('content','device'))
        self.a.handle_action('settings')
        for tab in ui.SETTINGS_TABS:
            self.a.mode='settings'; self.a.settings_page=tab
            image=self.a.frame()
            self.assertEqual((image.size,image.mode),((600,800),'L'))
        # 设备页轮换时间格式
        for box,action in ui.settings_hitboxes('device'):
            if isinstance(action,tuple) and action[0]=='setting_cycle' and action[1]=='time_format':
                x=(box[0]+box[2])//2; y=(box[1]+box[3])//2
                self.a.settings_page='device'
                self.a.handle_action(self.a.tap_action(x,y))
                self.assertEqual(self.a.store.read()['settings']['time_format'],'12')
                break
        else: self.fail('设备页缺少时间格式轮换项')

    def test_home_news_rows_open_the_correct_item(self):
        """首页资讯区点击序号对应屏幕上那一条，不会串到别的缓存。"""
        items=[dict(name='测试资讯 '+str(i),content='完整正文 '+str(i),
                    source='测试',time=int(time.time())-i,url='https://example.invalid/'+str(i))
               for i in range(1,13)]
        self.a.state['news']=items
        self.a.mode='dashboard'; self.a.frame(capture=True)
        self.assertEqual(len(self.a.shown_news),ui.HOME_NEWS_PER_PAGE)
        for index in range(ui.HOME_NEWS_PER_PAGE):
            self.a.mode='dashboard'; self.a.frame(capture=True)
            action=self.a.tap_action(200,478+index*24+8)
            self.assertEqual(action,('news',index))
            self.a.handle_action(action)
            self.assertEqual(self.a.mode,'news')
            self.assertEqual(self.a.news_item['name'],'测试资讯 '+str(index+1))
            self.a.handle_action('news_back')

    def test_event_detail_delete_confirmation_and_back(self):
        """设备端日程详情保留查看与删除，不再有依赖输入法的「修改」。"""
        image=ui.render_event_detail(dict(date='2026-11-01',time='09:00',title='测试日程'),False)
        self.assertEqual(image.size,(600,800))
        confirm=ui.render_event_detail(dict(date='2026-11-01',time='09:00',title='测试日程'),True)
        self.assertNotEqual(image.tobytes(),confirm.tobytes())
        long_event=dict(date='2026-11-01',time='09:00',title='测\n'*50,note='长\n'*100)
        self.assertEqual(ui.render_event_detail(dict(date='2026-11-01',time='09:00',title='短'),True)
                         .crop((0,570,600,800)).tobytes(),
                         ui.render_event_detail(long_event,True).crop((0,570,600,800)).tobytes())

    def test_passive_wifi_status_is_escaped_and_never_runs_in_standby(self):
        status=dict(connected=True,enabled=True,ssid='<家里&WiFi>',address='192.168.1.2')
        self.a.wifi=Mock(); self.a.wifi.status.return_value=status; self.a.mode='pair'
        self.a.refresh_wifi_status(); self.assertEqual(self.a.wifi_view()[0]['ssid'],status['ssid'])
        self.assertTrue(self.a.redraw.is_set())
        doc=phone.home(self.a,'/test').decode()
        self.assertIn('&lt;家里&amp;WiFi&gt;',doc); self.assertNotIn('<家里&WiFi>',doc)
        self.a.standby.set(); self.a.refresh_wifi_status(); self.a.wifi.status.assert_called_once()
        with patch.object(self.a,'connection',return_value='192.168.1.2'):
            self.assertEqual(self.a.pair_image().size,(600,800))

    def test_manager_pages_have_no_removed_sections(self):
        doc=phone.settings_page(self.a,'/test').decode()
        for word in ('自选模块','我的图片','AI 用量','余额','天气城市','番茄','待机图片','离线拼音'):
            self.assertNotIn(word,doc)
        self.assertIn('深圳市气象局',doc)
        home=phone.home(self.a,'/test').decode()
        for word in ('自选模块','我的图片','AI 用量','账户'):
            self.assertNotIn(word,home)

if __name__=='__main__': unittest.main()
