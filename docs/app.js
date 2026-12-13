(() => {
  "use strict";

  const DEFAULT_REPO = "rpavia1/catalogo-star-wars";
  const READ_STATUS_REPO_PATH = "docs/read_status.json";

  const LS_GH_CONFIG = "sw_tablet_github_config";
  const LS_READ_OVERRIDES = "sw_tablet_read_overrides";
  const LS_VIEW_MODE = "sw_tablet_view_mode";
  const LS_SHOW_THUMBS = "sw_tablet_show_thumbs";

  const numberFmt = new Intl.NumberFormat("es-ES");

  const ERA_SVG_ICONS = {
    "era-high-republic":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 1.5l1.6 4.4 4.4 1.6-4.4 1.6L8 13.5l-1.6-4.4L2 7.5l4.4-1.6L8 1.5Z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/></svg>',
    "era-fall-republic":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-width="1.3"/><circle cx="8" cy="8" r="2" stroke="currentColor" stroke-width="1.2"/><path d="M8 2.5v3.5M8 10v3.5M2.5 8H6M10 8h3.5M4.1 4.1l2.4 2.4M9.5 9.5l2.4 2.4M11.9 4.1L9.5 6.5M6.5 9.5l-2.4 2.4" stroke="currentColor" stroke-width="1.1"/></svg>',
    "era-imperial":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><polygon points="8,1.8 13.4,4.9 13.4,11.1 8,14.2 2.6,11.1 2.6,4.9" stroke="currentColor" stroke-width="1.35"/><circle cx="8" cy="8" r="2.1" stroke="currentColor" stroke-width="1.2"/><path d="M8 2v3.8M8 10.2V14M2.8 5l3.3 1.9M9.9 9.1l3.3 1.9M13.2 5L9.9 6.9M6.1 9.1L2.8 11" stroke="currentColor" stroke-width="1.15"/></svg>',
    "era-new-republic":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 2.2L9.4 6l-1.4 1.2L6.6 6 8 2.2ZM4.2 4.5C2.8 6.4 3 9.7 5.2 11.7c.9.8 1.9 1.3 2.8 1.6.9-.3 1.9-.8 2.8-1.6 2.2-2 2.4-5.3 1-7.2-.2 2.3-1.4 4-3.8 4.4-2.4-.4-3.6-2.1-3.8-4.4Z" stroke="currentColor" stroke-width="1.25" stroke-linejoin="round"/></svg>',
  };

  const TYPE_SVG_ICONS = {
    comic:
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><rect x="2.2" y="2.2" width="11.6" height="11.6" rx="1.6" stroke="currentColor" stroke-width="1.3"/><path d="M8 2.4v11.2M2.4 8h5.6" stroke="currentColor" stroke-width="1.2"/></svg>',
    novel:
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.2 2.8h8.2A1.4 1.4 0 0 1 12.8 4.2v9a.8.8 0 0 1-.8.8H4.2A1.4 1.4 0 0 1 2.8 12.6V3.2a.4.4 0 0 1 .4-.4Z" stroke="currentColor" stroke-width="1.3"/><path d="M5.4 2.8v11.2M7.5 6h3.2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
    "junior-novel":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M2.2 3.8c1.9-.6 4.1-.4 5.8.7 1.7-1.1 3.9-1.3 5.8-.7v8.7c-1.9-.6-4.1-.4-5.8.7-1.7-1.1-3.9-1.3-5.8-.7V3.8Z" stroke="currentColor" stroke-width="1.25" stroke-linejoin="round"/><path d="M8 4.5v8.7" stroke="currentColor" stroke-width="1.2"/></svg>',
    audiobook:
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3 9.2V8a5 5 0 0 1 10 0v1.2" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/><rect x="2" y="8.8" width="2.6" height="4.2" rx="1" stroke="currentColor" stroke-width="1.25"/><rect x="11.4" y="8.8" width="2.6" height="4.2" rx="1" stroke="currentColor" stroke-width="1.25"/></svg>',
    television:
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><rect x="2" y="3.2" width="12" height="8.4" rx="1.4" stroke="currentColor" stroke-width="1.3"/><path d="M5.5 13.5h5M8 11.6v1.9" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>',
    film:
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><rect x="2" y="3" width="12" height="10" rx="1.4" stroke="currentColor" stroke-width="1.3"/><path d="M5 3v10M11 3v10M2 6.3h3M2 9.7h3M11 6.3h3M11 9.7h3" stroke="currentColor" stroke-width="1.15"/></svg>',
    "short-story":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 2.2h6l2.5 2.5V13.8H4V2.2Z" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><path d="M6 7.4h4.5M6 10h3.5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
    videogame:
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.2" stroke="currentColor" stroke-width="1.3"/><circle cx="8" cy="8" r="1.6" stroke="currentColor" stroke-width="1.2"/><path d="M8 1.8v2.2M8 12v2.2M1.8 8H4M12 8h2.2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  };

  const ICON_CHECK =
    '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M4.5 10.5l3.5 3.5 7.5-8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  // --- State ---
  const state = {
    allItems: [],
    itemsById: new Map(),
    eraOrder: [],
    filteredItems: [],
    q: "",
    era: "",
    item_type: "",
    source: "",
    read_status: "all",
    include_inaccessible: false,
    sort: "chronology",
    page: 1,
    page_size: 100,
    viewMode: loadInitialViewMode(),
    showThumbs: loadInitialShowThumbs(),
    // Read-status sync state
    github: loadGitHubConfig(),
    remoteReadMap: {}, // { "<id>": { read: bool, updated_at: ISO } }
    localOverrides: loadLocalOverrides(), // { "<id>": { read: bool, updated_at: ISO, synced: bool } }
    syncStatus: "idle", // idle | synced | saving | pending
    syncInFlight: false,
    syncQueuedAgain: false,
  };

  let searchTimer = null;
  let pushTimer = null;

  // --- DOM Elements ---
  const elSearch = document.getElementById("filter-search");
  const elClearSearch = document.getElementById("btn-clear-search");
  const elEra = document.getElementById("filter-era");
  const elType = document.getElementById("filter-type");
  const elSource = document.getElementById("filter-source");
  const elReadStatus = document.getElementById("filter-read-status");
  const elSort = document.getElementById("filter-sort");
  const elToggleInaccessible = document.getElementById("toggle-inaccessible");
  const elToggleThumbs = document.getElementById("toggle-thumbs");
  const elToggleThumbsWrap = document.getElementById("toggle-thumbs-wrap");
  const elCountInaccessible = document.getElementById("count-inaccessible");
  const elResetFilters = document.getElementById("btn-reset-filters");
  const elResultsCounter = document.getElementById("results-counter");
  const elPageSize = document.getElementById("select-page-size");

  const elBtnViewTable = document.getElementById("btn-view-table");
  const elBtnViewGrid = document.getElementById("btn-view-grid");
  const elTableViewWrap = document.getElementById("table-view-wrap");
  const elGridViewWrap = document.getElementById("grid-view-wrap");
  const elTbody = document.getElementById("catalog-tbody");
  const elCatalogGrid = document.getElementById("catalog-grid");

  const elPaginationInfo = document.getElementById("pagination-info");
  const elPageIndicator = document.getElementById("page-indicator");
  const elFirstPage = document.getElementById("btn-first-page");
  const elPrevPage = document.getElementById("btn-prev-page");
  const elNextPage = document.getElementById("btn-next-page");
  const elLastPage = document.getElementById("btn-last-page");

  const elSyncStatusPill = document.getElementById("sync-status-pill");
  const elGitHubSyncDot = document.getElementById("github-sync-dot");
  const elBtnOpenGitHubSync = document.getElementById("btn-open-github-sync");

  // GitHub Sync Modal
  const elGitHubModal = document.getElementById("github-sync-modal");
  const elGitHubForm = document.getElementById("github-sync-form");
  const elGitHubModalStatus = document.getElementById("github-modal-status");
  const elInputGhRepo = document.getElementById("input-gh-repo");
  const elInputGhToken = document.getElementById("input-gh-token");
  const elGitHubModalError = document.getElementById("github-modal-error");
  const elBtnCloseGitHubModal = document.getElementById("btn-close-github-modal");
  const elBtnCancelGitHubModal = document.getElementById("btn-cancel-github-modal");
  const elBtnClearGhToken = document.getElementById("btn-clear-gh-token");
  const elBtnSyncGhNow = document.getElementById("btn-sync-gh-now");
  const elBtnSaveGhConfig = document.getElementById("btn-save-gh-config");

  const elToastContainer = document.getElementById("toast-container");

  // --- Persistence Helpers ---

  function loadInitialViewMode() {
    try {
      const saved = localStorage.getItem(LS_VIEW_MODE);
      if (saved === "grid" || saved === "table") return saved;
    } catch (_) {
      // ignore storage restrictions
    }
    return window.innerWidth <= 760 ? "grid" : "table";
  }

  function loadInitialShowThumbs() {
    try {
      const saved = localStorage.getItem(LS_SHOW_THUMBS);
      if (saved === "0") return false;
      if (saved === "1") return true;
    } catch (_) {
      // ignore
    }
    return true;
  }

  function loadGitHubConfig() {
    try {
      const raw = localStorage.getItem(LS_GH_CONFIG);
      if (raw) {
        const parsed = JSON.parse(raw);
        return {
          repo: (parsed.repo || DEFAULT_REPO).trim() || DEFAULT_REPO,
          token: (parsed.token || "").trim(),
        };
      }
    } catch (_) {
      // ignore
    }
    return { repo: DEFAULT_REPO, token: "" };
  }

  function saveGitHubConfig(cfg) {
    state.github = {
      repo: (cfg.repo || DEFAULT_REPO).trim() || DEFAULT_REPO,
      token: (cfg.token || "").trim(),
    };
    try {
      localStorage.setItem(LS_GH_CONFIG, JSON.stringify(state.github));
    } catch (_) {
      // ignore
    }
  }

  function loadLocalOverrides() {
    try {
      const raw = localStorage.getItem(LS_READ_OVERRIDES);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") return parsed;
      }
    } catch (_) {
      // ignore
    }
    return {};
  }

  function saveLocalOverrides() {
    try {
      localStorage.setItem(LS_READ_OVERRIDES, JSON.stringify(state.localOverrides));
    } catch (_) {
      // ignore
    }
  }

  // --- Utilities ---

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatNumber(n) {
    return numberFmt.format(n);
  }

  function foldSearchText(str) {
    return String(str ?? "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase();
  }

  function parseIsoMs(isoStr) {
    if (!isoStr || typeof isoStr !== "string") return 0;
    const ms = Date.parse(isoStr);
    return Number.isFinite(ms) ? ms : 0;
  }

  function utf8ToBase64(text) {
    const bytes = new TextEncoder().encode(text);
    let binary = "";
    const chunkSize = 0x8000;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
    }
    return btoa(binary);
  }

  function base64ToUtf8(b64) {
    const cleaned = String(b64 || "").replace(/\s+/g, "");
    const binary = atob(cleaned);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return new TextDecoder("utf-8").decode(bytes);
  }

  function showToast(message, variant = "info") {
    const toast = document.createElement("div");
    toast.className = `toast${variant !== "info" ? ` toast-${variant}` : ""}`;
    toast.textContent = message;
    elToastContainer.appendChild(toast);
    window.setTimeout(() => toast.remove(), 4000);
  }

  function typeCssClass(itemType) {
    if (!itemType) return "";
    return "type-" + itemType.toLowerCase().replace(/\s+/g, "-");
  }

  function eraCssClass(era) {
    if (!era) return "";
    const low = era.toLowerCase();
    if (low.includes("high republic")) return "era-high-republic";
    if (low.includes("fall of the republic")) return "era-fall-republic";
    if (low.includes("imperial")) return "era-imperial";
    if (low.includes("new republic")) return "era-new-republic";
    return "era-other";
  }

  function buildTypeBadge(itemType, compact = false) {
    const slug = (itemType || "").toLowerCase().replace(/\s+/g, "-");
    const span = document.createElement("span");
    span.className = `type-pill${compact ? " type-pill-sm" : ""} ${typeCssClass(itemType)}`;
    const icon = TYPE_SVG_ICONS[slug] || "";
    span.innerHTML = `${icon}<span>${escapeHtml(itemType)}</span>`;
    return span;
  }

  function buildEraBadge(era, compact = false) {
    const cls = eraCssClass(era);
    const span = document.createElement("span");
    span.className = `${compact ? "era-pill-sm" : "era-badge"} ${cls}`;
    const icon = ERA_SVG_ICONS[cls] || "";
    span.innerHTML = `${icon}<span>${escapeHtml(era)}</span>`;
    return span;
  }

  function getDriveUrl(item) {
    if (!item.is_accessible || !item.drive_file_id) return null;
    return `https://drive.google.com/file/d/${encodeURIComponent(item.drive_file_id)}/view`;
  }

  function getCoverSrc(item) {
    if (!item.cover) return null;
    return `./covers/${encodeURIComponent(item.cover)}`;
  }

  function hasPendingLocalChanges() {
    return Object.values(state.localOverrides).some((entry) => entry && entry.synced === false);
  }

  function countPendingLocalChanges() {
    return Object.values(state.localOverrides).filter((entry) => entry && entry.synced === false)
      .length;
  }

  // --- Sync Status UI ---

  function updateSyncIndicator() {
    const hasToken = Boolean(state.github.token);
    const pendingCount = countPendingLocalChanges();

    elSyncStatusPill.className = "sync-status-pill";
    elGitHubSyncDot.className = "sync-dot";

    if (state.syncStatus === "saving") {
      elSyncStatusPill.textContent = "Guardando…";
      elSyncStatusPill.classList.add("state-saving");
      elGitHubSyncDot.classList.add("saving");
      return;
    }

    if (pendingCount > 0) {
      elSyncStatusPill.textContent =
        pendingCount === 1 ? "Pendiente local" : `Pendiente local (${pendingCount})`;
      elSyncStatusPill.classList.add("state-pending");
      elGitHubSyncDot.classList.add("pending");
      return;
    }

    if (hasToken && state.syncStatus === "synced") {
      elSyncStatusPill.textContent = "✓ Sincronizado";
      elSyncStatusPill.classList.add("state-synced");
      elGitHubSyncDot.classList.add("ok");
      return;
    }

    if (hasToken) {
      elSyncStatusPill.textContent = "✓ Sincronizado";
      elSyncStatusPill.classList.add("state-synced");
      elGitHubSyncDot.classList.add("ok");
      return;
    }

    elSyncStatusPill.classList.add("hidden");
  }

  // --- Bidirectional Read-Status Merge ---

  function normalizeReadStatusMap(rawObj) {
    const out = {};
    if (!rawObj || typeof rawObj !== "object") return out;
    for (const [key, val] of Object.entries(rawObj)) {
      if (!val || typeof val !== "object") continue;
      if (typeof val.read !== "boolean") continue;
      out[String(key)] = {
        read: val.read,
        updated_at: typeof val.updated_at === "string" ? val.updated_at : "",
      };
    }
    return out;
  }

  function applyMergedReadStatuses() {
    const cleanedLocal = {};

    for (const item of state.allItems) {
      const idKey = String(item.id);
      let bestRead = item._base_read === true;
      let bestTs = parseIsoMs(item._base_read_updated_at);
      let bestIso = item._base_read_updated_at || "";

      const remoteEntry = state.remoteReadMap[idKey];
      if (remoteEntry) {
        const rTs = parseIsoMs(remoteEntry.updated_at);
        if (rTs >= bestTs) {
          bestRead = remoteEntry.read;
          bestTs = rTs;
          bestIso = remoteEntry.updated_at || "";
        }
      }

      const localEntry = state.localOverrides[idKey];
      if (localEntry && typeof localEntry.read === "boolean") {
        const lTs = parseIsoMs(localEntry.updated_at);
        if (lTs > bestTs) {
          bestRead = localEntry.read;
          bestTs = lTs;
          bestIso = localEntry.updated_at || "";
          cleanedLocal[idKey] = {
            read: localEntry.read,
            updated_at: localEntry.updated_at,
            synced: Boolean(localEntry.synced),
          };
        } else if (lTs === bestTs && localEntry.read === bestRead && !localEntry.synced) {
          // Remote already caught up to this exact local change
        }
      }

      item.read_status = bestRead ? "read" : "unread";
      item.read_status_updated_at = bestIso || null;
    }

    // Keep any local override for IDs that might still be unsynced
    for (const [idKey, localEntry] of Object.entries(state.localOverrides)) {
      if (!cleanedLocal[idKey] && localEntry && localEntry.synced === false) {
        const remoteEntry = state.remoteReadMap[idKey];
        const rTs = remoteEntry ? parseIsoMs(remoteEntry.updated_at) : 0;
        const lTs = parseIsoMs(localEntry.updated_at);
        if (lTs > rTs) {
          cleanedLocal[idKey] = localEntry;
        }
      }
    }

    state.localOverrides = cleanedLocal;
    saveLocalOverrides();
  }

  // --- GitHub REST API Sync ---

  function parseRepoSlug(slug) {
    const cleaned = String(slug || "").trim().replace(/^https?:\/\/github\.com\//i, "").replace(/\/+$/, "");
    const parts = cleaned.split("/").filter(Boolean);
    if (parts.length !== 2) return null;
    return { owner: parts[0], repo: parts[1], full: `${parts[0]}/${parts[1]}` };
  }

  async function fetchGitHubReadStatusFile(repoSlug, token) {
    const parsed = parseRepoSlug(repoSlug);
    if (!parsed) throw new Error("El formato del repositorio debe ser usuario/repositorio.");

    const url = `https://api.github.com/repos/${encodeURIComponent(parsed.owner)}/${encodeURIComponent(
      parsed.repo
    )}/contents/${READ_STATUS_REPO_PATH}?t=${Date.now()}`;

    const res = await fetch(url, {
      method: "GET",
      cache: "no-store",
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${token}`,
        "X-GitHub-Api-Version": "2022-11-28",
      },
    });

    if (res.status === 404) {
      return { exists: false, sha: null, data: {} };
    }
    if (res.status === 401 || res.status === 403) {
      throw new Error("Token sin permisos o inválido (revisa Contents: Read and write en el repositorio).");
    }
    if (!res.ok) {
      const txt = await res.text().catch(() => "");
      throw new Error(`Error al leer GitHub (${res.status}): ${txt.slice(0, 140)}`);
    }

    const payload = await res.json();
    let parsedJson = {};
    if (payload.content) {
      try {
        parsedJson = JSON.parse(base64ToUtf8(payload.content));
      } catch (_) {
        parsedJson = {};
      }
    }
    return {
      exists: true,
      sha: payload.sha || null,
      data: normalizeReadStatusMap(parsedJson),
    };
  }

  function buildMergedRemotePayload(remoteData) {
    const merged = {};

    // Start from current remote file
    for (const [k, v] of Object.entries(remoteData || {})) {
      merged[k] = { read: Boolean(v.read), updated_at: v.updated_at || "" };
    }

    // Merge catalog baseline for items marked read or with timestamp (only if newer than remote)
    for (const item of state.allItems) {
      const idKey = String(item.id);
      if (!item._base_read && !item._base_read_updated_at) continue;
      const baseTs = parseIsoMs(item._base_read_updated_at);
      const cur = merged[idKey];
      if (!cur || baseTs > parseIsoMs(cur.updated_at)) {
        merged[idKey] = {
          read: Boolean(item._base_read),
          updated_at: item._base_read_updated_at || "",
        };
      }
    }

    // Merge local tablet overrides (latest updated_at wins)
    let changed = false;
    for (const [idKey, localEntry] of Object.entries(state.localOverrides)) {
      if (!localEntry || typeof localEntry.read !== "boolean") continue;
      const lTs = parseIsoMs(localEntry.updated_at);
      const cur = merged[idKey];
      const cTs = cur ? parseIsoMs(cur.updated_at) : -1;
      if (!cur || lTs > cTs) {
        merged[idKey] = {
          read: Boolean(localEntry.read),
          updated_at: localEntry.updated_at || new Date().toISOString(),
        };
        changed = true;
      }
    }

    // Sort keys numerically for clean deterministic Git diffs
    const sorted = {};
    const keys = Object.keys(merged).sort((a, b) => Number(a) - Number(b) || a.localeCompare(b));
    for (const k of keys) {
      sorted[k] = merged[k];
    }

    return { merged: sorted, hadNewerLocal: changed };
  }

  async function syncReadStatusWithGitHub({ forcePush = false, silent = false } = {}) {
    const token = state.github.token;
    const parsed = parseRepoSlug(state.github.repo);
    if (!token || !parsed) {
      updateSyncIndicator();
      return false;
    }

    if (state.syncInFlight) {
      state.syncQueuedAgain = true;
      return false;
    }

    state.syncInFlight = true;
    state.syncStatus = "saving";
    updateSyncIndicator();

    const maxAttempts = 3;
    try {
      for (let attempt = 1; attempt <= maxAttempts; attempt++) {
        const remoteFile = await fetchGitHubReadStatusFile(parsed.full, token);
        const { merged, hadNewerLocal } = buildMergedRemotePayload(remoteFile.data);

        const needsWrite = hadNewerLocal || !remoteFile.exists || forcePush;
        if (!needsWrite) {
          state.remoteReadMap = remoteFile.data;
          // Mark any local entries already represented remotely as synced
          for (const k of Object.keys(state.localOverrides)) {
            state.localOverrides[k].synced = true;
          }
          applyMergedReadStatuses();
          state.syncStatus = "synced";
          updateSyncIndicator();
          refreshCatalogView({ preservePage: true });
          return true;
        }

        const jsonContent = `${JSON.stringify(merged, null, 2)}\n`;
        const putUrl = `https://api.github.com/repos/${encodeURIComponent(
          parsed.owner
        )}/${encodeURIComponent(parsed.repo)}/contents/${READ_STATUS_REPO_PATH}`;

        const body = {
          message: "Actualizar read_status.json desde tablet PWA",
          content: utf8ToBase64(jsonContent),
        };
        if (remoteFile.sha) {
          body.sha = remoteFile.sha;
        }

        const putRes = await fetch(putUrl, {
          method: "PUT",
          headers: {
            Accept: "application/vnd.github+json",
            Authorization: `Bearer ${token}`,
            "Content-Type": "application/json",
            "X-GitHub-Api-Version": "2022-11-28",
          },
          body: JSON.stringify(body),
        });

        // Automatic retry on SHA conflict (409)
        if (putRes.status === 409 && attempt < maxAttempts) {
          continue;
        }

        if (putRes.status === 401 || putRes.status === 403) {
          throw new Error(
            "Permiso denegado en GitHub. Asegúrate de que el token tenga Contents: Read and write."
          );
        }

        if (!putRes.ok) {
          const errTxt = await putRes.text().catch(() => "");
          throw new Error(`No se pudo guardar en GitHub (${putRes.status}): ${errTxt.slice(0, 140)}`);
        }

        // Success: remote now has `merged`
        state.remoteReadMap = merged;
        for (const [k, entry] of Object.entries(state.localOverrides)) {
          if (entry && merged[k] && parseIsoMs(merged[k].updated_at) >= parseIsoMs(entry.updated_at)) {
            entry.synced = true;
          }
        }
        applyMergedReadStatuses();
        state.syncStatus = hasPendingLocalChanges() ? "pending" : "synced";
        updateSyncIndicator();
        refreshCatalogView({ preservePage: true });
        return true;
      }

      throw new Error("Conflicto de versión repetido al actualizar docs/read_status.json.");
    } catch (err) {
      state.syncStatus = hasPendingLocalChanges() ? "pending" : "idle";
      updateSyncIndicator();
      if (!silent) {
        showToast(err.message || "Error al sincronizar con GitHub.", "error");
      }
      throw err;
    } finally {
      state.syncInFlight = false;
      if (state.syncQueuedAgain) {
        state.syncQueuedAgain = false;
        scheduleGitHubPush(300);
      }
    }
  }

  function scheduleGitHubPush(delayMs = 550) {
    if (!state.github.token) {
      updateSyncIndicator();
      return;
    }
    if (pushTimer) window.clearTimeout(pushTimer);
    pushTimer = window.setTimeout(() => {
      pushTimer = null;
      syncReadStatusWithGitHub({ silent: false }).catch(() => {
        // toast already displayed
      });
    }, delayMs);
  }

  function handleToggleReadStatus(item) {
    const nextRead = item.read_status !== "read";
    const nowIso = new Date().toISOString();
    const idKey = String(item.id);

    item.read_status = nextRead ? "read" : "unread";
    item.read_status_updated_at = nowIso;

    state.localOverrides[idKey] = {
      read: nextRead,
      updated_at: nowIso,
      synced: false,
    };
    saveLocalOverrides();

    refreshCatalogView({ preservePage: true });

    if (state.github.token) {
      state.syncStatus = "saving";
      updateSyncIndicator();
      scheduleGitHubPush(550);
    } else {
      state.syncStatus = "pending";
      updateSyncIndicator();
    }
  }

  // --- Data Loading ---

  async function loadCatalogAndStatus() {
    const bust = Date.now();
    try {
      const [catalogRes, statusRes] = await Promise.all([
        fetch(`./catalog_data.json?t=${bust}`, { cache: "no-store" }),
        fetch(`./read_status.json?t=${bust}`, { cache: "no-store" }).catch(() => null),
      ]);

      if (!catalogRes.ok) {
        throw new Error(`No se pudo cargar catalog_data.json (HTTP ${catalogRes.status}).`);
      }

      const catalogData = await catalogRes.json();
      const rawItems = Array.isArray(catalogData.items) ? catalogData.items : [];
      state.eraOrder = Array.isArray(catalogData.eras) ? catalogData.eras : [];

      state.allItems = rawItems.map((raw) => {
        const baseRead = raw.read_status === "read";
        const item = {
          id: raw.id,
          timeline_pos: raw.timeline_pos ?? 0,
          order_code: raw.order_code || "XXXX",
          is_accessible: Boolean(raw.is_accessible),
          title: raw.title || "",
          item_type: raw.item_type || "",
          era: raw.era || "",
          year_display: raw.year_display || "-",
          chronological_year_num: raw.chronological_year_num ?? null,
          source: raw.source || null,
          author: raw.author || null,
          wookieepedia_url: raw.wookieepedia_url || null,
          extension: raw.extension || null,
          publication_date: raw.publication_date || null,
          is_exact_date: Boolean(raw.is_exact_date),
          drive_file_id: raw.drive_file_id || null,
          cover: raw.cover || null,
          read_status: baseRead ? "read" : "unread",
          read_status_updated_at: raw.read_status_updated_at || null,
          _base_read: baseRead,
          _base_read_updated_at: raw.read_status_updated_at || null,
          _search_blob: foldSearchText(
            `${raw.title || ""} ${raw.order_code || ""} ${raw.author || ""} ${raw.source || ""}`
          ),
        };
        return item;
      });

      state.itemsById = new Map(state.allItems.map((it) => [it.id, it]));

      if (statusRes && statusRes.ok) {
        try {
          const remoteJson = await statusRes.json();
          state.remoteReadMap = normalizeReadStatusMap(remoteJson);
        } catch (_) {
          state.remoteReadMap = {};
        }
      }

      applyMergedReadStatuses();
      populateStaticDropdowns();
      applyViewModeUI();
      refreshCatalogView({ preservePage: false });
      updateSyncIndicator();

      // If GitHub token is configured and online, reconcile with live GitHub file
      if (state.github.token && navigator.onLine) {
        syncReadStatusWithGitHub({ silent: true }).catch(() => {
          // keep local/Pages state silently on background refresh error
        });
      }
    } catch (err) {
      elTbody.innerHTML = `<tr><td colspan="8" class="empty-cell">${escapeHtml(
        err.message || "Error al cargar el catálogo."
      )}</td></tr>`;
      elCatalogGrid.innerHTML = `<div class="grid-empty">${escapeHtml(
        err.message || "Error al cargar el catálogo."
      )}</div>`;
    }
  }

  // --- Dropdowns & Counters ---

  function populateStaticDropdowns() {
    // Eras
    const eraCounts = new Map();
    for (const item of state.allItems) {
      const key = item.era && item.era.trim() ? item.era : "__EMPTY__";
      eraCounts.set(key, (eraCounts.get(key) || 0) + 1);
    }

    elEra.innerHTML = '<option value="">Todas las eras</option>';
    const addedEras = new Set();
    for (const eraName of state.eraOrder) {
      if (eraCounts.has(eraName)) {
        const opt = document.createElement("option");
        opt.value = eraName;
        opt.textContent = `${eraName} (${formatNumber(eraCounts.get(eraName))})`;
        elEra.appendChild(opt);
        addedEras.add(eraName);
      }
    }
    for (const [eraKey, count] of [...eraCounts.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
      if (addedEras.has(eraKey)) continue;
      const opt = document.createElement("option");
      opt.value = eraKey;
      opt.textContent =
        eraKey === "__EMPTY__"
          ? `Sin era (${formatNumber(count)})`
          : `${eraKey} (${formatNumber(count)})`;
      elEra.appendChild(opt);
    }

    // Types
    const typeCounts = new Map();
    for (const item of state.allItems) {
      const key = item.item_type && item.item_type.trim() ? item.item_type : "__EMPTY__";
      typeCounts.set(key, (typeCounts.get(key) || 0) + 1);
    }
    elType.innerHTML = '<option value="">Todos los tipos</option>';
    for (const [typeKey, count] of [...typeCounts.entries()].sort(
      (a, b) => b[1] - a[1] || a[0].localeCompare(b[0])
    )) {
      const opt = document.createElement("option");
      opt.value = typeKey;
      opt.textContent =
        typeKey === "__EMPTY__"
          ? `Sin tipo (${formatNumber(count)})`
          : `${typeKey} (${formatNumber(count)})`;
      elType.appendChild(opt);
    }

    // Series / Sources
    const sourceCounts = new Map();
    let noSourceCount = 0;
    for (const item of state.allItems) {
      if (item.source && item.source.trim()) {
        sourceCounts.set(item.source, (sourceCounts.get(item.source) || 0) + 1);
      } else {
        noSourceCount += 1;
      }
    }
    elSource.innerHTML = '<option value="">Todas las series</option>';
    if (noSourceCount > 0) {
      const optNone = document.createElement("option");
      optNone.value = "__NONE__";
      optNone.textContent = `Sin serie / Independientes (${formatNumber(noSourceCount)})`;
      elSource.appendChild(optNone);
    }
    for (const [src, count] of [...sourceCounts.entries()].sort((a, b) =>
      a[0].localeCompare(b[0], "es", { sensitivity: "base" })
    )) {
      const opt = document.createElement("option");
      opt.value = src;
      opt.textContent = `${src} (${formatNumber(count)})`;
      elSource.appendChild(opt);
    }

    // Inaccessible count badge
    const inaccessibleCount = state.allItems.filter((it) => !it.is_accessible).length;
    elCountInaccessible.textContent = formatNumber(inaccessibleCount);
  }

  function updateReadStatusDropdownCounts() {
    const scopeItems = state.include_inaccessible
      ? state.allItems
      : state.allItems.filter((it) => it.is_accessible);
    let readCount = 0;
    for (const it of scopeItems) {
      if (it.read_status === "read") readCount += 1;
    }
    const unreadCount = scopeItems.length - readCount;
    const cur = state.read_status;

    elReadStatus.innerHTML = "";
    const opts = [
      ["all", `Lectura: Todos (${formatNumber(scopeItems.length)})`],
      ["read", `Leídos (${formatNumber(readCount)})`],
      ["unread", `Pendientes (${formatNumber(unreadCount)})`],
    ];
    for (const [val, label] of opts) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      elReadStatus.appendChild(opt);
    }
    elReadStatus.value = cur;
  }

  function updateResetButtonVisibility() {
    const hasFilter = Boolean(
      state.q ||
        state.era ||
        state.item_type ||
        state.source ||
        state.read_status !== "all" ||
        state.include_inaccessible ||
        state.sort !== "chronology"
    );
    elResetFilters.classList.toggle("hidden", !hasFilter);
    elClearSearch.classList.toggle("hidden", !state.q);
  }

  // --- Filtering, Sorting & Rendering ---

  function computeFilteredItems() {
    const qFold = state.q ? foldSearchText(state.q) : "";
    const filtered = [];

    for (const item of state.allItems) {
      if (!state.include_inaccessible && !item.is_accessible) continue;

      if (qFold && !item._search_blob.includes(qFold)) continue;

      if (state.era) {
        if (state.era === "__EMPTY__") {
          if (item.era && item.era.trim()) continue;
        } else if (item.era !== state.era) {
          continue;
        }
      }

      if (state.item_type) {
        if (state.item_type === "__EMPTY__") {
          if (item.item_type && item.item_type.trim()) continue;
        } else if (item.item_type !== state.item_type) {
          continue;
        }
      }

      if (state.source) {
        if (state.source === "__NONE__") {
          if (item.source && item.source.trim()) continue;
        } else if (item.source !== state.source) {
          continue;
        }
      }

      if (state.read_status === "read" && item.read_status !== "read") continue;
      if (state.read_status === "unread" && item.read_status === "read") continue;

      filtered.push(item);
    }

    if (state.sort === "pub_date_asc") {
      filtered.sort((a, b) => {
        const aExact = a.is_exact_date ? 0 : 1;
        const bExact = b.is_exact_date ? 0 : 1;
        if (aExact !== bExact) return aExact - bExact;
        const cmp = (a.publication_date || "").localeCompare(b.publication_date || "");
        if (cmp !== 0) return cmp;
        return a.timeline_pos - b.timeline_pos || a.id - b.id;
      });
    } else if (state.sort === "pub_date_desc") {
      filtered.sort((a, b) => {
        const aExact = a.is_exact_date ? 0 : 1;
        const bExact = b.is_exact_date ? 0 : 1;
        if (aExact !== bExact) return aExact - bExact;
        const cmp = (b.publication_date || "").localeCompare(a.publication_date || "");
        if (cmp !== 0) return cmp;
        return a.timeline_pos - b.timeline_pos || a.id - b.id;
      });
    } else {
      filtered.sort((a, b) => a.timeline_pos - b.timeline_pos || a.id - b.id);
    }

    state.filteredItems = filtered;
  }

  function refreshCatalogView({ preservePage = false } = {}) {
    updateReadStatusDropdownCounts();
    updateResetButtonVisibility();
    computeFilteredItems();

    const total = state.filteredItems.length;
    const totalPages = Math.max(1, Math.ceil(total / state.page_size));
    if (!preservePage) {
      state.page = 1;
    } else if (state.page > totalPages) {
      state.page = totalPages;
    }

    const startIdx = (state.page - 1) * state.page_size;
    const pageItems = state.filteredItems.slice(startIdx, startIdx + state.page_size);

    elResultsCounter.textContent = `${formatNumber(total)} ${total === 1 ? "registro" : "registros"}`;
    if (total === 0) {
      elPaginationInfo.textContent = "Sin resultados";
    } else {
      const from = startIdx + 1;
      const to = Math.min(startIdx + pageItems.length, total);
      elPaginationInfo.textContent = `Mostrando ${formatNumber(from)}–${formatNumber(
        to
      )} de ${formatNumber(total)}`;
    }
    elPageIndicator.textContent = `${state.page} / ${totalPages}`;
    elFirstPage.disabled = state.page <= 1;
    elPrevPage.disabled = state.page <= 1;
    elNextPage.disabled = state.page >= totalPages;
    elLastPage.disabled = state.page >= totalPages;

    if (state.viewMode === "grid") {
      renderGrid(pageItems);
    } else {
      renderTable(pageItems);
    }
  }

  function buildCoverImageElement(item, imgClassName, onFallback) {
    const img = document.createElement("img");
    if (imgClassName) img.className = imgClassName;
    img.src = getCoverSrc(item);
    img.alt = item.title;
    img.loading = "lazy";
    img.decoding = "async";
    img.addEventListener("error", () => {
      if (onFallback) onFallback(img);
    });
    return img;
  }

  function renderTable(items) {
    if (!items.length) {
      elTbody.innerHTML =
        '<tr><td colspan="8" class="empty-cell">No hay registros que coincidan con los filtros actuales.</td></tr>';
      return;
    }

    const fragment = document.createDocumentFragment();

    for (const item of items) {
      const driveUrl = getDriveUrl(item);
      const isDimmed = !driveUrl;
      const isRead = item.read_status === "read";

      const tr = document.createElement("tr");
      if (isDimmed) tr.className = "row-inaccessible";

      // 1. Order
      const tdOrder = document.createElement("td");
      tdOrder.className = "col-order";
      const orderBadge = document.createElement("span");
      orderBadge.className = `order-badge${isDimmed ? " inaccessible" : ""}`;
      orderBadge.textContent = item.order_code;
      tdOrder.appendChild(orderBadge);
      tr.appendChild(tdOrder);

      // 2. Year
      const tdYear = document.createElement("td");
      tdYear.className = "col-year year-cell";
      tdYear.textContent = item.year_display || "-";
      tr.appendChild(tdYear);

      // 3. Title (+ optional Cover thumbnail + Author + responsive inline badges)
      const tdTitle = document.createElement("td");
      tdTitle.className = "col-title";

      const cellFlex = document.createElement("div");
      cellFlex.className = "title-cell-flex";

      if (state.showThumbs) {
        const thumbEl = driveUrl ? document.createElement("a") : document.createElement("div");
        thumbEl.className = driveUrl ? "table-thumb-link" : "table-thumb-static";
        if (driveUrl) {
          thumbEl.href = driveUrl;
          thumbEl.target = "_blank";
          thumbEl.rel = "noopener";
          thumbEl.title = `Abrir en Google Drive: ${item.title}`;
        }

        const makeThumbFallback = () => {
          const ph = document.createElement("span");
          ph.className = "table-thumb-empty";
          ph.textContent = (item.item_type || "SW").slice(0, 3);
          return ph;
        };

        if (item.cover) {
          const img = buildCoverImageElement(item, "", () => {
            thumbEl.innerHTML = "";
            thumbEl.appendChild(makeThumbFallback());
          });
          thumbEl.appendChild(img);
        } else {
          thumbEl.appendChild(makeThumbFallback());
        }
        cellFlex.appendChild(thumbEl);
      }

      const textCol = document.createElement("div");
      textCol.className = "title-cell-text";

      const titleWrap = document.createElement("div");
      titleWrap.className = "title-wrap";

      if (driveUrl) {
        const aTitle = document.createElement("a");
        aTitle.className = "title-link";
        aTitle.href = driveUrl;
        aTitle.target = "_blank";
        aTitle.rel = "noopener";
        aTitle.textContent = item.title;
        aTitle.title = `Abrir en Google Drive: ${item.title}`;
        titleWrap.appendChild(aTitle);
      } else {
        const spanTitle = document.createElement("span");
        spanTitle.className = "title-static";
        spanTitle.textContent = item.title;
        titleWrap.appendChild(spanTitle);
      }

      if (item.extension) {
        const ext = document.createElement("span");
        ext.className = "ext-tag";
        ext.textContent = item.extension;
        titleWrap.appendChild(ext);
      }
      textCol.appendChild(titleWrap);

      if (item.author) {
        const authLine = document.createElement("div");
        authLine.className = "author-subline";
        authLine.textContent = item.author;
        authLine.title = item.author;
        textCol.appendChild(authLine);
      }

      if (item.source || item.item_type || item.era || item.wookieepedia_url) {
        const inlineMeta = document.createElement("div");
        inlineMeta.className = "inline-meta-badges";
        if (item.source || item.wookieepedia_url) {
          const srcWrap = document.createElement("span");
          srcWrap.className = "inline-source-chip";
          const srcLabel = document.createElement("span");
          srcLabel.textContent = item.source || "Wookieepedia";
          srcWrap.appendChild(srcLabel);
          if (item.wookieepedia_url) {
            const wikiInline = document.createElement("a");
            wikiInline.className = "wiki-link";
            wikiInline.href = item.wookieepedia_url;
            wikiInline.target = "_blank";
            wikiInline.rel = "noopener noreferrer";
            wikiInline.title = "Abrir en Wookieepedia";
            wikiInline.textContent = "↗";
            srcWrap.appendChild(wikiInline);
          }
          inlineMeta.appendChild(srcWrap);
        }
        if (item.item_type) {
          inlineMeta.appendChild(buildTypeBadge(item.item_type, true));
        }
        if (item.era) {
          inlineMeta.appendChild(buildEraBadge(item.era, true));
        }
        textCol.appendChild(inlineMeta);
      }

      cellFlex.appendChild(textCol);
      tdTitle.appendChild(cellFlex);
      tr.appendChild(tdTitle);

      // 4. Series / Source + Wookieepedia ↗
      const tdSource = document.createElement("td");
      tdSource.className = "col-source source-cell";
      if (item.source) {
        const sourceWrap = document.createElement("div");
        sourceWrap.className = "source-wrap";
        const sourceText = document.createElement("span");
        sourceText.className = "source-text";
        sourceText.textContent = item.source;
        sourceText.title = item.source;
        sourceWrap.appendChild(sourceText);

        if (item.wookieepedia_url) {
          const wiki = document.createElement("a");
          wiki.className = "wiki-link";
          wiki.href = item.wookieepedia_url;
          wiki.target = "_blank";
          wiki.rel = "noopener noreferrer";
          wiki.title = "Abrir en Wookieepedia";
          wiki.textContent = "↗";
          sourceWrap.appendChild(wiki);
        }
        tdSource.appendChild(sourceWrap);
      } else if (item.wookieepedia_url) {
        const wiki = document.createElement("a");
        wiki.className = "wiki-link";
        wiki.href = item.wookieepedia_url;
        wiki.target = "_blank";
        wiki.rel = "noopener noreferrer";
        wiki.title = "Abrir ficha en Wookieepedia";
        wiki.textContent = "Wookieepedia ↗";
        tdSource.appendChild(wiki);
      } else {
        const dash = document.createElement("span");
        dash.className = "muted-dash";
        dash.textContent = "-";
        tdSource.appendChild(dash);
      }
      tr.appendChild(tdSource);

      // 5. Type
      const tdType = document.createElement("td");
      tdType.className = "col-type";
      if (item.item_type) {
        tdType.appendChild(buildTypeBadge(item.item_type, false));
      } else {
        const dash = document.createElement("span");
        dash.className = "muted-dash";
        dash.textContent = "-";
        tdType.appendChild(dash);
      }
      tr.appendChild(tdType);

      // 6. Era
      const tdEra = document.createElement("td");
      tdEra.className = "col-era";
      if (item.era) {
        tdEra.appendChild(buildEraBadge(item.era, false));
      } else {
        const dash = document.createElement("span");
        dash.className = "muted-dash";
        dash.textContent = "-";
        tdEra.appendChild(dash);
      }
      tr.appendChild(tdEra);

      // 7. Publication Date
      const tdPub = document.createElement("td");
      tdPub.className = "col-pubdate pubdate-cell";
      if (!item.publication_date) {
        const dash = document.createElement("span");
        dash.className = "muted-dash";
        dash.textContent = "-";
        tdPub.appendChild(dash);
      } else if (item.is_exact_date) {
        tdPub.textContent = item.publication_date;
      } else {
        const badge = document.createElement("span");
        badge.className = "pubdate-partial";
        badge.textContent = item.publication_date;
        tdPub.appendChild(badge);
      }
      tr.appendChild(tdPub);

      // 8. Quick Read / Watched Toggle (`✓`)
      const tdRead = document.createElement("td");
      tdRead.className = "col-read";
      const btnRead = document.createElement("button");
      btnRead.type = "button";
      btnRead.className = `btn-read-icon${isRead ? " is-read" : ""}`;
      btnRead.innerHTML = ICON_CHECK;
      btnRead.title = isRead
        ? "Leído / Visto (toca para marcar como pendiente)"
        : "Pendiente (toca para marcar como Leído / Visto)";
      btnRead.setAttribute("aria-label", btnRead.title);
      btnRead.setAttribute("aria-pressed", String(isRead));
      btnRead.addEventListener("click", () => handleToggleReadStatus(item));
      tdRead.appendChild(btnRead);
      tr.appendChild(tdRead);

      fragment.appendChild(tr);
    }

    elTbody.innerHTML = "";
    elTbody.appendChild(fragment);
  }

  function renderGrid(items) {
    elCatalogGrid.innerHTML = "";
    if (!items.length) {
      elCatalogGrid.innerHTML =
        '<div class="grid-empty">No hay registros que coincidan con los filtros actuales.</div>';
      return;
    }

    const fragment = document.createDocumentFragment();

    for (const item of items) {
      const driveUrl = getDriveUrl(item);
      const isDimmed = !driveUrl;
      const isRead = item.read_status === "read";

      const card = document.createElement("article");
      card.className = `catalog-card${isDimmed ? " card-inaccessible" : ""}${
        isRead ? " card-read" : ""
      }`;

      // Cover area (clicking opens Drive if drive_file_id exists)
      const coverWrap = document.createElement("div");
      coverWrap.className = "card-cover-wrap";

      const coverEl = driveUrl ? document.createElement("a") : document.createElement("div");
      coverEl.className = driveUrl ? "card-cover-link" : "card-cover-static";
      if (driveUrl) {
        coverEl.href = driveUrl;
        coverEl.target = "_blank";
        coverEl.rel = "noopener";
        coverEl.title = `Abrir en Google Drive: ${item.title}`;
      }

      const makeCardPlaceholder = () => {
        const ph = document.createElement("div");
        ph.className = "card-cover-placeholder";
        ph.innerHTML = `<span class="card-cover-placeholder-code">${escapeHtml(
          item.order_code
        )}</span><span class="card-cover-placeholder-title">${escapeHtml(item.title)}</span>`;
        return ph;
      };

      if (item.cover) {
        const img = buildCoverImageElement(item, "card-cover-img", () => {
          coverEl.innerHTML = "";
          coverEl.appendChild(makeCardPlaceholder());
        });
        coverEl.appendChild(img);
      } else {
        coverEl.appendChild(makeCardPlaceholder());
      }
      coverWrap.appendChild(coverEl);

      // Top overlay: order badge + read toggle button (`✓`)
      const overlayTop = document.createElement("div");
      overlayTop.className = "card-overlay-top";

      const orderPill = document.createElement("span");
      orderPill.className = `card-badge-pill${isDimmed ? " inaccessible" : ""}`;
      orderPill.textContent = item.order_code;
      overlayTop.appendChild(orderPill);

      const readBtn = document.createElement("button");
      readBtn.type = "button";
      readBtn.className = `card-read-btn${isRead ? " is-read" : ""}`;
      readBtn.innerHTML = ICON_CHECK;
      readBtn.title = isRead
        ? "Leído / Visto (toca para desmarcar)"
        : "Marcar como Leído / Visto";
      readBtn.setAttribute("aria-label", readBtn.title);
      readBtn.setAttribute("aria-pressed", String(isRead));
      readBtn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        handleToggleReadStatus(item);
      });
      overlayTop.appendChild(readBtn);

      coverWrap.appendChild(overlayTop);

      if (item.year_display && item.year_display !== "-") {
        const yearPill = document.createElement("span");
        yearPill.className = "card-year-pill";
        yearPill.textContent = item.year_display;
        coverWrap.appendChild(yearPill);
      }

      card.appendChild(coverWrap);

      // Card body
      const body = document.createElement("div");
      body.className = "card-body";

      if (driveUrl) {
        const aTitle = document.createElement("a");
        aTitle.className = "card-title-link";
        aTitle.href = driveUrl;
        aTitle.target = "_blank";
        aTitle.rel = "noopener";
        aTitle.textContent = item.title;
        aTitle.title = `Abrir en Google Drive: ${item.title}`;
        body.appendChild(aTitle);
      } else {
        const titleEl = document.createElement("div");
        titleEl.className = "card-title-static";
        titleEl.textContent = item.title;
        titleEl.title = item.title;
        body.appendChild(titleEl);
      }

      if (item.source || item.wookieepedia_url) {
        const seriesRow = document.createElement("div");
        seriesRow.className = "card-series-row";
        const sText = document.createElement("span");
        sText.className = "card-series-text";
        sText.textContent = item.source || "Wookieepedia";
        sText.title = item.source || item.wookieepedia_url;
        seriesRow.appendChild(sText);

        if (item.wookieepedia_url) {
          const wiki = document.createElement("a");
          wiki.className = "wiki-link";
          wiki.href = item.wookieepedia_url;
          wiki.target = "_blank";
          wiki.rel = "noopener noreferrer";
          wiki.title = "Abrir en Wookieepedia";
          wiki.textContent = "↗";
          seriesRow.appendChild(wiki);
        }
        body.appendChild(seriesRow);
      }

      if (item.author) {
        const authRow = document.createElement("div");
        authRow.className = "card-author-row";
        authRow.textContent = item.author;
        authRow.title = item.author;
        body.appendChild(authRow);
      }

      card.appendChild(body);

      // Card footer: Type + Era + Publication Date
      const footer = document.createElement("div");
      footer.className = "card-footer";

      const footerMeta = document.createElement("div");
      footerMeta.className = "card-footer-meta";
      if (item.item_type) {
        footerMeta.appendChild(buildTypeBadge(item.item_type, true));
      }
      if (item.era) {
        footerMeta.appendChild(buildEraBadge(item.era, true));
      }
      footer.appendChild(footerMeta);

      if (item.publication_date) {
        const pub = document.createElement("span");
        pub.className = "card-pubdate";
        pub.textContent = item.publication_date;
        footer.appendChild(pub);
      }

      card.appendChild(footer);
      fragment.appendChild(card);
    }

    elCatalogGrid.appendChild(fragment);
  }

  function applyViewModeUI() {
    const isGrid = state.viewMode === "grid";
    elBtnViewTable.classList.toggle("active", !isGrid);
    elBtnViewGrid.classList.toggle("active", isGrid);
    elTableViewWrap.classList.toggle("hidden", isGrid);
    elGridViewWrap.classList.toggle("hidden", !isGrid);
    elToggleThumbsWrap.classList.toggle("hidden", isGrid);
    elToggleThumbs.checked = state.showThumbs;
  }

  function goToPage(page) {
    const totalPages = Math.max(1, Math.ceil(state.filteredItems.length / state.page_size));
    const target = Math.min(Math.max(1, page), totalPages);
    if (target === state.page) return;
    state.page = target;
    refreshCatalogView({ preservePage: true });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  // --- GitHub Sync Modal Handlers ---

  function openGitHubModal() {
    elGitHubModalError.classList.add("hidden");
    elGitHubModalError.textContent = "";
    elInputGhRepo.value = state.github.repo || DEFAULT_REPO;
    elInputGhToken.value = state.github.token || "";

    const hasToken = Boolean(state.github.token);
    const pendingCount = countPendingLocalChanges();

    if (!hasToken) {
      elGitHubModalStatus.textContent =
        pendingCount > 0
          ? `Estado: Sin token configurado · Tienes ${pendingCount} cambio(s) pendientes guardados localmente.`
          : "Estado: Sin token configurado (los cambios de lectura se guardan solo en este dispositivo).";
    } else if (pendingCount > 0) {
      elGitHubModalStatus.textContent = `Estado: Conectado a ${state.github.repo} · ${pendingCount} cambio(s) locales pendientes de subir.`;
    } else {
      elGitHubModalStatus.textContent = `Estado: ✓ Sincronizado con ${state.github.repo} (${READ_STATUS_REPO_PATH}).`;
    }

    elBtnClearGhToken.classList.toggle("hidden", !hasToken);
    elBtnSyncGhNow.classList.toggle("hidden", !hasToken);
    elGitHubModal.classList.remove("hidden");
  }

  function closeGitHubModal() {
    elGitHubModal.classList.add("hidden");
  }

  elBtnOpenGitHubSync.addEventListener("click", openGitHubModal);
  elBtnCloseGitHubModal.addEventListener("click", closeGitHubModal);
  elBtnCancelGitHubModal.addEventListener("click", closeGitHubModal);
  elGitHubModal.addEventListener("click", (e) => {
    if (e.target === elGitHubModal) closeGitHubModal();
  });

  elGitHubForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    elGitHubModalError.classList.add("hidden");

    const repo = elInputGhRepo.value.trim() || DEFAULT_REPO;
    const token = elInputGhToken.value.trim();

    if (!parseRepoSlug(repo)) {
      elGitHubModalError.textContent = "Usa el formato usuario/repositorio (ej. rpavia1/catalogo-star-wars).";
      elGitHubModalError.classList.remove("hidden");
      return;
    }

    if (!token) {
      elGitHubModalError.textContent = "Pega tu Fine-Grained Personal Access Token de GitHub.";
      elGitHubModalError.classList.remove("hidden");
      return;
    }

    elBtnSaveGhConfig.disabled = true;
    saveGitHubConfig({ repo, token });
    try {
      await syncReadStatusWithGitHub({ silent: true });
      showToast("Token guardado y estado de lectura sincronizado con GitHub.", "success");
      closeGitHubModal();
    } catch (err) {
      elGitHubModalError.textContent = err.message || "No se pudo conectar con GitHub.";
      elGitHubModalError.classList.remove("hidden");
    } finally {
      elBtnSaveGhConfig.disabled = false;
    }
  });

  elBtnSyncGhNow.addEventListener("click", async () => {
    elGitHubModalError.classList.add("hidden");
    elBtnSyncGhNow.disabled = true;
    try {
      await syncReadStatusWithGitHub({ silent: true });
      showToast("Sincronización con GitHub completada.", "success");
      closeGitHubModal();
    } catch (err) {
      elGitHubModalError.textContent = err.message || "Error al sincronizar.";
      elGitHubModalError.classList.remove("hidden");
    } finally {
      elBtnSyncGhNow.disabled = false;
    }
  });

  elBtnClearGhToken.addEventListener("click", () => {
    saveGitHubConfig({ repo: elInputGhRepo.value.trim() || DEFAULT_REPO, token: "" });
    state.syncStatus = hasPendingLocalChanges() ? "pending" : "idle";
    updateSyncIndicator();
    showToast("Token eliminado de este navegador.", "info");
    closeGitHubModal();
  });

  // --- Toolbar & Filter Event Listeners ---

  elSearch.addEventListener("input", () => {
    if (searchTimer) window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      state.q = elSearch.value.trim();
      refreshCatalogView({ preservePage: false });
    }, 140);
  });

  elClearSearch.addEventListener("click", () => {
    elSearch.value = "";
    state.q = "";
    refreshCatalogView({ preservePage: false });
    elSearch.focus();
  });

  elEra.addEventListener("change", () => {
    state.era = elEra.value;
    refreshCatalogView({ preservePage: false });
  });

  elType.addEventListener("change", () => {
    state.item_type = elType.value;
    refreshCatalogView({ preservePage: false });
  });

  elSource.addEventListener("change", () => {
    state.source = elSource.value;
    refreshCatalogView({ preservePage: false });
  });

  elReadStatus.addEventListener("change", () => {
    state.read_status = elReadStatus.value;
    refreshCatalogView({ preservePage: false });
  });

  elSort.addEventListener("change", () => {
    state.sort = elSort.value;
    refreshCatalogView({ preservePage: false });
  });

  elToggleInaccessible.addEventListener("change", () => {
    state.include_inaccessible = elToggleInaccessible.checked;
    refreshCatalogView({ preservePage: false });
  });

  elToggleThumbs.addEventListener("change", () => {
    state.showThumbs = elToggleThumbs.checked;
    try {
      localStorage.setItem(LS_SHOW_THUMBS, state.showThumbs ? "1" : "0");
    } catch (_) {
      // ignore
    }
    refreshCatalogView({ preservePage: true });
  });

  elResetFilters.addEventListener("click", () => {
    elSearch.value = "";
    elEra.value = "";
    elType.value = "";
    elSource.value = "";
    elReadStatus.value = "all";
    elSort.value = "chronology";
    elToggleInaccessible.checked = false;
    state.q = "";
    state.era = "";
    state.item_type = "";
    state.source = "";
    state.read_status = "all";
    state.sort = "chronology";
    state.include_inaccessible = false;
    refreshCatalogView({ preservePage: false });
  });

  elBtnViewTable.addEventListener("click", () => {
    if (state.viewMode === "table") return;
    state.viewMode = "table";
    try {
      localStorage.setItem(LS_VIEW_MODE, "table");
    } catch (_) {
      // ignore
    }
    applyViewModeUI();
    refreshCatalogView({ preservePage: true });
  });

  elBtnViewGrid.addEventListener("click", () => {
    if (state.viewMode === "grid") return;
    state.viewMode = "grid";
    try {
      localStorage.setItem(LS_VIEW_MODE, "grid");
    } catch (_) {
      // ignore
    }
    applyViewModeUI();
    refreshCatalogView({ preservePage: true });
  });

  elPageSize.addEventListener("change", () => {
    state.page_size = Number(elPageSize.value) || 100;
    refreshCatalogView({ preservePage: false });
  });

  elFirstPage.addEventListener("click", () => goToPage(1));
  elPrevPage.addEventListener("click", () => goToPage(state.page - 1));
  elNextPage.addEventListener("click", () => goToPage(state.page + 1));
  elLastPage.addEventListener("click", () =>
    goToPage(Math.max(1, Math.ceil(state.filteredItems.length / state.page_size)))
  );

  // Keyboard shortcuts (Escape closes modal, "/" focuses search)
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !elGitHubModal.classList.contains("hidden")) {
      closeGitHubModal();
      return;
    }
    const tag = document.activeElement?.tagName;
    if (
      e.key === "/" &&
      elGitHubModal.classList.contains("hidden") &&
      tag !== "INPUT" &&
      tag !== "TEXTAREA" &&
      tag !== "SELECT"
    ) {
      e.preventDefault();
      elSearch.focus();
      elSearch.select();
    }
  });

  // Auto-push pending changes when tablet regains internet connectivity
  window.addEventListener("online", () => {
    if (state.github.token && hasPendingLocalChanges()) {
      syncReadStatusWithGitHub({ silent: true }).catch(() => {
        // retry on next action
      });
    }
  });

  // --- Register PWA Service Worker (strictly relative `./` path) ---
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("./sw.js", { scope: "./" }).catch(() => {
        // non-fatal if SW cannot register on unsupported context
      });
    });
  }

  // --- Boot ---
  loadCatalogAndStatus();
})();
