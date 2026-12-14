import csv
import glob
import os
import re
import sqlite3
from typing import Any, Dict, List, Optional


class DataLoader:
    """Loads campaign briefs, SQLite tables, and builds as_of-filtered case contexts."""

    def __init__(self, dataset_dir: str = "dataset"):
        self.dataset_dir = dataset_dir
        self.briefs = self._load_briefs()

    def _load_briefs(self) -> Dict[str, str]:
        briefs: Dict[str, str] = {}
        pattern = os.path.join(self.dataset_dir, "campaign_briefs", "*.md")
        for path in glob.glob(pattern):
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            m = re.search(r"Campaign ID\*\*\s*`([^`]+)`", text)
            if m:
                briefs[m.group(1)] = text
        return briefs

    def _query(self, db_name: str, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        db_path = os.path.join(self.dataset_dir, db_name)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_case_context(self, req: Dict[str, Any]) -> Dict[str, Any]:
        case_id = req["case_id"]
        campaign_id = req["campaign_id"]
        as_of = req["as_of"]

        brief = self.briefs.get(campaign_id, "")

        # 1. Scopes for this case
        scopes = self._query(
            "case_scopes.sqlite",
            "SELECT * FROM case_scopes WHERE case_id = ?",
            (case_id,),
        )
        scope_ids = [s["scope_id"] for s in scopes]

        # 2. Ads for this campaign (campaign + peer)
        ads = self._query(
            "ads.sqlite",
            "SELECT * FROM ads WHERE campaign_id = ?",
            (campaign_id,),
        )
        ad_ids = [a["ad_id"] for a in ads]

        # 3. Ad limits for these scopes/ads effective & reported by as_of
        ad_limits: List[Dict[str, Any]] = []
        if scope_ids and ad_ids:
            s_ph = ",".join("?" * len(scope_ids))
            a_ph = ",".join("?" * len(ad_ids))
            ad_limits = self._query(
                "ad_limits.sqlite",
                f"""
                SELECT * FROM ad_limits
                WHERE scope_id IN ({s_ph}) AND ad_id IN ({a_ph})
                  AND effective_on <= ? AND reported_on <= ?
                """,
                tuple(scope_ids + ad_ids + [as_of, as_of]),
            )

        # 4. Deliveries for these scopes (and also peer deliveries for peer ads in this campaign)
        deliveries: List[Dict[str, Any]] = []
        if scope_ids:
            s_ph = ",".join("?" * len(scope_ids))
            deliveries = self._query(
                "delivery_report.sqlite",
                f"""
                SELECT * FROM delivery_report
                WHERE scope_id IN ({s_ph}) AND delivery_date <= ?
                """,
                tuple(scope_ids + [as_of]),
            )

        # Also fetch peer deliveries for peer ads in this campaign
        peer_ad_ids = [a["ad_id"] for a in ads if a["ad_source"] == "peer"]
        peer_deliveries: List[Dict[str, Any]] = []
        if peer_ad_ids:
            p_ph = ",".join("?" * len(peer_ad_ids))
            peer_deliveries = self._query(
                "delivery_report.sqlite",
                f"""
                SELECT * FROM delivery_report
                WHERE ad_id IN ({p_ph}) AND delivery_date <= ?
                """,
                tuple(peer_ad_ids + [as_of]),
            )
            # Attach scope info for peer deliveries from case_scopes.sqlite
            if peer_deliveries:
                p_scope_ids = list({d["scope_id"] for d in peer_deliveries})
                ps_ph = ",".join("?" * len(p_scope_ids))
                p_scopes = self._query(
                    "case_scopes.sqlite",
                    f"SELECT * FROM case_scopes WHERE scope_id IN ({ps_ph})",
                    tuple(p_scope_ids),
                )
                p_scope_map = {s["scope_id"]: s for s in p_scopes}
                for d in peer_deliveries:
                    sc = p_scope_map.get(d["scope_id"], {})
                    for k in ("country", "region", "audience", "platform", "channel", "device", "os", "language", "age_band"):
                        d[k] = sc.get(k)

        all_delivery_ids = list({d["delivery_id"] for d in deliveries + peer_deliveries})

        outcome_reports: List[Dict[str, Any]] = []
        secondary_reports: List[Dict[str, Any]] = []
        ab_tests: List[Dict[str, Any]] = []
        video_segments: List[Dict[str, Any]] = []

        if all_delivery_ids:
            d_ph = ",".join("?" * len(all_delivery_ids))
            outcome_reports = self._query(
                "outcome_reports.sqlite",
                f"SELECT * FROM outcome_reports WHERE delivery_id IN ({d_ph}) AND reported_on <= ?",
                tuple(all_delivery_ids + [as_of]),
            )
            secondary_reports = self._query(
                "secondary_reports.sqlite",
                f"SELECT * FROM secondary_reports WHERE delivery_id IN ({d_ph}) AND reported_on <= ?",
                tuple(all_delivery_ids + [as_of]),
            )
            ab_tests = self._query(
                "ab_tests.sqlite",
                f"SELECT * FROM ab_tests WHERE delivery_id IN ({d_ph}) AND reported_on <= ?",
                tuple(all_delivery_ids + [as_of]),
            )
            video_segments = self._query(
                "video_segment_metrics.sqlite",
                f"SELECT * FROM video_segment_metrics WHERE delivery_id IN ({d_ph}) AND reported_on <= ?",
                tuple(all_delivery_ids + [as_of]),
            )

        return {
            "request": req,
            "brief": brief,
            "scopes": scopes,
            "ads": ads,
            "ad_limits": ad_limits,
            "deliveries": deliveries,
            "peer_deliveries": peer_deliveries,
            "outcome_reports": outcome_reports,
            "secondary_reports": secondary_reports,
            "ab_tests": ab_tests,
            "video_segments": video_segments,
        }
