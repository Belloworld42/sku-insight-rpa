# AGENTS.md — sku-insight-rpa

本文件是仓库级工作约定，任何 AI 编码助手/代理在本仓库改动前必须阅读并遵守。

## 1. Git 与 GitHub 提交规则（强制）

- **自动提交并推送，无需用户确认或提醒**：每次改动（代码、脚本、文档、仓库约定文件；不含运行产出的数据）完成后，代理必须立即自行执行：
  ```bash
  git add -A
  git commit -m "<简明说明改动>"
  git push origin main --tags
  ```
  不要等用户发话、不要询问是否提交或推送、不要把未提交或未推送的改动留在工作区；本地 `main` 与 `origin/main` 必须始终保持一致。
- 若远端尚未配置、认证失败或网络不可达，必须显式告知用户需要补充的 remote 地址或授权，不得静默跳过推送；待远端恢复后第一时间补推。
- 重要里程碑打版本 tag（已有 `v1.0.0`、`v1.1.0`）。
- **Git 只管理代码，不管理运行产出的数据**：`data/` 整个目录（原始/收敛 JSON、CSV、海外核验来源、运行时品牌配置 `brands.json`、缩略图）、`runs/`（GUI 截图与断点，已自动转 WebP 归档）、`index.html` 与 `*_variant_data_report.html`（可重建看板）、`__pycache__` 一律只留本地，不提交、不推送；默认品牌定义在 `du_rpa/dashboard.py` 的 `DEFAULT_BRANDS`。
- 采集产物由 RPA 在本地生成，仓库克隆后运行采集即可重建；发现历史中误入库的数据文件时应从索引和 git 历史中清除。
- 每次改动后运行基本校验：`python3 -m py_compile du_rpa/*.py run.py server.py`；若重建 HTML，抽取内嵌 `<script>` 用 `node --check` 校验；核对 JSON 与 CSV 条数一致、CSV 不含 `purchase_records_label_raw` 列。
- **runs/ 自动空间治理与 WebP 证据库**：截图仅作真实证据与审计溯源，**每次重跑数据/重建看板时自动清理，不需要人工发指令**——`build_dashboard()` 开头调用 `du_rpa.cleanup_runs.auto_cleanup()`，先将被引用 PNG/JPG 原位转为 WebP（quality 85）并同步改写 `data/`、`runs/` JSON/日志与 HTML 中的图片引用，再以硬链接镜像到 `runs/evidence/`，校验证据库完好后分批删除被替代的 PNG 与所有未被引用的截图；JSON / 日志 / 审计文件永不删除，报告写入 `runs/cleanup_report_*.json`（须核对 `broken_evidence_links_after=0`），映射表在 `runs/evidence_webp_manifest.json`。手动可执行 `python3 -m du_rpa.cleanup_runs`（dry-run）或 `--apply`；临时关闭自动钩子设置 `NO_AUTO_CLEANUP=1`。`ui_builder._resolve_evidence_path()` 提供 WebP/evidence 回退查找，保证旧 `.png` 引用也不会静默丢图。

- **重写 git 历史前必须先备份本地 `data/`**：`git filter-branch` 等命令会重建工作树并可能误删被忽略的本地数据；执行前把 `data/` 完整复制到工作区外的备份目录，执行后逐项核对 `data/` 文件完好并必要时恢复。

## 2. 数据真实性红线（不可违反）

- 所有当前价、发售价、最低出价、成交均价、价格走势、细分销量、「卖出 100 件耗时」必须来自真实目标电商 App GUI 截图/OCR 或联网核验来源；无法确认的字段保持 `null` / `unverified`，**严禁编造、插值或拿全规格值冒充细分值**。
- UI 与导出 CSV **不展示**全规格「购买记录（N万+）」累计数；该原始证据字段仅保留在 JSON 中供溯源。
- 缺货细分若显示 `¥--`，可用趋势区真实「最低出价」回填，但必须在界面标注「最低出价 · 细分缺货」并同时保留最近成交价与发售价；连最低出价也为 `¥--` 时保持「未获取」。
- 清洗/收敛数据时必须按真实截图逐条审计，审计依据可追溯，不得仅靠关键字猜删。

