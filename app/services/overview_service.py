"""经营总览看板与多维 OLAP 业务服务。"""
from __future__ import annotations

import json
from typing import Any

from app import config
from app.analytics.overview_metrics import (
    OverviewQueryFilter,
    build_overview_payload_for_dataset,
    get_overview_filter_options,
    query_overview_scenes,
)
from app.core.tenant_context import TenantContext, TenantStore
from app.ui.overview_dashboard import build_payload as ovd_build_payload


class OverviewService:
    """租户隔离的经营总览 ECharts 载荷与 OLAP 5 场景查询服务。"""

    def __init__(self, store: TenantStore) -> None:
        self.store = store

    def _resolve_ds(self, ctx: TenantContext, dataset_id: str | None) -> dict[str, Any]:
        if dataset_id:
            return self.store.get_dataset(ctx, dataset_id)
        return self.store.ensure_builtin_dataset(ctx)

    def get_dashboard(self, ctx: TenantContext, dataset_id: str | None = None) -> dict[str, Any]:
        ds = self._resolve_ds(ctx, dataset_id)
        pack = ds.get("schema_pack", "builtin")
        metrics_path = (
            config.resolve_knowledge_file("metrics.json", "olist")
            if pack == "olist"
            else (config.SQL_METRICS_PATH if pack == "builtin" else config.WIDE_METRICS_PATH)
        )
        payload = build_overview_payload_for_dataset(
            db_path=ds["db_path"],
            metrics_path=metrics_path,
            artifacts_dir=ds["artifacts_dir"],
        )
        echarts_json = ovd_build_payload(
            charts=payload["plotly_charts"],
            status=payload["basis_label"],
            footnote=payload["footnote"],
            governed_kpis=payload["kpis"],
        )
        data = json.loads(echarts_json)
        data["dataset"] = {
            "id": ds["id"],
            "name": ds["name"],
            "schema_pack": pack,
            "row_count": ds["row_count"],
        }
        return data

    def get_filter_options(self, ctx: TenantContext, dataset_id: str | None = None) -> dict[str, Any]:
        ds = self._resolve_ds(ctx, dataset_id)
        opts = get_overview_filter_options(
            db_path=ds["db_path"],
            schema_pack=ds.get("schema_pack", "builtin"),
        )
        return {"dataset_id": ds["id"], "schema_pack": ds.get("schema_pack", "builtin"), **opts}

    def query_scenes(
        self,
        ctx: TenantContext,
        *,
        dataset_id: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        time_grain: str = "month",
        channel: str | None = None,
        region: str | None = None,
        category: str | None = None,
    ) -> dict[str, Any]:
        ds = self._resolve_ds(ctx, dataset_id)
        flt = OverviewQueryFilter(
            date_from=(date_from or "").strip() or None,
            date_to=(date_to or "").strip() or None,
            time_grain=time_grain or "month",
            channel=None if (channel in (None, "", "全部")) else channel,
            region=None if (region in (None, "", "全部")) else region,
            category=None if (category in (None, "", "全部")) else category,
        )
        res = query_overview_scenes(
            db_path=ds["db_path"],
            artifacts_dir=ds["artifacts_dir"],
            schema_pack=ds.get("schema_pack", "builtin"),
            filters=flt,
        )
        return {"dataset_id": ds["id"], "schema_pack": ds.get("schema_pack", "builtin"), **res}
