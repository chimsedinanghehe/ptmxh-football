const elements = {
  form: document.querySelector("#inspectForm"),
  url: document.querySelector("#articleUrl"),
  forceRefresh: document.querySelector("#forceRefresh"),
  button: document.querySelector("#inspectButton"),
  notice: document.querySelector("#notice"),
  empty: document.querySelector("#emptyState"),
  loading: document.querySelector("#loadingState"),
  result: document.querySelector("#resultArea"),
  articleTitle: document.querySelector("#articleTitle"),
  articleLink: document.querySelector("#articleLink"),
  articleIdentity: document.querySelector("#articleIdentity"),
  metrics: document.querySelector("#inspectMetrics"),
  classification: document.querySelector("#classificationBody"),
  graph: document.querySelector("#graphBody"),
  discoveryCount: document.querySelector("#discoveryCount"),
  discoveries: document.querySelector("#discoveryList"),
  facts: document.querySelector("#factGroups"),
  sectionCount: document.querySelector("#sectionCount"),
  sections: document.querySelector("#sectionList"),
};

function node(tag, className = "", text = "") {
  const value = document.createElement(tag);
  if (className) value.className = className;
  if (text !== "") value.textContent = text;
  return value;
}

function showNotice(message, isError = false) {
  elements.notice.textContent = message;
  elements.notice.classList.toggle("is-error", isError);
  elements.notice.hidden = !message;
}

function setTrace(state) {
  const rows = [...document.querySelectorAll("[data-trace]")];
  for (const row of rows) row.classList.remove("is-running", "is-done");
  if (state === "loading") rows[0]?.classList.add("is-running");
  if (state === "done") for (const row of rows) row.classList.add("is-done");
}

function setLoading(loading) {
  elements.button.disabled = loading;
  elements.url.disabled = loading;
  elements.forceRefresh.disabled = loading;
  elements.button.textContent = loading ? "Đang phân tích" : "Phân tích bài này";
  elements.loading.hidden = !loading;
  if (loading) {
    elements.empty.hidden = true;
    elements.result.hidden = true;
    setTrace("loading");
  }
}

async function requestInspection(url, forceRefresh) {
  const response = await fetch("/api/inspect/wikipedia", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, force_refresh: forceRefresh }),
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.error || `Yêu cầu thất bại (${response.status})`);
  return payload.result;
}

function renderIdentity(article) {
  elements.articleIdentity.replaceChildren();
  const values = [
    ["Page ID", article.page_id || "không có"],
    ["Revision", article.revision_id || "không có"],
    ["Wikidata", article.wikidata_id || "không có"],
    ["Nguồn đọc", article.cache_hit ? "cache" : "MediaWiki"],
  ];
  for (const [label, value] of values) {
    const item = node("div", "identity-item");
    item.append(node("span", "", label), node("strong", "", String(value)));
    elements.articleIdentity.append(item);
  }
}

function renderMetrics(counts) {
  elements.metrics.replaceChildren();
  const values = [
    ["Sections", counts.sections],
    ["Đoạn văn", counts.paragraphs],
    ["Liên kết có nhãn", counts.anchors],
    ["Trang khám phá", counts.discoveries],
  ];
  for (const [label, value] of values) {
    const metric = node("div", "inspect-metric");
    metric.append(node("span", "", label), node("strong", "", String(value ?? 0)));
    elements.metrics.append(metric);
  }
}

function renderClassification(classification) {
  elements.classification.replaceChildren();
  const body = node("div", "classification-content");
  body.append(node("div", "classification-type", classification.entity_type || "Unknown"));
  const roles = node("div", "role-list");
  if (classification.roles?.length) {
    for (const role of classification.roles) roles.append(node("span", "role-tag", role));
  } else {
    roles.append(node("span", "role-tag", "không có role"));
  }
  body.append(roles, node("p", "classification-explanation", classification.explanation));
  elements.classification.append(body);
}

function renderGraph(graph) {
  elements.graph.replaceChildren();
  const body = node("div", "graph-content");
  const counts = node("div", "graph-counts");
  counts.append(
    node("span", "graph-count", `${graph.entities?.length || 0} entities`),
    node("span", "graph-count", `${graph.relations?.length || 0} relations`),
    node("span", "graph-count", `${graph.evidence_count || 0} evidence`),
  );
  body.append(counts);
  if (graph.entities?.length) {
    const entities = node("div", "graph-entities");
    for (const entity of graph.entities) {
      const item = node("div", "fact-item");
      item.append(
        node("strong", "", entity.name),
        node(
          "span",
          "",
          `${entity.entity_type} | ${(entity.roles || []).join(", ") || "no role"} | ${entity.verification_status}`,
        ),
      );
      entities.append(item);
    }
    body.append(entities);
  }
  body.append(node("p", "graph-note", graph.note));
  elements.graph.append(body);
}

