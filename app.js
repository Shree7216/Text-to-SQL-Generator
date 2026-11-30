/* ==========================================================================
   app.js - all the browser logic for the Text-to-SQL Generator.

   Nothing here talks to the internet. It only calls this app's own endpoints:
       GET  /api/health  /api/models  /api/schema  /api/examples
       GET  /api/history /api/history/favorites
       POST /api/ask  or  /api/ask/stream  (Server-Sent Events)
       POST /api/summarize /api/explain /api/followups
       POST /api/history/<id>/favorite  /api/history/clear
   ========================================================================== */

/* ---------------------------------------------------------------- state */
const state = {
    model: null,
    conversation: [],     // previous turns: [{question, sql}]  -> multi-turn
    busy: false,
    schema: [],
    history: [],
    favorites: [],
};

const $ = (id) => document.getElementById(id);
const chatScroll = $("chat-scroll");

/* ================================================================ boot */
window.addEventListener("DOMContentLoaded", () => {
    applyStoredTheme();
    wireEvents();
    checkHealth();
    loadModels();
    loadDemoQuestions();
    loadSchema();
    loadHistory();
    loadFavorites();
    fillAbout();
    autoGrow($("question"));
});

function wireEvents() {
    $("ask-btn").addEventListener("click", () => ask($("question").value));
    $("question").addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            ask($("question").value);
        }
    });
    $("question").addEventListener("input", () => autoGrow($("question")));

    $("theme-toggle").addEventListener("click", toggleTheme);
    $("sidebar-toggle").addEventListener("click", () => $("sidebar").classList.toggle("collapsed"));
    $("new-chat").addEventListener("click", newConversation);
    $("clear-history").addEventListener("click", clearHistory);
    $("model-select").addEventListener("change", (e) => {
        state.model = e.target.value;
        toast("Model set to " + state.model);
    });
    $("mic-btn").addEventListener("click", startVoice);

    document.querySelectorAll(".side-tab").forEach((tab) => {
        tab.addEventListener("click", () => switchTab(tab.dataset.tab));
    });
}

/* ============================================================== health */
async function checkHealth() {
    try {
        const r = await fetch("/api/health");
        const d = await r.json();
        setChip("status-ollama", d.ollama_running, d.ollama_running ? "Ollama online" : "Ollama offline");
        setChip("status-db", d.database_ready, d.database_ready ? "Database ready" : "No database");
        $("status-embed").className = "chip " + (d.embeddings_ready ? "chip-ok" : "chip-warn");
        $("status-embed").innerHTML = `<i class="dot"></i> RAG: ${d.embedding_backend || "?"}`;
        $("status-embed").title =
            (d.embeddings_ready ? "Ollama embedding model active" :
             "Using the built-in TF-IDF fallback. Run: ollama pull nomic-embed-text");
    } catch (e) {
        setChip("status-ollama", false, "Server error");
        setChip("status-db", false, "Server error");
    }
}

function setChip(id, ok, text) {
    const el = $(id);
    el.className = "chip " + (ok ? "chip-ok" : "chip-bad");
    el.innerHTML = `<i class="dot"></i> ${text}`;
}

async function loadModels() {
    try {
        const d = await (await fetch("/api/models")).json();
        const sel = $("model-select");
        sel.innerHTML = "";
        (d.installed || []).forEach((m) => {
            const o = document.createElement("option");
            o.value = m; o.textContent = m;
            sel.appendChild(o);
        });
        state.model = d.default || (d.installed || [])[0] || null;
        if (state.model) sel.value = state.model;
        if (!d.installed || !d.installed.length) {
            const o = document.createElement("option");
            o.textContent = "(no models - run ollama pull llama3.2)";
            sel.appendChild(o);
        }
    } catch (e) { /* status chip already covers this */ }
}

/* ==================================================== demo questions */
async function loadDemoQuestions() {
    try {
        const d = await (await fetch("/api/examples")).json();
        const grid = $("demo-grid");
        grid.innerHTML = "";
        (d.examples || []).forEach((q) => {
            const b = document.createElement("button");
            b.className = "demo-btn";
            b.textContent = q;
            b.addEventListener("click", () => ask(q));
            grid.appendChild(b);
        });
    } catch (e) {}
}

