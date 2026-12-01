# AgentTeam 记忆与学习库重构 · 验收修复清单

本清单保留重构验收时发现的问题和修复建议。核对现行命令、参数和约束时，请查阅[记忆与学习库接口](../../skills/at-init-team/references/memory-library.md)。

> **验收范围**：对当前重构后的 `skills/`、`board/`、`dev-visual/`、`tests/` 及 `README.md` 进行静态代码与文档阅读验收。
> **前提共识**：项目处于早期阶段，直接迭代 `agent-team/v3` 新版本，**不保留任何 v2 旧项目兼容包袱**。
> **总体评价**：核心架构（6 槽位有界 `Memory.md`、`.memory-state.json` IR 编译、8 个确定性 CLI 子命令、WAL 崩溃恢复、强类型证据引用、候选绑定需求事件、自动生成 `00-项目学习导航.md`、14 技能全链路联动）方向正确、实现扎实；以下列出核查出的**新旧版本遗留项**与**需优先修复的缺陷清单**。

---

## 一、新旧版本兼容遗留全仓核查结果

### 1. 已清理干净的部分（确认无双版本包袱）
ChatGPT 已将绝大部分 v2 兼容逻辑彻底移除：
- `at.py` / `records.py`：旧 `memory` / `library`、`bind-version`、`import-release` 命令已移除。
- `tasks.py`：无版本需求兼容、旧 UUID 需求文件名兼容、`bind_version()` 已移除。
- `releases.py`：旧版 `complete_legacy()`、`import_baseline()`、`recorded_kind()`、`audience` 映射、`unversioned` 统计已移除。
- `team.py` / `reports.py`：旧项目补建 `report/` 的 `prepare_report_dir()` 迁移逻辑已移除。
- `board/`：看板已移除“未绑定版本”筛选、旧平铺 HTML 报告兼容与旧 UUID 文件名兜底。
- `core.py`（`UnsupportedProjectFormat`）与 `board/server/project.mjs` 仅保留了**快速失败的格式校验**（非 `agent-team/v3` 直接报错），不存在双版本解析维护负担。

### 2. 仍残留的 4 处旧版本/旧设计遗留（需一并清理）

| 编号 | 文件位置 | 遗留现象 | 修复动作 |
|---|---|---|---|
| **L1** | `skills/at-init-team/scripts/guidance.py` L58-L59 | 所有需求已归档但当前迭代尚无需求时，仍返回 v2 时代用于引导 `bind-version` 的文案：`"已有归档需求，当前迭代尚无可确认的版本需求。"` 并错误推荐 `$at-manage-workspace`（`"查看归档需求的版本归属。"`）。v3 中每条需求必有版本且已删除 `bind-version`，当 `v1.0` 归档并切到 `v1.1` 后该分支会给出误导性建议。 | 改为按成员数推荐下一迭代规划：2 人及以上推荐 `$at-team-discuss`（商定 `target` 目标与分工），1 人推荐 `$at-add-worklist`（为 `target` 登记需求）。 |
| **L2** | `README.md` L70-L71 | 技能总表中 `$at-manage-memory` 与 `$at-manage-library` 仍保留重构前的旧描述（如“经验值得在后续任务中检索”），与新版“6 槽位工作态”和“验收/收口沉淀初学者系统设计或可复用学习笔记”不一致。 | 同步更新两行描述与适用时机，与新版 `SKILL.md` 及 `dev-visual/skill-relation.json` 保持一致。 |
| **L3** | `skills/at-help/SKILL.md` L16 | 仍为旧文案：“维护角色的近期工作记忆用 `$at-manage-memory`，沉淀可复用知识用 `$at-manage-library`”。 | 调整为准确反映“6 槽位工作交接记忆”与“验收/阶段收口沉淀系统设计或可复用学习笔记”。 |
| **L4** | `skills/at-publish/references/release.md` L64 | `set-iteration` 示例仍只写了 `{"version":"1.10"}`，未同步新支持的单行 `goal` 字段。 | 补充可选 `goal` 说明，与 `commands.md` 和 `at-init-team/SKILL.md` 对齐。 |

*(注：`README.md` L41 的“旧版安装中没有卸载技能时……”属于宿主安装器迁移提示，如不需要兼容早期安装目录也可一并精简。)*

---

## 二、P0 必修复项（核心需求偏差与防错硬漏洞）

