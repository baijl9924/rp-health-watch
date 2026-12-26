"""Dual-RPC JSON-RPC client, block pinning, and divergence detection."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple


class RpcError(RuntimeError):
    """Raised when an Ethereum JSON-RPC endpoint fails or returns an error payload."""


def choose_pinned_block(head_a: Optional[int], head_b: Optional[int], confirmations: int = 2) -> int:
    """Pick a safe pinned block height from one or two RPC heads."""
    heads = [h for h in (head_a, head_b) if h is not None]
    if not heads:
        raise RpcError("Cannot choose pinned block: no RPC heads available")
    if confirmations < 0:
        raise ValueError("confirmations must be non-negative")
    return max(0, min(heads) - confirmations)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def compare_snapshots(
    metrics_a: Optional[Dict[str, Any]],
    metrics_b: Optional[Dict[str, Any]],
) -> Tuple[str, Optional[bool], List[str]]:
    """Compare pinned-block metrics from two independent RPCs.

    Returns (rpc_agreement, rpc_divergence, divergent_fields):
      - Both present and identical: ("agreed", False, [])
      - Both present and differing: ("divergent", True, sorted field names)
      - Only one present:           ("single_source", None, [])
      - Neither present:            ("unavailable", None, [])
    """
    if metrics_a is not None and metrics_b is not None:
        all_keys = sorted(set(metrics_a.keys()) | set(metrics_b.keys()))
        diff = [
            k
            for k in all_keys
            if k not in metrics_a
            or k not in metrics_b
            or _canonical_json(metrics_a[k]) != _canonical_json(metrics_b[k])
        ]
        if diff:
            return "divergent", True, diff
        return "agreed", False, []
    if metrics_a is not None or metrics_b is not None:
        return "single_source", None, []
    return "unavailable", None, []


class JsonRpcClient:
    """Minimal stdlib JSON-RPC 2.0 HTTP client with batch chunking and retries."""

    def __init__(
        self,
        url: str,
        timeout: float = 20.0,
        chunk_size: int = 25,
        retries: int = 2,
        user_agent: str = "rp-health-watch/0.1 (+https://github.com/baijl9924/rp-health-watch)",
    ) -> None:
        self.url = url
        self.timeout = timeout
        self.chunk_size = max(1, chunk_size)
        self.retries = max(0, retries)
        self.user_agent = user_agent

    def _post(self, payload: Any) -> Any:
        body = json.dumps(payload).encode("utf-8")
        last_err: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(
                self.url,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": self.user_agent,
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                last_err = exc
                if attempt < self.retries:
                    time.sleep(0.5 * (attempt + 1))
        raise RpcError(f"RPC request failed for {self.url}: {last_err}")

    def call(self, method: str, params: Sequence[Any]) -> Any:
        data = self._post({"jsonrpc": "2.0", "id": 1, "method": method, "params": list(params)})
        if not isinstance(data, dict):
            raise RpcError(f"Unexpected RPC response type from {self.url}: {type(data).__name__}")
        if "error" in data and data["error"] is not None:
            raise RpcError(f"RPC error from {self.url} ({method}): {data['error']}")
        return data["result"]

    def _post_batch(self, chunk: Sequence[Dict[str, Any]]) -> List[Any]:
        payload = [
            {"jsonrpc": "2.0", "id": idx, "method": item["method"], "params": item["params"]}
            for idx, item in enumerate(chunk)
        ]
        raw = self._post(payload)
        if not isinstance(raw, list):
            raise RpcError(f"Expected JSON-RPC batch list from {self.url}, got {type(raw).__name__}")
        by_id: Dict[int, Dict[str, Any]] = {}
        for entry in raw:
            if not isinstance(entry, dict) or "id" not in entry:
                raise RpcError(f"Malformed batch entry from {self.url}: {entry!r}")
            by_id[int(entry["id"])] = entry
        out: List[Any] = []
        for idx in range(len(chunk)):
            if idx not in by_id:
                raise RpcError(f"Missing batch id {idx} from {self.url}")
            entry = by_id[idx]
            if "error" in entry and entry["error"] is not None:
                raise RpcError(
                    f"RPC batch error from {self.url} ({chunk[idx]['method']}): {entry['error']}"
                )
            out.append(entry["result"])
        return out

    def batch_call(self, calls: Sequence[Dict[str, Any]]) -> List[Any]:
        if not calls:
            return []
        results: List[Any] = []
        idx = 0
        chunk_size = self.chunk_size
        while idx < len(calls):
            chunk = calls[idx : idx + chunk_size]
            try:
                results.extend(self._post_batch(chunk))
                idx += len(chunk)
            except RpcError as exc:
                msg = str(exc).lower()
                if len(chunk) > 1 and ("400" in msg or "batch" in msg or "limit" in msg or "code\": 31" in msg):
                    new_size = 3 if chunk_size > 3 else 1
                    chunk_size = new_size
                    self.chunk_size = new_size
                    continue
                raise
        return results

    def get_block_number(self) -> int:
        return int(self.call("eth_blockNumber", []), 16)

    def get_block_timestamp(self, block_number: int) -> int:
        block = self.call("eth_getBlockByNumber", [hex(block_number), False])
        if not isinstance(block, dict) or "timestamp" not in block:
            raise RpcError(f"Block {block_number} missing timestamp on {self.url}")
        return int(block["timestamp"], 16)