/* ==================================================== schema explorer */
async function loadSchema() {
    try {
        const d = await (await fetch("/api/schema")).json();
        state.schema = d.tables || [];
        const tree = $("schema-tree");
        tree.innerHTML = "";
        state.schema.forEach((t) => {
            const box = document.createElement("div");
            box.className = "tbl";

            const head = document.createElement("div");
            head.className = "tbl-head";
            head.innerHTML = `<span>${t.name}</span><span class="tbl-count">${
                Number(t.row_count).toLocaleString()} rows</span>`;

            const body = document.createElement("div");
            body.className = "tbl-body hidden";
            body.innerHTML = `
                ${t.description ? `<p class="tbl-desc">${escapeHtml(t.description)}</p>` : ""}
                ${t.columns.map((c) => `<div class="col-line"><b>${c.name}</b>
                    <span class="col-type">${c.type}</span> - ${escapeHtml(c.description || "")}</div>`).join("")}
                ${sampleTableHtml(t)}`;

            head.addEventListener("click", () => body.classList.toggle("hidden"));
            box.appendChild(head);
            box.appendChild(body);
            tree.appendChild(box);
        });
    } catch (e) {}
}

function sampleTableHtml(t) {
    if (!t.sample_columns || !t.sample_columns.length || !t.sample_rows.length) return "";
    const head = t.sample_columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("");
    const rows = t.sample_rows.map((r) =>
        `<tr>${r.map((v) => `<td>${v === null ? "NULL" : escapeHtml(String(v))}</td>`).join("")}</tr>`).join("");
    return `<table class="sample-tbl"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`;
}

/* ==================================================== history/favorites */
async function loadHistory() {
    try {
        const d = await (await fetch("/api/history?limit=40")).json();
        state.history = d.history || [];
        renderList("history-list", state.history, "No questions asked yet.");
    } catch (e) {}
}

async function loadFavorites() {
    try {
        const d = await (await fetch("/api/history/favorites")).json();
        state.favorites = d.history || [];
        renderList("favorites-list", state.favorites, "No favorites yet. Star an answer to keep it here.");
    } catch (e) {}
}

function renderList(containerId, items, emptyText) {
    const box = $(containerId);
    box.innerHTML = "";
    if (!items.length) {
        box.innerHTML = `<p class="empty">${emptyText}</p>`;
        return;
    }
    items.forEach((it) => {
        const el = document.createElement("div");
        el.className = "item";
        const when = it.timestamp ? String(it.timestamp) : "";
        el.innerHTML = `<div>${escapeHtml(it.question || "")}</div>
            <div class="meta">${it.success ? "OK" : "failed"} - ${it.row_count || 0} rows - ${escapeHtml(when)}</div>`;
        el.title = "Click to re-run this question";
        el.addEventListener("click", () => ask(it.question));
        box.appendChild(el);
    });
}

async function clearHistory() {
    await fetch("/api/history/clear", { method: "POST" });
    toast("History cleared");
    loadHistory();
    loadFavorites();
}

/* ============================================================== tabs */
function switchTab(name) {
    document.querySelectorAll(".side-tab").forEach((t) =>
        t.classList.toggle("active", t.dataset.tab === name));
    document.querySelectorAll(".side-panel").forEach((p) =>
        p.classList.add("hidden"));
    $("panel-" + name).classList.remove("hidden");
    if (name === "history") loadHistory();
    if (name === "favorites") loadFavorites();
}

/* ============================================================= theme */
function applyStoredTheme() {
    const saved = localStorage.getItem("t2sql-theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    $("theme-icon").textContent = saved === "dark" ? "Dark" : "Light";
}

function toggleTheme() {
    const now = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", now);
    localStorage.setItem("t2sql-theme", now);
    $("theme-icon").textContent = now === "dark" ? "Dark" : "Light";
    toast(now === "dark" ? "Dark mode" : "Light mode");
}

/* ============================================================ asking */
async function ask(rawQuestion) {
    const question = (rawQuestion || "").trim();
    if (!question) { toast("Type a question first"); return; }
    if (state.busy) { toast("Please wait for the current answer"); return; }

    state.busy = true;
    setAskDisabled(true);
    $("welcome").classList.add("hidden");
    $("question").value = "";

    appendUserMessage(question);
    const answerEl = appendBotMessage();
    scrollToBottom();

    // Show the "thinking" overlay only for the slower non-streaming path.
    const useStream = $("opt-stream").checked;
    if (!useStream) showOverlay("Writing SQL with " + (state.model || "the model") + "...");

    const payload = {
        question,
        model: state.model,
        use_rag: $("opt-rag").checked,
        use_fewshot: $("opt-fewshot").checked,
        use_self_correction: $("opt-selfcorr").checked,
        check_ambiguity: $("opt-ambiguity").checked,
        use_cache: $("opt-cache").checked,
        conversation: state.conversation.slice(-3),
    };

    try {
        if (useStream) await askStreaming(payload, answerEl);
        else await askPlain(payload, answerEl);
    } catch (e) {
        renderError(answerEl, { stage: "network",
            error: "Could not reach the local server. Is it still running?" });
    } finally {
        hideOverlay();
        state.busy = false;
        setAskDisabled(false);
        scrollToBottom();
        loadHistory();
    }
}

/* --- non-streaming: one POST, then render ----------------------------- */
async function askPlain(payload, answerEl) {
    const res = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.success) finishAnswer(answerEl, data);
    else renderError(answerEl, data);
}

