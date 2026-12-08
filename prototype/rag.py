"""Local retrieval-augmented generation over one recording's transcript.

Retrieval supplies the context consumed by a real generative language model.
No hosted inference, arbitrary tool execution, or model-generated source paths.
"""

import hashlib
import json
import math
import os
import platform
import re
import threading
import time
import traceback
from functools import lru_cache
from collections import Counter
from pathlib import Path

from .analysis import (
    safe_markdown,
    timestamp,
    validate_segments,
)
from .pipeline import MAX_SECONDS, RunLog, create_run, save_json

MODEL_REPOSITORY = "google/flan-t5-small"
MODEL_REVISION = "0fc9ddf78a1e988dac52e2dac162b0ede4fd74ab"
MAX_CHUNKS = 5
MIN_SCORE = 0.10
MAX_CHUNK_CHARS = 400
MAX_PROMPT_TOKENS = 512
MAX_NEW_TOKENS = 128
NOT_FOUND = "No relevant passages were found by this search. Try different wording."
UNANSWERED = "Could not answer from the retrieved passages. Review the evidence below; it may contain the answer."
GENERATION_LOCK = threading.Lock()


def validate_question(question):
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 512:
        raise ValueError("Question must contain 1 to 512 characters.")
    return question.strip()


# Keep retrieval-specific normalization separate from automatic notes and PA3.
_QUERY_STOP = set("a an the and or but to of in on for is are was were be been being it its this that we i you he she they our your with as at by from have has had will would can could should do does did so if then than into about also just what when where which who whom whose how why okay ok yeah uh um hmm please tell me any there".split())
_DATE = re.compile(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|may|june|july|august|september|october|november|december|today|tomorrow|yesterday|\d{1,2}(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth)\b", re.I)
_DURATION = re.compile(r"\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|sixty)[ -]+(?:seconds?|minutes?|hours?|days?|weeks?)\b", re.I)


def _terms(text):
    words = re.findall(r"[a-z0-9]+", text.casefold())
    return [w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "us", "is")) else w
            for w in words if w not in _QUERY_STOP and len(w) > 1]


def _intent(question):
    q = question.casefold().strip()
    if re.search(r"\b(?:how long|how much time|duration)\b", q):
        return "duration"
    if re.search(r"\b(?:when|what (?:day|date|time)|which (?:day|date|time))\b", q):
        return "date"
    return "general"


def _windows(segments):
    # Split long ASR turns without dropping words; timestamps remain containing
    # segment timestamps, not invented word-level times.
    parts = []
    for seg in segments:
        text = " ".join(seg["text"].split())
        if not text:
            continue
        while len(text) > MAX_CHUNK_CHARS:
            cut = text.rfind(" ", 0, MAX_CHUNK_CHARS + 1)
            if cut <= 0:
                # Do not fail the entire recording because of a malformed token.
                cut = MAX_CHUNK_CHARS
            parts.append((seg["start"], seg["end"], text[:cut]))
            text = text[cut:].lstrip()
        if text:
            parts.append((seg["start"], seg["end"], text))
    windows = []
    for i in range(len(parts)):
        selected = []
        size = 0
        for j in range(i, min(i + 12, len(parts))):
            start, end, text = parts[j]
            if j > i and start - parts[j-1][1] > 25:
                break
            if size + len(text) + bool(selected) > MAX_CHUNK_CHARS:
                break
            selected.append(parts[j])
            size += len(text) + (len(selected) > 1)
        if selected:
            windows.append({"id": i, "start": selected[0][0],
                            "end": max(p[1] for p in selected),
                            "text": " ".join(p[2] for p in selected)})
    return windows


