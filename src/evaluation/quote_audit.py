"""Aggregate evidence-quote occurrence audit; never judges clinical support."""

import re

from llm.response_parsing import parsed_answer


def audit_quotes(samples, outcomes):
    counts = {"responses_audited": 0, "responses_unavailable": 0,
              "diagnoses_audited": 0, "diagnoses_missing_evidence": 0,
              "quotes_checked": 0, "quotes_matched": 0, "quotes_unmatched": 0}
    for sample in samples:
        record = sample["input_record"]
        result = (outcomes.get(record["sample_id"]) or {}).get("result") or {}
        parsed = parsed_answer(result)
        if result.get("finish_reason") != "stop" or not isinstance(parsed, dict):
            counts["responses_unavailable"] += 1
            continue
        note = record["input"].get("discharge_summary")
        if not isinstance(note, str):
            counts["responses_unavailable"] += 1
            continue
        counts["responses_audited"] += 1
        normalized_note = re.sub(r"\s+", " ", note).strip()
        secondary = parsed.get("secondary_diagnoses")
        items = [parsed.get("principal_diagnosis")]
        if isinstance(secondary, list):
            items.extend(secondary)
        for item in items:
            if not isinstance(item, dict) or not item.get("code"):
                continue
            counts["diagnoses_audited"] += 1
            evidence = item.get("evidence")
            if not isinstance(evidence, list) or not evidence:
                counts["diagnoses_missing_evidence"] += 1
                continue
            for quote in evidence:
                counts["quotes_checked"] += 1
                normalized = re.sub(r"\s+", " ", quote).strip() if isinstance(quote, str) else ""
                key = "quotes_matched" if normalized and normalized in normalized_note else "quotes_unmatched"
                counts[key] += 1
    return counts