/* --- streaming: Server-Sent Events ----------------------------------- */
async function askStreaming(payload, answerEl) {
    const res = await fetch("/api/ask/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
    });

    if (!res.ok || !res.body) {         // fall back silently
        return askPlain(payload, answerEl);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalData = null;

    while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const chunks = buffer.split("\n\n");
        buffer = chunks.pop();
        for (const chunk of chunks) {
            const line = chunk.split("\n").find((l) => l.startsWith("data:"));
            if (!line) continue;
            let ev;
            try { ev = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }

            if (ev.type === "stage") setStage(answerEl, ev.stage);
            else if (ev.type === "context") showContext(answerEl, ev);
            else if (ev.type === "token") appendToken(answerEl, ev.text);
            else if (ev.type === "sql") setFinalSql(answerEl, ev.sql);
            else if (ev.type === "result") finalData = ev;
            else if (ev.type === "error") { renderError(answerEl, ev); return; }
        }
        scrollToBottom();
    }

    if (finalData) finishAnswer(answerEl, finalData);
    else if (!answerEl.querySelector(".err-card")) {
        renderError(answerEl, { stage: "internal",
            error: "The answer did not finish. Please try again." });
    }
}

/* ================================================== message scaffolding */
function appendUserMessage(text) {
    const el = document.createElement("div");
    el.className = "msg msg-user";
    el.innerHTML = `<div class="bubble">${escapeHtml(text)}</div>`;
    chatScroll.appendChild(el);
    return el;
}

function appendBotMessage() {
    const wrap = document.createElement("div");
    wrap.className = "msg msg-bot";
    wrap.innerHTML = `
        <div class="card">
            <div class="progress-steps"></div>
            <div class="answer-body"></div>
        </div>`;
    chatScroll.appendChild(wrap);
    return wrap.querySelector(".answer-body");
}

const STAGE_LABELS = {
    ambiguity: "Checking the question",
    retrieval: "Searching the schema",
    generation: "Writing SQL",
    execution: "Running the query",
};

function setStage(answerEl, stage) {
    const steps = answerEl.closest(".card").querySelector(".progress-steps");
    const order = ["ambiguity", "retrieval", "generation", "execution"];
    const idx = order.indexOf(stage);

    // Build the step pills once.
    if (!steps.children.length) {
        steps.innerHTML = order.map((s) =>
            `<span class="step" data-stage="${s}">${STAGE_LABELS[s]}</span>`).join("");
    }
    steps.querySelectorAll(".step").forEach((el) => {
        const i = order.indexOf(el.dataset.stage);
        if (i < idx) el.className = "step done";
        else if (i === idx) el.className = "step active";
    });
}

/** Mark every pipeline step as finished. */
function completeSteps(answerEl) {
    const steps = answerEl.closest(".card") &&
                  answerEl.closest(".card").querySelector(".progress-steps");
    if (!steps) return;
    steps.querySelectorAll(".step").forEach((el) => (el.className = "step done"));
}

function showContext(answerEl, ev) {
    const box = document.createElement("div");
    box.className = "ctx-row meta-row";
    box.innerHTML = (ev.tables || []).map((t) =>
        `<span class="meta-chip tbl">${escapeHtml(t)}</span>`).join("");
    if (ev.cached) box.innerHTML += `<span class="meta-chip">from cache</span>`;
    answerEl.appendChild(box);
}

