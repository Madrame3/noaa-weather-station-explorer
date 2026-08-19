# Climate Station Explorer

面向科研与教学的 NOAA NCEI GHCN-Daily 与 ISD 全球气象站历史数据发现、下载和气候概览工具。

## 当前能力

- 地图点选、矩形框选与点缓冲区；
- 直接查询 NOAA 官方 GHCN-Daily 站点表与 inventory；
- 查询 NOAA ISD 站史并下载官方 ISD-Lite 逐年逐小时文件；
- 支持保留 ISD-Lite 逐小时数据，或透明生成 UTC 日汇总；
- 查看站点元数据、逐要素记录期、距离及可用年份；
- 下载 NOAA 原始 `.dly` 文件并生成规范化宽表 CSV；
- 保留测量、质量和来源标记 `mflag`、`qflag`、`sflag`；
- 整站分片、明确的失败原因、失败重试、缓存与任务恢复；
- 计算逐月、逐变量覆盖率；
- 生成参考 `climatol::diagwl` 的 Walter–Lieth 气候图；
- 每个导出任务附带 `manifest.json`、站点信息、变量表和错误清单；
- 中英文界面。

工具只接入 NOAA NCEI 第一方发布的 GHCN-Daily 与 ISD-Lite，不接入 Meteostat、商业聚合数据、再分析或预报数据。

## 启动

Windows 下双击 `start.bat`，或在项目目录运行：

```powershell
python -m climate_app
```

启动后浏览器会自动打开 `http://127.0.0.1:8765`。程序仅监听本机地址。

## 使用流程

1. 在地图上点选中心并设置半径，或选择矩形框选后依次点击两个对角；
2. 点击“查询站点”；
3. 查看 NOAA 站点元数据和逐变量记录期；
4. 选择站点、起止年份和日值变量；
5. 创建下载任务，在任务中心查看进度和具体失败原因；
6. 下载包含原始文件、规范化 CSV、覆盖率和气候图的 ZIP 导出包。

## 数据来源

- 数据集：Global Historical Climatology Network Daily（GHCN-Daily）
- 数据集：Integrated Surface Database（ISD），使用官方 ISD-Lite 子集
- 发布机构：NOAA National Centers for Environmental Information（NCEI）
- 官方目录：`https://www.ncei.noaa.gov/pub/data/ghcn/daily/`

原始 `.dly`、规范化结果和图表分开保存。程序不填补缺测值，也不修改原始文件。

## 测试

```powershell
python -m unittest discover -s tests -v
```

## 项目结构

```text
climate_app/   应用源码与内置前端资源
tests/         自动化测试
docs/          调研、需求、测试和反馈文档
data/          本地缓存、任务数据库与导出结果
packaging/     PyInstaller 配置、中间构建与运行验证产物
release/       可直接分发的 Windows x64 版本
archives/      历史源码版本压缩包
```

文档索引见 `docs/README.md`，重新构建 exe 的说明见 `packaging/README.md`。
ISD 日值的详细公式、缺测处理和使用限制见 `docs/UTC日汇总计算说明.md`。
Walter–Lieth 图的完整性门槛、实线/虚线/断线规则和年度统计限制见
`docs/Walter-Lieth缺测筛选算法说明.md`。

## ISD 日汇总说明

ISD-Lite 是 NOAA ISD 的固定宽度常用要素子集。工具提供的 ISD“日值”由逐小时
观测按 UTC 00:00–23:59 汇总，不冒充 NOAA 已发布的 GSOD 文件：平均温度等字段
取有效逐小时观测平均，最高/最低温度取逐小时样本极值，风向按风速加权矢量平均，
降水优先累加 1 小时量，缺少时累加可用 6 小时量。原始 `.gz`、来源 URL、SHA-256
和汇总依据会写入导出包。

## 当前限制

- GHCN-Daily 只提供官方日值；ISD 支持逐小时和工具生成的 UTC 日汇总；
- ISD 站史记录期不代表期间每一年一定存在文件，任务会逐年验证并报告 404；
- ISD 日汇总不等同于本地午夜划分的气象日，也不等同于 NOAA 现成 GSOD；
- 地图底图和 NOAA 数据下载需要网络；
- SVG 图表用于快速、可追溯的气候概览，不替代完整的专业气候统计流程。
