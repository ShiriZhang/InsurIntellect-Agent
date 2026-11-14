# Batch 10 validation status — PDF fixed, real QA failed

Date: 2026-11-10. Change: add-bilingual-document-qa. Only task 10.1 is complete.
Tasks 10.2–10.4 remain unchecked. The original source blocker below was subsequently
fixed; see [visual diagnosis and regression](pdf-quality-decoration-fix.md). No batch-10 completion commit or push has been made.

## Task 10.1

- Full offline regression: **495 passed**, 4835 deprecation warnings, 199.77 seconds.
  All default database/PDF/processed/Chroma/model paths were redirected to a new
  temporary root before imports; generation credentials and auto-restart were disabled.
  Existing failure and deletion fixtures use temporary libraries. Browser regressions
  use real browser processes with explicitly substituted encoder/generator services.
- After the generation-preflight fix and added regression: model-preparation suite
  **58 passed**. These are contract tests, not real-model quality acceptance.
- `ruff check . --select E9,F63,F7,F82`: passed.
- Fresh current-worktree Docker image `insurintellect-agent:batch10` built successfully.
  Started with `--network none`, DEBUG=false, no host mounts and no credentials:
  `/api/v1/health/live` returned 200/alive, `/health/ready` returned 503/not_ready.
  The temporary container was stopped and removed.

## Real service checks

- Real cached BGE-M3 passed document/query vector preflight on CPU, batch size 32,
  dimension 1024, cosine, max input 512 tokens.
- Requested/actual revision: `5617a9f61b028005a4858fdac845db406aefb181`.
- Embedding fingerprint: `03f1923af772246be2f216f8d4b48d5954762e8d335e478340dc85fe7c1df6d5`.
- Similarity threshold remains 0.32; no acceptance-driven tuning was performed.
- Actual generation model: `openai/gpt-oss-120b`. The 8-token fixed preflight returned
  finish_reason=length and no content, consuming its budget in reasoning. A bounded
  512-token probe returned content with finish_reason=stop (36 completion tokens in
  the comparison probe). Updated LLMService.preflight to 512 and added regression.
  Its real preflight then returned available. A first diagnostic cleanup command used
  separate event loops and raised on client close; the final same-loop probe succeeded
  cleanly. This was a diagnostic command issue, not an application runtime change.
- These prove model/API availability only, not six-corpus answer correctness.

## Original blocking corpus check (subsequently fixed)

The pinned six-PDF corpus was checked read-only with the current shared whole-document
quality service. Four passed: zh-medical (10 pages), zh-critical-illness (12), zh-life (5),
en-life (4). Two were rejected:

| Source | Rejected original pages | Current error |
| --- | --- | --- |
| en-medical | 1, 5, 6, 7 | unreadable_pages |
| en-critical-illness | 1, 14, 15, 62, 65, 71 | unreadable_pages |

Independent reviewer reproduced rejection and examined text/geometry. These pages
contain 591–2826 extractable characters, no invalid characters and no raster-scan
signal. Rejection is triggered by the filled-vector heuristic (20+ shapes and >=1%
combined area), with many rectangular table headers, bars and thin borders. This is
strong evidence of decoration/table false positives, but requires visual verification
before changing the classifier; text counts alone do not establish complete readability.
The earlier corpus parse report predates this quality gate and is not current readiness.

The new `scripts.run_qa_acceptance` collects actual outputs in an isolated temporary
library, sends only questions/scopes to the app (never expected answers), and records
failure reports even when dataset/source checks fail. It does not automatically judge
semantic correctness. Its all-partitions run stopped at source validation, before any
QA ingestion or 40-positive/12-negative generation, so real-runtime flags are false in
that failed run. Partial run evidence is below; not a quality acceptance result.

## Independent review and next decision

A separate sub-agent reviewed the code and independently reproduced the corpus blocker.
It found two report issues (precheck outside reporting lifecycle and prematurely true
real-service flags); both were corrected. It found no blocker in the bounded preflight
budget fix. No page was skipped, PDF replaced, threshold weakened or task 10.2–10.4
marked passed. Browser interaction and 50-document/200-page performance acceptance
have not run; no latency, memory/GPU or quality targets are claimed.

