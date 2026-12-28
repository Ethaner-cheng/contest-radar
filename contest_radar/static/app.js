const $ = (id) => document.getElementById(id);
const WINDOW_DAYS = 120;
const MODES = { online: "線上", onsite: "實體", hybrid: "線上與實體" };
const RECUR = { 2: "歷年舉辦", 1: "可能例行舉辦" };
const STATES = { waiting: "等待中", running: "搜尋中" };
let labels = { domain: {}, source: {} };
let timer = null;
let requestNo = 0;

/** 建立元素。文字一律用 textContent，外部內容不會被當成 HTML。 */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== ""));
  return node;
}

const safeUrl = (u) => (/^https?:\/\//i.test(u) ? u : undefined);

async function api(path, options) {
  let r;
  try {
    r = await fetch(path, options && { ...options, headers: { "Content-Type": "application/json" } });
  } catch {
    throw new Error("連不到競賽雷達。請確認啟動它的終端機視窗還開著。");
  }
  const body = await r.json().catch(() => null);
  if (!r.ok) throw new Error(typeof body?.detail === "string" ? body.detail : `操作失敗（${r.status}）`);
  return body;
}

const checked = (sel) => [...document.querySelectorAll(`${sel} input:checked`)].map((i) => i.value);

function filters() {
  const p = new URLSearchParams();
  const put = (k, v) => v && p.append(k, v);
  put("run", $("f-run").value);
  put("domain", $("f-domain").value);
  put("region", $("f-region").value);
  put("source", $("f-source").value);
  put("q", $("f-q").value.trim());
  if ($("f-star").checked) p.append("starred", "true");
  if ($("f-hidden").checked) p.append("hidden", "true");
  p.append("status", $("f-status").value);
  p.append("sort", $("f-sort").value);
  return p;
}

function clock(c) {
  if (c.days_left === null) {
    if (c.over) return el("div", { class: "clock none" }, el("b", {}, "已結束"), el("span", {}, c.event_start ? `活動 ${c.event_end || c.event_start}` : c.event_end ? `${c.event_end} 以前` : `${c.year} 年的場次`));
    if (c.replaced) return el("div", { class: "clock none" }, el("b", {}, "舊屆次"), el("span", {}, "已有更新的一屆"));
    const over = c.event_start ? el("span", {}, `活動 ${c.event_start}`) : el("span", {}, "請看原文");
    return el("div", { class: "clock none" }, el("b", {}, "截止日未確認"), over);
  }
  const time = el("time", { datetime: c.deadline }, c.deadline);
  if (c.days_left < 0) return el("div", { class: "clock none" }, el("b", {}, "已截止"), time);
  const big = c.days_left === 0 ? el("b", {}, "今天") : el("b", {}, String(c.days_left), el("small", {}, "天"));
  return el("div", { class: `clock${c.days_left <= 14 ? " soon" : ""}` }, big, time);
}

function facts(c) {
  const dl = el("dl", { class: "facts" });
  const add = (k, v) => v && dl.append(el("dt", {}, k), el("dd", {}, v));
  add(c.deadline ? "截止日原文" : "原文提到", c.deadline_quote && `「${c.deadline_quote}」${c.deadline ? "" : "（沒寫年份，請自行確認）"}`);
  const dates = [...new Set(c.links.map((l) => l.deadline).filter(Boolean))].sort();
  const other = dates.filter((day) => !c.rounds.some((r) => r[0] === day));
  add("日期待確認", c.deadline && c.links.length > 2 && c.links.filter((l) => l.deadline === c.deadline).length === 1 && !c.rounds.length && "只有 1 個來源寫這個日期，請到官網確認");
  add("日期待確認", !c.deadline && dates.length === 1 && `有 1 個來源寫 ${dates[0]}，但其他來源說日期尚未公布，請到官網確認`);
  add("日期不一致", other.length > (c.rounds.length ? 0 : 1) && `各來源寫的截止日是 ${dates.join("、")}，請以官網為準`);
  add(RECUR[c.recur], c.recur_note);
  add("活動日期", c.event_start && (c.event_end && c.event_end !== c.event_start ? `${c.event_start} 到 ${c.event_end}` : c.event_start));
  add("資格", c.eligibility);
  add("獎金獎項", c.prize);
  add("地點", c.location);
  add("方式", MODES[c.mode]);
  add("整理方式", c.ai ? "AI 整理，截止日已由程式對照原文" : "平台資料或規則擷取");
  const where = (l) => [["web", "societies"].includes(l.source) && /^https?:\/\/(?:www\.)?([^/:?#]+)/i.exec(l.url)?.[1],  // 標題常常一樣，寫出是哪個網站的、它寫哪一天
    dates.length > 1 && l.deadline && `寫 ${l.deadline} 截止`].filter(Boolean).join("，");
  add("來源", el("ul", {}, ...c.links.map((l) => el("li", {},
    el("a", { href: safeUrl(l.url), target: "_blank", rel: "noopener noreferrer" }, `${labels.source[l.source] ?? l.source}：${l.title || l.url}`), where(l) && `（${where(l)}）`))));
  return dl;
}

function row(c) {
  const name = c.name;
  const patch = async (body) => {
    try {
      await api(`/api/contests/${c.id}`, { method: "PATCH", body: JSON.stringify(body) });
      await load();
    } catch (e) { $("count").textContent = e.message; }
  };
  return el("li", { class: "row", id: `c${c.id}`, tabindex: "-1" },
    clock(c),
    el("div", {},
      el("h3", {}, el("a", { href: safeUrl(c.url), target: "_blank", rel: "noopener noreferrer" }, name)),
      c.organizer && el("p", { class: "org" }, c.organizer),
      c.rounds.length ? el("p", { class: "org" }, `各組或各梯次截止日不同：${c.rounds.map(([day, group]) => `${group} ${day}`).join("；")}`) : null,
      c.own_date ? el("p", { class: "org" }, "這是某一校自己訂的收件日，你的學校或主辦單位的日期可能不同") : null,
      c.summary && el("p", { class: "summary" }, c.summary),
      el("div", { class: "tags" }, c.recur > 0 ? el("span", { class: "recur" }, RECUR[c.recur]) : null, ...c.domains.map((d) => el("span", {}, labels.domain[d] ?? d))),
      el("details", {}, el("summary", {}, `詳細資料與 ${c.links.length} 個來源`), facts(c))),
    el("div", { class: "actions" },
      el("button", { type: "button", "aria-pressed": String(c.starred), "aria-label": `收藏 ${name}`, onclick: () => patch({ starred: !c.starred }) }, c.starred ? "已收藏" : "收藏"),
      c.days_left >= 0 && c.deadline ? el("a", { href: `/api/contests/${c.id}/deadline.ics`, "aria-label": `將 ${name} 的截止日加入行事曆` }, "加入行事曆") : null,
      el("button", { type: "button", "aria-label": `${c.hidden ? "取消隱藏" : "隱藏"} ${name}`, onclick: () => patch({ hidden: !c.hidden }) }, c.hidden ? "取消隱藏" : "隱藏"),
      el("button", { type: "button", "aria-label": `回報 ${name} 的資料有誤`, onclick: () => openFeedback("wrong", c) }, "回報有誤")));
}

function drawAxis(rows) {
  const axis = $("axis");
  const today = new Date(); today.setHours(0, 0, 0, 0);
  axis.replaceChildren();
  const at = (days) => `${(days / WINDOW_DAYS) * 98 + 1}%`;
  for (let m = new Date(today.getFullYear(), today.getMonth() + 1, 1); ; m = new Date(m.getFullYear(), m.getMonth() + 1, 1)) {
    const d = Math.round((m - today) / 864e5);
    if (d >= WINDOW_DAYS - 6) break;
    const mark = el("span", { class: "month" }, `${m.getMonth() + 1}月`);
    mark.style.left = at(d);
    axis.append(mark);
  }
  const byDay = new Map();
  for (const c of rows) if (c.days_left !== null && c.days_left >= 0 && c.days_left <= WINDOW_DAYS) byDay.set(c.days_left, [...(byDay.get(c.days_left) ?? []), c]);
  for (const [d, list] of [...byDay].sort((a, b) => a[0] - b[0])) {
    const text = `${list[0].deadline}，${list.length} 場截止：${list.slice(0, 3).map((c) => c.name).join("、")}${list.length > 3 ? "…" : ""}`;
    const b = el("button", { type: "button", title: text, "aria-label": text, class: `${d <= 14 ? "soon" : ""} ${list.some((c) => c.starred) ? "starred" : ""}`,
      onclick: () => {
        const target = $(`c${list[0].id}`);
        target.scrollIntoView({ block: "center" });
        target.focus({ preventScroll: true });
        target.classList.add("flash");
        setTimeout(() => target.classList.remove("flash"), 1600);
      } });
    b.style.left = at(d);
    b.style.height = `${Math.min(24 + list.length * 12, 76)}px`;
    axis.append(b);
  }
  const n = [...byDay.values()].reduce((s, l) => s + l.length, 0);
  $("window-note").textContent = n ? `${n} 場有確定截止日。線越高代表當天越多場，點一下可跳到該競賽。` : "目前清單中，沒有競賽在這段期間截止。";
}

function emptyState(any) {
  const box = $("empty");
  box.hidden = any;
  if (any) return;
  const pristine = !$("f-run").options[1];
  const tell = pristine ? null : el("button", { class: "link", type: "button", onclick: () => openFeedback("missing") }, "回報找不到的競賽");
  box.replaceChildren(el("strong", {}, pristine ? "還沒有競賽資料" : "沒有符合條件的競賽"),
    pristine ? "描述想找的競賽或選幾個領域，再按「搜尋競賽」。" : $("f-status").value === "next" ? "還沒有找到已截止、但可能再辦的競賽。" : "把狀態改成「全部」、清除篩選文字，或換一組領域重新搜尋。", ...(tell ? [tell] : []));
}

/** 預設清單不列過期競賽；有可能再辦的，在清單上方提示一行。 */
async function hintNext(p, no) {
  const hint = $("next-hint");
  if (p.get("status") !== "open") { hint.hidden = true; return; }
  p.set("status", "next");
  const past = await api(`/api/contests?${p}`);
  if (no !== requestNo) return;
  hint.hidden = !past.length;
  hint.textContent = `另有 ${past.length} 場例行競賽已截止，可留意下一屆`;
}
$("next-hint").addEventListener("click", () => { $("f-status").value = "next"; $("f-status").focus(); load(); });

// 搜尋中會定時更新。內容沒變就不重畫；手指或滑鼠正按著清單時也先不畫，免得吃掉點擊。
let drawn = "";
let pressing = false;
$("list").addEventListener("pointerdown", () => { pressing = true; });
for (const type of ["pointerup", "pointercancel"]) addEventListener(type, () => setTimeout(() => { pressing = false; }, 50));

async function load({ background = false } = {}) {
  const no = ++requestNo;
  const p = filters();
  $("export").href = `/api/export.csv?${p}`;
  try {
    const rows = await api(`/api/contests?${p}`);
    if (no !== requestNo || (background && pressing)) return;
    hintNext(p, no).catch(() => { $("next-hint").hidden = true; });
    const next = JSON.stringify(rows);
    if (next === drawn && rows.length) return;
    drawn = next;
    const open = new Set([...document.querySelectorAll(".row details[open]")].map((d) => d.closest(".row").id));
    const focus = document.activeElement?.closest?.(".row") && { id: document.activeElement.closest(".row").id, label: document.activeElement.getAttribute("aria-label") };
    $("list").replaceChildren(...rows.map(row));
    open.forEach((id) => { const d = $(id)?.querySelector("details"); if (d) d.open = true; });
    if (focus?.label) $(focus.id)?.querySelector(`[aria-label="${CSS.escape(focus.label)}"]`)?.focus({ preventScroll: true });
    $("count").textContent = `共 ${rows.length} 場`;
    drawAxis(rows);
    emptyState(rows.length > 0);
  } catch (e) {
    if (no === requestNo) $("count").textContent = e.message;
  }
}

/** 這次找到的都已截止時，直接切到「等下一屆」，不讓人以為沒找到。
 *  指名搜尋時各屆都列出，不讓未寫日期的舊公告蓋過已截止的那一屆。 */
async function showNext(named) {
  if ($("f-status").value !== "open") return;
  if (named) {
    $("f-status").value = "all";
    await load();
    return;
  }
  if ($("list").children.length) return;
  $("f-status").value = "next";
  await load();
  if (!$("list").children.length) { $("f-status").value = "open"; await load(); }
}

async function refreshRuns(select) {
  const meta = await api("/api/meta");
  const keep = select ?? $("f-run").value;
  $("f-run").replaceChildren(el("option", { value: "" }, "全部紀錄"),
    ...meta.runs.map((r) => el("option", { value: r.id }, `${r.query}（${r.found} 場，${r.started.slice(5)}）`)));
  $("f-run").value = String(keep);
  if ($("f-run").selectedIndex < 0) $("f-run").value = "";
  return meta;
}

function showProgress(p) {
  $("progress").hidden = false;
  $("phase").textContent = p.message;
  const states = Object.values(p.sources);
  const searching = p.phase === "searching";
  const done = searching ? states.filter((s) => ["done", "error"].includes(s.state)).length : p.done;
  const total = searching ? states.length : p.total;
  $("phase-count").textContent = p.finished ? "" : total ? `${done} / ${total}` : "";
  $("bar").max = p.finished ? 1 : total || 1;
  $("bar").value = p.finished ? 1 : done;
  $("source-states").replaceChildren(...states.map((s) => el("li", { class: s.state === "error" ? "error" : "" },
    `${s.label} ${s.state === "error" ? `失敗：${s.error}` : STATES[s.state] ?? `${s.count} 筆`}`)));
  $("warnings").replaceChildren(...p.warnings.map((w) => el("p", {}, w)));
  $("go").disabled = !p.finished;
  $("go").textContent = p.finished ? "搜尋競賽" : "搜尋中";
  $("stop").hidden = p.finished;
}

async function poll(runId) {
  clearTimeout(timer);
  try {
    const p = await api("/api/runs/current");
    $("form-error").textContent = "";
    if (!p || p.daily) { // 搜尋途中程式被關掉又重開，或畫面太久沒更新、已經換成每日更新在跑
      $("progress").hidden = $("stop").hidden = true;
      $("go").disabled = false;
      $("go").textContent = "搜尋競賽";
      const meta = await refreshRuns(runId);
      if (meta.runs.find((r) => r.id === runId)?.state === "interrupted") $("form-error").textContent = "剛才的搜尋因為程式重新啟動而中斷，已找到的都有保留。要繼續請再搜尋一次。";
      await load();
      return;
    }
    showProgress(p);
    await load({ background: true });
    if (p.finished) { await refreshRuns(runId ?? p.run_id); await load(); await showNext(p.name); return; }
  } catch (e) { $("form-error").textContent = e.message; }
  timer = setTimeout(poll, 2500, runId);
}

$("search").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("form-error").textContent = "";
  const sources = checked("#sources");
  if (!sources.length) { $("form-error").textContent = "請至少選一個來源。"; return; }
  $("go").disabled = true;
  try {
    const p = await api("/api/runs", { method: "POST", body: JSON.stringify({
      text: $("text").value, domains: checked("#domains"), sources, region: checked("#region")[0], use_ai: $("use-ai").checked }) });
    $("f-domain").value = ""; $("f-region").value = ""; $("f-source").value = ""; $("f-q").value = ""; $("f-status").value = "open";
    $("f-star").checked = $("f-hidden").checked = false;
    await refreshRuns(p.run_id);
    poll(p.run_id);
  } catch (e) {
    $("form-error").textContent = e.message;
    $("go").disabled = false;
  }
});
$("stop").addEventListener("click", () => {
  $("phase").textContent = "正在停止";
  api("/api/runs/current/stop", { method: "POST" }).catch((e) => { $("form-error").textContent = e.message; });
});
for (const id of ["f-run", "f-status", "f-domain", "f-region", "f-source", "f-sort", "f-star", "f-hidden"]) $(id).addEventListener("change", () => load());
let typing;
$("f-q").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(load, 250); });

