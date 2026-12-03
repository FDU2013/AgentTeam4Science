import {
  esc,
  risks,
  riskNames,
  groups,
  labels,
  edgesFor,
  peer,
  relationInfo,
  library,
  button,
  badge,
  card,
  stat,
  field,
} from "./render.js";

const $ = (id) => document.getElementById(id);
const main = $("detail"),
  modal = $("modal"),
  form = $("form");
let pid = "",
  data = { entries: [], graph: { relations: [], revision: 0 }, trash: [], locks: {}, tasks: {} },
  eid = "",
  tab = "overview",
  version = {},
  lease = null,
  tag = "",
  busy = false,
  generation = 0;
let saveForm = null,
  activePreview = null;
const entry = () => data.entries.find((e) => e.id === eid);
const base = () => "/api/projects/" + encodeURIComponent(pid);
const selected = (key) => form.elements.namedItem(key)?.value.trim() || "";
const pretty = (v) => JSON.stringify(v, null, 2);
const md = window.markdownit({ html: false, linkify: false });
function notify(message) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}
async function request(url, method = "GET", body, headers = {}) {
  const res = await fetch(url, {
    method,
    headers: { "X-Science-Request": "1", "Content-Type": "application/json", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw Object.assign(new Error(error.error || "请求失败 " + res.status), { code: error.code });
  }
  return res.json();
}
const post = (route, q = {}) => request(base() + "/" + route, "POST", q);
const action = (route, q = {}) => post("entries/" + eid + "/" + route, q);
function option(v, label) {
  return `<option value="${esc(v)}">${esc(label)}</option>`;
}
function popup(title, fields, fn, label = "保存") {
  $("dialog-title").textContent = title;
  $("fields").innerHTML = fields;
  $("form-error").textContent = "";
  $("submit").textContent = label;
  $("submit").disabled = !version.writable;
  saveForm = fn;
  modal.showModal();
}
async function release() {
  const prev = lease;
  lease = null;
  if (prev) {
    await request(prev.url + "/unlock", "POST", { session_id: prev.session_id }).catch(() => {});
  }
}
async function close() {
  modal.close();
  await release();
}
$("cancel").onclick = $("back").onclick = () => close();
modal.addEventListener("cancel", (ev) => {
  ev.preventDefault();
  close();
});
form.onsubmit = async (ev) => {
  ev.preventDefault();
  if (busy) return;
  busy = true;
  $("submit").disabled = true;
  try {
    await saveForm();
    await close();
    await refresh(true);
  } catch (e) {
    $("form-error").textContent = e.message;
  } finally {
    busy = false;
    $("submit").disabled = false;
  }
};
async function projects() {
  const reg = await request("/api/projects");
  $("project").innerHTML = reg.projects.map((p) => option(p.id, p.name)).join("") || option("", "尚未选择");
  if (!reg.projects.some((p) => p.id === pid)) pid = reg.active || "";
  $("project").value = pid;
  if (reg.warnings.length) notify(reg.warnings.join("；"));
}
async function refresh(force = false) {
  const current = ++generation;
  const oldWritable = version.writable;
  version = await request("/api/version-status");
  if (oldWritable !== version.writable) force = true;
  const selectedStatus = version.writable
    ? version.installed
      ? "v" + version.version
      : "网页独立模式"
    : "只读 · 请运行 python install.py";
  const hostIssues = Object.entries(version.hosts || {}).flatMap(([host, copy]) => {
    if (copy.installed && (!copy.writable || !copy.mcp_entrypoint_present))
      return [host + " 需同步：python install.py --host " + host];
    return [];
  });
  $("version").textContent = [selectedStatus, ...hostIssues].join(" · ");
  $("version").title = Object.entries(version.hosts || {}).map(([host, copy]) =>
    host + " · " + (copy.installed || "未安装") + " · " + copy.path
  ).join("\n");
  $("version").className = version.writable && !hostIssues.length ? "" : "warn";
  $("create").disabled = !version.writable || !pid;
  $("pick").disabled = false;
  $("forget").disabled = !pid;
  if (modal.open) {
    $("submit").disabled = busy || !version.writable;
    return;
  }
  if (!pid) {
    main.innerHTML =
      '<section class="empty"><h2>打开科研项目</h2><p>选择含 AT.json 的项目目录，查看该项目的论文和 Idea。</p></section>';
    $("library").replaceChildren();
    return;
  }
  const url = base() + "/snapshot";
  const res = await fetch(url, { headers: !force && tag ? { "If-None-Match": tag } : {} });
  if (current !== generation || res.status === 304) return;
  if (!res.ok) throw Error("无法读取项目快照");
  const fresh = await res.json();
  if (current !== generation) return;
  tag = res.headers.get("ETag");
  data = fresh;
  if (!entry()) eid = data.entries[0]?.id || "";
  render();
}
function render() {
  if (tab !== "materials" || activePreview?.entry !== eid) activePreview = null;
  const previous = $("ref").value;
  $("ref").innerHTML =
    option("", "全部 Idea") +
    data.entries
      .filter((e) => e.kind === "idea")
      .map((e) => option(e.id, e.short_title || e.title))
      .join("");
  if ([...$("ref").options].some((o) => o.value === previous)) $("ref").value = previous;
  const ref = $("ref").value,
    edges = data.graph.relations;
  const { ideas, papers } = library(data.entries, edges, {
    query: $("search").value,
    ref,
    pub: $("pub").value,
    sort: $("sort").value,
  });
  function section(name, rows) {
    return (
      `<h3 class="group">${name} · ${rows.length}</h3>` +
      rows
        .map((e) => {
          const info = relationInfo(e.id, edges, ref),
            m = e.metrics || {},
            metric =
              $("sort").value === "stars"
                ? (m.github_stars?.count ?? "—") + " 星"
                : (m.citations?.count ?? "—") + " 引用";
          const meta =
            e.kind === "idea"
              ? [e.evaluation.priority, labels[e.stage], e.timeline.proposed_at]
              : [
                  e.bibliographic.publication_type === "preprint"
                    ? "预印本"
                    : e.bibliographic.venue || "论文",
                  metric,
                  info.best
                    ? (ref ? info.best.relevance_score + "%" : info.count + " 个 Idea") +
                      " · " +
                      riskNames[risks.indexOf(info.best.novelty_risk)] +
                      "风险"
                    : "未关联",
                ];
          return `<button class="item ${e.id === eid && tab !== "trash" ? "active" : ""}" data-id="${esc(e.id)}"><strong>${esc(e.short_title || e.title)}</strong><small>${esc(meta.join(" · "))}</small></button>`;
        })
        .join("")
    );
  }
  $("library").innerHTML = section("自研 Idea", ideas) + section("已有论文", papers);
  $("trash").textContent = "回收站 · " + data.trash.length;
  const btn = (l, a, c = "") => button(l, a, c, !version.writable);
  if (tab === "matrix") {
    const refIdea = data.entries.find((x) => x.id === ref);
    const heading = refIdea ? `论文对比矩阵 · 参照 ${refIdea.short_title || refIdea.title}` : "论文对比矩阵 · 全部 Idea";
    const rowsHtml = papers
      .map((p) => {
        const info = relationInfo(p.id, edges, ref);
        const dt = p.bibliographic.published_date || p.bibliographic.preprint_date || "—";
        const pubTag = p.bibliographic.publication_type === "preprint" ? "预印本" : p.bibliographic.venue || "论文";
        const relStr = info.best
          ? `${info.best.relevance_score ?? "—"}% / ${riskNames[risks.indexOf(info.best.novelty_risk)]}风险`
          : "未关联";
        return `<tr><td><button type="button" class="link" data-id="${esc(p.id)}">${esc(p.short_title || p.title)}</button></td><td>${esc(pubTag)} · ${esc(dt)}</td><td>${esc(p.metrics.citations?.count ?? "—")}</td><td>${esc(p.metrics.github_stars?.count ?? "—")}</td><td>${esc(relStr)}</td><td>${esc(labels[p.reading_status] || "—")} · ${p.runs.length} 次运行</td></tr>`;
      })
      .join("");
    main.innerHTML =
      `<h2>${esc(heading)}</h2>` +
      (papers.length
        ? card(
            `共 ${papers.length} 篇论文（按当前侧栏筛选与排序展示）`,
            `<div class="grid-scroll"><table><thead><tr><th>论文</th><th>发表 / 时间</th><th>引用数</th><th>星数</th><th>相关度 / 风险</th><th>进度 / 运行</th></tr></thead><tbody>${rowsHtml}</tbody></table></div>`,
          )
        : '<p class="byline">当前筛选条件下没有论文。</p>');
    return;
  }
  if (tab === "trash") {
    main.innerHTML =
      "<h2>回收站</h2>" +
      (data.trash
        .map((t) =>
          card(
            t.entry_title,
            `<p>${esc(t.entry_id)} · ${t.managed_assets_moved.length} 个文件 · ${t.detached_relations.length} 条关系</p><p>${esc(t.external_paths_untouched.join("、"))}</p><div class="actions">${btn("还原", "restore:" + t.trash_id)}${btn("永久清空", "purge:" + t.trash_id, "danger")}</div>`,
          ),
        )
        .join("") || '<p class="byline">回收站为空。</p>');
    return;
  }
  const e = entry();
  if (!e) {
    main.innerHTML = `<section class="empty"><h2>项目科研库为空</h2><p>从一篇论文或一句话 Idea 开始。导入的材料将归档到当前项目。</p>${btn("新建条目", "new", "primary")}</section>`;
    return;
  }
  const paper = e.kind === "paper",
    edits =
      btn("编辑资料", "edit") +
      (e.review_state === "needs_review" ? btn("复核并保存", "review", "primary") : "");
  const tabs = [
    ["overview", "概览"],
    ["materials", "资料与数据表"],
    ["relations", "关系对比"],
    ["runs", paper ? "复现记录" : "实验记录"],
  ];
  let body = "";
  if (tab === "overview") {
    const stats = paper
      ? [
          ["阅读进度", labels[e.reading_status]],
          ["引用数", e.metrics.citations?.count ?? "—"],
          ["GitHub 星数", e.metrics.github_stars?.count ?? "—"],
          ["运行次数", e.runs.length],
        ]
      : [
          ["阶段", labels[e.stage]],
          ["优先级", e.evaluation.priority],
          ["提出日期", e.timeline.proposed_at],
          ["实验次数", e.runs.length],
        ];
    const detail = paper
      ? { 书目信息: e.bibliographic, 指标出处: e.metrics, 精读提炼: e.takeaways }
      : { 研究构想: e.core, 评估: e.evaluation, 时间安排: e.timeline, 团队关联: e.team_links };
    body =
      `<div class="stats">${stats.map(([k, v]) => stat(k, v)).join("")}</div>` +
      card(paper ? "论文摘要" : "研究摘要", `<p>${esc(e.summary || e.core?.one_liner || "尚未填写")}</p>`) +
      Object.entries(detail)
        .map(([k, v]) => card(k, kv(v)))
        .join("") +
      card("备注", `<p>${esc(e.notes || "暂无备注")}</p>`);
    if (!paper && e.team_links.task_ids.length)
      body += card(
        "关联需求",
        e.team_links.task_ids
          .map(
            (id) =>
              `<p>${esc(id)} · ${esc(data.tasks[id]?.stage || "未找到")} ${esc(data.tasks[id]?.title || "")}</p>`,
          )
          .join(""),
      );
  } else if (tab === "materials") {
    body =
      btn("导入材料", "ingest") +
      Object.entries(e.docs)
        .map(([k, r]) =>
          card(
            { pdf: "PDF", markdown: "Markdown", summary_html: "精读 HTML" }[k],
            `<small>${esc(r.rel_path || r.entry_rel_path)} ${r.stale_by_pdf_update ? " · PDF 已替换，待复核" : ""}</small><div class="actions">${button("预览", "view:" + k)}${r.rel_path ? button("定位正本", "locate:" + r.rel_path) + button("外部打开", "open:" + r.rel_path) : button("定位正本", "bundle")}</div>`,
          ),
        )
        .join("");
    const hasPaperTable = e.data_tables.some((t) => t.source_kind === "paper_reported");
    const tableActions =
      paper && e.data_table_status === "none_applicable"
        ? `<div class="actions">${btn("恢复为待补数据表", "reset-table")}</div>`
        : paper && !hasPaperTable
          ? `<div class="actions">${btn("标记无实验表", "no-table")}</div>`
          : "";
    body += card(
      "数据表",
      (e.data_table_status === "none_applicable"
        ? `<p>无实验表 · ${esc(e.no_table_reason)}</p>`
        : e.data_tables
            .map(
              (t) =>
                `<div class="row"><strong>${esc(t.label)}</strong>${t.provenance ? kv(t.provenance) : button("查看运行 " + t.run_id, "jump-run:" + t.run_id)}${t.format === "xlsx" ? "" : button("查看表格", "table:" + t.id)} ${button("定位文件", "locate:" + t.rel_path)}</div>`,
            )
            .join("") || "<p>尚未录入</p>") + tableActions,
    );
    if (e.artifacts.length)
      body += card("附件", e.artifacts.map((a) => button(a.label, "locate:" + a.rel_path)).join(" "));
    body += '<div id="preview"></div>';
  } else if (tab === "relations") {
    body =
      (data.entries.length > 1
        ? `<div class="actions"><select id="compare-peer" aria-label="比较对象">${data.entries
            .filter((x) => x.id !== eid)
            .map((x) => option(x.id, x.short_title || x.title))
            .join("")}</select>${button("横向对比", "choose-peer")}${btn("添加或重新评估关系", "link")}</div>`
        : btn("添加或重新评估关系", "link")) +
      edgesFor(e.id, data.graph.relations)
        .map((r) => {
          const other = data.entries.find((x) => x.id === peer(e.id, r));
          return card(
            other?.title || peer(e.id, r),
            `<div class="badges">${r.relation_types.map(badge).join("")}${badge("相关度 " + r.relevance_score + "%")}${badge("新颖性风险 · " + riskNames[risks.indexOf(r.novelty_risk)])}${r.needs_review ? badge("待复核") : ""}</div>${kv({ 问题重合: r.overlaps.problem, 方法重合: r.overlaps.method, 贡献重合: r.overlaps.contribution, 核心差异: r.differentiation, 风险依据: r.novelty_risk_reason, 评估: r.assessed_by + " · " + r.assessed_at, 复核原因: r.needs_review_reason })}<div class="actions">${button("横向对比", "compare:" + other?.id)}${btn("标为待复核", "mark:" + r.id)}${btn("解除关系", "unlink:" + r.id)}</div>`,
          );
        })
        .join("");
  } else {
    const success = e.runs.filter((r) => r.status === "succeeded").length;
    body = `<p class="byline">${e.runs.length} 次运行 · ${success} 成功 · ${e.runs.length - success} 失败</p><div class="actions">${btn("登记运行", "add-run")}${btn("登记启动入口", "candidate")}${e.workspace.dir ? button("打开代码目录", "workspace") : ""}</div>`;
    if (e.runs.length) body += card("最新结论", `<p>${esc(e.runs.at(-1).conclusion)}</p>`);
    body += e.runs
      .slice()
      .reverse()
      .map((r) => `<div id="run-${esc(r.run_id)}">${card(r.run_id, kv(r))}</div>`)
      .join("");
    body += e.workspace.launch_candidates
      .map((r) => card(r.label, button(version.writable ? "检查与启动" : "检查启动目标", "launch:" + r.id)))
      .join("");
  }
  main.innerHTML = `<div class="badges">${badge(paper ? "已有论文" : "自研 Idea")}${badge(labels[e.review_state])}${paper && e.bibliographic.publication_type === "preprint" ? badge("Preprint") : ""}${e.locked_groups.map((k) => badge("锁定 · " + groups[k])).join("")}</div><h2 class="heading">${esc(e.title)}</h2><p class="byline">${esc(e.id)} · 修订 ${e.revision}</p><div class="actions">${edits}${data.locks[e.id] ? btn("强制释放编辑锁", "force") : ""}${btn("移入回收站", "delete", "danger")}</div><div class="tabs">${tabs.map(([k, l]) => button(l, "tab:" + k, k === tab ? "active" : "")).join("")}</div>${body}`;
  if (activePreview) handle(activePreview.action).catch((e) => notify(e.message));
}
const fieldNames = {
  authors: "作者",
  venue: "期刊／会议",
  publication_type: "发表类型",
  published_date: "发表日期",
  preprint_date: "预印本日期",
  url: "原文链接",
  code_url: "代码地址",
  citations: "引用数",
  github_stars: "仓库星数",
  count: "数量",
  collected_at: "采集日期",
  source: "来源",
  claims: "主要结论",
  strengths: "优势",
  limitations: "局限",
  text: "内容",
  one_liner: "一句话构想",
  problem_statement: "研究问题",
  hypothesis: "假设",
  proposed_method: "计划方法",
  expected_contributions: "预期贡献",
  priority: "优先级",
  novelty: "新颖性",
  feasibility: "可行性",
  impact: "影响力",
  proposed_at: "提出日期",
  target_venue: "目标刊会",
  target_deadline: "截止日期",
  task_ids: "需求编号",
  git_branch: "分支",
  iteration_version: "迭代版本",
  page: "页码",
  figure_or_table: "图表",
  section: "章节",
  dataset: "数据集",
  setting: "实验配置",
  conclusion: "结论",
  status: "结果",
  result_table_ids: "结果表",
  params: "参数",
  recorded_at: "记录时间",
  recorded_by: "记录人",
  git_commit: "代码提交",
  cwd: "工作目录",
  resolved_target: "实际启动目标",
  hashes: "文件 SHA-256",
  args: "参数",
};
function kv(obj) {
  return (
    Object.entries(obj || {})
      .filter(([, v]) => v !== null && v !== "" && (!Array.isArray(v) || v.length))
      .map(
        ([k, v]) =>
          `<div class="row"><small>${esc(fieldNames[k] || k)}</small>${typeof v === "object" ? (Array.isArray(v) ? v.map((x) => (typeof x === "object" ? kv(x) : `<p>${esc(x)}</p>`)).join("") : kv(v)) : `<p>${esc(v)}</p>`}</div>`,
      )
      .join("") || '<span class="muted">尚未填写</span>'
  );
}
function newEntry() {
  const key = crypto.randomUUID();
  popup(
    "新建科研条目",
    field("kind", "类型", "paper", "select", [
      ["paper", "已有论文"],
      ["idea", "自研 Idea"],
    ]) +
      field("title", "论文标题或一句话 Idea") +
      field("url", "论文链接") +
      field("pdf", "本地 PDF 路径") +
      button("选择 PDF", "pick:pdf"),
    async () => {
      const kind = selected("kind"),
        title = selected("title");
      const q =
        kind === "paper" ? { title, url: selected("url"), pdf: selected("pdf") } : { one_liner: title };
      eid = (await post("entries", { kind, ...q, idempotency_key: key })).entry.id;
      tab = "overview";
    },
    "创建",
  );
}
async function edit(review) {
  const e = entry(),
    revision = e.revision;
  const state = await action("lock", { expected_revision: revision });
  lease = { ...state, url: base() + "/entries/" + eid };
  const extras =
    e.kind === "paper"
      ? ["bibliographic", "metrics", "takeaways"]
      : ["core", "evaluation", "timeline", "team_links"];
  const editorial = e.kind === "paper" ? "reading_status" : "stage";
  const choices = (
    e.kind === "paper"
      ? ["unread", "skimmed", "deep_read", "needs_review"]
      : ["spark", "literature_check", "prototyping", "experimenting", "writing", "paused", "dropped"]
  ).map((v) => [v, labels[v]]);
  popup(
    review ? "复核并保存" : "编辑资料",
    field("title", "标题", e.title) +
      field("short_title", "短标题", e.short_title) +
      field("summary", "摘要", e.summary, "textarea") +
      field("notes", "备注", e.notes, "textarea") +
      field("tags", "标签（逗号分隔）", e.tags.join(", ")) +
      field("dir", "复现／实验代码目录", e.workspace.dir) +
      field(editorial, e.kind === "paper" ? "阅读进度" : "Idea 阶段", e[editorial], "select", choices) +
      `<details><summary>结构化元数据</summary>${extras.map((k) => field(k, k, pretty(e[k]), "textarea")).join("")}</details><fieldset><legend>人工锁定区块</legend>${Object.entries(
        groups,
      )
        .map(
          ([k, l]) =>
            `<label class="check"><input type="checkbox" name="locks" value="${k}" ${e.locked_groups.includes(k) ? "checked" : ""}>${l}</label>`,
        )
        .join("")}</fieldset>`,
    async () => {
      const patch = {
        title: selected("title"),
        short_title: selected("short_title"),
        summary: selected("summary"),
        notes: selected("notes"),
        tags: selected("tags")
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
        workspace: { dir: selected("dir") },
        [editorial]: selected(editorial),
        locked_groups: [...form.querySelectorAll("[name=locks]:checked")].map((el) => el.value),
      };
      for (const key of extras) patch[key] = JSON.parse(selected(key));
      if (review) patch.review_state = "reviewed";
      await request(lease.url, "PATCH", {
        patch,
        replace_fields: extras,
        session_id: lease.session_id,
        expected_revision: revision,
      });
    },
  );
}
function simple(title, fields, save, label) {
  popup(title, fields, save, label);
}
function ingestForm() {
  const slots = [
    ["pdf", "PDF 原文 / 草稿"],
    ["markdown", "精读 / 设计 Markdown"],
    ["summary_html", "精读 HTML（单文件或目录）"],
    ["data_table", "实验数据表"],
    ["artifact", "其他托管附件"],
  ];
  simple(
    "导入托管材料",
    field("slot", "材料槽位", "pdf", "select", slots) +
      field("path", "本地文件路径（HTML 可选单文件或目录）") +
      `<div class="actions">${button("选择文件", "pick:path")}<span id="pick-dir-wrap" hidden>${button("选择 HTML 目录", "pick:dir")}</span></div>` +
      '<div id="asset-meta-fields" hidden>' +
      field("label", "展示名称（可选）") +
      field("id", "表或附件 ID（可选）") +
      "</div>" +
      '<div id="table-only-fields" hidden>' +
      field("source_kind", "表格来源", "paper_reported", "select", [
        ["paper_reported", "论文报告"],
        ["local_run", "本地运行"],
      ]) +
      field("run_id", "本地运行 ID（仅本地运行表填写）") +
      field(
        "provenance",
        "论文表出处（仅论文报告表填写）",
        pretty({ page: "", figure_or_table: "", section: "", dataset: "", setting: "" }),
        "textarea",
      ) +
      "</div>",
    async () => {
      const slot = selected("slot");
      const file = { slot, path: selected("path") };
      if (slot === "data_table" || slot === "artifact") {
        if (selected("id")) file.id = selected("id");
        if (selected("label")) file.label = selected("label");
      }
      if (slot === "data_table") {
        file.source_kind = selected("source_kind");
        if (file.source_kind === "local_run") file.run_id = selected("run_id");
        else file.provenance = JSON.parse(selected("provenance"));
      }
      const q = { files: [file], expected_revision: entry().revision };
      try {
        await action("ingest", q);
      } catch (e) {
        if (e.code !== "REPLACE_PDF_REQUIRED" || !confirm("替换 PDF 并将旧精读标为待复核？")) throw e;
        file.keep_previous = true;
        await action("ingest", { ...q, replace_pdf: true });
      }
    },
    "归档",
  );
  const slotEl = form.elements.namedItem("slot");
  const syncSlot = () => {
    const s = slotEl.value;
    $("pick-dir-wrap").hidden = s !== "summary_html";
    $("asset-meta-fields").hidden = s !== "data_table" && s !== "artifact";
    $("table-only-fields").hidden = s !== "data_table";
  };
  slotEl.onchange = syncSlot;
  syncSlot();
}
let pdfRequest = 0;
async function pdfPage(number) {
  const seq = ++pdfRequest;
  const box = $("preview");
  const id = eid;
  activePreview = { entry: id, action: "pdf-page:" + number };
  const original = base() + "/" + entry().docs.pdf.rel_path;
  const link =
    '<a id="pdf-original" target="_blank" rel="noopener" href="' + esc(original) + '">打开 PDF 原文</a>';
  box.innerHTML = card("PDF 原文", link + '<p role="status">正在载入第 ' + number + " 页…</p>");
  try {
    const result = await request(base() + "/pdf-page/" + id + "/" + number);
    if (
      !box.isConnected ||
      eid !== id ||
      seq !== pdfRequest ||
      activePreview?.action !== "pdf-page:" + number
    )
      return;
    if (result.native_viewer) {
      box.innerHTML = card(
        "PDF 原文",
        link + '<iframe title="PDF 原文" src="' + esc(original) + '"></iframe>',
      );
    } else {
      box.innerHTML = card(
        "PDF 原文",
        '<div class="actions">' +
          button("上一页", "pdf-page:" + (number - 1), "", number === 1) +
          '<label>第 <input id="pdf-number" type="number" min="1" max="' +
          result.pages +
          '" value="' +
          number +
          '"> / ' +
          result.pages +
          " 页</label>" +
          button("转到", "pdf-jump") +
          button("下一页", "pdf-page:" + (number + 1), "", number === result.pages) +
          link +
          '</div><img class="pdf-page" alt="PDF 原文第 ' +
          number +
          ' 页" src="data:image/png;base64,' +
          result.png +
          '">',
      );
    }
    box.scrollIntoView({ block: "start" });
  } catch (error) {
    if (box.isConnected && seq === pdfRequest)
      box.innerHTML = card("PDF 原文", link + "<p>" + esc(error.message) + "</p>");
  }
}
async function preview(key) {
  if (key === "pdf") return pdfPage(1);
  ++pdfRequest;
  const e = entry(),
    d = e.docs[key],
    box = $("preview");
  const url = base() + "/" + (key === "summary_html" ? "summary-view/" + eid + "/index.html" : d.rel_path);
  if (key === "markdown") {
    const r = await fetch(url);
    if (!r.ok) throw Error("读取 Markdown 失败");
    box.innerHTML = card("Markdown", md.render(await r.text()));
  } else
    box.innerHTML = `<iframe title="${esc(key)}" ${key === "summary_html" ? 'sandbox=""' : ""} src="${esc(url)}"></iframe>`;
  box.scrollIntoView({ block: "nearest" });
}
function displayTable(rows, box) {
  if (!Array.isArray(rows)) {
    box.innerHTML = typeof rows === "string" ? card("数据表", md.render(rows)) : card("数据表", kv(rows));
    return;
  }
  if (!rows.length) {
    box.textContent = "空表";
    return;
  }
  if (!Array.isArray(rows[0])) {
    const keys = Object.keys(rows[0]);
    rows = [keys, ...rows.map((row) => keys.map((k) => row[k]))];
  }
  const [head, ...rest] = rows;
  let direction = 1;
  function draw() {
    box.innerHTML = card(
      "数据表",
      `<div class="grid-scroll"><table><thead><tr>${head.map((h, i) => `<th><button class="link" data-col="${i}">${esc(h)}</button></th>`).join("")}</tr></thead><tbody>${rest.map((row) => "<tr>" + row.map((v) => "<td>" + esc(v) + "</td>").join("") + "</tr>").join("")}</tbody></table></div>`,
    );
    for (const b of box.querySelectorAll("[data-col]"))
      b.onclick = () => {
        const i = Number(b.dataset.col);
        rest.sort(
          (a, c) => direction * String(a[i]).localeCompare(String(c[i]), undefined, { numeric: true }),
        );
        direction *= -1;
        draw();
      };
  }
  draw();
  box.scrollIntoView({ block: "nearest" });
}
function linkForm() {
  const choices = data.entries.filter((x) => x.id !== eid).map((x) => [x.id, x.title]);
  if (!choices.length) throw Error("请先建立第二个条目");
  simple(
    "比较条目并建立关系",
    field("target", "比较对象", "", "select", choices) +
      field("types", "关系标签（baseline/competing/inspired_by/extends/contrast，逗号分隔）", "baseline") +
      field("score", "相关程度（0–100）") +
      field(
        "risk",
        "新颖性风险",
        "none",
        "select",
        risks.map((r, i) => [r, riskNames[i]]),
      ) +
      ["problem", "method", "contribution", "differentiation", "reason"]
        .map((k, i) => field(k, ["问题重合", "方法重合", "贡献重合", "核心差异", "风险理由"][i]))
        .join(""),
    async () =>
      request(base() + "/relations", "PUT", {
        source_id: eid,
        target_id: selected("target"),
        relation_types: selected("types")
          .split(/[,，]/)
          .map((t) => t.trim())
          .filter(Boolean),
        relevance_score: Number(selected("score")),
        novelty_risk: selected("risk"),
        novelty_risk_reason: selected("reason"),
        overlaps: {
          problem: selected("problem"),
          method: selected("method"),
          contribution: selected("contribution"),
        },
        differentiation: selected("differentiation"),
        expected_graph_revision: data.graph.revision,
      }),
  );
}
async function handle(raw) {
  const i = raw.indexOf(":"),
    [a, v] = i < 0 ? [raw, ""] : [raw.slice(0, i), raw.slice(i + 1)];
  if (a === "pdf-page") return pdfPage(Number(v));
  if (a === "pdf-jump") {
    const input = $("pdf-number");
    if (input.reportValidity()) return pdfPage(Number(input.value));
    return;
  }
  if (a === "jump-run") {
    tab = "runs";
    render();
    $("run-" + v)?.scrollIntoView({ block: "center" });
    return;
  }
  if (a === "new") return newEntry();
  if (a === "edit" || a === "review") return edit(a === "review");
  if (a === "tab") {
    tab = v;
    render();
    return;
  }
  if (a === "view") {
    activePreview = { entry: eid, action: raw };
    return preview(v);
  }
  if (a === "table") {
    activePreview = { entry: eid, action: raw };
    const payload = await request(base() + "/table/" + eid + "/" + v);
    return displayTable(payload.rows, $("preview"));
  }
  if (a === "pick") {
    const isDir = v === "dir";
    const fieldName = isDir ? "path" : v;
    const p = await post("pick-file", { directory: isDir });
    if (p.path) form.elements.namedItem(fieldName).value = p.path;
    return;
  }
  if (a === "no-table") {
    const rev = entry().revision;
    return simple(
      "标记无实验表",
      field("reason", "无实验表原因（如纯理论推导或综述论文）", entry().no_table_reason || "", "textarea"),
      () =>
        request(base() + "/entries/" + eid, "PATCH", {
          patch: { data_table_status: "none_applicable", no_table_reason: selected("reason") },
          expected_revision: rev,
        }),
    );
  }
  if (a === "reset-table") {
    await request(base() + "/entries/" + eid, "PATCH", {
      patch: { data_table_status: "pending", no_table_reason: null },
      expected_revision: entry().revision,
    });
    await refresh(true);
    return;
  }
  if (a === "open" || a === "locate" || a === "workspace" || a === "bundle")
    return action(
      "open-folder",
      a === "workspace" ? {} : a === "bundle" ? { summary: true } : { rel_path: v, locate: a === "locate" },
    );
  if (a === "ingest") return ingestForm();
  if (a === "link") return linkForm();
  if (a === "choose-peer") return handle("compare:" + $("compare-peer").value);
  if (a === "compare") {
    $("comparison")?.remove();
    const other = data.entries.find((e) => e.id === v);
    if (!other) return notify("对比对象不存在或已移除");
    main.insertAdjacentHTML(
      "beforeend",
      card(
        "横向对比",
        `<div class="cols">${[entry(), other].map((e) => `<div><strong>${esc(e.title)}</strong><p>${esc(e.summary || e.core?.one_liner || "暂无摘要")}</p>${kv(e.takeaways || e.core)}</div>`).join("")}</div>`,
      ),
    );
    main.lastElementChild.id = "comparison";
    main.lastElementChild.scrollIntoView();
    return;
  }
  if (a === "mark")
    return simple("标为待复核", field("reason", "复核原因"), () =>
      post("relations/" + v + "/mark-review", {
        reason: selected("reason"),
        expected_graph_revision: data.graph.revision,
      }),
    );
  if (a === "unlink" && confirm("解除这条比较关系？"))
    await request(base() + "/relations/" + v, "DELETE", { expected_graph_revision: data.graph.revision });
  if (a === "add-run")
    return simple(
      "记录运行",
      field("run_id", "运行 ID（可选）") +
        field("status", "结果", "succeeded", "select", [
          ["succeeded", "成功"],
          ["failed", "失败"],
        ]) +
        ["git_commit", "params", "dataset", "conclusion"]
          .map((k, i) => field(k, ["Git 提交", "参数", "数据集", "结论"][i]))
          .join(""),
      () =>
        action("runs", { run: Object.fromEntries(new FormData(form)), expected_revision: entry().revision }),
    );
  if (a === "candidate")
    return simple(
      "登记启动候选",
      field(
        "candidate",
        "候选配置",
        pretty({
          id: "launch-1",
          label: "运行实验",
          kind: "bat",
          target_path: "run.bat",
          args: [],
          cwd: entry().workspace.dir || ".",
        }),
        "textarea",
      ),
      () =>
        action("register-launch", {
          candidate: JSON.parse(selected("candidate")),
          expected_revision: entry().revision,
        }),
    );
  if (a === "launch") {
    const info = await action("launch/inspect", { candidate_id: v });
    return simple(
      "核对本机启动目标",
      kv(info) +
        (version.writable
          ? '<label class="check"><input type="checkbox" name="console" checked>在独立控制台窗口中打开</label>'
          : '<p class="muted">当前为只读模式，同步版本后才可授权或启动。</p>'),
      async () => {
        if (!info.approved)
          await action("launch/approve", { candidate_id: v, fingerprint: info.fingerprint });
        const useConsole = Boolean(form.querySelector("[name=console]")?.checked);
        const res = await action("launch/run", { candidate_id: v, console: useConsole });
        if (res.exit_code !== undefined && res.exit_code !== null && res.exit_code !== 0) {
          throw Error(`启动进程退出码 ${res.exit_code}：${res.output_preview || res.log_path || ""}`);
        }
        notify(
          res.console
            ? `已在新控制台窗口启动（PID ${res.pid}）`
            : `已启动（PID ${res.pid}），日志：${res.log_path || "无"}`,
        );
      },
      info.approved ? "启动" : "授权并启动",
    );
  }
  if (a === "delete") {
    const rev = entry().revision,
      pre = await action("delete", { dry_run: true });
    return simple(
      "移入回收站",
      kv({
        托管文件: pre.managed_assets_moved,
        摘除关系: pre.detached_relations.map((r) => r.id),
        保留的代码目录: pre.external_paths_untouched,
      }),
      () => action("delete", { expected_revision: rev }),
      "确认移入",
    );
  }
  if (a === "force" && confirm("强制释放当前编辑租约？")) await action("force-unlock");
  if (a === "restore") await post("trash/" + v + "/restore");
  if (a === "purge")
    return simple(
      "永久清空托管副本",
      `<p>${esc(v)}</p>` + field("confirm", "输入上方回收记录 ID 确认"),
      () => post("trash/" + v + "/purge", { confirm: selected("confirm") }),
      "永久清空",
    );
  await refresh(true);
}
document.addEventListener("click", (ev) => {
  const el = ev.target.closest("[data-act],[data-id]");
  if (!el || el.disabled) return;
  if (el.dataset.id) {
    eid = el.dataset.id;
    tab = "overview";
    render();
    return;
  }
  handle(el.dataset.act).catch((e) => notify(e.message));
});
$("search").oninput = render;
for (const id of ["ref", "pub", "sort"]) $(id).onchange = render;
$("create").onclick = newEntry;
$("matrix").onclick = () => {
  tab = tab === "matrix" ? "overview" : "matrix";
  render();
};
$("trash").onclick = () => {
  tab = tab === "trash" ? "overview" : "trash";
  render();
};
$("project").onchange = async () => {
  try {
    await release();
    pid = $("project").value;
    if (pid) await post("select");
    tag = "";
    tab = "overview";
    await refresh(true);
  } catch (e) {
    notify(e.message);
  }
};
$("pick").onclick = async () => {
  try {
    const reg = await request("/api/projects/pick", "POST", {});
    pid = reg.active || pid;
    await projects();
    await refresh(true);
  } catch (e) {
    notify(e.message);
  }
};
$("forget").onclick = async () => {
  if (confirm("从科研管理列表移除这个项目？")) {
    try {
      await post("remove");
      pid = "";
      await projects();
      await refresh(true);
    } catch (e) {
      notify(e.message);
    }
  }
};
window.addEventListener("pagehide", () => {
  if (lease)
    fetch(lease.url + "/unlock", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Science-Request": "1" },
      body: JSON.stringify({ session_id: lease.session_id }),
      keepalive: true,
    }).catch(() => {});
});
setInterval(() => {
  if (lease)
    request(lease.url + "/heartbeat", "POST", { session_id: lease.session_id }).catch((e) => {
      if (modal.open) $("form-error").textContent = e.message;
      notify(e.message);
    });
}, 30000);
setInterval(() => {
  if (!document.hidden) refresh().catch((e) => notify(e.message));
}, 3000);
try {
  await projects();
  await refresh(true);
} catch (e) {
  notify(e.message);
}
