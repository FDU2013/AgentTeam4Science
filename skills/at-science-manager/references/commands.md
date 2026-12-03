# 科研操作参考

`agent-team-science` 使用当前项目或角色目录的绝对路径 `working_dir`。宿主的 `tools/list` 提供完整参数 Schema。

| 工具 | 用法 |
| --- | --- |
| `science_query` | 用 `kind`、`query` 查询。可按 `reading_status`、`review_state`、`stage`、`priority`、`tag` 组合筛选，用 `sort`（id/title/updated_at）、`order` 指定次序。默认返回 50 条摘要，单次最多 200 条。将 `next_cursor` 原样传给同一查询。 |
| `science_get` | 传 `id`，可带 `include_relations`、`include_history`。正本绝对路径见 `resolved_assets`。 |
| `science_read_asset` | 传 `entry_id`，笔记和摘要按 `slot` 查找，表和文本附件可按 `asset_id` 查找。同号时加 `slot` 区分。文本按 UTF-8 字节、CSV/TSV 按逻辑记录分页。用 `next_offset` 继续。 |
| `science_inspect` | 用 `run_lint`、`include_trash` 选择巡检和回收站清单。 |
| `science_create_entry` | 传 `kind`。论文提供标题、URL 或 PDF，Idea 提供 `one_liner`。重试沿用幂等键。 |
| `science_update_entry` | 传 `id`、`expected_revision` 与 `patch`。需要整块替换时用 `replace_fields`。 |
| `science_ingest_assets` | 批量归档材料与出处。Markdown、单文件 HTML、文本表可用 `content` 取代 `path`；内联表另传 `format`（csv/tsv/json/md）。材料齐备时传 `complete_reading`。 |
| `science_record_run` | 记录成功或失败的实验，再按 `run_id` 导入 `local_run` 表。 |
| `science_register_launch` | 登记启动候选，网页用户检查和授权。 |
| `science_link_entries` | 登记或重评多标签关系，分别给出相关度、新颖性风险及理由。 |
| `science_update_relation` | 按 `relation_id` 执行 `mark_review` 或 `unlink`，传当前 `expected_graph_revision`。 |
| `science_recycle_entry` | 用 `preview_delete` 展示影响，确认后 `soft_delete`。用 `trash_id` 执行 `restore`。 |

业务错误位于工具响应的 `isError` 和 JSON 正文中。遇 `ENTRY_LOCKED` 按 `remaining` 等待并重读，遇 `REVISION_CONFLICT` 重读当前 revision 后合并；遇 `REPLACE_PDF_REQUIRED` 向用户核实，遇 `VERSION_MISMATCH` 同步已安装副本。`FORBIDDEN` 表示操作需要人工通过网页完成。

支持 Resources 的宿主可用 `resources/list` 获取当前会话项目的 `science://<项目键>/<条目ID>/…` URI，用 `resources/read` 读取材料，沿响应 `_meta.nextUri` 翻页。工作区未声明项目时，先传 `working_dir` 调用一次 `science_query`。CSV/TSV 使用 JSON 列名和记录。工具默认每页 16 KiB 或 100 条记录，最大 64 KiB 或 200 条。单条记录超过预算时可切换 `mode=text` 从字节 0 读取完整正文。查询结果变动导致游标失效时从首页重新查询。

## 无 MCP 宿主的 CLI 兜底

运行 `python -B -X utf8 "<技能目录>/scripts/sm.py" 命令 --root "<AT 项目>" --input 请求.json`。也可用 `--input -` 从标准输入读取。成功返回 `{"ok":true,"result":...}`，退出码 0；失败返回 `ok:false,code,error`，退出码 1。

| 命令 | 请求 |
| --- | --- |
| init / list / search / show / lint / trash | 空对象初始化、巡检或列回收站；list 可传 kind，search 传 query，show 传 id，可加 --relations 或 --history 查看比较评估或审计记录。lint 检查 Schema、托管正本/HTML 包校验和、外部代码目录、孤儿文件、悬空关系边、关联需求及版本一致性。|
| add-paper / add-idea | 标题 title、url、pdf 任一项；Idea 传 one_liner。建议传稳定的 idempotency_key。可同时传 patch、files 与 complete_reading。|
| update | id、可选 expected_revision（网页必填，建议 CLI 同步传入）和 patch；可选 replace_fields 数组（整块替换 metrics/bibliographic/evaluation 等字典），也可在 metrics 或 evaluation 可选评分中传 null 删除单个子键。全部改动均被区块锁跳过时返回 no_op:true 且不递增 revision。|
| ingest | id、可选 expected_revision、files 数组，可同时传 patch 与 complete_reading（true 时要求 paper 已具备 pdf/markdown/summary_html 且 data_table_status 非 pending，自动置为 deep_read + needs_review）。每项含 slot 与源 path，data_table/artifact 支持 label 与 id。summary_html 支持传专用目录（含 index.html 与同目录图片/CSS）或单个独立 .html 文件。已有不同 PDF 需 --replace-pdf，文件项可传 keep_previous。|
| add-run | id、可选 expected_revision 与 run。运行含 run_id、status（succeeded/failed）、git_commit、params、dataset、conclusion、result_table_ids，可带 code_dir。先登记运行，再 ingest 带对应 run_id 的 local_run 表；引擎自动回填结果表 ID。|
| register-launch | id、可选 expected_revision 与 candidate。候选含 id、label、kind（bat/cmd/ps1/lnk/command）、target_path（command 改用 executable）、args 数组、cwd。Agent 仅可登记候选，禁止直接授权或启动。|
| link | source_id、target_id、relation_types 数组（限 baseline/competing/inspired_by/extends/contrast）、整数 relevance_score（0–100）、novelty_risk（none/low/medium/high/critical）、novelty_risk_reason、overlaps（problem/method/contribution）、differentiation。已有条目对可重新评估。|
| unlink / mark-review | 关系 id；mark-review 还需 reason。可用 expected_graph_revision 防止覆盖他人评估。|
| delete / restore | delete 传 id 与可选 expected_revision，先用 --dry-run 核对；默认软删除至回收站且保留外部原文件。restore 传 trash_id。永久清空 purge 仅限网页人工执行，CLI 物理禁止。|

示例（可传 `skill` 字段标明调用来源，如 `"skill":"at-read-paper"`）：

```json
{"id":"P-2026-0001","expected_revision":1,"skill":"at-read-paper","files":[{"slot":"markdown","path":"D:/reading/reading.md"},{"slot":"summary_html","path":"D:/reading/summary"}],"patch":{"data_table_status":"none_applicable","no_table_reason":"全文仅含理论推导。"},"complete_reading":true}
```

论文 metadata 可通过 patch 写 bibliographic、metrics、takeaways、reading_status。引用数和星数各含 count、source、collected_at。Idea 可写 stage、core、evaluation、timeline 和 team_links。共用字段包括 title、short_title、summary、tags、workspace.dir、notes。托管文件通过 ingest 写入。

错误码：ENTRY_LOCKED 带 remaining；REVISION_CONFLICT 需重读；REPLACE_PDF_REQUIRED 需核实替换；VERSION_MISMATCH 需同步安装；FORBIDDEN 表示操作仅供人类网页执行；INVALID 指出输入问题。
