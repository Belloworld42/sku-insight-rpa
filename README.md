# 细分 SKU 情报台（sku-insight-rpa）

针对 macOS 目标电商 App 的真实 GUI RPA 工具：采集品牌销量榜前 N 商品内的**细分 SKU**（美妆按色号、服装按颜色 × 尺码），输出当前价、近 90 天历史价格走势、卖出 100 件耗时、细分销量，并联网核验日本 / 韩国 / 中国香港专柜价。所有数值均来自真实界面截图 / OCR 或可追溯公开来源，**不估算、不插值、不造假**。

- **平台**：macOS（Swift 原生 CGEvent + Apple Vision OCR 核心，Python 3 编排）
- **形态**：可视化控制台（多品牌队列）+ 自包含单文件 HTML 报告 + JSON / CSV
- **数据现状示例**：Dior 85 条、Chanel 42 条、巴塔哥尼亚 137 条细分 SKU（见本地 `data/`）

## 数据真实性红线

1. 当前价、发售价、最低出价、成交均价、走势、细分销量、卖出 100 件耗时必须来自真实目标电商 App 截图/OCR 或联网核验来源；无法确认的字段保持 `null` 并写明原因。
2. **细分筛选硬门禁**：仅当 `filter_applied` 为真（确实命中色号或颜色×尺码筛选；单规格商品须核对购买记录全为该规格）且显式选中「90天」时，才写入近 90 天 `price_history`；「全部」混合口径、30 天窗口、截图错配一律清空并写 `price_history_note`。
3. 服装**当前价**来自「立即购买」规格面板逐尺码独立价；**100 件耗时与走势**来自「最近购买」弹层平铺的「颜色×尺码」芯片筛选。严禁拿颜色卡片价或某个尺码价套给同色其他尺码。
4. 严格色号匹配：`黑色/BLK` 与 `黑色/Black` 不可混配；GUI 定向补价须按 `parent_title` 精确匹配 live 商品卡（销量排序会变动）。
5. 缺货细分显示 `¥--` 时，仅命中细分筛选的条目可用趋势区真实「最低出价」回填，并标注「最低出价 · 细分缺货」；连最低出价也为 `¥--` 时保持 `null`。
6. 界面与导出 CSV **不展示**全规格累计「最近购买（N万+）」数量，也**不展示**「平均当前价」；列表与 CSV 默认按「卖出 100 件耗时：短 → 长」排序。

## 运行环境

- macOS + 已安装目标电商 App；系统未锁屏
- 授权「系统设置 → 隐私与安全性 → 辅助功能」给运行本程序的终端 / WorkBuddy，以及屏幕录制权限
- Python 3.10+，依赖：`pip3 install pillow requests`
- `./durpa_core` 为预编译的 Swift 核心；若与当前系统不兼容，可从源码重编：

```bash
swiftc -O swift/DURpaCore.swift -o durpa_core
```

## 快速开始

**方式一：可视化控制台（推荐）**

```bash
python3 server.py
# 浏览器打开 http://127.0.0.1:8765/
```

在页面中勾选品牌、设置商品数（默认 10）与细分销量前 N（默认 10），点击「启动选中品牌采集」。多个品牌按顺序排队运行（目标电商 App 同一时间只能执行一个 GUI 任务）；采集完成后自动刷新报告。

**方式二：命令行**

```bash
# 美妆色号链路（默认）
python3 run.py --brand Dior --top 10

# 服装颜色 × 全尺码链路，带 45 分钟硬预算
python3 run.py --brand 巴塔哥尼亚 --top 10 --max-minutes 45

# 仅用已有收敛数据重新核验日/韩/港专柜价
python3 run.py --brand Dior --overseas-only

# 跳过 App 采集，直接重建 JSON/CSV/HTML
python3 run.py --brand Dior --skip-rpa
```

常用参数：`--category auto|cosmetics|apparel`、`--one-size`（退回每色 1 尺码的旧口径）、`--no-self-check`、`--self-check-max-items 8`、`--self-check-seconds 180`、`--no-live-overseas`、`--parent-only`（旧 SPU 聚合级采集器）。

## 采集口径与数据流

| 环节 | 真实来源 | 关键实现 |
|---|---|---|
| 品牌销量榜与卡片校验 | 搜索结果页，清理开屏广告/优惠券后校验品牌词元 | `du_rpa/collector.py` |
| 美妆色号细分 | 系列弹窗按销量排序 → 色号筛选「最近购买」→ 显式 90 天走势数字化 | `du_rpa/variant_collector.py`、`chart_digitizer.py` |
| 服装逐尺码当前价 | 商品详情页「立即购买」→ 选颜色 → 尺码区逐尺码独立价（双排版解析 + 2× 放大 OCR） | `du_rpa/recover_buy_panel_prices.py`、`size_norm.py` |
| 服装逐尺码耗时/走势 | 「最近购买」弹层平铺芯片行，从最左逐页建立「尺码→页」索引后回访点击 | `du_rpa/apparel_collector.py`、`color_match.py` |
| 严格色号/尺码归并 | 统一色号身份与尺码归一化，禁止中文前缀混配与数字→尺码猜测 | `du_rpa/color_match.py`、`size_norm.py` |
| 专柜价核验 | 联网检索日本 / 韩国 / 中国香港公开来源，缓存到 `verified_sources_<brand>.json` | `du_rpa/overseas.py`、`assemble.py` |
| 采集后自检 | 先对已存真实截图离线补救，再有预算地定向重采（默认 ≤8 条 / 180 秒，单条仅 1 次） | `du_rpa/self_check.py` |
| 多批次互补合并 | 按 (父商品, 色号, 尺码) 只填空不覆写真值 | `du_rpa/merge_apparel_sizes.py` |
| 证据驱动整改 | 按逐条截图审计结果执行可复现的数据修复 | `du_rpa/truth_audit_fix.py` |

