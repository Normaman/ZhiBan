"""Paired chunking-strategy retrieval benchmark for retrieval_chunking_cases.jsonl."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import time

import numpy as np


STRATEGIES = ("fixed", "semantic", "parent_child")
MAX_CHARS = 400
FIXED_STEP = 340
CONTEXT_CHAR_BUDGET = 400
TOP_KEYWORD = 20
TOP_VECTOR = 40
TOP_FUSED = 10
PARENT_TARGET_CHARS = 320
PARENT_MAX_CHARS = 400
CHILD_MAX_CHARS = 160


def split_fixed(document):
    text = document["text"]
    parts = []
    for start in range(0, len(text), FIXED_STEP):
        end = min(start + MAX_CHARS, len(text))
        parts.append((start, end))
    return parts


def split_semantic(document):
    """Paragraph-boundary splitting with sentence fallback (not embedding semantic)."""
    text = document["text"]
    paragraphs = []
    cursor = 0
    for raw in text.split("\n\n"):
        start = cursor
        end = start + len(raw)
        if raw:
            paragraphs.append((start, end))
        cursor = end + 2
    result = []
    for start, end in paragraphs:
        if end - start <= MAX_CHARS:
            result.append((start, end))
            continue
        sub_start = start
        while sub_start < end:
            hard_end = min(sub_start + MAX_CHARS, end)
            if hard_end < end:
                boundary = max(
                    text.rfind(mark, sub_start + 160, hard_end)
                    for mark in "。！？；，"
                )
                if boundary > sub_start:
                    hard_end = boundary + 1
            result.append((sub_start, hard_end))
            sub_start = hard_end
    return result


def paragraph_spans(text):
    spans = []
    cursor = 0
    for raw in text.split("\n\n"):
        start = cursor
        end = start + len(raw)
        if raw.strip():
            spans.append((start, end, raw))
        cursor = end + 2
    return spans


def split_parent_sections(document):
    """Build bounded parent sections from headings/paragraph groups, never whole files by default."""
    text = document["text"]
    paragraphs = paragraph_spans(text)
    groups = []
    current = []
    current_start = current_end = None

    def flush():
        nonlocal current, current_start, current_end
        if current:
            groups.append((current_start, current_end))
        current, current_start, current_end = [], None, None

    for start, end, raw in paragraphs:
        is_heading = bool(re.match(r"^#{1,6}\s+", raw.strip()))
        if is_heading and current:
            flush()
        # Large paragraphs are broken at sentence boundaries before grouping.
        pieces = [(start, end)]
        if end - start > PARENT_MAX_CHARS:
            pieces = []
            part_start = start
            while part_start < end:
                hard_end = min(part_start + PARENT_TARGET_CHARS, end)
                if hard_end < end:
                    boundaries = [text.rfind(mark, part_start + 80, hard_end) for mark in "。！？；"]
                    boundary = max(boundaries)
                    if boundary > part_start:
                        hard_end = boundary + 1
                pieces.append((part_start, hard_end))
                part_start = hard_end
        for piece_start, piece_end in pieces:
            if current and piece_end - current_start > PARENT_MAX_CHARS:
                flush()
            if current_start is None:
                current_start = piece_start
            current_end = piece_end
            current.append((piece_start, piece_end))
            if current_end - current_start >= PARENT_TARGET_CHARS:
                flush()
    flush()
    return groups


def split_children(document, parent_start, parent_end):
    """Split each parent into retrieval children while preserving paragraph boundaries."""
    text = document["text"]
    parent_text = text[parent_start:parent_end]
    paragraphs = paragraph_spans(parent_text)
    result = []
    for local_start, local_end, _ in paragraphs:
        start, end = parent_start + local_start, parent_start + local_end
        if end - start <= CHILD_MAX_CHARS:
            result.append((start, end))
            continue
        cursor = start
        while cursor < end:
            hard_end = min(cursor + CHILD_MAX_CHARS, end)
            if hard_end < end:
                boundaries = [text.rfind(mark, cursor + 80, hard_end) for mark in "。！？；，"]
                boundary = max(boundaries)
                if boundary > cursor:
                    hard_end = boundary + 1
            result.append((cursor, hard_end))
            cursor = hard_end
    return result


def make_chunks(documents, strategy):
    chunks = []
    for document in documents:
        if strategy == "fixed":
            spans = split_fixed(document)
            parent_spans = []
        elif strategy == "semantic":
            spans = split_semantic(document)
            parent_spans = []
        else:
            parent_spans = split_parent_sections(document)
            spans = []
            for parent_number, (parent_start, parent_end) in enumerate(parent_spans):
                spans.extend((start, end, parent_number, parent_start, parent_end)
                             for start, end in split_children(document, parent_start, parent_end))
        if strategy != "parent_child":
            spans = [(start, end, None, None, None) for start, end in spans]
        for number, (start, end, parent_number, parent_start, parent_end) in enumerate(spans):
            body = document["text"][start:end]
            if not body.strip():
                continue
            chunk_id = f"{document['document_id']}:{number}"
            parent_id = f"{document['document_id']}:section:{parent_number}" if parent_number is not None else None
            chunks.append({
                "chunk_id": chunk_id,
                "parent_id": parent_id,
                "document_id": document["document_id"],
                "title": document["title"],
                "body": body,
                "text": f"{document['title']}\n{body}",
                "start": start,
                "end": end,
                "parent_start": parent_start,
                "parent_end": parent_end,
                "parent_text": document["text"][parent_start:parent_end] if parent_start is not None else None,
            })
    return chunks


def build_strategy_data(documents, strategy, embedding):
    all_chunks = make_chunks(documents, strategy)
    started = time.perf_counter()
    vectors = embedding.encode(
        [chunk["text"] for chunk in all_chunks],
        batch_size=32,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    index_ms = (time.perf_counter() - started) * 1000
    vector_by_id = {chunk["chunk_id"]: vectors[i] for i, chunk in enumerate(all_chunks)}
    return all_chunks, vector_by_id, index_ms


def query_text(row):
    history = row.get("conversation_context") or []
    prefix = "\n".join(f"{turn['role']}：{turn['content']}" for turn in history)
    return f"{prefix}\n当前问题：{row['question']}" if prefix else row["question"]


def selected_context(ranked, strategy, max_chars=CONTEXT_CHAR_BUDGET):
    selected, intervals, seen = [], defaultdict(list), set()
    used_chars = 0
    ranked_by_parent = defaultdict(list)
    for chunk in ranked:
        if strategy == "parent_child":
            ranked_by_parent[chunk["parent_id"]].append(chunk)
    ordered = []
    if strategy == "parent_child":
        for chunk in ranked:
            if chunk["parent_id"] not in seen:
                ordered.append((chunk, ranked_by_parent[chunk["parent_id"]]))
                seen.add(chunk["parent_id"])
        seen.clear()
    else:
        ordered = [(chunk, [chunk]) for chunk in ranked]
    for chunk, siblings in ordered:
        key = chunk["parent_id"] if strategy == "parent_child" else chunk["chunk_id"]
        if key in seen:
            continue
        seen.add(key)
        if strategy == "parent_child":
            parent = chunk["parent_text"]
            start, end = chunk["parent_start"], chunk["parent_end"]
            if len(parent) > max_chars:
                hit_start = min(value["start"] for value in siblings)
                hit_end = max(value["end"] for value in siblings)
                center = (hit_start + hit_end) // 2
                size = max_chars
                start = max(chunk["parent_start"], min(center - size // 2, chunk["parent_end"] - size))
                end = start + size
                body = chunk["parent_text"][start - chunk["parent_start"]:end - chunk["parent_start"]]
            else:
                body = parent
        else:
            body = chunk["body"]
            start, end = chunk["start"], chunk["end"]
        remaining = max_chars - used_chars
        if remaining <= 0:
            break
        body = body[:remaining]
        actual_end = start + len(body)
        selected.append(body)
        intervals[chunk["document_id"]].append((start, actual_end))
        used_chars += len(body)
    return selected, intervals, used_chars


def covered_fraction(block, intervals):
    length = max(1, block["end"] - block["start"])
    covered = 0
    for start, end in intervals.get(block["document_id"], []):
        covered += max(0, min(end, block["end"]) - max(start, block["start"]))
    return min(1.0, covered / length)


def block_map(documents):
    result = {}
    for document in documents:
        for block in document["blocks"]:
            result[block["id"]] = {**block, "document_id": document["document_id"]}
    return result


def metrics(row, intervals, context_chars):
    blocks = block_map(row["documents"])
    required = [blocks[value] for value in row["required_evidence"]]
    forbidden = [blocks[value] for value in row["forbidden_evidence"]]
    abstention = [blocks[value] for value in row["abstention_evidence"]]
    fractions = [covered_fraction(block, intervals) for block in required]
    forbidden_fractions = [covered_fraction(block, intervals) for block in forbidden]
    abstention_fractions = [covered_fraction(block, intervals) for block in abstention]
    threshold = 0.8
    covered = sum(value >= threshold for value in fractions)
    return {
        "evidence_recall": covered / len(required) if required else None,
        "complete_evidence": covered == len(required) if required else None,
        "required_evidence_coverage_mean": statistics.mean(fractions) if fractions else None,
        "forbidden_hit": any(value >= threshold for value in forbidden_fractions),
        "forbidden_coverage_mean": statistics.mean(forbidden_fractions) if forbidden_fractions else 0.0,
        "abstention_evidence_covered": (
            any(value >= threshold for value in abstention_fractions) if not row["answerable"] else None
        ),
        "context_chars": context_chars,
        "answerable": row["answerable"],
    }


def candidate_metrics(row, ranked):
    blocks = block_map(row["documents"])
    required = [blocks[value] for value in row["required_evidence"]]
    forbidden = [blocks[value] for value in row["forbidden_evidence"]]
    top_intervals = defaultdict(list)
    first_relevant_rank = None
    for rank_index, chunk in enumerate(ranked[:5], 1):
        top_intervals[chunk["document_id"]].append((chunk["start"], chunk["end"]))
        if first_relevant_rank is None and any(
            covered_fraction(block, {chunk["document_id"]: [(chunk["start"], chunk["end"]) ]}) >= 0.8
            for block in required
        ):
            first_relevant_rank = rank_index
    required_fractions = [covered_fraction(block, top_intervals) for block in required]
    forbidden_fractions = [covered_fraction(block, top_intervals) for block in forbidden]
    recovered = sum(value >= 0.8 for value in required_fractions)
    return {
        "candidate_recall_at_5": recovered / len(required) if required else None,
        "candidate_complete_evidence_at_5": recovered == len(required) if required else None,
        "candidate_mrr_at_5": 1 / first_relevant_rank if first_relevant_rank else 0.0,
        "candidate_forbidden_hit_at_5": any(value >= 0.8 for value in forbidden_fractions),
        "candidate_hit_at_5": bool(recovered),
    }


def summarize(rows):
    keys = (
        "evidence_recall", "complete_evidence", "required_evidence_coverage_mean",
        "forbidden_hit", "forbidden_coverage_mean", "abstention_evidence_covered",
        "context_chars", "latency_ms", "candidate_recall_at_5",
        "candidate_complete_evidence_at_5", "candidate_mrr_at_5",
        "candidate_forbidden_hit_at_5", "candidate_hit_at_5",
    )
    answerable = [row for row in rows if row["answerable"]]
    unanswerable = [row for row in rows if not row["answerable"]]
    result = {
        "cases": len(rows),
        "families": len({row["family_id"] for row in rows}),
        "answerable_cases": len(answerable),
        "unanswerable_cases": len(unanswerable),
    }
    for key in keys:
        values = [row[key] for row in rows if row.get(key) is not None]
        result[key + "_mean"] = statistics.mean(values) if values else None
    result["answerable_complete_evidence_rate"] = (
        statistics.mean(row["complete_evidence"] for row in answerable) if answerable else None
    )
    result["unanswerable_forbidden_hit_rate"] = (
        statistics.mean(row["forbidden_hit"] for row in unanswerable) if unanswerable else None
    )
    result["answerable_forbidden_hit_rate"] = (
        statistics.mean(row["forbidden_hit"] for row in answerable) if answerable else None
    )
    by_family = defaultdict(list)
    for row in rows:
        by_family[row["family_id"]].append(row)
    family_values = []
    for family_id, cases in by_family.items():
        vals = [case["evidence_recall"] for case in cases if case["evidence_recall"] is not None]
        complete = [case["complete_evidence"] for case in cases if case["answerable"]]
        family_values.append({
            "family_id": family_id,
            "evidence_recall": statistics.mean(vals) if vals else None,
            "complete_evidence_rate": statistics.mean(complete) if complete else None,
        })
    result["family_macro_evidence_recall"] = statistics.mean(
        item["evidence_recall"] for item in family_values if item["evidence_recall"] is not None
    )
    result["family_macro_complete_evidence_rate"] = statistics.mean(
        item["complete_evidence_rate"] for item in family_values
        if item["complete_evidence_rate"] is not None
    )
    return result, family_values


def run(args):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("OMP_NUM_THREADS", "2")
    from huggingface_hub import snapshot_download
    from sentence_transformers import CrossEncoder, SentenceTransformer
    from copilot.knowledge.hybrid import fuse
    from copilot.knowledge.model_catalog import MODELS
    from copilot.knowledge.retrieval import rank

    rows = [json.loads(line) for line in args.dataset.read_text().splitlines() if line.strip()]
    rows = [row for row in rows if args.split == "all" or row["split"] == args.split]
    if not rows:
        raise ValueError("NO_CASES_FOR_SPLIT")
    families = defaultdict(list)
    for row in rows:
        families[row["family_id"]].append(row)
    family_ids = {row["family_id"] for row in rows}
    if args.limit_families:
        family_ids = set(sorted(family_ids)[:args.limit_families])
        rows = [row for row in rows if row["family_id"] in family_ids]
        families = defaultdict(list)
        for row in rows:
            families[row["family_id"]].append(row)
    documents_by_id = {}
    for row in rows:
        for document in row["documents"]:
            prior = documents_by_id.setdefault(document["document_id"], document)
            if prior["text"] != document["text"]:
                raise ValueError(f"DOCUMENT_ID_CONTENT_CONFLICT:{document['document_id']}")
    corpus_documents = list(documents_by_id.values())

    embed_path = snapshot_download(
        "BAAI/bge-small-zh-v1.5", revision=MODELS["BAAI/bge-small-zh-v1.5"], local_files_only=True
    )
    rerank_path = snapshot_download(
        "BAAI/bge-reranker-base", revision=MODELS["BAAI/bge-reranker-base"], local_files_only=True
    )
    embedding = SentenceTransformer(embed_path, device=args.device, local_files_only=True, trust_remote_code=False)
    reranker = CrossEncoder(
        rerank_path, device=args.device, local_files_only=True, trust_remote_code=False, max_length=512
    )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "split": args.split,
        "cases": len(rows),
        "families": len(families),
        "corpus_documents": len(corpus_documents),
        "corpus_chars": sum(len(document["text"]) for document in corpus_documents),
        "dataset_sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
        "models": MODELS,
        "embedding_model": "BAAI/bge-small-zh-v1.5",
        "reranker_model": "BAAI/bge-reranker-base",
        "device": args.device,
        "configuration": {
            "fixed_window_chars": MAX_CHARS,
            "fixed_step_chars": FIXED_STEP,
            "paragraph_boundary_max_chars": MAX_CHARS,
            "parent_target_chars": PARENT_TARGET_CHARS,
            "parent_max_chars": PARENT_MAX_CHARS,
            "child_max_chars": CHILD_MAX_CHARS,
            "context_char_budget": CONTEXT_CHAR_BUDGET,
            "bm25_candidates": TOP_KEYWORD,
            "vector_candidates": TOP_VECTOR,
            "rrf_candidates": TOP_FUSED,
            "context_selection": "fixed/paragraph chunks directly; parent-child retrieves children then expands to matched bounded parent sections, deduplicating children by parent",
            "rrf_k": 60,
            "evidence_overlap_threshold": 0.8,
            "generation_model_calls": 0,
        },
        "strategies": {},
        "scope_note": "Synthetic retrieval-only comparison; no live shop data and no answer generation.",
    }

    for strategy in STRATEGIES:
        all_chunks, vector_by_id, index_ms = build_strategy_data(corpus_documents, strategy, embedding)
        parent_lengths = [len(chunk["parent_text"]) for chunk in all_chunks
                          if strategy == "parent_child" and chunk["parent_text"] is not None]
        results = []
        query_latencies = []
        for row in rows:
            query = query_text(row)
            chunks = all_chunks
            by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
            lexical_entries = [
                {"source_id": chunk["chunk_id"], "title": chunk["title"], "text": chunk["body"]}
                for chunk in chunks
            ]
            started = time.perf_counter()
            keyword = [entry["source_id"] for entry in rank(lexical_entries, query, TOP_KEYWORD)]
            query_vector = embedding.encode(
                ["为这个句子生成表示以用于检索相关文章：" + query[:1000]],
                normalize_embeddings=True,
                show_progress_bar=False,
            )[0]
            similarities = [
                (chunk["chunk_id"], float(np.dot(vector_by_id[chunk["chunk_id"]], query_vector)))
                for chunk in chunks
            ]
            vector = [chunk_id for chunk_id, _ in sorted(similarities, key=lambda pair: pair[1], reverse=True)[:TOP_VECTOR]]
            fused = fuse(keyword, vector, limit=TOP_FUSED)
            candidates = [by_id[chunk_id] for chunk_id in fused]
            pairs = [(query[:1000], chunk["text"]) for chunk in candidates]
            scores = reranker.predict(pairs, batch_size=16, show_progress_bar=False) if pairs else []
            ordered = [chunk for chunk, _ in sorted(zip(candidates, scores), key=lambda pair: -float(pair[1]))]
            _, intervals, context_chars = selected_context(ordered, strategy)
            latency_ms = (time.perf_counter() - started) * 1000
            query_latencies.append(latency_ms)
            results.append({
                "case_id": row["case_id"],
                "family_id": row["family_id"],
                "query_style": row.get("query_style"),
                **metrics(row, intervals, context_chars),
                **candidate_metrics(row, ordered),
                "latency_ms": latency_ms,
            })
        summary, family_summary = summarize(results)
        report["strategies"][strategy] = {
            "summary": summary,
            "index_chunks": len(all_chunks),
            "index_parents": len({chunk["parent_id"] for chunk in all_chunks if chunk["parent_id"]}),
            "mean_parent_chars": statistics.mean(parent_lengths) if parent_lengths else None,
            "index_build_ms": index_ms,
            "query_latency_p50_ms": float(np.percentile(query_latencies, 50)),
            "query_latency_p95_ms": float(np.percentile(query_latencies, 95)),
            "family_results": family_summary,
            "results": results,
        }
        print(json.dumps({"strategy": strategy, "summary": summary,
                          "index_chunks": report["strategies"][strategy]["index_chunks"],
                          "index_parents": report["strategies"][strategy]["index_parents"],
                          "index_build_ms": round(index_ms, 1)}, ensure_ascii=False), flush=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps({"output": str(args.output), "cases": len(rows), "families": len(families)}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    parser.add_argument("--limit-families", type=int, default=0)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    if args.limit_families < 0:
        parser.error("--limit-families must be >= 0")
    run(args)


if __name__ == "__main__":
    main()