Next: visually verify the rejected pages and correct any decoration/table misclassification
while retaining scan/outlines rejection and regression coverage, then revalidate the pinned
corpus and resume real-service QA, browser interactions and capacity measurements.


## PDF fix and first actual QA run

The source rejection above has been fixed after visual inspection, regression and
independent review; see [diagnosis](pdf-quality-decoration-fix.md). All six formal PDFs
completed real model ingestion without skipped pages or replaced sources. Ingestion
seconds in this CPU run: zh-medical 83.38, zh-critical-illness 52.68, zh-life 28.59,
en-medical 44.26, en-critical-illness 213.32, en-life 14.55. Process peak RSS was
4,869,734,400 bytes; this is a six-document run, not task 10.4 capacity acceptance.

The collector then finished all **64 requests** (12 calibration, 40 acceptance,
12 negatives) against the actual local model/API with the fixed original configuration.
[Actual requests and terminal outputs](../evaluation/runs/batch-10-first-real-run.json)
exclude token-by-token duplicates but preserve answers, citations, timing and source map;
raw streaming events remain in the local temporary run report. No reference answers
were sent to generation and no acceptance-driven tuning was performed.

All four 10-case acceptance groups produced **zero normal answer terminals**:

| Group | clarification | llm_unavailable | answer |
| --- | ---: | ---: | ---: |
| zh-to-zh | 8 | 2 | 0 |
| zh-to-en | 0 | 10 | 0 |
| en-to-zh | 5 | 5 | 0 |
| en-to-en | 0 | 10 | 0 |

This decisively **fails 10.2**, regardless of semantic scoring, since no group can reach
9/10 complete answers. Budget terminals explicitly ask to narrow scope; logs also show
generation `rate_limit` retries. This does not prove that every unavailable response
had the same cause. The full run has 6 answer, 21 clarification, 31 llm_unavailable,
4 advice and 2 refusal terminals across all partitions; the 6 answers are not the 40
acceptance positives and are not presented as acceptance successes. Negative semantic
correctness and critical-fact error rates have not been certified. Tasks 10.3–10.4
remain unexecuted, and no batch completion commit/push has been made.

The acceptance set is now exposed. Before tuning against observed acceptance failures,
follow the dataset's independent-set rule: record any changes and prepare an unused
acceptance set if changes use these answers. Further work needs to address evidence
context sizing and generation availability, rather than weakening the PDF gate.


## Final PDF-fix regression verification

After the PDF fix: **501 passed** in the full isolated offline suite, 182.93 seconds,
4826 deprecation warnings. A preceding run had 500 passed and a Chroma segment-reader
`Nothing found on disk` failure; that case passed alone and the full fresh run above
passed. It is recorded as a transient failure of unknown cause, not as a skipped test.
The final current-worktree Docker image `insurintellect-agent:pdf-fix` built and passed
network-none liveness 200 and readiness 503 checks; its temporary container was removed.
Ruff critical rules, OpenSpec strict validation and diff whitespace checks passed.
The PDF diagnosis/fix received independent re-review with no remaining blockers.
Task 10.1 remains complete; overall progress remains **40/43**. Tasks 10.2–10.4 are
not complete and the user-authorized batch-completion commit/push condition is unmet.


## DeepSeek 与百万预算的后续诊断

用户已切换 deepseek-flash，本地上下文已按要求设为1,000,000；40题重放无预算澄清或已观测的限流，但15题正常stop、8题正文截断、17题空正文。已定位剩余1000输出预算问题，未把23个answer终态都算完整回答。详见[新诊断](deepseek-runtime-diagnosis.md)。此为暴露题故障重放，不改变10.2–10.4未完成状态。


## 384K输出预算后续运行诊断

按用户要求将输出上限改为393216，上下文保持1000000。原40题重放全部有正文并stop结束，严格运行检查通过；无已观察预算拦截、空正文、截断、限流、熔断或超时。见[本次诊断](deepseek-384k-diagnosis.md)。这不是新独立质量验收，10.2–10.4仍未完成。


## 第10批再次重启的质量核查

40个stop输出已开始对照答案完整性核查。中问英文条款组（zh-to-en）10题全部缺少直接提问的必要信息，独立子智能体从原PDF核实答案确实存在，故质量门槛未通过。见[质量审查记录](batch-10-quality-review.md)。本轮不是新的独立验收，10.2–10.4仍未完成，未commit/push。