// ---- 使用回饋 ----
const HINTS = {
  missing: ["漏了哪一場競賽？", "競賽名稱，有網址請一併貼上"], wrong: ["補充說明", "例如：官網寫 3 月 5 日截止"],
  bug: ["發生了什麼事？", "做了什麼、看到什麼訊息"], idea: ["希望多什麼功能？", ""], other: ["使用起來如何？", "好用或不好用的地方都可以寫"],
};
let about = null;

function feedbackKind() {
  const kind = $("fb-kind").value;
  $("fb-reason-row").hidden = !(kind === "wrong" && about);
  $("fb-text-label").textContent = HINTS[kind][0];
  $("fb-text").placeholder = HINTS[kind][1];
}

function openFeedback(kind = "missing", contest = null) {
  about = contest;
  $("fb-form").hidden = false;
  $("fb-done").hidden = true;
  $("fb-form").reset();
  $("fb-kind").value = kind;
  $("fb-kind-row").hidden = Boolean(contest);
  $("fb-contest").hidden = !contest;
  $("fb-contest").textContent = contest?.name ?? "";
  $("fb-title").textContent = contest ? "回報資料有誤" : "使用回饋";
  $("fb-error").textContent = $("fb-copied").textContent = "";
  feedbackKind();
  $("fb").showModal();
}