function appendToken(answerEl, text) {
    let pre = answerEl.querySelector(".live-sql");
    if (!pre) {
        const sec = document.createElement("div");
        sec.className = "sec";
        sec.innerHTML = `<div class="sec-title">Generated SQL</div>
            <pre class="sql-block live-sql"></pre>`;
        answerEl.appendChild(sec);
        pre = sec.querySelector(".live-sql");
    }
    pre.textContent += text;      // plain text while typing (fast)
}

function setFinalSql(answerEl, sql) {
    const pre = answerEl.querySelector(".live-sql");
    if (pre) {
        pre.innerHTML = highlightSql(sql);
        pre.classList.remove("live-sql");
    }
}

/* ==================================================== final rendering */
function finishAnswer(answerEl, d) {
    answerEl.innerHTML = "";      // replace the streaming scaffolding
    completeSteps(answerEl);

    // Remember the turn so follow-ups have context.
    state.conversation.push({ question: d.question, sql: d.sql });
    if (state.conversation.length > 6) state.conversation.shift();

    answerEl.appendChild(buildSqlSection(d));
    answerEl.appendChild(buildMetaSection(d));
    answerEl.appendChild(buildSummarySection());

    const tableSec = buildTableSection(d);
    if (tableSec) answerEl.appendChild(tableSec);

    const chartSec = buildChartSection(d);
    if (chartSec) answerEl.appendChild(chartSec);

    answerEl.appendChild(buildExplainSection());
    answerEl.appendChild(buildFollowupSection());

    // Lazy extras - these run AFTER the table is already visible.
    loadSummary(answerEl, d);
    loadExplanation(answerEl, d);
    loadFollowups(answerEl, d);
}

function buildSqlSection(d) {
    const sec = document.createElement("div");
    sec.className = "sec";
    sec.innerHTML = `
        <div class="sec-title"><span>Generated SQL</span>
            <button class="copy-btn">Copy</button></div>
        <pre class="sql-block">${highlightSql(d.sql)}</pre>`;
    sec.querySelector(".copy-btn").addEventListener("click", () => {
        copyText(d.sql);
        sec.querySelector(".copy-btn").textContent = "Copied";
        setTimeout(() => (sec.querySelector(".copy-btn").textContent = "Copy"), 1200);
    });
    return sec;
}

function buildMetaSection(d) {
    const sec = document.createElement("div");
    const lat = d.latency || {};
    const stats = d.llm_stats || {};

    const chips = [];
    chips.push(`<span class="meta-chip"><b>${d.row_count}</b> rows${d.truncated ? " (limited)" : ""}</span>`);
    (d.retrieved_tables || []).forEach((t) =>
        chips.push(`<span class="meta-chip tbl">${escapeHtml(t)}</span>`));
    chips.push(`<span class="meta-chip">retrieval <b>${fmtMs(lat.retrieval_ms)}</b></span>`);
    chips.push(`<span class="meta-chip">generation <b>${fmtMs(lat.generation_ms)}</b></span>`);
    chips.push(`<span class="meta-chip">execution <b>${fmtMs(lat.execution_ms)}</b></span>`);
    chips.push(`<span class="meta-chip">total <b>${fmtMs(lat.total_ms)}</b></span>`);
    if (d.cached) chips.push(`<span class="meta-chip">cache hit</span>`);
    if (d.repairs_used) chips.push(`<span class="meta-chip">self-corrected x${d.repairs_used}</span>`);
    if (d.assumptions) chips.push(`<span class="meta-chip">assumed: ${escapeHtml(d.assumptions)}</span>`);
    if (stats.prompt_tokens) chips.push(
        `<span class="meta-chip">prompt <b>${stats.prompt_tokens}</b> tok @ ${stats.prompt_tokens_per_s} tok/s</span>`);
    if (stats.eval_count) chips.push(
        `<span class="meta-chip">output <b>${stats.eval_count}</b> tok @ ${stats.output_tokens_per_s} tok/s</span>`);
    chips.push(`<span class="meta-chip">${escapeHtml(d.model || "")}</span>`);
    chips.push(`<span class="meta-chip">prompt ${escapeHtml(d.prompt_version || "")}</span>`);

    sec.className = "sec";
    sec.innerHTML = `<div class="meta-row">${chips.join("")}</div>`;
    return sec;
}

function buildSummarySection() {
    const sec = document.createElement("div");
    sec.className = "sec";
    sec.innerHTML = `<div class="sec-title">Plain-English answer</div>
        <p class="answer-text lazy-summary"><span class="lazy-loading">Writing a short answer...</span></p>`;
    return sec;
}

