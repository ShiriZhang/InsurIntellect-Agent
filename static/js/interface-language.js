(function () {
  "use strict";

  const storageKey = "insur_ui_language";
  const root = document.documentElement;
  const messages = {
    interfaceLanguage: { en: "Interface language", "zh-CN": "界面语言" },
    title: { en: "InsurIntellect · Policy Clause Q&A", "zh-CN": "InsurIntellect · 条款引用问答" },
    home: { en: "Home", "zh-CN": "首页" },
    tagline: { en: "Policy PDFs · Cited Q&A", "zh-CN": "条款 PDF · 引用问答" },
    checking: { en: "Checking service", "zh-CN": "检查服务中" },
    healthy: { en: "Service online", "zh-CN": "服务正常" },
    offline: { en: "Offline", "zh-CN": "离线" },
    healthDegraded: { en: "Service not fully ready", "zh-CN": "部分服务未就绪" },
    healthUnknown: { en: "Service status unavailable", "zh-CN": "无法获取服务状态" },
    "processing.pending": { en: "Pending", "zh-CN": "待处理" },
    "processing.queued": { en: "Queued", "zh-CN": "排队中" },
    "processing.parsing": { en: "Parsing", "zh-CN": "解析中" },
    "processing.indexing": { en: "Indexing", "zh-CN": "索引中" },
    "processing.ready": { en: "Ready", "zh-CN": "可提问" },
    "processing.failed": { en: "Processing failed", "zh-CN": "处理失败" },
    processingUnknown: { en: "Status unavailable", "zh-CN": "状态未知" },
    "deletion.invalidate": { en: "Cancelling related work", "zh-CN": "取消相关工作" },
    "deletion.indexes": { en: "Cleaning up search indexes", "zh-CN": "清理检索索引" },
    "deletion.original": { en: "Removing the original file", "zh-CN": "清理原文件" },
    "deletion.history": { en: "Removing historical excerpts", "zh-CN": "清理历史摘录" },
    "deletion.chunks": { en: "Removing extracted text", "zh-CN": "清理正文片段" },
    "deletion.complete": { en: "Checking cleanup", "zh-CN": "完成检查" },
    deletionWaiting: { en: "Waiting for cleanup", "zh-CN": "等待清理" },
    sourceDeleted: { en: "Source deleted", "zh-CN": "来源已删除" },
    roleUser: { en: "You", "zh-CN": "你" },
    roleAssistant: { en: "Assistant", "zh-CN": "助手" },
    retrieving: { en: "Retrieving evidence", "zh-CN": "正在检索依据" },
    "mode.auto": { en: "Auto-detect", "zh-CN": "自动识别" },
    "mode.qa": { en: "Standard Q&A", "zh-CN": "普通问答" },
    "mode.compare": { en: "Compare documents", "zh-CN": "逐文档比较" },
    "mode.clarification": { en: "Clarification needed", "zh-CN": "需要澄清" },
    modeUnknown: { en: "Unknown mode", "zh-CN": "未知方式" },
    "answer.auto": { en: "Follow question", "zh-CN": "跟随问题" },
    "answer.zh": { en: "Chinese", "zh-CN": "中文" },
    "answer.en": { en: "English", "zh-CN": "英文" },
    answerUnknown: { en: "Unknown answer language", "zh-CN": "未知回答语言" },
    "result.refusal": { en: "Insufficient evidence", "zh-CN": "拒答 / 无充分依据" },
    "result.insufficient_evidence": { en: "Insufficient evidence", "zh-CN": "拒答 / 无充分依据" },
    "result.advice": { en: "Not insurance advice", "zh-CN": "边界 / 不构成建议" },
    "result.llm_unavailable": { en: "LLM unavailable · search only", "zh-CN": "LLM 不可用 · 仅检索" },
    "result.degraded": { en: "Incomplete answer", "zh-CN": "未完成" },
    "result.cancelled": { en: "Cancelled · partial output is incomplete", "zh-CN": "已取消 · 部分输出不是完整答案" },
    "result.timeout": { en: "Timed out · answer incomplete", "zh-CN": "超时 · 回答未完成" },
    "result.clarification": { en: "Clarify your question or change the query mode", "zh-CN": "请澄清或修改问答方式" },
    "result.local_unavailable": { en: "Local model or index unavailable", "zh-CN": "本地模型 / 索引不可用" },
    sourceDeletedExcerpt: { en: "Source deleted · original excerpt unavailable", "zh-CN": "来源已删除 · 原文摘录不可用" },
    debugSummary: { en: "Debug · chunk IDs and scores", "zh-CN": "调试 · 片段编号与分数" },
    debugResult: { en: kind => `Result: ${kind}`, "zh-CN": kind => `结果：${kind}` },
    debugChunk: { en: "Chunk ID", "zh-CN": "片段编号" },
    debugScore: { en: "Score", "zh-CN": "分数" },
    debugDocument: { en: "Document", "zh-CN": "文档" },
    debugPage: { en: "Page", "zh-CN": "页码" },
    debugEmpty: { en: "No chunks", "zh-CN": "无片段" },
    scopeFailed: { en: "Could not prepare the document selection. Refresh the library and try again.", "zh-CN": "范围准备失败，请刷新文档库重试。" },
    questionRequired: { en: "Enter a question.", "zh-CN": "请输入问题。" },
    questionTooLong: {
      en: limit => `The question exceeds ${limit.toLocaleString("en-US")} characters. Shorten it and try again.`,
      "zh-CN": limit => `问题长度不能超过 ${limit} 个字符，请缩短后重试。`,
    },
    queryFailed: { en: "The request did not finish. Try again.", "zh-CN": "请求未完成，请重试。" },
    streamUnavailable: { en: "This browser cannot read the answer stream. Turn off streaming and try again.", "zh-CN": "浏览器无法读取答案流，请关闭流式后重试。" },
    streamInterrupted: { en: "The answer stream was interrupted. Partial output is incomplete.", "zh-CN": "答案流异常中止，部分输出不是完整答案。" },
    streamIncomplete: { en: "The answer stream ended early. Partial output is incomplete.", "zh-CN": "答案流提前结束，部分输出不是完整答案。" },
    sourceCancelled: { en: "The source was deleted and the answer stopped. Partial output is incomplete.", "zh-CN": "来源删除，回答已中止；部分输出不是完整答案。" },
    userStopped: { en: "Generation stopped. The answer is incomplete.", "zh-CN": "已停止，回答未完成。" },
    invalidScope: {
      en: ids => `The document selection is no longer available${ids.length ? ` (${ids.map(id => "#" + id).join(", ")})` : ""}. Refresh the library and try again.`,
      "zh-CN": ids => `部分所选文档不可用${ids.length ? `（${ids.map(id => "#" + id).join("、")}）` : ""}，请刷新文档库重试。`,
    },
    compareLimit: { en: n => `Select no more than ${n} documents to compare.`, "zh-CN": n => `最多比较 ${n} 份文档，请缩小范围。` },
    scopeSelected: { en: ids => `Scope: ${ids.map(id => "#" + id).join(", ")} (${text("documentCount", ids.length)})`, "zh-CN": ids => `本次范围：${ids.map(id => "#" + id).join("、")}（${ids.length} 份）` },
    modeSelected: { en: key => `Current mode: ${text(key)}`, "zh-CN": key => `当前方式：${text(key)}` },
    modeUsed: { en: key => `Mode used: ${text(key)}`, "zh-CN": key => `本次方式：${text(key)}` },
    citationOpen: { en: n => `Open citation [${n}]`, "zh-CN": n => `打开引用 [${n}]` },
    citationHeading: { en: n => `Sources · ${n} · Select a citation to open the original`, "zh-CN": n => `来源 · ${n} · 点击打开左侧原文` },
    messageProvenance: {
      en: (ids, mode, answer, epoch) => `Scope: ${ids.join(", ")} · ${text(mode)} · ${text(answer)} · epoch ${epoch}`,
      "zh-CN": (ids, mode, answer, epoch) => `范围：${ids.join("、")} · ${text(mode)} · ${text(answer)} · 范围版本 ${epoch}`,
    },
    preview: { en: "Preview", "zh-CN": "预览" },
    deleteDocument: { en: "Delete", "zh-CN": "删除" },
    retryDeletion: { en: "Retry deletion", "zh-CN": "重试删除" },
    "failure.file_too_large": { en: "File exceeds the upload size limit.", "zh-CN": "超过文件大小限制。" },
    "failure.not_pdf": { en: "The file is not a valid PDF.", "zh-CN": "文件不是有效 PDF。" },
    "failure.damaged_pdf": { en: "The PDF is damaged or unreadable.", "zh-CN": "PDF 损坏或无法读取。" },
    "failure.encrypted_pdf": { en: "Encrypted PDFs are unsupported.", "zh-CN": "暂不支持加密 PDF。" },
    "failure.empty_pdf": { en: "The PDF has no pages.", "zh-CN": "PDF 没有页面。" },
    "failure.no_readable_text": { en: "No readable text was found.", "zh-CN": "未找到可读取文字。" },
    "failure.unreadable_pages": { en: "The file contains scanned or unreadable pages and was rejected.", "zh-CN": "含扫描或不可读内容，整份拒收。" },
    "failure.local_embedding_unavailable": { en: "The local model is not ready. Set it up and upload again.", "zh-CN": "本地模型未就绪，请准备模型后重传。" },
    "failure.input_budget_exceeded": { en: "An excerpt exceeds the processing limit.", "zh-CN": "正文片段超出安全处理预算。" },
    "failure.index_publication_failed": { en: "Index publication failed. Check the service and upload again.", "zh-CN": "索引发布失败，请检查服务后重传。" },
    "failure.original_hash_mismatch": { en: "The original file failed its integrity check. Upload it again.", "zh-CN": "原文件完整性检查失败，请重新上传。" },
    "failure.cancelled": { en: "Processing was cancelled.", "zh-CN": "处理已取消。" },
    processingFailed: { en: "Processing failed. Check the file or service and try again.", "zh-CN": "处理失败，请检查文件或服务后重试。" },
    "cleanup.index_readers_or_cleanup_pending": { en: "Waiting for index readers to finish", "zh-CN": "等待索引读取释放" },
    "cleanup.source_readers_still_releasing": { en: "Waiting for source readers to finish", "zh-CN": "等待原文读取释放" },
    "cleanup.native_ingestion_still_releasing_source": { en: "Waiting for local processing to release the source", "zh-CN": "等待本地处理释放原文" },
    "cleanup.OSError": { en: "File cleanup failed. Retry the deletion.", "zh-CN": "文件清理失败，请重试。" },
    "cleanup.PermissionError": { en: "File access is blocked. Close external viewers and retry.", "zh-CN": "文件被占用或权限不足，请关闭外部阅读器后重试。" },
    "cleanup.RuntimeError": { en: "Check storage settings and paths, then retry.", "zh-CN": "请检查存储配置和文件路径后重试。" },
    cleanupUnknown: { en: "Retry or check the service logs.", "zh-CN": "请重试或检查服务记录。" },
    libraryFailed: { en: "Could not load the document library.", "zh-CN": "无法加载文档库。" },
    uploadFailed: { en: "Upload failed. Try again.", "zh-CN": "上传失败，请重试。" },
    uploadType: { en: "Only PDF files can be uploaded.", "zh-CN": "仅支持上传 PDF 文件。" },
    uploadName: { en: "The filename is invalid.", "zh-CN": "文件名无效。" },
    uploadInactive: { en: "This source is inactive or being deleted.", "zh-CN": "此来源不可用或正在删除。" },
    deleteFailed: { en: "Deletion failed. Try again.", "zh-CN": "删除失败，请重试。" },
    deleteMissing: { en: "The document is no longer available.", "zh-CN": "该文档已不可用。" },
    sourceUnavailable: { en: "Source deleted or unavailable", "zh-CN": "来源已删除或不可用" },
    sourceNotFound: { en: "No matching PDF could be opened", "zh-CN": "暂未匹配到可打开的条款 PDF" },
    sourceOriginal: { en: "Original policy text cited in the answer", "zh-CN": "答案引用的条款原文" },
    sourceRetained: { en: "Showing the previous citation. This answer has no new citations.", "zh-CN": "沿用上一轮引用（本轮无新引用）" },
    sourceNone: { en: "No citations are available for this answer", "zh-CN": "本次回答没有可用引用" },
    sourceUnknown: { en: "Unknown document", "zh-CN": "未知文档" },
    excerptMissing: { en: "No excerpt available", "zh-CN": "无摘录" },
    excerptUnmatched: { en: "The excerpt could not be matched on this page. The original page is shown.", "zh-CN": "无法在本页精确匹配摘录，仍可查看原页。" },
    pdfFallback: { en: "Showing the original PDF in the browser viewer.", "zh-CN": "正在使用浏览器查看器打开原 PDF。" },
    capacityWarning: { en: n => `The library exceeds its design capacity of ${n} documents. Uploads are still allowed.`, "zh-CN": n => `超过 ${n} 份设计规模，仍可继续上传。` },
    deleting: { en: stage => `Deleting · ${stage}`, "zh-CN": stage => `删除中 · ${stage}` },
    pageCount: { en: n => `${n} ${n === 1 ? "page" : "pages"}`, "zh-CN": n => `${n} 页` },
    "failure.page_limit_exceeded": { en: n => `The PDF exceeds the ${n}-page limit and was rejected.`, "zh-CN": n => `超过 ${n} 页上限，整份文件未入库。` },
    failedPages: { en: pages => `Unreadable pages: ${pages.join(", ")}`, "zh-CN": pages => `失败页：${pages.join("、")}` },
    cleanupFailed: { en: reason => `Cleanup incomplete: ${reason}`, "zh-CN": reason => `清理未完成：${reason}` },
    confirmDeletion: {
      en: (id, name) => `Delete #${id} “${name}”? The original PDF and cited excerpts will be removed. Existing answers will be kept.`,
      "zh-CN": (id, name) => `删除 #${id}「${name}」？将清除原文件与引用摘录，保留已有答案正文。`,
    },
    uploadProgress: { en: name => `Uploading: ${name}`, "zh-CN": name => `上传中：${name}` },
    uploadDuplicate: { en: id => `Already in the library · #${id}`, "zh-CN": id => `已存在 · #${id}` },
    uploadAccepted: { en: id => `Accepted for processing · #${id}`, "zh-CN": id => `已接收，后台处理中 · #${id}` },
    uploadSize: { en: bytes => `File exceeds the ${formatUploadLimit(bytes)} upload limit.`, "zh-CN": bytes => `超过 ${formatUploadLimit(bytes)} 的上传大小限制。` },
    fileResult: { en: (name, key, args) => `${name}: ${text(key, ...args)}`, "zh-CN": (name, key, args) => `${name}：${text(key, ...args)}` },
    operationError: { en: (key, args) => `Error: ${text(key, ...args)}`, "zh-CN": (key, args) => `错误：${text(key, ...args)}` },
    sourcePage: { en: n => `Cited page ${n}`, "zh-CN": n => `已定位到第 ${n} 页` },
    pageReference: { en: n => `p.${n}`, "zh-CN": n => `第 ${n} 页` },
    evidenceReference: { en: formatEvidenceReference, "zh-CN": formatEvidenceReference },
    embeddingProvider: { en: value => `Embedding: ${value}`, "zh-CN": value => `嵌入模型：${value}` },
    embedding: { en: "Embedding model", "zh-CN": "嵌入模型" },
    source: { en: "Cited source", "zh-CN": "引用原文" },
    sourceHint: { en: "The cited policy PDF opens after you ask a question", "zh-CN": "提问后自动打开答案引用的条款 PDF" },
    selectSource: { en: "Select cited document", "zh-CN": "切换引用文档" },
    noSource: { en: "No cited document", "zh-CN": "暂无引用文档" },
    library: { en: "Document library · Select documents to ask about", "zh-CN": "文档库 · 选择本次问答范围" },
    upload: { en: "Upload PDF", "zh-CN": "上传 PDF" },
    clear: { en: "Clear selection", "zh-CN": "清空选择" },
    limits: { en: "Up to 200 pages per file. Text-based PDFs only. Select new documents when ready.", "zh-CN": "每份最多 200 页；仅支持文字 PDF。新文档就绪后需手动勾选。" },
    loadedLimits: {
      en: (pages, bytes) => `Up to ${pages} pages and ${formatUploadLimit(bytes)} per file. Text-based PDFs only. Files with unreadable scanned pages are rejected.`,
      "zh-CN": (pages, bytes) => `每份最多 ${pages} 页、${formatUploadLimit(bytes)}；仅支持文字 PDF，扫描/混合扫描整份拒收。`,
    },
    documentNotice: { en: "Select new documents when ready. Previewing citations keeps your selection.", "zh-CN": "新文档就绪后需手动勾选；引用预览不会改变问答范围。" },
    documentCount: {
      en: count => `${count} ${count === 1 ? "document" : "documents"}`,
      "zh-CN": count => `${count} 份文档`,
    },
    loadingLibrary: { en: "Loading document library…", "zh-CN": "正在读取文档库…" },
    emptyLibrary: { en: "The document library is empty. Upload a text-based PDF and select it when ready.", "zh-CN": "文档库为空。上传文字 PDF 后，等待可提问并手动勾选。" },
    evidence: { en: "Current evidence", "zh-CN": "当前证据" },
    waitingSource: { en: "Waiting for citations", "zh-CN": "等待引用" },
    waitingHint: { en: "After you ask a question, the cited policy PDF opens here and highlights the excerpt.", "zh-CN": "在右侧提问后，这里会打开答案所依据的条款 PDF，并高亮当前引用摘录。" },
    citedPdf: { en: "Cited PDF", "zh-CN": "引用 PDF" },
    resize: { en: "Drag to resize the panels", "zh-CN": "拖动调整面板大小" },
    qa: { en: "Policy Q&A", "zh-CN": "条款问答" },
    qaHint: { en: "Answers cite policy evidence. Select a citation to see the source.", "zh-CN": "答案附有条款依据，点击引用可查看原文。" },
    stream: { en: "Stream answers", "zh-CN": "流式输出" },
    answerLanguage: { en: "Answer language", "zh-CN": "回答语言" },
    followQuestion: { en: "Follow question", "zh-CN": "跟随问题" },
    chineseAnswer: { en: "Chinese", "zh-CN": "中文" },
    englishAnswer: { en: "English", "zh-CN": "英文" },
    queryMode: { en: "Query mode", "zh-CN": "问答方式" },
    autoMode: { en: "Auto-detect", "zh-CN": "自动识别" },
    qaMode: { en: "Standard Q&A", "zh-CN": "普通问答" },
    compareMode: { en: "Compare documents (up to 5)", "zh-CN": "逐文档比较（最多 5 份）" },
    selectDocuments: {
      en: "Select at least one ready document. An empty selection won’t search the whole library.",
      "zh-CN": "请先勾选可提问文档；空选择不会查询全库。",
    },
    autoStatus: { en: "Current mode: Auto-detect", "zh-CN": "当前方式：自动识别" },
    emptyChat: { en: "Ask about your indexed insurance policies", "zh-CN": "基于已入库保险条款提问" },
    emptyChatHint: { en: "Answers show the conclusion, clause evidence, and limits. Cited PDFs open on the left.", "zh-CN": "答案分「结论 / 条款依据 / 不确定边界」；左侧自动打开被引用的 PDF。" },
    exampleWaiting: { en: "What is the waiting period?", "zh-CN": "等待期是多久？" },
    exampleExclusions: { en: "What exclusions apply?", "zh-CN": "责任免除包括哪些情形？" },
    exampleGuarantee: { en: "Does this policy guarantee my claim will be paid?", "zh-CN": "这份保单保证我一定能获赔吗？" },
    examplePolicies: { en: "Critical illness · Life insurance", "zh-CN": "重疾 · 寿险" },
    exampleBoundary: { en: "Claim guarantee", "zh-CN": "赔付保证" },
    disclaimer: {
      en: "This tool does not provide regulated insurance advice or make sales, underwriting, or claim commitments.",
      "zh-CN": "本工具不构成受监管的保险建议，也不构成销售、核保或理赔承诺。",
    },
    generating: { en: "Generating", "zh-CN": "生成中" },
    questionPlaceholder: { en: "Ask about a policy clause, e.g. What is the waiting period?", "zh-CN": "问条款问题，例如：等待期是多久？" },
    debugHint: { en: "Show chunk IDs and scores", "zh-CN": "显示片段编号和分数" },
    debug: { en: "Debug", "zh-CN": "调试" },
    debugOn: { en: "Debug on", "zh-CN": "调试开" },
    reset: { en: "Reset", "zh-CN": "重置" },
    stop: { en: "Stop", "zh-CN": "停止" },
    send: { en: "Send", "zh-CN": "发送" },
  };
  let language = "en";
  const textArguments = new WeakMap();

  try {
    if (localStorage.getItem(storageKey) === "zh-CN") language = "zh-CN";
  } catch (_) {
    // The current page can still switch languages with storage disabled.
  }

  function text(key, ...args) {
    const message = messages[key][language];
    return typeof message === "function" ? message(...args) : message;
  }

  function formatEvidenceReference(index, name, id, page) {
    return [`[${index}] ${name || text("sourceUnknown")} · #${id}`, page && text("pageReference", page)]
      .filter(Boolean).join(" · ");
  }

  function formatUploadLimit(bytes) {
    const mib = bytes / 1048576;
    if (Number.isInteger(mib)) return `${mib} MiB`;
    const kib = bytes / 1024;
    if (Number.isInteger(kib)) return `${kib} KiB`;
    return language === "en" ? `${bytes} bytes` : `${bytes} 字节`;
  }

  function keyFor(group, value, fallback) {
    if (typeof value !== "string") return fallback;
    const key = `${group}.${value}`;
    return Object.hasOwn(messages, key) ? key : fallback;
  }

  function renderText(element) {
    element.textContent = text(element.dataset.uiText, ...argumentsFor(element));
  }

  function argumentsFor(element) {
    return textArguments.get(element) || JSON.parse(element.dataset.uiArgs || "[]");
  }

  function bindText(element, key, ...args) {
    element.dataset.uiText = key;
    textArguments.set(element, args);
    renderText(element);
  }

  function setPlainText(element, value) {
    delete element.dataset.uiText;
    textArguments.delete(element);
    element.textContent = value;
  }

  function renderDocumentLanguage() {
    root.lang = language;
    document.title = text("title");
  }

  if (language === "zh-CN") {
    renderDocumentLanguage();
    root.setAttribute("data-ui-localizing", "");
  }

  function initialize() {
    document.removeEventListener("DOMContentLoaded", initialize);
    try {
      const selector = document.getElementById("interfaceLanguage");
      function render() {
        renderDocumentLanguage();
        selector.value = language;
        selector.setAttribute("aria-label", text("interfaceLanguage"));
        document.querySelectorAll("[data-ui-text]").forEach(renderText);
        for (const attribute of ["aria-label", "title", "placeholder"]) {
          document.querySelectorAll(`[data-ui-${attribute}]`).forEach(element => {
            element.setAttribute(attribute, text(element.getAttribute(`data-ui-${attribute}`), ...argumentsFor(element)));
          });
        }
      }

      render();
      selector.addEventListener("change", () => {
        language = selector.value;
        render();
        selector.dispatchEvent(new Event("interface-language-change", { bubbles: true }));
        try {
          localStorage.setItem(storageKey, language);
        } catch (_) {
          // Keep using the current selection for this page.
        }
      });
    } finally {
      root.removeAttribute("data-ui-localizing");
    }
  }

  document.addEventListener("DOMContentLoaded", initialize);
  window.interfaceLanguage = { initialize, bindText, setPlainText, text, keyFor };
})();
