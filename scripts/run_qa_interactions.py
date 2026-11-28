"""Exercise browser QA and recovery using the real local model and generation API."""
import argparse
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import time

from playwright.sync_api import Error, sync_playwright
from sqlalchemy import select as sql_select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.database_models import QueryHistory
from app.services.index_request_view import IndexRequestView
from app.services.llm_service import LLMService
from app.services.scoped_query import ScopedQueryProcessor
from scripts.run_qa_capacity import pdf


@contextmanager
def controlled_missing_evidence():
    """Hide one document's real search result only in the designated comparison."""
    original = IndexRequestView.search

    def search(self, question, vector, **kwargs):
        chunks = original(self, question, vector, **kwargs)
        if kwargs.get("per_document"):
            return [chunk for chunk in chunks if chunk["document_id"] != self.document_ids[-1]]
        return chunks

    IndexRequestView.search = search
    try:
        yield
    finally:
        IndexRequestView.search = original


def select(page, document_ids):
    for box in page.locator(".document-check:not(:disabled)").all():
        box.set_checked(int(box.get_attribute("data-id")) in document_ids)


def read_answer(response, stream):
    assert response.ok, response.status
    if not stream:
        return response.json()
    events = [json.loads(line[5:]) for line in response.text().splitlines() if line.startswith("data:")]
    terminal = [event for event in events if event["type"] == "end"]
    assert len(terminal) == 1
    return terminal[0]


def ask(page, question, stream):
    page.locator("#streamToggle").set_checked(stream)
    page.fill("#messageInput", question)
    with page.expect_response(lambda response: response.url.endswith("/api/v1/queries/ask"), timeout=240000) as pending:
        page.click("#sendBtn")
    result = read_answer(pending.value, stream)
    cited = [int(number) for number in re.findall(r"\[(\d+)\]", result["answer"])]
    assert all(1 <= number <= len(result["retrieved_chunks"]) for number in cited)
    if result["answer_kind"] == "answer":
        assert cited, "answer has evidence but did not cite it"
    page.wait_for_function("document.getElementById('genPill').hidden", timeout=240000)
    return result


def history(page, url, query_id):
    response = page.request.get(f"{url}/api/v1/queries/history/{query_id}")
    assert response.ok, response.status
    return response.json()


def validate_scope(result, ids):
    assert result["document_ids"] == ids
    assert set(chunk["document_id"] for chunk in result["retrieved_chunks"]) <= set(ids)


