"""Open-Meteo Previous Runs API: archived forecasts as issued (§2.1, D-004).

Docs (checked 2026-10-29): "_previous_day1 is the value that was predicted 24 hours before valid
time", day2 48 hours before, up to day 7; day0 is the current run. Global models run every 6 h, so
the run behind a day-N value started at or before h - N x 24 h. Taking exactly h - N x 24 h is the
latest possible start, so the rule below can only make available_at later, never earlier.

Rule (§2.1):
  1. available_at = (h - N x 24 h) + publication delay
  2. for an issue time T, use the smallest N >= 1 with available_at <= T
  3. record N as lead_offset_days
  4. live inference uses the same rule

The plain variable (day0) is never requested. Response format, confirmed against the live API:
one location -> object, several -> list in request order; with several models each key gets a
`_<model>` suffix; times are ISO strings in the requested timezone (GMT).
"""
from __future__ import annotations

import json
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import pandas as pd
import requests

from ground.ingest import manifest

BASE_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
SOURCE_NAME = "open-meteo-previous-runs"
LICENCE = "CC BY 4.0 (Open-Meteo); free for non-commercial use"
MAX_LOCATIONS_PER_REQUEST = 100


def column_name(variable: str, n: int, model: Optional[str], multi_model: bool) -> str:
    name = f"{variable}_previous_day{n}"
    return f"{name}_{model}" if multi_model else name


def build_params(
    lats: Sequence[float],
    lons: Sequence[float],
    start: date,
    end: date,
    variables: Sequence[str],
    models: Sequence[str],
    max_n: int,
) -> Dict[str, str]:
    if not 1 <= max_n <= 7:
        raise ValueError("max_n must be 1..7")
    hourly = [f"{v}_previous_day{n}" for v in variables for n in range(1, max_n + 1)]
    return {
        "latitude": ",".join(f"{x:.5f}" for x in lats),
        "longitude": ",".join(f"{x:.5f}" for x in lons),
        "hourly": ",".join(hourly),
        "models": ",".join(models),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "timezone": "GMT",
    }


def fetch(
    params: Dict[str, str], cache_dir: Path, manifest_path: Path, processing_version: str,
    url: str = BASE_URL, provider: str = SOURCE_NAME,
) -> "tuple[Any, pd.Timestamp]":
    """GET with a file cache keyed by the query, so re-runs are idempotent and don't re-download.
    Returns the payload and when it was retrieved (the cache file's write time)."""
    key = manifest.sha256_bytes(json.dumps(params, sort_keys=True).encode())[:24]
    path = Path(cache_dir) / f"{key}.json"
    if path.exists():
        retrieved = pd.Timestamp(path.stat().st_mtime, unit="s", tz="UTC")
        return json.loads(path.read_text(encoding="utf8")), retrieved

    resp = _get_with_backoff(params, url)
    body = resp.content
    payload = json.loads(body)
    if isinstance(payload, dict) and payload.get("error"):
        raise RuntimeError(f"Open-Meteo error: {payload.get('reason')}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    manifest.append(
        manifest_path,
        manifest.ManifestRecord(
            provider=provider,
            query=resp.url,
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            licence=LICENCE,
            checksum_sha256=manifest.sha256_bytes(body),
            processing_version=processing_version,
            path=str(path),
        ),
    )
    return payload, pd.Timestamp(datetime.now(timezone.utc))


def _get_with_backoff(params: Dict[str, str], url: str = BASE_URL,
                      waits=(60, 120, 300, 600)) -> requests.Response:
    """Open-Meteo counts every location as a call, so a 55-cell monthly request is heavy; on 429
    wait and retry rather than fail halfway through a pull."""
    for wait in (*waits, None):
        try:
            resp = requests.get(url, params=params, timeout=120)
        except (requests.Timeout, requests.ConnectionError) as e:
            if wait is None:
                raise
            print(f"  Open-Meteo did not answer ({type(e).__name__}); retrying in {wait} s")
            time.sleep(wait)
            continue
        if resp.status_code != 429 or wait is None:
            resp.raise_for_status()
            return resp
        print(f"  rate limited by Open-Meteo; retrying in {wait} s")
        time.sleep(wait)
    raise AssertionError("unreachable")


def is_cached(params: Dict[str, str], cache_dir: Path) -> bool:
    key = manifest.sha256_bytes(json.dumps(params, sort_keys=True).encode())[:24]
    return (Path(cache_dir) / f"{key}.json").exists()


def available_at(valid_time: pd.Series, n: "pd.Series | int", delay_hours: float) -> pd.Series:
    """Rule 1 of §2.1."""
    return valid_time - pd.to_timedelta(n * 24, unit="h") + pd.Timedelta(hours=delay_hours)


def parse_response(
    payload: Any,
    cell_ids: Sequence[str],
    variables: Sequence[str],
    models: Sequence[str],
    max_n: int,
    delay_hours: float,
    retrieved_at: "pd.Timestamp | str",
) -> pd.DataFrame:
    """Turn one response (one location -> dict, several -> list) into long rows.

    Columns: cell_id, model, variable, valid_time, lead_offset_days, value, available_at, retrieved_at.
    """
    locations = payload if isinstance(payload, list) else [payload]
    if len(locations) != len(cell_ids):
        raise ValueError(f"response has {len(locations)} locations for {len(cell_ids)} cells")
    multi = len(models) > 1
    frames = []
    for cell_id, loc in zip(cell_ids, locations):
        hourly = loc["hourly"]
        times = pd.to_datetime(hourly["time"]).tz_localize("UTC")  # requested with timezone=GMT
        for model in models:
            for var in variables:
                for n in range(1, max_n + 1):
                    col = column_name(var, n, model, multi)
                    if col not in hourly:
                        raise KeyError(f"response is missing {col}; check D-004 naming")
                    frames.append(
                        pd.DataFrame(
                            {
                                "cell_id": cell_id,
                                "model": model,
                                "variable": var,
                                "valid_time": times,
                                "lead_offset_days": n,
                                "value": pd.to_numeric(pd.Series(hourly[col]), errors="coerce").to_numpy(),
                            }
                        )
                    )
    df = pd.concat(frames, ignore_index=True)
    df["available_at"] = available_at(df["valid_time"], df["lead_offset_days"], delay_hours)
    df["retrieved_at"] = pd.Timestamp(retrieved_at)
    return df


def select_for_window(rows: pd.DataFrame, issue_time: pd.Timestamp, window_hours: int = 24) -> pd.DataFrame:
    """Rule 2 of §2.1: per cell, model, variable and valid hour in [T, T+window), the smallest N whose
    value was available by T. Missing values (NaN) are skipped, so a later N fills in when present."""
    start, end = issue_time, issue_time + pd.Timedelta(hours=window_hours)
    w = rows[
        (rows.valid_time >= start)
        & (rows.valid_time < end)
        & (rows.available_at <= issue_time)
        & rows.value.notna()
    ]
    # Categorical keys (from load_weather) become plain strings: a groupby on categoricals would
    # otherwise build every combination of categories.
    w = w.astype({c: "object" for c in ("cell_id", "model", "variable") if isinstance(w[c].dtype, pd.CategoricalDtype)})
    w = w.sort_values("lead_offset_days")
    chosen = w.groupby(["cell_id", "model", "variable", "valid_time"], as_index=False).first()
    chosen["issue_time"] = issue_time
    return chosen.sort_values(["cell_id", "model", "variable", "valid_time"]).reset_index(drop=True)
