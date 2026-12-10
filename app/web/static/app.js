// 공개적합성 검토기 화면. 외부 라이브러리 없이 동작한다.
// 서버가 준 글자는 모두 textContent 로 넣는다(HTML로 해석하지 않는다).
"use strict";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
};

// 접속 토큰은 주소의 # 뒤에 실려 온다(서버 기록에 남지 않는다). 읽은 뒤 주소에서 지운다.
let token = sessionStorage.getItem("gonggae-token") || "";
if (location.hash.startsWith("#t=")) {
  token = location.hash.slice(3);
  sessionStorage.setItem("gonggae-token", token);
  history.replaceState(null, "", location.pathname);
}

async function api(path, options = {}) {
  const headers = Object.assign({ "X-Gonggae-Token": token }, options.headers || {});
  const res = await fetch(path, Object.assign({}, options, { headers }));
  if (options.raw) return res;
  const data = await res.json().catch(() => ({ error: "응답을 읽을 수 없습니다." }));
  if (!res.ok) throw new Error(data.error || `오류 ${res.status}`);
  return data;
}

function table(target, headers, rows, onClick) {
  target.replaceChildren();
  const head = el("tr");
  headers.forEach((h) => head.appendChild(el("th", "", h)));
  target.appendChild(head);
  rows.forEach((row) => {
    const tr = el("tr", onClick ? "clickable" : "");
    (row.cells || row).forEach((cell, i) => {
      const td = el("td", "", cell);
      if (row.color && i === 0) { td.classList.add("strong"); td.style.color = row.color; }
      tr.appendChild(td);
    });
    if (onClick) tr.addEventListener("click", () => {
      target.querySelectorAll("tr.selected").forEach((r) => r.classList.remove("selected"));
      tr.classList.add("selected");
      onClick(row);
    });
    target.appendChild(tr);
  });
}

// ------------------------------------------------------------ 결과 표시
let disclaimer = "";

function showResult(target, view) {
  target.replaceChildren();
  const s = view.simple;
  target.appendChild(el("h2", "", view.name));
  target.appendChild(el("div", `banner ${s.level}`, `${s.mark}  ${s.headline}`));
  const simple = el("div", "simple");
  simple.appendChild(el("p", "detail-text", s.detail));
  const purposes = el("table", "purposes");
  s.purposes.forEach((p) => {
    const tr = el("tr");
    const mark = el("td", "v", p.mark); mark.style.color = p.color;
    const verdict = el("td", "v", p.verdict); verdict.style.color = p.color;
    tr.append(mark, el("td", "", p.name), verdict);
    purposes.appendChild(tr);
  });
  simple.appendChild(purposes);
  if (s.reasons.length) {
    simple.appendChild(el("p", "label", "이유"));
    const ul = el("ul");
    s.reasons.forEach((r) => ul.appendChild(el("li", "", r)));
    if (s.more) ul.appendChild(el("li", "", `그 밖에 ${s.more}건(자세한 근거 참고)`));
    simple.appendChild(ul);
  }
  const action = el("p");
  action.append(el("b", "", "할 일: "), document.createTextNode(s.action));
  simple.appendChild(action);
  target.appendChild(simple);

  const buttons = el("div", "row");
  const toggle = el("button", "", "자세한 근거 보기");
  const save = el("button", "", "결과서 저장");
  buttons.append(toggle, save);
  target.appendChild(buttons);

  const details = el("div", "details hidden");
  details.appendChild(el("div", "badge", `추정 등급: ${view.grade_name}`));
  details.appendChild(el("p", "muted", view.summary.join("\n")));
  details.appendChild(el("p", "label", "활용 목적별 판정"));
  const verdicts = el("table");
  table(verdicts, view.verdict_headers, view.verdicts);
  details.appendChild(verdicts);
  if (view.notices.length) details.appendChild(el("p", "notices", view.notices.map((n) => `• ${n}`).join("\n")));
  details.appendChild(el("p", "label", `탐지 항목 (${view.findings.length}건)`));
  const findings = el("table");
  table(findings, view.finding_headers, view.findings);
  details.appendChild(findings);
  target.appendChild(details);
  target.appendChild(el("p", "disclaimer", disclaimer));

  toggle.addEventListener("click", () => {
    const open = details.classList.toggle("hidden");
    toggle.textContent = open ? "자세한 근거 보기" : "자세한 근거 숨기기";
  });
  save.addEventListener("click", async () => {
    const res = await api(`/api/reviews/${view.review_id}/report`, { raw: true });
    const blob = new Blob([await res.text()], { type: "text/plain;charset=utf-8" });
    const a = el("a");
    a.href = URL.createObjectURL(blob);
    a.download = `검토결과_${view.name.replace(/\.[^.]+$/, "")}.txt`;
    a.click();
    URL.revokeObjectURL(a.href);
  });
}

