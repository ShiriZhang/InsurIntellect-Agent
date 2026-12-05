"""Request-local diagnostics for the isolated Strata collector."""

from contextlib import aclosing, contextmanager
from copy import deepcopy
from time import monotonic

from app.services.embedding_service import EmbeddingService
from app.services.llm_service import LLMService, logger
from app.services.scoped_query import ScopedQueryProcessor


def uses_real_openai():
    from app.services import llm_service as llm_module

    async_openai_cls = getattr(llm_module, "AsyncOpenAI", None)
    return bool(
        async_openai_cls is not None
        and getattr(async_openai_cls, "__module__", "").startswith("openai")
    )


def unexecuted_query_stages():
    return {
        "observation_status": "not_executed",
        "retrieval": {"status": "not_executed"},
        "generation": {"status": "not_executed", "provider_calls": 0},
        "provider_finish_reason": None,
        "public_citations": None,
    }


def error_code_for(error, default=None):
    if isinstance(error, TimeoutError):
        return "timeout"
    return getattr(error, "code", default or type(error).__name__)


async def close_generation_client(service):
    if service.client is not None and (close := getattr(service.client, "close", None)):
        try:
            await close()
        except Exception:
            logger.warning("Benchmark generation client close failed")


class QueryObservation:
    def __init__(self):
        self.entered = False
        self.retrieval = {"status": "not_executed"}
        self.generation = {"status": "not_executed", "provider_calls": 0, "requests": []}
        self.finish_reason = None

    def start_retrieval(self):
        self.retrieval = {"status": "started"}

    def record_retrieval(self, view, chunks, started, search_started):
        finished = monotonic()
        self.retrieval = {
            "status": "executed",
            "candidates": deepcopy(chunks),
            "index_commit_id": view.commit_id,
            "embedding_profile": view.commit.profile,
            "embedding_and_search_seconds": finished - started,
            "search_seconds": finished - search_started,
        }

    def bind_generation(self, service):
        service.observation = self

    def record(self):
        return deepcopy(
            {
                "observation_status": "recorded" if self.entered else "not_observed",
                "retrieval": self.retrieval,
                "generation": self.generation,
                "provider_finish_reason": self.finish_reason,
            }
        )


class ObservedGeneration(LLMService):
    observation = None

    async def _create_completion(self, **request):
        trace = self.observation
        if trace is not None:
            trace.generation["provider_calls"] += 1
            trace.generation["requests"].append(deepcopy(request))
        return await super()._create_completion(**request)

    async def _stream_events(self, stream):
        async with aclosing(super()._stream_events(stream)) as events:
            async for event in events:
                choices = getattr(event, "choices", None)
                if self.observation is not None and choices:
                    if reason := getattr(choices[0], "finish_reason", None):
                        self.observation.finish_reason = reason
                yield event

    async def agenerate_stream(self, query, context_chunks, **kwargs):
        started = monotonic()
        generation = self.observation.generation if self.observation is not None else None
        if generation is not None:
            generation.update(
                status="executed",
                question=query,
                answer_language=getattr(self, "answer_language", None),
                evidence=deepcopy(context_chunks),
            )
        try:
            async with aclosing(
                super().agenerate_stream(query, context_chunks, **kwargs)
            ) as tokens:
                async for token in tokens:
                    yield token
        except Exception as error:
            if generation is not None:
                generation["error_code"] = error_code_for(error)
            raise
        finally:
            if generation is not None:
                generation["seconds"] = monotonic() - started
            await close_generation_client(self)


async def generation_preflight():
    service = LLMService()
    try:
        return await service.preflight()
    finally:
        await close_generation_client(service)


class CollectionObservation:
    """Associate observations with normal query inputs without changing the HTTP contract."""

    def __init__(self):
        self.active = {}

    @contextmanager
    def watch(self, payload):
        key = (payload["question"], tuple(sorted(payload["document_ids"])))
        trace = QueryObservation()
        self.active[key] = trace
        try:
            yield trace
        finally:
            self.active.pop(key, None)

    def for_request(self, request):
        trace = self.active.get((request.question, tuple(sorted(request.document_ids))))
        if trace is not None:
            trace.entered = True
        return trace

    def processor(self, embedding_factory=EmbeddingService, llm_factory=ObservedGeneration):
        return ScopedQueryProcessor(
            embedding_factory,
            llm_factory,
            observation_factory=self.for_request,
        )