def run_workflow(browser, root, stream, report, save):
    from ui_harness import serve_library

    path = root / ("stream" if stream else "nonstream")
    ready = threading.Event()
    closed = threading.Event()
    cancelled = threading.Event()
    started_calls = []

    class ObservedLLM(LLMService):
        async def _request(self, messages, **kwargs):
            if not getattr(self, "hold_for_deletion", False):
                return await super()._request(messages, **kwargs)
            # Begin a real streaming provider call in both transport modes.
            # Pause its delivery to make the browser deletion timing repeatable.
            upstream = await super()._request(messages, model=kwargs.get("model"), stream=True,
                                               max_tokens=kwargs.get("max_tokens"),
                                               temperature=kwargs.get("temperature"))
            started_calls.append(bool(kwargs.get("stream")))
            ready.set()
            try:
                await asyncio.sleep(120)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            finally:
                await upstream.close()
                closed.set()

        async def agenerate_stream(self, query, context_chunks, **kwargs):
            self.hold_for_deletion = "before surgery" in query
            async for part in super().agenerate_stream(query, context_chunks, **kwargs):
                yield part

        async def agenerate_response(self, query, context_chunks, **kwargs):
            self.hold_for_deletion = "before surgery" in query
            return await super().agenerate_response(query, context_chunks, **kwargs)

    processor = ScopedQueryProcessor(llm_factory=ObservedLLM)
    context = browser.new_context()
    page = context.new_page()
    page.on("dialog", lambda dialog: dialog.accept())
    rows = {}
    result = {"transport": "streaming" if stream else "non_streaming", "steps": rows}
    report["runs"].append(result)

    def record(name, value):
        rows[name] = value
        save()

    try:
        with serve_library(path, processor=processor) as (url, ingestion, deletion):
            page.goto(url)
            uploads = [{"name": f"policy-{n}.pdf", "mimeType": "application/pdf", "buffer": pdf(n, 1)}
                       for n in range(1, 7)]
            page.set_input_files("#uploadFiles", uploads)
            page.wait_for_function("document.querySelectorAll('.document-check:not(:disabled)').length===6",
                                   timeout=240000)
            ids = sorted(int(box.get_attribute("data-id")) for box in page.locator(".document-check").all())
            select(page, ids)
            page.locator("#streamToggle").set_checked(stream)
            page.fill("#messageInput", "Compare the waiting periods of these policies.")
            with page.expect_response("**/api/v1/queries/ask") as limit:
                page.click("#sendBtn")
            assert limit.value.status == 422
            assert limit.value.json()["detail"]["error"] == "comparison_limit"
            page.locator("#errPill").filter(has_text="Select no more than 5 documents").wait_for()
            page.wait_for_function("document.getElementById('genPill').hidden")
            record("six_document_limit", True)
            comparison = "Compare the waiting period of each selected policy."
            select(page, ids[:5])
            full = ask(page, comparison, stream)
            validate_scope(full, ids[:5])
            assert full["answer_kind"] == "answer"
            assert full["query_mode"] == "compare" and full["answer_language"] == "en"
            assert [r["status"] for r in full["document_coverage"]] == ["evidence"] * 5
            assert {c["document_id"] for c in full["retrieved_chunks"]} == set(ids[:5])
            assert all(str(31 + i) in full["answer"] for i in range(5))
            record("five_document_comparison", full)
            with controlled_missing_evidence():
                partial = ask(page, comparison, stream)
            validate_scope(partial, ids[:5])
            assert partial["answer_kind"] == "answer"
            assert [r["status"] for r in partial["document_coverage"]] == ["evidence"] * 4 + ["insufficient_evidence"]
            assert "insufficient evidence" in partial["answer"].lower()
            assert ids[4] not in {c["document_id"] for c in partial["retrieved_chunks"]}
            record("controlled_partial_evidence", partial)
            page.click("#resetBtn")
            select(page, ids[:1])
            prior = ask(page, "What is the waiting period?", stream)
            validate_scope(prior, ids[:1])
            assert prior["answer_kind"] == "answer" and "31" in prior["answer"]
            assert prior["query_mode"] == "qa" and prior["answer_language"] == "en"
            followup = ask(page, "What about accidents?", stream)
            validate_scope(followup, ids[:1])
            assert followup["scope_epoch"] == prior["scope_epoch"] and followup["answer_kind"] == "answer"
            assert "accident" in followup["answer"].lower()
            record("same_scope_followup", followup)
            select(page, ids[1:2])
            switched = ask(page, "What about accidents?", stream)
            validate_scope(switched, ids[1:2])
            assert switched["scope_epoch"] > prior["scope_epoch"] and switched["answer_kind"] == "clarification"
            record("scope_switch", switched)
            select(page, ids[:2])
            first_id = ids[0]
            deletion.fault = lambda stage: (_ for _ in ()).throw(OSError("test interruption")) if stage == "original" else None

            deletion_question = "Compare the waiting period before surgery."
            page.fill("#messageInput", deletion_question)
            page.click("#sendBtn")
            assert ready.wait(75), "provider did not open"
            page.locator(f'[data-delete="{first_id}"]').click()
            # The browser aborts its fetch after deletion. Verify both its
            # visible terminal and the server's persisted cancellation.
            page.wait_for_function("document.getElementById('genPill').hidden")
            terminal_body = page.locator(".message.is-assistant").last.locator(".message-notice, .answer-content")
            visible = terminal_body.inner_text()
            assert any(text in visible for text in (
                "The source was deleted and the answer stopped.",
                "The answer was cancelled or its source was deleted.",
            )), visible
            assert cancelled.wait(5) and closed.wait(5) and started_calls == [stream]
            deadline = time.monotonic() + 10
            cancelled_id = None
            while cancelled_id is None and time.monotonic() < deadline:
                with Session(ingestion.engine) as db:
                    cancelled_id = db.scalar(sql_select(QueryHistory.id).where(QueryHistory.query == deletion_question))
                if cancelled_id is None:
                    time.sleep(.1)
            assert cancelled_id is not None
            cancelled_answer = history(page, url, cancelled_id)
            assert cancelled_answer["answer_kind"] == "cancelled" and cancelled_answer["document_ids"] == ids[:2]
            assert not cancelled_answer["metadata"]["retrieved_chunks"]
            assert page.request.get(f"{url}/api/v1/documents/{first_id}/file").status == 410
            row = page.locator(f'[data-document-id="{first_id}"]')
            state = row.locator(".document-state")
            state.filter(has_text="Cleanup incomplete:").wait_for()
            record("provider_cancelled", cancelled_answer)
            result["embedding"] = ingestion.embedding.diagnostics()

        with serve_library(path) as (url, _, _):
            page.goto(url)
            page.locator(f'[data-document-id="{ids[1]}"]').wait_for()
            row.wait_for(state="detached")
            assert page.request.get(f"{url}/api/v1/documents/{first_id}").json()["deletion_status"] == "deleted"
            old = history(page, url, prior["query_id"])
            assert old["answer"] == prior["answer"]
            assert old["metadata"]["retrieved_chunks"]
            for citation in old["metadata"]["retrieved_chunks"]:
                assert citation["source_status"] == "deleted" and "content" not in citation
            assert page.request.get(f"{url}/api/v1/documents/{first_id}/file").status == 410
            select(page, ids[1:2])
            unaffected = ask(page, "What is the waiting period for this policy?", stream)
            validate_scope(unaffected, ids[1:2])
            assert unaffected["answer_kind"] == "answer" and "32" in unaffected["answer"]
            record("restart_recovery_and_unrelated_source", {"old_history": old, "new_answer": unaffected})
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    root = Path(tempfile.mkdtemp(prefix="insur-qa-interactions-"))
    report = {"status": "running", "generation_model": settings.generation_model(), "runs": []}

    def save():
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        with sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
            except Error:
                browser = playwright.chromium.launch(headless=True)
            with browser:
                for stream in (True, False):
                    run_workflow(browser, root, stream, report, save)
        report["status"] = "passed"
    except Exception as exc:
        report.update(status="failed", failure=type(exc).__name__)
        raise
    finally:
        save()


if __name__ == "__main__":
    main()
