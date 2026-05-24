"""
AIOps Engine — Anomaly Detection Service
ML-based anomaly detection using Isolation Forest and Z-score analysis.
Detects: latency spikes, error rate anomalies, memory leaks, CPU runaway.
"""

import logging
import numpy as np
import asyncio
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

try:
    from sklearn.ensemble import IsolationForest
    from sklearn.preprocessing import StandardScaler
    HAS_SKLEARN = True
except ImportError:
    HAS_SKLEARN = False
import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class AnomalyDetectionService:
    """
    Multi-model anomaly detection:
    1. Isolation Forest  — unsupervised, good for multivariate anomalies
    2. Z-score analysis  — simple, explainable, good for sudden spikes
    3. Rate-of-change    — detects memory leaks and gradual degradation
    """

    def __init__(self):
        self._models: Dict[str, IsolationForest] = {}
        self._scalers: Dict[str, StandardScaler] = {}
        self._initialized = False
        self._http_client: Optional[httpx.AsyncClient] = None

    async def load_models(self):
        """Initialize models with default hyperparameters. Models retrain online."""
        self._http_client = httpx.AsyncClient(timeout=30.0)

        # Default Isolation Forest configuration
        # contamination=0.05 means we expect ~5% anomalies in training data
        default_config = dict(
            n_estimators=100,
            contamination=0.05,
            random_state=42,
            n_jobs=-1,
        )

        for service in ["frontend", "auth-service", "payment-service",
                        "notification-service", "aiops-engine"]:
            if HAS_SKLEARN:
                self._models[service] = IsolationForest(**default_config)
                self._scalers[service] = StandardScaler()
            else:
                self._models[service] = None
                self._scalers[service] = None

        self._initialized = True
        logger.info("Anomaly detection models initialized")

    async def detect_anomalies(
        self,
        service: str,
        namespace: str,
        current_metrics: Dict[str, float],
        window_minutes: int = 60,
    ) -> Dict[str, Any]:
        """
        Run full anomaly detection pipeline on current metrics.
        Fetches historical baseline from Prometheus, then scores the current point.

        Returns:
            {
                "is_anomaly": bool,
                "anomaly_score": float,    # -1.0 (normal) to 1.0 (very anomalous)
                "method": str,
                "anomalous_metrics": list,
                "z_scores": dict,
                "explanation": str,
            }
        """
        # 1. Fetch historical data from Prometheus for baseline
        historical = await self._fetch_prometheus_history(
            service=service,
            namespace=namespace,
            window_minutes=window_minutes,
        )

        if not HAS_SKLEARN or not historical or len(historical) < 10:
            logger.warning(f"Bypassing Isolation Forest (scikit-learn unavailable={not HAS_SKLEARN}) or insufficient data for {service}, using z-score only")
            return await self._zscore_detection(current_metrics, historical or [])

        # 2. Extract feature vectors
        feature_names = sorted(current_metrics.keys())
        X_hist = np.array([
            [row.get(f, 0.0) for f in feature_names]
            for row in historical
        ])
        X_current = np.array([[current_metrics.get(f, 0.0) for f in feature_names]])

        # 3. Fit Isolation Forest on historical data (online/incremental approach)
        model = self._models.get(service, IsolationForest(contamination=0.05, random_state=42))
        scaler = self._scalers.get(service, StandardScaler())

        try:
            X_hist_scaled = scaler.fit_transform(X_hist)
            model.fit(X_hist_scaled)
            X_current_scaled = scaler.transform(X_current)

            # score_samples: lower = more anomalous
            iso_score = model.score_samples(X_current_scaled)[0]
            # Normalize to [0, 1] where 1 = most anomalous
            anomaly_score = max(0.0, min(1.0, -iso_score))
            is_anomaly_iso = model.predict(X_current_scaled)[0] == -1
        except Exception as e:
            logger.error(f"Isolation Forest failed: {e}")
            is_anomaly_iso = False
            anomaly_score = 0.0

        # 4. Z-score analysis for each metric individually
        zscore_result = await self._zscore_detection(current_metrics, historical)
        anomalous_metrics = zscore_result.get("anomalous_metrics", [])

        # 5. Rate-of-change analysis (detect trends like memory leaks)
        roc_result = self._rate_of_change_analysis(historical, current_metrics)

        # 6. Combine signals
        is_anomaly = (
            is_anomaly_iso
            or len(anomalous_metrics) >= 2
            or roc_result.get("trending_metric") is not None
        )

        explanation = self._generate_explanation(
            is_anomaly=is_anomaly,
            anomaly_score=anomaly_score,
            anomalous_metrics=anomalous_metrics,
            roc_result=roc_result,
            service=service,
        )

        return {
            "is_anomaly": is_anomaly,
            "anomaly_score": float(anomaly_score),
            "method": "isolation_forest+zscore+roc",
            "anomalous_metrics": anomalous_metrics,
            "z_scores": zscore_result.get("z_scores", {}),
            "rate_of_change": roc_result,
            "explanation": explanation,
            "timestamp": datetime.utcnow().isoformat(),
        }

    async def _zscore_detection(
        self,
        current_metrics: Dict[str, float],
        historical: List[Dict[str, float]],
    ) -> Dict[str, Any]:
        """Z-score detection: flag metrics more than 3σ from historical mean."""
        if not historical:
            return {"is_anomaly": False, "z_scores": {}, "anomalous_metrics": []}

        z_scores = {}
        anomalous = []
        threshold = 3.0

        for metric, value in current_metrics.items():
            hist_values = [h.get(metric, 0.0) for h in historical if metric in h]
            if len(hist_values) < 5:
                continue

            mean = np.mean(hist_values)
            std  = np.std(hist_values)
            if std == 0:
                continue

            z = abs((value - mean) / std)
            z_scores[metric] = round(float(z), 3)

            if z > threshold:
                anomalous.append({
                    "metric": metric,
                    "current_value": value,
                    "mean": round(float(mean), 4),
                    "std": round(float(std), 4),
                    "z_score": round(float(z), 3),
                })

        return {
            "is_anomaly": len(anomalous) > 0,
            "z_scores": z_scores,
            "anomalous_metrics": anomalous,
        }

    def _rate_of_change_analysis(
        self,
        historical: List[Dict[str, float]],
        current: Dict[str, float],
    ) -> Dict[str, Any]:
        """
        Detect monotonically increasing metrics (memory leaks, connection accumulation).
        Uses linear regression slope over recent window.
        """
        if len(historical) < 10:
            return {}

        trending = {}
        for metric in current:
            values = [h.get(metric, 0.0) for h in historical[-20:] if metric in h]
            if len(values) < 5:
                continue

            x = np.arange(len(values))
            slope, _ = np.polyfit(x, values, 1)

            # Flag if growing at >5% per window (potential leak)
            mean_val = np.mean(values)
            if mean_val > 0:
                relative_slope = slope / mean_val
                if relative_slope > 0.05:
                    trending[metric] = {
                        "slope": round(float(slope), 6),
                        "relative_growth_rate": round(float(relative_slope), 4),
                        "diagnosis": "Potential memory leak or resource accumulation",
                    }

        return {
            "trending_metric": list(trending.keys())[0] if trending else None,
            "trends": trending,
        }

    async def _fetch_prometheus_history(
        self,
        service: str,
        namespace: str,
        window_minutes: int,
    ) -> Optional[List[Dict[str, float]]]:
        """Fetch metric time series from Prometheus for model training."""
        if not self._http_client:
            return None

        end_time   = datetime.utcnow()
        start_time = end_time - timedelta(minutes=window_minutes)
        step       = "60s"

        queries = {
            "cpu_usage":    f'rate(container_cpu_usage_seconds_total{{namespace="{namespace}",pod=~"{service}.*"}}[5m])',
            "memory_bytes": f'container_memory_working_set_bytes{{namespace="{namespace}",pod=~"{service}.*"}}',
            "error_rate":   f'rate(http_requests_total{{namespace="{namespace}",status=~"5.."}}[5m])',
            "request_rate": f'rate(http_requests_total{{namespace="{namespace}"}}[5m])',
            "latency_p99":  f'histogram_quantile(0.99, rate(http_request_duration_seconds_bucket{{namespace="{namespace}"}}[5m]))',
        }

        try:
            results: Dict[str, List[Tuple[float, float]]] = {}
            for metric_name, query in queries.items():
                resp = await self._http_client.get(
                    f"{settings.PROMETHEUS_URL}/api/v1/query_range",
                    params={
                        "query": query,
                        "start": start_time.timestamp(),
                        "end": end_time.timestamp(),
                        "step": step,
                    },
                    timeout=10.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    if data["status"] == "success" and data["data"]["result"]:
                        values = data["data"]["result"][0].get("values", [])
                        results[metric_name] = [(float(ts), float(v)) for ts, v in values]

            if not results:
                return None

            # Align time series into list of dicts
            max_len = max(len(v) for v in results.values())
            historical = []
            for i in range(max_len):
                row = {}
                for metric, values in results.items():
                    if i < len(values):
                        row[metric] = values[i][1]
                historical.append(row)

            return historical

        except Exception as e:
            logger.warning(f"Failed to fetch Prometheus history: {e}")
            return None

    def _generate_explanation(
        self,
        is_anomaly: bool,
        anomaly_score: float,
        anomalous_metrics: List[Dict],
        roc_result: Dict,
        service: str,
    ) -> str:
        if not is_anomaly:
            return f"No anomalies detected in {service}. Metrics within normal range."

        parts = [f"Anomaly detected in {service} (score: {anomaly_score:.2f})."]

        if anomalous_metrics:
            for m in anomalous_metrics[:3]:
                parts.append(
                    f"  • {m['metric']}: {m['current_value']:.3f} "
                    f"(z-score: {m['z_score']:.1f}σ, mean: {m['mean']:.3f})"
                )

        if roc_result.get("trending_metric"):
            metric = roc_result["trending_metric"]
            parts.append(f"  • {metric} is trending upward — possible resource leak.")

        return " ".join(parts)