def retrieve(segments, question, source):
    """Rank overlapping ASR windows with lexical and answer-type evidence.

    A nearby topical match can support a date/duration window even when the
    answer itself omits the topic. This is a heuristic, not semantic search.
    """
    intent = _intent(validate_question(question))
    query = set(_terms(question))
    if intent == "date":
        query -= {"day", "date", "time"}
    elif intent == "duration":
        query -= {"long", "much", "time", "duration"}
    if not query:
        return []
    windows = _windows(segments)
    if not windows:
        return []
    counts = [Counter(_terms(w["text"])) for w in windows]
    df = Counter(t for c in counts for t in c)
    avg = max(1, sum(sum(c.values()) for c in counts) / len(counts))
    weights = {t: math.log(1 + (len(counts) - df[t] + .5) / (df[t] + .5)) for t in query}
    denominator = sum(weights.values()) or 1
    direct = []
    for c in counts:
        norm = 1.2 * (.25 + .75 * sum(c.values()) / avg)
        bm = sum(weights[t] * c[t] * 2.2 / (c[t] + norm) for t in query if c[t])
        coverage = sum(weights[t] for t in query if c[t]) / denominator
        direct.append(.65 * (bm / (bm + denominator)) + .35 * coverage)
    intent = _intent(question)
    # Propagate topical evidence over a short, bounded neighborhood (not the
    # whole lecture). Answer-type signals cannot create relevance on their own.
    ranked = []
    for i, w in enumerate(windows):
        score = direct[i]
        if intent != "general":
            near = max((direct[j] * math.exp(-abs(w["start"] - windows[j]["start"]) / 95)
                        for j in range(max(0, i-45), min(len(windows), i+46))
                        if abs(w["start"] - windows[j]["start"]) <= 110), default=0)
            cue = _DATE if intent == "date" else _DURATION
            matches = len(cue.findall(w["text"]))
            if matches and near >= .13:
                score = .15 * score + .65 * near + .15 * min(1, matches / 2)
                if intent == "date" and re.search(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d", w["text"], re.I):
                    score += .12
                if intent == "date":
                    # Prefer explicit scheduling statements over questions and
                    # incidental ordinal mentions, without removing corrections.
                    if not re.search(r"\b(?:last|previous|original|old|formerly)\b", question, re.I) and re.search(r"\b(?:last year|previous year|last year.s)\b", w["text"], re.I):
                        score -= .12
                    weekdays = set(re.findall(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?\b", w["text"].casefold()))
                    if weekdays:
                        score += .12 + .16 * (len(weekdays) > 1)
                    if weekdays and re.search(r"\b\d{1,2}(?:st|nd|rd|th)\b", w["text"], re.I):
                        score += .10
                    if re.search(r"\b(?:going to|will|plan|scheduled|sessions?|sign up|open)\b", w["text"], re.I):
                        score += .08
                    if "?" in w["text"]:
                        score -= .07
            else:
                score *= .30
        if score >= MIN_SCORE:
            ranked.append({**w, "score": round(min(1, score), 6), "source": source})
    ranked.sort(key=lambda w: (-w["score"], w["start"], w["id"]))
    result = []
    for w in ranked:
        if any(abs(w["start"] - old["start"]) < 15 or
               max(0, min(w["end"], old["end"]) - max(w["start"], old["start"])) /
               max(1, min(w["end"]-w["start"], old["end"]-old["start"])) > .55
               for old in result):
            continue
        result.append(w)
        if len(result) == MAX_CHUNKS:
            break
    return result


def validate_chunks(chunks):
    """Enforce the retriever/prompt contract before treating text as evidence."""
    if not isinstance(chunks, list) or len(chunks) > MAX_CHUNKS:
        raise ValueError(f"Retriever must return a list of at most {MAX_CHUNKS} chunks.")
    seen = set()
    for chunk in chunks:
        if not isinstance(chunk, dict) or set(chunk) != {
            "id",
            "text",
            "start",
            "end",
            "source",
            "score",
        }:
            raise ValueError("Invalid retrieval chunk fields.")
        if type(chunk["id"]) is not int or chunk["id"] < 0 or chunk["id"] in seen:
            raise ValueError("Invalid retrieval chunk ID.")
        seen.add(chunk["id"])
        if (
            not isinstance(chunk["text"], str)
            or not 1 <= len(chunk["text"].strip()) <= MAX_CHUNK_CHARS
        ):
            raise ValueError("Invalid retrieval text.")
        if not isinstance(chunk["source"], str) or not re.fullmatch(
            r"[a-zA-Z0-9_-]{1,80}", chunk["source"]
        ):
            raise ValueError("Invalid source ID.")
        if any(
            type(chunk[k]) not in (int, float) or not math.isfinite(chunk[k])
            for k in ("start", "end", "score")
        ):
            raise ValueError("Invalid retrieval score or timestamp.")
        if (
            not 0 <= chunk["start"] <= chunk["end"] <= MAX_SECONDS + 1
            or not MIN_SCORE <= chunk["score"] <= 1.000001
        ):
            raise ValueError("Retrieval value is outside its permitted range.")
    return chunks


@lru_cache(maxsize=1)
def load_answer_model(model_directory):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    directory = Path(model_directory).resolve()
    required = (
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
    )
    if not directory.is_dir() or not all(
        (directory / name).is_file() for name in required
    ):
        raise ValueError("RAG model is missing. Run: python ask.py download-model")
    from transformers import AutoTokenizer, AutoModelForSeq2SeqLM
    import torch

    torch.set_num_threads(4)
    tokenizer = AutoTokenizer.from_pretrained(
        str(directory), local_files_only=True, trust_remote_code=False
    )
    model = (
        AutoModelForSeq2SeqLM.from_pretrained(
            str(directory),
            local_files_only=True,
            trust_remote_code=False,
            use_safetensors=True,
        )
        .to("cpu")
        .eval()
    )
    return tokenizer, model


def _token_count(tokenizer, text):
    # verbose=False prevents warnings while measuring a candidate that may be
    # too large; only fitted prompts ever reach model.generate.
    try:
        return len(tokenizer.encode(text, truncation=False, verbose=False))
    except TypeError:  # lightweight test adapters may only accept text
        return len(tokenizer.encode(text))


def _prompt_limit(tokenizer):
    limit = getattr(tokenizer, "model_max_length", MAX_PROMPT_TOKENS)
    return min(MAX_PROMPT_TOKENS, limit) if type(limit) is int and limit > 0 else MAX_PROMPT_TOKENS


def _qa_prompt(question, chunks, extract=False):
    context = "\n".join(c["text"] for c in sorted(chunks, key=lambda c: (c["start"], c["id"])))
    instruction = ("Copy a short answer phrase from the context. If absent, say not found."
                   if extract else "Answer briefly using the context. If absent, say not found.")
    return f"{instruction}\nContext: {context}\nQuestion: {question}\nAnswer:"


def build_prompt(question, chunks, tokenizer):
    question = validate_question(question)
    validate_chunks(chunks)
    if not chunks:
        return None, [], 0
    limit = _prompt_limit(tokenizer)
    if _token_count(tokenizer, _qa_prompt(question, [])) > min(160, limit):
        raise ValueError("Question uses too many tokens; please shorten it.")
    selected = []
    for chunk in chunks:
        if _token_count(tokenizer, _qa_prompt(question, selected + [chunk])) <= limit:
            selected.append(chunk)
    if not selected:
        raise ValueError("No complete retrieval chunk fits the model context.")
    prompt = _qa_prompt(question, selected)
    return prompt, selected, _token_count(tokenizer, prompt)


class IncompleteGeneration(RuntimeError):
    """An incomplete model response must never be published as evidence."""


def generate_answer(prompt, tokenizer, model):
    """Generate short deterministic answers with a strict input budget."""
    import torch
    encoded = tokenizer(prompt, return_tensors="pt", truncation=False)
    if encoded["input_ids"].shape[1] > _prompt_limit(tokenizer):
        raise ValueError("Prompt exceeds the model token budget.")
    with torch.inference_mode():
        output = model.generate(**encoded, max_new_tokens=MAX_NEW_TOKENS,
                                do_sample=False, num_beams=1, max_time=10)
    eos = tokenizer.eos_token_id
    if eos is not None and int(output[0, -1]) != eos:
        raise IncompleteGeneration("Model response ended before its EOS token.")
    return tokenizer.decode(output[0], skip_special_tokens=True)


def normalize(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def postprocess_answer(raw_answer, chunks):
    """Keep short answers only when their wording occurs in supplied evidence.

    This is a conservative lexical check, not proof that an answer is correct.
    Citations are assigned by code to retrieved passages, never invented by T5.
    """
    # A non-string is a broken adapter, not an uncertain answer: fail loudly
    # at the boundary (test_rag pins this contract).
    if not isinstance(raw_answer, str):
        raise ValueError("Model adapter returned a non-string answer.")
    if not 1 <= len(raw_answer.strip()) <= 2000:
        return UNANSWERED, [], "needs_review"
    answer = " ".join(raw_answer.split())
    normalized = normalize(answer)
    if normalized in (
        "not found",
        "not found in this recording",
        "unknown",
        "unanswerable",
        "yes",
        "no",
    ):
        return UNANSWERED, [], "needs_review"
    sources = [
        chunk
        for chunk in chunks
        if normalized
        and (" " + normalized + " ") in (" " + normalize(chunk["text"]) + " ")
    ]
    if not sources:
        return (
            "The model response could not be matched to the retrieved evidence. Review the passages below.",
            [],
            "needs_review",
        )
    return answer, sources, "answered"


def answer_question(
    segments,
    duration,
    question,
    model_directory,
    output_root,
    source="recording",
    log_content=False,
    inject_empty_retrieval=False,
):
    """Validate -> retrieve -> build context -> generate -> postprocess -> output."""
    directory = create_run(output_root)
    log = RunLog(directory, log_content)
    summary = {
        "schema_version": "1.0",
        "run_id": directory.name,
        "source": source,
        "status": "running",
        "model": {"name": MODEL_REPOSITORY, "device": "cpu", "compute_type": "float32"},
        "runtime": {
            "os": platform.system(),
            "python": platform.python_version(),
            "cpu_threads": 4,
        },
        "content_logging": log_content,
        "failure_injection": inject_empty_retrieval,
    }
    result = {"answer": None, "sources": [], "retrieved": []}
    locked = False
    try:
        log.emit(
            "input",
            "received",
            input_characters=len(question) if isinstance(question, str) else 0,
        )
        with log.stage("validation"):
            question = validate_question(question)
            if (
                type(duration) not in (float, int)
                or not math.isfinite(duration)
                or not 0 < duration <= MAX_SECONDS
            ):
                raise ValueError("Invalid recording duration.")
            validate_segments(segments, duration)
            if not isinstance(source, str) or not re.fullmatch(
                r"[a-zA-Z0-9_-]{1,80}", source
            ):
                raise ValueError("Invalid source ID.")
            summary["input_characters"] = len(question)
            summary["transcript_characters"] = sum(
                len(segment["text"]) for segment in segments
            )
        with log.stage("retrieval"):
            chunks = (
                [] if inject_empty_retrieval else retrieve(segments, question, source)
            )
            validate_chunks(chunks)
            result["retrieved"] = chunks
            summary["retrieved_count"] = len(chunks)
            log.emit(
                "retrieval",
                "result",
                chunk_count=len(chunks),
                threshold=MIN_SCORE,
                scores=[chunk["score"] for chunk in chunks],
            )
        if not chunks:
            result.update(answer=NOT_FOUND, sources=[])
            summary["status"] = "not_found"
            log.emit("prompt_building", "skipped", reason="no_evidence")
            log.emit("model_inference", "skipped", reason="no_evidence")
        else:
            locked = GENERATION_LOCK.acquire(blocking=False)
            if not locked:
                raise RuntimeError(
                    "Another local answer is being generated. Try again shortly."
                )
            with log.stage("model_loading"):
                tokenizer, model = load_answer_model(
                    str(Path(model_directory).resolve())
                )
            with log.stage("prompt_building"):
                prompt, supplied, token_count = build_prompt(
                    question, chunks, tokenizer
                )
                summary["prompt_tokens"] = token_count
                summary["supplied_count"] = len(supplied)
                result["retrieved"] = list(supplied)
                log.emit(
                    "prompt_building",
                    "result",
                    prompt_tokens=token_count,
                    chunk_ids=[chunk["id"] for chunk in supplied],
                )
            with log.stage("model_inference"):
                try:
                    raw_answer = generate_answer(prompt, tokenizer, model)
                except IncompleteGeneration:
                    raw_answer = "not found"
                    summary["incomplete_generations"] = 1
                log.emit("model_inference", "result", output_characters=len(raw_answer),
                         **({"raw_answer": raw_answer} if log_content else {}))
            with log.stage("postprocessing"):
                answer, sources, status = postprocess_answer(raw_answer, supplied)
                log.emit("postprocessing", "result", status=status, source_count=len(sources))
            summary["retry_count"] = 0
            # A generated yes/no or paraphrase is useful as a hypothesis, not
            # proof. Never silently turn it into a verified answer.
            initial = raw_answer.strip() if isinstance(raw_answer, str) else ""
            if status == "needs_review":
                with log.stage("model_retry"):
                    deadline = time.perf_counter() + 20
                    for chunk in chunks:
                        if time.perf_counter() >= deadline or summary["retry_count"] >= MAX_CHUNKS:
                            break
                        retry_prompt = _qa_prompt(question, [chunk], extract=True)
                        if _token_count(tokenizer, retry_prompt) > _prompt_limit(tokenizer):
                            continue
                        summary["retry_count"] += 1
                        if chunk not in result["retrieved"]:
                            result["retrieved"].append(chunk)
                        try:
                            retry_raw = generate_answer(retry_prompt, tokenizer, model)
                        except IncompleteGeneration:
                            summary["incomplete_generations"] = summary.get("incomplete_generations", 0) + 1
                            continue
                        retry_answer, retry_sources, retry_status = postprocess_answer(retry_raw, [chunk])
                        log.emit("model_retry", "result", status=retry_status,
                                 output_characters=len(retry_raw), source_count=len(retry_sources),
                                 **({"raw_answer": retry_raw} if log_content else {}))
                        if retry_status == "answered":
                            # A single-window retry may miss corrections elsewhere.
                            # Do not upgrade an uncertain multi-window answer.
                            answer = "Retrieved quote (review in context): " + retry_answer
                            sources = retry_sources
                            # The quote is lexically grounded in its own window,
                            # so the published status must follow it too — a
                            # status that stayed needs_review while showing an
                            # "answered" quote was the fix-RAG regression that
                            # red-lined test_rag on 2026-11-30.
                            status = "answered"
                            break
                if normalize(initial) in ("yes", "no"):
                    answer = "Possible answer (not verified): " + initial.capitalize() + ". " + (
                        answer if sources else "Review the transcript evidence below.")
            with log.stage("answer_selection"):
                result.update(answer=answer, sources=sources)
                summary["status"] = status
        if not chunks:
            with log.stage("postprocessing"):
                log.emit("postprocessing", "result", status="not_found", source_count=0)
        with log.stage("output"):
            result.update(
                question=question, status=summary["status"], run_id=directory.name
            )
            save_json(directory / "answer.json", result)
            lines = [
                "# Recording answer",
                "",
                "**Question:** " + safe_markdown(question),
                "",
                safe_markdown(result["answer"]),
                "",
                "## Retrieved evidence",
                "",
            ]
            lines += [
                f"- [{timestamp(chunk['start'])}] {safe_markdown(chunk['text'])}"
                for chunk in result["retrieved"]
            ]
            (directory / "answer.md").write_text("\n".join(lines), encoding="utf-8")
            log.emit(
                "output",
                "result",
                files=["answer.json", "answer.md"],
                status=summary["status"],
                source_count=len(result["sources"]),
                answer_characters=len(result["answer"]),
                answer_sha256=hashlib.sha256(result["answer"].encode()).hexdigest(),
                **({"answer": result["answer"]} if log_content else {}),
            )
    except Exception as error:
        summary.update(
            status="failed",
            error_location=(f"{Path(frame.filename).name}:{frame.lineno}" if (frames := traceback.extract_tb(error.__traceback__)) and (frame := frames[-1]) else None),
            error_type=type(error).__name__,
            error=(
                str(error)
                if isinstance(error, (ValueError, RuntimeError))
                else f"Local RAG failed ({type(error).__name__}). See the run summary for diagnostics."
            ),
        )
        result.update(status="failed", error=summary["error"], run_id=directory.name)
        log.emit("run", "failed", error_type=type(error).__name__)
    finally:
        if locked:
            GENERATION_LOCK.release()
        summary["latency_ms"] = round((time.perf_counter() - log.started) * 1000, 2)
        result["latency_ms"] = summary["latency_ms"]
        save_json(directory / "summary.json", summary)
        log.emit(
            "run",
            "finished",
            status=summary["status"],
            latency_ms=summary["latency_ms"],
        )
    return directory, result, summary


def answer_from_directory(
    run_directory, question, model_directory, output_root, **kwargs
):
    directory = Path(run_directory)
    transcript = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    return answer_question(
        transcript["segments"],
        summary["decoded_audio"]["duration_seconds"],
        question,
        model_directory,
        output_root,
        source=directory.name,
        **kwargs,
    )