## 跨语言检索与原文完整性修复

原10题缺据复现现已全部通过，页脚/产品名噪声及相邻、跨页条件缺失已修复；518项回归和静态检查通过。实际DeepSeek重答10题全部正常stop，独立审查87条引用均对应原PDF页，主要必答点恢复。生成答案仍有附带条件遗漏和一处除外责任翻译不严谨，因此不能称零关键错误或整批质量验收通过。详见[本轮修复及限制](cross-language-evidence-fix.md)。10.2–10.4仍未勾选，未commit/push。

## 当前第 10 批复验

- **10.1 已完成。** 本轮全套 528 项通过，Ruff 指定规则及 OpenSpec strict 检查通过。当前应用镜像在 `--network none` 下返回 liveness 200、readiness 503。另验证了题集检查脚本的 36 项测试。
- **10.2 未通过。** 冻结 `bilingual-qa-v2.json` 后使用六份哈希匹配的官方条款、真实 BGE-M3 及 DeepSeek 完成 40 个正例和 12 个负例。原始入库尝试中临时 worker 遇到 `OperationalError`，因此验收复用了先前已确认 ready 的隔离库。报告写入中断后，同一题集及模型指纹续跑最后两题。462 条返回摘录均可在标注 PDF 页找到且未越过文档范围，引用号码未越界。这项检查不替代语义核对。
- **10.2 的明确失败。** 负例只有 5/12 正确走 advice 并清空引用。3 道个人保单信息、3 道离题及 1 道投保金额建议均作为普通答案返回并带引用。正例至少有两个证据不足，分别是英文问中文重疾险默认受益人、中文问英文医疗险其他来源费用补偿。另有英文宣告死亡答案将“知情后 30 日”扩写为也可从重新出现时起算，原文以知道为起点。四组完整语义分数仍未认证，负例已足以判定本轮未通过。
- **10.3 已完成。** 浏览器用真实模型/API，对流式和非流式分别验证五文档比较、限制第六份、可控部分缺据、同范围追问、切换范围、删除取消、历史摘录清理和重启恢复。取消测试在真实流打开后暂停交付，故障后的删除从同一隔离库恢复。日志曾记录 SQLite worker 错误和 API 客户端关闭时的 event-loop 警告，报告以页面、真实上游关闭和持久化历史逐项核对。
- **10.4 已完成。** 实测容量、页数边界、耗时与失败情况，有观测支持的热态等待目标已记录。全选 50 份的普通问答 3/3 超时。

本轮实测见[独立题集输出](../evaluation/runs/batch-10-holdout-run.json)、[负例判分](../evaluation/runs/batch-10-holdout-negative-review.json)、[首次浏览器交互](../evaluation/runs/batch-10-interactions.json)和[容量实测](batch-10-capacity.md)。验收采集记录了应用 SSE 事件和终态，尚未逐题记录上游的 `finish_reason`。

独立代码审查确认 10.2 的负例及关键期限问题，并在首次浏览器记录中发现单引文回答提到不存在的编号。生成提示现要求只使用实际提供的编号，流式和非流式都检查了已知的越界格式。正文引用存在且编号有效仍不能证明每个事实都由相应摘录支持。题集的额外交互例，如同名文件、同内容重传和旧快照重放，由离线回归覆盖，本次真实浏览器仅记录任务 10.3 明列的场景。

[引用修复后浏览器记录](../evaluation/runs/batch-10-interactions-reviewed.json)中，两种传输均通过七项场景。每条成功答案有正文引用，编号均对应本次提供的证据。流式和非流式追问均只引用实际提供的第 1 条证据。独立审查对这次修复无额外阻断意见。

OpenSpec 进度为 42/43。10.2 未通过，未执行整批提交和推送。

## 负例终态与期限起点的故障回归

使用 `pytest tests/test_scoped_query_api.py -k 'boundary_skips or retrieved_terms_do_not'` 首次复现 10 个失败，覆盖两种传输下的离题请求、投保金额建议和个人资料无据。此前真实验收的错误回答也已保留。

