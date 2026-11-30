# Kindle Desk v2 · 老 Kindle 桌面看板

把闲置的老 Kindle，变成可以每天使用的墨水屏桌面看板。

当前时间、深圳天气、待办、热点资讯、日程五块固定排布，日历与天气采用华为 / HarmonyOS 风格绘制。安装完成后，电脑可以关机。

![首页示例](docs/images/dashboard.png)

> 示例图为设备效果示意，屏幕使用虚构示例数据。核心功能已在 **Kindle Basic 7 / KT2（2014），固件 5.12.2.2，600×800** 上运行验证。公开包更换了开源字体并增加首次安装工具，通过电脑侧自检；其他机型尚未验证。

[更新与待机实测](CHANGELOG.md)

## 能做什么

| 功能 | 使用方式 |
| --- | --- |
| 当前时间 | 首页大字号时钟、日期、星期、农历与节气；点击整块时间区打开当月月历。 |
| 深圳天气 | 固定显示深圳市气象局（台）的实况、今日高低温、湿度、风力、气压、能见度与预警；点击天气卡查看逐时曲线与未来十天预报。 |
| 待办事项 | 首页显示三条未完成待办；点方框勾选完成，后续待办自动补位，完成记录仍可查看。 |
| 热点资讯 | 多源合并去重、按设定周期刷新；点标题查看全文，点资讯区进入近 48 小时历史。 |
| 日程 | 首页显示四条即将到来的日程；点日程进入全部列表，点日期或时间区进入月历。 |
| 华为风格日历 | 整月网格含农历、节气、节假日，今日反白圆点，有日程的日期带圆点；待机页为大日历。 |
| 手机 / 电脑管理 | 扫码编辑日程与待办、调整设置、连接 Wi-Fi；日程与待办数据只存本机，无需联网。 |
| 墨水屏刷新 | 启动全刷，随后每 10 次实际画面变化全刷一次，减少残影。 |
| 无线更新 | 打开手机连接页后，电脑可在同一局域网更新程序，保留日程和待办。 |

天气、日历和资讯的界面按华为风格绘制；天气数据来自**深圳市气象局（台）**公开数据文件，界面与数据源解耦。日程、待办、月历、农历节气在断网时照常工作，天气与资讯断网时显示上次缓存。看板显示与系统待机分开：短按电源键进入待机，待机画面按日更新，不显示会冻结的实时时钟。详见 [待机实测与限制](CHANGELOG.md)。

## 开始之前

这是一套**已越狱 Kindle 上的看板应用**，不是通用越狱工具，也不是任意 Kindle 都能直接安装的商店应用。

目前支持目标是 KT2 的 600×800 竖屏、`eips` 显示和原生触摸接口。安装前需要准备兼容的越狱/启动器以及带 Pillow 的 Kindle Python 3.9 运行环境。

**先看 [安装指南](docs/INSTALL.md)**，确认型号和环境，再复制程序。完整操作见 [使用说明](docs/USAGE.md)，遇到问题见 [常见问题](docs/FAQ.md)。

## 首次安装

电脑安装 Python 3.9 或更高版本，下载仓库并解压。按安装指南准备好 Kindle 的 Python 环境，退出 Kindle 上的其他全屏应用后接入 USB。

```sh
python -m pip install -r requirements.txt
python install.py --check
python install.py F:/
```

`F:/` 只是示例，请换成你的 Kindle 磁盘根目录。macOS / Linux 传入实际挂载目录即可。安装工具只接受含 `documents` 和 Kindle Python 运行环境的目录，遇到已有看板会停止，不会把旧日程替换成空数据。

完成后安全弹出，连接 Wi-Fi，在书库打开 `IndependentDashboard`；若你的启动环境不支持书库脚本入口，从 KUAL 菜单打开 **Kindle Desk**。初次启动日程、待办为空，点手机图标扫码在手机或电脑管理页添加。

## 画面预览

以下均为示例数据。

| 首页 | 天气详情 | 月历 |
| --- | --- | --- |
| ![首页](docs/images/dashboard.png) | ![天气详情](docs/images/weather.png) | ![日历](docs/images/calendar.png) |

| 全部待办 | 待机大日历 |
| --- | --- |
| ![全部待办](docs/images/todos.png) | ![待机大日历](docs/images/standby-calendar.png) |

## 数据和项目结构

```text
kindle-standalone/   Kindle 应用、字体、深圳天气解析与二维码组件
extensions/         KUAL 启动入口
install.py          首次 USB 安装（已有安装会拒绝覆盖）
docs/               安装指南、使用说明、示例画面
scripts/            示例画面与公开包构建工具
tests/              数据保存、触摸、刷新、天气解析与更新恢复等回归检查
```

每台设备首次安装时生成随机连接凭据。私有数据保存在设备的 `kindle-standalone/data/`；电脑无线更新的凭据保存在本地 `wireless-device.json`。两者都被 Git 忽略，也不会打进公开发布包。不要公开自己设备的连接二维码。

没有账号系统或云端日程服务。程序联网获取深圳市气象局天气数据与公开资讯；第三方数据服务的可用性会影响这些内容。天气、日历与资讯的界面为本项目自行绘制，不含华为官方应用、SDK 或数据接口。

## 开发与贡献

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/render_demo.py
python scripts/build_release.py
```

Python 源码兼容 3.9。桌面端可执行 `python dev_preview.py` 启动本地预览服务，在浏览器里按 600×800 查看真实界面并热重载；此模式不验证 Kindle 硬件接口。

欢迎反馈其他机型的适配情况。提交问题时写明型号、固件、启动方式和现象，日志中请去掉连接凭据及个人日程。

## 许可与致谢

本项目原创代码使用 [MIT License](LICENSE)。第三方字体与库继续使用各自许可，见 [第三方组件说明](THIRD_PARTY_NOTICES.md)。

感谢 KindleModding、NiLuJe、Adobe 思源字体、lunar-python、深圳市气象局（台），以及相关开源社区。Kindle 是 Amazon 的商标，本项目为社区项目，与 Amazon 无关联。