### P0-1：补齐 `AT_manage_library` 的“面向人类初学者”定位、禁止入库黑名单与短文硬拦截

- **涉及文件**：
  - `skills/at-manage-library/SKILL.md`
  - `skills/at-init-team/scripts/library.py`（L146-L158）
  - `skills/at-init-team/scripts/knowledge.py`（L72）
- **现状问题**：
  1. `skills/at-manage-library/SKILL.md` 全文未提及**面向人类初学者**的受众定位与“简洁精炼、先给直觉再讲设计取舍”的写作要求，也缺少明确的**禁止入库黑名单**（仅一句“单次微调可放弃”），实战中极易退化为晦涩的内部流水账。
  2. `library.py:158` 对正文短于 `500 B` 的单薄笔记**仅返回 `"short_note": true` 警告，但照常写入磁盘并编入项目学习导航**，无法从程序层面拦截敷衍的碎片笔记。
- **修复要求**：
  1. 在 `skills/at-manage-library/SKILL.md` 中明确写出：
     - **受众与目标**：为**人类初学者**编写简洁精炼的学习文档，帮读者快速看懂项目重要系统设计与可复用工程方案。
     - **准入三问**：① 是否属于已落地的**完整系统设计**或**可复用方案**；② 未参与开发的初学者能否从中学会设计思路或避坑方法；③ 是否已有同主题笔记应原地更新。
     - **明确黑名单（一律拒绝入库）**：日常任务流水进度、单次小 Bug/样式微调、未定型会议脑暴草稿、临时阻塞与待办。
  2. 在 `library.py` 中对正文设**硬性最低实质长度下限**（如 `>= 300 B` 或 `>= 400 B`，不含标题骨架）或要求每个必填章节不能是敷衍的几个字；超短直接报错拒写，不再静默落盘。

---

### P0-2：`library-index` 支持跨角色查重，且 `library-upsert` 写入期即拦截非法双链与标题注入

- **涉及文件**：
  - `skills/at-init-team/scripts/knowledge.py`（L64-L67、L116-L132）
  - `skills/at-init-team/scripts/library.py`（L123-L158）
  - `skills/at-init-team/references/memory-library.md`
- **现状问题**：
  1. **无法跨角色查重与检索**：`knowledge.py:118` 硬编码只扫单角色 `library.scan(data, [role])`，不支持 `scope: "project"`；新建笔记前也只查当前角色的另一分类，无法发现其他角色已写过同名/同主题笔记，导致重复文档写入后才被 `library-lint` 事后发现。
  2. **双链校验滞后**：`library.prepare()` 写入时不校验 `prerequisites` 和 `replacement` 是否为合法 `[[...]]` 双链（及目标是否存在），非法值直接落盘，直到跑 `library-lint` 才报错。
  3. **缺少标题层级防注入**：`library.prepare()` 将 AI 传入的 `sections` 直接拼在 `## ` 之下，未拦截段落中的 `# ` / `## ` 标题，AI 一旦在正文写一级/二级标题就会破坏统一模板结构。
- **修复要求**：
  1. `library-index` 增加可选 `"scope": "role" | "project"`（默认 `"role"`，传 `"project"` 时返回全项目笔记元数据），方便新建前查重与开工时跨角色查阅设计。
  2. `library-upsert` 新建笔记时，扫描全项目标题：若其他角色已有同名笔记，在返回结果中显式附带 `duplicate_title_warnings`（或要求确认），引导优先协同或区分标题。
  3. `library.prepare()` 写入前即强校验：
     - `prerequisites` 每项与 `replacement` 必须严格匹配 `[[...]]` 双链格式（且建议验证链接目标已存在，或至少阻断非双链纯文本）。
     - 拦截各 `sections` 字段中出现以 `# ` 或 `## ` 开头的行（允许 `### ` 及以下小标题），防止破坏文档结构。

---

### P0-3：修复 `learning.py:check_ref` 的 `version:` 校验 Bug（未规范化 + 不认已发布旧版本）

- **涉及文件**：
  - `skills/at-init-team/scripts/learning.py`（L46-L48）