function buildExplainSection() {
    const sec = document.createElement("div");
    sec.className = "sec";
    sec.innerHTML = `<div class="sec-title">How this SQL works</div>
        <p class="muted lazy-explain"><span class="lazy-loading">Preparing the explanation...</span></p>`;
    return sec;
}

function buildFollowupSection() {
    const sec = document.createElement("div");
    sec.className = "sec";
    sec.innerHTML = `<div class="sec-title">Suggested follow-ups</div>
        <div class="followups lazy-followups"><span class="lazy-loading">Thinking of next questions...</span></div>`;
    return sec;
}

/* ====================================================== results table */
function buildTableSection(d) {
    if (!d.columns || !d.columns.length) return null;

    const sec = document.createElement("div");
    sec.className = "sec";
    sec.innerHTML = `
        <div class="sec-title">
            <span>Query results</span>
            <span class="table-tools">
                <button class="mini-btn csv-btn">Export CSV</button>
                <button class="mini-btn star-btn">${d.id ? "Star" : ""}</button>
            </span>
        </div>
        <div class="table-wrap"></div>
        <div class="pager"></div>`;

    const wrap = sec.querySelector(".table-wrap");
    const pager = sec.querySelector(".pager");

    const view = {
        columns: d.columns,
        rows: d.rows.slice(),
        sortIdx: null,
        sortAsc: true,
        page: 0,
        pageSize: 25,
    };

    const redraw = () => renderTable(wrap, pager, view, redraw);
    redraw();

    // CSV export uses ALL rows, not just the visible page.
    sec.querySelector(".csv-btn").addEventListener("click", () => {
        downloadCsv(d.columns, view.rows, d.question);
    });

    // Star / favourite
    const starBtn = sec.querySelector(".star-btn");
    if (d.id) {
        starBtn.textContent = "Star";
        starBtn.addEventListener("click", async () => {
            const r = await fetch(`/api/history/${d.id}/favorite`, { method: "POST" });
            const j = await r.json();
            starBtn.textContent = j.favorite ? "Starred" : "Star";
            toast(j.favorite ? "Added to favorites" : "Removed from favorites");
            loadFavorites();
        });
    } else {
        starBtn.classList.add("hidden");
    }
    return sec;
}

