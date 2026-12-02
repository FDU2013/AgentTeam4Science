# 科研库 CLI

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
