/* Citation-first clause RAG UI on chat-pdf dual-pane shell.
 * Product: ask → curated citations → left PDF + evidence strip.
 * P1: stream end-only PDF/citations; refuse card styles.
 * P2: PDF.js highlight, chip docs, chunk debug.
 * P3: multi-turn left-pane stickiness.
 * Untrusted answer/source text always goes through escapeHtml before innerHTML.
 */
(function () {
  const { initialize, bindText, setPlainText, text: interfaceText, keyFor } = window.interfaceLanguage;
  initialize();
  const pdfSelect = document.getElementById("pdfSelect");
  const pdfEmpty = document.getElementById("pdfEmpty");
  const pdfFrame = document.getElementById("pdfFrame");
  const pdfJsView = document.getElementById("pdfJsView");
  const pdfCanvas = document.getElementById("pdfCanvas");
  const pdfTextLayer = document.getElementById("pdfTextLayer");
  const pdfHighlightLayer = document.getElementById("pdfHighlightLayer");
  const pdfTitle = document.getElementById("pdfTitle");
  const pdfSubtitle = document.getElementById("pdfSubtitle");
  const pageBadge = document.getElementById("pageBadge");
  const evidenceStrip = document.getElementById("evidenceStrip");
  const evidenceCite = document.getElementById("evidenceCite");
  const evidenceExcerpt = document.getElementById("evidenceExcerpt");
  const corpusMeta = document.getElementById("corpusMeta");
  const embedMeta = document.getElementById("embedMeta");
  const messagesEl = document.getElementById("messages");
  const emptyChat = document.getElementById("emptyChat");
  const form = document.getElementById("askForm");
  const input = document.getElementById("messageInput");
  const sendBtn = document.getElementById("sendBtn");
  const resetBtn = document.getElementById("resetBtn");
  const stopBtn = document.getElementById("stopBtn");
  const debugToggle = document.getElementById("debugToggle");
  const streamToggle = document.getElementById("streamToggle");
  const genPill = document.getElementById("genPill");
  const errPill = document.getElementById("errPill");
  const healthText = document.getElementById("healthText");
  const panelGroup = document.getElementById("panelGroup");
  const pdfPanel = document.getElementById("pdfPanel");
  const aiPanel = document.getElementById("aiPanel");
  const resizeHandle = document.getElementById("resizeHandle");

  let pdfs = [];
  let documents = [];
  let selectedIds = [];
  let selectionLoaded = false;
  let scopeEpoch = 0;
  let scopeSync = Promise.resolve();
  let libraryRevision = 0;
  let libraryRenderSignature = null;
  let pdfOptionsSignature = null;
  let libraryPageLimit = 200;
  const pendingDeletes = new Set();
  let currentRequest = null;
  const deletedIds = new Set();
  const documentList = document.getElementById("documentList");
  const documentLibrary = documentList.closest(".document-library");
  const uploadButton = document.getElementById("uploadButton");
  const uploadFiles = document.getElementById("uploadFiles");
  const scopeStatus = document.getElementById("scopeStatus");
  const modeStatus = document.getElementById("modeStatus");

  let activeSources = [];
  let lastStickyView = null;
  let sessionId = (function () {
    try {
      const k = "insur_session_id";
      let v = localStorage.getItem(k);
      if (!v) {
        v = "s_" + Math.random().toString(36).slice(2) + Date.now().toString(36);
        localStorage.setItem(k, v);
      }
      return v;
    } catch (e) {
      return "s_" + String(Date.now());
    }
  })();
 // P3: keep last citation across follow-ups
  let currentView = { name: null, url: null, page: null, index: null, excerpt: "" };
  let isLoading = false;
  let abortController = null;
  let citeSeq = 0;
  let debugMode = false;
  let lastEmbeddingProvider = null;
  let pdfOpenSequence = 0;
  let pdfRenderTask = null;
  let pdfDocCache = { url: null, doc: null, renderToken: 0 };

  const DISPLAY_FALLBACK = {
    "sample_term_life.pdf": "示例终身寿险条款",
    "sample_critical_illness.pdf": "示例重大疾病保险条款",
  };

  // Configure PDF.js worker if available
  try {
    if (window.pdfjsLib) {
      window.pdfjsLib.GlobalWorkerOptions.workerSrc =
        "/static/vendor/pdfjs/pdf.worker.min.js";
    }
  } catch (_e) {}

  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function localizedAttributes(attribute, key, args) {
    const parameters = args.length ? ` data-ui-args="${escapeHtml(JSON.stringify(args))}"` : "";
    return `data-ui-${attribute}="${key}"${parameters}`;
  }

  function localizedMarkup(tag, className, key, ...args) {
    return `<${tag} class="${className}" ${localizedAttributes("text", key, args)}>${escapeHtml(interfaceText(key, ...args))}</${tag}>`;
  }

  function basename(name) {
    const s = String(name || "");
    const parts = s.replace(/\\/g, "/").split("/");
    return parts[parts.length - 1] || s;
  }

  function displayNameFor(docName, extra) {
    extra = extra || {};
    if (extra.display_name) return extra.display_name;
    if (extra.metadata && extra.metadata.display_name) {
      return extra.metadata.display_name;
    }
    const bare = basename(docName);
    if (DISPLAY_FALLBACK[bare]) return DISPLAY_FALLBACK[bare];
    const hit = resolvePdfByName(docName);
    if (hit && hit.display_name) return hit.display_name;
    return bare || "未知文档";
  }

  function cleanExcerpt(text) {
    let t = String(text || "")
      .replace(/\s+/g, " ")
      .trim();
    t = t
      .replace(
        /^(文档名称|产品名称|文档类型|生效日期|状态)[：:][^。；;\n]{0,40}[。；;\s]*/g,
        ""
      )
      .trim();
    if (t.length > 180) t = t.slice(0, 180) + "…";
    return t;
  }

  function resolvePdfByName(docName) {
    if (!docName) return null;
    const bare = basename(docName).toLowerCase();
    return (
      pdfs.find(function (p) {
        return basename(p.name).toLowerCase() === bare;
      }) ||
      pdfs.find(function (p) {
        return (
          basename(p.name).toLowerCase().includes(bare) ||
          bare.includes(basename(p.name).toLowerCase())
        );
      }) ||
      null
    );
  }

  function setEvidence(source, index) {
    if (!evidenceStrip) return;
    if (!source) {
      evidenceStrip.hidden = true;
      if (evidenceCite) setPlainText(evidenceCite, "");
      if (evidenceExcerpt) setPlainText(evidenceExcerpt, "");
      return;
    }
    const name = source.document_name || source.source || source.filename;
    const page = source.page_number ?? source.page;
    const excerpt = cleanExcerpt(
      source.content || source.excerpt || source.text || ""
    );
    evidenceStrip.hidden = false;
    bindText(evidenceCite, "evidenceReference", index || "?", name, source.document_id, page);
    if (excerpt) setPlainText(evidenceExcerpt, excerpt);
    else bindText(evidenceExcerpt, "excerptMissing");
  }

  function hidePdfViews() {
    if (pdfFrame) {
      pdfFrame.hidden = true;
      pdfFrame.removeAttribute("src");
    }
    if (pdfJsView) pdfJsView.hidden = true;
    if (pdfEmpty) pdfEmpty.hidden = false;
  }

  function pickHighlightNeedle(excerpt) {
    const t = String(excerpt || "")
      .replace(/\s+/g, " ")
      .trim();
    if (!t) return "";
    // Prefer a mid-length continuous clause fragment
    const parts = t.split(/[。；;！!？?\n]/).map(function (s) {
      return s.trim();
    });
    let best = "";
    parts.forEach(function (p) {
      if (p.length >= 8 && p.length <= 48 && p.length > best.length) best = p;
    });
    if (best) return best;
    return t.slice(0, Math.min(36, t.length));
  }

  async function renderPdfJs(url, pageNumber, excerpt) {
    if (!window.pdfjsLib || !pdfCanvas || !pdfJsView) {
      return false;
    }
    const page =
      pageNumber != null && pageNumber !== "" && !Number.isNaN(Number(pageNumber))
        ? Math.max(1, Number(pageNumber))
        : 1;
    const token = ++pdfDocCache.renderToken;
    try {
      if (pdfRenderTask) {
        pdfRenderTask.cancel();
        await pdfRenderTask.promise.catch(() => {});
      }
      if (pdfDocCache.url !== url || !pdfDocCache.doc) {
        const loadingTask = window.pdfjsLib.getDocument({ url: url });
        const doc = await loadingTask.promise;
        if (token !== pdfDocCache.renderToken) { await doc.destroy(); return false; }
        if (pdfDocCache.doc) await pdfDocCache.doc.destroy();
        if (token !== pdfDocCache.renderToken) { await doc.destroy(); return false; }
        pdfDocCache = { url: url, doc: doc, renderToken: token };
      }
      const doc = pdfDocCache.doc;
      const pdfPage = await doc.getPage(Math.min(page, doc.numPages || page));
      if (token !== pdfDocCache.renderToken) return false;

      const wrap = document.getElementById("pdfViewerWrap");
      const wrapW = (wrap && wrap.clientWidth) || 640;
      const unscaled = pdfPage.getViewport({ scale: 1 });
      const scale = Math.min(2.2, Math.max(1.0, (wrapW - 8) / unscaled.width));
      const viewport = pdfPage.getViewport({ scale: scale });

      const canvas = pdfCanvas;
      const ctx = canvas.getContext("2d");
      const outputScale = window.devicePixelRatio || 1;
      canvas.width = Math.floor(viewport.width * outputScale);
      canvas.height = Math.floor(viewport.height * outputScale);
      canvas.style.width = Math.floor(viewport.width) + "px";
      canvas.style.height = Math.floor(viewport.height) + "px";
      const transform =
        outputScale !== 1 ? [outputScale, 0, 0, outputScale, 0, 0] : null;

      if (pdfTextLayer) {
        pdfTextLayer.innerHTML = "";
        pdfTextLayer.style.width = canvas.style.width;
        pdfTextLayer.style.height = canvas.style.height;
      }
      if (pdfHighlightLayer) {
        pdfHighlightLayer.innerHTML = "";
        pdfHighlightLayer.style.width = canvas.style.width;
        pdfHighlightLayer.style.height = canvas.style.height;
      }

      const renderTask = pdfPage.render({canvasContext:ctx, viewport:viewport, transform:transform});
      pdfRenderTask = renderTask;
      await renderTask.promise;
      if (pdfRenderTask === renderTask) pdfRenderTask = null;
      if (token !== pdfDocCache.renderToken) return false;

      // Text layer for selection + highlight targeting
      const textContent = await pdfPage.getTextContent();
      if (token !== pdfDocCache.renderToken) return false;
      if (pdfTextLayer && window.pdfjsLib.TextLayer) {
        // Prefer modern TextLayer API if present
        try {
          const textLayer = new window.pdfjsLib.TextLayer({
            textContentSource: textContent,
            container: pdfTextLayer,
            viewport: viewport,
          });
          await textLayer.render();
        } catch (_tl) {
          // Fallback: manual span placement
          textContent.items.forEach(function (item) {
            if (!item.str) return;
            const tx = window.pdfjsLib.Util.transform(
              viewport.transform,
              item.transform
            );
            const span = document.createElement("span");
            span.textContent = item.str;
            span.style.left = tx[4] + "px";
            span.style.top = tx[5] - item.height * scale + "px";
            span.style.fontSize = Math.max(6, item.height * scale) + "px";
            span.style.position = "absolute";
            span.style.whiteSpace = "pre";
            span.style.color = "transparent";
            span.style.transformOrigin = "0% 0%";
            pdfTextLayer.appendChild(span);
          });
        }
      } else if (pdfTextLayer) {
        textContent.items.forEach(function (item) {
          if (!item.str) return;
          const tx = window.pdfjsLib.Util.transform(
            viewport.transform,
            item.transform
          );
          const span = document.createElement("span");
          span.textContent = item.str;
          span.style.left = tx[4] + "px";
          span.style.top = tx[5] - (item.height || 10) * scale + "px";
          span.style.fontSize =
            Math.max(6, (item.height || 10) * scale) + "px";
          span.style.position = "absolute";
          span.style.whiteSpace = "pre";
          span.style.color = "transparent";
          pdfTextLayer.appendChild(span);
        });
      }

      // Highlight excerpt spans if found
      const needle = pickHighlightNeedle(excerpt);
      if (needle && pdfTextLayer && pdfHighlightLayer) {
        const spans = Array.from(pdfTextLayer.querySelectorAll("span"));
        const joined = spans
          .map(function (s) {
            return s.textContent || "";
          })
          .join("");
        const idx = joined.indexOf(needle);
        // Also try shorter needle
        let useNeedle = needle;
        let useIdx = idx;
        if (useIdx < 0 && needle.length > 12) {
          useNeedle = needle.slice(0, 12);
          useIdx = joined.indexOf(useNeedle);
        }
        if (useIdx >= 0) {
          let cursor = 0;
          spans.forEach(function (span) {
            const t = span.textContent || "";
            const start = cursor;
            const end = cursor + t.length;
            cursor = end;
            if (end <= useIdx || start >= useIdx + useNeedle.length) return;
            const rect = span.getBoundingClientRect();
            const parent = pdfJsView.getBoundingClientRect();
            const mark = document.createElement("div");
            mark.className = "pdf-highlight-mark";
            mark.style.left = rect.left - parent.left + pdfJsView.scrollLeft + "px";
            mark.style.top = rect.top - parent.top + pdfJsView.scrollTop + "px";
            mark.style.width = Math.max(4, rect.width) + "px";
            mark.style.height = Math.max(10, rect.height) + "px";
            pdfHighlightLayer.appendChild(mark);
            span.classList.add("is-hit");
          });
        } else {
          // Portfolio-honest fallback: soft page banner when text not located
          const banner = document.createElement("div");
          banner.className = "pdf-highlight-fallback";
          bindText(banner, "excerptUnmatched");
          pdfHighlightLayer.appendChild(banner);
          showToast("excerptUnmatched");
        }
      }

      pdfEmpty.hidden = true;
      pdfFrame.hidden = true;
      pdfJsView.hidden = false;
      return true;
    } catch (err) {
      if (token !== pdfDocCache.renderToken) return false;
      console.warn("PDF.js render failed, falling back to iframe", err);
      return false;
    }
  }

  async function openCitedPdf(docName, pageNumber, source, index, opts) {
    opts = opts || {};
    const viewSequence = ++pdfOpenSequence;
    const hit = pdfs.find(p => Number(p.document_id) === Number(source && source.document_id));
    if (!hit || !hit.url || deletedIds.has(Number(hit.document_id)) || (source && source.source_status === "deleted")) {
      if (opts.forceEmpty !== false && !lastStickyView) {
        hidePdfViews();
        pdfSelect.hidden = true;
        pageBadge.hidden = true;
        bindText(pdfTitle, "source");
        bindText(pdfSubtitle, "sourceNotFound");
        setEvidence(null);
      }
      return false;
    }

    const page =
      pageNumber != null && pageNumber !== "" && !Number.isNaN(Number(pageNumber))
        ? Number(pageNumber)
        : null;
    const excerpt = cleanExcerpt(
      (source && (source.content || source.excerpt || source.text)) || ""
    );

    currentView = {
      document_id: hit.document_id,
      name: hit.name,
      url: hit.url,
      page: page,
      index: index || null,
      excerpt: excerpt,
    };
    lastStickyView = Object.assign({}, currentView, {
      source: source || null,
      display: hit.display_name || displayNameFor(hit.name, source || {}),
    });

    const nice = hit.display_name || displayNameFor(hit.name, source || {});
    setPlainText(pdfTitle, nice + " · #" + hit.document_id);
    if (page) bindText(pdfSubtitle, "sourcePage", page);
    else bindText(pdfSubtitle, "sourceOriginal");
    if (page) {
      pageBadge.hidden = false;
      bindText(pageBadge, "pageReference", page);
    } else {
      pageBadge.hidden = true;
      setPlainText(pageBadge, "");
    }

    populatePdfSelect(hit.document_id);

    if (source) setEvidence(source, index);

    const ok = await renderPdfJs(hit.url, page || 1, excerpt);
    if (viewSequence !== pdfOpenSequence || deletedIds.has(Number(hit.document_id)) || Number(currentView.document_id) !== Number(hit.document_id)) return false;
    if (!ok) {
      // iframe fallback
      const hash = page && page > 0 ? "#page=" + page : "";
      const nextSrc = hit.url + hash;
      pdfEmpty.hidden = true;
      if (pdfJsView) pdfJsView.hidden = true;
      pdfFrame.hidden = false;
      if (pdfFrame.getAttribute("src") !== nextSrc) {
        pdfFrame.src = nextSrc;
      }
      showToast("pdfFallback");
    }
    return true;
  }

  function populatePdfSelect(documentId) {
    pdfSelect.hidden = !pdfs.length || documentId == null;
    const options = pdfs.map(pdf => [pdf.document_id, pdf.display_name || pdf.name]);
    const signature = JSON.stringify(options);
    if (signature !== pdfOptionsSignature) {
      pdfOptionsSignature = signature;
      pdfSelect.innerHTML = options.map(([id, name]) =>
        `<option value="${id}">${escapeHtml(name)} · #${id}</option>`).join("");
    }
    if (documentId != null && pdfSelect.value !== String(documentId)) {
      pdfSelect.value = String(documentId);
    }
  }

  function firstAnswerCiteIndex(answerText) {
    const m = String(answerText || "").match(/(?:\[|【)(\d+)(?:\]|】)/);
    if (!m) return 1;
    const n = parseInt(m[1], 10);
    return n > 0 ? n : 1;
  }

  function followAnswerCitation(sources, answerText, opts) {
    opts = opts || {};
    activeSources = Array.isArray(sources) ? sources : [];
    if (!activeSources.length) {
      // P3 stickiness: keep last citation unless forced clear
      if (lastStickyView && !opts.forceClear) {
        if (lastStickyView.display) setPlainText(pdfTitle, lastStickyView.display);
        else bindText(pdfTitle, "source");
        bindText(pdfSubtitle, "sourceRetained");
        return;
      }
      bindText(pdfTitle, "source");
      bindText(pdfSubtitle, "sourceNone");
      setEvidence(null);
      return;
    }
    let idx = firstAnswerCiteIndex(answerText);
    if (idx > activeSources.length) idx = 1;

    // P3: if same first cite as current, keep view (avoid flicker)
    const src = activeSources[idx - 1];
    const nextName = basename(src.document_name || src.source || src.filename || "");
    const nextPage = src.page_number ?? src.page;
    if (
      lastStickyView &&
      Number(lastStickyView.document_id) === Number(src.document_id) &&
      Number(lastStickyView.page) === Number(nextPage) &&
      !opts.force
    ) {
      setEvidence(src, idx);
      return;
    }
    openCitedPdf(
      src.document_name || src.source || src.filename,
      src.page_number ?? src.page,
      src,
      idx,
      {}
    );
  }

  function setLoading(v, stage) {
    isLoading = v;
    sendBtn.disabled = v || !selectedIds.length || !String(input.value || "").trim();
    if (genPill) {
      genPill.hidden = !v;
      if (v) setStatus(stage || "generate");
    }
    if (stopBtn) stopBtn.hidden = !v;
    const lastIcon = messagesEl.querySelector(
      ".message.is-assistant:last-child .message-icon"
    );
    if (lastIcon) lastIcon.classList.toggle("spin", v);
  }

  function clearError() {
    errPill.hidden = true;
    setPlainText(errPill, "");
  }

  function showOperationError(key, ...args) {
    errPill.hidden = false;
    bindText(errPill, "operationError", key, args);
  }

  function showToast(key) {
    let el = document.getElementById("uiToast");
    if (!el) {
      el = document.createElement("div");
      el.id = "uiToast";
      el.className = "ui-toast";
      el.hidden = true;
      document.body.appendChild(el);
    }
    bindText(el, key);
    el.hidden = false;
    clearTimeout(showToast._t);
    showToast._t = setTimeout(function () {
      el.hidden = true;
    }, 3200);
  }

  function setStatus(stage) {
    bindText(genPill.querySelector("span"), stage === "retrieve" ? "retrieving" : "generating");
  }

  class QueryUiError extends Error {
    constructor(key, ...args) {
      super(key);
      this.key = key;
      this.args = args;
    }
  }

  function queryError(data, fallback = "queryFailed") {
    const detail = data?.detail ?? (data?.error === true ? data.message : undefined);
    const questionIssue = Array.isArray(detail)
      ? detail.find(issue => issue?.loc?.[0] === "body" && issue.loc[1] === "question")
      : null;
    if (questionIssue?.type === "string_too_long") {
      const maxLength = questionIssue.ctx?.max_length;
      return new QueryUiError("questionTooLong", Number.isInteger(maxLength) && maxLength > 0 ? maxLength : 1000);
    }
    if (questionIssue?.type === "string_too_short") return new QueryUiError("questionRequired");
    if (detail?.error === "invalid_document_scope") {
      const ids = Array.isArray(detail.document_ids) ? detail.document_ids : [];
      return new QueryUiError("invalidScope", ids);
    }
    if (detail?.error === "comparison_limit" || detail === "At most five documents can be compared") {
      return new QueryUiError("compareLimit", detail?.max_documents ?? 5);
    }
    if (detail === "Source is no longer queryable") return new QueryUiError("invalidScope", []);
    if (detail === "The submitted scope epoch is invalid or no longer available") {
      return new QueryUiError("scopeFailed");
    }
    if (detail === "问题不能为空") return new QueryUiError("questionRequired");
    if (detail === "问题长度不能超过1000个字符") return new QueryUiError("questionTooLong", 1000);
    return new QueryUiError(fallback);
  }

  function persistSelection() {
    try { localStorage.setItem("insur_document_ids", JSON.stringify(selectedIds)); } catch (_) {}
  }

  function syncScope() {
    const ids = selectedIds.slice();
    const epoch = scopeEpoch;
    const sid = sessionId;
    scopeSync = scopeSync.catch(() => {}).then(async () => {
      const res = await fetch("/api/v1/queries/session", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({session_id: sid, document_ids: ids})
      });
      const data = await res.json();
      if (!res.ok) throw queryError(data, "scopeFailed");
      return data;
    }).catch(err => {
      const error = err instanceof QueryUiError ? err : new QueryUiError("scopeFailed");
      if (epoch === scopeEpoch && sid === sessionId) showOperationError(error.key, ...error.args);
      return {error};
    });
  }

  function changeSelection(ids) {
    const next = [...new Set(ids.map(Number))].filter(id => documents.some(d => d.document_id === id && d.ready && !deletedIds.has(id))).sort((a,b) => a-b);
    if (JSON.stringify(next) !== JSON.stringify(selectedIds)) {
      selectedIds = next;
      libraryRenderSignature = null;
      scopeEpoch += 1;
      showModeStatus();
      syncScope();
    }
    persistSelection();
    updateScopeLabel();
  }

  function updateScopeLabel() {
    if (selectedIds.length) {
      bindText(scopeStatus, "scopeSelected", selectedIds);
    } else {
      bindText(scopeStatus, "selectDocuments");
    }
    sendBtn.disabled = isLoading || !selectedIds.length || !String(input.value || "").trim();
  }

  function clearPdfSource() {
    pdfOpenSequence += 1;
    if (pdfRenderTask) { pdfRenderTask.cancel(); pdfRenderTask = null; }
    pdfDocCache.renderToken += 1;
    if (pdfDocCache.doc) pdfDocCache.doc.destroy().catch(() => {});
    pdfDocCache.doc = null;
    pdfDocCache.url = null;
    if (pdfCanvas) pdfCanvas.getContext("2d").clearRect(0, 0, pdfCanvas.width, pdfCanvas.height);
    pdfTextLayer.innerHTML = "";
    pdfHighlightLayer.innerHTML = "";
    currentView = {name:null, url:null, page:null, index:null, excerpt:""};
    lastStickyView = null;
    hidePdfViews();
    setEvidence(null);
    pdfSelect.hidden = true;
    pageBadge.hidden = true;
    bindText(pdfTitle, "source");
    bindText(pdfSubtitle, "sourceUnavailable");
  }

  function invalidateSources(ids) {
    ids.forEach(id => deletedIds.add(Number(id)));
    if (currentRequest && currentRequest.document_ids.some(id => deletedIds.has(id))) {
      currentRequest.cancelReason = "sourceCancelled";
      currentRequest.controller.abort();
    }
    document.querySelectorAll(".message.is-assistant").forEach(row => {
      if (!(row._sources || []).some(src => deletedIds.has(Number(src.document_id)))) return;
      const sources = row._sources.map(src => deletedIds.has(Number(src.document_id)) ? {
        chunk_id:src.chunk_id, document_id:src.document_id, document_name:src.document_name,
        page_number:src.page_number, source_status:"deleted"
      } : src);
      setAssistantBody(row, row._answerText, sources, {...row._meta, source_status:"deleted"}, {silent:true});
    });
    activeSources = activeSources.map(src => deletedIds.has(Number(src.document_id)) ? {
      document_id:src.document_id, document_name:src.document_name, page_number:src.page_number, source_status:"deleted"
    } : src);
    if (deletedIds.has(Number(currentView.document_id))) clearPdfSource();
  }

  function renderLibrary({updateCount = false} = {}) {
    const visibleDocuments = documents.filter(doc => doc.deletion_status !== "deleted");
    if (updateCount) bindText(corpusMeta, "documentCount", visibleDocuments.length);
    const signature = JSON.stringify([visibleDocuments, selectedIds, [...deletedIds], [...pendingDeletes],
      libraryPageLimit, document.documentElement.lang]);
    if (signature === libraryRenderSignature) return;
    libraryRenderSignature = signature;
    const scrollTop = documentLibrary.scrollTop;
    const focused = documentList.contains(document.activeElement) ? document.activeElement : null;
    const focusAttribute = focused && ["data-id", "data-preview", "data-delete"].find(name => focused.hasAttribute(name));
    const focusValue = focusAttribute && focused.getAttribute(focusAttribute);
    documentList.innerHTML = visibleDocuments.length ? visibleDocuments.map(doc => {
      const removed = doc.deletion_status !== "none" || deletedIds.has(doc.document_id);
      const retry = doc.deletion_task_status === "failed";
      const status = removed ? interfaceText("deleting", interfaceText(keyFor("deletion", doc.deletion_stage, "deletionWaiting")))
        : interfaceText(keyFor("processing", doc.processing_status, "processingUnknown"));
      const details = [status];
      if (doc.page_count) details.push(interfaceText("pageCount", doc.page_count));
      if (doc.error_code || doc.error_message) {
        details.push(interfaceText(keyFor("failure", doc.error_code, "processingFailed"), libraryPageLimit));
      }
      if (doc.error_pages?.length) details.push(interfaceText("failedPages", doc.error_pages));
      if (doc.deletion_error) {
        details.push(interfaceText("cleanupFailed", interfaceText(keyFor("cleanup", doc.deletion_error, "cleanupUnknown"))));
      }
      const deleteDisabled = pendingDeletes.has(doc.document_id) || (removed && !retry);
      return `<div class="document-row" data-document-id="${doc.document_id}">
        <label><input type="checkbox" class="document-check" data-id="${doc.document_id}"${selectedIds.includes(doc.document_id) ? " checked" : ""}${!doc.ready || removed ? " disabled" : ""}>
          ${escapeHtml(doc.name)} · #${doc.document_id}<span class="document-state">${escapeHtml(details.join(" · "))}</span>
        </label>
        <button type="button" class="btn btn-outline btn-xs" data-preview="${doc.document_id}"${removed || !doc.file_url ? " disabled" : ""}>${escapeHtml(interfaceText("preview"))}</button>
        <button type="button" class="btn btn-outline btn-xs" data-delete="${doc.document_id}"${deleteDisabled ? " disabled" : ""}>${escapeHtml(interfaceText(retry ? "retryDeletion" : "deleteDocument"))}</button>
      </div>`;
    }).join("") : '<p class="library-note" data-ui-text="emptyLibrary">' + escapeHtml(interfaceText("emptyLibrary")) + '</p>';
    if (focusAttribute) {
      const target = documentList.querySelector("[" + focusAttribute + "='" + focusValue + "']");
      if (target && !target.disabled) target.focus({preventScroll:true});
    }
    documentLibrary.scrollTop = scrollTop;
  }

  document.getElementById("interfaceLanguage").addEventListener("interface-language-change", () => {
    if (selectionLoaded) renderLibrary();
  });

  async function loadCorpus() {
    const revision = ++libraryRevision;
    try {
      const res = await fetch("/api/v1/documents", {cache:"no-store"});
      if (!res.ok) throw new Error(`Document library returned ${res.status}`);
      const data = await res.json();
      if (revision !== libraryRevision) return;
      libraryPageLimit = data.max_pages;
      documents = data.documents || [];
      const invalid = documents.filter(d => d.deletion_status !== "none").map(d => d.document_id);
      if (invalid.length) invalidateSources(invalid);
      pdfs = documents.filter(d => d.file_url && d.deletion_status === "none" && !deletedIds.has(d.document_id)).map(d => ({...d, url:d.file_url, display_name:d.name, pages:d.page_count}));
      if (currentView.document_id != null) populatePdfSelect(currentView.document_id);
      if (!selectionLoaded) {
        let saved = [];
        try { saved = JSON.parse(localStorage.getItem("insur_document_ids") || "[]"); } catch (_) {}
        if (!Array.isArray(saved)) saved = [];
        selectionLoaded = true;
        changeSelection(saved);
        if (!selectedIds.length) syncScope();
      } else {
        changeSelection(selectedIds);
      }
      renderLibrary({updateCount:true});
      bindText(document.getElementById("libraryLimits"), "loadedLimits", data.max_pages, data.upload_max_bytes);
      const notice = document.getElementById("libraryNotice");
      if (data.capacity_warning) bindText(notice, "capacityWarning", data.design_capacity);
      else bindText(notice, "documentNotice");
      uploadFiles.dataset.maxBytes = data.upload_max_bytes;
    } catch (err) {
      if (revision !== libraryRevision) return;
      console.warn("Document library request failed", err);
      bindText(corpusMeta, "libraryFailed");
      bindText(document.getElementById("libraryNotice"), "libraryFailed");
    }
  }

  documentList.addEventListener("change", event => {
    if (!event.target.matches(".document-check")) return;
    const id = Number(event.target.dataset.id);
    changeSelection(event.target.checked ? selectedIds.concat(id) : selectedIds.filter(i => i !== id));
  });
  document.getElementById("clearSelection").addEventListener("click", () => {
    const wasEmpty = selectedIds.length === 0;
    changeSelection([]);
    if (wasEmpty) { scopeEpoch += 1; syncScope(); }
    renderLibrary();
  });
  documentList.addEventListener("click", async event => {
    const preview = event.target.closest("[data-preview]");
    if (preview) {
      const doc = documents.find(d => d.document_id === Number(preview.dataset.preview));
      if (doc) openCitedPdf(doc.name, 1, {document_id:doc.document_id, document_name:doc.name}, 1, {});
    }
    const button = event.target.closest("[data-delete]");
    if (!button || button.disabled) return;
    const doc = documents.find(d => d.document_id === Number(button.dataset.delete));
    if (!doc || !window.confirm(interfaceText("confirmDeletion", doc.document_id, doc.name))) return;
    if (errPill.dataset.uiText === "operationError") clearError();
    pendingDeletes.add(doc.document_id);
    renderLibrary();
    let updateCount = false;
    try {
      const res = await fetch("/api/v1/documents/" + doc.document_id, {method:"DELETE"});
      if (!res.ok) {
        console.warn("Document deletion failed", res.status);
        showOperationError("fileResult", doc.name, res.status === 404 ? "deleteMissing" : "deleteFailed", []);
        return;
      }
      invalidateSources([doc.document_id]);
      changeSelection(selectedIds.filter(id => id !== doc.document_id));
      const current = documents.find(d => d.document_id === doc.document_id);
      if (current) {
        if (res.status === 200) {
          current.deletion_status = "deleted";
        } else if (current === doc || current.deletion_status === "none") {
          current.deletion_status = "deleting";
          current.deletion_task_status = "pending";
          current.deletion_error = null;
        }
      }
      pdfs = pdfs.filter(pdf => pdf.document_id !== doc.document_id);
      if (currentView.document_id != null) populatePdfSelect(currentView.document_id);
      updateCount = res.status === 200 && corpusMeta.dataset.uiText !== "libraryFailed";
      void loadCorpus();
    } catch (err) {
      console.warn("Document deletion failed", err);
      showOperationError("fileResult", doc.name, "deleteFailed", []);
    } finally {
      pendingDeletes.delete(doc.document_id);
      renderLibrary({updateCount});
    }
  });

  async function uploadFailureKey(response) {
    const data = await response.json().catch(() => null);
    const detail = data?.detail;
    const code = detail?.error || detail?.code || data?.error_code;
    const knownFailure = keyFor("failure", code, null);
    if (knownFailure) return knownFailure;
    if (response.status === 415) return "uploadType";
    if (response.status === 413) return "failure.file_too_large";
    if (response.status === 422) {
      // The current upload endpoint sends these validation errors as plain detail strings.
      if (detail === "Invalid PDF signature") return "failure.not_pdf";
      if (detail === "Invalid original filename") return "uploadName";
      if (detail === "Source is being deleted or is inactive") return "uploadInactive";
    }
    return "uploadFailed";
  }

  function showUploadResults(status, results) {
    setPlainText(status, "");
    for (const [index, [name, key, args]] of results.entries()) {
      if (index) status.append("\n");
      const line = document.createElement("span");
      bindText(line, "fileResult", name, key, args);
      status.append(line);
    }
  }

  uploadButton.addEventListener("click", () => uploadFiles.click());
  uploadFiles.addEventListener("change", async () => {
    const files = Array.from(uploadFiles.files || []);
    if (!files.length) return;
    const status = document.getElementById("uploadStatus");
    uploadButton.disabled = true;
    uploadFiles.disabled = true;
    const results = [];
    try {
      for (const file of files) {
        bindText(status, "uploadProgress", file.name);
        const maxBytes = Number(uploadFiles.dataset.maxBytes || Infinity);
        if (file.size > maxBytes) {
          results.push([file.name, "uploadSize", [maxBytes]]);
          continue;
        }
        const body = new FormData(); body.append("file", file);
        try {
          const res = await fetch("/api/v1/documents", {method:"POST", body});
          if (!res.ok) {
            const key = await uploadFailureKey(res);
            if (key === "failure.file_too_large" && Number.isFinite(maxBytes)) {
              results.push([file.name, "uploadSize", [maxBytes]]);
            } else {
              results.push([file.name, key, [libraryPageLimit]]);
            }
          } else {
            const data = await res.json();
            results.push([file.name, res.status === 200 ? "uploadDuplicate" : "uploadAccepted", [data.document_id]]);
          }
        } catch (err) {
          console.warn("Document upload failed", err);
          results.push([file.name, "uploadFailed", []]);
        }
        await loadCorpus();
      }
    } finally {
      showUploadResults(status, results);
      uploadFiles.value = "";
      uploadFiles.disabled = false;
      uploadButton.disabled = false;
    }
  });
  async function pollLibrary() { await loadCorpus(); setTimeout(pollLibrary, 1800); }

  async function loadHealth() {
    try {
      const res = await fetch("/api/v1/health/");
      if (!res.ok) throw new Error("health " + res.status);
      const data = await res.json();
      if (data.status === "healthy" || data.status === "ok") bindText(healthText, "healthy");
      else bindText(healthText, data.status === "degraded" ? "healthDegraded" : "healthUnknown");
    } catch (_e) {
      bindText(healthText, "offline");
    }
  }

  function linkCitations(escapedText) {
    return escapedText.replace(/(?:\[|【)(\d+)(?:\]|】)/g, (_match, n) =>
      `<button type="button" class="cite-ref" data-cite-index="${n}" title="${escapeHtml(interfaceText("citationOpen", n))}" ${localizedAttributes("title", "citationOpen", [n])}>[${n}]</button>`);
  }

  function formatAnswerHtml(text) {
    const raw = String(text || "");
    const sectionRe = /(?:【\s*(结论|条款依据|不确定[/／]?边界|边界)\s*】|\[(Conclusion|Clause evidence|Uncertainty\s*\/\s*boundaries)\])\s*([\s\S]*?)(?=【\s*(?:结论|条款依据|不确定[/／]?边界|边界)\s*】|\[(?:Conclusion|Clause evidence|Uncertainty\s*\/\s*boundaries)\]|$)/gi;
    const parts = [];
    let m;
    while ((m = sectionRe.exec(raw)) !== null) parts.push({title:m[1] || m[2], body:(m[3] || "").trim()});
    if (parts.length >= 2) {
      const blocks = parts
        .map(function (p) {
          let kind = "is-evidence";
          let label = p.title;
          if (p.title.indexOf("结论") >= 0 || /conclusion/i.test(p.title)) {
            kind = "is-conclusion";
            label = /conclusion/i.test(p.title) ? "Conclusion" : "结论";
          } else if (p.title.indexOf("依据") >= 0 || /evidence/i.test(p.title)) {
            kind = "is-evidence";
            label = /evidence/i.test(p.title) ? "Clause evidence" : "条款依据";
          } else {
            kind = "is-boundary";
            label = /uncertainty/i.test(p.title) ? "Uncertainty / boundaries" : "不确定 / 边界";
          }
          return (
            '<section class="answer-section ' +
            kind +
            '"><div class="answer-section-label">' +
            escapeHtml(label) +
            '</div><div class="answer-section-body">' +
            linkCitations(escapeHtml(p.body)) +
            "</div></section>"
          );
        })
        .join("");
      return '<div class="answer-sections">' + blocks + "</div>";
    }

    return linkCitations(
      escapeHtml(raw).replace(
        /^(【[^】]+】|[一二三四五六七八九十]+[、.．]|结论|条款依据|不确定[/／]?边界)([^\n]*)/gm,
        function (_mm, head, rest) {
          return '<span class="sec-head">' + head + (rest || "") + "</span>";
        }
      )
    );
  }

  function answerContentHtml(answer, language) {
    const lang = language === "zh" ? ' lang="zh-CN"' : language === "en" ? ' lang="en"' : "";
    return `<div class="answer-content"${lang}>${formatAnswerHtml(answer)}</div>`;
  }

  function debugPanelHtml(sources, meta) {
    if (!debugMode) return "";
    meta = meta || {};
    const rows = (sources || [])
      .map(function (s, i) {
        return (
          "<tr><td>" +
          (i + 1) +
          "</td><td>" +
          escapeHtml(String(s.chunk_id != null ? s.chunk_id : "—")) +
          "</td><td>" +
          escapeHtml(
            String(
              s.similarity_score != null
                ? Number(s.similarity_score).toFixed(4)
                : "—"
            )
          ) +
          "</td><td>" +
          escapeHtml(basename(s.document_name || "")) +
          "</td>" +
          (s.page_number ?? s.page ? localizedMarkup("td", "debug-page", "pageReference", s.page_number ?? s.page) : "<td>—</td>") +
          "</tr>"
        );
      })
      .join("");
    return (
      '<details class="debug-panel"><summary>' + localizedMarkup("span", "debug-title", "debugSummary") +
      (meta.embedding_provider
        ? " · " + escapeHtml(meta.embedding_provider)
        : lastEmbeddingProvider
          ? " · " + escapeHtml(lastEmbeddingProvider)
          : "") +
      (meta.answer_kind ? " · " + localizedMarkup("span", "", "debugResult", meta.answer_kind) : "") +
      "</summary><table class=\"debug-table\"><thead><tr><th>#</th>" +
      ["debugChunk", "debugScore", "debugDocument", "debugPage"].map(key => localizedMarkup("th", "", key)).join("") +
      "</tr></thead><tbody>" +
      (rows || '<tr><td colspan="5">' + localizedMarkup("span", "", "debugEmpty") + "</td></tr>") +
      "</tbody></table></details>"
    );
  }

  function citationsHtml(sources, groupId) {
    if (!sources || !sources.length) return "";
    const cards = sources
      .map(function (s, i) {
        const name = s.document_name || s.source || s.filename;
        const page = s.page_number ?? s.page ?? "—";
        const removed = s.source_status === "deleted" || deletedIds.has(Number(s.document_id));
        const excerpt = cleanExcerpt(s.content || s.excerpt || s.text || "");
        let score = "";
        if (s.similarity_score != null && s.similarity_score !== "") {
          const n = Number(s.similarity_score);
          if (Number.isFinite(n) && n > 0) score = n.toFixed(3);
        }
        return (
          '<button type="button" class="cite-card' + (removed ? ' is-deleted" disabled' : '"') + ' data-cite-index="' +
          (i + 1) +
          '" data-cite-group="' +
          groupId +
          '">' +
          '<div class="cite-card-top">' +
          '<span class="cite-idx">[' +
          (i + 1) +
          "]</span>" +
          '<span class="cite-doc">' +
          (name ? escapeHtml(name) : localizedMarkup("span", "", "sourceUnknown")) +
          escapeHtml(" · #" + s.document_id) + "</span>" +
          (page === "—" ? '<span class="cite-page">—</span>' : localizedMarkup("span", "cite-page", "pageReference", page)) +
          (debugMode && score
            ? '<span class="cite-score">' + escapeHtml(score) + "</span>"
            : "") +
          "</div>" +
          (removed ? localizedMarkup("div", "cite-excerpt", "sourceDeletedExcerpt")
            : '<div class="cite-excerpt">' + escapeHtml(excerpt) + "</div>") +
          "</button>"
        );
      })
      .join("");
    return (
      '<div class="citations" data-cite-group="' +
      groupId +
      '">' + localizedMarkup("div", "citations-title", "citationHeading", sources.length) +
      cards +
      "</div>"
    );
  }

  function ensureMessagesVisible() {
    emptyChat.hidden = true;
    emptyChat.setAttribute("aria-hidden", "true");
    messagesEl.hidden = false;
  }

  function kindClass(kind) {
    const k = String(kind || "answer").toLowerCase();
    if (k === "refusal" || k === "insufficient_evidence") return "is-refusal";
    if (k === "advice") return "is-advice";
    if (k === "llm_unavailable") return "is-llm-unavailable";
    if (k === "degraded") return "is-degraded";
    return "is-answer";
  }

  function kindBadge(kind) {
    const k = String(kind || "answer").toLowerCase();
    const key = keyFor("result", k, null);
    return key ? localizedMarkup("div", "kind-badge", key) : "";
  }

  function appendMessage(role, html, extraClass) {
    ensureMessagesVisible();
    const div = document.createElement("div");
    div.className =
      "message is-" + role + (extraClass ? " " + extraClass : "");
    const icon =
      role === "user"
        ? '<svg class="message-icon" viewBox="0 0 24 24" width="18" height="18" fill="#1D9CFF"><path d="M12 12a5 5 0 1 0-5-5 5 5 0 0 0 5 5zm0 2c-4.4 0-8 2.2-8 5v1h16v-1c0-2.8-3.6-5-8-5z"/></svg>'
        : '<svg class="message-icon" viewBox="0 0 24 24" width="18" height="18" fill="#1D9CFF"><path d="M12 2l1.2 3.6L17 7l-3.8 1.2L12 12l-1.2-3.8L7 7l3.8-1.4L12 2zm6.5 9l.8 2.3 2.2.7-2.2.7-.8 2.3-.8-2.3-2.2-.7 2.2-.7.8-2.3z"/></svg>';
    // Safe: fixed SVG icon + pre-escaped/composed html only.
    div.innerHTML =
      '<div class="message-row">' +
      icon +
      '<div class="message-content">' +
      localizedMarkup("div", "message-role", role === "user" ? "roleUser" : "roleAssistant") +
      '<div class="message-body">' +
      html +
      "</div></div></div>";
    messagesEl.appendChild(div);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return div;
  }

  function setAssistantBody(row, answerText, sources, meta, opts) {
    opts = opts || {};
    meta = meta || {};
    const body = row.querySelector(".message-body");
    if (!body) return;
    const groupId = row.dataset.citeGroup || "g" + (++citeSeq);
    row.dataset.citeGroup = groupId;
    row._sources = sources || [];
    row._answerText = answerText || "";
    row._meta = meta;

    const kind = meta.answer_kind || "answer";
    row.classList.remove(
      "is-pending",
      "is-refusal",
      "is-advice",
      "is-llm-unavailable",
      "is-degraded",
      "is-answer"
    );
    row.classList.add(kindClass(kind));

    // During stream we may pass preformatted; for final always rebuild
    const provenance = meta.document_ids ? localizedMarkup("div", "message-provenance", "messageProvenance",
      meta.document_ids, modeKey(meta.query_mode), keyFor("answer", meta.answer_language, "answerUnknown"),
      meta.scope_epoch ?? "—") : "";
    const content = meta.notice ? localizedMarkup("div", "message-notice", meta.notice.key, ...meta.notice.args)
      : answerContentHtml(answerText || "", meta.answer_language);
    body.innerHTML = provenance +
      kindBadge(kind) +
      content +
      citationsHtml(sources || [], groupId) +
      debugPanelHtml(sources || [], meta);
    if (!opts.silent) messagesEl.scrollTop = messagesEl.scrollHeight;

    // P1: only open PDF/evidence after final setAssistantBody (never mid-stream)
    if (opts.silent || (row._scopeEpoch != null && row._scopeEpoch !== scopeEpoch)) return;
    if (sources && sources.length) {
      followAnswerCitation(sources, answerText || {}, { force: false });
      const idx = firstAnswerCiteIndex(answerText);
      highlightActiveCite(groupId, Math.min(idx, sources.length || 1));
    } else {
      followAnswerCitation([], answerText || "", { forceClear: false });
    }

    if (meta.embedding_provider) {
      lastEmbeddingProvider = meta.embedding_provider;
      if (embedMeta) {
        bindText(embedMeta, "embeddingProvider", meta.embedding_provider);
      }
    }
  }

  function highlightActiveCite(groupId, index) {
    document.querySelectorAll(".cite-card.is-active").forEach(function (el) {
      el.classList.remove("is-active");
    });
    if (!groupId || !index) return;
    const card = document.querySelector(
      '.cite-card[data-cite-group="' +
        groupId +
        '"][data-cite-index="' +
        index +
        '"]'
    );
    if (card) {
      card.classList.add("is-active");
      try {
        card.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } catch (e) {}
    }
  }

  function activateCitation(index, sources, groupId) {
    const list = sources || activeSources || [];
    const i = Number(index) - 1;
    if (i < 0 || i >= list.length) return;
    const s = list[i];
    if (s.source_status === "deleted" || deletedIds.has(Number(s.document_id))) { showToast("sourceDeleted"); return; }
    openCitedPdf(
      s.document_name || s.source || s.filename,
      s.page_number ?? s.page,
      s,
      Number(index),
      {}
    );
    highlightActiveCite(groupId, index);
  }

  function normalizeSources(data) {
    if (!data) return [];
    let list = [];
    if (Array.isArray(data.retrieved_chunks) && data.retrieved_chunks.length) {
      list = data.retrieved_chunks;
    } else if (Array.isArray(data.sources)) {
      list = data.sources;
    } else if (Array.isArray(data.citations)) {
      list = data.citations;
    }
    return list.map(src => deletedIds.has(Number(src.document_id)) ? {chunk_id:src.chunk_id, document_id:src.document_id, document_name:src.document_name, page_number:src.page_number, source_status:"deleted"} : src);
  }

  function responseMeta(data) {
    data = data || {};
    return {
      document_ids:data.document_ids, query_mode:data.query_mode, answer_language:data.answer_language,
      scope_epoch:data.scope_epoch, session_id:data.session_id, source_status:data.source_status,
      answer_kind: data.answer_kind || "answer",
      embedding_provider: data.embedding_provider || lastEmbeddingProvider,
      confidence_score: data.confidence_score,
    };
  }

  async function askOnce(snapshot) {
    const res = await fetch("/api/v1/queries/ask", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(snapshot.body), signal:snapshot.controller.signal
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw queryError(data);
    return data;
  }

  async function askStream(snapshot, onDelta, onFinal) {
    const res = await fetch("/api/v1/queries/ask", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(snapshot.body), signal:snapshot.controller.signal
    });
    if (!res.ok) throw queryError(await res.json().catch(() => ({})));
    if (!res.body || !res.body.getReader) throw new QueryUiError("streamUnavailable");
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "", full = "", finalPayload = null;
    function consume(block) {
      const data = block.split(/\r?\n/).filter(line => line.startsWith("data:")).map(line => line.slice(5).trimStart()).join("\n");
      if (!data || data === "[DONE]") return;
      const obj = JSON.parse(data);
      if (obj.type === "start") {
        snapshot.startEvent = obj;
        if (currentRequest === snapshot && snapshot.epoch === scopeEpoch) {
          showModeStatus(obj.query_mode);
        }
      }
      if (obj.type === "token") { full += obj.content || ""; onDelta(full); }
      if (obj.type === "end") finalPayload = obj;
      if (obj.type === "error") throw queryError(obj, "streamInterrupted");
    }
    try {
      while (true) {
        let read;
        try {
          read = await reader.read();
        } catch (err) {
          // A deletion can abort the connection just after the server sends its cancellation.
          if (finalPayload?.answer_kind === "cancelled" && snapshot.controller.signal.aborted) break;
          throw err;
        }
        const {value, done} = read;
        if (done) break;
        buffer += decoder.decode(value, {stream:true});
        const blocks = buffer.split(/\r?\n\r?\n/);
        buffer = blocks.pop() || "";
        blocks.forEach(consume);
      }
      if (!finalPayload) {
        buffer += decoder.decode();
        if (buffer.trim()) consume(buffer);
      }
      if (!finalPayload) throw new QueryUiError("streamIncomplete");
      onFinal(finalPayload);
    } finally { await reader.cancel().catch(() => {}); reader.releaseLock(); }
  }

  function modeKey(mode) {
    return keyFor("mode", mode, "modeUnknown");
  }

  function showModeStatus(mode) {
    if (mode) bindText(modeStatus, "modeUsed", modeKey(mode));
    else bindText(modeStatus, "autoStatus");
  }

  async function handleAsk(question) {
    const q = String(question || "").trim();
    if (!q || isLoading) return;
    if (!selectedIds.length) { showOperationError("selectDocuments"); return; }
    const snapshot = {
      body:{question:q, document_ids:selectedIds.slice(),
        stream:streamToggle.checked, show_sources:true, session_id:sessionId},
      document_ids:selectedIds.slice(), epoch:scopeEpoch, preparation:scopeSync, controller:new AbortController(), cancelReason:null
    };
    currentRequest = snapshot;
    abortController = snapshot.controller;
    clearError();
    showModeStatus();
    setLoading(true, "retrieve");
    let assistantRow;
    try {
      const preparation = await snapshot.preparation;
      if (!preparation || preparation.error) throw preparation?.error || new QueryUiError("scopeFailed");
      snapshot.body.scope_epoch = preparation.scope_epoch;
      if (snapshot.controller.signal.aborted) throw new DOMException("Stopped", "AbortError");
      ensureMessagesVisible();
      appendMessage("user", escapeHtml(q));
      assistantRow = appendMessage("assistant", "…", "is-pending");
      assistantRow._scopeEpoch = snapshot.epoch;
      setStatus("generate");
      function showStoppedAnswer(notice) {
        setAssistantBody(assistantRow, "", [], {
          ...responseMeta(snapshot.startEvent || snapshot.body), answer_kind:"cancelled", notice,
        });
      }
      function finish(data) {
        if (currentRequest !== snapshot) return;
        const sourceDeleted = snapshot.cancelReason || snapshot.document_ids.some(id => deletedIds.has(id));
        if (sourceDeleted && data.answer_kind !== "cancelled") {
          showStoppedAnswer(new QueryUiError(snapshot.cancelReason || "sourceCancelled"));
          return;
        }
        if (snapshot.epoch === scopeEpoch) showModeStatus(data.query_mode);
        setAssistantBody(assistantRow, data.answer || data.response || "",
          sourceDeleted ? [] : normalizeSources(data), responseMeta(data));
      }
      if (snapshot.body.stream) {
        await askStream(snapshot, partial => {
          const body = assistantRow.querySelector(".message-body");
          if (body && currentRequest === snapshot && !snapshot.cancelReason) {
            body.innerHTML = answerContentHtml(partial, snapshot.startEvent?.answer_language);
          }
        }, finish);
      } else { finish(await askOnce(snapshot)); }
    } catch (err) {
      if (currentRequest !== snapshot) return;
      const stopped = snapshot.controller.signal.aborted;
      const reason = stopped ? new QueryUiError(snapshot.cancelReason || "userStopped")
        : err instanceof QueryUiError ? err : new QueryUiError("queryFailed");
      if (!stopped) showOperationError(reason.key, ...reason.args);
      if (assistantRow) {
        setAssistantBody(assistantRow, "", [], {
          ...responseMeta(snapshot.startEvent || snapshot.body), answer_kind: stopped ? "cancelled" : "degraded", notice: reason,
        });
      }
    } finally {
      if (currentRequest === snapshot) {
        currentRequest = null;
        abortController = null;
        setLoading(false);
        input.value = "";
        input.focus();
        updateScopeLabel();
      }
    }
  }

  function resetChat() {
    if (currentRequest) currentRequest.controller.abort();
    currentRequest = null;
    abortController = null;
    sessionId = "s_" + Math.random().toString(36).slice(2) + Date.now().toString(36);
    try { localStorage.setItem("insur_session_id", sessionId); } catch (_) {}
    scopeEpoch += 1;
    syncScope();
    clearPdfSource();
    setLoading(false);
    clearError();
    showModeStatus();
    messagesEl.innerHTML = "";
    messagesEl.hidden = true;
    emptyChat.hidden = false;
    emptyChat.removeAttribute("aria-hidden");
    activeSources = [];
    lastStickyView = null;
    currentView = { name: null, url: null, page: null, index: null, excerpt: "" };
    hidePdfViews();
    pdfSelect.hidden = true;
    pageBadge.hidden = true;
    bindText(pdfTitle, "source");
    bindText(pdfSubtitle, "sourceHint");
    setEvidence(null);
    input.value = "";
    sendBtn.disabled = true;
    input.focus();
  }

  messagesEl.addEventListener("click", function (e) {
    const ref = e.target.closest(".cite-ref, .cite-card");
    if (!ref) return;
    e.preventDefault();
    const idx = ref.getAttribute("data-cite-index");
    const groupId =
      ref.getAttribute("data-cite-group") ||
      (ref.closest(".message") && ref.closest(".message").dataset.citeGroup);
    const row = ref.closest(".message");
    if (row?.classList.contains("is-pending")) return;
    const sources = (row && row._sources) || activeSources;
    activateCitation(idx, sources, groupId);
  });

  pdfSelect.addEventListener("change", function () {
    const hit = pdfs.find(p => p.document_id === Number(pdfSelect.value));
    if (!hit) return;
    const match = activeSources.find(src => Number(src.document_id) === hit.document_id);
    openCitedPdf(hit.name, (match && match.page_number) || 1, match || {document_id:hit.document_id, document_name:hit.name}, 1, {});
  });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    handleAsk(input.value);
  });

  input.addEventListener("input", function () {
    updateScopeLabel();
  });

  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (String(input.value || "").trim()) handleAsk(input.value);
    }
  });

  resetBtn.addEventListener("click", function (e) {
    e.preventDefault();
    resetChat();
  });

  stopBtn.addEventListener("click", function (e) {
    e.preventDefault();
    if (abortController) abortController.abort();
  });

  if (debugToggle) {
    debugToggle.addEventListener("click", function (e) {
      e.preventDefault();
      debugMode = !debugMode;
      debugToggle.classList.toggle("is-active", debugMode);
      bindText(debugToggle, debugMode ? "debugOn" : "debug");
      // Re-render last assistant bodies if any
      document.querySelectorAll(".message.is-assistant").forEach(function (row) {
        if (row._answerText != null) {
          setAssistantBody(row, row._answerText, row._sources || [], row._meta || {});
        }
      });
    });
  }

  document.querySelectorAll(".prompt-chip").forEach(function (btn) {
    btn.addEventListener("click", function () {
      input.value = btn.querySelector(".chip-q").textContent;
      updateScopeLabel();
      input.focus();
    });
  });

  (function setupResize() {
    let dragging = false;
    resizeHandle.addEventListener("mousedown", function (e) {
      e.preventDefault();
      dragging = true;
      document.body.style.cursor =
        window.innerWidth <= 860 ? "row-resize" : "col-resize";
      document.body.style.userSelect = "none";
    });
    window.addEventListener("mouseup", function () {
      if (!dragging) return;
      dragging = false;
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    });
    window.addEventListener("mousemove", function (e) {
      if (!dragging) return;
      const rect = panelGroup.getBoundingClientRect();
      const isVertical = window.innerWidth <= 860;
      if (isVertical) {
        const y = e.clientY - rect.top;
        const ratio = Math.min(0.78, Math.max(0.22, y / rect.height));
        pdfPanel.style.flex = "0 0 " + ratio * 100 + "%";
        aiPanel.style.flex = "0 0 " + (1 - ratio) * 100 + "%";
      } else {
        const x = e.clientX - rect.left;
        const ratio = Math.min(0.72, Math.max(0.28, x / rect.width));
        pdfPanel.style.flex = "0 0 " + ratio * 100 + "%";
        aiPanel.style.flex = "1 1 " + (1 - ratio) * 100 + "%";
      }
    });
  })();

  pollLibrary();
  loadHealth();
  sendBtn.disabled = true;
})();
