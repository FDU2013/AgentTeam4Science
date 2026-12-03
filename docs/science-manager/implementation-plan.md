# ScienceManager 实施与验收

适用于 AgentTeam4Science 的 Windows 源码安装，科研内核版本为 `1.0.0`，项目格式为 `agent-team/v3`，科研数据格式为 `science-manager/v2`。默认入口是 [打开科研管理](../../science-manager/打开科研管理.bat)，端口为 47363。

## 实施顺序

| 步骤 | 交付物 | 进入下一步的条件 |
| --- | --- | --- |
| 1 · 建库 | 项目隔离的 Paper、Idea、稳定编号、清单和共享 CLI | 在中文路径以标题、URL、PDF 或一句话 Idea 成功建档 |
| 2 · 托管 | 暂存事务、文件校验、审计历史、PDF 替换和回收站 | 故障后恢复到完整状态，相同建档请求仅有一条记录 |
| 3 · 科研协作 | 多标签比较、独立的相关度与风险、运行与结果表、区块锁和租约 | 实验数据可回溯，网页编辑与 Agent 写入能检测冲突 |
| 4 · 网页 | 项目选择与切换、双栏检索、参照比较、预览与人工复核、本机授权 | 浏览器能够读写同一科研库，版本和资源边界生效 |
| 5 · 精读 | 管理和阅读双技能、出处模板及人工复核流程 | 一篇真实论文从原文走到有证据的比较和复核记录 |
| 6 · 记忆与流程 | 五槽位交接记忆，初始化、送验、验收和发布流程移除个人库与 Obsidian 依赖 | 新建项目无需配置个人库，角色记忆与发布快照正常工作 |
| 7 · 分发 | 17 项技能、9 个手册分类、四项服务与五个桌面快捷方式 | 临时宿主安装、卸载与 Windows 冷启动回归通过 |

## 入口与写入规则

- 科研 MCP、CLI 与网页共用 `science_core` 的数据校验、锁、事务、图谱和审计。已有项目首次建档时创建 `public/science/`，团队仓库占用此名时创建 `public/at-science/`。[命令与 JSON 示例](../../skills/at-science-manager/references/commands.md)
- 本地服务提供 `/api/health`、`/api/version-status`、`/api/projects`。项目的 `snapshot` 通过 ETag 追踪条目、关系、锁、关联需求和托管文件的修改。写入与本机动作需同源并携带 `X-Science-Request: 1`。
- 条目编辑用 `PATCH .../entries/<id>`，请求携带 `expected_revision`。网页进入编辑时持有 90 秒租约，每 30 秒续租。Windows 使用系统 Windows.Data.Pdf 组件逐页渲染原文，支持输入页码跳转和打开原始 PDF。精读 HTML 只通过资源包专用路由预览。复现启动经 inspect、approve、run 三步，授权记录归属本机账户。
- 网页要求同步版本时，在原安装位置重跑仓库安装器。自定义安装目录可用 `python science-manager/serve.py --skill-dir "<已安装技能目录>/at-science-manager"`。

## 科研 MCP

Agent 使用 `agent-team-science`。在包含 `AT.json` 的项目或角色子目录传入绝对 `working_dir`，`science_get` 返回托管正本路径和 revision。服务、网页和 CLI 共用事务与租约。宿主安装与卸载按 Codex、Antigravity 各自的所有权标记执行。[工具参考](../../skills/at-science-manager/references/commands.md) · [安装说明](../../README.md)

### MCP 改造验收

三个迭代均使用临时 AT 项目。最终服务提供 12 个工具，包括 Iter1 的 11 个核心工具与 Iter3 的 `science_read_asset`。空库查询返回 `initialized: false`，首次建档完成初始化。网页 `/api/version-status` 和 `science_inspect` 分别列出两个宿主的安装状态。网页按 `--skill-dir` 指定的副本校验写入；默认优先已安装的 Codex，再选 Antigravity。未安装时可独立使用网页。

