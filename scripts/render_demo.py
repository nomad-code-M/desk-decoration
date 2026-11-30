"""Synthetic screenshots only; never reads private runtime data."""
import sys
from datetime import timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT)); sys.path.insert(0,str(ROOT/'kindle-standalone'))
sys.path.insert(0,str(ROOT/'tests'))
import renderer as ui
from test_standalone_layout import fixture, weather

out=ROOT/'docs/images'; out.mkdir(parents=True,exist_ok=True)
moment=ui.now().replace(hour=10,minute=28,second=0,microsecond=0)
titles=['人工智能应用加速落地，产业关注持续升温','全球市场观察：科技与金融动态',
        '新一代模型能力提升，开发者生态持续扩展','算力需求增长，基础设施建设稳步推进',
        '金融机构探索智能助手与风险管理应用','更多行业开始部署人工智能工具']
items=[dict(name=name,content=name,time=int((moment-timedelta(hours=i)).timestamp()),
            source='示例资讯',url='https://example.invalid/'+str(i)) for i,name in enumerate(titles)]
config=fixture()
state=weather()
state.update(battery=76,battery_at=moment.isoformat(),charging=True,charging_at=moment.isoformat(),
             news=items,news_at=moment.isoformat())
ui.render(config,state,moment).save(out/'dashboard.png')
ui.render_calendar(config,moment.year,moment.month,moment).save(out/'calendar.png')
ui.render_weather(state,moment).save(out/'weather.png')
ui.render_todos(config).save(out/'todos.png')
ui.render_screensaver(config,dict(system_sleep=True),moment).save(out/'standby-calendar.png')
print('Five public demo screens rendered from synthetic Shenzhen weather data.')
