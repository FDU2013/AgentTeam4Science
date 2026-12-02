export const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
export const risks = ["none", "low", "medium", "high", "critical"];
export const riskNames = ["无", "低", "中", "高", "极高"];
export const groups = {
  bibliographic: "基本信息",
  summary_takeaways: "摘要与提炼",
  metrics: "指标",
  doc_markdown: "精读 Markdown",
  doc_summary_html: "精读 HTML",
  data_tables: "数据表",
  notes: "备注",
};
export const labels = {
  spark: "初步构想",
  literature_check: "文献调研",
  prototyping: "原型验证",
  experimenting: "实验中",
  writing: "撰写中",
  paused: "暂停",
  dropped: "终止",
  unread: "待读",
  skimmed: "略读",
  deep_read: "精读",
  needs_review: "待复核",
  reviewed: "已复核",
  draft: "草稿",
};
export function edgesFor(id, edges) {
  return edges.filter((r) => r.source_id === id || r.target_id === id);
}
export function peer(id, r) {
  return r.source_id === id ? r.target_id : r.source_id;
}
export function relationInfo(id, edges, ref) {
  const related = edgesFor(id, edges).filter((r) =>
    ref ? peer(id, r) === ref : peer(id, r).startsWith("I-"),
  );
  return {
    count: related.length,
    best: related.sort(
      (a, b) =>
        risks.indexOf(b.novelty_risk) - risks.indexOf(a.novelty_risk) ||
        (b.relevance_score ?? -1) - (a.relevance_score ?? -1),
    )[0],
  };
}
export function library(entries, edges, { query = "", ref = "", sort = "time", pub = "" } = {}) {
  const q = query.trim().toLowerCase();
  const found = entries.filter((e) => {
    if (!q) return true;
    const text = [
      e.title,
      e.short_title,
      e.id,
      e.summary,
      e.notes,
      e.bibliographic?.venue,
      ...(e.bibliographic?.authors || []),
      e.core?.one_liner,
      e.core?.problem_statement,
      ...(e.tags || []),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return text.includes(q);
  });
  const ideas = found
    .filter((e) => e.kind === "idea")
    .sort(
      (a, b) =>
        a.evaluation.priority.localeCompare(b.evaluation.priority) ||
        String(b.timeline.proposed_at).localeCompare(a.timeline.proposed_at),
    );
  const papers = found.filter(
    (e) => e.kind === "paper" && (!pub || e.bibliographic.publication_type === pub),
  );
  const date = (e) => String(e.bibliographic.published_date || e.bibliographic.preprint_date || "");
  const metric = (e) => {
    if (sort === "risk") return risks.indexOf(relationInfo(e.id, edges, ref).best?.novelty_risk);
    if (sort === "relevance") return relationInfo(e.id, edges, ref).best?.relevance_score ?? -1;
    return e.metrics[sort === "stars" ? "github_stars" : "citations"]?.count ?? -1;
  };
  papers.sort(
    (a, b) =>
      (sort === "time" ? 0 : metric(b) - metric(a)) ||
      date(b).localeCompare(date(a)) ||
      a.id.localeCompare(b.id),
  );
  return { ideas, papers };
}
export function button(text, act, cls = "", disabled = false) {
  return (
    '<button type="button" data-act="' +
    esc(act) +
    '" class="' +
    esc(cls) +
    '" ' +
    (disabled ? "disabled" : "") +
    ">" +
    esc(text) +
    "</button>"
  );
}
export function badge(v) {
  return '<span class="badge">' + esc(v) + "</span>";
}
export function card(title, body) {
  return '<section class="card"><h3>' + esc(title) + "</h3>" + body + "</section>";
}
export function stat(label, value) {
  return '<div class="stat"><small>' + esc(label) + "</small><strong>" + esc(value) + "</strong></div>";
}
export function field(key, label, value = "", type = "input", options = []) {
  const name = ' name="' + esc(key) + '"';
  const el =
    type === "select"
      ? "<select" +
        name +
        ">" +
        options
          .map(
            ([v, l]) =>
              '<option value="' +
              esc(v) +
              '" ' +
              (v === value ? "selected" : "") +
              ">" +
              esc(l) +
              "</option>",
          )
          .join("") +
        "</select>"
      : type === "textarea"
        ? "<textarea" + name + ">" + esc(value) + "</textarea>"
        : "<input" + name + ' value="' + esc(value) + '">';
  return "<label>" + esc(label) + el + "</label>";
}
