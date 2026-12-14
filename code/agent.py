import json
import threading
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel

from media_inspector import MediaInspector


class CampaignPlanOutput(BaseModel):
    allocations_json: List[Dict[str, Any]]
    unallocated_budget_usd: float
    decision_metrics_json: List[Dict[str, Any]]
    creative_recommendations_json: List[Dict[str, Any]]
    comparisons_json: List[Dict[str, Any]]
    evidence_refs_json: List[Dict[str, Any]]
    rationale: str


SYSTEM_PROMPT = """You are an expert marketing analytics & campaign strategy agent.
Your job is to analyze a client's marketing request, campaign brief, eligible scopes, ad creatives (including multimodal image/video descriptions), delivery performance, outcome reports, secondary metric reports, A/B tests, and video segment metrics—all strictly filtered to the `as_of` cutoff date.

Follow these rules strictly:
1. **Eligibility & Limits**: Only allocate budget (`allocations_json`) to scopes where `eligible == 1`. Respect `scope.max_spend_usd` and `ad_limits.max_spend_usd` (if present). Never exceed `budget_usd`. Leave unsupported or capped budget in `unallocated_budget_usd` so that `sum(allocation_usd) + unallocated_budget_usd == budget_usd`.
2. **Primary Objective & Secondary Limit**:
   - Optimize for the client's `objective` (e.g., `cost_per_outcome`, `net_value`, `total_outcomes`, etc.) on `success_event`.
   - Enforce the `secondary_metric` limit (`secondary_operator` `secondary_limit_pct`%). If a placement fails the secondary limit (`meets_limit: false`) or has `pending`/`unavailable` secondary data that cannot establish compliance, do NOT fund it unless no compliant alternative exists and the request explicitly allows it; otherwise leave budget unallocated and explain.
3. **JSON Schema**:
   - `allocations_json`: `[{"ad_variant_id": "...", "scope": {"scope_id": "..."}, "allocation_usd": <number>}]`
   - `decision_metrics_json`: `[{"ad_variant_id": "...", "scope": {"scope_id": "..."}, "primary": {"name": "...", "value": <number|null>, "unit": "...", "status": "confirmed|pending|unavailable|partial_window|projected"}, "secondary": {"name": "...", "value": <number|null>, "unit": "percent|...", "status": "...", "operator": "<=|>=|<|>", "limit": <number>, "meets_limit": true|false|null}}]`
   - `creative_recommendations_json`: `[{"ad_variant_id": "<id or null>", "element": "...", "proposed_change": "...", "reference": "<timestamp/image detail/copy line>"}]`
   - `comparisons_json`: For completed A/B tests: `[{"status": "analyzed", "comparison_id": "...", "arms": [...], "varied": [...], "held_fixed": [...], "finding": "..."}]`. For proposed tests: `[{"status": "proposed", "comparison_id": null, "arms": [...], "varied": [...], "held_fixed": [...], "decision_rule": "..."}]` (include `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline` if prices/dates are in the request).
   - `evidence_refs_json`: `[{"source_id": "<report_id/comparison_id/ad_id/segment_report_id/limit_id>", "detail": "..."}]`
   - `rationale`: Concise explanation of how the plan fits the goal, budget, secondary limit, and what would change the plan.
4. **Accuracy**: Use only numbers, IDs, and timestamps present in the provided context. Never invent IDs or metrics.
"""