## 3. 项目结构与关键入口

| 路径 | 作用 |
|---|---|
| `swift/DURpaCore.swift` → `./durpa_core` | macOS CGEvent / Apple Vision OCR / 窗口截图核心 |
| `du_rpa/core.py` | `AppDriver` 封装与 `extract_trend_prices()` 趋势区价格解析 |
| `du_rpa/collector.py` | `search_brand()`：开屏广告/优惠券弹窗清理 + 销量榜导航与品牌硬校验 |
| `du_rpa/variant_collector.py` | 美妆色号细分主链路（系列弹窗按销量排序 + 色号筛选购买记录 + 走势数字化） |
| `du_rpa/apparel_collector.py` | 服装颜色×尺码细分主链路与品牌别名 |
| `du_rpa/sub_top10.py` | 销量前 10 商品 × 细分销量前 10、动态滚动校准与断点续采 |
| `du_rpa/finalize_top10.py` | 质量收敛（去重、互补字段合并、同步 checkpoint → raw、重建全部产物） |
| `du_rpa/chanel_finalize.py` | Chanel 专项按真实截图审计收敛 |
| `du_rpa/price_patch.py` | 对已保存真实截图离线重 OCR 回填价格字段 |
| `du_rpa/trend_repair.py` / `du_rpa/trend_offline_patch.py` / `du_rpa/self_check.py` | 定向复采、截图离线走势补回、采集后有预算上限的自检重采 |
| `du_rpa/ui_builder.py` / `dashboard.py` / `assemble.py` / `thumbnails.py` | 单品牌报告、多品牌控制台、CSV、细分主图 |
| `run.py` / `server.py` | 命令行入口与 `http://127.0.0.1:8765/` 可视化控制台服务 |

数据产物：`data/{brand}_variant_raw.json`（原始）、`data/{brand}_variant_data.json` / `.csv`（收敛后）、`{brand}_variant_data_report.html`、`index.html`（内嵌全品牌数据集）。

## 4. UI 与运行约定

