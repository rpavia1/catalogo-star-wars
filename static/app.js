"use strict";

(() => {
  const state = {
    q: "",
    era: "",
    item_type: "",
    source: "",
    read_status: "all",
    sort: "chronology",
    include_inaccessible: false,
    missing_date_only: false,
    viewMode: localStorage.getItem("sw_catalog_view_mode") === "grid" ? "grid" : "table",
    showThumbs: localStorage.getItem("sw_catalog_show_thumbs") !== "false",
    page: 1,
    page_size: 100,
    total: 0,
    total_pages: 1,
    currentItems: [],
    selectedIds: new Set(),
    meta: null,
    config: null,
    editingItem: null,
    stagedCoverBase64: null,
    wikiPreview: null,
    reorderingItem: null,
    reorderTarget: null, // null = not chosen yet; { id: null } = move to start; { id: N, ... } = after item N
    reorderPreview: null,
    activeJobId: null,
    txtScan: null,
    activeTab: "catalog",
    timeline: {
      q: "",
      status: "all",
      code: "all",
      has_date: "all",
      uncertain_only: false,
      page: 1,
      page_size: 100,
      total: 0,
      total_pages: 1,
      items: [],
      summary: null,
      selectedIds: new Set(),
      selectAllFiltered: false,
      linkingEntry: null,
      linkSelectedMap: new Map(), // catalog_item.id -> item object
      updates: null,
      activeUpdTab: "a",
      updatesCollapsed: false,
      pendingReorder: null,
    },
    inbox: { path: "", files: [], eras: [] },
    inboxSelectedFile: null,
    inboxTarget: null, // null = not chosen; { id: null } = start; { id: N, ... } = after item N
    inboxPreview: null,
    inboxUrlAutoFilledFor: null,
  };

  let activeController = null;
  let searchTimer = null;
  let targetSearchTimer = null;
  let inboxTargetSearchTimer = null;
  let inboxPreviewTimer = null;
  let batchPreviewTimer = null;
  let tlSearchTimer = null;
  let tlLinkSearchTimer = null;
  let tlController = null;
  let activeJobPoll = null;

  // DOM elements — main view
  const elHeaderSummary = document.getElementById("header-summary");
  const elHeaderDataRoot = document.getElementById("header-data-root");
  const elPathStatusDot = document.getElementById("path-status-dot");

  const elSearch = document.getElementById("filter-search");
  const elClearSearch = document.getElementById("btn-clear-search");
  const elEra = document.getElementById("filter-era");
  const elType = document.getElementById("filter-type");
  const elSource = document.getElementById("filter-source");
  const elReadStatus = document.getElementById("filter-read-status");
  const elSort = document.getElementById("filter-sort");
  const elToggleInacc = document.getElementById("toggle-inaccessible");
  const elToggleMissingDate = document.getElementById("toggle-missing-date");
  const elToggleThumbs = document.getElementById("toggle-thumbs");
  const elToggleThumbsWrap = document.getElementById("toggle-thumbs-wrap");
  const elCountInacc = document.getElementById("count-inaccessible");
  const elCountMissingDate = document.getElementById("count-missing-date");
  const elResetFilters = document.getElementById("btn-reset-filters");
  const elResultsCounter = document.getElementById("results-counter");
  const elPageSize = document.getElementById("select-page-size");

  const elBtnViewTable = document.getElementById("btn-view-table");
  const elBtnViewGrid = document.getElementById("btn-view-grid");
  const elTableViewWrap = document.getElementById("table-view-wrap");
  const elGridViewWrap = document.getElementById("grid-view-wrap");
  const elCatalogGrid = document.getElementById("catalog-grid");
  const elSelectAllPage = document.getElementById("select-all-page");
  const elSelectionBar = document.getElementById("selection-bar");
  const elSelectionCountLabel = document.getElementById("selection-count-label");
  const elBtnEnrichSelected = document.getElementById("btn-enrich-selected");
  const elBtnSelectPage = document.getElementById("btn-select-page");
  const elBtnClearSelection = document.getElementById("btn-clear-selection");

  const elTbody = document.getElementById("catalog-tbody");
  const elPaginationInfo = document.getElementById("pagination-info");
  const elPageIndicator = document.getElementById("page-indicator");
  const elFirstPage = document.getElementById("btn-first-page");
  const elPrevPage = document.getElementById("btn-prev-page");
  const elNextPage = document.getElementById("btn-next-page");
  const elLastPage = document.getElementById("btn-last-page");

  // Header tool buttons & navigation tabs
  const elBtnOpenEnrichModal = document.getElementById("btn-open-enrich-modal");
  const elBtnOpenDriveSync = document.getElementById("btn-open-drive-sync");
  const elBtnOpenGitHubPublish = document.getElementById("btn-open-github-publish");
  const elBtnOpenSeriesModal = document.getElementById("btn-open-series-modal");
  const elBtnReapplyDates = document.getElementById("btn-reapply-dates");
  const elBtnOpenTxtCleanup = document.getElementById("btn-open-txt-cleanup");
  const elBtnOpenSettings = document.getElementById("btn-open-settings");

  const elTabBtnCatalog = document.getElementById("tab-btn-catalog");
  const elTabBtnInbox = document.getElementById("tab-btn-inbox");
  const elTabBtnTimeline = document.getElementById("tab-btn-timeline");
  const elInboxCountBadge = document.getElementById("inbox-count-badge");
  const elTimelinePendingBadge = document.getElementById("timeline-pending-badge");
  const elViewCatalog = document.getElementById("view-catalog");
  const elViewInbox = document.getElementById("view-inbox");
  const elViewTimeline = document.getElementById("view-timeline");

  // Timeline Wookieepedia view & manual link modal elements
  const elTlLastSync = document.getElementById("tl-last-sync");
  const elTlPreserveReviewed = document.getElementById("tl-preserve-reviewed");
  const elBtnTlCheckUpdates = document.getElementById("btn-tl-check-updates");
  const elBtnTlSync = document.getElementById("btn-tl-sync");
  const elTlUpdatesBody = document.getElementById("tl-updates-body");
  const elTlUpdatesMetaNote = document.getElementById("tl-updates-meta-note");
  const elBtnTlToggleUpdates = document.getElementById("btn-tl-toggle-updates");
  const elTlUpdTabA = document.getElementById("tl-upd-tab-a");
  const elTlUpdTabB = document.getElementById("tl-upd-tab-b");
  const elTlUpdTabC = document.getElementById("tl-upd-tab-c");
  const elTlUpdBadgeA = document.getElementById("tl-upd-badge-a");
  const elTlUpdBadgeB = document.getElementById("tl-upd-badge-b");
  const elTlUpdBadgeC = document.getElementById("tl-upd-badge-c");
  const elTlUpdPaneA = document.getElementById("tl-upd-pane-a");
  const elTlUpdPaneB = document.getElementById("tl-upd-pane-b");
  const elTlUpdPaneC = document.getElementById("tl-upd-pane-c");
  const elTlUpdListA = document.getElementById("tl-upd-list-a");
  const elTlUpdListB = document.getElementById("tl-upd-list-b");
  const elTlUpdListC = document.getElementById("tl-upd-list-c");
  const elTlReorderModal = document.getElementById("tl-reorder-modal");
  const elTlReorderSourceMeta = document.getElementById("tl-reorder-source-meta");
  const elTlReorderTargetBox = document.getElementById("tl-reorder-target-box");
  const elTlReorderPreviewSummary = document.getElementById("tl-reorder-preview-summary");
  const elTlReorderPreviewError = document.getElementById("tl-reorder-preview-error");
  const elTlReorderPreviewEraWarn = document.getElementById("tl-reorder-preview-era-warn");
  const elTlReorderPreviewList = document.getElementById("tl-reorder-preview-list");
  const elBtnTlConfirmReorder = document.getElementById("btn-tl-confirm-reorder");
  const elTlSummaryGrid = document.getElementById("tl-summary-grid");
  const elTlStatMatched = document.getElementById("tl-stat-matched");
  const elTlStatProbable = document.getElementById("tl-stat-probable");
  const elTlStatUnreviewed = document.getElementById("tl-stat-unreviewed");
  const elTlStatIgnored = document.getElementById("tl-stat-ignored");
  const elTlStatMissing = document.getElementById("tl-stat-missing");
  const elTlFilterSearch = document.getElementById("tl-filter-search");
  const elBtnTlClearSearch = document.getElementById("btn-tl-clear-search");
  const elTlFilterStatus = document.getElementById("tl-filter-status");
  const elTlFilterCode = document.getElementById("tl-filter-code");
  const elTlFilterDate = document.getElementById("tl-filter-date");
  const elTlToggleUncertain = document.getElementById("tl-toggle-uncertain");
  const elTlCountUncertain = document.getElementById("tl-count-uncertain");
  const elBtnTlSelectAllFiltered = document.getElementById("btn-tl-select-all-filtered");
  const elTlFilteredCountBtn = document.getElementById("tl-filtered-count-btn");
  const elBtnTlResetFilters = document.getElementById("btn-tl-reset-filters");
  const elTlResultsCounter = document.getElementById("tl-results-counter");
  const elTlPageSize = document.getElementById("tl-page-size");
  const elTlSelectionBar = document.getElementById("tl-selection-bar");
  const elTlSelectionLabel = document.getElementById("tl-selection-label");
  const elBtnTlBulkConfirm = document.getElementById("btn-tl-bulk-confirm");
  const elBtnTlBulkIgnore = document.getElementById("btn-tl-bulk-ignore");
  const elBtnTlBulkMissing = document.getElementById("btn-tl-bulk-missing");
  const elBtnTlBulkUnreviewed = document.getElementById("btn-tl-bulk-unreviewed");
  const elBtnTlClearSelection = document.getElementById("btn-tl-clear-selection");
  const elTlSelectPage = document.getElementById("tl-select-page");
  const elTlTbody = document.getElementById("tl-tbody");
  const elTlPaginationInfo = document.getElementById("tl-pagination-info");
  const elTlPageIndicator = document.getElementById("tl-page-indicator");
  const elBtnTlFirst = document.getElementById("btn-tl-first");
  const elBtnTlPrev = document.getElementById("btn-tl-prev");
  const elBtnTlNext = document.getElementById("btn-tl-next");
  const elBtnTlLast = document.getElementById("btn-tl-last");

  const elTlLinkModal = document.getElementById("tl-link-modal");
  const elTlLinkEntryMeta = document.getElementById("tl-link-entry-meta");
  const elTlLinkSelectedChips = document.getElementById("tl-link-selected-chips");
  const elTlLinkSearchInput = document.getElementById("tl-link-search-input");
  const elTlLinkResults = document.getElementById("tl-link-results");
  const elBtnTlSaveLink = document.getElementById("btn-tl-save-link");

  // Inbox view elements
  const elInboxPathDisplay = document.getElementById("inbox-path-display");
  const elBtnInboxOpenFolder = document.getElementById("btn-inbox-open-folder");
  const elBtnInboxRefresh = document.getElementById("btn-inbox-refresh");
  const elInboxFilesSummary = document.getElementById("inbox-files-summary");
  const elInboxFileList = document.getElementById("inbox-file-list");
  const elInboxForm = document.getElementById("inbox-ingest-form");
  const elInboxSelectedFileLabel = document.getElementById("inbox-selected-file-label");
  const elBtnInboxCancelSelect = document.getElementById("btn-inbox-cancel-select");
  const elInboxTitle = document.getElementById("inbox-title");
  const elInboxFilenamePreview = document.getElementById("inbox-filename-preview");
  const elInboxSource = document.getElementById("inbox-source");
  const elInboxSourceDropdown = document.getElementById("inbox-source-dropdown");
  const elInboxUrl = document.getElementById("inbox-url");
  const elInboxUrlPreview = document.getElementById("inbox-url-preview");
  const elInboxUrlHint = document.getElementById("inbox-url-autofill-hint");
  const elInboxType = document.getElementById("inbox-type");
  const elInboxEra = document.getElementById("inbox-era");
  const elInboxPubDatePicker = document.getElementById("inbox-pubdate-picker");
  const elInboxPubDateText = document.getElementById("inbox-pubdate-text");
  const elInboxYearNumber = document.getElementById("inbox-year-number");
  const elInboxYearMode = document.getElementById("inbox-year-mode");
  const elInboxTargetSearch = document.getElementById("inbox-target-search");
  const elBtnInboxInsertStart = document.getElementById("btn-inbox-insert-start");
  const elInboxTargetResults = document.getElementById("inbox-target-results");
  const elInboxSelectedTarget = document.getElementById("inbox-selected-target");
  const elInboxShareRow = document.getElementById("inbox-share-row");
  const elInboxShareCheckbox = document.getElementById("inbox-share-checkbox");
  const elInboxPreviewBox = document.getElementById("inbox-preview-box");
  const elInboxNeighbors = document.getElementById("inbox-neighbors");
  const elInboxPreviewSummary = document.getElementById("inbox-preview-summary");
  const elInboxPreviewError = document.getElementById("inbox-preview-error");
  const elInboxPreviewList = document.getElementById("inbox-preview-list");
  const elBtnInboxResetForm = document.getElementById("btn-inbox-reset-form");
  const elBtnInboxConfirm = document.getElementById("btn-inbox-confirm");

  // Edit Item / Ficha Modal
  const elEditModal = document.getElementById("edit-item-modal");
  const elEditItemMeta = document.getElementById("edit-item-meta");
  const elEditReadStatusBtn = document.getElementById("edit-read-status-btn");
  const elEditCoverFrame = document.getElementById("edit-cover-frame");
  const elEditCoverImg = document.getElementById("edit-cover-img");
  const elEditCoverPlaceholder = document.getElementById("edit-cover-placeholder");
  const elEditCoverFileInput = document.getElementById("edit-cover-file-input");
  const elBtnRemoveCover = document.getElementById("btn-remove-cover");
  const elEditCoverStagedHint = document.getElementById("edit-cover-staged-hint");
  const elEditMetadataForm = document.getElementById("edit-metadata-form");
  const elEditAuthorInput = document.getElementById("edit-author-input");
  const elEditWikiUrlInput = document.getElementById("edit-wiki-url-input");
  const elEditWikiUrlLink = document.getElementById("edit-wiki-url-link");
  const elEditCoverUrlInput = document.getElementById("edit-cover-url-input");
  const elBtnSaveMetadata = document.getElementById("btn-save-metadata");
  const elWikiSearchInput = document.getElementById("wiki-search-input");
  const elBtnWikiPreview = document.getElementById("btn-wiki-preview");
  const elWikiPreviewCard = document.getElementById("wiki-preview-card");
  const elWikiCandidateRow = document.getElementById("wiki-candidate-row");
  const elWikiCandidateSelect = document.getElementById("wiki-candidate-select");
  const elWikiPreviewImg = document.getElementById("wiki-preview-img");
  const elWikiPreviewNoImg = document.getElementById("wiki-preview-noimg");
  const elWikiPreviewPageTitle = document.getElementById("wiki-preview-page-title");
  const elWikiPreviewPageLink = document.getElementById("wiki-preview-page-link");
  const elWikiPreviewAuthor = document.getElementById("wiki-preview-author");
  const elWikiPreviewLegendsWarn = document.getElementById("wiki-preview-legends-warn");
  const elWikiApplyCover = document.getElementById("wiki-apply-cover");
  const elWikiApplyAuthor = document.getElementById("wiki-apply-author");
  const elWikiApplyUrl = document.getElementById("wiki-apply-url");
  const elBtnWikiApply = document.getElementById("btn-wiki-apply");
  const elEditTitleForm = document.getElementById("edit-title-form");
  const elEditTitleInput = document.getElementById("edit-title-input");
  const elEditFilenamePreviewBox = document.getElementById("edit-filename-preview-box");
  const elEditFilenamePreview = document.getElementById("edit-filename-preview");
  const elBtnSaveTitle = document.getElementById("btn-save-title");
  const elEditDateForm = document.getElementById("edit-date-form");
  const elEditDatePicker = document.getElementById("edit-date-picker");
  const elEditDateText = document.getElementById("edit-date-text");
  const elBtnClearDate = document.getElementById("btn-clear-date");
  const elBtnSaveDate = document.getElementById("btn-save-date");
  const elEditYearForm = document.getElementById("edit-year-form");
  const elEditYearNumber = document.getElementById("edit-year-number");
  const elEditYearMode = document.getElementById("edit-year-mode");
  const elBtnSaveYear = document.getElementById("btn-save-year");

  // Series Bulk Edit Modal
  const elSeriesModal = document.getElementById("series-modal");
  const elSeriesForm = document.getElementById("series-rename-form");
  const elSeriesOldSelect = document.getElementById("series-old-select");
  const elSeriesNewInput = document.getElementById("series-new-input");
  const elSeriesUrlInput = document.getElementById("series-url-input");
  const elSeriesUrlPreview = document.getElementById("series-url-preview");
  const elSeriesMergeWarn = document.getElementById("series-merge-warning");
  const elBtnSaveSeries = document.getElementById("btn-save-series");

  // Reorder Modal
  const elReorderModal = document.getElementById("reorder-modal");
  const elReorderSourceMeta = document.getElementById("reorder-source-meta");
  const elReorderTargetSearch = document.getElementById("reorder-target-search");
  const elBtnMoveToStart = document.getElementById("btn-move-to-start");
  const elReorderTargetResults = document.getElementById("reorder-target-results");
  const elReorderSelectedTarget = document.getElementById("reorder-selected-target");
  const elReorderShareRow = document.getElementById("reorder-share-row");
  const elReorderShareCheckbox = document.getElementById("reorder-share-checkbox");
  const elReorderPreviewBox = document.getElementById("reorder-preview-box");
  const elReorderPreviewSummary = document.getElementById("reorder-preview-summary");
  const elReorderPreviewError = document.getElementById("reorder-preview-error");
  const elReorderPreviewEraWarn = document.getElementById("reorder-preview-era-warn");
  const elReorderPreviewList = document.getElementById("reorder-preview-list");
  const elBtnConfirmReorder = document.getElementById("btn-confirm-reorder");

  // Job Progress & Confirm Reapply Modals
  const elConfirmDatesModal = document.getElementById("confirm-dates-modal");
  const elBtnStartReapplyDates = document.getElementById("btn-start-reapply-dates");
  const elDriveSyncModal = document.getElementById("drive-sync-modal");
  const elDriveDiagCreds = document.getElementById("drive-diag-creds");
  const elDriveDiagToken = document.getElementById("drive-diag-token");
  const elDriveDiagCoverage = document.getElementById("drive-diag-coverage");
  const elDriveSyncHint = document.getElementById("drive-sync-hint");
  const elBtnStartDriveSync = document.getElementById("btn-start-drive-sync");
  const elGitHubPublishModal = document.getElementById("github-publish-modal");
  const elGhDiagGit = document.getElementById("gh-diag-git");
  const elGhDiagRepo = document.getElementById("gh-diag-repo");
  const elGhDiagChanges = document.getElementById("gh-diag-changes");
  const elGhDiagDrive = document.getElementById("gh-diag-drive");
  const elGhDiagPages = document.getElementById("gh-diag-pages");
  const elGhIncludeSourceCheckbox = document.getElementById("gh-include-source-checkbox");
  const elGhPublishHint = document.getElementById("gh-publish-hint");
  const elBtnStartGitHubPublish = document.getElementById("btn-start-github-publish");
  const elJobModal = document.getElementById("job-modal");
  const elJobModalTitle = document.getElementById("job-modal-title");
  const elJobMessage = document.getElementById("job-message");
  const elJobProgressFill = document.getElementById("job-progress-fill");
  const elJobCounter = document.getElementById("job-counter");
  const elJobPercent = document.getElementById("job-percent");
  const elJobResultBox = document.getElementById("job-result-box");
  const elBtnCancelJob = document.getElementById("btn-cancel-job");
  const elBtnCloseJobModal = document.getElementById("btn-close-job-modal");

  // Batch Wookieepedia Enrichment Modal
  const elEnrichBatchModal = document.getElementById("enrich-batch-modal");
  const elEnrichBatchForm = document.getElementById("enrich-batch-form");
  const elBatchScopeSelect = document.getElementById("batch-scope-select");
  const elBatchSourceField = document.getElementById("batch-source-field");
  const elBatchSourceSelect = document.getElementById("batch-source-select");
  const elBatchEraField = document.getElementById("batch-era-field");
  const elBatchEraSelect = document.getElementById("batch-era-select");
  const elBatchSelectedField = document.getElementById("batch-selected-field");
  const elBatchSelectedSummary = document.getElementById("batch-selected-summary");
  const elBatchLimitInput = document.getElementById("batch-limit-input");
  const elBatchPauseSelect = document.getElementById("batch-pause-select");
  const elBatchFetchCover = document.getElementById("batch-fetch-cover");
  const elBatchFetchAuthor = document.getElementById("batch-fetch-author");
  const elBatchUpdateUrl = document.getElementById("batch-update-url");
  const elBatchOnlyMissing = document.getElementById("batch-only-missing");
  const elBatchOnlyAccessible = document.getElementById("batch-only-accessible");
  const elBatchPreviewSummary = document.getElementById("batch-preview-summary");
  const elBatchPreviewList = document.getElementById("batch-preview-list");
  const elBtnStartBatchEnrich = document.getElementById("btn-start-batch-enrich");

  // Empty .txt Cleanup Modal
  const elTxtCleanupModal = document.getElementById("txt-cleanup-modal");
  const elTxtCleanupSummary = document.getElementById("txt-cleanup-summary");
  const elTxtDiskSection = document.getElementById("txt-disk-section");
  const elTxtEmptyFilesList = document.getElementById("txt-empty-files-list");
  const elBtnTxtSelectAll = document.getElementById("btn-txt-select-all");
  const elBtnTxtSelectNone = document.getElementById("btn-txt-select-none");
  const elBtnTxtRescan = document.getElementById("btn-txt-rescan");
  const elTxtDbSection = document.getElementById("txt-db-section");
  const elTxtRemoveDbCheckbox = document.getElementById("txt-remove-db-checkbox");
  const elTxtDbRecordsList = document.getElementById("txt-db-records-list");
  const elTxtNonEmptyInfo = document.getElementById("txt-non-empty-info");
  const elBtnConfirmTxtCleanup = document.getElementById("btn-confirm-txt-cleanup");

  // Settings Modal
  const elSettingsModal = document.getElementById("settings-modal");
  const elSettingsForm = document.getElementById("settings-form");
  const elInputDataRoot = document.getElementById("input-data-root");
  const elDiagDataRoot = document.getElementById("diag-data-root");
  const elDiagCanon = document.getElementById("diag-canon");
  const elDiagCovers = document.getElementById("diag-covers");
  const elDiagIndex = document.getElementById("diag-index");
  const elDiagDb = document.getElementById("diag-db");
  const elDiagBackups = document.getElementById("diag-backups");

  const elToastContainer = document.getElementById("toast-container");
  const numberFmt = new Intl.NumberFormat("es-ES");
  const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

  function showToast(message, variant = "info") {
    const toast = document.createElement("div");
    toast.className = `toast${variant !== "info" ? ` toast-${variant}` : ""}`;
    toast.textContent = message;
    elToastContainer.appendChild(toast);
    window.setTimeout(() => toast.remove(), 4200);
  }

  function formatNumber(n) {
    return numberFmt.format(n);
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

  const ERA_SVG_ICONS = {
    // High Republic starburst / crossguard crest
    "era-high-republic":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M8 1.5l1.6 4.4 4.4 1.6-4.4 1.6L8 13.5l-1.6-4.4L2 7.5l4.4-1.6L8 1.5Z" stroke="currentColor" stroke-width="1.35" stroke-linejoin="round"/></svg>',
    // Galactic Republic 8-spoke wheel
    "era-fall-republic":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="8" r="5.5" stroke="currentColor" stroke-width="1.3"/><circle cx="8" cy="8" r="2" stroke="currentColor" stroke-width="1.2"/><path d="M8 2.5v3.5M8 10v3.5M2.5 8H6M10 8h3.5M4.1 4.1l2.4 2.4M9.5 9.5l2.4 2.4M11.9 4.1L9.5 6.5M6.5 9.5l-2.4 2.4" stroke="currentColor" stroke-width="1.1"/></svg>',
    // Imperial 6-spoke hex crest
    "era-imperial":
      '<svg class="badge-svg" viewBox="0 0 16 16" fill="none" aria-hidden="true"><polygon points="8,1.8 13.4,4.9 13.4,11.1 8,14.2 2.6,11.1 2.6,4.9" stroke="currentColor" stroke-width="1.35"/><circle cx="8" cy="8" r="2.1" stroke="currentColor" stroke-width="1.2"/><path d="M8 2v3.8M8 10.2V14M2.8 5l3.3 1.9M9.9 9.1l3.3 1.9M13.2 5L9.9 6.9M6.1 9.1L2.8 11" stroke="currentColor" stroke-width="1.15"/></svg>',
    // New Republic / Rebel Starbird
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

  // Client-side mirror of app/sanitizer.py for instant live filename preview
  function sanitizeFilenamePart(text) {
    let cleaned = String(text || "")
      .replace(/[\xa0\u2000-\u200b\u202f\u205f\u3000\ufeff]/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    if (!cleaned) return "";
    cleaned = cleaned.replace(/\s*:\s*/g, " - ");
    cleaned = cleaned.replace(/\s*[/\\]\s*/g, "-");
    cleaned = cleaned.replace(/"/g, "'");
    cleaned = cleaned.replace(/[?*<>|]/g, "");
    cleaned = cleaned.replace(/\s+/g, " ").trim().replace(/[ .]+$/, "");
    return cleaned;
  }

  function effectiveExtension(item) {
    if (item.extension && item.extension !== ".") return item.extension;
    if (item.current_filename) {
      const m = item.current_filename.match(/\.([a-zA-Z0-9]{1,5})$/);
      if (m) return m[1];
    }
    return "";
  }

  function closeModalById(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("hidden");
  }

  function isAnyModalOpen() {
    return [
      elEditModal,
      elSeriesModal,
      elReorderModal,
      elJobModal,
      elConfirmDatesModal,
      elDriveSyncModal,
      elGitHubPublishModal,
      elEnrichBatchModal,
      elTxtCleanupModal,
      elTlLinkModal,
      elTlReorderModal,
      elSettingsModal,
    ].some((m) => !m.classList.contains("hidden"));
  }

  function updateResetButtonVisibility() {
    const hasFilter = Boolean(
      state.q ||
        state.era ||
        state.item_type ||
        state.source ||
        state.read_status !== "all" ||
        state.include_inaccessible ||
        state.missing_date_only ||
        state.sort !== "chronology"
    );
    elResetFilters.classList.toggle("hidden", !hasFilter);
    elClearSearch.classList.toggle("hidden", !state.q);
  }

  function updateReadStatusOptions() {
    if (!state.meta) return;
    const t = state.meta.totals;
    const readCount = state.include_inaccessible ? t.read_all : t.read_accessible;
    const unreadCount = state.include_inaccessible ? t.unread_all : t.unread_accessible;
    const cur = state.read_status;
    elReadStatus.innerHTML = "";
    const opts = [
      ["all", "Lectura: Todos"],
      ["read", `Leídos / Vistos (${formatNumber(readCount || 0)})`],
      ["unread", `Pendientes (${formatNumber(unreadCount || 0)})`],
    ];
    for (const [val, label] of opts) {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      elReadStatus.appendChild(opt);
    }
    elReadStatus.value = cur;
  }

  function updateMissingDateCountLabel() {
    if (!state.meta) return;
    const count = state.include_inaccessible
      ? state.meta.totals.missing_date_all
      : state.meta.totals.missing_date_accessible;
    elCountMissingDate.textContent = `(${count})`;
  }

  // --- Config & Meta ---

  async function loadConfig() {
    try {
      const res = await fetch("/api/config");
      if (!res.ok) throw new Error("No se pudo leer config.json");
      const cfg = await res.json();
      state.config = cfg;
      renderConfig(cfg);
    } catch (err) {
      elHeaderDataRoot.textContent = "Error al leer config.json";
      elPathStatusDot.className = "status-dot warn";
      showToast(err.message, "error");
    }
  }

  function renderConfig(cfg) {
    elHeaderDataRoot.textContent = cfg.data_root;
    elHeaderDataRoot.title = cfg.data_root;
    const allOk = cfg.data_root_exists && cfg.canon_exists;
    elPathStatusDot.className = `status-dot ${allOk ? "ok" : "warn"}`;

    elInputDataRoot.value = cfg.data_root;
    renderDiagLine(elDiagDataRoot, cfg.data_root_exists, cfg.data_root);
    renderDiagLine(elDiagCanon, cfg.canon_exists, cfg.canon_dir);
    if (elDiagCovers) {
      renderDiagLine(elDiagCovers, Boolean(cfg.covers_exists), cfg.covers_dir || "");
    }
    renderDiagLine(elDiagIndex, cfg.index_exists, cfg.index_path);
    elDiagDb.textContent = cfg.db_path;
    elDiagBackups.textContent = `${cfg.backups_count} / 15 copia(s) en ${cfg.backups_dir}${
      cfg.latest_backup ? ` (última: ${cfg.latest_backup})` : ""
    }`;
  }

  function renderDiagLine(el, isOk, pathText) {
    el.innerHTML = "";
    const badge = document.createElement("span");
    badge.className = isOk ? "diag-ok" : "diag-err";
    badge.textContent = isOk ? "OK" : "No encontrada";
    el.appendChild(badge);
    el.appendChild(document.createTextNode(pathText));
  }

  async function loadMeta() {
    try {
      const res = await fetch("/api/meta");
      if (!res.ok) throw new Error("Error cargando metadatos del catálogo");
      const meta = await res.json();
      state.meta = meta;

      if (elHeaderSummary) {
        elHeaderSummary.textContent = "";
      }
      elCountInacc.textContent = `(${meta.totals.inaccessible})`;
      updateMissingDateCountLabel();
      updateReadStatusOptions();

      // Preserve current dropdown selections while rebuilding options
      const curEra = state.era;
      const curType = state.item_type;
      const curSource = state.source;

      elEra.innerHTML = `<option value="">Todas las eras</option>`;
      for (const era of meta.eras) {
        const opt = document.createElement("option");
        opt.value = era.value;
        opt.textContent = `${era.label || era.value} (${formatNumber(era.count)})`;
        elEra.appendChild(opt);
      }
      elEra.value = curEra;

      elType.innerHTML = `<option value="">Todos los tipos</option>`;
      for (const t of meta.types) {
        const opt = document.createElement("option");
        opt.value = t.value;
        opt.textContent = `${t.label} (${formatNumber(t.count)})`;
        elType.appendChild(opt);
      }
      elType.value = curType;

      elSource.innerHTML = `<option value="">Todas las series</option>`;
      const noneOpt = document.createElement("option");
      noneOpt.value = "__NONE__";
      noneOpt.textContent = `Sin serie (-) (${formatNumber(meta.totals.no_source)})`;
      elSource.appendChild(noneOpt);
      for (const s of meta.sources) {
        const opt = document.createElement("option");
        opt.value = s.value;
        opt.textContent = `${s.value} (${formatNumber(s.count)})`;
        elSource.appendChild(opt);
      }
      elSource.value = curSource;
    } catch (err) {
      if (elHeaderSummary) elHeaderSummary.textContent = "Error al cargar el catálogo";
      showToast(err.message, "error");
    }
  }

  // --- Items Table ---

  async function loadItems() {
    if (activeController) activeController.abort();
    activeController = new AbortController();
    updateResetButtonVisibility();

    const params = new URLSearchParams();
    if (state.q) params.set("q", state.q);
    if (state.era) params.set("era", state.era);
    if (state.item_type) params.set("item_type", state.item_type);
    if (state.source) params.set("source", state.source);
    if (state.read_status && state.read_status !== "all") params.set("read_status", state.read_status);
    params.set("sort", state.sort);
    params.set("include_inaccessible", String(state.include_inaccessible));
    params.set("missing_date_only", String(state.missing_date_only));
    params.set("page", String(state.page));
    params.set("page_size", String(state.page_size));

    try {
      const res = await fetch(`/api/items?${params.toString()}`, {
        signal: activeController.signal,
      });
      if (!res.ok) throw new Error("No se pudieron cargar los registros");
      const data = await res.json();

      state.total = data.total;
      state.page = data.page;
      state.total_pages = data.total_pages;
      state.currentItems = data.items || [];

      renderCatalog(state.currentItems);
      renderPagination(data);
    } catch (err) {
      if (err.name === "AbortError") return;
      elTbody.innerHTML = `<tr><td colspan="9" class="empty-cell">Error al consultar el catálogo.</td></tr>`;
      elCatalogGrid.innerHTML = `<div class="grid-empty">Error al consultar el catálogo.</div>`;
      showToast(err.message, "error");
    }
  }

  function createIconButton(title, svgHtml, onClick) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-row-icon";
    btn.title = title;
    btn.setAttribute("aria-label", title);
    btn.innerHTML = svgHtml;
    btn.addEventListener("click", onClick);
    return btn;
  }

  const ICON_OPEN =
    '<svg class="open-icon" viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M11 4h5v5m0-5L9 11M8 5H5a1.5 1.5 0 0 0-1.5 1.5v8A1.5 1.5 0 0 0 5 16h8a1.5 1.5 0 0 0 1.5-1.5V12" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const ICON_FOLDER =
    '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M2.5 5.5A1.5 1.5 0 0 1 4 4h3.4c.4 0 .78.16 1.06.44l1.1 1.1c.28.28.66.46 1.06.46H16a1.5 1.5 0 0 1 1.5 1.5v7A1.5 1.5 0 0 1 16 16H4a1.5 1.5 0 0 1-1.5-1.5v-9Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
  const ICON_EDIT =
    '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M13.8 3.2a1.75 1.75 0 0 1 2.48 2.48L7.4 14.56l-3.4.92.92-3.4 8.88-8.88Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/></svg>';
  const ICON_REORDER =
    '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M6.5 4.5v11m0-11L4 7m2.5-2.5L9 7M13.5 15.5v-11m0 11L11 13m2.5 2.5L16 13" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const ICON_CHECK =
    '<svg viewBox="0 0 20 20" fill="none" aria-hidden="true"><path d="M4.5 10.5l3.5 3.5 7.5-8" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function applyViewModeUI() {
    const isGrid = state.viewMode === "grid";
    elBtnViewTable.classList.toggle("active", !isGrid);
    elBtnViewGrid.classList.toggle("active", isGrid);
    elTableViewWrap.classList.toggle("hidden", isGrid);
    elGridViewWrap.classList.toggle("hidden", !isGrid);
    elToggleThumbsWrap.classList.toggle("hidden", isGrid);
    elToggleThumbs.checked = state.showThumbs;
  }

  function setViewMode(mode) {
    state.viewMode = mode === "grid" ? "grid" : "table";
    localStorage.setItem("sw_catalog_view_mode", state.viewMode);
    applyViewModeUI();
    renderCatalog(state.currentItems);
  }

  function updateSelectionBar() {
    const count = state.selectedIds.size;
    elSelectionBar.classList.toggle("hidden", count === 0);
    elSelectionCountLabel.textContent = `${formatNumber(count)} ${
      count === 1 ? "material seleccionado" : "materiales seleccionados"
    }`;
    if (elSelectAllPage) {
      const pageIds = state.currentItems.map((i) => i.id);
      const allSelected = pageIds.length > 0 && pageIds.every((id) => state.selectedIds.has(id));
      elSelectAllPage.checked = allSelected;
      elSelectAllPage.indeterminate =
        !allSelected && pageIds.some((id) => state.selectedIds.has(id));
    }
  }

  function toggleItemSelection(itemId, checked) {
    if (checked) {
      state.selectedIds.add(itemId);
    } else {
      state.selectedIds.delete(itemId);
    }
    updateSelectionBar();
  }

  async function handleToggleReadStatus(item, triggerBtn) {
    const nextStatus = item.read_status === "read" ? "unread" : "read";
    if (triggerBtn) triggerBtn.disabled = true;
    try {
      const res = await fetch(`/api/items/${item.id}/read-status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ read_status: nextStatus }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo actualizar el estado de lectura");

      item.read_status = data.read_status;
      for (const cur of state.currentItems) {
        if (cur.id === item.id) cur.read_status = data.read_status;
      }
      if (state.editingItem && state.editingItem.id === item.id) {
        state.editingItem.read_status = data.read_status;
        syncEditReadStatusButton();
      }
      showToast(
        data.read_status === "read"
          ? `Marcado como Leído / Visto: «${item.title}»`
          : `Marcado como Pendiente: «${item.title}»`,
        "success"
      );
      await loadMeta();
      if (state.read_status !== "all") {
        await loadItems();
      } else {
        renderCatalog(state.currentItems);
      }
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  function renderCatalog(items) {
    applyViewModeUI();
    if (state.viewMode === "grid") {
      renderGrid(items);
    } else {
      renderTable(items);
    }
    updateSelectionBar();
  }

  function renderTable(items) {
    if (!items.length) {
      elTbody.innerHTML = `<tr><td colspan="9" class="empty-cell">No hay registros que coincidan con los filtros actuales.</td></tr>`;
      return;
    }

    const fragment = document.createDocumentFragment();

    for (const item of items) {
      const tr = document.createElement("tr");
      if (!item.is_accessible) tr.className = "row-inaccessible";

      // 0. Selection checkbox
      const tdSel = document.createElement("td");
      tdSel.className = "col-select";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = state.selectedIds.has(item.id);
      cb.setAttribute("aria-label", `Seleccionar ${item.title}`);
      cb.addEventListener("change", () => toggleItemSelection(item.id, cb.checked));
      tdSel.appendChild(cb);
      tr.appendChild(tdSel);

      // 1. Order
      const tdOrder = document.createElement("td");
      tdOrder.className = "col-order";
      const orderBadge = document.createElement("span");
      orderBadge.className = `order-badge${item.is_accessible ? "" : " inaccessible"}`;
      orderBadge.textContent = item.order_code;
      tdOrder.appendChild(orderBadge);
      tr.appendChild(tdOrder);

      // 2. Year
      const tdYear = document.createElement("td");
      tdYear.className = "col-year year-cell";
      tdYear.textContent = item.year_display || "-";
      tr.appendChild(tdYear);

      // 3. Title (+ optional Cover thumbnail + Author subline + responsive inline badges)
      const tdTitle = document.createElement("td");
      tdTitle.className = "col-title";

      const cellFlex = document.createElement("div");
      cellFlex.className = "title-cell-flex";

      if (state.showThumbs) {
        const thumbBtn = document.createElement("button");
        thumbBtn.type = "button";
        thumbBtn.className = "table-thumb-btn";
        thumbBtn.title = item.has_cover
          ? "Abrir ficha / portada del material"
          : "Sin portada — haz clic para obtener desde Wookieepedia (EN)";
        thumbBtn.addEventListener("click", () => openEditItemModal(item));
        if (item.has_cover && item.cover_url) {
          const img = document.createElement("img");
          img.src = item.cover_url;
          img.alt = "";
          img.loading = "lazy";
          thumbBtn.appendChild(img);
        } else {
          const ph = document.createElement("span");
          ph.className = "table-thumb-empty";
          ph.textContent = (item.item_type || "SW").slice(0, 3);
          thumbBtn.appendChild(ph);
        }
        cellFlex.appendChild(thumbBtn);
      }

      const textCol = document.createElement("div");
      textCol.className = "title-cell-text";

      const titleWrap = document.createElement("div");
      titleWrap.className = "title-wrap";

      if (item.is_accessible) {
        const btnTitle = document.createElement("button");
        btnTitle.type = "button";
        btnTitle.className = "title-link";
        btnTitle.textContent = item.title;
        btnTitle.title = `Abrir archivo: ${item.current_filename || item.title}`;
        btnTitle.addEventListener("click", () => handleOpenFile(item));
        titleWrap.appendChild(btnTitle);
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

      if (item.source || item.item_type || item.era) {
        const inlineMeta = document.createElement("div");
        inlineMeta.className = "inline-meta-badges";
        if (item.source) {
          const srcWrap = document.createElement("span");
          srcWrap.className = "inline-source-chip";
          const srcLabel = document.createElement("span");
          srcLabel.textContent = item.source;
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

      // 4. Series / Source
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
      tdEra.className = "col-era era-cell";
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

      // 8. Actions
      const tdActions = document.createElement("td");
      tdActions.className = "col-actions actions-cell";
      const group = document.createElement("div");
      group.className = "actions-group";

      // Quick Read / Watched toggle
      const isRead = item.read_status === "read";
      const btnRead = document.createElement("button");
      btnRead.type = "button";
      btnRead.className = `btn-read-icon${isRead ? " is-read" : ""}`;
      btnRead.innerHTML = ICON_CHECK;
      btnRead.title = isRead
        ? "Leído / Visto (clic para marcar como pendiente)"
        : "Pendiente (clic para marcar como Leído / Visto)";
      btnRead.setAttribute("aria-label", btnRead.title);
      btnRead.addEventListener("click", () => handleToggleReadStatus(item, btnRead));
      group.appendChild(btnRead);

      if (item.is_accessible) {
        group.appendChild(
          createIconButton("Mostrar en el Explorador de Windows", ICON_FOLDER, () =>
            handleRevealFile(item)
          )
        );
      }

      group.appendChild(
        createIconButton("Ficha: portada, autor, Wookieepedia, título y fechas", ICON_EDIT, () =>
          openEditItemModal(item)
        )
      );

      group.appendChild(
        createIconButton("Reordenar en cronología (cascada)", ICON_REORDER, () =>
          openReorderModal(item)
        )
      );

      tdActions.appendChild(group);
      tr.appendChild(tdActions);
      fragment.appendChild(tr);
    }

    elTbody.innerHTML = "";
    elTbody.appendChild(fragment);
  }

  function renderGrid(items) {
    elCatalogGrid.innerHTML = "";
    if (!items.length) {
      elCatalogGrid.innerHTML = `<div class="grid-empty">No hay registros que coincidan con los filtros actuales.</div>`;
      return;
    }

    const fragment = document.createDocumentFragment();
    for (const item of items) {
      const isRead = item.read_status === "read";
      const card = document.createElement("article");
      card.className = `catalog-card${item.is_accessible ? "" : " card-inaccessible"}${
        isRead ? " card-read" : ""
      }`;

      // Cover area
      const coverWrap = document.createElement("div");
      coverWrap.className = "card-cover-wrap";

      const coverTrigger = document.createElement("button");
      coverTrigger.type = "button";
      coverTrigger.className = "card-cover-trigger";
      coverTrigger.title = "Abrir ficha, portada y enriquecimiento Wookieepedia (EN)";
      coverTrigger.addEventListener("click", () => openEditItemModal(item));

      if (item.has_cover && item.cover_url) {
        const img = document.createElement("img");
        img.className = "card-cover-img";
        img.src = item.cover_url;
        img.alt = item.title;
        img.loading = "lazy";
        coverTrigger.appendChild(img);
      } else {
        const ph = document.createElement("div");
        ph.className = "card-cover-placeholder";
        ph.innerHTML = `<span class="card-cover-placeholder-code">${escapeHtml(
          item.order_code
        )}</span><span class="card-cover-placeholder-title">${escapeHtml(item.title)}</span>`;
        coverTrigger.appendChild(ph);
      }
      coverWrap.appendChild(coverTrigger);

      // Top overlay: checkbox + order + read toggle
      const overlayTop = document.createElement("div");
      overlayTop.className = "card-overlay-top";

      const overlayLeft = document.createElement("div");
      overlayLeft.className = "card-overlay-left";

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "card-select-check";
      cb.checked = state.selectedIds.has(item.id);
      cb.setAttribute("aria-label", `Seleccionar ${item.title}`);
      cb.addEventListener("change", () => toggleItemSelection(item.id, cb.checked));
      overlayLeft.appendChild(cb);

      const orderPill = document.createElement("span");
      orderPill.className = `card-badge-pill${item.is_accessible ? "" : " inaccessible"}`;
      orderPill.textContent = item.order_code;
      overlayLeft.appendChild(orderPill);
      overlayTop.appendChild(overlayLeft);

      const readBtn = document.createElement("button");
      readBtn.type = "button";
      readBtn.className = `card-read-btn${isRead ? " is-read" : ""}`;
      readBtn.innerHTML = ICON_CHECK;
      readBtn.title = isRead
        ? "Leído / Visto (clic para desmarcar)"
        : "Marcar como Leído / Visto";
      readBtn.setAttribute("aria-label", readBtn.title);
      readBtn.addEventListener("click", () => handleToggleReadStatus(item, readBtn));
      overlayTop.appendChild(readBtn);

      coverWrap.appendChild(overlayTop);

      // Year pill bottom-left
      if (item.year_display && item.year_display !== "-") {
        const yearPill = document.createElement("span");
        yearPill.className = "card-year-pill";
        yearPill.textContent = item.year_display;
        coverWrap.appendChild(yearPill);
      }

      card.appendChild(coverWrap);

      // Card body: Title (clickable -> os.startfile), Series, Author
      const body = document.createElement("div");
      body.className = "card-body";

      if (item.is_accessible) {
        const titleBtn = document.createElement("button");
        titleBtn.type = "button";
        titleBtn.className = "card-title-btn";
        titleBtn.textContent = item.title;
        titleBtn.title = `Abrir archivo: ${item.current_filename || item.title}`;
        titleBtn.addEventListener("click", () => handleOpenFile(item));
        body.appendChild(titleBtn);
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
        authRow.title = `Autor / Director: ${item.author}`;
        body.appendChild(authRow);
      }

      card.appendChild(body);

      // Card footer: Type + pubdate + actions
      const footer = document.createElement("div");
      footer.className = "card-footer";

      const footerMeta = document.createElement("div");
      footerMeta.className = "card-footer-meta";
      if (item.item_type) {
        footerMeta.appendChild(buildTypeBadge(item.item_type, true));
      }
      if (item.publication_date) {
        const pub = document.createElement("span");
        pub.className = "card-pubdate";
        pub.textContent = item.publication_date;
        footerMeta.appendChild(pub);
      }
      footer.appendChild(footerMeta);

      const cardActions = document.createElement("div");
      cardActions.className = "card-actions";
      if (item.is_accessible) {
        cardActions.appendChild(
          createIconButton("Mostrar en el Explorador de Windows", ICON_FOLDER, () =>
            handleRevealFile(item)
          )
        );
      }
      cardActions.appendChild(
        createIconButton("Ficha: portada, autor, Wookieepedia y edición", ICON_EDIT, () =>
          openEditItemModal(item)
        )
      );
      cardActions.appendChild(
        createIconButton("Reordenar en cronología (cascada)", ICON_REORDER, () =>
          openReorderModal(item)
        )
      );
      footer.appendChild(cardActions);

      card.appendChild(footer);
      fragment.appendChild(card);
    }

    elCatalogGrid.appendChild(fragment);
  }

  function renderPagination(data) {
    const start = data.total === 0 ? 0 : (data.page - 1) * data.page_size + 1;
    const end = Math.min(data.page * data.page_size, data.total);

    elResultsCounter.textContent = `${formatNumber(data.total)} ${data.total === 1 ? "registro" : "registros"}`;
    elPaginationInfo.textContent =
      data.total === 0
        ? "Sin resultados"
        : `Mostrando ${formatNumber(start)}–${formatNumber(end)} de ${formatNumber(data.total)}`;
    elPageIndicator.textContent = `Página ${data.page} de ${data.total_pages}`;

    const isFirst = data.page <= 1;
    const isLast = data.page >= data.total_pages;
    elFirstPage.disabled = isFirst;
    elPrevPage.disabled = isFirst;
    elNextPage.disabled = isLast;
    elLastPage.disabled = isLast;
  }

  // --- Direct Open & Reveal ---

  async function handleOpenFile(item) {
    try {
      const res = await fetch(`/api/items/${item.id}/open`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo abrir el archivo");
      showToast(`Abriendo «${item.title}»`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function handleRevealFile(item) {
    try {
      const res = await fetch(`/api/items/${item.id}/reveal`, { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo abrir el Explorador");
      showToast(`Mostrando en el Explorador: ${item.current_filename || item.title}`, "info");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // --- Modal 1: Edit Item (Title & Publication Date) ---

  function updateFilenamePreview() {
    const item = state.editingItem;
    if (!item) return;
    if (!item.is_accessible) {
      elEditFilenamePreviewBox.classList.add("hidden");
      return;
    }
    elEditFilenamePreviewBox.classList.remove("hidden");
    const safeTitle = sanitizeFilenamePart(elEditTitleInput.value);
    const ext = effectiveExtension(item);
    const preview = safeTitle
      ? `${item.order_code}.- ${safeTitle}${ext ? `.${ext}` : ""}`
      : "—";
    elEditFilenamePreview.textContent = preview;
  }

  function syncEditReadStatusButton() {
    const item = state.editingItem;
    if (!item || !elEditReadStatusBtn) return;
    const isRead = item.read_status === "read";
    elEditReadStatusBtn.classList.toggle("is-read", isRead);
    elEditReadStatusBtn.textContent = isRead ? "✓ Leído / Visto" : "Marcar como Leído / Visto";
  }

  function updateEditCoverDisplay(srcUrl, isStaged = false) {
    if (srcUrl) {
      elEditCoverImg.src = srcUrl;
      elEditCoverImg.classList.remove("hidden");
      elEditCoverPlaceholder.classList.add("hidden");
      elEditCoverFrame.classList.add("has-cover");
    } else {
      elEditCoverImg.src = "";
      elEditCoverImg.classList.add("hidden");
      elEditCoverPlaceholder.classList.remove("hidden");
      elEditCoverFrame.classList.remove("has-cover");
    }
    elEditCoverStagedHint.classList.toggle("hidden", !isStaged);
    const hasSavedCover = Boolean(state.editingItem && state.editingItem.has_cover);
    elBtnRemoveCover.classList.toggle("hidden", !hasSavedCover && !isStaged);
  }

  function updateEditWikiUrlLink() {
    const v = elEditWikiUrlInput.value.trim();
    if (v && (v.startsWith("http://") || v.startsWith("https://"))) {
      elEditWikiUrlLink.href = v;
      elEditWikiUrlLink.classList.remove("hidden");
    } else {
      elEditWikiUrlLink.classList.add("hidden");
    }
  }

  function openEditItemModal(item) {
    state.editingItem = { ...item };
    state.stagedCoverBase64 = null;
    state.wikiPreview = null;

    elEditItemMeta.innerHTML = "";
    const badge = document.createElement("span");
    badge.className = `order-badge${item.is_accessible ? "" : " inaccessible"}`;
    badge.textContent = item.order_code;
    elEditItemMeta.appendChild(badge);

    const metaText = document.createElement("span");
    metaText.textContent = `${item.era || "Sin era"} · ${item.item_type || "Sin tipo"}${
      item.current_filename ? ` · Archivo actual: ${item.current_filename}` : " · Sin archivo en disco"
    }`;
    elEditItemMeta.appendChild(metaText);

    syncEditReadStatusButton();

    // Section 0: Cover, Author, Wookieepedia (EN)
    elEditAuthorInput.value = item.author || "";
    elEditWikiUrlInput.value = item.wookieepedia_url || "";
    elEditCoverUrlInput.value = "";
    elEditCoverFileInput.value = "";
    updateEditWikiUrlLink();
    updateEditCoverDisplay(item.has_cover ? item.cover_url : null, false);

    elWikiSearchInput.value = "";
    elWikiPreviewCard.classList.add("hidden");
    elWikiCandidateRow.classList.add("hidden");
    elWikiCandidateSelect.innerHTML = "";

    elEditTitleInput.value = item.title || "";
    updateFilenamePreview();

    const pub = item.publication_date || "";
    elEditDateText.value = pub;
    elEditDatePicker.value = ISO_DATE_RE.test(pub) ? pub : "";

    // Chronological year (BBY / ABY / UNKNOWN)
    const yNum = item.chronological_year_num;
    if (yNum === null || yNum === undefined) {
      elEditYearMode.value = "UNKNOWN";
      elEditYearNumber.value = "";
      elEditYearNumber.disabled = true;
    } else if (yNum < 0) {
      elEditYearMode.value = "BBY";
      elEditYearNumber.value = String(Math.round(Math.abs(yNum)));
      elEditYearNumber.disabled = false;
    } else {
      elEditYearMode.value = "ABY";
      elEditYearNumber.value = String(Math.round(yNum));
      elEditYearNumber.disabled = false;
    }

    elEditModal.classList.remove("hidden");
  }

  elEditReadStatusBtn.addEventListener("click", () => {
    if (state.editingItem) handleToggleReadStatus(state.editingItem, elEditReadStatusBtn);
  });

  elEditWikiUrlInput.addEventListener("input", updateEditWikiUrlLink);

  function stageCoverFile(file) {
    if (!file || !file.type.startsWith("image/")) {
      showToast("Selecciona o pega una imagen válida (JPG, PNG, WebP o GIF).", "error");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      state.stagedCoverBase64 = String(reader.result || "");
      elEditCoverUrlInput.value = "";
      updateEditCoverDisplay(state.stagedCoverBase64, true);
      showToast("Portada precargada. Pulsa «Guardar portada, autor y URL» para guardarla en Drive.", "info");
    };
    reader.readAsDataURL(file);
  }

  elEditCoverFileInput.addEventListener("change", () => {
    const file = elEditCoverFileInput.files && elEditCoverFileInput.files[0];
    if (file) stageCoverFile(file);
  });

  // Allow Ctrl+V image paste directly while the Ficha modal is open
  document.addEventListener("paste", (e) => {
    if (elEditModal.classList.contains("hidden") || !state.editingItem) return;
    const items = e.clipboardData && e.clipboardData.items;
    if (!items) return;
    for (const clipItem of items) {
      if (clipItem.type && clipItem.type.startsWith("image/")) {
        const file = clipItem.getAsFile();
        if (file) {
          e.preventDefault();
          stageCoverFile(file);
          return;
        }
      }
    }
  });

  elBtnRemoveCover.addEventListener("click", async () => {
    const item = state.editingItem;
    if (!item) return;
    if (state.stagedCoverBase64) {
      state.stagedCoverBase64 = null;
      elEditCoverFileInput.value = "";
      updateEditCoverDisplay(item.has_cover ? item.cover_url : null, false);
      return;
    }
    if (!item.has_cover) return;
    elBtnRemoveCover.disabled = true;
    try {
      const res = await fetch(`/api/items/${item.id}/cover`, { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo eliminar la portada");
      state.editingItem.has_cover = false;
      state.editingItem.cover_path = null;
      state.editingItem.cover_url = null;
      updateEditCoverDisplay(null, false);
      showToast("Portada eliminada de Portadas y SQLite.", "success");
      await Promise.all([loadMeta(), loadItems(), loadConfig()]);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnRemoveCover.disabled = false;
    }
  });

  elEditMetadataForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const item = state.editingItem;
    if (!item) return;

    const payload = {
      author: elEditAuthorInput.value.trim() || null,
      update_author: true,
      wookieepedia_url: elEditWikiUrlInput.value.trim() || null,
      update_url: true,
      cover_image_url: elEditCoverUrlInput.value.trim() || null,
      cover_base64: state.stagedCoverBase64 || null,
    };

    elBtnSaveMetadata.disabled = true;
    try {
      const res = await fetch(`/api/items/${item.id}/metadata`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudieron guardar los metadatos");

      state.stagedCoverBase64 = null;
      if (!data.cover_error) {
        elEditCoverUrlInput.value = "";
      }
      elEditCoverFileInput.value = "";
      state.editingItem.author = data.author;
      state.editingItem.wookieepedia_url = data.wookieepedia_url;
      state.editingItem.has_cover = data.has_cover;
      state.editingItem.cover_path = data.cover_path;
      state.editingItem.cover_url = data.has_cover
        ? `/api/covers/${item.id}?v=${encodeURIComponent(data.updated_at || String(Date.now()))}`
        : null;
      updateEditCoverDisplay(state.editingItem.cover_url, false);
      updateEditWikiUrlLink();

      if (data.cover_error) {
        showToast(data.warning || data.cover_error, "error");
      } else {
        showToast(
          data.cover_saved
            ? "Portada guardada en Drive (Portadas\\) y metadatos actualizados."
            : "Autor y enlace guardados en SQLite.",
          "success"
        );
      }
      await Promise.all([loadMeta(), loadItems(), loadConfig()]);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnSaveMetadata.disabled = false;
    }
  });

  async function fetchWookieepediaPreview(options = {}) {
    const item = state.editingItem;
    if (!item) return;

    const rawInput = elWikiSearchInput.value.trim();
    const payload = {};
    if (options.page_title) {
      payload.page_title = options.page_title;
    } else if (rawInput) {
      if (rawInput.startsWith("http://") || rawInput.startsWith("https://")) {
        payload.page_url = rawInput;
      } else {
        payload.query = rawInput;
      }
    }

    elBtnWikiPreview.disabled = true;
    elBtnWikiPreview.textContent = "Consultando Wookieepedia…";
    try {
      const res = await fetch(`/api/items/${item.id}/wookieepedia/preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Error consultando Wookieepedia (EN)");

      if (!data.found) {
        state.wikiPreview = null;
        elWikiPreviewCard.classList.add("hidden");
        showToast(data.message || "Sin resultados en Wookieepedia (EN).", "error");
        return;
      }

      // Preserve original candidate list when switching among candidates
      if (options.keepCandidates && state.wikiPreview && state.wikiPreview.candidates) {
        data.candidates = state.wikiPreview.candidates;
      }
      state.wikiPreview = data;
      renderWookieepediaPreview(data);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnWikiPreview.disabled = false;
      elBtnWikiPreview.textContent = "Buscar en Wookieepedia (EN)";
    }
  }

  function renderWookieepediaPreview(data) {
    elWikiPreviewCard.classList.remove("hidden");

    const cands = data.candidates || [];
    if (cands.length > 1) {
      elWikiCandidateRow.classList.remove("hidden");
      elWikiCandidateSelect.innerHTML = "";
      for (const c of cands) {
        const opt = document.createElement("option");
        opt.value = c.page_title;
        opt.textContent = c.page_title;
        elWikiCandidateSelect.appendChild(opt);
      }
      elWikiCandidateSelect.value = data.page_title;
    } else {
      elWikiCandidateRow.classList.add("hidden");
    }

    elWikiPreviewPageTitle.textContent = data.page_title || "—";
    elWikiPreviewPageLink.href = data.page_url || "#";
    elWikiPreviewAuthor.textContent = data.author || "(No encontrado en el infobox)";
    elWikiPreviewLegendsWarn.classList.toggle("hidden", !data.is_legends);

    if (data.cover_image_url) {
      elWikiPreviewImg.src = `/api/wookieepedia/image-proxy?url=${encodeURIComponent(
        data.cover_image_url
      )}`;
      elWikiPreviewImg.classList.remove("hidden");
      elWikiPreviewNoImg.classList.add("hidden");
      elWikiApplyCover.checked = true;
      elWikiApplyCover.disabled = false;
    } else {
      elWikiPreviewImg.src = "";
      elWikiPreviewImg.classList.add("hidden");
      elWikiPreviewNoImg.classList.remove("hidden");
      elWikiApplyCover.checked = false;
      elWikiApplyCover.disabled = true;
    }

    elWikiApplyAuthor.checked = Boolean(data.author);
    elWikiApplyAuthor.disabled = !data.author;
    elWikiApplyUrl.checked = Boolean(data.should_update_url);
  }

  elBtnWikiPreview.addEventListener("click", () => fetchWookieepediaPreview());

  elWikiSearchInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      fetchWookieepediaPreview();
    }
  });

  elWikiCandidateSelect.addEventListener("change", () => {
    const selectedTitle = elWikiCandidateSelect.value;
    if (selectedTitle) {
      fetchWookieepediaPreview({ page_title: selectedTitle, keepCandidates: true });
    }
  });

  elBtnWikiApply.addEventListener("click", async () => {
    const item = state.editingItem;
    const prev = state.wikiPreview;
    if (!item || !prev) return;

    const applyCover = elWikiApplyCover.checked && Boolean(prev.cover_image_url);
    const applyAuthor = elWikiApplyAuthor.checked && Boolean(prev.author);
    const applyUrl = elWikiApplyUrl.checked && Boolean(prev.page_url);

    if (!applyCover && !applyAuthor && !applyUrl) {
      showToast("Selecciona al menos un campo (portada, autor o URL) para aplicar.", "error");
      return;
    }

    elBtnWikiApply.disabled = true;
    elBtnWikiApply.textContent = "Descargando y guardando…";
    try {
      const res = await fetch(`/api/items/${item.id}/metadata`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          author: applyAuthor ? prev.author : null,
          update_author: applyAuthor,
          wookieepedia_url: applyUrl ? prev.page_url : null,
          update_url: applyUrl,
          cover_image_url: applyCover ? prev.cover_image_url : null,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo aplicar el enriquecimiento");

      state.editingItem.author = data.author;
      state.editingItem.wookieepedia_url = data.wookieepedia_url;
      state.editingItem.has_cover = data.has_cover;
      state.editingItem.cover_path = data.cover_path;
      state.editingItem.cover_url = data.has_cover
        ? `/api/covers/${item.id}?v=${encodeURIComponent(data.updated_at || String(Date.now()))}`
        : null;

      elEditAuthorInput.value = data.author || "";
      elEditWikiUrlInput.value = data.wookieepedia_url || "";
      updateEditWikiUrlLink();
      updateEditCoverDisplay(state.editingItem.cover_url, false);

      if (data.cover_error) {
        showToast(data.warning || data.cover_error, "error");
      } else if (data.cover_saved) {
        showToast("Datos aplicados y portada guardada en <data_root>\\Portadas\\.", "success");
      } else {
        showToast("Autor y URL de Wookieepedia aplicados en SQLite.", "success");
      }
      await Promise.all([loadMeta(), loadItems(), loadConfig()]);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnWikiApply.disabled = false;
      elBtnWikiApply.textContent = "Aplicar vista previa y guardar portada";
    }
  });

  elEditYearMode.addEventListener("change", () => {
    const isUnknown = elEditYearMode.value === "UNKNOWN";
    elEditYearNumber.disabled = isUnknown;
    if (isUnknown) {
      elEditYearNumber.value = "";
    } else {
      elEditYearNumber.focus();
    }
  });

  elEditTitleInput.addEventListener("input", updateFilenamePreview);

  elEditDatePicker.addEventListener("change", () => {
    if (elEditDatePicker.value) {
      elEditDateText.value = elEditDatePicker.value;
    }
  });

  elEditDateText.addEventListener("input", () => {
    const v = elEditDateText.value.trim();
    elEditDatePicker.value = ISO_DATE_RE.test(v) ? v : "";
  });

  elBtnClearDate.addEventListener("click", () => {
    elEditDateText.value = "";
    elEditDatePicker.value = "";
  });

  elEditTitleForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const item = state.editingItem;
    if (!item) return;

    const newTitle = elEditTitleInput.value.trim();
    if (!newTitle) {
      showToast("El título no puede estar vacío.", "error");
      return;
    }

    elBtnSaveTitle.disabled = true;
    try {
      const res = await fetch(`/api/items/${item.id}/title`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: newTitle }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo actualizar el título");

      state.editingItem = {
        ...item,
        title: data.new_title,
        current_filename: data.new_filename,
      };
      showToast(
        data.renamed_on_disk
          ? `Título actualizado y renombrado a ${data.new_filename}`
          : "Título actualizado en SQLite.",
        "success"
      );
      await Promise.all([loadItems(), loadConfig()]);
      closeModalById("edit-item-modal");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnSaveTitle.disabled = false;
    }
  });

  elEditDateForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const item = state.editingItem;
    if (!item) return;

    const rawDate = elEditDateText.value.trim();
    elBtnSaveDate.disabled = true;
    try {
      const res = await fetch(`/api/items/${item.id}/publication-date`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ publication_date: rawDate || null }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo actualizar la fecha");

      const msg = data.creation_time_applied
        ? `Fecha guardada y CreationTime aplicado (${data.applied_creation_time}).`
        : "Fecha actualizada en SQLite.";
      showToast(msg, "success");
      await Promise.all([loadMeta(), loadItems(), loadConfig()]);
      closeModalById("edit-item-modal");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnSaveDate.disabled = false;
    }
  });

  elEditYearForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const item = state.editingItem;
    if (!item) return;

    const mode = elEditYearMode.value;
    let yearVal = null;
    if (mode !== "UNKNOWN") {
      const raw = elEditYearNumber.value.trim();
      if (raw === "" || !/^\d+$/.test(raw)) {
        showToast("Introduce un número entero mayor o igual que 0.", "error");
        return;
      }
      yearVal = Number.parseInt(raw, 10);
    }

    elBtnSaveYear.disabled = true;
    try {
      const res = await fetch(`/api/items/${item.id}/chronological-year`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode, year: yearVal }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo actualizar el año cronológico");

      showToast(`Año cronológico actualizado a «${data.year_display}».`, "success");
      await Promise.all([loadItems(), loadConfig()]);
      closeModalById("edit-item-modal");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnSaveYear.disabled = false;
    }
  });

  // --- Modal 2: Bulk Series Edit (Name + Wookieepedia URL) ---

  function updateSeriesUrlPreview() {
    const val = elSeriesUrlInput.value.trim();
    if (val && (val.startsWith("http://") || val.startsWith("https://"))) {
      elSeriesUrlPreview.href = val;
      elSeriesUrlPreview.classList.remove("hidden");
    } else {
      elSeriesUrlPreview.classList.add("hidden");
    }
  }

  function syncSeriesFieldsFromSelection() {
    if (!state.meta) return;
    const selectedName = elSeriesOldSelect.value;
    const entry = state.meta.sources.find((s) => s.value === selectedName);
    elSeriesNewInput.value = selectedName;
    elSeriesUrlInput.value = entry && entry.wookieepedia_url ? entry.wookieepedia_url : "";
    updateSeriesUrlPreview();
    updateSeriesMergeWarning();
  }

  function updateSeriesMergeWarning() {
    if (!state.meta) return;
    const oldVal = elSeriesOldSelect.value;
    const newVal = elSeriesNewInput.value.trim();
    const existing = state.meta.sources.find(
      (s) => s.value.toLowerCase() === newVal.toLowerCase() && s.value !== oldVal
    );
    if (existing) {
      elSeriesMergeWarn.textContent = `La serie «${existing.value}» ya existe (${existing.count} registros). Al guardar, ambas series se fusionarán en SQLite.`;
      elSeriesMergeWarn.classList.remove("hidden");
    } else {
      elSeriesMergeWarn.classList.add("hidden");
    }
  }

  function openSeriesModal() {
    if (!state.meta || !state.meta.sources.length) {
      showToast("No hay series disponibles para editar.", "error");
      return;
    }
    elSeriesOldSelect.innerHTML = "";
    for (const s of state.meta.sources) {
      const opt = document.createElement("option");
      opt.value = s.value;
      opt.textContent = `${s.value} (${formatNumber(s.count)})`;
      elSeriesOldSelect.appendChild(opt);
    }
    if (state.source && state.source !== "__NONE__") {
      elSeriesOldSelect.value = state.source;
    }
    syncSeriesFieldsFromSelection();
    elSeriesModal.classList.remove("hidden");
    elSeriesNewInput.focus();
    elSeriesNewInput.select();
  }

  elBtnOpenSeriesModal.addEventListener("click", openSeriesModal);
  elSeriesOldSelect.addEventListener("change", syncSeriesFieldsFromSelection);
  elSeriesNewInput.addEventListener("input", updateSeriesMergeWarning);
  elSeriesUrlInput.addEventListener("input", updateSeriesUrlPreview);

  elSeriesForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const old_source = elSeriesOldSelect.value;
    const new_source = elSeriesNewInput.value.trim();
    const wookieepedia_url = elSeriesUrlInput.value.trim() || null;
    if (!new_source) {
      showToast("Introduce un nombre de serie válido.", "error");
      return;
    }

    elBtnSaveSeries.disabled = true;
    try {
      const res = await fetch("/api/series/rename", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ old_source, new_source, wookieepedia_url }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo actualizar la serie");

      if (state.source === old_source) {
        state.source = new_source;
      }
      const label =
        old_source === new_source
          ? `Enlace de «${new_source}» actualizado en ${data.updated_count} registro(s).`
          : `Serie «${old_source}» actualizada a «${new_source}» (${data.updated_count} registros).`;
      showToast(label, "success");
      await Promise.all([loadMeta(), loadItems(), loadConfig()]);
      closeModalById("series-modal");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnSaveSeries.disabled = false;
    }
  });

  // --- Modal 3: Cascade Reorder ---

  function openReorderModal(item) {
    state.reorderingItem = item;
    state.reorderTarget = null;
    state.reorderPreview = null;

    elReorderSourceMeta.innerHTML = "";
    const badge = document.createElement("span");
    badge.className = `order-badge${item.is_accessible ? "" : " inaccessible"}`;
    badge.textContent = item.order_code;
    elReorderSourceMeta.appendChild(badge);
    const info = document.createElement("span");
    info.textContent = `Moviendo: «${item.title}» (${item.era || "Sin era"})`;
    elReorderSourceMeta.appendChild(info);

    elReorderTargetSearch.value = "";
    elReorderSelectedTarget.classList.add("hidden");
    elReorderPreviewBox.classList.add("hidden");
    elReorderShareCheckbox.checked = false;
    elReorderShareCheckbox.disabled = !item.is_accessible;
    elReorderShareRow.classList.toggle("disabled", !item.is_accessible);
    elBtnConfirmReorder.disabled = true;

    elReorderModal.classList.remove("hidden");
    loadReorderTargets("");
    elReorderTargetSearch.focus();
  }

  async function loadReorderTargets(query) {
    const item = state.reorderingItem;
    if (!item) return;
    const params = new URLSearchParams({
      q: query,
      exclude_id: String(item.id),
      limit: "30",
    });
    try {
      const res = await fetch(`/api/items/search-targets?${params.toString()}`);
      if (!res.ok) throw new Error("Error buscando materiales de destino");
      const data = await res.json();
      renderReorderTargetList(data.items);
    } catch (err) {
      elReorderTargetResults.innerHTML = `<div class="target-result-item">Error al buscar materiales.</div>`;
    }
  }

  function renderReorderTargetList(items) {
    elReorderTargetResults.innerHTML = "";
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "target-result-item";
      empty.textContent = "Sin coincidencias.";
      elReorderTargetResults.appendChild(empty);
      return;
    }

    for (const t of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "target-result-item";
      if (state.reorderTarget && state.reorderTarget.id === t.id) {
        btn.classList.add("selected");
      }

      const b = document.createElement("span");
      b.className = `order-badge${t.is_accessible ? "" : " inaccessible"}`;
      b.textContent = t.order_code;
      btn.appendChild(b);

      const titleSpan = document.createElement("span");
      titleSpan.className = "target-result-title";
      titleSpan.textContent = t.title;
      btn.appendChild(titleSpan);

      const eraSpan = document.createElement("span");
      eraSpan.className = "target-result-era";
      eraSpan.textContent = t.era;
      btn.appendChild(eraSpan);

      btn.addEventListener("click", () => selectReorderTarget(t));
      elReorderTargetResults.appendChild(btn);
    }
  }

  function selectReorderTarget(target) {
    state.reorderTarget = target;
    const moved = state.reorderingItem;

    elReorderSelectedTarget.classList.remove("hidden");
    if (target.id === null) {
      elReorderSelectedTarget.textContent = "Destino seleccionado: Al principio del catálogo (posición 1)";
      elReorderShareCheckbox.checked = false;
      elReorderShareCheckbox.disabled = true;
      elReorderShareRow.classList.add("disabled");
    } else {
      elReorderSelectedTarget.textContent = `Destino seleccionado: detrás de [${target.order_code}] «${target.title}» (${target.era || "Sin era"})`;
      const canShare = Boolean(moved && moved.is_accessible && target.is_accessible);
      elReorderShareCheckbox.disabled = !canShare;
      elReorderShareRow.classList.toggle("disabled", !canShare);
      // Auto-check if titles match identically (e.g. novel + audiobook)
      elReorderShareCheckbox.checked =
        canShare &&
        moved.title.trim().toLowerCase() === target.title.trim().toLowerCase();
    }

    // Highlight in list
    for (const el of elReorderTargetResults.querySelectorAll(".target-result-item")) {
      el.classList.remove("selected");
    }
    fetchReorderPreview();
  }

  async function fetchReorderPreview() {
    const moved = state.reorderingItem;
    if (!moved || state.reorderTarget === null) return;

    elBtnConfirmReorder.disabled = true;
    elReorderPreviewBox.classList.remove("hidden");
    elReorderPreviewSummary.textContent = "Calculando impacto en cascada…";
    elReorderPreviewError.classList.add("hidden");
    elReorderPreviewEraWarn.classList.add("hidden");
    elReorderPreviewList.innerHTML = "";

    try {
      const res = await fetch(`/api/items/${moved.id}/reorder/preview`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          after_item_id: state.reorderTarget.id,
          share_order_with_target: elReorderShareCheckbox.checked,
        }),
      });
      const plan = await res.json();
      if (!res.ok) throw new Error(plan.detail || "No se pudo calcular la previsualización");

      state.reorderPreview = plan;

      if (!plan.has_changes) {
        elReorderPreviewSummary.textContent =
          "El material ya se encuentra exactamente en esa posición y orden. No hay cambios que aplicar.";
        elBtnConfirmReorder.disabled = true;
        return;
      }

      elReorderPreviewSummary.innerHTML = `<strong>${plan.item.old_order_code} → ${plan.item.new_order_code}</strong> · Se renombrarán <strong>${formatNumber(plan.disk_renames_count)}</strong> archivo(s) en disco en orden inverso y se actualizarán <strong>${formatNumber(plan.db_updates_count)}</strong> registro(s) en SQLite.`;

      if (plan.item.era_changed) {
        elReorderPreviewEraWarn.textContent = `El material cambiará de carpeta de Era: «${plan.item.old_era}» → «${plan.item.new_era}».`;
        elReorderPreviewEraWarn.classList.remove("hidden");
      }

      if (!plan.can_execute) {
        const problems = [];
        if (plan.missing_sources.length) {
          problems.push(`Faltan ${plan.missing_sources.length} archivo(s) en disco (ej. ${plan.missing_sources[0]}).`);
        }
        if (plan.orphan_collisions.length) {
          problems.push(`Colisión con archivo no gestionado en disco (ej. ${plan.orphan_collisions[0]}).`);
        }
        elReorderPreviewError.textContent = problems.join(" ");
        elReorderPreviewError.classList.remove("hidden");
        elBtnConfirmReorder.disabled = true;
        return;
      }

      // Render sample renames (first 5 & last 5 in reverse execution order)
      const addRenameLine = (r) => {
        const div = document.createElement("div");
        div.className = "preview-rename-line";
        div.textContent = `${r.old_filename}  →  ${r.new_filename}`;
        elReorderPreviewList.appendChild(div);
      };

      for (const r of plan.preview_first) addRenameLine(r);
      if (plan.disk_renames_count > 10) {
        const sep = document.createElement("div");
        sep.className = "preview-rename-sep";
        sep.textContent = `… (${plan.disk_renames_count - 10} archivos intermedios en orden inverso) …`;
        elReorderPreviewList.appendChild(sep);
      }
      for (const r of plan.preview_last) addRenameLine(r);

      elBtnConfirmReorder.disabled = false;
    } catch (err) {
      elReorderPreviewError.textContent = err.message;
      elReorderPreviewError.classList.remove("hidden");
      elBtnConfirmReorder.disabled = true;
    }
  }

  elReorderTargetSearch.addEventListener("input", () => {
    window.clearTimeout(targetSearchTimer);
    targetSearchTimer = window.setTimeout(() => {
      loadReorderTargets(elReorderTargetSearch.value.trim());
    }, 150);
  });

  elBtnMoveToStart.addEventListener("click", () => {
    selectReorderTarget({ id: null });
  });

  elReorderShareCheckbox.addEventListener("change", () => {
    if (state.reorderTarget !== null) fetchReorderPreview();
  });

  elBtnConfirmReorder.addEventListener("click", async () => {
    const moved = state.reorderingItem;
    if (!moved || state.reorderTarget === null) return;

    elBtnConfirmReorder.disabled = true;
    try {
      const res = await fetch(`/api/items/${moved.id}/reorder`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          after_item_id: state.reorderTarget.id,
          share_order_with_target: elReorderShareCheckbox.checked,
        }),
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar la reordenación");

      closeModalById("reorder-modal");
      openJobProgressModal("Reordenación en cascada", job);
    } catch (err) {
      showToast(err.message, "error");
      elBtnConfirmReorder.disabled = false;
    }
  });

  // --- Modal 4 & 5: Reapply All Dates + Live Job Progress ---

  elBtnReapplyDates.addEventListener("click", () => {
    elConfirmDatesModal.classList.remove("hidden");
  });

  elBtnStartReapplyDates.addEventListener("click", async () => {
    elBtnStartReapplyDates.disabled = true;
    try {
      const res = await fetch("/api/maintenance/reapply-dates", { method: "POST" });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar el reaplicado de fechas");

      closeModalById("confirm-dates-modal");
      openJobProgressModal("Reaplicando CreationTime en Canon", job);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnStartReapplyDates.disabled = false;
    }
  });

  // --- Modal 5b: Sync Google Drive File IDs (Zero-Download) ---

  async function openDriveSyncModal() {
    elDriveDiagCreds.textContent = "Comprobando…";
    elDriveDiagToken.textContent = "Comprobando…";
    elDriveDiagCoverage.textContent = "Comprobando…";
    elDriveSyncHint.classList.add("hidden");
    elDriveSyncHint.textContent = "";
    elBtnStartDriveSync.disabled = true;
    elDriveSyncModal.classList.remove("hidden");

    try {
      const res = await fetch("/api/drive/status");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo consultar el estado de Google Drive");

      elDriveDiagCreds.innerHTML = data.credentials_exists
        ? `<span class="diag-ok">Detectado</span> (<code>${escapeHtml(data.credentials_path)}</code>)`
        : `<span class="diag-bad">No encontrado</span> — coloca <code>credentials.json</code> en la raíz del proyecto`;

      elDriveDiagToken.innerHTML = data.token_exists
        ? `<span class="diag-ok">Autorizado</span> (solo lectura)`
        : `<span class="diag-warn">Pendiente</span> — se abrirá tu navegador en la primera sincronización`;

      const pct =
        data.accessible_total > 0
          ? Math.round((data.linked_count / data.accessible_total) * 100)
          : 0;
      elDriveDiagCoverage.innerHTML =
        `<strong>${formatNumber(data.linked_count)} / ${formatNumber(data.accessible_total)}</strong> (${pct}%) · ` +
        `Pendientes: <strong>${formatNumber(data.pending_count)}</strong>`;

      if (!data.credentials_exists) {
        elDriveSyncHint.textContent =
          "Falta credentials.json en la raíz del proyecto. Genera las credenciales OAuth de Aplicación de escritorio en Google Cloud Console y guárdalas ahí antes de continuar.";
        elDriveSyncHint.classList.remove("hidden");
        elBtnStartDriveSync.disabled = true;
      } else {
        if (!data.token_exists) {
          elDriveSyncHint.textContent =
            "Primera vez: al pulsar «Sincronizar IDs de Drive» se abrirá una pestaña del navegador para autorizar el acceso de solo lectura (drive.readonly) y guardar token_drive.json.";
          elDriveSyncHint.classList.remove("hidden");
        }
        elBtnStartDriveSync.disabled = false;
      }
    } catch (err) {
      elDriveSyncHint.textContent = err.message;
      elDriveSyncHint.classList.remove("hidden");
    }
  }

  elBtnOpenDriveSync.addEventListener("click", () => {
    openDriveSyncModal();
  });

  elBtnStartDriveSync.addEventListener("click", async () => {
    elBtnStartDriveSync.disabled = true;
    try {
      const res = await fetch("/api/drive/sync-ids", { method: "POST" });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar la sincronización de IDs de Drive");

      closeModalById("drive-sync-modal");
      openJobProgressModal("Sincronizando IDs de Google Drive (solo lectura)", job);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnStartDriveSync.disabled = false;
    }
  });

  // --- Modal 5c: One-Click Publish for Tablet to GitHub Pages ---

  async function openGitHubPublishModal() {
    elGhDiagGit.textContent = "Comprobando…";
    elGhDiagRepo.textContent = "Comprobando…";
    elGhDiagChanges.textContent = "Comprobando…";
    elGhDiagDrive.textContent = "Comprobando…";
    elGhDiagPages.textContent = "—";
    elGhPublishHint.classList.add("hidden");
    elGhPublishHint.textContent = "";
    elBtnStartGitHubPublish.disabled = true;
    elGitHubPublishModal.classList.remove("hidden");

    try {
      const res = await fetch("/api/github/status");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo consultar el estado de Git/GitHub");

      elGhDiagGit.innerHTML = data.git_found
        ? `<span class="diag-ok">${escapeHtml(data.git_version || "Detectado")}</span> (<code>${escapeHtml(
            data.git_path
          )}</code>)`
        : `<span class="diag-bad">No encontrado</span> — instala Git o abre GitHub Desktop`;

      if (!data.is_git_repo) {
        elGhDiagRepo.innerHTML = `<span class="diag-bad">Sin inicializar</span> — añade esta carpeta en GitHub Desktop`;
      } else if (!data.has_origin) {
        elGhDiagRepo.innerHTML = `<span class="diag-warn">Rama ${escapeHtml(
          data.branch || "main"
        )} sin remoto origin</span> — publícalo en GitHub Desktop`;
      } else {
        elGhDiagRepo.innerHTML = `<span class="diag-ok">Listo (${escapeHtml(
          data.branch || "main"
        )})</span> · <code>${escapeHtml(data.origin_url)}</code>`;
      }

      if (data.is_git_repo) {
        elGhDiagChanges.innerHTML =
          `<code>docs/</code>: <strong>${formatNumber(data.docs_changes_count || 0)}</strong> · ` +
          `Código fuente: <strong>${formatNumber(data.other_changes_count || 0)}</strong>`;
      } else {
        elGhDiagChanges.textContent = "—";
      }

      if ((data.missing_drive_ids || 0) === 0) {
        elGhDiagDrive.innerHTML = `<span class="diag-ok">0 pendientes</span> (${formatNumber(
          data.accessible_total || 0
        )} accesibles vinculados)`;
      } else if (data.drive_token_exists) {
        elGhDiagDrive.innerHTML = `<span class="diag-warn">${formatNumber(
          data.missing_drive_ids
        )} pendientes</span> — se intentarán sincronizar automáticamente antes de publicar`;
      } else {
        elGhDiagDrive.innerHTML = `<span class="diag-warn">${formatNumber(
          data.missing_drive_ids
        )} pendientes</span> (sin <code>token_drive.json</code>)`;
      }

      if (data.pages_url) {
        elGhDiagPages.innerHTML = `<a class="gh-pages-link" href="${escapeHtml(
          data.pages_url
        )}" target="_blank" rel="noopener noreferrer">${escapeHtml(data.pages_url)} ↗</a>`;
      }

      if (!data.ready_to_publish) {
        if (!data.git_found) {
          elGhPublishHint.textContent =
            "No se detectó git.exe en el sistema ni dentro de GitHub Desktop.";
        } else if (!data.is_git_repo) {
          elGhPublishHint.textContent =
            "Abre GitHub Desktop → File → Add local repository → selecciona esta carpeta y publícala como 'catalogo-star-wars' antes de usar la publicación en 1 clic.";
        } else {
          elGhPublishHint.textContent =
            "El repositorio local aún no tiene remoto 'origin'. Pulsa 'Publish repository' en GitHub Desktop una sola vez y vuelve a intentarlo.";
        }
        elGhPublishHint.classList.remove("hidden");
        elBtnStartGitHubPublish.disabled = true;
      } else {
        elBtnStartGitHubPublish.disabled = false;
      }
    } catch (err) {
      elGhPublishHint.textContent = err.message;
      elGhPublishHint.classList.remove("hidden");
    }
  }

  elBtnOpenGitHubPublish.addEventListener("click", () => {
    openGitHubPublishModal();
  });

  elBtnStartGitHubPublish.addEventListener("click", async () => {
    elBtnStartGitHubPublish.disabled = true;
    try {
      const res = await fetch("/api/github/publish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          include_source_backup: Boolean(elGhIncludeSourceCheckbox.checked),
        }),
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar la publicación en GitHub");

      closeModalById("github-publish-modal");
      openJobProgressModal("Publicando para Tablet (GitHub Pages)", job);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnStartGitHubPublish.disabled = false;
    }
  });

  function openJobProgressModal(title, initialJob, options = {}) {
    state.activeJobId = initialJob.job_id;
    elJobModalTitle.textContent = title;
    elJobResultBox.classList.add("hidden");
    elJobResultBox.innerHTML = "";
    elBtnCloseJobModal.classList.add("hidden");
    elBtnCancelJob.classList.toggle("hidden", !options.cancellable);
    elBtnCancelJob.disabled = false;
    renderJobState(initialJob);
    elJobModal.classList.remove("hidden");

    if (activeJobPoll) window.clearInterval(activeJobPoll);
    activeJobPoll = window.setInterval(async () => {
      try {
        const res = await fetch(`/api/jobs/${initialJob.job_id}`);
        if (!res.ok) throw new Error("No se pudo consultar el estado del proceso");
        const job = await res.json();
        renderJobState(job);

        if (job.status === "completed" || job.status === "failed" || job.status === "cancelled") {
          window.clearInterval(activeJobPoll);
          activeJobPoll = null;
          state.activeJobId = null;
          elBtnCancelJob.classList.add("hidden");
          elBtnCloseJobModal.classList.remove("hidden");
          if (job.status === "completed" || job.status === "cancelled") {
            showToast(
              job.result?.message ||
                (job.status === "cancelled" ? "Lote detenido." : "Operación completada."),
              job.status === "cancelled" ? "info" : "success"
            );
            if (job.kind === "ingest") {
              clearInboxSelection();
              await Promise.all([loadInbox(), loadMeta(), loadItems(), loadConfig()]);
            } else if (job.kind === "timeline_sync" || job.kind === "timeline_check") {
              clearTimelineSelection();
              await Promise.all([
                loadTimelineSummary(),
                loadTimelineUpdates(job.kind === "timeline_check"),
                loadTimelineEntries(),
                loadConfig(),
              ]);
            } else if (job.kind === "timeline_block_reorder") {
              await Promise.all([
                loadMeta(),
                loadItems(),
                loadTimelineSummary(),
                loadTimelineUpdates(false),
                loadTimelineEntries(),
                loadConfig(),
              ]);
            } else {
              await Promise.all([loadMeta(), loadItems(), loadConfig()]);
            }
          } else {
            showToast(job.error || "La operación terminó con errores.", "error");
          }
        }
      } catch (err) {
        window.clearInterval(activeJobPoll);
        activeJobPoll = null;
        state.activeJobId = null;
        elBtnCancelJob.classList.add("hidden");
        elBtnCloseJobModal.classList.remove("hidden");
        showToast(err.message, "error");
      }
    }, 450);
  }

  elBtnCancelJob.addEventListener("click", async () => {
    if (!state.activeJobId) return;
    elBtnCancelJob.disabled = true;
    try {
      await fetch(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
      showToast("Solicitada la detención del lote…", "info");
    } catch (err) {
      showToast(err.message, "error");
      elBtnCancelJob.disabled = false;
    }
  });

  function renderJobState(job) {
    elJobMessage.textContent = job.message || "Procesando…";
    elJobProgressFill.style.width = `${Math.min(100, Math.max(0, job.percent || 0))}%`;
    elJobCounter.textContent =
      job.total > 0 ? `${formatNumber(job.current)} / ${formatNumber(job.total)} · ${job.elapsed_seconds}s` : `${job.elapsed_seconds}s`;
    elJobPercent.textContent = `${Math.round(job.percent || 0)}%`;

    if ((job.status === "completed" || job.status === "cancelled") && job.result) {
      const r = job.result;
      elJobResultBox.classList.remove("hidden");
      const lines = [];
      if (job.kind === "reapply_dates") {
        lines.push(`Archivos actualizados: ${formatNumber(r.updated)} / ${formatNumber(r.total_eligible)}`);
        lines.push(`Reintentos Drive: ${formatNumber(r.retries_needed)} · Errores: ${formatNumber(r.errors_count)}`);
        lines.push(`Omitidos sin fecha exacta: ${formatNumber(r.skipped_no_date)} · No accesibles: ${formatNumber(r.skipped_inaccessible)}`);
      } else if (job.kind === "reorder") {
        lines.push(r.message || "Reordenación completada.");
        lines.push(`Orden final: ${r.item?.old_order_code} → ${r.item?.new_order_code} · Reintentos Drive: ${r.retries_needed || 0}`);
        if (r.backup_path) lines.push(`Copia JSON guardada: ${r.backup_path}`);
      } else if (job.kind === "ingest") {
        lines.push(r.message || "Material añadido al catálogo.");
        lines.push(
          `Archivo destino: ${r.new_item?.era} \\ ${r.new_item?.new_filename} · CreationTime: ${
            r.creation_time_applied ? r.new_item?.applied_creation_time : "sin fecha exacta"
          }`
        );
        lines.push(`Renombrados en cascada: ${formatNumber(r.renamed_files || 0)} · Reintentos Drive: ${r.retries_needed || 0}`);
        if (r.backup_path) lines.push(`Copia JSON guardada: ${r.backup_path}`);
      } else if (job.kind === "enrich_batch") {
        lines.push(r.message || "Enriquecimiento finalizado.");
        lines.push(
          `Procesados: ${formatNumber(r.processed || 0)} / ${formatNumber(r.total || 0)} · Portadas guardadas: ${formatNumber(
            r.covers_downloaded || 0
          )} · Autores guardados: ${formatNumber(r.authors_updated || 0)} · URLs guardadas: ${formatNumber(
            r.urls_updated || 0
          )}`
        );
        lines.push(
          `Portadas fallidas: ${formatNumber(r.covers_failed || 0)} · Sin coincidencia: ${formatNumber(
            r.not_found || 0
          )} · Omitidos: ${formatNumber(r.skipped || 0)} · Errores: ${formatNumber(r.errors_count || 0)}`
        );
        if (r.backup_path) lines.push(`Copia JSON guardada: ${r.backup_path}`);
      } else if (job.kind === "timeline_sync") {
        lines.push(r.message || "Timeline descargado y calibrado.");
        lines.push(
          `Emparejadas: ${formatNumber(r.matched || 0)} · Probables por fecha: ${formatNumber(
            r.probable || 0
          )} · Pendientes: ${formatNumber(r.unreviewed || 0)}`
        );
        lines.push(
          `Ignoradas: ${formatNumber(r.ignored || 0)} · Me faltan: ${formatNumber(
            r.missing || 0
          )} · Conservadas de revisión previa: ${formatNumber(r.preserved_reviewed || 0)}`
        );
        if (r.backup_path) lines.push(`Copia JSON guardada: ${r.backup_path}`);
      } else if (job.kind === "timeline_check") {
        lines.push(r.message || "Comprobación de actualizaciones finalizada.");
        lines.push(
          `Bloque A (Nuevos): ${formatNumber(r.new_materials_count || 0)} · Bloque B (Orden): ${formatNumber(
            r.order_changes_count || 0
          )} · Bloque C (Fechas): ${formatNumber(r.confirmed_dates_count || 0)}`
        );
        if (r.backup_path) lines.push(`Copia JSON guardada: ${r.backup_path}`);
      } else if (job.kind === "timeline_block_reorder") {
        lines.push(r.message || "Reordenación de bloque completada.");
        lines.push(
          `Renombrados en orden inverso: ${formatNumber(r.renamed_files || 0)} · Reintentos Drive: ${
            r.retries_needed || 0
          }`
        );
        if (r.backup_path) lines.push(`Copia JSON guardada: ${r.backup_path}`);
      } else if (job.kind === "drive_sync_ids") {
        lines.push(r.message || "Sincronización de IDs de Drive completada.");
        lines.push(
          `Carpeta Drive: ${r.canon_folder || "Star Wars / Canon"} · Archivos escaneados: ${formatNumber(
            r.drive_files_scanned || 0
          )}`
        );
        lines.push(
          `Vinculados: ${formatNumber(r.linked_total || 0)} / ${formatNumber(
            r.accessible_total || 0
          )} (nuevos: ${formatNumber(r.newly_linked || 0)}, actualizados: ${formatNumber(
            r.updated_ids || 0
          )}, sin cambios: ${formatNumber(r.unchanged_linked || 0)})`
        );
        lines.push(
          `Pendientes sin coincidencia: ${formatNumber(r.pending_count || 0)} · Archivos extra en Drive sin fila: ${formatNumber(
            r.unmatched_drive_files || 0
          )}`
        );
        if (Array.isArray(r.missing_eras) && r.missing_eras.length > 0) {
          lines.push(`Aviso: Eras no encontradas en Drive: ${r.missing_eras.join(", ")}`);
        }
        if (r.backup_path) lines.push(`Copia JSON guardada: ${r.backup_path}`);
      } else if (job.kind === "github_publish") {
        lines.push(r.message || "Publicación en GitHub Pages completada.");
        if (r.drive_sync?.ran) {
          lines.push(
            `Google Drive IDs: ${formatNumber(r.drive_sync.linked_total || 0)} vinculados (${formatNumber(
              r.drive_sync.newly_linked || 0
            )} nuevos, ${formatNumber(r.drive_sync.pending_count || 0)} pendientes)`
          );
        }
        lines.push(
          `Lecturas traídas de la tablet: ${formatNumber(r.tablet_reads_imported || 0)}${
            r.rebased ? " · Historial remoto alineado (rebase)" : ""
          }`
        );
        if (r.export) {
          lines.push(
            `Exportado a docs/: ${formatNumber(r.export.total_items || 0)} materiales (${formatNumber(
              r.export.with_drive_file_id || 0
            )} con Drive ID) · ${formatNumber(r.export.read_true_count || 0)} leídos · Portadas: ${formatNumber(
              r.export.covers_total || 0
            )} (${formatNumber(r.export.covers_copied || 0)} nuevas)`
          );
        }
        if (r.commit_sha) {
          lines.push(
            `Commit ${r.commit_sha} (${r.branch}): ${formatNumber(r.committed_files_count || 0)} archivo(s) subidos`
          );
        }
        if (r.tablet_backup_path) {
          lines.push(`Copia JSON tras fusión tablet: ${r.tablet_backup_path}`);
        }
        if (Array.isArray(r.warnings) && r.warnings.length > 0) {
          for (const w of r.warnings) lines.push(`Aviso: ${w}`);
        }
      }
      let resultHtml = lines.map((l) => `<div>${escapeHtml(l)}</div>`).join("");
      if (job.kind === "github_publish" && r.pages_url) {
        resultHtml += `<div class="gh-result-link-row">Web / PWA en tablet: <a class="gh-pages-link" href="${escapeHtml(
          r.pages_url
        )}" target="_blank" rel="noopener noreferrer">${escapeHtml(r.pages_url)} ↗</a></div>`;
      }
      if (job.kind === "enrich_batch" && Array.isArray(r.cover_errors) && r.cover_errors.length > 0) {
        const failRows = r.cover_errors
          .slice(0, 20)
          .map(
            (ce) =>
              `<li><code>[${escapeHtml(ce.order_code || "XXXX")}]</code> ${escapeHtml(
                ce.title || ""
              )} — ${escapeHtml(ce.reason || ce.detail || "Error de portada")}</li>`
          )
          .join("");
        const extraCoverFails =
          (r.covers_failed || r.cover_errors.length) > 20
            ? `<div class="drive-pending-more">… y ${formatNumber(
                (r.covers_failed || r.cover_errors.length) - 20
              )} portada(s) fallida(s) más.</div>`
            : "";
        resultHtml += `<div class="drive-pending-block"><div class="drive-pending-title">Portadas fallidas (${formatNumber(
          r.covers_failed || r.cover_errors.length
        )}):</div><ul class="drive-pending-list">${failRows}</ul>${extraCoverFails}</div>`;
      }
      if (job.kind === "enrich_batch" && Array.isArray(r.errors) && r.errors.length > 0) {
        const errRows = r.errors
          .slice(0, 15)
          .map(
            (er) =>
              `<li><code>[${escapeHtml(er.order_code || "XXXX")}]</code> ${escapeHtml(
                er.title || ""
              )} — ${escapeHtml(er.error || "Error")}</li>`
          )
          .join("");
        resultHtml += `<div class="drive-pending-block"><div class="drive-pending-title">Errores (${formatNumber(
          r.errors_count || r.errors.length
        )}):</div><ul class="drive-pending-list">${errRows}</ul></div>`;
      }
      if (job.kind === "drive_sync_ids" && Array.isArray(r.pending_items) && r.pending_items.length > 0) {
        const sampleRows = r.pending_items
          .slice(0, 20)
          .map(
            (p) =>
              `<li><code>[${escapeHtml(p.order_code || "----")}]</code> (${escapeHtml(p.era || "")}) ${escapeHtml(
                p.filename || p.title || ""
              )}</li>`
          )
          .join("");
        const extraNote =
          r.pending_count > 20
            ? `<div class="drive-pending-more">… y ${formatNumber(r.pending_count - 20)} pendiente(s) más.</div>`
            : "";
        resultHtml += `<div class="drive-pending-block"><div class="drive-pending-title">Materiales pendientes (${formatNumber(
          r.pending_count
        )}):</div><ul class="drive-pending-list">${sampleRows}</ul>${extraNote}</div>`;
      }
      elJobResultBox.innerHTML = resultHtml;
    } else if (job.status === "failed") {
      elJobResultBox.classList.remove("hidden");
      elJobResultBox.innerHTML = `<div style="color: var(--danger)">${escapeHtml(job.error || "Error desconocido")}</div>`;
    }
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  elBtnCloseJobModal.addEventListener("click", () => closeModalById("job-modal"));

  // --- Modal 7: Batch Wookieepedia Enrichment (EN) ---

  function populateBatchSelectors() {
    if (!state.meta) return;
    const prevSource = elBatchSourceSelect.value;
    elBatchSourceSelect.innerHTML = "";
    for (const s of state.meta.sources || []) {
      const opt = document.createElement("option");
      opt.value = s.value;
      opt.textContent = `${s.value} (${formatNumber(s.count)})`;
      elBatchSourceSelect.appendChild(opt);
    }
    if (prevSource) elBatchSourceSelect.value = prevSource;
    else if (state.source && state.source !== "__NONE__") elBatchSourceSelect.value = state.source;

    const prevEra = elBatchEraSelect.value;
    elBatchEraSelect.innerHTML = "";
    for (const e of state.meta.eras || []) {
      if (e.value === "__EMPTY__") continue;
      const opt = document.createElement("option");
      opt.value = e.value;
      opt.textContent = `${e.label || e.value} (${formatNumber(e.count)})`;
      elBatchEraSelect.appendChild(opt);
    }
    if (prevEra) elBatchEraSelect.value = prevEra;
    else if (state.era && state.era !== "__EMPTY__") elBatchEraSelect.value = state.era;
  }

  function syncBatchScopeFields() {
    const scope = elBatchScopeSelect.value;
    elBatchSourceField.classList.toggle("hidden", scope !== "source");
    elBatchEraField.classList.toggle("hidden", scope !== "era");
    elBatchSelectedField.classList.toggle("hidden", scope !== "selected");
    elBatchSelectedSummary.textContent = `${formatNumber(state.selectedIds.size)} material(es) seleccionado(s) en el catálogo`;
  }

  function buildBatchPayload() {
    const scope = elBatchScopeSelect.value;
    const rawLimit = elBatchLimitInput.value.trim();
    const limit = /^\d+$/.test(rawLimit) && Number(rawLimit) > 0 ? Number(rawLimit) : null;
    return {
      scope,
      era: scope === "era" ? elBatchEraSelect.value : null,
      source: scope === "source" ? elBatchSourceSelect.value : null,
      item_ids: scope === "selected" ? Array.from(state.selectedIds) : null,
      only_accessible: elBatchOnlyAccessible.checked,
      only_missing: elBatchOnlyMissing.checked,
      fetch_cover: elBatchFetchCover.checked,
      fetch_author: elBatchFetchAuthor.checked,
      update_url: elBatchUpdateUrl.checked,
      limit,
      pause_seconds: 1.0,
    };
  }

  function scheduleBatchPreview() {
    window.clearTimeout(batchPreviewTimer);
    batchPreviewTimer = window.setTimeout(fetchBatchPreview, 180);
  }

  async function fetchBatchPreview() {
    const payload = buildBatchPayload();
    elBtnStartBatchEnrich.disabled = true;
    elBatchPreviewList.innerHTML = "";

    if (!payload.fetch_cover && !payload.fetch_author && !payload.update_url) {
      elBatchPreviewSummary.textContent = "Marca al menos un campo (portada, autor o URL).";
      return;
    }
    if (payload.scope === "selected" && (!payload.item_ids || !payload.item_ids.length)) {
      elBatchPreviewSummary.textContent =
        "No hay materiales seleccionados en el catálogo. Marca casillas en la tabla o cuadrícula, o elige Por Serie / Por Era.";
      return;
    }

    elBatchPreviewSummary.textContent = "Calculando lote…";
    try {
      const res = await fetch("/api/enrichment/batch/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo previsualizar el lote");

      if (data.count === 0) {
        elBatchPreviewSummary.textContent =
          "0 materiales cumplen estos criterios (quizás ya tienen portada y autor; desmarca «Solo materiales a los que les falte…» si quieres re-enriquecerlos).";
        return;
      }

      const mins = Math.floor(data.estimated_seconds / 60);
      const secs = data.estimated_seconds % 60;
      const eta = mins > 0 ? `~${mins} min ${secs} s` : `~${secs} s`;
      elBatchPreviewSummary.innerHTML = `Se procesarán <strong>${formatNumber(
        data.count
      )}</strong> material(es) desde <code>starwars.fandom.com</code> (tiempo estimado: <strong>${eta}</strong>).`;

      for (const s of data.sample || []) {
        const div = document.createElement("div");
        div.className = "preview-rename-line";
        const tags = [];
        if (s.has_cover) tags.push("ya tiene portada");
        if (s.has_author) tags.push("ya tiene autor");
        div.textContent = `[${s.order_code}] ${s.title}${tags.length ? ` (${tags.join(", ")})` : ""}`;
        elBatchPreviewList.appendChild(div);
      }
      if (data.count > (data.sample || []).length) {
        const sep = document.createElement("div");
        sep.className = "preview-rename-sep";
        sep.textContent = `… y ${formatNumber(data.count - data.sample.length)} material(es) más.`;
        elBatchPreviewList.appendChild(sep);
      }

      elBtnStartBatchEnrich.disabled = false;
    } catch (err) {
      elBatchPreviewSummary.textContent = err.message;
    }
  }

  function openBatchEnrichModal(preferredScope = null) {
    populateBatchSelectors();
    if (preferredScope) {
      elBatchScopeSelect.value = preferredScope;
    } else if (state.selectedIds.size > 0) {
      elBatchScopeSelect.value = "selected";
    } else if (state.source && state.source !== "__NONE__") {
      elBatchScopeSelect.value = "source";
      elBatchSourceSelect.value = state.source;
    } else if (state.era && state.era !== "__EMPTY__") {
      elBatchScopeSelect.value = "era";
      elBatchEraSelect.value = state.era;
    } else {
      elBatchScopeSelect.value = "source";
    }
    syncBatchScopeFields();
    elEnrichBatchModal.classList.remove("hidden");
    fetchBatchPreview();
  }

  elBtnOpenEnrichModal.addEventListener("click", () => openBatchEnrichModal());
  elBtnEnrichSelected.addEventListener("click", () => openBatchEnrichModal("selected"));

  for (const ctrl of [
    elBatchScopeSelect,
    elBatchSourceSelect,
    elBatchEraSelect,
    elBatchFetchCover,
    elBatchFetchAuthor,
    elBatchUpdateUrl,
    elBatchOnlyMissing,
    elBatchOnlyAccessible,
  ]) {
    ctrl.addEventListener("change", () => {
      syncBatchScopeFields();
      scheduleBatchPreview();
    });
  }
  elBatchLimitInput.addEventListener("input", scheduleBatchPreview);

  elEnrichBatchForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = buildBatchPayload();
    elBtnStartBatchEnrich.disabled = true;
    try {
      const res = await fetch("/api/enrichment/batch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar el lote");
      closeModalById("enrich-batch-modal");
      openJobProgressModal("Enriqueciendo desde Wookieepedia (EN)", job, { cancellable: true });
    } catch (err) {
      showToast(err.message, "error");
      elBtnStartBatchEnrich.disabled = false;
    }
  });

  // --- Modal 8: Maintenance — Empty `.txt` Cleanup ---

  function updateTxtCleanupConfirmState() {
    const fileChecks = elTxtEmptyFilesList.querySelectorAll('input[type="checkbox"]:checked').length;
    const dbChecks = elTxtRemoveDbCheckbox.checked
      ? elTxtDbRecordsList.querySelectorAll('input[type="checkbox"]:checked').length
      : 0;
    const total = fileChecks + dbChecks;
    elBtnConfirmTxtCleanup.disabled = total === 0;
    const parts = [];
    if (fileChecks > 0) parts.push(`${fileChecks} archivo(s) .txt`);
    if (dbChecks > 0) parts.push(`${dbChecks} registro(s) en DB`);
    elBtnConfirmTxtCleanup.textContent = parts.length
      ? `Confirmar eliminación (${parts.join(" + ")})`
      : "Confirmar eliminación";
  }

  async function loadEmptyTxtPreview() {
    elTxtCleanupSummary.textContent = "Escaneando Canon\\ (sin descargar archivos)…";
    elTxtEmptyFilesList.innerHTML = "";
    elTxtDbRecordsList.innerHTML = "";
    elTxtDbSection.classList.add("hidden");
    elTxtNonEmptyInfo.classList.add("hidden");
    elTxtRemoveDbCheckbox.checked = false;
    elTxtDbRecordsList.classList.add("hidden");
    elBtnConfirmTxtCleanup.disabled = true;

    try {
      const res = await fetch("/api/maintenance/empty-txt/preview");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Error escaneando archivos .txt");
      state.txtScan = data;

      const s = data.summary;
      elTxtCleanupSummary.innerHTML = `Encontrados <strong>${formatNumber(
        s.empty_files_count
      )}</strong> archivo(s) <code>.txt</code> vacíos (0 bytes) en disco · <strong>${formatNumber(
        s.matched_db_count + s.db_only_count
      )}</strong> registro(s) placeholder <code>.txt</code> en SQLite · <strong>${formatNumber(
        s.non_empty_skipped_count
      )}</strong> <code>.txt</code> con contenido protegidos.`;

      if (!data.empty_files.length) {
        elTxtEmptyFilesList.innerHTML = `<div class="inbox-empty">No se encontraron archivos .txt vacíos (0 bytes) en Canon\\.</div>`;
      } else {
        for (const f of data.empty_files) {
          const row = document.createElement("label");
          row.className = "txt-item-row";
          const left = document.createElement("div");
          left.className = "txt-item-left";
          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.checked = true;
          cb.dataset.relPath = f.rel_path;
          cb.addEventListener("change", updateTxtCleanupConfirmState);
          left.appendChild(cb);

          const pathSpan = document.createElement("span");
          pathSpan.className = "txt-item-path";
          pathSpan.textContent = f.rel_path;
          left.appendChild(pathSpan);
          row.appendChild(left);

          const badge = document.createElement("span");
          const hasDb = (f.matched_db_items || []).length > 0;
          badge.className = `txt-item-badge${hasDb ? " has-db" : ""}`;
          badge.textContent = hasDb
            ? `0 B · En DB (${f.matched_db_items.map((m) => m.order_code).join(", ")})`
            : "0 B · Huérfano en disco";
          row.appendChild(badge);
          elTxtEmptyFilesList.appendChild(row);
        }
      }

      // Collect all matching DB placeholder records (from empty files + db-only)
      const dbCandidates = [];
      const seenDbIds = new Set();
      for (const f of data.empty_files) {
        for (const m of f.matched_db_items || []) {
          if (!seenDbIds.has(m.id)) {
            seenDbIds.add(m.id);
            dbCandidates.push({ ...m, source_note: `Disco: ${f.filename}` });
          }
        }
      }
      for (const m of data.db_only_placeholders || []) {
        if (!seenDbIds.has(m.id)) {
          seenDbIds.add(m.id);
          dbCandidates.push({ ...m, source_note: "Solo en catalog.db" });
        }
      }

      if (dbCandidates.length > 0) {
        elTxtDbSection.classList.remove("hidden");
        for (const rec of dbCandidates) {
          const row = document.createElement("label");
          row.className = "txt-item-row";
          const left = document.createElement("div");
          left.className = "txt-item-left";
          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.checked = true;
          cb.dataset.dbItemId = String(rec.id);
          cb.addEventListener("change", updateTxtCleanupConfirmState);
          left.appendChild(cb);

          const info = document.createElement("span");
          info.className = "txt-item-path";
          info.textContent = `[${rec.order_code}] ${rec.title} (${rec.era || "Sin era"})`;
          left.appendChild(info);
          row.appendChild(left);

          const badge = document.createElement("span");
          badge.className = "txt-item-badge has-db";
          badge.textContent = rec.source_note;
          row.appendChild(badge);
          elTxtDbRecordsList.appendChild(row);
        }
      }

      if (data.non_empty_skipped && data.non_empty_skipped.length > 0) {
        elTxtNonEmptyInfo.textContent = `Protegidos (no vacíos, no se borran): ${data.non_empty_skipped
          .slice(0, 5)
          .map((x) => `${x.rel_path} (${x.size_bytes} B)`)
          .join(", ")}${data.non_empty_skipped.length > 5 ? "…" : ""}`;
        elTxtNonEmptyInfo.classList.remove("hidden");
      }

      updateTxtCleanupConfirmState();
    } catch (err) {
      elTxtCleanupSummary.textContent = err.message;
      showToast(err.message, "error");
    }
  }

  elBtnOpenTxtCleanup.addEventListener("click", () => {
    elTxtCleanupModal.classList.remove("hidden");
    loadEmptyTxtPreview();
  });

  elBtnTxtRescan.addEventListener("click", loadEmptyTxtPreview);
  elBtnTxtSelectAll.addEventListener("click", () => {
    for (const cb of elTxtEmptyFilesList.querySelectorAll('input[type="checkbox"]')) cb.checked = true;
    updateTxtCleanupConfirmState();
  });
  elBtnTxtSelectNone.addEventListener("click", () => {
    for (const cb of elTxtEmptyFilesList.querySelectorAll('input[type="checkbox"]')) cb.checked = false;
    updateTxtCleanupConfirmState();
  });
  elTxtRemoveDbCheckbox.addEventListener("change", () => {
    elTxtDbRecordsList.classList.toggle("hidden", !elTxtRemoveDbCheckbox.checked);
    updateTxtCleanupConfirmState();
  });

  elBtnConfirmTxtCleanup.addEventListener("click", async () => {
    const relPaths = Array.from(
      elTxtEmptyFilesList.querySelectorAll('input[type="checkbox"]:checked')
    ).map((cb) => cb.dataset.relPath);
    const dbIds = elTxtRemoveDbCheckbox.checked
      ? Array.from(elTxtDbRecordsList.querySelectorAll('input[type="checkbox"]:checked')).map((cb) =>
          Number(cb.dataset.dbItemId)
        )
      : [];

    if (!relPaths.length && !dbIds.length) return;

    elBtnConfirmTxtCleanup.disabled = true;
    try {
      const res = await fetch("/api/maintenance/empty-txt/cleanup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rel_paths: relPaths, remove_db_item_ids: dbIds }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo completar la limpieza");

      showToast(
        `Limpieza completada: ${data.deleted_files_count} archivo(s) .txt eliminados y ${data.deleted_db_count} registro(s) limpiados de SQLite.`,
        "success"
      );
      await Promise.all([loadEmptyTxtPreview(), loadMeta(), loadItems(), loadConfig()]);
    } catch (err) {
      showToast(err.message, "error");
      updateTxtCleanupConfirmState();
    }
  });

  // --- Modal 6: Settings ---

  elBtnOpenSettings.addEventListener("click", () => {
    elSettingsModal.classList.remove("hidden");
    loadConfig();
    elInputDataRoot.focus();
  });

  elSettingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const newPath = elInputDataRoot.value.trim();
    if (!newPath) {
      showToast("Introduce una ruta válida.", "error");
      return;
    }

    try {
      const res = await fetch("/api/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ data_root: newPath }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo guardar config.json");
      state.config = data;
      renderConfig(data);
      if (data.data_root_exists && data.canon_exists) {
        showToast("Ruta actualizada y verificada en config.json.", "success");
      } else {
        showToast("Ruta guardada, pero la carpeta Canon no existe en esa ubicación.", "error");
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Generic modal close triggers
  for (const btn of document.querySelectorAll("[data-close-modal]")) {
    btn.addEventListener("click", () => closeModalById(btn.dataset.closeModal));
  }
  for (const backdrop of [
    elEditModal,
    elSeriesModal,
    elReorderModal,
    elConfirmDatesModal,
    elDriveSyncModal,
    elGitHubPublishModal,
    elEnrichBatchModal,
    elTxtCleanupModal,
    elTlLinkModal,
    elTlReorderModal,
    elSettingsModal,
  ]) {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) backdrop.classList.add("hidden");
    });
  }

  // --- Main Toolbar Events ---

  elSearch.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      state.q = elSearch.value.trim();
      state.page = 1;
      loadItems();
    }, 150);
  });

  elClearSearch.addEventListener("click", () => {
    elSearch.value = "";
    state.q = "";
    state.page = 1;
    loadItems();
    elSearch.focus();
  });

  elEra.addEventListener("change", () => {
    state.era = elEra.value;
    state.page = 1;
    loadItems();
  });

  elType.addEventListener("change", () => {
    state.item_type = elType.value;
    state.page = 1;
    loadItems();
  });

  elSource.addEventListener("change", () => {
    state.source = elSource.value;
    state.page = 1;
    loadItems();
  });

  elReadStatus.addEventListener("change", () => {
    state.read_status = elReadStatus.value;
    state.page = 1;
    loadItems();
  });

  elSort.addEventListener("change", () => {
    state.sort = elSort.value;
    state.page = 1;
    loadItems();
  });

  elToggleInacc.addEventListener("change", () => {
    state.include_inaccessible = elToggleInacc.checked;
    state.page = 1;
    updateMissingDateCountLabel();
    updateReadStatusOptions();
    loadItems();
  });

  elToggleMissingDate.addEventListener("change", () => {
    state.missing_date_only = elToggleMissingDate.checked;
    state.page = 1;
    loadItems();
  });

  elToggleThumbs.addEventListener("change", () => {
    state.showThumbs = elToggleThumbs.checked;
    localStorage.setItem("sw_catalog_show_thumbs", String(state.showThumbs));
    if (state.viewMode === "table") renderTable(state.currentItems);
  });

  elBtnViewTable.addEventListener("click", () => setViewMode("table"));
  elBtnViewGrid.addEventListener("click", () => setViewMode("grid"));

  elSelectAllPage.addEventListener("change", () => {
    const checked = elSelectAllPage.checked;
    for (const item of state.currentItems) {
      if (checked) state.selectedIds.add(item.id);
      else state.selectedIds.delete(item.id);
    }
    renderCatalog(state.currentItems);
  });

  elBtnSelectPage.addEventListener("click", () => {
    for (const item of state.currentItems) state.selectedIds.add(item.id);
    renderCatalog(state.currentItems);
  });

  elBtnClearSelection.addEventListener("click", () => {
    state.selectedIds.clear();
    renderCatalog(state.currentItems);
  });

  elPageSize.addEventListener("change", () => {
    state.page_size = Number(elPageSize.value) || 100;
    state.page = 1;
    loadItems();
  });

  elResetFilters.addEventListener("click", () => {
    state.q = "";
    state.era = "";
    state.item_type = "";
    state.source = "";
    state.read_status = "all";
    state.sort = "chronology";
    state.include_inaccessible = false;
    state.missing_date_only = false;
    state.page = 1;

    elSearch.value = "";
    elEra.value = "";
    elType.value = "";
    elSource.value = "";
    elReadStatus.value = "all";
    elSort.value = "chronology";
    elToggleInacc.checked = false;
    elToggleMissingDate.checked = false;

    updateMissingDateCountLabel();
    updateReadStatusOptions();
    loadItems();
  });

  function goToPage(page) {
    state.page = Math.max(1, Math.min(page, state.total_pages));
    loadItems();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  elFirstPage.addEventListener("click", () => goToPage(1));
  elPrevPage.addEventListener("click", () => goToPage(state.page - 1));
  elNextPage.addEventListener("click", () => goToPage(state.page + 1));
  elLastPage.addEventListener("click", () => goToPage(state.total_pages));

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      for (const m of [
        elEditModal,
        elSeriesModal,
        elReorderModal,
        elConfirmDatesModal,
        elDriveSyncModal,
        elGitHubPublishModal,
        elEnrichBatchModal,
        elTxtCleanupModal,
        elTlLinkModal,
        elTlReorderModal,
        elSettingsModal,
      ]) {
        if (!m.classList.contains("hidden")) m.classList.add("hidden");
      }
      return;
    }
    const tag = document.activeElement?.tagName;
    if (
      e.key === "/" &&
      state.activeTab === "catalog" &&
      !isAnyModalOpen() &&
      tag !== "INPUT" &&
      tag !== "TEXTAREA" &&
      tag !== "SELECT"
    ) {
      e.preventDefault();
      elSearch.focus();
    }
  });

  // --- Navigation Tabs & Inbox (`Canon\Entrada`) + Timeline Wookieepedia ---

  function switchTab(tabName) {
    state.activeTab = tabName;
    const isCatalog = tabName === "catalog";
    const isInbox = tabName === "inbox";
    const isTimeline = tabName === "timeline";
    elTabBtnCatalog.classList.toggle("active", isCatalog);
    elTabBtnInbox.classList.toggle("active", isInbox);
    elTabBtnTimeline.classList.toggle("active", isTimeline);
    elViewCatalog.classList.toggle("hidden", !isCatalog);
    elViewInbox.classList.toggle("hidden", !isInbox);
    elViewTimeline.classList.toggle("hidden", !isTimeline);
    if (isInbox) {
      loadInbox();
    } else if (isTimeline) {
      loadTimelineSummary();
      loadTimelineUpdates(false);
      loadTimelineEntries();
    }
  }

  elTabBtnCatalog.addEventListener("click", () => switchTab("catalog"));
  elTabBtnInbox.addEventListener("click", () => switchTab("inbox"));
  elTabBtnTimeline.addEventListener("click", () => switchTab("timeline"));

  async function loadInbox() {
    try {
      const res = await fetch("/api/inbox");
      if (!res.ok) throw new Error("No se pudo leer Canon\\Entrada");
      const data = await res.json();
      state.inbox = data;

      elInboxPathDisplay.textContent = data.path;
      elInboxCountBadge.textContent = String(data.count);
      elInboxCountBadge.classList.toggle("has-items", data.count > 0);
      elInboxFilesSummary.textContent = `${data.count} ${data.count === 1 ? "archivo pendiente" : "archivos pendientes"}`;

      // Populate Era dropdown from config
      const prevEra = elInboxEra.value;
      elInboxEra.innerHTML = `<option value="">Selecciona una Era…</option>`;
      for (const era of data.eras || []) {
        const opt = document.createElement("option");
        opt.value = era;
        opt.textContent = era;
        elInboxEra.appendChild(opt);
      }
      if (prevEra) elInboxEra.value = prevEra;

      renderInboxFileList(data.files || [], data.error);

      // If selected file no longer exists in Entrada, clear selection
      if (
        state.inboxSelectedFile &&
        !(data.files || []).some((f) => f.filename === state.inboxSelectedFile.filename)
      ) {
        clearInboxSelection();
      }
    } catch (err) {
      elInboxFileList.innerHTML = `<div class="inbox-empty">Error al leer la bandeja de entrada: ${escapeHtml(err.message)}</div>`;
    }
  }

  function renderInboxFileList(files, errorMsg) {
    elInboxFileList.innerHTML = "";
    if (errorMsg) {
      const div = document.createElement("div");
      div.className = "inbox-empty";
      div.textContent = errorMsg;
      elInboxFileList.appendChild(div);
      return;
    }
    if (!files.length) {
      const div = document.createElement("div");
      div.className = "inbox-empty";
      div.textContent =
        "No hay archivos pendientes en Canon\\Entrada. Deposita nuevos archivos allí y pulsa «Refrescar lista».";
      elInboxFileList.appendChild(div);
      return;
    }

    for (const f of files) {
      const row = document.createElement("div");
      row.className = "inbox-file-row";
      if (state.inboxSelectedFile && state.inboxSelectedFile.filename === f.filename) {
        row.classList.add("selected");
      }

      const info = document.createElement("div");
      info.className = "inbox-file-info";
      const nameSpan = document.createElement("span");
      nameSpan.className = "inbox-file-name";
      nameSpan.textContent = f.filename;
      info.appendChild(nameSpan);

      if (f.extension) {
        const ext = document.createElement("span");
        ext.className = "ext-tag";
        ext.textContent = f.extension;
        info.appendChild(ext);
      }
      row.appendChild(info);

      const actions = document.createElement("div");
      actions.className = "inbox-file-actions";

      const btnOpen = document.createElement("button");
      btnOpen.type = "button";
      btnOpen.className = "btn-secondary";
      btnOpen.style.padding = "5px 10px";
      btnOpen.style.fontSize = "12px";
      btnOpen.textContent = "Abrir";
      btnOpen.title = "Abrir archivo para revisarlo antes de catalogar";
      btnOpen.addEventListener("click", () => handleOpenInboxFile(f.filename));
      actions.appendChild(btnOpen);

      const btnSelect = document.createElement("button");
      btnSelect.type = "button";
      btnSelect.className = "btn-primary";
      btnSelect.style.padding = "5px 11px";
      btnSelect.style.fontSize = "12px";
      btnSelect.textContent =
        state.inboxSelectedFile && state.inboxSelectedFile.filename === f.filename
          ? "Seleccionado"
          : "Catalogar";
      btnSelect.addEventListener("click", () => selectInboxFile(f));
      actions.appendChild(btnSelect);

      row.appendChild(actions);
      elInboxFileList.appendChild(row);
    }
  }

  async function handleOpenInboxFile(filename) {
    try {
      const res = await fetch("/api/inbox/open-file", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo abrir el archivo");
      showToast(`Abriendo «${filename}»`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  elBtnInboxOpenFolder.addEventListener("click", async () => {
    try {
      const res = await fetch("/api/inbox/open-folder", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo abrir la carpeta");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  elBtnInboxRefresh.addEventListener("click", () => {
    loadInbox();
    showToast("Lista de Canon\\Entrada actualizada.", "info");
  });

  function clearInboxSelection() {
    state.inboxSelectedFile = null;
    state.inboxTarget = null;
    state.inboxPreview = null;
    state.inboxUrlAutoFilledFor = null;
    elInboxForm.classList.add("hidden");
    elInboxPreviewBox.classList.add("hidden");
    elInboxSelectedTarget.classList.add("hidden");
    elBtnInboxConfirm.disabled = true;
    renderInboxFileList(state.inbox.files || [], state.inbox.error);
  }

  function selectInboxFile(fileObj) {
    state.inboxSelectedFile = fileObj;
    state.inboxTarget = null;
    state.inboxPreview = null;
    state.inboxUrlAutoFilledFor = null;

    elInboxSelectedFileLabel.textContent = `Archivo original: ${fileObj.filename}`;
    elInboxTitle.value = fileObj.stem || fileObj.filename;
    elInboxSource.value = "";
    elInboxUrl.value = "";
    elInboxUrlHint.classList.add("hidden");
    updateInboxUrlPreviewLink();
    elInboxType.value = fileObj.suggested_type || "";
    elInboxEra.value = "";
    elInboxPubDatePicker.value = "";
    elInboxPubDateText.value = "";
    elInboxYearMode.value = "UNKNOWN";
    elInboxYearNumber.value = "";
    elInboxYearNumber.disabled = true;

    elInboxTargetSearch.value = "";
    elInboxSelectedTarget.classList.add("hidden");
    elInboxPreviewBox.classList.add("hidden");
    elInboxShareCheckbox.checked = false;
    elInboxShareCheckbox.disabled = true;
    elInboxShareRow.classList.add("disabled");
    elBtnInboxConfirm.disabled = true;

    elInboxForm.classList.remove("hidden");
    renderInboxFileList(state.inbox.files || [], state.inbox.error);
    updateInboxFilenamePreview();
    loadInboxTargets("");
    elInboxTitle.focus();
    elInboxForm.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  elBtnInboxCancelSelect.addEventListener("click", clearInboxSelection);
  elBtnInboxResetForm.addEventListener("click", () => {
    if (state.inboxSelectedFile) selectInboxFile(state.inboxSelectedFile);
  });

  function updateInboxFilenamePreview() {
    const f = state.inboxSelectedFile;
    if (!f) return;
    const orderPrefix = state.inboxPreview?.new_item?.order_code || "XXXX";
    const safeTitle = sanitizeFilenamePart(elInboxTitle.value);
    const ext = f.extension ? `.${f.extension}` : "";
    const eraPrefix = elInboxEra.value ? `Canon\\${elInboxEra.value}\\` : "";
    elInboxFilenamePreview.textContent = safeTitle
      ? `${eraPrefix}${orderPrefix}.- ${safeTitle}${ext}`
      : "—";
  }

  function updateInboxUrlPreviewLink() {
    const val = elInboxUrl.value.trim();
    if (val && (val.startsWith("http://") || val.startsWith("https://"))) {
      elInboxUrlPreview.href = val;
      elInboxUrlPreview.classList.remove("hidden");
    } else {
      elInboxUrlPreview.classList.add("hidden");
    }
  }

  // Predictive Series autocomplete with auto-fill of wookieepedia_url
  function renderSeriesAutocomplete(query) {
    if (!state.meta || !state.meta.sources.length) {
      elInboxSourceDropdown.classList.add("hidden");
      return;
    }
    const q = query.trim().toLowerCase();
    const matches = state.meta.sources
      .filter((s) => !q || s.value.toLowerCase().includes(q))
      .sort((a, b) => {
        const aStarts = q && a.value.toLowerCase().startsWith(q) ? 0 : 1;
        const bStarts = q && b.value.toLowerCase().startsWith(q) ? 0 : 1;
        if (aStarts !== bStarts) return aStarts - bStarts;
        return a.value.localeCompare(b.value, "es", { sensitivity: "base" });
      })
      .slice(0, 15);

    if (!matches.length) {
      elInboxSourceDropdown.classList.add("hidden");
      return;
    }

    elInboxSourceDropdown.innerHTML = "";
    for (const s of matches) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "autocomplete-item";
      const label = document.createElement("span");
      label.textContent = s.value;
      btn.appendChild(label);

      const meta = document.createElement("span");
      meta.className = "autocomplete-meta";
      meta.textContent = `${formatNumber(s.count)}${s.wookieepedia_url ? " · Wookieepedia ↗" : ""}`;
      btn.appendChild(meta);

      btn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        elInboxSource.value = s.value;
        elInboxSourceDropdown.classList.add("hidden");
        applySeriesUrlAutofill(s);
      });
      elInboxSourceDropdown.appendChild(btn);
    }
    elInboxSourceDropdown.classList.remove("hidden");
  }

  function applySeriesUrlAutofill(seriesObj) {
    if (seriesObj && seriesObj.wookieepedia_url) {
      elInboxUrl.value = seriesObj.wookieepedia_url;
      state.inboxUrlAutoFilledFor = seriesObj.value;
      elInboxUrlHint.classList.remove("hidden");
    } else {
      if (state.inboxUrlAutoFilledFor) {
        elInboxUrl.value = "";
        state.inboxUrlAutoFilledFor = null;
      }
      elInboxUrlHint.classList.add("hidden");
    }
    updateInboxUrlPreviewLink();
  }

  elInboxSource.addEventListener("focus", () => renderSeriesAutocomplete(elInboxSource.value));
  elInboxSource.addEventListener("input", () => {
    renderSeriesAutocomplete(elInboxSource.value);
    const exact = (state.meta?.sources || []).find(
      (s) => s.value.toLowerCase() === elInboxSource.value.trim().toLowerCase()
    );
    if (exact) {
      applySeriesUrlAutofill(exact);
    } else {
      if (state.inboxUrlAutoFilledFor) {
        elInboxUrl.value = "";
        state.inboxUrlAutoFilledFor = null;
      }
      elInboxUrlHint.classList.add("hidden");
      updateInboxUrlPreviewLink();
    }
  });
  elInboxSource.addEventListener("blur", () => {
    window.setTimeout(() => elInboxSourceDropdown.classList.add("hidden"), 120);
  });

  elInboxUrl.addEventListener("input", () => {
    state.inboxUrlAutoFilledFor = null;
    elInboxUrlHint.classList.add("hidden");
    updateInboxUrlPreviewLink();
  });

  elInboxPubDatePicker.addEventListener("change", () => {
    if (elInboxPubDatePicker.value) {
      elInboxPubDateText.value = elInboxPubDatePicker.value;
    }
    scheduleInboxPreview();
  });

  elInboxPubDateText.addEventListener("input", () => {
    const v = elInboxPubDateText.value.trim();
    elInboxPubDatePicker.value = ISO_DATE_RE.test(v) ? v : "";
    scheduleInboxPreview();
  });

  elInboxYearMode.addEventListener("change", () => {
    const isUnknown = elInboxYearMode.value === "UNKNOWN";
    elInboxYearNumber.disabled = isUnknown;
    if (isUnknown) {
      elInboxYearNumber.value = "";
    } else {
      elInboxYearNumber.focus();
    }
    scheduleInboxPreview();
  });

  elInboxYearNumber.addEventListener("input", scheduleInboxPreview);
  elInboxTitle.addEventListener("input", () => {
    updateInboxFilenamePreview();
    syncInboxAutoShareCheckbox();
    scheduleInboxPreview();
  });
  elInboxType.addEventListener("change", scheduleInboxPreview);
  elInboxEra.addEventListener("change", () => {
    updateInboxFilenamePreview();
    scheduleInboxPreview();
  });

  // Target search for "Insertar después de..."
  async function loadInboxTargets(query) {
    const params = new URLSearchParams({ q: query, limit: "30" });
    try {
      const res = await fetch(`/api/items/search-targets?${params.toString()}`);
      if (!res.ok) throw new Error("Error buscando materiales de posición");
      const data = await res.json();
      renderInboxTargetList(data.items || []);
    } catch {
      elInboxTargetResults.innerHTML = `<div class="target-result-item">Error al buscar materiales.</div>`;
    }
  }

  function renderInboxTargetList(items) {
    elInboxTargetResults.innerHTML = "";
    if (!items.length) {
      const empty = document.createElement("div");
      empty.className = "target-result-item";
      empty.textContent = "Sin coincidencias.";
      elInboxTargetResults.appendChild(empty);
      return;
    }
    for (const t of items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "target-result-item";
      if (state.inboxTarget && state.inboxTarget.id === t.id) {
        btn.classList.add("selected");
      }

      const b = document.createElement("span");
      b.className = `order-badge${t.is_accessible ? "" : " inaccessible"}`;
      b.textContent = t.order_code;
      btn.appendChild(b);

      const titleSpan = document.createElement("span");
      titleSpan.className = "target-result-title";
      titleSpan.textContent = t.title;
      btn.appendChild(titleSpan);

      const eraSpan = document.createElement("span");
      eraSpan.className = "target-result-era";
      eraSpan.textContent = `${t.year_display || "-"} · ${t.era || "Sin era"}`;
      btn.appendChild(eraSpan);

      btn.addEventListener("click", () => selectInboxTarget(t));
      elInboxTargetResults.appendChild(btn);
    }
  }

  function syncInboxAutoShareCheckbox() {
    const target = state.inboxTarget;
    if (!target || target.id === null || !target.is_accessible) return;
    const newTitle = elInboxTitle.value.trim().toLowerCase();
    if (newTitle && newTitle === (target.title || "").trim().toLowerCase()) {
      elInboxShareCheckbox.checked = true;
    }
  }

  function selectInboxTarget(target) {
    state.inboxTarget = target;
    elInboxSelectedTarget.classList.remove("hidden");

    if (target.id === null) {
      elInboxSelectedTarget.textContent =
        "Posición seleccionada: Al principio del catálogo (posición 1)";
      elInboxShareCheckbox.checked = false;
      elInboxShareCheckbox.disabled = true;
      elInboxShareRow.classList.add("disabled");
      if (!elInboxEra.value && (state.inbox.eras || []).length) {
        elInboxEra.value = state.inbox.eras[0];
      }
    } else {
      elInboxSelectedTarget.textContent = `Insertar después de: [${target.order_code}] «${target.title}» (${target.year_display || "-"} · ${target.era || "Sin era"})`;
      const canShare = Boolean(target.is_accessible);
      elInboxShareCheckbox.disabled = !canShare;
      elInboxShareRow.classList.toggle("disabled", !canShare);
      elInboxShareCheckbox.checked =
        canShare &&
        elInboxTitle.value.trim().toLowerCase() === (target.title || "").trim().toLowerCase();

      // Auto-select Era from target if Era is empty
      if (!elInboxEra.value && target.era) {
        elInboxEra.value = target.era;
      }
    }

    updateInboxFilenamePreview();
    fetchInboxPreview();
  }

  elInboxTargetSearch.addEventListener("input", () => {
    window.clearTimeout(inboxTargetSearchTimer);
    inboxTargetSearchTimer = window.setTimeout(() => {
      loadInboxTargets(elInboxTargetSearch.value.trim());
    }, 150);
  });

  elBtnInboxInsertStart.addEventListener("click", () => {
    selectInboxTarget({ id: null });
  });

  elInboxShareCheckbox.addEventListener("change", () => {
    if (state.inboxTarget !== null) fetchInboxPreview();
  });

  function buildInboxPayload() {
    const mode = elInboxYearMode.value;
    let yearVal = null;
    if (mode !== "UNKNOWN") {
      const raw = elInboxYearNumber.value.trim();
      if (/^\d+$/.test(raw)) yearVal = Number.parseInt(raw, 10);
    }
    return {
      source_filename: state.inboxSelectedFile?.filename || "",
      title: elInboxTitle.value.trim(),
      item_type: elInboxType.value,
      era: elInboxEra.value,
      source: elInboxSource.value.trim() || null,
      wookieepedia_url: elInboxUrl.value.trim() || null,
      publication_date: elInboxPubDateText.value.trim() || null,
      year_mode: mode,
      year: yearVal,
      after_item_id: state.inboxTarget ? state.inboxTarget.id : null,
      share_order_with_target: elInboxShareCheckbox.checked,
    };
  }

  function scheduleInboxPreview() {
    window.clearTimeout(inboxPreviewTimer);
    inboxPreviewTimer = window.setTimeout(() => {
      if (state.inboxSelectedFile && state.inboxTarget !== null) {
        fetchInboxPreview();
      }
    }, 220);
  }

  async function fetchInboxPreview() {
    if (!state.inboxSelectedFile || state.inboxTarget === null) return;

    const payload = buildInboxPayload();
    if (!payload.title || !payload.item_type || !payload.era) {
      elInboxPreviewBox.classList.remove("hidden");
      elInboxNeighbors.innerHTML = "";
      elInboxPreviewList.innerHTML = "";
      elInboxPreviewError.classList.add("hidden");
      elInboxPreviewSummary.textContent =
        "Completa Título, Tipo y Era para ver la previsualización completa de orden y archivos.";
      elBtnInboxConfirm.disabled = true;
      return;
    }

    if (payload.year_mode !== "UNKNOWN" && payload.year === null) {
      elInboxPreviewBox.classList.remove("hidden");
      elInboxPreviewSummary.textContent = "Introduce un número entero para el año cronológico (o elige Desconocido).";
      elInboxPreviewError.classList.add("hidden");
      elBtnInboxConfirm.disabled = true;
      return;
    }

    elBtnInboxConfirm.disabled = true;
    elInboxPreviewBox.classList.remove("hidden");
    elInboxPreviewError.classList.add("hidden");
    elInboxPreviewSummary.textContent = "Calculando inserción y desplazamiento en cascada…";
    elInboxPreviewList.innerHTML = "";

    try {
      const res = await fetch("/api/inbox/ingest/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const plan = await res.json();
      if (!res.ok) throw new Error(plan.detail || "No se pudo calcular la previsualización");

      state.inboxPreview = plan;
      updateInboxFilenamePreview();

      // Render Antes / Nuevo / Después neighbors
      elInboxNeighbors.innerHTML = "";
      const addNeighbor = (tag, orderText, titleText, isNew = false) => {
        const div = document.createElement("div");
        div.className = `neighbor-row${isNew ? " neighbor-new" : ""}`;
        div.innerHTML = `<span class="neighbor-tag">${escapeHtml(tag)}</span><span class="order-badge">${escapeHtml(orderText)}</span><span class="neighbor-title">${escapeHtml(titleText)}</span>`;
        elInboxNeighbors.appendChild(div);
      };

      if (plan.before_item) {
        addNeighbor("Antes", plan.before_item.order_code, plan.before_item.title);
      } else {
        addNeighbor("Antes", "—", "Inicio del catálogo");
      }
      addNeighbor("Nuevo", plan.new_item.order_code, plan.new_item.title, true);
      if (plan.after_item) {
        const afterOrderLabel =
          plan.after_item.old_order_code !== plan.after_item.new_order_code
            ? `${plan.after_item.old_order_code}→${plan.after_item.new_order_code}`
            : plan.after_item.new_order_code;
        addNeighbor("Después", afterOrderLabel, plan.after_item.title);
      } else {
        addNeighbor("Después", "—", "Final del catálogo");
      }

      const ctText = plan.new_item.creation_time_will_apply
        ? `CreationTime → ${plan.new_item.applied_creation_time}`
        : "sin fecha exacta (no cambia CreationTime)";

      elInboxPreviewSummary.innerHTML = `Orden asignado: <strong>${escapeHtml(plan.new_item.order_code)}</strong> · Archivo final: <code>${escapeHtml(plan.new_item.new_filename)}</code> · ${escapeHtml(ctText)} · Se renombrarán <strong>${formatNumber(plan.disk_renames_count)}</strong> archivo(s) existentes en orden inverso.`;

      if (!plan.can_execute) {
        const problems = [];
        if (plan.missing_sources.length) {
          problems.push(`Faltan ${plan.missing_sources.length} archivo(s) en disco (ej. ${plan.missing_sources[0]}).`);
        }
        if (plan.orphan_collisions.length) {
          problems.push(`Colisión con archivo existente en disco (ej. ${plan.orphan_collisions[0]}).`);
        }
        elInboxPreviewError.textContent = problems.join(" ");
        elInboxPreviewError.classList.remove("hidden");
        elBtnInboxConfirm.disabled = true;
        return;
      }

      const addRenameLine = (r) => {
        const div = document.createElement("div");
        div.className = "preview-rename-line";
        div.textContent = `${r.old_filename}  →  ${r.new_filename}`;
        elInboxPreviewList.appendChild(div);
      };
      for (const r of plan.preview_first) addRenameLine(r);
      if (plan.disk_renames_count > 10) {
        const sep = document.createElement("div");
        sep.className = "preview-rename-sep";
        sep.textContent = `… (${plan.disk_renames_count - 10} archivos intermedios en orden inverso) …`;
        elInboxPreviewList.appendChild(sep);
      }
      for (const r of plan.preview_last) addRenameLine(r);

      elBtnInboxConfirm.disabled = false;
    } catch (err) {
      elInboxPreviewError.textContent = err.message;
      elInboxPreviewError.classList.remove("hidden");
      elBtnInboxConfirm.disabled = true;
    }
  }

  elInboxForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.inboxSelectedFile || state.inboxTarget === null) return;

    const payload = buildInboxPayload();
    elBtnInboxConfirm.disabled = true;
    try {
      const res = await fetch("/api/inbox/ingest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo añadir el material");

      openJobProgressModal("Añadiendo nuevo material al catálogo", job);
    } catch (err) {
      showToast(err.message, "error");
      elBtnInboxConfirm.disabled = false;
    }
  });

  // =========================================================================
  // VIEW 3: TIMELINE WOOKIEEPEDIA (Fase 6 / Paso 1: Calibración inicial)
  // =========================================================================

  const TL_STATUS_LABELS = {
    matched: "Emparejada",
    probable: "Probable",
    unreviewed: "Pendiente",
    ignored: "Ignorada",
    missing: "Me falta",
  };
  const TL_EXCLUDED_CODES = new Set(["YR", "P", "RPG", "ADAPT"]);

  function updateTimelineResetVisibility() {
    const tl = state.timeline;
    const hasFilter = Boolean(
      tl.q || tl.status !== "all" || tl.code !== "all" || tl.has_date !== "all" || tl.uncertain_only
    );
    elBtnTlResetFilters.classList.toggle("hidden", !hasFilter);
    elBtnTlClearSearch.classList.toggle("hidden", !tl.q);
  }

  function clearTimelineSelection() {
    state.timeline.selectedIds.clear();
    state.timeline.selectAllFiltered = false;
    updateTimelineSelectionBar();
  }

  function updateTimelineSelectionBar() {
    const tl = state.timeline;
    const count = tl.selectAllFiltered ? tl.total : tl.selectedIds.size;
    elTlSelectionBar.classList.toggle("hidden", count === 0);
    elTlSelectionLabel.textContent = tl.selectAllFiltered
      ? `Todas las ${formatNumber(tl.total)} entradas filtradas seleccionadas`
      : `${formatNumber(count)} ${count === 1 ? "entrada seleccionada" : "entradas seleccionadas"}`;

    elTlFilteredCountBtn.textContent = formatNumber(tl.total);
    elBtnTlSelectAllFiltered.disabled = tl.total === 0;
    elBtnTlSelectAllFiltered.classList.toggle("btn-tool-accent", tl.selectAllFiltered);

    if (elTlSelectPage) {
      const pageIds = tl.items.map((i) => i.id);
      const allPageChecked =
        tl.selectAllFiltered ||
        (pageIds.length > 0 && pageIds.every((id) => tl.selectedIds.has(id)));
      elTlSelectPage.checked = allPageChecked;
      elTlSelectPage.indeterminate =
        !allPageChecked && pageIds.some((id) => tl.selectedIds.has(id));
    }
  }

  function syncTimelineStatCardActive() {
    for (const btn of elTlSummaryGrid.querySelectorAll(".tl-stat-card")) {
      btn.classList.toggle("active", btn.dataset.tlStatus === state.timeline.status);
    }
  }

  async function loadTimelineSummary() {
    try {
      const res = await fetch("/api/timeline/summary");
      if (!res.ok) return;
      const data = await res.json();
      state.timeline.summary = data;

      const c = data.counts || {};
      elTlStatMatched.textContent = formatNumber(c.matched || 0);
      elTlStatProbable.textContent = formatNumber(c.probable || 0);
      elTlStatUnreviewed.textContent = formatNumber(c.unreviewed || 0);
      elTlStatIgnored.textContent = formatNumber(c.ignored || 0);
      elTlStatMissing.textContent = formatNumber(c.missing || 0);
      elTlCountUncertain.textContent = `(${formatNumber(data.uncertain_count || 0)})`;

      const pendingTotal = (c.probable || 0) + (c.unreviewed || 0);
      elTimelinePendingBadge.textContent = formatNumber(pendingTotal);
      elTimelinePendingBadge.classList.toggle("has-items", pendingTotal > 0);

      if (data.last_sync_at || data.last_updated) {
        const dt = new Date(data.last_sync_at || data.last_updated);
        const days = data.days_since_last_sync;
        const daysLabel =
          days === 0 ? "hoy" : days === 1 ? "hace 1 día" : days != null ? `hace ${days} días` : "";
        elTlLastSync.textContent = `Última revisión: ${dt.toLocaleString("es-ES")}${
          daysLabel ? ` (${daysLabel})` : ""
        } · ${formatNumber(data.total)} entradas`;
      } else {
        elTlLastSync.textContent = "Sin descargar aún";
      }
      elBtnTlCheckUpdates.disabled = (data.total || 0) === 0;

      // Rebuild Wookieepedia code dropdown preserving selection
      const curCode = state.timeline.code;
      elTlFilterCode.innerHTML = `<option value="all">Todas las insignias (${formatNumber(data.total)})</option>`;
      for (const item of data.codes || []) {
        const opt = document.createElement("option");
        opt.value = item.code;
        opt.textContent = `${item.code} — ${item.mapped_type} (${formatNumber(item.count)})`;
        elTlFilterCode.appendChild(opt);
      }
      elTlFilterCode.value = curCode;
      if (elTlFilterCode.value !== curCode) {
        state.timeline.code = "all";
        elTlFilterCode.value = "all";
      }
      syncTimelineStatCardActive();
    } catch {
      // Non-fatal on initial load
    }
  }

  async function loadTimelineEntries() {
    if (tlController) tlController.abort();
    tlController = new AbortController();
    updateTimelineResetVisibility();
    syncTimelineStatCardActive();

    const tl = state.timeline;
    const params = new URLSearchParams();
    if (tl.q) params.set("q", tl.q);
    params.set("status", tl.status);
    if (tl.code && tl.code !== "all") params.set("code", tl.code);
    params.set("has_date", tl.has_date);
    params.set("uncertain_only", String(tl.uncertain_only));
    params.set("page", String(tl.page));
    params.set("page_size", String(tl.page_size));

    try {
      const res = await fetch(`/api/timeline/entries?${params.toString()}`, {
        signal: tlController.signal,
      });
      if (!res.ok) throw new Error("No se pudieron cargar las entradas del Timeline");
      const data = await res.json();

      tl.total = data.total;
      tl.page = data.page;
      tl.total_pages = data.total_pages;
      tl.items = data.items || [];

      renderTimelineTable(tl.items);
      renderTimelinePagination(data);
      updateTimelineSelectionBar();
    } catch (err) {
      if (err.name === "AbortError") return;
      elTlTbody.innerHTML = `<tr><td colspan="8" class="empty-cell">Error al consultar Timeline: ${escapeHtml(
        err.message
      )}</td></tr>`;
    }
  }

  function renderTimelineTable(items) {
    if (!items.length) {
      const emptyMsg =
        state.timeline.summary && state.timeline.summary.total === 0
          ? "Aún no se ha descargado el Timeline. Pulsa «Descargar y calibrar Timeline (EN)» para empezar."
          : "No hay entradas del Timeline que coincidan con los filtros actuales.";
      elTlTbody.innerHTML = `<tr><td colspan="8" class="empty-cell">${escapeHtml(emptyMsg)}</td></tr>`;
      return;
    }

    const tl = state.timeline;
    const frag = document.createDocumentFragment();

    for (const entry of items) {
      const tr = document.createElement("tr");
      if (entry.status === "ignored") tr.className = "tl-row-ignored";

      // 0. Checkbox
      const tdSel = document.createElement("td");
      tdSel.className = "col-select";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = tl.selectAllFiltered || tl.selectedIds.has(entry.id);
      cb.addEventListener("change", () => {
        if (tl.selectAllFiltered) {
          tl.selectAllFiltered = false;
          tl.selectedIds.clear();
          for (const it of tl.items) {
            if (it.id !== entry.id) tl.selectedIds.add(it.id);
          }
        } else if (cb.checked) {
          tl.selectedIds.add(entry.id);
        } else {
          tl.selectedIds.delete(entry.id);
        }
        updateTimelineSelectionBar();
      });
      tdSel.appendChild(cb);
      tr.appendChild(tdSel);

      // 1. Index
      const tdIdx = document.createElement("td");
      tdIdx.className = "col-tl-idx";
      tdIdx.textContent = String(entry.timeline_index);
      tr.appendChild(tdIdx);

      // 2. Year + dagger
      const tdYear = document.createElement("td");
      tdYear.className = "col-tl-year";
      tdYear.textContent = entry.year_display || "-";
      if (entry.uncertain_placement) {
        const dag = document.createElement("span");
        dag.className = "tl-dagger-badge";
        dag.textContent = "†";
        dag.title = "Ubicación cronológica exacta provisional en Wookieepedia";
        tdYear.appendChild(dag);
      }
      tr.appendChild(tdYear);

      // 3. Wookieepedia Code badge
      const tdCode = document.createElement("td");
      tdCode.className = "col-tl-code";
      const codeBadge = document.createElement("span");
      const isExcluded = TL_EXCLUDED_CODES.has(entry.wookieepedia_code);
      codeBadge.className = `tl-code-badge code-${entry.wookieepedia_code}${
        isExcluded ? " code-excluded" : ""
      }`;
      codeBadge.textContent = entry.wookieepedia_code;
      codeBadge.title = entry.mapped_type;
      tdCode.appendChild(codeBadge);
      tr.appendChild(tdCode);

      // 4. Title + raw subtitle + inline split-screen meta + matched/probable catalog chips
      const tdTitle = document.createElement("td");
      tdTitle.className = "col-tl-title";

      const titleLine = document.createElement("div");
      if (entry.wookieepedia_url) {
        const a = document.createElement("a");
        a.className = "tl-title-link";
        a.href = entry.wookieepedia_url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = entry.clean_title;
        a.title = "Abrir artículo en Wookieepedia (EN)";
        titleLine.appendChild(a);
      } else {
        const span = document.createElement("span");
        span.className = "tl-title-link";
        span.textContent = entry.clean_title;
        titleLine.appendChild(span);
      }
      tdTitle.appendChild(titleLine);

      if (entry.raw_title && entry.raw_title !== entry.clean_title) {
        const rawSub = document.createElement("div");
        rawSub.className = "tl-raw-sub";
        rawSub.textContent = entry.raw_title;
        tdTitle.appendChild(rawSub);
      }

      // Responsive inline badges shown under <= 1100px
      const inlineMeta = document.createElement("div");
      inlineMeta.className = "tl-inline-meta";
      const inlineCode = codeBadge.cloneNode(true);
      inlineMeta.appendChild(inlineCode);
      if (entry.release_date) {
        const dChip = document.createElement("span");
        dChip.className = "era-pill-sm";
        dChip.textContent = entry.release_date;
        inlineMeta.appendChild(dChip);
      }
      const inlineSt = document.createElement("span");
      inlineSt.className = `tl-status-pill st-${entry.status}`;
      inlineSt.textContent = TL_STATUS_LABELS[entry.status] || entry.status;
      inlineMeta.appendChild(inlineSt);
      tdTitle.appendChild(inlineMeta);

      // Matched or Probable Catalog items box
      if (entry.status === "matched" && entry.matched_items && entry.matched_items.length) {
        const box = document.createElement("div");
        box.className = "tl-match-box is-matched";
        if (entry.match_reason) {
          const rEl = document.createElement("div");
          rEl.className = "tl-match-reason";
          rEl.textContent = `Vínculo: ${entry.match_reason}`;
          box.appendChild(rEl);
        }
        const chips = document.createElement("div");
        chips.className = "tl-match-chips";
        for (const ci of entry.matched_items) {
          const chip = document.createElement("span");
          chip.className = "tl-catalog-chip";
          chip.textContent = `[${ci.order_code}] ${ci.title} (${ci.item_type}${
            ci.publication_date ? ` · ${ci.publication_date}` : ""
          })`;
          chips.appendChild(chip);
        }
        box.appendChild(chips);
        tdTitle.appendChild(box);
      } else if (
        entry.status === "probable" &&
        entry.candidate_items &&
        entry.candidate_items.length
      ) {
        const box = document.createElement("div");
        box.className = "tl-match-box is-probable";
        const rEl = document.createElement("div");
        rEl.className = "tl-match-reason";
        rEl.textContent = `Candidato probable: ${entry.match_reason || "Coincidencia por fecha"}`;
        box.appendChild(rEl);
        const chips = document.createElement("div");
        chips.className = "tl-match-chips";
        for (const ci of entry.candidate_items) {
          const chip = document.createElement("span");
          chip.className = "tl-catalog-chip";
          chip.textContent = `[${ci.order_code}] ${ci.title} (${ci.item_type}${
            ci.publication_date ? ` · ${ci.publication_date}` : ""
          })`;
          chips.appendChild(chip);
        }
        box.appendChild(chips);
        tdTitle.appendChild(box);
      }

      tr.appendChild(tdTitle);

      // 5. Release Date
      const tdDate = document.createElement("td");
      tdDate.className = "col-tl-date";
      tdDate.textContent = entry.release_date || "-";
      tr.appendChild(tdDate);

      // 6. Status pill
      const tdStatus = document.createElement("td");
      tdStatus.className = "col-tl-status";
      const stPill = document.createElement("span");
      stPill.className = `tl-status-pill st-${entry.status}`;
      stPill.textContent = TL_STATUS_LABELS[entry.status] || entry.status;
      tdStatus.appendChild(stPill);
      tr.appendChild(tdStatus);

      // 7. Row Actions
      const tdAct = document.createElement("td");
      tdAct.className = "col-tl-actions";
      const actWrap = document.createElement("div");
      actWrap.className = "tl-row-actions";

      if (entry.status === "probable" && entry.candidate_items && entry.candidate_items.length) {
        const btnConf = document.createElement("button");
        btnConf.type = "button";
        btnConf.className = "btn-tl-mini confirm";
        btnConf.textContent = "✓ Confirmar";
        btnConf.title = "Confirmar vínculo con los candidatos propuestos";
        btnConf.addEventListener("click", () =>
          handleTimelineSingleUpdate(entry.id, { confirm_probable: true }, "Vínculo confirmado (matched).")
        );
        actWrap.appendChild(btnConf);
      }

      const btnLink = document.createElement("button");
      btnLink.type = "button";
      btnLink.className = "btn-tl-mini";
      btnLink.textContent = entry.status === "matched" ? "Editar vínculo" : "Vincular";
      btnLink.title = "Buscar y vincular manualmente con uno o varios registros de tu catálogo";
      btnLink.addEventListener("click", () => openTimelineLinkModal(entry));
      actWrap.appendChild(btnLink);

      if (entry.status !== "missing") {
        const btnMiss = document.createElement("button");
        btnMiss.type = "button";
        btnMiss.className = "btn-tl-mini missing";
        btnMiss.textContent = "Me falta";
        btnMiss.addEventListener("click", () =>
          handleTimelineSingleUpdate(entry.id, { status: "missing" }, "Marcado como Me falta / Conseguir.")
        );
        actWrap.appendChild(btnMiss);
      }

      if (entry.status !== "ignored") {
        const btnIgn = document.createElement("button");
        btnIgn.type = "button";
        btnIgn.className = "btn-tl-mini";
        btnIgn.textContent = "Ignorar";
        btnIgn.addEventListener("click", () =>
          handleTimelineSingleUpdate(entry.id, { status: "ignored" }, "Entrada ignorada.")
        );
        actWrap.appendChild(btnIgn);
      }

      tdAct.appendChild(actWrap);
      tr.appendChild(tdAct);
      frag.appendChild(tr);
    }

    elTlTbody.innerHTML = "";
    elTlTbody.appendChild(frag);
  }

  function renderTimelinePagination(data) {
    const start = data.total === 0 ? 0 : (data.page - 1) * data.page_size + 1;
    const end = Math.min(data.page * data.page_size, data.total);
    elTlResultsCounter.textContent = `${formatNumber(data.total)} ${
      data.total === 1 ? "entrada" : "entradas"
    }`;
    elTlPaginationInfo.textContent =
      data.total === 0
        ? "Sin resultados"
        : `Mostrando ${formatNumber(start)}–${formatNumber(end)} de ${formatNumber(data.total)}`;
    elTlPageIndicator.textContent = `Página ${data.page} de ${data.total_pages}`;
    elBtnTlFirst.disabled = data.page <= 1;
    elBtnTlPrev.disabled = data.page <= 1;
    elBtnTlNext.disabled = data.page >= data.total_pages;
    elBtnTlLast.disabled = data.page >= data.total_pages;
  }

  async function handleTimelineSingleUpdate(entryId, payload, okMessage) {
    try {
      const res = await fetch(`/api/timeline/entries/${entryId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo actualizar la entrada");
      showToast(okMessage, "success");
      await Promise.all([loadTimelineSummary(), loadTimelineEntries(), loadConfig()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function handleTimelineBulkAction(action) {
    const tl = state.timeline;
    if (!tl.selectAllFiltered && tl.selectedIds.size === 0) return;

    const payload = {
      action,
      apply_to_filter: tl.selectAllFiltered,
      entry_ids: tl.selectAllFiltered ? null : Array.from(tl.selectedIds),
      q: tl.q || null,
      status: tl.status,
      code: tl.code,
      has_date: tl.has_date,
      uncertain_only: tl.uncertain_only,
    };

    try {
      const res = await fetch("/api/timeline/entries/bulk-action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Error ejecutando acción en bloque");

      clearTimelineSelection();
      showToast(
        `Acción aplicada a ${formatNumber(data.updated_count)} entrada(s)${
          data.skipped_count ? ` (${formatNumber(data.skipped_count)} omitidas)` : ""
        }.`,
        "success"
      );
      await Promise.all([loadTimelineSummary(), loadTimelineEntries(), loadConfig()]);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // Sync button
  elBtnTlSync.addEventListener("click", async () => {
    elBtnTlSync.disabled = true;
    try {
      const res = await fetch("/api/timeline/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preserve_reviewed: elTlPreserveReviewed.checked }),
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar la descarga del Timeline");
      openJobProgressModal("Descargando y calibrando Timeline (EN)", job);
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      elBtnTlSync.disabled = false;
    }
  });

  // Clickable summary cards
  elTlSummaryGrid.addEventListener("click", (e) => {
    const card = e.target.closest(".tl-stat-card");
    if (!card) return;
    const st = card.dataset.tlStatus;
    state.timeline.status = state.timeline.status === st ? "all" : st;
    elTlFilterStatus.value = state.timeline.status;
    state.timeline.page = 1;
    clearTimelineSelection();
    loadTimelineEntries();
  });

  // Timeline filters
  elTlFilterSearch.addEventListener("input", () => {
    window.clearTimeout(tlSearchTimer);
    tlSearchTimer = window.setTimeout(() => {
      state.timeline.q = elTlFilterSearch.value.trim();
      state.timeline.page = 1;
      clearTimelineSelection();
      loadTimelineEntries();
    }, 150);
  });

  elBtnTlClearSearch.addEventListener("click", () => {
    elTlFilterSearch.value = "";
    state.timeline.q = "";
    state.timeline.page = 1;
    clearTimelineSelection();
    loadTimelineEntries();
  });

  elTlFilterStatus.addEventListener("change", () => {
    state.timeline.status = elTlFilterStatus.value;
    state.timeline.page = 1;
    clearTimelineSelection();
    loadTimelineEntries();
  });

  elTlFilterCode.addEventListener("change", () => {
    state.timeline.code = elTlFilterCode.value;
    state.timeline.page = 1;
    clearTimelineSelection();
    loadTimelineEntries();
  });

  elTlFilterDate.addEventListener("change", () => {
    state.timeline.has_date = elTlFilterDate.value;
    state.timeline.page = 1;
    clearTimelineSelection();
    loadTimelineEntries();
  });

  elTlToggleUncertain.addEventListener("change", () => {
    state.timeline.uncertain_only = elTlToggleUncertain.checked;
    state.timeline.page = 1;
    clearTimelineSelection();
    loadTimelineEntries();
  });

  elTlPageSize.addEventListener("change", () => {
    state.timeline.page_size = Number(elTlPageSize.value) || 100;
    state.timeline.page = 1;
    loadTimelineEntries();
  });

  elBtnTlResetFilters.addEventListener("click", () => {
    const tl = state.timeline;
    tl.q = "";
    tl.status = "all";
    tl.code = "all";
    tl.has_date = "all";
    tl.uncertain_only = false;
    tl.page = 1;
    elTlFilterSearch.value = "";
    elTlFilterStatus.value = "all";
    elTlFilterCode.value = "all";
    elTlFilterDate.value = "all";
    elTlToggleUncertain.checked = false;
    clearTimelineSelection();
    loadTimelineEntries();
  });

  elTlSelectPage.addEventListener("change", () => {
    const tl = state.timeline;
    tl.selectAllFiltered = false;
    if (elTlSelectPage.checked) {
      for (const it of tl.items) tl.selectedIds.add(it.id);
    } else {
      for (const it of tl.items) tl.selectedIds.delete(it.id);
    }
    renderTimelineTable(tl.items);
    updateTimelineSelectionBar();
  });

  elBtnTlSelectAllFiltered.addEventListener("click", () => {
    const tl = state.timeline;
    if (tl.total === 0) return;
    tl.selectAllFiltered = !tl.selectAllFiltered;
    if (!tl.selectAllFiltered) tl.selectedIds.clear();
    renderTimelineTable(tl.items);
    updateTimelineSelectionBar();
  });

  elBtnTlClearSelection.addEventListener("click", () => {
    clearTimelineSelection();
    renderTimelineTable(state.timeline.items);
  });

  elBtnTlBulkConfirm.addEventListener("click", () => handleTimelineBulkAction("confirm_probable"));
  elBtnTlBulkIgnore.addEventListener("click", () => handleTimelineBulkAction("ignore"));
  elBtnTlBulkMissing.addEventListener("click", () => handleTimelineBulkAction("missing"));
  elBtnTlBulkUnreviewed.addEventListener("click", () => handleTimelineBulkAction("unreviewed"));

  function goToTimelinePage(p) {
    const tl = state.timeline;
    tl.page = Math.max(1, Math.min(p, tl.total_pages));
    loadTimelineEntries();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  elBtnTlFirst.addEventListener("click", () => goToTimelinePage(1));
  elBtnTlPrev.addEventListener("click", () => goToTimelinePage(state.timeline.page - 1));
  elBtnTlNext.addEventListener("click", () => goToTimelinePage(state.timeline.page + 1));
  elBtnTlLast.addEventListener("click", () => goToTimelinePage(state.timeline.total_pages));

  // --- Modal 9: Manual Link Timeline Entry -> Catalog Items ---

  function renderTimelineLinkSelectedChips() {
    const map = state.timeline.linkSelectedMap;
    elTlLinkSelectedChips.innerHTML = "";
    if (map.size === 0) {
      elTlLinkSelectedChips.classList.add("hidden");
      elBtnTlSaveLink.disabled = true;
      return;
    }
    elTlLinkSelectedChips.classList.remove("hidden");
    elBtnTlSaveLink.disabled = false;

    const wrap = document.createElement("div");
    wrap.className = "tl-match-chips";
    for (const [id, ci] of map.entries()) {
      const chip = document.createElement("span");
      chip.className = "tl-catalog-chip";
      chip.textContent = `[${ci.order_code}] ${ci.title} (${ci.item_type})`;
      const x = document.createElement("button");
      x.type = "button";
      x.className = "btn-tl-mini";
      x.style.padding = "0 5px";
      x.textContent = "×";
      x.addEventListener("click", () => {
        map.delete(id);
        renderTimelineLinkSelectedChips();
        const cb = elTlLinkResults.querySelector(`input[data-catalog-id="${id}"]`);
        if (cb) {
          cb.checked = false;
          cb.closest(".tl-link-row")?.classList.remove("selected");
        }
      });
      chip.appendChild(x);
      wrap.appendChild(chip);
    }
    elTlLinkSelectedChips.appendChild(wrap);
  }

  async function searchCatalogForTimelineLink(query) {
    const entry = state.timeline.linkingEntry;
    if (!entry) return;
    const params = new URLSearchParams({ q: query || "", limit: "40" });
    if (entry.release_date) params.set("release_date", entry.release_date);
    if (entry.mapped_type) params.set("mapped_type", entry.mapped_type);

    elTlLinkResults.innerHTML = `<div class="inbox-empty">Buscando en catalog.db…</div>`;
    try {
      const res = await fetch(`/api/timeline/search-catalog?${params.toString()}`);
      const data = await res.json();
      if (!res.ok) throw new Error("Error buscando en el catálogo");
      const items = data.items || [];
      elTlLinkResults.innerHTML = "";

      if (!items.length) {
        elTlLinkResults.innerHTML = `<div class="inbox-empty">Sin coincidencias. Prueba a escribir parte del título, año o serie.</div>`;
        return;
      }

      const map = state.timeline.linkSelectedMap;
      for (const ci of items) {
        const row = document.createElement("label");
        row.className = `tl-link-row${map.has(ci.id) ? " selected" : ""}`;

        const left = document.createElement("div");
        left.className = "tl-link-left";
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.dataset.catalogId = String(ci.id);
        cb.checked = map.has(ci.id);
        cb.addEventListener("change", () => {
          if (cb.checked) map.set(ci.id, ci);
          else map.delete(ci.id);
          row.classList.toggle("selected", cb.checked);
          renderTimelineLinkSelectedChips();
        });
        left.appendChild(cb);

        const ord = document.createElement("span");
        ord.className = `order-badge${ci.is_accessible ? "" : " inaccessible"}`;
        ord.textContent = ci.order_code;
        left.appendChild(ord);

        const tSpan = document.createElement("span");
        tSpan.textContent = ci.title;
        left.appendChild(tSpan);
        row.appendChild(left);

        const meta = document.createElement("span");
        meta.className = "tl-link-meta";
        meta.textContent = `${ci.item_type || "-"} · ${ci.publication_date || "sin fecha"} · ${
          ci.year_display || "-"
        }`;
        row.appendChild(meta);

        elTlLinkResults.appendChild(row);
      }
    } catch (err) {
      elTlLinkResults.innerHTML = `<div class="inbox-empty">${escapeHtml(err.message)}</div>`;
    }
  }

  function openTimelineLinkModal(entry) {
    state.timeline.linkingEntry = entry;
    state.timeline.linkSelectedMap = new Map();

    // Pre-populate already matched items (or probable candidates)
    const initialList =
      entry.matched_items && entry.matched_items.length
        ? entry.matched_items
        : entry.candidate_items || [];
    for (const ci of initialList) {
      state.timeline.linkSelectedMap.set(ci.id, ci);
    }

    elTlLinkEntryMeta.innerHTML = "";
    const codeB = document.createElement("span");
    codeB.className = `tl-code-badge code-${entry.wookieepedia_code}`;
    codeB.textContent = entry.wookieepedia_code;
    elTlLinkEntryMeta.appendChild(codeB);

    const txt = document.createElement("span");
    txt.textContent = `${entry.clean_title} · ${entry.mapped_type} · Año: ${
      entry.year_display || "-"
    } · Lanzamiento: ${entry.release_date || "sin fecha"}`;
    elTlLinkEntryMeta.appendChild(txt);

    renderTimelineLinkSelectedChips();
    elTlLinkSearchInput.value = entry.clean_title || "";
    elTlLinkModal.classList.remove("hidden");
    searchCatalogForTimelineLink(elTlLinkSearchInput.value);
    elTlLinkSearchInput.focus();
  }

  elTlLinkSearchInput.addEventListener("input", () => {
    window.clearTimeout(tlLinkSearchTimer);
    tlLinkSearchTimer = window.setTimeout(() => {
      searchCatalogForTimelineLink(elTlLinkSearchInput.value.trim());
    }, 160);
  });

  elBtnTlSaveLink.addEventListener("click", async () => {
    const entry = state.timeline.linkingEntry;
    const ids = Array.from(state.timeline.linkSelectedMap.keys());
    if (!entry || !ids.length) return;

    elBtnTlSaveLink.disabled = true;
    try {
      const res = await fetch(`/api/timeline/entries/${entry.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: "matched", matched_item_ids: ids }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "No se pudo guardar el vínculo");
      closeModalById("tl-link-modal");
      showToast(`Vinculado con ${ids.length} registro(s) del catálogo.`, "success");
      await Promise.all([
        loadTimelineSummary(),
        loadTimelineUpdates(false),
        loadTimelineEntries(),
        loadConfig(),
      ]);
    } catch (err) {
      showToast(err.message, "error");
      elBtnTlSaveLink.disabled = false;
    }
  });

  // --- Paso 2: On-Demand Updates Panel (Bloques A, B, C) & Assisted Block Reorder ---

  function switchTimelineUpdatesTab(tabKey) {
    state.timeline.activeUpdTab = tabKey;
    elTlUpdTabA.classList.toggle("active", tabKey === "a");
    elTlUpdTabB.classList.toggle("active", tabKey === "b");
    elTlUpdTabC.classList.toggle("active", tabKey === "c");
    elTlUpdPaneA.classList.toggle("hidden", tabKey !== "a");
    elTlUpdPaneB.classList.toggle("hidden", tabKey !== "b");
    elTlUpdPaneC.classList.toggle("hidden", tabKey !== "c");
  }

  for (const btn of [elTlUpdTabA, elTlUpdTabB, elTlUpdTabC]) {
    btn.addEventListener("click", () => {
      if (state.timeline.updatesCollapsed) {
        state.timeline.updatesCollapsed = false;
        elTlUpdatesBody.classList.remove("hidden");
        elBtnTlToggleUpdates.textContent = "Ocultar";
      }
      switchTimelineUpdatesTab(btn.dataset.updTab);
    });
  }

  elBtnTlToggleUpdates.addEventListener("click", () => {
    state.timeline.updatesCollapsed = !state.timeline.updatesCollapsed;
    elTlUpdatesBody.classList.toggle("hidden", state.timeline.updatesCollapsed);
    elBtnTlToggleUpdates.textContent = state.timeline.updatesCollapsed ? "Mostrar" : "Ocultar";
  });

  elBtnTlCheckUpdates.addEventListener("click", async () => {
    elBtnTlCheckUpdates.disabled = true;
    try {
      const res = await fetch("/api/timeline/check-updates", { method: "POST" });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar la comprobación");
      openJobProgressModal("Comprobando actualizaciones en Wookieepedia (EN)", job);
    } catch (err) {
      showToast(err.message, "error");
      elBtnTlCheckUpdates.disabled = false;
    }
  });

  async function loadTimelineUpdates(autoSelectTab = false) {
    try {
      const res = await fetch("/api/timeline/updates");
      if (!res.ok) return;
      const data = await res.json();
      state.timeline.updates = data;

      const listA = data.block_a_new_materials || [];
      const listB = data.block_b_order_changes || [];
      const listC = data.block_c_confirmed_dates || [];

      elTlUpdBadgeA.textContent = formatNumber(listA.length);
      elTlUpdBadgeA.classList.toggle("has-items", listA.length > 0);
      elTlUpdBadgeB.textContent = formatNumber(listB.length);
      elTlUpdBadgeB.classList.toggle("has-items", listB.length > 0);
      elTlUpdBadgeC.textContent = formatNumber(listC.length);
      elTlUpdBadgeC.classList.toggle("has-items", listC.length > 0);

      if (data.last_check_at) {
        const dt = new Date(data.last_check_at);
        elTlUpdatesMetaNote.textContent = `Última comprobación: ${dt.toLocaleString("es-ES")} · Ignoradas omitidas: ${formatNumber(
          data.ignored_count || 0
        )}`;
      } else if (data.has_baseline) {
        elTlUpdatesMetaNote.textContent =
          "Calibración inicial lista. Pulsa «Comprobar actualizaciones en Wookieepedia» cuando quieras buscar novedades.";
      } else {
        elTlUpdatesMetaNote.textContent = "Descarga primero el Timeline inicial para activar el detector incremental.";
      }

      renderTimelineBlockA(listA);
      renderTimelineBlockB(listB);
      renderTimelineBlockC(listC);

      if (autoSelectTab) {
        state.timeline.updatesCollapsed = false;
        elTlUpdatesBody.classList.remove("hidden");
        elBtnTlToggleUpdates.textContent = "Ocultar";
        if (listA.length > 0) switchTimelineUpdatesTab("a");
        else if (listB.length > 0) switchTimelineUpdatesTab("b");
        else if (listC.length > 0) switchTimelineUpdatesTab("c");
        else switchTimelineUpdatesTab("a");
      }
    } catch {
      // Non-fatal
    }
  }

  function renderTimelineBlockA(items) {
    elTlUpdListA.innerHTML = "";
    if (!items.length) {
      elTlUpdListA.innerHTML = `<div class="inbox-empty">Sin nuevos materiales detectados desde la última revisión.</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    for (const item of items) {
      const row = document.createElement("div");
      row.className = `tl-upd-row${item.uncertain_placement ? " is-provisional" : ""}`;

      const info = document.createElement("div");
      info.className = "tl-upd-info";

      const titleLine = document.createElement("div");
      titleLine.className = "tl-upd-title-line";
      const codeB = document.createElement("span");
      codeB.className = `tl-code-badge code-${item.wookieepedia_code}${
        TL_EXCLUDED_CODES.has(item.wookieepedia_code) ? " code-excluded" : ""
      }`;
      codeB.textContent = item.wookieepedia_code;
      codeB.title = item.mapped_type;
      titleLine.appendChild(codeB);

      if (item.wookieepedia_url) {
        const a = document.createElement("a");
        a.className = "tl-title-link";
        a.href = item.wookieepedia_url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = item.clean_title;
        titleLine.appendChild(a);
      } else {
        const sp = document.createElement("span");
        sp.className = "tl-title-link";
        sp.textContent = item.clean_title;
        titleLine.appendChild(sp);
      }

      if (item.uncertain_placement) {
        const p = document.createElement("span");
        p.className = "tl-provisional-pill";
        p.textContent = "† Ubicación provisional";
        titleLine.appendChild(p);
      }
      info.appendChild(titleLine);

      const sub = document.createElement("div");
      sub.className = "tl-upd-sub";
      sub.textContent = `${item.mapped_type} · Año: ${item.year_display || "-"} · Publicación: ${
        item.release_date || "Sin fecha exacta"
      }`;
      info.appendChild(sub);

      const neigh = document.createElement("div");
      neigh.className = "tl-upd-neighbors";
      const beforeTxt = item.before_catalog
        ? `[${item.before_catalog.order_code}] ${item.before_catalog.title}`
        : "Inicio del catálogo";
      const afterTxt = item.after_catalog
        ? `[${item.after_catalog.order_code}] ${item.after_catalog.title}`
        : "Final del catálogo";
      neigh.innerHTML = `<span>Entre:</span> <strong>${escapeHtml(
        beforeTxt
      )}</strong> <span>→</span> <strong>${escapeHtml(afterTxt)}</strong>`;
      info.appendChild(neigh);
      row.appendChild(info);

      const acts = document.createElement("div");
      acts.className = "tl-upd-actions";

      const btnMiss = document.createElement("button");
      btnMiss.type = "button";
      btnMiss.className = "btn-danger btn-sm";
      btnMiss.textContent = "Me falta";
      btnMiss.addEventListener("click", async () => {
        await handleTimelineSingleUpdate(item.id, { status: "missing" }, "Añadido a Me faltan / Conseguir.");
        await loadTimelineUpdates(false);
      });
      acts.appendChild(btnMiss);

      const btnIgn = document.createElement("button");
      btnIgn.type = "button";
      btnIgn.className = "btn-secondary btn-sm";
      btnIgn.textContent = "Descartar";
      btnIgn.addEventListener("click", async () => {
        await handleTimelineSingleUpdate(item.id, { status: "ignored" }, "Novedad descartada (ignored).");
        await loadTimelineUpdates(false);
      });
      acts.appendChild(btnIgn);

      const btnLink = document.createElement("button");
      btnLink.type = "button";
      btnLink.className = "btn-ghost";
      btnLink.textContent = "Vincular…";
      btnLink.addEventListener("click", () => openTimelineLinkModal(item));
      acts.appendChild(btnLink);

      row.appendChild(acts);
      frag.appendChild(row);
    }
    elTlUpdListA.appendChild(frag);
  }

  function renderTimelineBlockB(items) {
    elTlUpdListB.innerHTML = "";
    if (!items.length) {
      elTlUpdListB.innerHTML = `<div class="inbox-empty">Sin cambios de orden respecto a la última revisión.</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    for (const ch of items) {
      const row = document.createElement("div");
      row.className = `tl-upd-row${ch.provisional_relocated || ch.uncertain_placement ? " is-provisional" : ""}`;

      const info = document.createElement("div");
      info.className = "tl-upd-info";

      const titleLine = document.createElement("div");
      titleLine.className = "tl-upd-title-line";

      const ordBadge = document.createElement("span");
      ordBadge.className = `order-badge${ch.has_accessible ? "" : " inaccessible"}`;
      ordBadge.textContent = (ch.order_codes || []).join(", ");
      titleLine.appendChild(ordBadge);

      if (ch.wookieepedia_url) {
        const a = document.createElement("a");
        a.className = "tl-title-link";
        a.href = ch.wookieepedia_url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = ch.clean_title;
        titleLine.appendChild(a);
      } else {
        const sp = document.createElement("span");
        sp.className = "tl-title-link";
        sp.textContent = ch.clean_title;
        titleLine.appendChild(sp);
      }

      if (ch.was_dagger_removed) {
        const p = document.createElement("span");
        p.className = "tl-provisional-pill";
        p.textContent = "† Ubicación provisional confirmada y recolocada";
        titleLine.appendChild(p);
      } else if (ch.provisional_relocated) {
        const p = document.createElement("span");
        p.className = "tl-provisional-pill";
        p.textContent = "† Material provisional recolocado";
        titleLine.appendChild(p);
      } else if (ch.uncertain_placement) {
        const p = document.createElement("span");
        p.className = "tl-provisional-pill";
        p.textContent = "† Posición provisional";
        titleLine.appendChild(p);
      }
      info.appendChild(titleLine);

      const sub = document.createElement("div");
      sub.className = "tl-upd-sub";
      const blockLabel =
        ch.item_ids.length > 1 ? `Bloque consolidado (${ch.item_ids.length} registros)` : ch.mapped_type;
      sub.textContent = `${blockLabel} · Era actual: ${ch.era || "Sin era"}`;
      info.appendChild(sub);

      const neigh = document.createElement("div");
      neigh.className = "tl-upd-neighbors";
      const beforeTxt = ch.target_before
        ? `[${ch.target_before.order_code}] ${ch.target_before.title}`
        : "Inicio del catálogo";
      const afterTxt = ch.target_after
        ? `[${ch.target_after.order_code}] ${ch.target_after.title}`
        : "Final del catálogo";
      neigh.innerHTML = `<span>Mover detrás de:</span> <strong>${escapeHtml(
        beforeTxt
      )}</strong> <span>(antes de</span> <strong>${escapeHtml(afterTxt)}</strong><span>)</span>`;
      info.appendChild(neigh);
      row.appendChild(info);

      const acts = document.createElement("div");
      acts.className = "tl-upd-actions";
      const btnPrev = document.createElement("button");
      btnPrev.type = "button";
      btnPrev.className = "btn-primary btn-sm";
      btnPrev.textContent = "Previsualizar y aplicar nueva posición";
      btnPrev.addEventListener("click", () => openTimelineBlockReorderModal(ch));
      acts.appendChild(btnPrev);
      row.appendChild(acts);

      frag.appendChild(row);
    }
    elTlUpdListB.appendChild(frag);
  }

  function renderTimelineBlockC(items) {
    elTlUpdListC.innerHTML = "";
    if (!items.length) {
      elTlUpdListC.innerHTML = `<div class="inbox-empty">Sin fechas oficiales pendientes de confirmar respecto a la última revisión.</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    for (const item of items) {
      const row = document.createElement("div");
      row.className = "tl-upd-row";

      const info = document.createElement("div");
      info.className = "tl-upd-info";

      const titleLine = document.createElement("div");
      titleLine.className = "tl-upd-title-line";
      const ordBadge = document.createElement("span");
      ordBadge.className = `order-badge${item.is_accessible ? "" : " inaccessible"}`;
      ordBadge.textContent = item.order_code;
      titleLine.appendChild(ordBadge);

      const sp = document.createElement("span");
      sp.className = "tl-title-link";
      sp.textContent = item.title;
      titleLine.appendChild(sp);

      const diff = document.createElement("span");
      diff.className = "tl-date-diff";
      diff.innerHTML = `<span class="tl-date-old">${escapeHtml(
        item.current_publication_date || "Sin fecha"
      )}</span><span>→</span><span class="tl-date-new">${escapeHtml(
        item.wookieepedia_release_date
      )}</span>`;
      titleLine.appendChild(diff);
      info.appendChild(titleLine);

      const sub = document.createElement("div");
      sub.className = "tl-upd-sub";
      sub.textContent = `${item.item_type || "Sin tipo"} · ${item.era || "Sin era"}${
        item.is_accessible ? " · Fijará CreationTime 00:00:00 (Zero-Download)" : " · Solo SQLite (XXXX)"
      }`;
      info.appendChild(sub);
      row.appendChild(info);

      const acts = document.createElement("div");
      acts.className = "tl-upd-actions";
      const btnApply = document.createElement("button");
      btnApply.type = "button";
      btnApply.className = "btn-primary btn-sm";
      btnApply.textContent = "Aplicar fecha y CreationTime";
      btnApply.addEventListener("click", async () => {
        btnApply.disabled = true;
        try {
          const res = await fetch(`/api/items/${item.catalog_item_id}/publication-date`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ publication_date: item.wookieepedia_release_date }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "No se pudo aplicar la fecha");
          showToast(
            data.creation_time_applied
              ? `Fecha ${item.wookieepedia_release_date} guardada y CreationTime 00:00:00 aplicado.`
              : `Fecha ${item.wookieepedia_release_date} guardada en SQLite.`,
            "success"
          );
          await Promise.all([loadTimelineUpdates(false), loadMeta(), loadItems(), loadConfig()]);
        } catch (err) {
          showToast(err.message, "error");
          btnApply.disabled = false;
        }
      });
      acts.appendChild(btnApply);
      row.appendChild(acts);

      frag.appendChild(row);
    }
    elTlUpdListC.appendChild(frag);
  }

  // --- Modal 10: Assisted Block Reorder Dry-Run Preview & Apply ---

  async function openTimelineBlockReorderModal(change) {
    state.timeline.pendingReorder = {
      item_ids: change.item_ids,
      after_item_id: change.suggested_after_item_id,
      clean_title: change.clean_title,
    };

    elTlReorderSourceMeta.innerHTML = "";
    const ordB = document.createElement("span");
    ordB.className = `order-badge${change.has_accessible ? "" : " inaccessible"}`;
    ordB.textContent = (change.order_codes || []).join(", ");
    elTlReorderSourceMeta.appendChild(ordB);

    const mTxt = document.createElement("span");
    mTxt.textContent = `${change.clean_title} (${
      change.item_ids.length > 1
        ? `bloque consolidado de ${change.item_ids.length} registros`
        : change.mapped_type
    } · ${change.era || "Sin era"})`;
    elTlReorderSourceMeta.appendChild(mTxt);

    elTlReorderTargetBox.textContent = change.target_before
      ? `Nueva posición: detrás de [${change.target_before.order_code}] «${change.target_before.title}» (${change.target_before.era || "Sin era"})`
      : "Nueva posición: Al principio del catálogo (posición 1)";

    elTlReorderPreviewSummary.textContent = "Calculando previsualización en seco sobre Canon\\…";
    elTlReorderPreviewError.classList.add("hidden");
    elTlReorderPreviewEraWarn.classList.add("hidden");
    elTlReorderPreviewList.innerHTML = "";
    elBtnTlConfirmReorder.disabled = true;

    elTlReorderModal.classList.remove("hidden");

    try {
      const res = await fetch("/api/timeline/reorder/preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          item_ids: change.item_ids,
          after_item_id: change.suggested_after_item_id,
        }),
      });
      const plan = await res.json();
      if (!res.ok) throw new Error(plan.detail || "No se pudo calcular la previsualización");

      if (!plan.has_changes) {
        elTlReorderPreviewSummary.textContent = "Este bloque ya se encuentra en la posición destino.";
        return;
      }

      const movedDesc = (plan.moved_items || [])
        .map((m) => `${m.old_order_code} → ${m.new_order_code}`)
        .join(", ");
      elTlReorderPreviewSummary.innerHTML = `Nuevo orden del bloque: <strong>${escapeHtml(
        movedDesc
      )}</strong> · Se renombrarán <strong>${formatNumber(
        plan.disk_renames_count
      )}</strong> archivo(s) en orden inverso y se actualizarán <strong>${formatNumber(
        plan.db_updates_count
      )}</strong> registro(s) en SQLite.`;

      if (plan.era_changed && plan.moved_items && plan.moved_items.length) {
        const m0 = plan.moved_items[0];
        elTlReorderPreviewEraWarn.textContent = `Atención: este movimiento cambiará la carpeta de Era del bloque de «${m0.old_era}» a «${m0.new_era}».`;
        elTlReorderPreviewEraWarn.classList.remove("hidden");
      }

      if (!plan.can_execute) {
        const probs = [];
        if (plan.missing_sources && plan.missing_sources.length) {
          probs.push(
            `Faltan ${plan.missing_sources.length} archivo(s) en disco (ej. ${plan.missing_sources[0]}).`
          );
        }
        if (plan.orphan_collisions && plan.orphan_collisions.length) {
          probs.push(
            `Colisión con archivo no gestionado en disco (ej. ${plan.orphan_collisions[0]}).`
          );
        }
        elTlReorderPreviewError.textContent = probs.join(" ");
        elTlReorderPreviewError.classList.remove("hidden");
        return;
      }

      const addLine = (r) => {
        const div = document.createElement("div");
        div.className = "preview-rename-line";
        div.textContent = `${r.old_filename}  →  ${r.new_filename}`;
        elTlReorderPreviewList.appendChild(div);
      };
      for (const r of plan.preview_first || []) addLine(r);
      if (plan.disk_renames_count > 12) {
        const sep = document.createElement("div");
        sep.className = "preview-rename-sep";
        sep.textContent = `… (${formatNumber(
          plan.disk_renames_count - 12
        )} archivos intermedios en orden inverso) …`;
        elTlReorderPreviewList.appendChild(sep);
      }
      for (const r of plan.preview_last || []) addLine(r);

      elBtnTlConfirmReorder.disabled = false;
    } catch (err) {
      elTlReorderPreviewError.textContent = err.message;
      elTlReorderPreviewError.classList.remove("hidden");
    }
  }

  elBtnTlConfirmReorder.addEventListener("click", async () => {
    const req = state.timeline.pendingReorder;
    if (!req) return;
    elBtnTlConfirmReorder.disabled = true;
    try {
      const res = await fetch("/api/timeline/reorder/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          item_ids: req.item_ids,
          after_item_id: req.after_item_id,
        }),
      });
      const job = await res.json();
      if (!res.ok) throw new Error(job.detail || "No se pudo iniciar la reordenación");
      closeModalById("tl-reorder-modal");
      openJobProgressModal(`Aplicando nueva posición: ${req.clean_title}`, job);
    } catch (err) {
      showToast(err.message, "error");
      elBtnTlConfirmReorder.disabled = false;
    }
  });

  // Initial load
  applyViewModeUI();
  Promise.all([loadConfig(), loadMeta(), loadInbox(), loadTimelineSummary()]).finally(() => {
    loadItems();
  });
})();