$("fb-open").addEventListener("click", () => openFeedback());
$("fb-kind").addEventListener("change", feedbackKind);
for (const b of document.querySelectorAll("#fb [data-close]")) b.addEventListener("click", () => $("fb").close());
$("fb-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("fb-error").textContent = "";
  $("fb-save").disabled = true;
  try {
    const r = await api("/api/feedback", { method: "POST", body: JSON.stringify({
      kind: $("fb-kind").value, reason: about ? $("fb-reason").value : "", text: $("fb-text").value, contest_id: about?.id ?? null,
      run_id: Number($("f-run").value) || null, attach: $("fb-attach").checked }) });
    $("fb-body").value = r.body;
    $("fb-issue").hidden = !r.issue_url;
    if (r.issue_url) $("fb-issue").href = r.issue_url;
    $("fb-next").textContent = r.issue_url
      ? "還沒有傳給開發者。到 GitHub 送出需要帳號，內容會公開；沒有帳號就複製內容，直接傳給開發者。"
      : "還沒有傳給開發者。請複製內容，直接傳給開發者。";
    $("fb-form").hidden = true;
    $("fb-done").hidden = false;
    $("fb-done-title").focus();
    showFeedbackCount(Number($("fb-count").textContent) + 1);
  } catch (e) { $("fb-error").textContent = e.message; }
  $("fb-save").disabled = false;
});
$("fb-copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("fb-body").value);
    $("fb-copied").textContent = "已複製。";
  } catch {
    $("fb-body").select();
    $("fb-copied").textContent = "瀏覽器不允許自動複製。內容已選取，請按 Ctrl+C。";
  }
});
function showFeedbackCount(n) {
  $("fb-count").textContent = n;
  $("fb-past").hidden = !n;
}