function renderTable(wrap, pager, view, redraw) {
    const { columns, rows, pageSize } = view;
    const total = rows.length;
    const pages = Math.max(1, Math.ceil(total / pageSize));
    if (view.page >= pages) view.page = pages - 1;
    const start = view.page * pageSize;
    const visible = rows.slice(start, start + pageSize);

    const head = columns.map((c, i) => {
        const arrow = view.sortIdx === i ? (view.sortAsc ? " ▲" : " ▼") : "";
        return `<th data-i="${i}">${escapeHtml(c)}${arrow}</th>`;
    }).join("");

    const body = visible.length
        ? visible.map((r) => "<tr>" + r.map((v) =>
            v === null
                ? `<td class="null-cell">NULL</td>`
                : (typeof v === "number"
                    ? `<td class="num-cell">${formatNumber(v)}</td>`
                    : `<td>${escapeHtml(String(v))}</td>`)).join("") + "</tr>").join("")
        : `<tr><td colspan="${columns.length}">No rows returned.</td></tr>`;

    wrap.innerHTML = `<table class="results"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;

    wrap.querySelectorAll("th").forEach((th) => {
        th.addEventListener("click", () => {
            const i = Number(th.dataset.i);
            if (view.sortIdx === i) view.sortAsc = !view.sortAsc;
            else { view.sortIdx = i; view.sortAsc = true; }
            sortRows(view);
            redraw();
        });
    });

    pager.innerHTML = "";
    if (pages > 1) {
        const prev = document.createElement("button");
        prev.textContent = "Prev";
        prev.disabled = view.page === 0;
        prev.addEventListener("click", () => { view.page--; redraw(); });

        const next = document.createElement("button");
        next.textContent = "Next";
        next.disabled = view.page >= pages - 1;
        next.addEventListener("click", () => { view.page++; redraw(); });

        const info = document.createElement("span");
        info.textContent = `Page ${view.page + 1} of ${pages} (${total} rows)`;

        pager.appendChild(prev);
        pager.appendChild(info);
        pager.appendChild(next);
    }
}

function sortRows(view) {
    const i = view.sortIdx;
    if (i === null) return;
    const dir = view.sortAsc ? 1 : -1;
    view.rows.sort((a, b) => {
        const x = a[i], y = b[i];
        if (x === null && y === null) return 0;
        if (x === null) return 1;
        if (y === null) return -1;
        if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
        return String(x).localeCompare(String(y), undefined, { numeric: true }) * dir;
    });
    view.page = 0;
}

/* ======================================================== auto chart */
function buildChartSection(d) {
    const plan = detectChart(d.columns, d.rows);
    if (!plan) return null;

    const sec = document.createElement("div");
    sec.className = "sec";
    sec.innerHTML = `
        <div class="sec-title"><span>Chart</span></div>
        <div class="chart-box">
            <div class="chart-head">
                <span>${escapeHtml(plan.labelCol)} vs ${escapeHtml(plan.valueCol)}</span>
                <div class="chart-types"></div>
            </div>
            <div class="chart-canvas-wrap"><canvas></canvas></div>
        </div>`;

    const typesBox = sec.querySelector(".chart-types");
    const canvas = sec.querySelector("canvas");
    let chart = null;

    const draw = (type) => {
        if (chart) chart.destroy();
        typesBox.querySelectorAll("button").forEach((b) =>
            b.classList.toggle("active", b.dataset.type === type));
        chart = new Chart(canvas.getContext("2d"), chartConfig(type, plan));
    };

    plan.types.forEach((t) => {
        const b = document.createElement("button");
        b.textContent = t;
        b.dataset.type = t;
        b.addEventListener("click", () => draw(t));
        typesBox.appendChild(b);
    });

    draw(plan.defaultType);
    return sec;
}

/** Decide whether a result can be charted, and how. */
function detectChart(columns, rows) {
    if (!columns || !rows || rows.length < 2 || rows.length > 60) return null;

    const numeric = [];
    columns.forEach((c, i) => {
        const vals = rows.map((r) => r[i]).filter((v) => v !== null && v !== "");
        if (vals.length >= Math.max(2, rows.length * 0.6) &&
            vals.every((v) => typeof v === "number" || (!isNaN(parseFloat(v)) && isFinite(v)))) {
            numeric.push(i);
        }
    });
    if (!numeric.length) return null;

    let labelIdx = columns.findIndex((c, i) => !numeric.includes(i));
    if (labelIdx === -1) labelIdx = 0;               // all numeric -> use first
    const valueIdx = numeric[numeric.length - 1];    // last numeric = the measure
    if (labelIdx === valueIdx) return null;

    const labels = rows.map((r) => String(r[labelIdx] ?? ""));
    const values = rows.map((r) => Number(r[valueIdx]));

    // Line chart when the labels look like a time series.
    const looksTemporal = labels.every((l) =>
        /^\d{4}$/.test(l) || /^\d{4}-\d{2}/.test(l) ||
        /^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i.test(l));

    const types = ["bar", "line"];
    if (rows.length <= 12 && numeric.length === 1) types.push("pie");

    return {
        labelCol: columns[labelIdx],
        valueCol: columns[valueIdx],
        labels, values, types,
        defaultType: looksTemporal ? "line" : "bar",
    };
}

function chartConfig(type, plan) {
    const css = getComputedStyle(document.documentElement);
    const accent = css.getPropertyValue("--accent").trim() || "#4f8cff";
    const palette = ["#4f8cff", "#7c5cff", "#2ecc8f", "#f0b429", "#ff5c6c",
                     "#43c6db", "#ff9f43", "#a55eea", "#26de81", "#fc5c65"];

    const base = {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
            legend: { display: type === "pie", labels: { color: css.getPropertyValue("--text-dim").trim() } },
        },
        scales: type === "pie" ? {} : {
            x: { ticks: { color: css.getPropertyValue("--text-dim").trim(), maxRotation: 45 },
                 grid: { color: "rgba(128,128,128,.15)" } },
            y: { ticks: { color: css.getPropertyValue("--text-dim").trim() },
                 grid: { color: "rgba(128,128,128,.15)" } },
        },
    };

    return {
        type,
        data: {
            labels: plan.labels,
            datasets: [{
                label: plan.valueCol,
                data: plan.values,
                backgroundColor: type === "pie" ? palette : accent + "cc",
                borderColor: type === "line" ? accent : palette,
                borderWidth: type === "line" ? 2 : 1,
                fill: false,
                tension: 0.3,
            }],
        },
        options: base,
    };
}

/* ======================================================== lazy loads */
async function loadSummary(answerEl, d) {
    const el = answerEl.querySelector(".lazy-summary");
    if (!el) return;
    try {
        const r = await fetch("/api/summarize", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                question: d.question,
                columns: d.columns,
                rows: d.rows.slice(0, 20),
                model: state.model,
            }),
        });
        const j = await r.json();
        el.innerHTML = escapeHtml(j.summary || "").replace(/\n/g, "<br>");
    } catch (e) {
        el.innerHTML = `<span class="lazy-loading">Summary unavailable.</span>`;
    }
}

async function loadExplanation(answerEl, d) {
    const el = answerEl.querySelector(".lazy-explain");
    if (!el) return;
    try {
        const r = await fetch("/api/explain", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ sql: d.sql, model: state.model }),
        });
        const j = await r.json();
        el.innerHTML = escapeHtml(j.explanation || "").replace(/\n/g, "<br>");
    } catch (e) {
        el.innerHTML = `<span class="lazy-loading">Explanation unavailable.</span>`;
    }
}

async function loadFollowups(answerEl, d) {
    const box = answerEl.querySelector(".lazy-followups");
    if (!box) return;
    try {
        const r = await fetch("/api/followups", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question: d.question, columns: d.columns, model: state.model }),
        });
        const j = await r.json();
        const qs = j.questions || [];
        if (!qs.length) { box.innerHTML = ""; box.closest(".sec").classList.add("hidden"); return; }
        box.innerHTML = "";
        qs.forEach((q) => {
            const b = document.createElement("button");
            b.className = "followup-btn";
            b.textContent = q;
            b.addEventListener("click", () => ask(q));
            box.appendChild(b);
        });
    } catch (e) { box.innerHTML = ""; }
}

/* ========================================================== errors */
const ERROR_TITLES = {
    input: "Nothing to ask",
    clarification: "The question needs one more detail",
    cannot_answer: "Not answerable from this database",
    validation: "Blocked by the SQL safety check",
    generation: "The model could not write SQL",
    execution: "The query failed to run",
    network: "Connection problem",
    internal: "Something went wrong",
    ollama: "Ollama is not running",
};

function renderError(answerEl, d) {
    answerEl.innerHTML = "";
    const card = document.createElement("div");
    card.className = "err-card";
    card.innerHTML = `<h4>${ERROR_TITLES[d.stage] || "Error"}</h4>
        <p>${escapeHtml(d.error || "Unknown error")}</p>
        ${d.sql ? `<pre class="sql-block">${highlightSql(d.sql)}</pre>` : ""}`;
    answerEl.appendChild(card);
}

/* ==================================================== small helpers */
function setAskDisabled(busy) {
    $("ask-btn").disabled = busy;
    $("ask-btn-text").textContent = busy ? "Working..." : "Ask";
}

function newConversation() {
    state.conversation = [];
    chatScroll.querySelectorAll(".msg").forEach((m) => m.remove());
    $("welcome").classList.remove("hidden");
    toast("Started a new conversation");
}

function showOverlay(text) { $("overlay-text").textContent = text; $("overlay").classList.remove("hidden"); }
function hideOverlay() { $("overlay").classList.add("hidden"); }

let toastTimer = null;
function toast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 2200);
}

function scrollToBottom() {
    chatScroll.scrollTop = chatScroll.scrollHeight;
}

function autoGrow(ta) {
    ta.style.height = "auto";
    ta.style.height = Math.min(ta.scrollHeight, 140) + "px";
}

function fmtMs(ms) {
    if (ms === undefined || ms === null) return "-";
    return ms >= 1000 ? (ms / 1000).toFixed(2) + "s" : Math.round(ms) + "ms";
}

function formatNumber(n) {
    if (Number.isInteger(n)) return n.toLocaleString();
    return n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function escapeHtml(s) {
    return String(s)
        .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).catch(() => fallbackCopy(text));
    } else {
        fallbackCopy(text);
    }
}

function fallbackCopy(text) {
    const ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (e) {}
    document.body.removeChild(ta);
}

function downloadCsv(columns, rows, question) {
    const esc = (v) => {
        if (v === null || v === undefined) return "";
        const s = String(v);
        return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    const csv = [columns.map(esc).join(",")]
        .concat(rows.map((r) => r.map(esc).join(",")))
        .join("\n");

    const blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const safe = (question || "results").slice(0, 40).replace(/[^a-z0-9]+/gi, "_");
    a.href = url;
    a.download = `sql_results_${safe}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    toast("CSV downloaded");
}

