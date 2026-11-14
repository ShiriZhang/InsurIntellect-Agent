# PDF table-decoration false positive

## Reproduction and minimisation

The real whole-document loop failed before the fix with
`PDFQualityError: unreadable_pages: pages 1,5,6,7` for en-medical, and pages
1,14,15,62,65,71 for en-critical-illness. The original source files were not edited.
A read-only proxy reduced en-medical page 1 to 20 drawing records that still failed;
removing any remaining record made the page pass. Removing all drawings passed.
This isolates the count/area rule rather than text corruption or raster images.

Portable regression command:
`python -m pytest tests/test_pdf_quality.py -k text_tables -q`
Before fixing: **3 failed** (rules, short headings, heading plus corner joins).

## Ranked hypotheses and probes

1. Filled table rules/backgrounds were counted as unreadable text outlines. Prediction:
   separating supported decorations resolves rejection without removing source text.
2. Some page text really consisted of unextractable outlines. Prediction: render shows
   substantive clauses absent from extracted text.
3. The block-level coverage test misclassified short headings. Prediction: word rectangles
   establish a genuine text layer where the 40-character heuristic cannot.

Poppler rendered and the agent visually inspected **all ten originally rejected pages**.
They contain ordinary text tables, filled rectangular rules, tiny corner joins and
short headings on dark rectangular backgrounds. The rejected paths were rectangles;
none of these pages had invalid extracted characters or a raster-scan signal. Word
geometry supports the short headings, which the existing 40-character minimum rejects.
This supports hypotheses 1 and 3; the visual check did not find missing outlined clauses.
This is a targeted page inspection, not an OCR or table-understanding guarantee.

Representative unchanged page renders:

![Medical benefits table](../screenshots/pdf-quality/medical-table.png)

![Critical illness headings and table](../screenshots/pdf-quality/critical-illness-table.png)

## Fix and limits

Keep the original raster, invalid-character, large-area and aggregate outline checks.
Before aggregating suspect small vector shapes, recognise **one simple rectangle** as
structural decoration if its narrow dimension is at most one PDF point (rule/join),
or at least half of a genuine extracted word lies in it (short heading background).
Do not exempt compound paths, arbitrary curves, shapes without such support or
large >=20% suspect regions. No source-ID exception, page skip, threshold/answer
change, model switch or OCR was introduced.

The three table regressions passed after fixing. The existing scan, mixed-scan,
garbled text and repeated vector-square body regressions still reject the source.
Added large-background-with-one-label and compound-path/text-gap rejection cases.
Related quality/ingestion/document API/corpus/dataset regression: **101 passed**
before adding the final compound-path case. Final focused result: **24 passed**.
Ruff critical checks and `git diff --check` also passed.
Both original PDFs now pass whole-document checks, preserving 14/14 and 75/75 pages
and respectively 37,209 and 167,202 extracted characters (independent reviewer check).
The six pinned sources and all 32 annotated facts' page anchors also passed
`scripts.check_qa_dataset --pdf-dir data/acceptance/official-v1` with unchanged hashes.
This fixes parser eligibility only; real QA quality/browser/capacity acceptance is separate.

Independent sub-agent reproduced the issue, checked the fix and suggested restricting
exemptions to a single rectangle rather than compound paths. Applied that restriction
and added a negative regression for text lying only in a compound path's empty gap.
No production debug logging was introduced. Throwaway probes and renders are in
`temp/`; the portable regressions above remain in the test suite.

Final independent re-review: **passed, no blocking issues** after the single-rectangle
restriction and compound-path regression.

## Final verification

Final full isolated offline regression: **501 passed**, 4826 deprecation warnings,
182.93 seconds. The earlier concurrent verification had 500 passed plus one Chroma
segment-reader disk error; the failing test passed in isolation, then this full fresh
run passed. The cause of that transient Chroma failure was not established and it was
not silently omitted from results. The latest-worktree lightweight Docker build and
network-none liveness (200) / readiness (503) checks passed; the container was removed.

The fixed parser also allowed all six formal documents to finish actual BGE-M3 CPU
ingestion. Resumed actual QA then exposed separate budget/API availability failures;
see [batch status](batch-10-status.md). That does not negate parser correctness, and
no real-QA/browser/capacity task has been marked complete or committed as passing.