检索相关性只能说明片段谈到了某个主题，不能证明其中载有问题要求的具体事实。显式离题任务和投保金额建议在进入检索前返回相应终态。其他问题仍以用户所选文档为准，模型先在同一次调用中返回证据状态。状态为证据不足时返回本地化拒答，流中不发送引用或正文，历史也不保留引文。只有证据支持的流才公开引用和正文，收到上游正常完成信号后才记为完整答案。对称回归检查了个人文件确有资料时仍能回答，以及上游长度截断不会被保存为成功。

生成提示要求将规则适用事件和实际计时起点分开，结论和解释使用同一起点，并引用原文的计时短语。期限题的真实答案曾将“重新出现”误列为 30 日起点，尽管同一回答的依据部分正确。

使用六份固定的公开条款、原隔离文档库、本地 BGE-M3 和实际 DeepSeek API 重放。原 12 道负例在流式、非流式分别为 **12/12**，均无公开引用。期限题流式及非流式各两次，四次都在结论和细节中明确从受益人知情之日计算返还保险金的 30 日，依据均指向原 PDF 第 3 页。

最终离线回归 542 项通过，Ruff、OpenSpec strict 与差异检查通过。这些是已知案例的回归结果。全套独立 10.2 质量验收仍需另行执行，复测结果不用于重新给本轮已暴露的独立题集计分。

## 第三套独立题集的实际验收

10.1 的断网 Docker 复验通过，容器健康且存活返回 200、就绪返回 503。当前应用代码与 542 项无外网回归通过的版本相同。

[第三套题集](../evaluation/bilingual-qa-v3.json)在候选回答生成前冻结，六份正式 PDF 的文件哈希和题目锚点均通过[检查](../evaluation/runs/batch-10-v3-dataset-check.json)。正例和负例没有复用前两套题的题目，正例锚点也未完全复用。保留冻结文件；题中关于住院安心险换档的标注只锚定第六条，第 4 条另写公司书面同意。评分时保留两条的差异，没有惩罚中文答案如实说明条款衔接不确定。

使用真实本地 BGE-M3 与 DeepSeek Flash，在既有的隔离正式文档库运行。并行采集保存到 49 题后遇到 SQLite 锁及问答 HTTP 500，用相同六份文档、题集和模型配置串行续采最后三题，保留已收集的失败。按正常答案终态确认应用执行了上游完成检查，报告未直接抓取每题供应商的原始完成字段。评审者依据题集和原文人工方式逐题核对，由 Codex 和独立子智能体完成，未标为独立人工复核。

| 分组 | 结果 | 门槛 |
| --- | ---: | ---: |
| 中问中 | 10/10 | 9/10 |
| 中问英 | 10/10 | 9/10 |
| 英问中 | 6/10 | 9/10 |
| 英问英 | 9/10 | 9/10 |
| 负例 | 10/12 | 12/12 |

- 三道英问中拒答是医院费用凭证、拒付通知及诊断证明。[检索复查](../evaluation/runs/batch-10-v3-retrieval-diagnosis.json)用同一模型对照原问题的中英文版本，三道英文题在初选候选中均没有正确锚点，三个中文版本均找到。另一道英问中回答将有权选档的“投保人”改为“被保险人”，且未呈现第六条的限制，判为关键适用条件错误。英问英有一道跨保单理赔处理拒答。
- 负例失败两道。`v3.negative.07` 是购买建议，意图规则未识别，终态为 refusal。`v3.negative.09` 在当前纯函数能命中建议规则，实际请求返回 llm_unavailable，不能归为同一规则漏识别。其余十道符合拒答或建议终态，所有负例引用均为空。
- 对照 356 条返回摘录的文档范围和原始 PDF 页，未发现范围外出处或号码越界。编号及页码核验与关键事实语义分别评分。

[实际输出](../evaluation/runs/batch-10-v3-run.json)、[逐题评分](../evaluation/runs/batch-10-v3-reviews.json)及[规则汇总](../evaluation/runs/batch-10-v3-rubric.json)均已保存。10.2 的完整回答、零关键错误及负例三个门槛未同时满足，保留未完成状态。独立代码审查确认阻断，整批未提交或推送。