/* ================================================= SQL syntax highlight */
const SQL_KEYWORDS = new Set(("SELECT FROM WHERE JOIN LEFT RIGHT INNER OUTER FULL CROSS ON "
    + "GROUP BY ORDER HAVING LIMIT OFFSET AS AND OR NOT IN IS NULL LIKE BETWEEN DISTINCT "
    + "COUNT SUM AVG MIN MAX ROUND CASE WHEN THEN ELSE END DESC ASC WITH UNION ALL CAST "
    + "COALESCE IFNULL NULLIF EXISTS INSERT UPDATE DELETE DROP CREATE TABLE VIEW INDEX "
    + "STRFTIME DATE DATETIME TOTAL ABS UPPER LOWER SUBSTR LENGTH REPLACE GROUP_CONCAT "
    + "PRAGMA ATTACH DETACH VACUUM").split(" "));

function highlightSql(sql) {
    const re = /('(?:[^']|'')*')|(--[^\n]*)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)|([(),.;*<>=!+\-/%|]+)/g;
    let out = "";
    let last = 0;
    let m;
    while ((m = re.exec(sql)) !== null) {
        out += escapeHtml(sql.slice(last, m.index));
        if (m[1]) out += `<span class="str">${escapeHtml(m[1])}</span>`;
        else if (m[2]) out += `<span class="cmt">${escapeHtml(m[2])}</span>`;
        else if (m[3]) out += `<span class="num">${escapeHtml(m[3])}</span>`;
        else if (m[4]) {
            out += SQL_KEYWORDS.has(m[4].toUpperCase())
                ? `<span class="kw">${escapeHtml(m[4])}</span>`
                : escapeHtml(m[4]);
        } else if (m[5]) out += `<span class="op">${escapeHtml(m[5])}</span>`;
        last = re.lastIndex;
    }
    out += escapeHtml(sql.slice(last));
    return out;
}