| 编号 | 验收场景与观察项 | 可重复验证 |
| --- | --- | --- |
| AC-M01 | 真实 stdio 服务协商四个协议版本，发现核心工具、读写注解、握手指令。错误帧后仍可 ping。 | `test_discovery_and_boundaries`、`test_protocol_versions_and_invalid_frames` |
| AC-M02 | 从角色目录找到项目，拒绝越出宿主工作区的目标，导入位于工作区外的 PDF。 | `test_discovery_and_boundaries`、`test_real_codex_tool_call` |
| AC-M03 | 同一幂等键只建一条论文。PDF、Markdown、带图 HTML、出处表、比较关系、运行及结果表可经 MCP 追溯。 | `test_reading_runs_graph_and_recycle` |
| AC-M04 | 网页租约、旧条目或关系图 revision、区块锁、不同 PDF 替换均返回对应结果。 | `test_web_lease_protection_and_revision`、`test_reading_runs_graph_and_recycle` |
| AC-M05 | 人工动作和字段受保护。真实 Codex 会话调用预检、软删和恢复；现有 CLI 与网页回归仍通过。 | `test_discovery_and_boundaries`、`test_real_codex_tool_call`、`test_science.py` |
| AC-M06 | 临时 Codex 配置迁移通讯旧标记，注册双服务，保留用户自管的同名服务；原工作区逐名核验 17 个技能。 | `test_mcp_install.py`、`test_chat_install.py`、`test_uninstall.py` |
| AC-M07 | Antigravity 合并双 MCP、保存备份，在配置损坏或存在第三方条目时保留原文件或对应条目。独立 runner 使用隔离的会话快照夹具核验注销。 | `test_custom_config_foreign_invalid_and_export`、`test_concurrent_registration` |
| AC-M08 | 按两端的真实启动配置分别启动服务，读写共享条目。分别卸载任一端后，另一端的科研和通讯服务仍可调用。 | `test_legacy_migration_and_two_independent_uninstalls` |
| AC-M09 | Codex 发现已安装的两个科研技能；精读材料经已安装的科研 MCP 归档，在 Edge 中复核并生成 `human:web` 审计。手册索引覆盖全部 17 项。 | `test_real_codex_tool_call`、`test_review_from_installed_mcp`、手册测试 |
| AC-M10 | 内联 Markdown、HTML 和 CSV 通过 SHA-256 巡检；混合批次失败时回滚。无实验表的论文通过网页预览与复核。 | `test_inline_assets_paging_and_resources`、`test_review_from_installed_mcp` |
| AC-M11 | 工具与 Resources 均可分页读取。跨页 UTF-8 和带引号换行的 CSV 保持完整；两项目的同号条目各自独立，切换 roots 后旧 URI 受限。 | `test_inline_assets_paging_and_resources` |
| AC-M12 | 在 106 条记录上组合筛选，52 个命中按稳定次序翻页。检查两端的缺装、一致和错配状态，显式选中的健康副本可继续使用。 | `test_query_filters_and_cursor`、`test_multi_host_health`、`test_http_contract` |

2026-12-02 回归通过 74 项 Python 测试（仓库 52、科研 19、手册 3）和 12 项 Node 测试（渲染与目录 7、项目看板 5）。项目看板生产构建成功。Edge 使用真实 Transformer、Ricci 流 PDF 验证预览及复核，离线夹具另连续通过四次。

科研套件在 `science-manager/tests`，安装卸载套件在仓库根目录的 `tests`。Codex 集成使用临时 `CODEX_HOME` 和真实 App Server；Antigravity 集成验证配置、按配置启动的 stdio 服务与会话快照适配器。Edge 测试可用下文的真实论文夹具重跑。

## 首版验收记录