class CampaignAgent:
    def __init__(self, media_inspector: MediaInspector, model: str = "gemini-3.5-flash-lite"):
        import os
        self.media_inspector = media_inspector
        self.model = model
        keys_env = os.environ.get("GEMINI_API_KEYS", "")
        keys = [k.strip() for k in keys_env.split(",") if k.strip()]
        if keys:
            self.clients = [genai.Client(api_key=k) for k in keys]
        else:
            self.clients = [genai.Client()]
        self._client_idx = 0
        self._lock = threading.Lock()
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}

    def _compute_scope_ad_metrics(self, ctx: Dict[str, Any]) -> Dict[str, Any]:
        req = ctx["request"]
        op = req.get("secondary_operator") or "<="
        limit_pct = float(req.get("secondary_limit_pct") or 100)
        deliv_map = {d["delivery_id"]: d for d in ctx["deliveries"]}

        # Group by (ad_id, scope_id)
        agg: Dict[tuple, Dict[str, Any]] = {}
        for d in ctx["deliveries"]:
            key = (d["ad_id"], d["scope_id"])
            if key not in agg:
                agg[key] = {"spend_usd": 0.0, "impressions": 0, "clicks": 0, "outcomes": 0, "sec_num": 0, "sec_den": 0, "has_sec": False}
            agg[key]["spend_usd"] += float(d.get("spend_usd") or 0)
            agg[key]["impressions"] += int(d.get("impressions") or 0)
            agg[key]["clicks"] += int(d.get("clicks") or 0)

        success_event = req.get("success_event")
        for r in ctx["outcome_reports"]:
            d = deliv_map.get(r["delivery_id"])
            if not d:
                continue
            if r.get("event") == success_event and r.get("count") is not None:
                key = (d["ad_id"], d["scope_id"])
                agg[key]["outcomes"] += int(r["count"])

        sec_metric = req.get("secondary_metric")
        for r in ctx["secondary_reports"]:
            d = deliv_map.get(r["delivery_id"])
            if not d:
                continue
            if r.get("metric") == sec_metric and r.get("numerator") is not None and r.get("denominator"):
                key = (d["ad_id"], d["scope_id"])
                agg[key]["sec_num"] += int(r["numerator"])
                agg[key]["sec_den"] += int(r["denominator"])
                agg[key]["has_sec"] = True

        summary = []
        for (ad_id, scope_id), v in agg.items():
            cpo = round(v["spend_usd"] / v["outcomes"], 4) if v["outcomes"] > 0 else None
            sec_pct = round(100.0 * v["sec_num"] / v["sec_den"], 4) if v["sec_den"] > 0 else None
            meets = None
            if sec_pct is not None:
                if op == "<=":
                    meets = sec_pct <= limit_pct
                elif op == "<":
                    meets = sec_pct < limit_pct
                elif op == ">=":
                    meets = sec_pct >= limit_pct
                elif op == ">":
                    meets = sec_pct > limit_pct
            summary.append({
                "ad_id": ad_id,
                "scope_id": scope_id,
                "spend_usd": round(v["spend_usd"], 2),
                "impressions": v["impressions"],
                "clicks": v["clicks"],
                "confirmed_outcomes": v["outcomes"],
                "cost_per_outcome_usd": cpo,
                "secondary_rate_pct": sec_pct,
                "secondary_meets_limit": meets,
            })
        return {"precomputed_scope_ad_metrics": summary}

    def _build_prompt(self, ctx: Dict[str, Any]) -> str:
        req = ctx["request"]
        # Inspect media for ads in this campaign (cached)
        ads_enriched = []
        for ad in ctx["ads"]:
            ad_copy = dict(ad)
            if ad_copy.get("media_path"):
                ad_copy["media_description"] = self.media_inspector.inspect(ad_copy["media_path"])
            ads_enriched.append(ad_copy)

        payload = {
            "request": req,
            "campaign_brief": ctx["brief"],
            "scopes": ctx["scopes"],
            "ad_limits": ctx["ad_limits"],
            "ads": ads_enriched,
            "deliveries": ctx["deliveries"],
            "outcome_reports": ctx["outcome_reports"],
            "secondary_reports": ctx["secondary_reports"],
            "ab_tests": ctx["ab_tests"],
            "video_segment_metrics": ctx["video_segments"],
            "peer_deliveries": ctx["peer_deliveries"],
            **self._compute_scope_ad_metrics(ctx),
        }
        return (
            "Analyze the following campaign case context (already filtered to `as_of`) and produce the structured JSON campaign plan.\n\n"
            + json.dumps(payload, indent=2, default=str)
        )

    def _post_validate(self, result: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        req = ctx["request"]
        budget = float(req["budget_usd"])
        eligible_scopes = {s["scope_id"]: s for s in ctx["scopes"] if s.get("eligible") == 1}
        ad_lim_map = {
            l["ad_id"]: float(l["max_spend_usd"])
            for l in ctx.get("ad_limits", [])
            if l.get("max_spend_usd") is not None
        }
        precomputed = self._compute_scope_ad_metrics(ctx)["precomputed_scope_ad_metrics"]
        sec_ok_map = {
            (m["ad_id"], m["scope_id"]): (m["secondary_meets_limit"], m["spend_usd"])
            for m in precomputed
        }
        dm_list = result.get("decision_metrics_json") or []
        dm_sec_bad = {
            m.get("ad_variant_id")
            for m in dm_list
            if ((m.get("secondary") or {}).get("meets_limit") is False)
        }

        allocs = result.get("allocations_json") or []
        valid_allocs = []
        total_alloc = 0.0
        for a in allocs:
            sc = a.get("scope") or {}
            sid = sc.get("scope_id")
            ad_id = a.get("ad_variant_id")
            amt = float(a.get("allocation_usd") or 0)
            if ad_id in dm_sec_bad:
                continue
            if (ad_id, sid) in sec_ok_map:
                meets, spend = sec_ok_map[(ad_id, sid)]
                if meets is False or (spend > 0 and meets is None):
                    continue
            if sid in eligible_scopes and amt > 0:
                max_s = eligible_scopes[sid].get("max_spend_usd")
                if max_s is not None and amt > float(max_s):
                    amt = float(max_s)
                if ad_id in ad_lim_map and amt > ad_lim_map[ad_id]:
                    amt = ad_lim_map[ad_id]
                if total_alloc + amt > budget:
                    amt = max(0.0, round(budget - total_alloc, 2))
                if amt > 0:
                    a["allocation_usd"] = round(amt, 2) if amt % 1 else int(amt)
                    valid_allocs.append(a)
                    total_alloc += amt

        unalloc = round(max(0.0, budget - total_alloc), 2)
        if unalloc % 1 == 0:
            unalloc = int(unalloc)

        ev_refs = [
            e for e in (result.get("evidence_refs_json") or [])
            if e.get("source_id") not in ("precomputed_scope_ad_metrics", "precomputed-scope-ad-metrics")
        ]
        comps = result.get("comparisons_json") or []
        for c in comps:
            if c.get("status") == "proposed" and c.get("estimated_cost_usd") is not None and c.get("available_for_test_usd") is not None:
                c["fits_budget"] = float(c["estimated_cost_usd"]) <= float(c["available_for_test_usd"])

        rationale = (result.get("rationale") or "").strip()
        if not rationale:
            ev_ids = [e.get("source_id") for e in ev_refs if e.get("source_id")][:4]
            ev_str = f" Evidence: {', '.join(ev_ids)}." if ev_ids else ""
            if valid_allocs:
                parts = [f"{a.get('ad_variant_id')} in {(a.get('scope') or {}).get('scope_id')} (${a.get('allocation_usd')})" for a in valid_allocs]
                rationale = f"Allocated budget to {', '.join(parts)} with ${unalloc} unallocated based on eligible scopes, ad limits, and secondary metric constraints.{ev_str}"
            else:
                rationale = f"Left ${unalloc} unallocated as no eligible ad met all performance and secondary metric constraints.{ev_str}"

        return {
            "case_id": req["case_id"],
            "allocations_json": json.dumps(valid_allocs, ensure_ascii=False),
            "unallocated_budget_usd": unalloc,
            "decision_metrics_json": json.dumps(dm_list, ensure_ascii=False),
            "creative_recommendations_json": json.dumps(result.get("creative_recommendations_json") or [], ensure_ascii=False),
            "comparisons_json": json.dumps(comps, ensure_ascii=False),
            "evidence_refs_json": json.dumps(ev_refs, ensure_ascii=False),
            "rationale": rationale,
        }

    def run_case(self, ctx: Dict[str, Any]) -> Dict[str, Any]:
        import os
        import time
        import urllib.request

        prompt = self._build_prompt(ctx)
        hf_model = os.environ.get("HF_MODEL", "").strip()
        if hf_model:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer

            with self._lock:
                if not hasattr(self, "_hf_pipe"):
                    tok = AutoTokenizer.from_pretrained(hf_model)
                    mdl = AutoModelForCausalLM.from_pretrained(
                        hf_model,
                        torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
                        device_map="auto",
                    )
                    self._hf_pipe = (tok, mdl)
                tok, mdl = self._hf_pipe
            msgs = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ]
            text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            inputs = tok([text], return_tensors="pt").to(mdl.device)
            with torch.no_grad():
                out = mdl.generate(**inputs, max_new_tokens=2048, temperature=0.1, do_sample=True)
            gen = tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()
            if "```json" in gen:
                gen = gen.split("```json", 1)[1].split("```", 1)[0].strip()
            parsed = json.loads(gen)
            return self._post_validate(parsed, ctx)

        local_url = os.environ.get("LOCAL_LLM_URL", "").strip()
        or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        groq_key = os.environ.get("GROQ_API_KEY", "").strip()
        if local_url or or_key or groq_key:
            if local_url:
                url = local_url
                api_key = ""
                model_name = os.environ.get("LOCAL_LLM_MODEL", "qwen2.5:7b").strip()
            else:
                url = "https://openrouter.ai/api/v1/chat/completions" if or_key else "https://api.groq.com/openai/v1/chat/completions"
                api_key = or_key if or_key else groq_key
                model_name = "google/gemini-2.5-flash" if or_key else "llama-3.3-70b-versatile"
            body = json.dumps({
                "model": model_name,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
            }).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "python-urllib/3.11",
            }
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
            last_err = None
            for attempt in range(5):
                try:
                    req = urllib.request.Request(
                        url,
                        data=body,
                        headers=headers,
                    )
                    with urllib.request.urlopen(req, timeout=300) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    raw_content = data["choices"][0]["message"]["content"]
                    if "<think>" in raw_content:
                        import re
                        raw_content = re.sub(r"<think>.*?</think>", "", raw_content, flags=re.DOTALL).strip()
                    parsed = json.loads(raw_content)
                    um = data.get("usage") or {}
                    with self._lock:
                        self.usage["calls"] += 1
                        self.usage["input_tokens"] += int(um.get("prompt_tokens") or 0)
                        self.usage["output_tokens"] += int(um.get("completion_tokens") or 0)
                    return self._post_validate(parsed, ctx)
                except Exception as e:
                    last_err = e
                    time.sleep(2 * (attempt + 1))
            raise last_err or RuntimeError("OpenRouter request failed")

        last_err = None
        for attempt in range(7):
            with self._lock:
                client = self.clients[self._client_idx % len(self.clients)]
                self._client_idx += 1
            try:
                print(f"[agent] calling {self.model} (attempt {attempt + 1})", flush=True)
                resp = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                break
            except Exception as e:
                last_err = e
                err_s = str(e)
                print(f"[agent] error on attempt {attempt + 1}: {err_s[:200]}", flush=True)
                if "429" in err_s or "RESOURCE_EXHAUSTED" in err_s or "503" in err_s or "UNAVAILABLE" in err_s:
                    wait_s = min(65, 10 * (attempt + 1))
                    time.sleep(wait_s)
                else:
                    raise
        else:
            raise last_err or RuntimeError("Request failed")
        um = getattr(resp, "usage_metadata", None)
        with self._lock:
            if um:
                self.usage["calls"] += 1
                self.usage["input_tokens"] += getattr(um, "prompt_token_count", 0) or 0
                self.usage["output_tokens"] += getattr(um, "candidates_token_count", 0) or 0

        parsed = json.loads(resp.text)
        return self._post_validate(parsed, ctx)