/* ========================================================== voice */
function startVoice() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { toast("Voice input is not supported in this browser"); return; }

    const rec = new SR();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;

    const btn = $("mic-btn");
    btn.classList.add("listening");
    btn.textContent = "Listening";
    toast("Speak your question now...");

    rec.onresult = (e) => {
        const text = e.results[0][0].transcript;
        $("question").value = text;
        autoGrow($("question"));
        toast("Heard: " + text);
    };
    rec.onerror = () => toast("Could not hear anything");
    rec.onend = () => { btn.classList.remove("listening"); btn.textContent = "Mic"; };
    rec.start();
}

/* ========================================================== about */
function fillAbout() {
    const items = [
        ["<b>Schema-RAG</b>", "Before the model sees anything, we embed every table and column description and keep only the most relevant tables for the question. Smaller prompt, faster and more accurate answers."],
        ["<b>Few-shot retrieval</b>", "53 verified question/SQL pairs are embedded too. The 3 closest examples are pasted into the prompt so the model copies the right style and joins."],
        ["<b>Self-correction loop</b>", "If the SQL fails to run, the error message and the broken SQL go back to the model for up to 2 repair attempts. Every attempt is logged."],
        ["<b>Ambiguity handling</b>", "Vague questions like 'show best products' are detected and the model states its assumption or asks a clarifying question."],
        ["<b>Multi-turn context</b>", "Follow-ups such as 'now only for Mumbai' are answered using the previous question and SQL as context."],
        ["<b>Result summarisation</b>", "The raw table is turned into a 1-2 sentence plain-English answer, generated lazily so the table appears first."],
        ["<b>SQL explanation</b>", "Each query is explained step by step in plain English for people who do not read SQL."],
        ["<b>Guardrails</b>", "sqlparse checks that the statement is a single SELECT/WITH, blocks comments and dangerous keywords, and the database is opened read-only."],
        ["<b>100% offline</b>", "Everything runs on Ollama on this laptop: no cloud API, no API key, no data leaving the machine."],
    ];
    $("about-list").innerHTML = items.map(([t, d]) => `<li>${t} - ${d}</li>`).join("");
}