- **现状问题**：
  ```python
  elif kind == "version" and milestone:
      require(version(value) == data["current_version"] or value in data.get("version_goals", {}),
              f"未登记的里程碑版本 {value}")
  ```
  存在两个明确 Bug：
  1. 后半句直接用未规范化的 `value` 查询 `version_goals`，若传入 `version:1.0`（省略 `v`），当 `current_version` 已推进到 `v1.1` 时会误报错。
  2. 若 `v1.0` 初始化时未传 `goal`（`version_goals` 中无 `v1.0`），一旦项目推进到 `v1.1`，再引用 `version:v1.0`（例如封版回顾、登记里程碑候选或引用旧版决议）会直接报错“未登记的里程碑版本”。
- **修复要求**：
  - 先规范化 `target = version(value)`，校验 `target == data["current_version"]` **或** `target in data.get("version_goals", {})` **或** `target in formal_versions(history(root))`。

---

### P0-4：修复 `memory.py` 中 `md()` 反斜杠转义污染文件路径/引用编号的问题

- **涉及文件**：
  - `skills/at-init-team/scripts/memory.py`（L44-L53、L95-L103、L116）
- **现状问题**：
  - `md(value)` 将所有 `_`、`[`、`]` 替换为 `\_`、`\[`、`\]`。
  - 导致槽位 4/5 中的来源路径（如 `meeting:public/meetings/tank_war.md`、`code:src/input_router.py`）和槽位 6 中的笔记路径被渲染为 `meeting:public/meetings/tank\_war.md`。不仅破坏可读性，Agent 若直接从 `Memory.md` 复制路径读取文件还会因多余反斜杠导致找不到文件。
  - 同时，槽位 1 `角色概况` 当 `goal` 为空时 `- v1.0 ` 末尾多出尾空格，槽位 2 当 `latest` 为空时同样有尾空格；槽位 1 缺少更新时间与已发布版本一句话历程。
- **修复要求**：
  1. 对 `ref`、代码路径、笔记路径等机读标识，**使用行内代码反引号 `` `...` `` 包裹**（仅过滤/拒绝反引号本身），不要用 `md()` 加反斜杠转义。
  2. 清理 `goal` / `latest` 为空时的尾随空格；槽位 1 补充最近更新时间（或保持在渲染确定性前提下由状态记录 `updated_at` 仅在实质变更时更新，确保幂等不变动 commit）。
  3. 槽位 2 活跃需求动态截断适当放宽（例如从 75 B 放宽至 110–120 B，避免中文退回说明被截成半句）。

---

## 三、P1 重要修复项（边界异常处理与多角色协作闭环）

### P1-1：`library.py:scan()` 对缺失的角色目录应降级报告为 issue，而非中断全项目体检与导航

- **涉及文件**：`skills/at-init-team/scripts/library.py`（L93-L110）
- **现状问题**：L97 `require(base.is_dir(), f"角色笔记库不可用 {base}")` 位于 `try/except` 之外。如果用户在 Obsidian 中误删了某个尚无笔记的空角色文件夹，全项目的 `library-lint` 与其他角色写入后的 `rebuild(navigation)` 会直接整体失败。
- **修复要求**：将该目录存在性检查收进 `issues.append({"path": role["dir"], "error": ...})` 并 `continue`，同时允许某角色目录缺失或子目录缺失时正常完成其他角色的扫描与体检报告。

---

### P1-2：统一 `task:` 跨角色引用能力（解决 `memory-patch` 与 `library-upsert` 行为不一致）

- **涉及文件**：
  - `skills/at-init-team/scripts/library.py`（L211-L226）
  - `skills/at-init-team/scripts/knowledge.py`（L112-L115）
  - `skills/at-init-team/scripts/learning.py`（L33-L34）
- **现状问题**：`memory-patch` 专门实现了 `referenced_tasks()` 允许跨角色引用 `task:<其他角色需求ID>`，但 `library-upsert` 与 `library-lint` 仅传入单角色的 `role_tasks`。当架构师或主策划撰写跨模块「系统设计」并需要引用协同角色的需求作为证据时，会被直接拒绝（`"本角色没有需求"`）。
- **修复要求**：复用与 `memory.py` 一致的跨角色按需任务查找逻辑（校验 `trigger == "review"` 的“已归档”规则时仍可要求引用已归档任务），使跨模块系统设计能够引用全项目任意已核实需求。

---

### P1-3：理清 `at-review-work` 与 `at-team-discuss` 中的多角色执行边界

- **涉及文件**：
  - `skills/at-review-work/SKILL.md`（L8）
  - `skills/at-team-discuss/SKILL.md`（L8、L14-L17）