// ---- 每日自動更新 ----
let daily = null;
let paidAi = false;
let dailyTimer = null;

/** 「今天 08:00」「12/26 08:00」 */
function when(iso) {
  const day = new Date(iso);
  const days = Math.round((new Date(day).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 864e5);
  return `${{ "-1": "昨天", 0: "今天", 1: "明天" }[days] ?? `${day.getMonth() + 1}/${day.getDate()}`} ${iso.slice(11, 16)}`;
}

function dailyText(s) {
  if (s.running) return s.progress === "正在停止" ? "正在停止更新。" : `正在更新。${s.progress}`;
  const last = s.last;
  const past = !last ? "" : {
    done: `上次更新：${when(last.started)}，新發現 ${last.new} 場。`,
    failed: `${when(last.started)} 的更新沒有成功：${last.message}。`,
    stopped: `${when(last.started)} 的更新已停止。`,
  }[last.state] ?? `${when(last.started)} 的更新還沒做完。`;
  const next = !s.next ? "" : new Date(s.next) <= new Date() ? "即將開始更新。" : `下次更新：${when(s.next)}。`;
  return past + next;
}

function showDaily(s) {
  daily = s;
  $("daily-on").checked = s.on;
  $("daily-more").hidden = !s.on;
  if (document.activeElement !== $("daily-time")) $("daily-time").value = s.time;
  $("daily-ai-row").hidden = !paidAi;
  $("daily-ai").checked = s.ai === true;
  $("daily-status").textContent = dailyText(s);
  $("daily-show").hidden = s.running || !s.last?.new;
  $("daily-stop").hidden = !s.running || ["", "正在停止"].includes(s.progress); // 沒有進度的是另一個視窗或命令列在更新
}

function watchDaily(delay) {
  clearTimeout(dailyTimer);
  dailyTimer = setTimeout(async () => {
    try {
      const before = daily;
      showDaily(await api("/api/daily"));
      if (!daily.running && (before.running || before.last?.run !== daily.last?.run)) { // 更新完了，換上新的清單，不動使用者選的條件
        await refreshRuns();
        await load({ background: true });
      }
    } catch { /* 連不到時，搜尋或下一次檢查會再說明 */ }
    watchDaily(daily.running ? 3000 : 30000);
  }, delay);
}

async function saveDaily() {
  $("daily-error").textContent = "";
  if (!$("daily-time").value) { $("daily-error").textContent = "請填更新時間。"; return; }
  try {
    showDaily(await api("/api/daily", { method: "PUT", body: JSON.stringify({
      on: $("daily-on").checked, time: $("daily-time").value.slice(0, 5), ai: paidAi && $("daily-ai").checked ? true : null }) }));
    watchDaily(1500);
  } catch (e) {
    showDaily(daily);
    $("daily-error").textContent = e.message;
  }
}
for (const id of ["daily-on", "daily-time", "daily-ai"]) $(id).addEventListener("change", saveDaily);
$("daily-stop").addEventListener("click", () => {
  $("daily-stop").hidden = true;
  api("/api/runs/current/stop", { method: "POST" }).then(() => watchDaily(1500)).catch((e) => { $("daily-error").textContent = e.message; });
});
$("daily-show").addEventListener("click", async () => {
  try {
    await refreshRuns(daily.last.run);
    $("f-domain").value = ""; $("f-region").value = ""; $("f-source").value = ""; $("f-q").value = "";
    $("f-star").checked = $("f-hidden").checked = false;
    $("f-status").value = "open";
    $("f-sort").value = "new";
    await load();
    $("results").focus();
  } catch (e) { $("daily-error").textContent = e.message; }
});

const countSources = () => { $("source-count").textContent = `已選 ${checked("#sources").length} 個`; };

(async function init() {
  try {
    const meta = await refreshRuns("");
    labels.domain = Object.fromEntries(meta.domains.map((d) => [d.key, d.label]));
    labels.source = Object.fromEntries(meta.sources.map((s) => [s.key, s.label]));
    $("domains").append(...meta.domains.map((d) => el("label", {}, el("input", { type: "checkbox", value: d.key }), el("span", {}, d.label))));
    $("sources").append(...meta.sources.map((s) => el("label", { class: "check" }, el("input", { type: "checkbox", value: s.key, checked: true }), el("span", {}, s.label, el("small", {}, s.note)))));
    $("sources").addEventListener("change", countSources);
    countSources();
    $("f-domain").append(...meta.domains.map((d) => el("option", { value: d.key }, d.label)));
    $("f-source").append(...meta.sources.map((s) => el("option", { value: s.key }, s.label)));
    $("fb-kind").append(...Object.entries(meta.feedback.kinds).map(([k, v]) => el("option", { value: k }, v)));
    $("fb-reason").append(...meta.feedback.reasons.map((v) => el("option", { value: v }, v)));
    showFeedbackCount(meta.feedback.count);
    $("ai-status").textContent = meta.ai.status;
    $("use-ai").checked = meta.ai.ready;
    $("use-ai").disabled = !meta.ai.ready;
    paidAi = meta.ai.paid;
    showDaily(meta.daily);
    $("go").disabled = $("daily-on").disabled = false; // 領域與來源還沒載入時按下去，只會說沒選來源
    watchDaily(meta.daily.running ? 3000 : 5000);
    const p = await api("/api/runs/current");
    if (p && !p.finished && !p.daily) { await refreshRuns(p.run_id); poll(p.run_id); } else await load();
  } catch (e) { $("form-error").textContent = e.message; }
})();
