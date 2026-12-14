import argparse
import csv
import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from agent import CampaignAgent
from data_loader import DataLoader
from evaluation.evaluator import evaluate_predictions
from media_inspector import MediaInspector

OUTPUT_FIELDNAMES = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def write_usage_report(
    path: str,
    num_requests: int,
    agent_model: str,
    agent_usage: dict,
    media_model: str,
    media_usage: dict,
) -> None:
    # Gemini 2.5 Flash pricing (approx $0.15 / 1M input, $0.60 / 1M output)
    in_price = 0.15 / 1_000_000
    out_price = 0.60 / 1_000_000

    a_in = agent_usage["input_tokens"]
    a_out = agent_usage["output_tokens"]
    a_tot = a_in + a_out
    a_cost = a_in * in_price + a_out * out_price

    m_in = media_usage["input_tokens"]
    m_out = media_usage["output_tokens"]
    m_tot = m_in + m_out
    m_cost = m_in * in_price + m_out * out_price

    tot_tokens = a_tot + m_tot
    tot_cost = a_cost + m_cost
    avg_tokens = tot_tokens / max(1, num_requests)
    avg_cost = tot_cost / max(1, num_requests)

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("# Token Usage and Cost Analysis\n\n")
        f.write(f"- **Requests Processed**: {num_requests}\n")
        f.write(f"- **Total Tokens**: {tot_tokens:,}\n")
        f.write(f"- **Average Tokens per Request**: {avg_tokens:,.1f}\n")
        f.write(f"- **Estimated Total Cost**: ${tot_cost:.4f}\n")
        f.write(f"- **Estimated Cost per Request**: ${avg_cost:.6f}\n\n")
        f.write("## Per-Model Breakdown\n\n")
        f.write("| Component | Provider | Model | Calls | Input Tokens | Output Tokens | Total Tokens | Est. Cost (USD) |\n")
        f.write("| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |\n")
        f.write(
            f"| Campaign Agent | Google | {agent_model} | {agent_usage['calls']} | {a_in:,} | {a_out:,} | {a_tot:,} | ${a_cost:.4f} |\n"
        )
        f.write(
            f"| Media Inspector | Google | {media_model} | {media_usage['calls']} | {m_in:,} | {m_out:,} | {m_tot:,} | ${m_cost:.4f} |\n"
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="dataset/marketing_requests.csv")
    parser.add_argument("--output", default="output.csv")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    loader = DataLoader("dataset")
    media_inspector = MediaInspector("dataset", "code/media_cache.json")
    agent = CampaignAgent(media_inspector)

    with open(args.input, "r", encoding="utf-8") as f:
        requests = list(csv.DictReader(f))
    if args.limit > 0:
        requests = requests[: args.limit]

    ckpt_path = "code/checkpoint.jsonl"
    done_map = {}
    if os.path.exists(ckpt_path):
        with open(ckpt_path, "r", encoding="utf-8") as cf:
            for line in cf:
                if line.strip():
                    rec = json.loads(line)
                    done_map[rec["case_id"]] = rec
        print(f"Resumed {len(done_map)} cases from {ckpt_path}", flush=True)

    results = [None] * len(requests)
    pending = []
    for i, r in enumerate(requests):
        if r["case_id"] in done_map:
            results[i] = done_map[r["case_id"]]
        else:
            pending.append((i, r))

    ckpt_lock = threading.Lock()

    def process(idx: int, req: dict):
        ctx = loader.get_case_context(req)
        res = agent.run_case(ctx)
        with ckpt_lock, open(ckpt_path, "a", encoding="utf-8") as cf:
            cf.write(json.dumps(res, ensure_ascii=False) + "\n")
        return idx, res

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = [ex.submit(process, i, r) for i, r in pending]
        done = len(requests) - len(pending)
        for fut in as_completed(futures):
            idx, res = fut.result()
            results[idx] = res
            done += 1
            if done % 10 == 0 or done == len(requests):
                print(f"Processed {done}/{len(requests)} cases...", flush=True)

    with open(args.output, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_FIELDNAMES)
        writer.writeheader()
        writer.writerows(results)

    eval_counts = evaluate_predictions(args.input, args.output, "code/evaluation/evaluation.md")
    write_usage_report(
        "code/evaluation/usage_report.md",
        len(requests),
        agent.model,
        agent.usage,
        media_inspector.model,
        media_inspector.usage,
    )
    print(f"Done! Output: {args.output} | Eval: {eval_counts}")


if __name__ == "__main__":
    main()
