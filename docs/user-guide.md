# Using the document library

[中文](user-guide.zh-CN.md) · [API contract](document-query-api.md)

## Prepare and start

1. Install the full Python dependencies from `requirements.txt`. Copy `.env.example`
   to `.env` and configure `LOCAL_EMBEDDING_MODEL`, a fixed
   `LOCAL_EMBEDDING_REVISION`, and `LOCAL_EMBEDDING_CACHE_DIR`. Configure generation
   independently with `GENERATION_API_BASE_URL`, `GENERATION_API_KEY`, and
   `GENERATION_MODEL`. Never put credentials in a PDF or the browser.
2. Run `python -m scripts.prepare_models --download` once to download/cache public
   model assets. Subsequent runs use that cache locally; `python -m
   scripts.prepare_models` checks the local path without downloading. See the
   [model preparation guide](model-configuration.md) for CPU/GPU dependencies and
   diagnostics. `auto` prefers a usable GPU; memory pressure lowers batch size and
   can fall back to the same model on CPU. CPU may be slower; no timing guarantee
   is implied. A missing model never silently switches to hash or a remote model.
3. Start `python -m uvicorn app.main:app --host 127.0.0.1 --port 8766`, then open
   [the local app](http://127.0.0.1:8766/). Application liveness alone does not prove
   the local model, index and generation API are all ready. Use the full Python
   runtime for this workflow; deployment profiles are documented separately.

Document parsing, embeddings, PDFs, SQLite, vectors and keyword retrieval stay on
the local machine. Model downloads contain no document text or questions. Only
the question, necessary same-scope intent context and selected evidence are sent
to the configured generation API; the whole PDF is not uploaded there.

## Choose the interface language

The first visit uses **English**, regardless of your browser's language. Use the
language menu at the top right to switch to **中文** or back to **English**. The
same browser remembers your last choice. You can switch during an answer while
keeping your draft, selection, open PDF page, and current request.

Switching the interface updates buttons, status messages, and citation labels.
Each answer uses the language requested in the question or follows the question’s
main language. If that language is unclear, the answer uses Chinese. Existing
questions and answers, filenames, PDF content, and excerpts keep their original languages.

## Empty library to a cited answer

1. In the left-hand document library, click **Upload PDF** to select one or more
   text PDFs. The same button reads **上传 PDF** in the Chinese interface. Each file
   is submitted separately and can queue while another file is indexing. The
   default size limit is 20 MiB per file, displayed by the page and configurable. The
   200-page maximum is a hard limit. Scanned/mixed scanned or unreadable PDFs fail
   as a whole, with reason and affected pages; OCR is not provided. Blank pages
   preserve original page numbers.
2. Wait for **Ready**, then explicitly check the documents to use. The initial
   selection is empty. A new ready document does not join the selection. Refresh
   restores only still-ready saved IDs; **Clear selection** stays empty, including after
   refresh, and blocks submission. More than 50 retained documents shows a design
   capacity warning and still allows uploads.
3. Ask in the message box or click an example to fill it, edit as needed, and
   click **Send**. To request an answer language, say so in the question, such as
   `What is the waiting period? Please answer in Chinese.` Streaming is on by default.
4. The page shows the detected mode. **Standard Q&A** finds relevant clauses
   across the selected documents. To check documents individually, ask `Compare the
   waiting periods of these policies`. **Compare documents** supports up to five
   documents and indicates which ones lack supporting evidence. Standard Q&A can
   use more than five. If asked to clarify, name the document you mean or explicitly
   ask for a comparison in the message box.
5. Click a numbered citation to open the original page for its document ID. This
   lets you distinguish documents with the same filename. The PDF preview has its
   own dropdown and leaves the query selection intact.

## Follow-ups and cancellation

Keep selection unchanged for a follow-up such as `What about accidents?`. Each
turn retrieves fresh evidence; an old assistant answer is not a fact source.
Changing selection resets the active context, even if you change back before
asking. The server records a new scope epoch. A question already in progress
keeps its submitted scope and its resolved language and mode. Its result belongs
to that scope. **Reset** starts a new conversation while keeping the document selection.
**Stop** ends the current request and marks partial output as incomplete.

## Delete and retained history

Click **Delete** next to the document ID and name, then confirm. The document leaves
the query selection immediately, and related streaming answers stop. While cleanup is
running, the left-hand library shows the document and its current stage. If cleanup
fails, the row shows the reason and **Retry deletion**. Once cleanup completes, the
document row disappears automatically and stays out of the list after a page reload.
Deletion clears the managed original, extracted text, vectors, keyword/source
snapshots, old/temporary copies, historical citation excerpts and related context.
Old citation cards show **Source deleted** without an excerpt or working file link.
Existing answer bodies are retained and may contain earlier quoted words/numbers;
they do not become evidence for follow-ups. External input files, personal backups
and provider-side copies are outside this local erasure boundary. Re-uploading
the same bytes after completed deletion creates a new ID and does not revive old
citations. Keep deletion tombstones when restoring a database or rolling back.

The [batch 8 operation record](reviews/batch-8-operation.md) uses an isolated empty
library, a public synthetic PDF, a real local model and the actual generation API.
Its single successful walkthrough does not replace the separate real-document
quality and capacity acceptance planned in batch 10.
