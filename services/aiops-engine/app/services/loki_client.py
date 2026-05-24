"""AIOps Engine — Loki Client Service
Fetches logs from Grafana Loki for AI analysis.
Supports: label-based queries, time range filtering, streaming.
"""
import logging
from datetime import datetime, timedelta
from typing import List, Optional
import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)


class LokiClient:
    """Async Grafana Loki HTTP API client."""

    def __init__(self, base_url: str = ""):
        self.base_url = base_url or settings.LOKI_URL
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if not self._client:
            self._client = httpx.AsyncClient(base_url=self.base_url, timeout=30.0)
        return self._client

    async def query_logs(
        self,
        namespace: str,
        service: str,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        limit: int = 500,
        level: str = "",
    ) -> List[str]:
        """
        Fetch log lines from Loki for a given service/namespace.

        Args:
            namespace: Kubernetes namespace
            service:   Service name (maps to container label)
            start:     Start time (default: 1 hour ago)
            end:       End time (default: now)
            limit:     Maximum number of log lines to return
            level:     Log level filter (error, warn, info — empty = all)
        """
        if not end:
            end = datetime.utcnow()
        if not start:
            start = end - timedelta(hours=1)

        # Build LogQL query
        label_filter = f'{{namespace="{namespace}",container="{service}"}}'
        if level:
            label_filter += f' | json | level=~"(?i){level}"'
        else:
            label_filter += ' | json'

        try:
            resp = await self._get_client().get(
                "/loki/api/v1/query_range",
                params={
                    "query":     label_filter,
                    "start":     int(start.timestamp() * 1e9),   # nanoseconds
                    "end":       int(end.timestamp() * 1e9),
                    "limit":     limit,
                    "direction": "backward",
                },
            )
            if resp.status_code != 200:
                logger.warning(f"Loki returned {resp.status_code}: {resp.text[:200]}")
                return []

            data = resp.json()
            lines = []
            for stream in data.get("data", {}).get("result", []):
                for ts, log_line in stream.get("values", []):
                    lines.append(log_line)

            # Return in chronological order
            return list(reversed(lines))

        except Exception as e:
            logger.warning(f"Loki query failed for {namespace}/{service}: {e}")
            return []

    async def get_error_logs(
        self, namespace: str, service: str, window_minutes: int = 30
    ) -> List[str]:
        """Convenience method to fetch only ERROR-level logs."""
        end   = datetime.utcnow()
        start = end - timedelta(minutes=window_minutes)
        return await self.query_logs(
            namespace=namespace, service=service,
            start=start, end=end, limit=200, level="error",
        )

    async def close(self):
        if self._client:
            await self._client.aclose()
