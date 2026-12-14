# GoalMate · 世界杯赛事分析与互动平台

一次进球，如何从 PDF 里的图标变成可回放的比赛事件？

[查看 60 秒产品演示](./GoalMate.mp4) · [赛报解析器](./fifa_match_report.py) · [SQL 分析与比分核验](./analysis.py)

![GoalMate 首页，赛期截图](./overview.png)

## 从赛报到时间轴

原平台采用 Python、Django、MySQL 与 ECharts。[下载 Django 项目源码与本地演示数据](./GoalMate-source.zip)。根目录另附可独立运行的 SQL 分析示例。完整平台还支持球员关系查询、校园观赛活动与比赛复盘。

| 原平台最终验收范围 | 数量 |
| --- | ---: |
| 球队 / 球员 | 48 / 1,248 |
| 赛报 / 阵容记录 | 104 / 5,321 |
| 球员单场统计 / 事件 | 3,289 / 1,623 |

![比赛时间轴](./timeline.png)

**比分校验**　PDF 中部分图标无法直接提取。解析器按分钟、球衣号码和球队匹配球员统计，再核对进球数。乌龙球计入受益球队，点球大战的 24 次罚球单列。原项目逐场按队汇总的 308 个进球与 104 场比赛的官方比分一致。

**数据解读**　换人占记录的 61.6%，每场约 9.62 次。这里按换人事件计数，不代表比赛暂停了同样多次。每场平均进球 2.96 个，不含点球大战。

## 本地复现

Python 3.10+，在仓库根目录运行。汇总示例只用标准库，在内存 SQLite 数据库中按事件类型计算占比和场均值。

```bash
python3 analysis.py
python3 -m unittest -v test_analysis
```

events.csv 为原项目验收报告的六类事件汇总。测试使用合成样例检查比分不匹配和点球大战的处理。复现单场解析时，另行安装依赖并提供相同版式的英文 FIFA Full Time Match Report。

```bash
python3 -m pip install -r requirements.txt
python3 analysis.py path/to/report.pdf
```

解析器从 Django 项目中提取，文本规范化与来源标记已简化。不同赛季和 PDF 排版可能需要调整。仓库不包含原始赛报、真实用户账号、数据库文件或球员头像库。

![运营看板，使用演示数据](./dashboard.png)

首页截图来自赛期，显示当时已完成的 102 场。最终统计覆盖 104 场。活动报名和预测数据仅用于功能演示。

数据来源包括 [FIFA 赛事报告](https://www.fifatrainingcentre.com/en/fifa-world-cup-2026/match-report-hub.php) 和 [OpenFootball](https://github.com/openfootball/worldcup)。

## 运行完整平台

解压 GoalMate-source.zip，进入含 manage.py 的目录，使用 Python 3.12 和空白虚拟环境。默认使用 SQLite，原开发环境也支持 MySQL。

```bash
python3 -m pip install -r requirements-local.txt
python3 manage.py migrate
python3 manage.py seed_demo
python3 manage.py runserver 127.0.0.1:8000
```

访问 http://127.0.0.1:8000/ 。本地看板演示账号为 goalmate_demo_admin，密码在 seed_demo 执行时随机生成并打印。仅供本机演示。第三方头像、队徽及原始 PDF 不随包分发，依赖它们的测试不在公开版验收范围内。