- **现状问题**：
  1. `at-review-work` 目前指令验收人（通常是项目负责人）在归档后直接以需求所属角色调用 `$at-manage-library` 撰写学习笔记。但验收人往往不如执行角色本人理解内部设计与方案取舍，容易写出流于表面的文档。
  2. `at-team-discuss` 要求“会议落盘后，请受决议影响的角色各自调用 `$at-manage-memory`”，但未明确是在会尾继续向仍存活的参会子 Agent 下发该步骤，还是由主持人按 `role` 统一补写，实战中极易遗漏。
- **修复要求**：
  1. `at-review-work` 明确分工：验收人负责在归档后列出该需求的待评估候选；若当前在项目根具备完整源码/设计依据且为简洁方案可直接调用 `$at-manage-library` 代整理，涉及复杂子系统设计时优先提示切到**需求所属角色会话**执笔撰写（或明确要求先读齐核心实现代码与验收记录再写）。
  2. `at-team-discuss` 在步骤 6 明确会后动作：会议落盘后，主持人向受决议影响的参会子 Agent 发送纪要路径与决议清单，由子 Agent 完成本角色的 `memory-patch`（或由主持人汇总确认后逐角色执行 `memory-patch`），避免“口头提醒但无人执行”。

---

### P1-4：`at-manage-memory/SKILL.md` 补齐核心红线，不完全依赖二级文档

- **涉及文件**：`skills/at-manage-memory/SKILL.md`
- **现状问题**：主 `SKILL.md` 仅 12 行，将“禁止写入过程流水/测试明细”、“无实质变化直接跳过（NOOP）”、“槽位配额（总计 6.5 KB / 决定 12 条 / 风险 6 条）满额先合并或退役旧项”、“风险需写明依赖方与解除条件”等关键规范全部藏在二级文档 `memory-library.md` 中。LLM 实际调用技能时未必每次展开阅读二级文档。
- **修复要求**：将上述 4 条核心红线以 3–4 句精炼要点直接写进 `skills/at-manage-memory/SKILL.md` 主正文，保持主文档简短（≤ 20 行）同时立住防错底线。

---

### P1-5：`memory-history` 补齐 `query` 输出体积上限保护

- **涉及文件**：`skills/at-init-team/scripts/memory.py`（L317-L327）
- **现状问题**：`memory-history` 带 `query` 时使用 `--patch --unified=0`，未限制返回字节数；若高频词命中多条大改动 commit，可能一次性返回极大 diff 反向污染 Agent 上下文。
- **修复要求**：对返回的 `history` 字符串增加明确截断上限（如 ≤ 8 KB）并返回 `truncated: true` 标记，引导调用方缩小 `limit` 或改用精确关键词/版本标签查询。

---

## 四、P2 文档与测试同步清单

1. **修复上述 L1–L4 旧版本遗留**：
   - 修正 `guidance.py` L58-L59 推荐逻辑。
   - 更新 `README.md` L70-L71 技能表、`skills/at-help/SKILL.md` L16、`skills/at-publish/references/release.md` L64。
   - 若修改了 `SKILL.md` 的触发关系或 description，重跑 `$update-skills-relation` 刷新 `dev-visual/skill-relation.json`。
2. **补充针对本次修复的回归测试（`tests/test_memory_library.py` & `tests/test_new_skills.py`）**：
   - `library-upsert` 拒写过短碎片笔记、拒写非法 `prerequisites`/`replacement` 非双链、拒写正文 `# ` / `## ` 标题注入。
   - `library-index` 传 `scope: "project"` 跨角色检索，以及新建同名笔记时的跨角色重名提示。
   - `learning.check_ref` 校验 `version:1.0`（未带 `v`）及无 `goal` 的已发布旧版本 `version:v1.0` 通过。
   - `memory.py` 渲染含下划线的路径/引用（如 `meeting:public/meetings/tank_war.md`）不出现 `\_` 反斜杠转义。
   - 某角色 Obsidian 目录缺失时 `library-lint` 正常返回 `issues` 而不崩溃。
   - `guidance.py` 在 `v1.0` 全归档且 `set-iteration` 到 `v1.1`（尚无 `v1.1` 任务）时，推荐 `$at-team-discuss` / `$at-add-worklist` 而非 `$at-manage-workspace`。
