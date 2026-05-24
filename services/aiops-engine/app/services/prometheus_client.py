"""AIOps Engine — Prometheus Client Service
Wrapper around the Prometheus HTTP API for metric queries.
Used by anomaly detection and capacity forecasting.
"""
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)


class PrometheusClient:
    """Async Prometheus HTTP API client."""

    def __init__(self, base_url: str = ""):
        self.base_url = base_url or settings.PROMETHEUS_URL
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if not self._client:
            self._client = httpx.AsyncClient(
                base_url=self.base_url, timeout=30.0
            )
        return self._client

    async def query(self, promql: str) -> Optional[float]:
        """Execute an instant query and return scalar value."""
        try:
            resp = await self._get_client().get(
                "/api/v1/query", params={"query": promql}
            )
            data = resp.json()
            if data["status"] == "success" and data["data"]["result"]:
                return float(data["data"]["result"][0]["value"][1])
        except Exception as e:
            logger.warning(f"Prometheus query failed [{promql[:60]}]: {e}")
        return None

    async def query_range(
        self,
        promql: str,
        start: datetime,
        end: datetime,
        step: str = "60s",
    ) -> List[Dict[str, Any]]:
        """Execute a range query and return time-series data."""
        try:
            resp = await self._get_client().get(
                "/api/v1/query_range",
                params={
                    "query": promql,
                    "start": start.timestamp(),
                    "end": end.timestamp(),
                    "step": step,
                },
            )
            data = resp.json()
            if data["status"] == "success":
                return data["data"].get("result", [])
        except Exception as e:
            logger.warning(f"Prometheus range query failed: {e}")
        return []

    async def get_error_rate(self, namespace: str, window: str = "5m") -> float:
        """Get HTTP error rate for a namespace."""
        result = await self.query(
            f'sum(rate(http_requests_total{{namespace="{namespace}",status=~"5.."}}[{window}])) '
            f'/ sum(rate(http_requests_total{{namespace="{namespace}"}}[{window}]))'
        )
        return result or 0.0

    async def get_p99_latency(self, namespace: str, window: str = "5m") -> float:
        """Get P99 latency in seconds for a namespace."""
        result = await self.query(
            f'histogram_quantile(0.99, sum(rate(http_request_duration_seconds_bucket'
            f'{{namespace="{namespace}"}}[{window}])) by (le))'
        )
        return result or 0.0

    async def get_cpu_usage(self, namespace: str, window: str = "5m") -> float:
        """Get CPU usage ratio for a namespace."""
        result = await self.query(
            f'sum(rate(container_cpu_usage_seconds_total{{namespace="{namespace}"}}[{window}]))'
        )
        return result or 0.0

    async def close(self):
        if self._client:
            await self._client.aclose()