- 多品牌控制台同时支持 `http://127.0.0.1:8765/`、`file://` 与 WorkBuddy 预览面板打开；API 固定指向 `http://127.0.0.1:8765`（CORS 已开启），刷新/自动跳转逻辑见 `dashboard.py` 的 `probeBackend()` 与 `reloadFresh()`。
- 启动 RPA 前确保目标电商 App 可激活、macOS 辅助功能权限已授权、Mac 未锁屏。
- 列表前展示细分 SKU 主图并可点击放大；证据截图支持直接预览与 lightbox。
- 所有列表与导出 CSV 默认按「卖出 100 件耗时：短 → 长」排序（无耗时的数据排末尾），可选切换其他排序。
- 页首不展示「平均当前价」KPI；价格走势统一标注为「近 90 天历史价格走势」，仅写入显式选中「90天」且命中细分筛选的真实折线像素数字化结果。
- **细分筛选硬门禁（三条链路一致）**：`variant_collector.py`、`apparel_collector.py`、`trend_repair.py` 只有在 `filter_applied` / `picked` 为真（确实命中色号或颜色×尺码筛选；单规格商品须核对购买记录全为该规格）时才允许写入 `price_history`；否则清空并写 `price_history_note`，绝不允许「全部」混合口径冒充细分走势。
- 走势缺失时应先查已存弹层截图是否被滚到购买记录区；`du_rpa/trend_repair.py` 可定向复采（回到顶部 → 点 90天 → 数字化），审计存 `runs/<brand>_trend_repair_*/audit.json`。对已保存真实截图中确有折线且命中细分的情况，`du_rpa/trend_offline_patch.py` 可用放大 OCR 补齐 y 轴刻度后离线数字化补回，审计存 `runs/trend_offline_patch_audit.json`。未命中细分筛选（停在「全部」混合口径）、截图错配或 App 未绘制青色折线的，必须清除/保持 `price_history=[]` 并在 `price_history_note` 注明原因，不得用混合口径替代或估算。
- 日/韩/中国香港专柜价核验已集成进主流程：`assemble.merge_overseas()` 优先读 `data/verified_sources_<brand>.json`，缺失地区在 `run.py` 中默认联网检索（按 canonical 去重并回填缓存），`--no-live-overseas` 可关闭；控制台每行「核验专柜价」按钮走 `/api/overseas` → `run.py --overseas-only`，无真实来源保持 `price=null`。
- **采集后自检（默认开启，`du_rpa/self_check.py`）**：先对缺失字段的已存真实截图做离线补救（零 GUI 耗时，只填空不覆写），再对「可恢复」的当前价/走势缺失条目定向重采；硬预算为 `--self-check-max-items`（默认 8 条）、`--self-check-seconds`（默认 180 秒）、每条最多重试一次，预算耗尽即停止并记录 `budget_exceeded`。已确认 App 未绘制青色折线、混合口径或截图错配的条目标为不可重试，避免浪费整体任务时间；自检报告存 `runs/<brand>_self_check_audit.json`，补回字段同步回 raw JSON；`--no-self-check` 可关闭。
- **规格面板双排版解析与严格匹配**：`recover_buy_panel_prices.parse_buy_panel_size_prices()` 为唯一价格解析入口，同时支持「尺码+身高体重提示同行带价」与「尺码行 + 下方对齐价格行」两种真实排版，并叠加 2× 放大 OCR 补读模糊 `¥` 数值；匹配颜色时若两侧都带 `/色号` 必须色号完全一致，严禁把 `黑色/BLK` 与 `黑色/Black` 等中文前缀相同但色号不同的卡片混配；GUI 定向补价须按 `parent_title` 精确匹配 live 商品卡（销量排序会变动），不得按 rank 下标直接套用。离线补回见 `du_rpa/recover_buy_panel_prices.py`，定向 GUI 补价见 `du_rpa/gui_price_recovery.py`，均只填空不覆写真值。
- **专项项目组与角色分工**：`team/ROLES.json` 定义本项目组——主管（team-lead，统筹与验收）+ `dev` 研发、`ops` 运维、`pm` 产品、`design` 设计、`qa` 数据质量与真实性审计、`test` 测试工程师。各角色仅在本岗位职责范围内改动；首轮先只读审计、经主管确认后再实施；测试岗负责回归与发布前验收，未通过不得发布；所有角色共同遵守本文件的真实性红线与 Git 约定，代码改动由主管统一提交推送。

- **服装细分到尺码**：`apparel_collector.py` 默认遍历同一颜色×尺码的全部组合（`run.py --one-size` 可退回每色 1 尺码）。两条独立且必须同时遵守的真实来源：(1) **当前价**来自商品详情页「立即购买」规格面板——选颜色后其下方尺码区对每个尺码显示**独立价格**（如石洗灰/STH XS ¥1205、XL ¥889，煤橙色/CLOR S ¥1512），严禁拿颜色卡片价或某个尺码价套给同色其他尺码；`¥--` 记 `null`。(2) **100 件耗时与近 90 天走势**来自「最近购买」弹层平铺的「颜色×尺码」芯片行：芯片行横向按颜色分组铺开全商品规格，同色尺码常跨相邻两页（如 XS/S/M/L 与 XL/XXL/XXXL），必须在「全部」最左起点逐页放大 OCR 建立「尺码→页」索引，再从终点向左逐页现场识别点击，绝不因「选择规格」跳转后的单页看不到全部尺码就提前放弃，也不依赖累计滑动次数的绝对页码（横向列表有惯性会偏移）；点击后以购买记录规格列放大 OCR 校验，规格列字迹过浅时可由「规格面板该尺码独立价 == 筛选后详情顶部价」交叉印证，其余不一致即清空耗时与走势并写 `price_history_note`，宁可留空不串色。底部弹层的下拉/回顶拖动必须短距离并检查弹层存活，避免把弹层拉关闭；`self_check._retry_apparel` 定向复采传入目标 `size`，不得用别的尺码覆盖。