**输出**：`data/<brand>_variant_raw.json`（原始）→ `data/<brand>_variant_data.json` / `.csv`（收敛后）→ `<brand>_variant_data_report.html`、`index.html`（内嵌证据图、可筛选排序/放大/导出 CSV 的多品牌看板）。全部运行产物只留本地。

## 自动清理与 WebP 证据库

每次重跑采集、自检或刷新看板（`build_dashboard()`）都会自动执行 `du_rpa/cleanup_runs.auto_cleanup()`，无需单独发清理指令：

1. 扫描 `data/`、`runs/` JSON/日志/审计、HTML 中的全部图片引用；
2. 将被引用截图原位转为 **WebP**（quality 85），同步改写所有引用路径，并以硬链接镜像到 `runs/evidence/`；
3. 校验证据库完好后，分批删除被替代的 PNG 和所有未被引用的探针/中间态截图；JSON、日志与审计文件永不删除；
4. 结果写入 `runs/cleanup_report_*.json`（`broken_evidence_links_after=0`），转换映射写入 `runs/evidence_webp_manifest.json`。

手动评估可执行 `python3 -m du_rpa.cleanup_runs`（dry-run）或加 `--apply`；临时关闭自动钩子设置 `NO_AUTO_CLEANUP=1`。`ui_builder._resolve_evidence_path()` 同时兼容历史 `.png` 引用，不会静默丢图。

## 外网只读分享

`du_rpa/publish_builder.py` 从当前 `index.html` 生成只读分享版 `publish_site/index.html`：内嵌全品牌数据与证据图，保留筛选、排序、大图预览与 CSV 导出，同步裁剪掉依赖本机后端的控制台 DOM **及其脚本块**（只删 DOM 会导致初始化异常、页面无数据）。

```bash
./publish_external.sh
```

脚本会先重建分享页，再启动 `127.0.0.1:8766` 静态服务与 Cloudflare Quick Tunnel，输出公网 HTTPS 地址。该方案依赖本机保持在线，重启后域名会变化；若需要长期固定的公网链接，可另行部署到静态托管。

## 项目结构

| 路径 | 作用 |
|---|---|
| `swift/DURpaCore.swift` → `./durpa_core` | macOS CGEvent / Vision OCR / 窗口截图原生核心 |
| `du_rpa/core.py` | `AppDriver` 封装、坐标换算、趋势区解析 |
| `du_rpa/apparel_collector.py` | 服装颜色×尺码全链路与品牌别名 |
| `du_rpa/variant_collector.py` | 美妆色号细分主链路 |
| `du_rpa/self_check.py` / `trend_repair.py` | 有预算自检与走势定向复采 |
| `du_rpa/recover_buy_panel_prices.py` / `gui_price_recovery.py` | 规格面板双排版价格离线复核与真机定向补价 |
| `du_rpa/assemble.py` / `ui_builder.py` / `dashboard.py` | 收敛、单品牌报告与多品牌控制台生成 |
| `du_rpa/cleanup_runs.py` | WebP 证据归档、引用同步与每次重建自动清理 |
| `du_rpa/publish_builder.py` / `publish_external.sh` | 外网只读分享页构建与发布 |
| `run.py` / `server.py` | 命令行入口与本机控制台服务 |
| `AGENTS.md` | 仓库级强制工作约定（Git、真实性红线、口径规范） |
| `team/ROLES.json` | 专项项目组角色分工与协作协议 |

## 专项项目组与协作约定

项目组由**主管（team-lead）**统筹验收，下设 `dev` 研发、`ops` 运维、`pm` 产品、`design` 设计、`qa` 数据真实性审计、`test` 测试工程师六个岗位；角色边界与协议见 `team/ROLES.json`，所有改动前须阅读 `AGENTS.md`。

- **Git**：每次代码/配置/文档改动后自动 `commit` + `push origin main`，不留未提交改动；`data/`、`runs/`、`index.html`、`*_variant_data_report.html` 等运行产物由 `.gitignore` 排除，**只管理代码，不管理数据**。
- **校验**：改动后运行 `python3 -m py_compile du_rpa/*.py run.py server.py`；重建 HTML 后对内嵌 `<script>` 执行 `node --check`，核对 JSON/CSV 条数一致；关键回归须通过 `test` 岗断言与真实页面渲染验收，未通过不得发布。