async function openReview(target, reviewId) {
  try { showResult(target, await api(`/api/reviews/${reviewId}`)); }
  catch (e) { target.replaceChildren(el("p", "disclaimer", e.message)); }
}

// ------------------------------------------------------------ 검토
let selectedJob = "";
let maxUpload = 0;

async function upload(files) {
  const list = Array.from(files);
  if (!list.length) { $("status").textContent = "검토할 파일이 없습니다."; return; }
  $("status").textContent = `${list.length}개 파일을 보내는 중...`;
  let failed = 0;
  for (const file of list) {
    if (maxUpload && file.size > maxUpload) { failed += 1; continue; }
    try {
      await api(`/api/reviews?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file,
                headers: { "Content-Type": "application/octet-stream" } });
    } catch (e) { failed += 1; }
  }
  $("status").textContent = failed ? `${failed}개 파일은 보내지 못했습니다(너무 크거나 오류).` : "검토 중...";
  pollJobs();
}

async function filesFromDrop(event) {
  const entries = Array.from(event.dataTransfer.items || []).map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry());
  if (!entries.some(Boolean)) return Array.from(event.dataTransfer.files);
  const out = [];
  const walk = async (entry) => {
    if (!entry) return;
    if (entry.isFile) out.push(await new Promise((ok, no) => entry.file(ok, no)));
    else if (entry.isDirectory) {
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise((ok, no) => reader.readEntries(ok, no));
        if (!batch.length) break;
        for (const child of batch) await walk(child);
      }
    }
  };
  for (const entry of entries) await walk(entry);
  return out;
}

let pollTimer = 0;
async function pollJobs() {
  clearTimeout(pollTimer);
  let data;
  try { data = await api("/api/jobs"); } catch (e) { $("status").textContent = e.message; return; }
  const list = $("jobs");
  list.replaceChildren();
  let running = 0, lastDone = "";
  data.jobs.slice().reverse().forEach((job) => {
    let label, cls = "gray";
    if (job.status === "완료") { label = job.simple.headline.split(" - ")[0]; cls = job.simple.level; lastDone = lastDone || job.id; }
    else if (job.status === "오류") label = `오류: ${job.error}`;
    else { label = job.status; running += 1; }
    const li = el("li", cls, `[${label}] ${job.name}`);
    if (job.id === selectedJob) li.classList.add("selected");
    if (job.review_id) li.addEventListener("click", () => { selectedJob = job.id; openReview($("result"), job.review_id); pollJobs(); });
    list.appendChild(li);
  });
  if (!selectedJob && lastDone) {
    selectedJob = lastDone;
    const job = data.jobs.find((j) => j.id === lastDone);
    openReview($("result"), job.review_id);
  }
  if (running) { $("status").textContent = `${running}개 파일 검토 중...`; pollTimer = setTimeout(pollJobs, 1000); }
  else if (data.jobs.length) $("status").textContent = `${data.jobs.length}개 파일 검토 완료. 이력에 저장했습니다.` + (data.notice ? `\n${data.notice}` : "");
}

// ------------------------------------------------------------ 이력·기준·설정
async function loadHistory() {
  const name = $("history-name").value.trim();
  try {
    const data = await api(`/api/history?limit=300&name=${encodeURIComponent(name)}`);
    table($("history-table"), data.headers, data.rows, (row) => openReview($("history-result"), row.id));
    $("history-status").textContent = `${data.rows.length}건`;
  } catch (e) { $("history-status").textContent = e.message; }
}

async function verifyHistory() {
  const data = await api("/api/history/verify");
  $("history-status").textContent = data.ok ? "이력 무결성: 이상 없음" : "이력 무결성 문제:\n" + data.problems.join("\n");
}

async function loadCriteria() {
  const data = await api("/api/criteria");
  $("criteria-title").textContent = `기준팩 ${data.version}`;
  $("criteria-state").textContent = data.state.join("\n");
  table($("criteria-documents"), data.document_headers, data.documents);
  table($("criteria-rules"), data.rule_headers, data.rules);
}

function fillSettings(s) {
  $("llm-enabled").checked = s.llm_enabled;
  $("model-path").value = s.model_path;
  $("model-path").placeholder = `비워 두면 기본 모델(${s.default_model_name}) 사용`;
  $("model-hint").textContent = `기본 모델 위치: ${s.default_model_path} (${s.default_model_present ? "파일 있음" : "파일 없음"})`;
  $("llm-mode").value = s.llm_mode;
  $("llm-threads").value = s.llm_threads;
  $("llm-max-chunks").value = s.llm_max_chunks;
}

async function saveSettings(path, body) {
  try {
    fillSettings(await api(path, { method: "POST", body: JSON.stringify(body || {}),
                                  headers: { "Content-Type": "application/json" } }));
    $("settings-message").textContent = "저장했습니다. 다음 검토부터 적용됩니다.";
    loadState();
  } catch (e) { $("settings-message").textContent = `${e.message} 저장하지 않았습니다.`; }
}

async function loadState() {
  const s = await api("/api/state");
  disclaimer = s.disclaimer;
  maxUpload = s.max_upload;
  $("mode").textContent = s.mode;
  $("internal-notice").textContent = s.internal_notice;
  $("license-notice").textContent = `${s.internal_notice}\n${s.model_notice}`;
  $("footer-info").textContent = `프로그램 ${s.version}  |  기준팩 ${s.pack}  |  이 PC에서만 동작(인터넷 연결 사용 안 함)`;
}

// ------------------------------------------------------------ 시작
function showTab(name) {
  document.querySelectorAll("main.tab").forEach((m) => m.classList.toggle("hidden", m.id !== name));
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  if (name === "history") loadHistory();
  if (name === "criteria") loadCriteria();
  if (name === "settings") api("/api/settings").then(fillSettings);
}

async function init() {
  try { await loadState(); }
  catch (e) {
    document.querySelectorAll("main.tab").forEach((m) => m.classList.add("hidden"));
    $("blocked").classList.remove("hidden");
    return;
  }
  document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
  const drop = $("drop");
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", async (e) => upload(await filesFromDrop(e)));
  // 끌어다 놓기가 빗나가도 브라우저가 파일을 열어 버리지 않게 한다.
  ["dragover", "drop"].forEach((t) => window.addEventListener(t, (e) => e.preventDefault()));
  $("pick-files").addEventListener("click", () => $("file-input").click());
  $("pick-folder").addEventListener("click", () => $("folder-input").click());
  $("file-input").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });
  $("folder-input").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });
  $("history-search").addEventListener("click", loadHistory);
  $("history-name").addEventListener("keydown", (e) => { if (e.key === "Enter") loadHistory(); });
  $("history-verify").addEventListener("click", verifyHistory);
  $("save-settings").addEventListener("click", () => saveSettings("/api/settings", {
    llm_enabled: $("llm-enabled").checked, model_path: $("model-path").value, llm_mode: $("llm-mode").value,
    llm_threads: Number($("llm-threads").value), llm_max_chunks: Number($("llm-max-chunks").value) }));
  $("apply-default").addEventListener("click", () => saveSettings("/api/settings/default-model"));
  $("quit").addEventListener("click", async () => {
    if (!confirm("프로그램을 끝낼까요?")) return;
    await api("/api/shutdown", { method: "POST" }).catch(() => {});
    document.body.replaceChildren(el("p", "panel", "프로그램을 끝냈습니다. 이 창을 닫아도 됩니다."));
  });
  // 브라우저가 열려 있다는 신호. 끊기면 프로그램이 스스로 끝난다.
  setInterval(() => api("/api/heartbeat", { method: "POST" }).catch(() => {}), 15000);
  $("result").appendChild(el("p", "muted", "검토 결과가 여기에 표시됩니다."));
  pollJobs();
}

init();
