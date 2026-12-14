import csv
import json
import os
from typing import Any, Dict, List

from data_loader import DataLoader


def evaluate_predictions(requests_csv: str, predictions_csv: str, output_md: str) -> Dict[str, int]:
    loader = DataLoader("dataset")
    with open(requests_csv, "r", encoding="utf-8") as f:
        reqs = {r["case_id"]: r for r in csv.DictReader(f)}

    with open(predictions_csv, "r", encoding="utf-8") as f:
        preds = list(csv.DictReader(f))

    verdicts: List[str] = []
    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}

    for row in preds:
        cid = row["case_id"]
        req = reqs.get(cid)
        if not req:
            counts["FAIL"] += 1
            verdicts.append(f"| {cid} | FAIL | Unknown case_id |")
            continue

        ctx = loader.get_case_context(req)
        issues: List[str] = []

        # 1. Decision: budget conservation & scope eligibility
        try:
            allocs = json.loads(row["allocations_json"])
            unalloc = float(row["unallocated_budget_usd"])
            budget = float(req["budget_usd"])
            total_alloc = sum(float(a.get("allocation_usd", 0)) for a in allocs)
            if abs((total_alloc + unalloc) - budget) > 0.05:
                issues.append(f"Budget mismatch: {total_alloc}+{unalloc} != {budget}")

            eligible_map = {s["scope_id"]: s for s in ctx["scopes"] if s.get("eligible") == 1}
            ad_lim_map = {
                l["ad_id"]: float(l["max_spend_usd"])
                for l in ctx.get("ad_limits", [])
                if l.get("max_spend_usd") is not None
            }
            for a in allocs:
                sid = (a.get("scope") or {}).get("scope_id")
                aid = a.get("ad_variant_id")
                if sid not in eligible_map:
                    issues.append(f"Ineligible scope {sid}")
                else:
                    max_s = eligible_map[sid].get("max_spend_usd")
                    if max_s is not None and float(a.get("allocation_usd", 0)) > float(max_s) + 0.01:
                        issues.append(f"Exceeded scope {sid} max_spend_usd {max_s}")
                if aid in ad_lim_map and float(a.get("allocation_usd", 0)) > ad_lim_map[aid] + 0.01:
                    issues.append(f"Exceeded ad {aid} max_spend_usd {ad_lim_map[aid]}")
        except Exception as e:
            issues.append(f"Invalid allocations_json: {e}")

        # 2. Evidence: check source_ids exist in as_of-filtered context
        try:
            ev_refs = json.loads(row["evidence_refs_json"])
            valid_ids = (
                {r["report_id"] for r in ctx["outcome_reports"]}
                | {r["report_id"] for r in ctx["secondary_reports"]}
                | {r["comparison_id"] for r in ctx["ab_tests"]}
                | {r["ad_id"] for r in ctx["ads"]}
                | {r["segment_report_id"] for r in ctx["video_segments"]}
                | {r["limit_id"] for r in ctx["ad_limits"]}
                | {r["delivery_id"] for r in ctx["deliveries"]}
                | {r["delivery_id"] for r in ctx["peer_deliveries"]}
                | {r["scope_id"] for r in ctx["scopes"]}
                | {req["campaign_id"], cid}
            )
            bad_refs = [e.get("source_id") for e in ev_refs if e.get("source_id") and e.get("source_id") not in valid_ids]
            if bad_refs:
                issues.append(f"Unverified source_ids: {bad_refs[:3]}")
        except Exception as e:
            issues.append(f"Invalid evidence_refs_json: {e}")

        # 3. Reasoning: check decision_metrics_json & comparisons_json parse cleanly
        for col in ("decision_metrics_json", "creative_recommendations_json", "comparisons_json"):
            try:
                val = json.loads(row[col])
                if not isinstance(val, list):
                    issues.append(f"{col} is not a JSON array")
            except Exception as e:
                issues.append(f"Invalid {col}: {e}")

        if not (row.get("rationale") or "").strip():
            issues.append("Empty rationale")

        if any("Budget mismatch" in i or "Ineligible" in i or "Invalid" in i for i in issues):
            status = "FAIL"
        elif issues:
            status = "WARN"
        else:
            status = "PASS"

        counts[status] += 1
        note = "; ".join(issues) if issues else "Evidence, reasoning, and decision checks passed."
        verdicts.append(f"| {cid} | {status} | {note} |")

    os.makedirs(os.path.dirname(output_md), exist_ok=True)
    with open(output_md, "w", encoding="utf-8") as f:
        f.write("# Agent Evaluation Report\n\n")
        f.write(f"- **Total Cases**: {len(preds)}\n")
        f.write(f"- **PASS**: {counts['PASS']}\n")
        f.write(f"- **WARN**: {counts['WARN']}\n")
        f.write(f"- **FAIL**: {counts['FAIL']}\n\n")
        f.write("| case_id | verdict | notes |\n")
        f.write("| --- | --- | --- |\n")
        f.write("\n".join(verdicts) + "\n")

    return counts