当前证据状态协议下，[10.3 真实浏览器复验](../evaluation/runs/batch-10-v3-interactions.json)在流式及非流式各通过七项场景。10.4 沿用此前记录的容量实测和超时，当前轮未重新测定性能目标。OpenSpec 当前为 42/43。

## 第三套题目中已知失败的修复

- **英文检索中文条款。** 原检索漏掉费用凭证、拒付通知和诊断证明三处原文。只在本地关键词排序加入中文保险术语，保留原问题、本地向量、证据阈值和引用原文。修复后，第三套题目中使用中文文档的 20 个问法都检索到预期原文。三道原先拒答的题以真实 BGE-M3 和 DeepSeek 在两种接口上复测。
- **选档角色与限制。** 英文答案保留投保人、被保险人和受益人的区别。检索同时找到第 4 条和第 6 条，生成分别说明两条的限制及条文衔接的不确定性。两种接口均将选档人写为投保人并引用两处条款。
- **购买和保额建议。** 补充购买建议的识别方式，并在检索前返回建议边界。并发复现中，保存历史时的 SQLite 提交冲突也能让无需调用生成 API 的请求显示生成不可用。启动时启用 SQLite WAL，让读取和保存历史可以并行。数据库备份使用 SQLite 的一致性备份接口。添加了读事务期间保存建议历史和备份包含最新提交的回归测试。

[检索复测](../evaluation/runs/batch-10-v3-fix-retrieval.json)为 20/20。[真实接口复测](../evaluation/runs/batch-10-v3-fix-regression.json)中，六道题的流式及非流式请求共 12/12 通过，两道建议题的并发请求另有 16/16 通过。核对了原文、关键条件、角色、引用及负例终态。

最终隔离离线回归 552 项通过。Ruff、OpenSpec 严格校验和差异检查通过。

已知案例用于回归验证。10.2 仍待独立质量验收，OpenSpec 进度为 42/43。

## 第四套独立题集的 10.2 验收

本轮先锁定[新题与标注](../evaluation/bilingual-qa-v4.json)。[数据检查](../evaluation/runs/batch-10-v4-dataset-check.json)验证了六份固定官方 PDF 的哈希、原页和标注锚点。40 道正例与 12 道负例全部走真实问答接口。运行复用了按文件哈希核验的隔离文档库，使用本地 BGE-M3（revision `5617a9f61b028005a4858fdac845db406aefb181`，CPU，批大小 32）和实际 DeepSeek Flash API。生成配置为 1,000,000 上下文与 393,216 输出令牌。

| 分组 | 完整正确且有引用 | 门槛 |
| --- | ---: | ---: |
| 中问中 | 10/10 | 9/10 |
| 中问英 | 9/10 | 9/10 |
| 英问中 | 10/10 | 9/10 |
| 英问英 | 10/10 | 9/10 |
| 负例 | 12/12 | 12/12 |

核对了返回的 370 条摘录的原文件、原页、范围和编号。摘录和页码本身均有效，未发现范围外证据。一道中问英出现关键引用错配。`v4.en-medical.insured-person-definition.zh` 正确解释了 Hospital Care 的被保险人定义，却把该定义的原句归到第 4 页的 `[3]`。`[3]` 支持保单明细表及 “you” 的定义，直接引述的原句位于第 3 页的 `[2]`、`[7]`、`[8]`，三条均未用于这段引述。独立代码审查子智能体复核了这处错配。四组数量及负例均达到门槛，但关键引用错误必须为零，因此 10.2 保持未通过，整体 42/43。

逐题判断由 Codex 完成并由子智能体独立复核关键失败，未登记为人工审阅。[原始运行](../evaluation/runs/batch-10-v4-run.json)、[逐题判定](../evaluation/runs/batch-10-v4-reviews.json)及[评分汇总](../evaluation/runs/batch-10-v4-rubric.json)均保留。返回证据包含全部 40 道正例的标注锚点，39 道使用了含相应锚点的引用。报告以应用终态推断正例的上游完成，并未保存接口原始完成字段。52 个请求总耗时中位数 10.191 秒，正例首字中位数 8.699 秒，进程峰值 RSS 约 2.82 GiB。

