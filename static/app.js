(() => {
  const CATEGORY_LABELS = {
    cyber: "Cybersecurity",
    ai: "AI",
    robotics: "Robotics",
    quantum: "Quantum",
    tech: "Big Tech",
    india_tech: "India Tech",
    research: "Research",
    youtube: "YouTube",
  };

  const VERIFICATION_TEXT = {
    corroborated: "Corroborated",
    single_official: "Official source",
    unverified: "Single source",
  };

  const SEV_ORDER = { green: 1, yellow: 2, red: 3 };
  const SEV_TITLE = { red: "CRITICAL", yellow: "NOTABLE", green: "WATCH" };

  const state = {
    severity: "all",
    category: "all",
    search: "",
    sort: "latest",
    unreadOnly: false,
    corroboratedOnly: false,
    clusters: [],
    activeClusterId: null,
    browserNotifyMin: "yellow",
    eventSource: null,
  };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function timeAgo(iso) {
    if (!iso) return "just now";
    const diff = (Date.now() - new Date(iso).getTime()) / 1000;
    if (!Number.isFinite(diff) || diff < 45) return "just now";
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  }

  function formatHost(url) {
    try {
      return new URL(url).hostname.replace(/^www\./, "");
    } catch {
      return url;
    }
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    if (!res.ok) {
      const txt = await res.text();
      throw new Error(`HTTP ${res.status}: ${txt.slice(0, 120)}`);
    }
    return res.json();
  }

  function renderStats(stats) {
    if (!stats) return;
    $("stat-total").textContent = stats.total_clusters ?? 0;
    $("stat-red").textContent = stats.red ?? 0;
    $("stat-yellow").textContent = stats.yellow ?? 0;
    $("stat-green").textContent = stats.green ?? 0;
    $("stat-unread").textContent = `${stats.unread ?? 0} unread`;
    $("sources-count-badge").textContent = `${stats.sources_healthy ?? 0}/${stats.sources_enabled ?? 0}`;
    $("engine-status").textContent = stats.llm_active ? `LLM · ${stats.llm_active}` : "Zero-key mode";
    if (stats.last_run_at) {
      $("last-sync-label").textContent = `Last poll ${timeAgo(stats.last_run_at)} · ${stats.total_articles ?? 0} articles clustered into ${stats.total_clusters ?? 0} stories`;
    }
    const statusPill = $("stream-status");
    if (stats.is_polling) {
      statusPill.classList.add("polling");
      statusPill.querySelector(".label").textContent = "Scanning feeds…";
    } else {
      statusPill.classList.remove("polling");
      if (statusPill.classList.contains("live")) {
        statusPill.querySelector(".label").textContent = "Live";
      }
    }
  }

  function renderFeed() {
    const container = $("feed-list");
    if (!state.clusters.length) {
      container.innerHTML = `<div class="empty-state"><p>No matching alerts yet. Try clearing a filter or click <strong>Scan Now</strong>.</p></div>`;
      return;
    }

    container.innerHTML = state.clusters
      .map((c) => {
        const cat = CATEGORY_LABELS[c.category] || c.category;
        const verClass =
          c.verification === "corroborated"
            ? "corroborated"
            : c.verification === "single_official"
            ? "official"
            : "unverified";
        const verText =
          c.verification === "corroborated"
            ? `Corroborated · ${c.source_count} sources`
            : VERIFICATION_TEXT[c.verification] || "Single source";
        const firstSource = c.sources && c.sources[0] ? c.sources[0].source_name : "";
        const reason = c.reasons && c.reasons[0] ? c.reasons[0] : "";

        return `
          <article class="alert-row ${c.is_read ? "read" : ""}" data-id="${escapeHtml(c.id)}" tabindex="0" role="button">
            <div class="score-pill ${c.severity}">
              <span class="num">${c.score}</span>
              <span class="lbl">${c.severity}</span>
            </div>
            <div class="alert-main">
              <div class="alert-title-row">
                ${c.is_read ? "" : '<span class="unread-dot" aria-label="Unread"></span>'}
                <h2 class="alert-title" title="${escapeHtml(c.title)}">${escapeHtml(c.title)}</h2>
              </div>
              <div class="alert-meta">
                <span class="tag">${escapeHtml(cat)}</span>
                <span class="tag ${verClass}">${escapeHtml(verText)}</span>
                ${firstSource ? `<span>${escapeHtml(firstSource)}</span>` : ""}
                ${reason ? `<span>· ${escapeHtml(reason)}</span>` : ""}
              </div>
            </div>
            <div class="alert-side">
              <span class="mono">${timeAgo(c.published_at || c.last_updated_at)}</span>
              <span class="alert-cta">${c.summary ? "View summary →" : "Summarize →"}</span>
            </div>
          </article>
        `;
      })
      .join("");

    container.querySelectorAll(".alert-row").forEach((el) => {
      const open = () => openDrawer(el.dataset.id);
      el.addEventListener("click", open);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          open();
        }
      });
    });
  }

  async function loadClusters() {
    const params = new URLSearchParams();
    if (state.severity !== "all") params.set("severity", state.severity);
    if (state.category !== "all") params.set("category", state.category);
    if (state.search.trim()) params.set("search", state.search.trim());
    if (state.unreadOnly) params.set("unread_only", "true");
    if (state.corroboratedOnly) params.set("corroborated_only", "true");
    params.set("sort", state.sort);
    params.set("limit", "100");

    const data = await api(`/api/clusters?${params.toString()}`);
    state.clusters = data.items || [];
    renderFeed();
  }

  async function loadStats() {
    const s = await api("/api/stats");
    renderStats(s);
  }

  function renderDrawerContent(c) {
    const cat = CATEGORY_LABELS[c.category] || c.category;
    const verText =
      c.verification === "corroborated"
        ? `Corroborated (${c.source_count} sources)`
        : c.verification === "single_official"
        ? "Official primary source"
        : "Single source · unverified";

    $("drawer-badges").innerHTML = `
      <span class="sev-badge ${c.severity}"><span class="sev-dot ${c.severity}"></span>${SEV_TITLE[c.severity] || c.severity}</span>
      <span class="tag">${escapeHtml(cat)}</span>
      <span class="tag ${c.verification === "corroborated" ? "corroborated" : c.verification === "single_official" ? "official" : "unverified"}">${escapeHtml(verText)}</span>
    `;
    $("drawer-title").textContent = c.title;
    $("drawer-meta").textContent = `First seen ${timeAgo(c.first_seen_at)} · Published ${timeAgo(c.published_at)} · Triage: ${c.triage_mode}`;
    $("drawer-score-text").textContent = `${c.score} / 100`;
    $("drawer-meter-marker").style.left = `${Math.max(2, Math.min(98, c.score))}%`;

    $("drawer-reasons").innerHTML = (c.reasons || [])
      .map((r) => `<span class="tag">⚑ ${escapeHtml(r)}</span>`)
      .join("");

    $("drawer-open-link").href = c.canonical_url;
    $("drawer-sources-count").textContent = (c.sources || []).length;
    $("drawer-sources-list").innerHTML = (c.sources || [])
      .map(
        (s) => `
          <li class="source-item">
            <div class="source-item-top">
              <span class="source-name">${escapeHtml(s.source_name)}</span>
              <span class="mono-pill small">Trust ${s.source_authority}/10</span>
            </div>
            <a href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(s.title || formatHost(s.url))} ↗</a>
          </li>
        `
      )
      .join("");

    $("btn-fb-up").classList.toggle("active", c.feedback === 1);
    $("btn-fb-down").classList.toggle("active", c.feedback === -1);

    if (c.summary) {
      $("drawer-summary-mode").textContent = c.summary_mode || "grounded";
      const bulletsHtml = (c.summary_bullets || []).length
        ? `<ul>${c.summary_bullets.map((b) => `<li>${escapeHtml(b)}</li>`).join("")}</ul>`
        : "";
      $("drawer-summary-content").innerHTML = `<p>${escapeHtml(c.summary)}</p>${bulletsHtml}`;
    } else {
      $("drawer-summary-mode").textContent = "reading…";
      $("drawer-summary-content").innerHTML = `<div class="inline-loader"><div class="spinner small"></div> Fetching article text &amp; building grounded summary…</div>`;
    }
  }

  async function openDrawer(clusterId, forceRefresh = false) {
    if (!clusterId || clusterId === "test-alert") return;
    state.activeClusterId = clusterId;
    $("drawer-backdrop").classList.remove("hidden");
    $("summary-drawer").classList.remove("hidden");

    const local = state.clusters.find((c) => c.id === clusterId);
    if (local) renderDrawerContent(local);

    try {
      const summarized = await api(`/api/clusters/${clusterId}/summarize?force=${forceRefresh ? "true" : "false"}`, {
        method: "POST",
      });
      // Update in local list
      const idx = state.clusters.findIndex((c) => c.id === clusterId);
      if (idx !== -1) state.clusters[idx] = summarized;
      if (state.activeClusterId === clusterId) renderDrawerContent(summarized);
      renderFeed();
    } catch (e) {
      $("drawer-summary-mode").textContent = "unavailable";
      $("drawer-summary-content").innerHTML = `<p>Could not generate summary: ${escapeHtml(e.message)}</p>`;
    }
  }

  function closeDrawer() {
    state.activeClusterId = null;
    $("drawer-backdrop").classList.add("hidden");
    $("summary-drawer").classList.add("hidden");
  }

  function showToast(cluster, isUpgrade = false) {
    const container = $("toast-container");
    const toast = document.createElement("div");
    toast.className = `toast ${cluster.severity}`;
    toast.innerHTML = `
      <div class="toast-top">
        <span><strong>${SEV_TITLE[cluster.severity] || cluster.severity}</strong> · ${cluster.score}/100 ${isUpgrade ? "· Upgraded" : ""}</span>
        <span>${escapeHtml(CATEGORY_LABELS[cluster.category] || cluster.category)}</span>
      </div>
      <div class="toast-title">${escapeHtml(cluster.title)}</div>
    `;
    toast.addEventListener("click", () => {
      toast.remove();
      openDrawer(cluster.id);
    });
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 9000);
  }

  function maybeBrowserNotify(cluster) {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    if (SEV_ORDER[cluster.severity] < SEV_ORDER[state.browserNotifyMin || "yellow"]) return;
    const prefix = cluster.severity === "red" ? "🔴 CRITICAL" : cluster.severity === "yellow" ? "🟡 NOTABLE" : "🟢 WATCH";
    const n = new Notification(`${prefix}: ${cluster.title.slice(0, 90)}`, {
      body: `${CATEGORY_LABELS[cluster.category] || cluster.category} · Score ${cluster.score}/100 · Click for summary & sources`,
      tag: cluster.id,
    });
    n.onclick = () => {
      window.focus();
      openDrawer(cluster.id);
      n.close();
    };
  }

  function connectSSE() {
    if (state.eventSource) state.eventSource.close();
    const es = new EventSource("/api/events");
    state.eventSource = es;

    es.onopen = () => {
      const pill = $("stream-status");
      pill.classList.add("live");
      pill.classList.remove("error");
      pill.querySelector(".label").textContent = "Live";
    };

    es.onmessage = (ev) => {
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }
      if (msg.type === "connected" || msg.type === "stats_update") {
        renderStats(msg.data);
      } else if (msg.type === "poll_status") {
        const pill = $("stream-status");
        if (msg.data.is_polling) {
          pill.classList.add("polling");
          pill.querySelector(".label").textContent = `Scanning ${msg.data.tier}…`;
        } else {
          pill.classList.remove("polling");
          pill.querySelector(".label").textContent = "Live";
          loadClusters();
          loadStats();
        }
      } else if (msg.type === "cluster_new" || msg.type === "cluster_upgrade") {
        const c = msg.data;
        showToast(c, msg.type === "cluster_upgrade");
        maybeBrowserNotify(c);
        if (!c.is_test) {
          loadClusters();
          loadStats();
        }
      }
    };

    es.onerror = () => {
      const pill = $("stream-status");
      pill.classList.remove("live");
      pill.classList.add("error");
      pill.querySelector(".label").textContent = "Reconnecting…";
    };
  }

  async function openSourcesModal() {
    $("sources-modal").classList.remove("hidden");
    const data = await api("/api/sources");
    const items = data.items || [];
    $("sources-table-wrap").innerHTML = `
      <table class="sources-table">
        <thead>
          <tr>
            <th>On</th>
            <th>Source</th>
            <th>Category</th>
            <th>Tier</th>
            <th>Status</th>
            <th>Items</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          ${items
            .map((s) => {
              const healthy = s.last_error
                ? `<span style="color:var(--red)" title="${escapeHtml(s.last_error)}">Error</span>`
                : s.last_success_at
                ? `<span style="color:var(--green)">Healthy</span>`
                : `<span style="color:var(--text-dim)">Pending</span>`;
              return `
                <tr>
                  <td><input type="checkbox" class="src-toggle" data-id="${escapeHtml(s.id)}" ${s.enabled ? "checked" : ""} /></td>
                  <td>
                    <strong>${escapeHtml(s.name)}</strong>
                    <div style="font-size:11px;color:var(--text-dim)">${escapeHtml(formatHost(s.url))} · Trust ${s.authority}/10</div>
                  </td>
                  <td><span class="tag">${escapeHtml(CATEGORY_LABELS[s.category] || s.category)}</span></td>
                  <td class="mono" style="font-size:11px">${s.tier}</td>
                  <td>${healthy}</td>
                  <td class="mono" style="font-size:11px">${s.items_fetched}</td>
                  <td>${s.is_custom ? `<button class="link-btn src-del" data-id="${escapeHtml(s.id)}" type="button">Remove</button>` : ""}</td>
                </tr>
              `;
            })
            .join("")}
        </tbody>
      </table>
    `;

    $("sources-table-wrap").querySelectorAll(".src-toggle").forEach((chk) => {
      chk.addEventListener("change", async () => {
        await api(`/api/sources/${chk.dataset.id}`, {
          method: "PATCH",
          body: JSON.stringify({ enabled: chk.checked }),
        });
        loadStats();
      });
    });

    $("sources-table-wrap").querySelectorAll(".src-del").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/sources/${btn.dataset.id}`, { method: "DELETE" });
        openSourcesModal();
        loadStats();
      });
    });
  }

  async function openSettingsModal() {
    $("settings-modal").classList.remove("hidden");
    $("settings-save-msg").textContent = "";
    const s = await api("/api/settings");
    $("set-push-min").value = s.push_min_severity || "yellow";
    $("set-ntfy-server").value = s.ntfy_server || "https://ntfy.sh";
    $("set-ntfy-topic").value = s.ntfy_topic || "";
    $("set-tg-token").value = s.telegram_bot_token || "";
    $("set-tg-chat").value = s.telegram_chat_id || "";
    $("set-discord-hook").value = s.discord_webhook_url || "";
    $("set-llm-provider").value = s.llm_provider || "auto";
    state.browserNotifyMin = s.browser_notify_min || "yellow";

    const configured = Object.entries(s.llm_keys || {})
      .filter(([, v]) => v)
      .map(([k]) => k);
    $("llm-keys-status").textContent = configured.length
      ? `Keys detected: ${configured.join(", ")}`
      : "No LLM keys · zero-key active";
  }

  function wireEvents() {
    // Severity cards
    document.querySelectorAll(".sev-card").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".sev-card").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.severity = btn.dataset.severity;
        loadClusters();
      });
    });

    // Category tabs
    document.querySelectorAll(".cat-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".cat-tab").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.category = btn.dataset.category;
        loadClusters();
      });
    });

    let searchTimer;
    $("search-input").addEventListener("input", (e) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.search = e.target.value;
        loadClusters();
      }, 220);
    });

    $("toggle-corroborated").addEventListener("change", (e) => {
      state.corroboratedOnly = e.target.checked;
      loadClusters();
    });
    $("toggle-unread").addEventListener("change", (e) => {
      state.unreadOnly = e.target.checked;
      loadClusters();
    });
    $("sort-select").addEventListener("change", (e) => {
      state.sort = e.target.value;
      loadClusters();
    });

    $("btn-read-all").addEventListener("click", async () => {
      await api("/api/clusters/read-all", { method: "POST" });
      loadClusters();
      loadStats();
    });

    $("btn-scan-now").addEventListener("click", async () => {
      const btn = $("btn-scan-now");
      btn.disabled = true;
      btn.querySelector("span").textContent = "Scanning…";
      try {
        await api("/api/poll?tier=all", { method: "POST" });
        await Promise.all([loadClusters(), loadStats()]);
      } finally {
        btn.disabled = false;
        btn.querySelector("span").textContent = "Scan Now";
      }
    });

    $("btn-browser-notify").addEventListener("click", async () => {
      if (!("Notification" in window)) {
        alert("Browser notifications are not supported in this browser.");
        return;
      }
      const perm = await Notification.requestPermission();
      $("btn-browser-notify").querySelector(".btn-label").textContent = perm === "granted" ? "Alerts On" : "Alerts Blocked";
    });

    $("drawer-close").addEventListener("click", closeDrawer);
    $("drawer-backdrop").addEventListener("click", closeDrawer);
    $("btn-resummarize").addEventListener("click", () => {
      if (state.activeClusterId) openDrawer(state.activeClusterId, true);
    });

    $("btn-fb-up").addEventListener("click", async () => {
      if (!state.activeClusterId) return;
      const updated = await api(`/api/clusters/${state.activeClusterId}/feedback`, {
        method: "POST",
        body: JSON.stringify({ feedback: 1 }),
      });
      renderDrawerContent(updated);
    });
    $("btn-fb-down").addEventListener("click", async () => {
      if (!state.activeClusterId) return;
      const updated = await api(`/api/clusters/${state.activeClusterId}/feedback`, {
        method: "POST",
        body: JSON.stringify({ feedback: -1 }),
      });
      renderDrawerContent(updated);
    });

    $("btn-sources").addEventListener("click", openSourcesModal);
    $("btn-settings").addEventListener("click", openSettingsModal);

    document.querySelectorAll(".modal-close").forEach((b) => {
      b.addEventListener("click", () => $(b.dataset.close).classList.add("hidden"));
    });
    document.querySelectorAll(".modal").forEach((m) => {
      m.addEventListener("click", (e) => {
        if (e.target === m) m.classList.add("hidden");
      });
    });

    $("add-source-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      await api("/api/sources", {
        method: "POST",
        body: JSON.stringify({
          name: $("new-src-name").value,
          url: $("new-src-url").value,
          category: $("new-src-category").value,
          tier: $("new-src-tier").value,
        }),
      });
      $("new-src-name").value = "";
      $("new-src-url").value = "";
      openSourcesModal();
      loadStats();
    });

    $("settings-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          push_min_severity: $("set-push-min").value,
          ntfy_server: $("set-ntfy-server").value,
          ntfy_topic: $("set-ntfy-topic").value,
          telegram_bot_token: $("set-tg-token").value,
          telegram_chat_id: $("set-tg-chat").value,
          discord_webhook_url: $("set-discord-hook").value,
          llm_provider: $("set-llm-provider").value,
        }),
      });
      $("settings-save-msg").textContent = "Saved!";
      loadStats();
    });

    document.querySelectorAll(".btn-test").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const ch = btn.dataset.channel;
        const orig = btn.textContent;
        btn.textContent = "Sending…";
        try {
          // Auto-save current form values first so users never hit Failed (not_configured)
          if (ch !== "web") {
            await api("/api/settings", {
              method: "PUT",
              body: JSON.stringify({
                push_min_severity: $("set-push-min").value,
                ntfy_server: $("set-ntfy-server").value,
                ntfy_topic: $("set-ntfy-topic").value,
                telegram_bot_token: $("set-tg-token").value,
                telegram_chat_id: $("set-tg-chat").value,
                discord_webhook_url: $("set-discord-hook").value,
                llm_provider: $("set-llm-provider").value,
              }),
            });
            $("settings-save-msg").textContent = "Saved!";
          }
          const r = await api("/api/notify/test", {
            method: "POST",
            body: JSON.stringify({ channel: ch }),
          });
          btn.textContent = r.ok ? "Sent ✓" : `Failed (${r.detail})`;
          setTimeout(() => (btn.textContent = orig), r.ok ? 2800 : 6000);
        } catch (err) {
          btn.textContent = `Error: ${err.message.slice(0, 40)}`;
          setTimeout(() => (btn.textContent = orig), 6000);
        }
      });
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeDrawer();
        $("sources-modal").classList.add("hidden");
        $("settings-modal").classList.add("hidden");
      }
    });
  }

  async function init() {
    wireEvents();
    if ("Notification" in window && Notification.permission === "granted") {
      $("btn-browser-notify").querySelector(".btn-label").textContent = "Alerts On";
    }
    connectSSE();
    await Promise.all([loadStats(), loadClusters()]);

    // Support direct click-back link from ntfy / Discord: /?story=<id>
    const urlParams = new URLSearchParams(window.location.search);
    const storyId = urlParams.get("story");
    if (storyId) openDrawer(storyId);

    // Gentle fallback refresh for relative timestamps
    setInterval(() => {
      if (state.clusters.length) renderFeed();
    }, 60000);
  }

  init();
})();