| 条件 | 输入与观察结果 | 可重复验证 |
| --- | --- | --- |
| AC-01 精读闭环 | 在真实 Git 支撑的临时 AT 项目新建 Idea。精读原文、归档 PDF／MD／带图片和 CSS 的 HTML／CSV，建立比较关系。在 Edge 跳到原文第 8 页核对表 2。保存备注并锁定后，状态为 reviewed，复核只增加一次修订，历史记录来源为 human:web。 | `test_browser.py`、`browser.cjs` |
| AC-02 极简录入 | 单独提供标题、URL 或 PDF 均能建档；缺标题时标记推断，一句话 Idea 进入 spark。两个项目具有独立编号与关系。 | `test_minimal_concurrent_projects` |
| AC-03 无表论文 | 理论论文记录无表原因，通过精读且没有生成 CSV 或空表目录。 | `test_review_from_installed_mcp`、`test_locked_materials_and_pdf_replacement` |
| AC-04 替换 PDF | SHA-256 变化先请求确认；确认后保留可选快照、旧精读标记过期，论文阅读状态待复核。Idea 草稿使用相同槽位。 | `test_locked_materials_and_pdf_replacement` |
| AC-05 客观排序 | 比较发表时间、引用数、仓库星数、预印本类型及 Idea 优先级；区分缺失指标和零。 | `render.test.mjs` |
| AC-06 多次运行 | 同一论文记录失败与成功各一次。阅读状态独立，本地表与运行双向关联。 | `test_graph_runs_trash` |
| AC-07 多标签 | 同一条边保存两个标签、独立风险和相关度。编辑 Idea 后仅显式 mark-review 改变关系复核标记；切换参照获得对应评估。 | `test_graph_runs_trash`、`render.test.mjs` |
| AC-08 区块锁 | 混合更新仅写入允许字段。返回的跳过区块与 JSONL 历史一致。 | `test_locked_materials_and_pdf_replacement` |
| AC-09 租约 | 已安装／源码 CLI 与网页共用锁；冲突返回 ENTRY_LOCKED，过期可重试，旧 revision 被拒。 | `test_lease` |
| AC-10 回滚和回收站 | 注入写盘错误、在发布条目和历史之间终止独立进程。复读恢复、重试幂等；软删预检、恢复关系、保留外部原件，旧修订不能覆盖恢复后的条目。 | `test_interrupted_commit_and_retry`、`test_graph_runs_trash` |
| AC-11 静态预览与授权 | Edge 显示资源包的本地图片与 CSS；外部修改托管正本后刷新，脚本标记未执行。Windows 测试解析真实 .lnk，在本机签名批准后运行无害脚本，文件或参数变化后重新要求授权。 | `test_review_from_installed_mcp`、`test_local_launch_approval` |
| AC-12 版本门禁 | 未安装时允许网页独立使用；已安装版本错配返回 HTTP 409，界面只读，同步后免重启恢复。 | `test_http_contract`、`test_review_from_installed_mcp` |
| AC-13 集成回归 | 17 个现行技能；移除旧个人库与历史迁移分支。临时桌面生成五个快捷方式并通过重复启动、端口冲突和停止测试。 | 仓库根 `tests/`、手册测试及 Board 测试和构建 |

真实论文验收抽查了 Transformer 论文 PDF 第 8 页表 2 的四个 BLEU 数值。base 的英德、英法结果为 27.3、38.1，big 为 28.4、41.8。无实验表路径使用 Perelman 关于 Ricci 流熵的理论论文。PDF 与实验项目放在临时目录，测试套件默认使用离线夹具。[Transformer 原文](https://arxiv.org/abs/1706.03762) · [Ricci 流论文原文](https://arxiv.org/abs/math/0211159)

## 复验命令

从仓库根目录运行。浏览器验收需 Edge 及本地 Playwright 包。将 `AT_SCIENCE_PLAYWRIGHT` 设置为该包目录；如要复用上述两篇真实论文，将 `AT_SCIENCE_PAPERS` 指向含 `transformer.pdf`、`ricci.pdf` 的目录。Windows 冷启动测试设置 `AT_TEST_BOARD_START=1`；通讯浏览器与 Harness 验收的环境变量见 [README](../../README.md)。

```powershell
python -B -m unittest discover -s science-manager/tests -v
python -B -m unittest discover -s tests -v
python -B -m unittest discover -s dev-visual/tests -v
node --test science-manager/tests/render.test.mjs dev-visual/tests/catalog.test.mjs chat-visual/tests/test_ui_logic.mjs
npm.cmd --prefix board ci --cache "$env:LOCALAPPDATA/npm-cache"
npm.cmd --prefix board test
npm.cmd --prefix board run build
```

下一期另行规划联网指标刷新、网页富文本和单元格编辑、跨库向量检索、XLSX 多工作表公式渲染。