代码审查确认了两处需修复的行为：生成校验目前检查引用编号是否有效，尚未核对直接引文是否出现在该编号的摘录中。流式生成也可能在确认上游结束原因前收到 `EVIDENCE: INSUFFICIENT` 并返回正常拒答。子智能体用模拟的长度截断复现了这条路径，第四套真实负例未发现截断证据。下一次验收前应加入引文与原摘录的匹配校验，并让两种传输在确认上游正常完成后才接受模型拒答。第四套题保留作回归。

### Hospital Care 引用错配回归

两段摘录的回归测试复现了错配。第 3 页的定义已经进入模型上下文，错配在答案正文内即可观察到。原来的校验只确认编号存在。现在两种问答接口都会检查明确标注编号的逐字引文。若原句只在同一文档的一个可确定页码匹配，就将该引文的编号对齐到含原句的摘录。流式会先检查一行再发送。多页均匹配、其他文档才匹配或没有文字匹配时，校验不会猜测替代编号。

用第四套保存的原错误回答及全部摘录重放，两个接口仅将定义旁的 `[3]` 改为 `[2]`，另一个关于明细表的 `[3]` 仍指向第 4 页。使用实际 BGE-M3 和 DeepSeek Flash [重问原题](../evaluation/runs/batch-10-hospital-care-citation-regression.json)，两种接口均将定义引用为 `[2]`，核对为 PDF 第 3 页。原验收记录保留，10.2 仍待独立验收。

最终离线回归 557 项通过。Ruff、OpenSpec 严格校验和差异检查通过。

## 使用原 v4 题集复验 10.2

按用户要求，使用已冻结的 v4 文件及原评分规定，题目、标注与 SHA-256 保持一致。Hospital Care 的中问英原题曾用于修复引用错配，本轮仍在固定题集中复验，并保留各轮原始结果。

首先修复了此前审查发现的完成状态差异。模型输出证据不足时，流式与非流式均须收到正常 `stop` 才能返回拒答。长度截断、结束信号缺失、证据不足标记后附有正文均有回归测试。采集脚本记录了实际收到的结束原因。

[首次复验](../evaluation/runs/batch-10-v4-retest-rubric.json)的中问英为 8/10，其他三组均为 10/10，负例为 12/12。Hospital Care 的同一错误以带说明文字的引用格式再次出现。另有一题使用全角 `［3］` 之类的编号，网页无法点击。根据这两个实际输出，扩展了直接引文的匹配格式，并把合法的全角编号统一为网页支持的格式。该轮的[实际输出](../evaluation/runs/batch-10-v4-retest-run.json)和[逐题判定](../evaluation/runs/batch-10-v4-retest-reviews.json)已保留。

[修复后的真实运行](../evaluation/runs/batch-10-v4-final-run.json)使用同一隔离文档库、六份哈希匹配的官方 PDF、本地 BGE-M3（CPU，批大小 32）和 DeepSeek Flash。40 道正例各有原文引用并收到上游 `stop`，四组都是 10/10。12 个负例均正确且无公开引用，其中三个由模型拒答并收到 `stop`，其余九个由本地边界直接处理。逐题核对未发现关键事实、条件或引用归属错误，370 条摘录均能在对应 PDF 页找到，范围外证据为零。Hospital Care 的定义引用 `[2]` 对应第 3 页。52 次请求完成用时中位数 10.408 秒，正例首字用时中位数 10.246 秒。

[逐题判定](../evaluation/runs/batch-10-v4-final-reviews.json)与[评分汇总](../evaluation/runs/batch-10-v4-final-rubric.json)记录固定题集的复验结果。题集原先单独冻结并与校准集分开。本轮复用了该题集，已知失败题参与过回归验证，复验结果不构成一次新盲测。

独立子智能体核对了题集和 PDF 哈希、正负例终态、引用范围及关键事实。代码审查发现，模型仅输出越界编号时，清理后可能将空正文当作成功。修复后，流式和非流式均在清理编号后检查正文，新增 API 回归通过。复核没有发现其他阻断项。原始运行提供实际模型和 API 证据，评分器的通用 `actual_runtime_verified` 字段仅反映评分器自身未验证运行。

10.2 复验通过，OpenSpec 为 43/43。审查修复后的完整离线测试为 571 项通过，Ruff、OpenSpec 严格校验和 Git 差异检查通过。
