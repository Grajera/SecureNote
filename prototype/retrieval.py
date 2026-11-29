"""Cross-recording retrieval over completed SecureNote recordings (PA3 P3).

Why this module exists: retrieval used to be per-recording. `rag.retrieve`
answers about one run, and `RecordingCorpus.search` fanned
`analysis.search_passages` over each source separately — so every source got
its OWN inverse-document frequencies and scores from different recordings
were not comparable. Questions like "what deadlines were mentioned across my
meetings?" or "what commitments did I make today?" need one index over the
whole day, with dates, stable identities and provenance.

What is reused, deliberately (no second storage system):

  * tokenizer + stop words + TF-IDF weights from `analysis` (the measured
    baseline family; `tokens()` and `(1+log tf)*idf` weighting are shared)
  * the recording store itself: `load_store_corpus()` reads the SAME
    `ReviewStore` the workspace uses, so a trashed, still-processing, failed
    or never-transcribed recording is out of the corpus by construction —
    the application's own rules, not a second rule written here
  * `sentence_passages()` for passage spans, exactly as everywhere else
  * `evidence_id(source_id, start, end)` as the stable evidence identity

Ranking is pluggable so retrieval quality can be MEASURED, not asserted:

  per_source_tfidf  the pre-P3 shipped behavior — `analysis.search_passages`
                    called per source (the honest baseline: it is literally
                    that function, not a re-implementation of it)
  tfidf             one corpus-wide TF-IDF index (fixes cross-source scores)
  bm25              Okapi BM25 over the same passages (no model, no download)

tools/run_retrieval_eval.py compares all three on a labeled synthetic set
with precision@k / recall@k / nDCG / hit@k / MRR.

No embeddings yet by decision, not oversight: a semantic index needs a model
download, which is the lead's call (PA3 scope rule). `rank` is the seam —
adding a semantic ranker must not change the hit dict, the stable ids, or
the gates around retrieval.
"""

import hashlib
import math
import re
from collections import Counter

from .analysis import search_passages, tokens

MAX_RECORDINGS = 200
MAX_PASSAGES = 40000
MAX_QUERY_CHARS = 512
MAX_LIMIT = 20
MAX_WINDOW_PASSAGES = 50
MAX_WINDOW_SPAN = 900          # seconds; unchanged from the corpus rule
BM25_K1 = 1.5
BM25_B = 0.75
RANKS = ("per_source_tfidf", "tfidf", "bm25")