function renderDiscoveries(rows) {
  elements.discoveries.replaceChildren();
  elements.discoveryCount.textContent = `${rows.length} candidate`;
  if (!rows.length) {
    elements.discoveries.append(
      node("div", "empty-result", "Bài này chưa tạo candidate frontier theo các rule hiện có."),
    );
    return;
  }
  for (const item of rows) {
    const row = node("article", "discovery-row");
    const name = node("div", "discovery-name");
    const link = node("a", "", item.title || "Không có tiêu đề");
    if (item.url) {
      link.href = item.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    name.append(link, node("span", "", `${item.role} | ${item.source}`));

    const rule = node("div", "discovery-rule");
    rule.append(node("code", "", item.rule), node("span", "", item.relationship || "discovery"));

    const reason = node("div", "discovery-reason");
    reason.append(node("strong", "", item.reason));
    if (item.sentence) reason.append(node("span", "", item.sentence));
    row.append(name, rule, reason);
    elements.discoveries.append(row);
  }
}

function factLabel(item, type) {
  if (type === "roster") return item.player_title || item.player_name || "Unknown player";
  return item.club || item.club_title || "Unknown club";
}

function factMeta(item, type) {
  if (type === "roster") return `${item.season_id || "unknown season"} | squad row`;
  const loan = item.is_loan ? " | loan" : "";
  return `${item.years || "unknown years"}${loan}`;
}

function renderFactGroup(title, rows, type) {
  const group = node("section", "fact-group");
  group.append(node("strong", "", `${title} (${rows.length})`));
  if (!rows.length) {
    group.append(node("div", "empty-result", "Không tìm thấy."));
    return group;
  }
  for (const item of rows.slice(0, 30)) {
    const row = node("div", "fact-item");
    row.append(node("strong", "", factLabel(item, type)), node("span", "", factMeta(item, type)));
    group.append(row);
  }
  if (rows.length > 30) group.append(node("div", "empty-result", `Còn ${rows.length - 30} dòng khác.`));
  return group;
}

function renderFacts(facts) {
  elements.facts.replaceChildren();
  elements.facts.append(
    renderFactGroup("Sự nghiệp cầu thủ", facts.senior_career || [], "career"),
    renderFactGroup("Sự nghiệp HLV", facts.managerial_career || [], "career"),
    renderFactGroup("Đội hình mùa giải", facts.roster_records || [], "roster"),
  );
}

function renderSections(rows) {
  elements.sections.replaceChildren();
  elements.sectionCount.textContent = `${rows.length} section`;
  if (!rows.length) {
    elements.sections.append(node("div", "empty-result", "Không đọc được section có nội dung."));
    return;
  }
  for (const item of rows) {
    const details = node("details", "section-row");
    const summary = node("summary");
    summary.append(
      node("strong", "", item.heading || "Untitled"),
      node("span", "", `${item.paragraph_count} đoạn`),
    );
    details.append(summary, node("p", "", item.preview || "Không có preview."));
    elements.sections.append(details);
  }
}

function renderResult(result) {
  const article = result.article || {};
  elements.articleTitle.textContent = article.title || "Không có tiêu đề";
  elements.articleLink.textContent = article.url || "";
  elements.articleLink.href = article.url || "#";
  renderIdentity(article);
  renderMetrics(result.counts || {});
  renderClassification(result.classification || {});
  renderGraph(result.graph_preview || {});
  renderDiscoveries(result.discoveries || []);
  renderFacts(result.structured_facts || {});
  renderSections(result.sections || []);
  elements.result.hidden = false;
  setTrace("done");
}

elements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showNotice("");
  const url = elements.url.value.trim();
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "https:" || parsed.hostname !== "en.wikipedia.org") {
      throw new Error("Hãy nhập URL từ https://en.wikipedia.org/wiki/...");
    }
    setLoading(true);
    const result = await requestInspection(url, elements.forceRefresh.checked);
    setLoading(false);
    renderResult(result);
    showNotice(`Đã phân tích ${result.article?.title || "bài viết"}.`);
  } catch (error) {
    setLoading(false);
    elements.empty.hidden = false;
    setTrace("idle");
    showNotice(error.message, true);
  }
});
