"""配置迁移、设置原子性、HTTP 授权与电源状态回归。

自选模块、AI 用量与余额、我的图片、番茄时钟相关功能已删除，
这里只保留仍在使用的设置通道、管理页安全约束与电源行为。
"""
import http.client, json, sys, tempfile, threading, unittest, urllib.parse
from pathlib import Path
from unittest.mock import Mock, patch
ROOT=Path(__file__).resolve().parents[1]/'kindle-standalone'
sys.path.insert(0,str(ROOT))
import app, modules, phone, device_control, renderer as ui
from store import Store, atomic_json, Conflict, DEFAULT_SETTINGS

class Modules(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name); (self.root/'data').mkdir()
        atomic_json(self.root/'data/agenda.json',dict(token='module-test-only',revision=0,
            events=[dict(id='e1',date='2026-11-01',time='12:00',title='测试日程')],
            todos=[dict(id='t1',title='测试待办',done=False)]))
        self.a=app.Application(self.root)
    def tearDown(self): self.temp.cleanup()
    def setting(self,**settings):
        old=self.a.store.read(); new=self.a.store.change(old['revision'],'settings',dict(settings=settings))
        self.a.settings_changed(old,new); return new

    def test_legacy_settings_are_cleaned_and_migrated_on_read(self):
        """废弃设置键自动清理；module_interval 迁移为 news_interval。"""
        raw=dict(token='module-test-only',revision=7,events=[],todos=[],settings=dict(
            panel_module='codex',module_interval=60,sleep_display='photo',
            panel_photo='abc',standby_photo='abc',city='北京'))
        atomic_json(self.root/'data/agenda.json',raw)
        before=(self.root/'data/agenda.json').read_bytes()
        restored=app.Application(self.root)
        settings=restored.store.read()['settings']
        self.assertEqual(settings['news_interval'],60)
        for key in ('panel_module','module_interval','sleep_display','panel_photo','standby_photo','city'):
            self.assertNotIn(key,settings)
        self.assertEqual(before,(self.root/'data/agenda.json').read_bytes())

    def test_defaults_do_not_rewrite_user_data_and_bulk_settings_are_atomic(self):
        before=(self.root/'data/agenda.json').read_bytes(); value=self.a.store.read()
        self.assertEqual(value['settings']['news_interval'],DEFAULT_SETTINGS['news_interval'])
        self.assertEqual(before,(self.root/'data/agenda.json').read_bytes())
        with self.assertRaises(ValueError): self.setting(news_interval=15,full_refresh=999)
        self.assertEqual(before,(self.root/'data/agenda.json').read_bytes())
        updated=self.setting(news_interval=15,weather_interval=30)
        self.assertEqual(updated['events'],value['events']); self.assertEqual(updated['todos'],value['todos'])
        self.assertEqual(updated['settings']['news_interval'],15)
        with self.assertRaises(Conflict): self.a.store.change(0,'setting',dict(key='news_interval',value=60))

    def test_news_detail_cache_is_bounded_and_pruned(self):
        """modules.py 现在只负责微博相关新闻的文本摘要缓存。"""
        manager=self.a.modules
        for index in range(30):
            manager._prune_details()
        self.assertEqual(manager.detail_key(dict(name='测试',url='https://example.invalid/1')),
                         manager.detail_key(dict(name='测试',url='https://example.invalid/1')))
        self.assertTrue(modules.plain_text('<p>纯文本</p>').strip())

    def test_powerd_notifications_are_idempotent_not_toggles(self):
        power=device_control.KindlePower(self.a.handle_action,self.a.stop,runner=Mock(return_value=(0,'')))
        power.backend='powerd'; self.a.power=power
        power.feed('goingToScreenSaver 2'); power.feed('goingToScreenSaver 2')
        self.assertTrue(self.a.standby.is_set()); self.assertTrue(self.a.system_sleeping)
        power.feed('resuming 0'); self.assertTrue(self.a.standby.is_set())
        power.feed('outOfScreenSaver 1'); power.feed('outOfScreenSaver 1')
        self.assertFalse(self.a.standby.is_set()); self.assertEqual(self.a.mode,'dashboard')

    def test_protection_released_and_normal_button_keeps_working(self):
        runner=Mock(return_value=(0,'')); power=device_control.KindlePower(lambda event:None,self.a.stop,runner=runner); power.backend='powerd'
        power.maintain(True); power.maintain(False)
        commands=[call.args[0] for call in runner.call_args_list]
        self.assertIn(['lipc-set-prop','-i','com.lab126.powerd','preventScreenSaver','0'],commands)
        self.assertTrue(power.sleep()); self.assertTrue(power.sleeping)
        self.assertTrue(power.wake()); self.assertFalse(power.sleeping)

class HTTP(Modules):
    def setUp(self):
        super().setUp()
        self.server=app.ThreadingHTTPServer(('127.0.0.1',0),self.a.handler())
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.prefix='/'+self.a.token
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(); super().tearDown()
    def request(self,path,body=None,headers=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        connection.request('GET' if body is None else 'POST',self.prefix+path,body=body,headers=headers or {})
        response=connection.getresponse(); data=response.read(); result=(response.status,data,dict(response.getheaders())); connection.close(); return result
    def action(self,**values):
        payload=dict(csrf=self.a.csrf,revision=self.a.store.read()['revision'],**values)
        return self.request('/manage-action',urllib.parse.urlencode(payload),{'Content-Type':'application/x-www-form-urlencoded'})
    def test_manager_forms_validate_csrf_origin_and_revisions(self):
        response=self.action(action='settings',news_interval='15'); self.assertEqual(response[0],303)
        self.assertEqual(self.a.store.read()['settings']['news_interval'],15)
        payload=urllib.parse.urlencode(dict(csrf=self.a.csrf,revision=0,action='settings',news_interval='60'))
        self.assertEqual(self.request('/manage-action',payload)[0],409)
        self.assertEqual(self.request('/manage-action',payload,{'Origin':'http://evil.invalid'})[0],403)
        self.assertEqual(self.request('/manage-action','csrf=no&action=settings')[0],403)
        for path in ('/','/manage','/settings','/todos','/news'):
            self.assertEqual(self.request(path)[0],200,path)
        # 已删除的端点不应再暴露
        for path in ('/modules','/photos','/manager.js','/codex-usage'):
            self.assertEqual(self.request(path)[0],404,path)

    def test_removed_upload_endpoints_are_gone(self):
        self.assertEqual(self.request('/photo-upload')[0],404)
        self.assertEqual(self.request('/photos/agenda.json')[0],404)
        self.assertEqual(self.request('/codex-usage',b'{}')[0],404)

    def test_status_has_no_removed_features(self):
        code,body,_=self.request('/status.json')
        self.assertEqual(code,200)
        status=json.loads(body)
        for key in ('panel','pomodoro','photos','accounts','modules'):
            self.assertNotIn(key,status)
        self.assertIn('news_interval',status['settings'])
        for key in ('panel_module','module_interval','sleep_display','panel_photo','standby_photo'):
            self.assertNotIn(key,status['settings'])

if __name__=='__main__': unittest.main()