DATE_PATTERN = r"\d{4}-\d{2}-\d{2}"
RESULT_NAME = re.compile(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-")


def date_only(value):
    """Normalize an ISO-ish timestamp to a YYYY-MM-DD date, or None."""
    if not isinstance(value, str):
        return None
    match = re.match(r"(\d{4}-\d{2}-\d{2})", value.strip())
    return match.group(1) if match else None


def date_bounds(since, until):
    """Validate a date filter. A filter that cannot be understood is an
    error, never a silent no-op: quietly dropping "last tuesday" would make
    a scoped question return the whole library, which is the opposite of
    what was asked."""
    bounds = []
    for value, label in ((since, "since"), (until, "until")):
        if value is None or value == "":
            bounds.append(None)
            continue
        date = date_only(value)
        if not date:
            raise CorpusError("%s must be a YYYY-MM-DD date (got %r)"
                              % (label, str(value)[:40]))
        bounds.append(date)
    return bounds


def recorded_at_from_name(name):
    """Capture time embedded in a result directory name (YYYYMMDDTHHMMSS-id).

    Completed run directories carry no manifest, but pipeline.create_run()
    names them from UTC wall time, which is the recording's own timestamp.
    This is what makes date-scoped retrieval and supersession ordering work
    for imported runs and committed fixtures alike."""
    match = RESULT_NAME.match(str(name))
    if not match:
        return None
    year, month, day, hour, minute, second = match.groups()
    return "%s-%s-%sT%s:%s:%s+00:00" % (year, month, day, hour, minute, second)


class CorpusError(ValueError):
    """Corpus / retrieval contract violation: unknown source, bad window,
    bad query. Moved here from agent_corpus so retrieval is the low-level
    layer and agent_corpus can build on it (one exception type, no cycle)."""


def evidence_id(source_id, start, end):
    """Stable evidence identity: the same passage yields the same id across
    queries, ranks and runs. Citation grounding and the evidence ledger both
    depend on ids surviving re-retrieval."""
    seed = "%s:%r:%r" % (source_id, start, end)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


def build_documents(sources):
    """Flatten {source_id: {"passages": [...], "title":.., "recorded_at":..}}
    into index documents, keeping provenance on every passage."""
    documents = []
    for source_id in sorted(sources):
        record = sources[source_id]
        recorded_at = record.get("recorded_at")
        title = str(record.get("title", ""))[:200]
        date = date_only(recorded_at)
        for passage in record["passages"]:
            documents.append({
                "source_id": source_id,
                "passage_id": passage["id"],
                "start": float(passage["start"]),
                "end": float(passage["end"]),
                "text": str(passage["text"]),
                "tokens": tokens(str(passage["text"])),
                "recorded_at": recorded_at,
                "date": date,
                "title": title,
            })
    if not 1 <= len(documents) <= MAX_PASSAGES:
        raise CorpusError("index needs between 1 and %d passages" % MAX_PASSAGES)
    return documents


class CorpusIndex:
    """One lexical index over passages from every recording in scope.

    Document frequencies are computed across the WHOLE corpus, which is what
    the per-source fan-out could not do; that is the difference between
    "best match in each recording" and "best match across my day".
    """

    def __init__(self, documents, rank="tfidf"):
        if rank not in ("tfidf", "bm25"):
            raise CorpusError("CorpusIndex rank must be tfidf or bm25")
        self.rank = rank
        self.documents = documents
        self.counts = [Counter(document["tokens"]) for document in documents]
        self.lengths = [sum(count.values()) for count in self.counts]
        document_frequency = Counter()
        vocabulary = set()
        for count in self.counts:
            vocabulary.update(count)
            document_frequency.update(count.keys())
        total = len(documents)
        self.idf = {word: math.log((1 + total) / (1 + df)) + 1
                    for word, df in document_frequency.items()}
        self.vocabulary = vocabulary
        self.average_length = (sum(self.lengths) / total) if total else 0.0
        self.by_source = {}
        for position, document in enumerate(documents):
            self.by_source.setdefault(document["source_id"], []).append(position)

    def stats(self):
        return {
            "rank": self.rank,
            "passages": len(self.documents),
            "recordings": len(self.by_source),
            "vocabulary_size": len(self.vocabulary),
            "average_passage_tokens": round(self.average_length, 3),
            "parameters": ({"k1": BM25_K1, "b": BM25_B} if self.rank == "bm25"
                           else {"weighting": "(1+log tf) * idf", "similarity": "cosine"}),
        }

    def sources(self, since=None, until=None):
        """Source ids in date scope. A recording with no known date cannot
        satisfy a date filter, and says so through `undated_skipped`."""
        lower, upper = date_bounds(since, until)
        allowed, skipped = [], []
        for source_id in sorted(self.by_source):
            dates = {self.documents[i]["date"] for i in self.by_source[source_id]
                     if self.documents[i]["date"]}
            if lower or upper:
                if not dates:
                    skipped.append(source_id)
                    continue
                if lower and max(dates) < lower:
                    continue
                if upper and min(dates) > upper:
                    continue
            allowed.append(source_id)
        return allowed, skipped

    def _score(self, terms, position):
        count = self.counts[position]
        if not count:
            return 0.0
        if self.rank == "bm25":
            length = self.lengths[position] or 1
            total = 0.0
            for term, repeats in terms.items():
                frequency = count.get(term, 0)
                if not frequency:
                    continue
                denominator = frequency + BM25_K1 * (
                    1 - BM25_B + BM25_B * length / (self.average_length or 1))
                total += self.idf[term] * frequency * (BM25_K1 + 1) / denominator
            return total
        numerator = norm = 0.0
        for term, frequency in count.items():
            idf = self.idf.get(term)
            if not idf:
                continue
            weight = (1 + math.log(frequency)) * idf
            if term in terms:
                numerator += weight * (1 + math.log(terms[term]))
            norm += weight * weight
        query_norm = math.sqrt(sum((1 + math.log(repeats)) ** 2
                                   for term, repeats in terms.items() if term in self.idf))
        if numerator <= 0 or norm <= 0 or query_norm <= 0:
            return 0.0
        return numerator / (math.sqrt(norm) * query_norm)

    def search(self, query, source_id=None, since=None, until=None, limit=5, context=False):
        return _search_ranked(self, query, source_id=source_id, since=since, until=until,
                              limit=limit, context=context)

    def window(self, source_id, start, end, context=False):
        return _window(self, source_id, start, end, context=context)

    # internals shared by _search_ranked / _window
    def positions(self, source_id=None, since=None, until=None):
        if source_id is not None and source_id not in self.by_source:
            raise CorpusError("Unknown corpus source id.")
        allowed, _ = self.sources(since=since, until=until)
        if source_id is not None:
            if source_id not in allowed:
                return []
            return list(self.by_source[source_id])
        return [position for source in allowed for position in self.by_source[source]]

    def hit(self, position, score, context=False):
        document = self.documents[position]
        hit = {
            # Stable identity: the same passage keeps the same id across
            # queries, ranks and runs, so citations survive re-retrieval.
            "evidence_id": evidence_id(document["source_id"], document["start"], document["end"]),
            "source_id": document["source_id"],
            "passage_id": document["passage_id"],
            "start": document["start"],
            "end": document["end"],
            "text": document["text"][:1200],
            "score": round(float(score), 6),
            "rank": self.rank,
        }
        if document["recorded_at"]:
            hit["recorded_at"] = document["recorded_at"]
        if document["title"]:
            hit["title"] = document["title"]
        if context:
            hit["context_before"] = self._neighbour(position, before=True)
            hit["context_after"] = self._neighbour(position, before=False)
        return hit

    def _neighbour(self, position, before):
        document = self.documents[position]
        siblings = self.by_source[document["source_id"]]
        place = siblings.index(position)
        if before:
            other = siblings[place - 1] if place else None
        else:
            other = siblings[place + 1] if place + 1 < len(siblings) else None
        if other is None:
            return []
        neighbour = self.documents[other]
        return [{"source_id": neighbour["source_id"], "start": neighbour["start"],
                 "end": neighbour["end"], "text": neighbour["text"][:600]}]


def _query_terms(query):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= MAX_QUERY_CHARS:
        raise CorpusError("query must be 1..%d characters" % MAX_QUERY_CHARS)
    counts = Counter(tokens(query))
    return counts


def _search_ranked(index, query, source_id=None, since=None, until=None, limit=5, context=False):
    limit = max(1, min(int(limit), MAX_LIMIT))
    terms = _query_terms(query)
    if not terms:
        return []
    scored = []
    for position in index.positions(source_id=source_id, since=since, until=until):
        score = index._score(terms, position)
        if score > 0:
            scored.append((score, position))
    scored.sort(key=lambda pair: (-pair[0], index.documents[pair[1]]["source_id"],
                                  index.documents[pair[1]]["start"]))
    return [index.hit(position, score, context=context)
            for score, position in scored[:limit]]


def _window(index, source_id, start, end, context=False):
    if not 0 <= start <= end <= 7201 or end - start > MAX_WINDOW_SPAN:
        raise CorpusError("Evidence window must span at most 15 minutes.")
    if source_id not in index.by_source:
        raise CorpusError("Unknown corpus source id.")
    inside = [position for position in index.by_source[source_id]
              if index.documents[position]["end"] > start
              and index.documents[position]["start"] < end][:MAX_WINDOW_PASSAGES]
    if not inside:
        return []
    hits = [index.hit(position, 0.0) for position in inside]
    if context:
        bounds = {"start": index.documents[inside[0]]["start"],
                  "end": index.documents[inside[-1]]["end"]}
        before = index._neighbour(inside[0], before=True)
        after = index._neighbour(inside[-1], before=False)
        if before:
            hits.insert(0, dict(before[0], context_of=bounds))
        if after:
            hits.append(dict(after[0], context_of=bounds))
    return hits


class PerSourceBaseline:
    """The pre-P3 shipped behavior, wrapped so measurement uses the real
    thing: `analysis.search_passages` called once per recording, results
    concatenated and sorted by (-score, source_id, id) exactly as
    `RecordingCorpus.search` did. IDF is per source, which is the limitation
    being measured against."""

    rank = "per_source_tfidf"

    def __init__(self, sources):
        self.passages = {}
        self.meta = {}
        for source_id, record in sources.items():
            self.passages[source_id] = [
                {"id": passage["id"], "start": passage["start"], "end": passage["end"],
                 "text": passage["text"]}
                for passage in record["passages"]
            ]
            self.meta[source_id] = {"recorded_at": record.get("recorded_at"),
                                    "title": str(record.get("title", ""))[:200]}

    def stats(self):
        return {
            "rank": self.rank,
            "passages": sum(len(rows) for rows in self.passages.values()),
            "recordings": len(self.passages),
            "index_mode": "none (term_vectors recomputed per source per query)",
            "parameters": {"weighting": "(1+log tf) * idf", "similarity": "cosine",
                           "idf_scope": "per recording"},
        }

    def sources(self, since=None, until=None):
        lower, upper = date_bounds(since, until)
        allowed, skipped = [], []
        for source_id in sorted(self.passages):
            date = date_only(self.meta[source_id]["recorded_at"])
            if lower or upper:
                if not date:
                    skipped.append(source_id)
                    continue
                if lower and date < lower:
                    continue
                if upper and date > upper:
                    continue
            allowed.append(source_id)
        return allowed, skipped

    def search(self, query, source_id=None, since=None, until=None, limit=5, context=False):
        limit = max(1, min(int(limit), MAX_LIMIT))
        allowed, _ = self.sources(since=since, until=until)
        if source_id is not None:
            if source_id not in self.passages:
                raise CorpusError("Unknown corpus source id.")
            allowed = [source_id] if source_id in allowed else []
        hits = []
        for scoped_id in allowed:
            # analysis.search_passages returns its passage rows plus a score;
            # the passage dicts carry no source id, so the wrapper attaches
            # it (the pre-P3 corpus did the same when it fanned out per source).
            for hit in search_passages(self.passages[scoped_id], query, limit):
                hits.append({**hit, "source_id": scoped_id})
        hits.sort(key=lambda hit: (-hit["score"], hit["source_id"], hit["id"]))
        out = []
        for hit in hits[:limit]:
            recorded = self.meta[hit["source_id"]]["recorded_at"]
            row = {
                "evidence_id": evidence_id(hit["source_id"], hit["start"], hit["end"]),
                "source_id": hit["source_id"],
                "passage_id": hit["id"],
                "start": hit["start"],
                "end": hit["end"],
                "text": hit["text"][:1200],
                "score": hit["score"],
                "rank": self.rank,
            }
            if recorded:
                row["recorded_at"] = recorded
            if self.meta[hit["source_id"]]["title"]:
                row["title"] = self.meta[hit["source_id"]]["title"]
            out.append(row)
        return out


def retriever(sources, rank="tfidf"):
    """Build the retrieval layer over {source_id: {...passages...}} rows."""
    if rank not in RANKS:
        raise CorpusError("unknown retrieval rank " + repr(rank))
    if rank == "per_source_tfidf":
        return PerSourceBaseline(sources)
    return CorpusIndex(build_documents(sources), rank=rank)
