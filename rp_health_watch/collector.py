"""Dual-RPC pinned Rocket Pool snapshot collector and history writer."""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import DEFAULT_RPC_A, DEFAULT_RPC_B, ROCKET_STORAGE_MAINNET, __version__
from .contracts import (
    CONTRACT_NAMES,
    build_protocol_requests,
    build_registry_requests,
    decode_protocol_results,
    decode_registry_results,
)
from .math_engine import build_metrics_payload, evaluate_alerts, simulate_rpl_drop
from .prometheus import write_prometheus_file
from .rpc import JsonRpcClient, RpcError, choose_pinned_block, compare_snapshots

MAX_HISTORY_ROWS = 2160  # 90 days of hourly readings.

CSV_COLUMNS: Tuple[str, ...] = (
    "as_of_utc",
    "block_number",
    "block_timestamp_unix",
    "rpc_agreement",
    "rpc_divergence",
    "reth_exchange_rate",
    "reth_total_supply",
    "reth_implied_eth_backing_eth",
    "reth_total_collateral_eth",
    "reth_burn_buffer_pct",
    "dp_balance_eth",
    "dp_node_balance_eth",
    "dp_user_balance_eth",
    "dp_excess_balance_eth",
    "dp_utilization_pct",
    "rpl_price_eth",
    "rpl_total_staked",
    "rpl_megapool_staked",
    "rpl_legacy_staked",
    "rpl_staked_pct_of_supply",
    "protocol_rpl_to_reth_backing_pct",
    "node_count",
    "minipool_active_count",
    "minipool_staking_count",
    "minipool_finalised_count",
    "megapool_validator_count",
    "dp_total_queue_length",
    "dp_express_queue_length",
    "dp_standard_queue_length",
    "prices_lag_blocks",
    "balances_lag_blocks",
    "reward_index",
    "smoothing_pool_balance_eth",
    "alert_count",
)


def _fetch_single_rpc(
    client: JsonRpcClient,
    block_number: int,
    storage_address: str,
) -> Dict[str, Any]:
    block_tag = hex(block_number)
    timestamp = client.get_block_timestamp(block_number)
    reg_raw = client.batch_call(build_registry_requests(storage_address, block_tag, CONTRACT_NAMES))
    registry = decode_registry_results(CONTRACT_NAMES, reg_raw)
    proto_raw = client.batch_call(build_protocol_requests(registry, block_tag))
    decoded = decode_protocol_results(proto_raw)
    metrics = build_metrics_payload(decoded, block_number)
    return {
        "rpc_url": client.url,
        "block_number": block_number,
        "block_timestamp_unix": timestamp,
        "contracts": registry,
        "metrics": metrics,
    }


def collect_snapshot(
    rpc_a_url: str = DEFAULT_RPC_A,
    rpc_b_url: str = DEFAULT_RPC_B,
    storage_address: str = ROCKET_STORAGE_MAINNET,
    pinned_block: Optional[int] = None,
    confirmations: int = 2,
    client_a: Optional[JsonRpcClient] = None,
    client_b: Optional[JsonRpcClient] = None,
) -> Dict[str, Any]:
    """Collect a dual-RPC pinned Rocket Pool Mainnet snapshot with divergence checks."""
    ca = client_a or JsonRpcClient(rpc_a_url)
    cb = client_b or JsonRpcClient(rpc_b_url)

    errors: Dict[str, str] = {}
    head_a: Optional[int] = None
    head_b: Optional[int] = None

    if pinned_block is None:
        try:
            head_a = ca.get_block_number()
        except RpcError as exc:
            errors["rpc_a_head"] = str(exc)
        try:
            head_b = cb.get_block_number()
        except RpcError as exc:
            errors["rpc_b_head"] = str(exc)
        pinned_block = choose_pinned_block(head_a, head_b, confirmations=confirmations)

    res_a: Optional[Dict[str, Any]] = None
    res_b: Optional[Dict[str, Any]] = None

    if "rpc_a_head" not in errors:
        try:
            res_a = _fetch_single_rpc(ca, pinned_block, storage_address)
        except (RpcError, ValueError, RuntimeError) as exc:
            errors["rpc_a"] = str(exc)

    if "rpc_b_head" not in errors:
        try:
            res_b = _fetch_single_rpc(cb, pinned_block, storage_address)
        except (RpcError, ValueError, RuntimeError) as exc:
            errors["rpc_b"] = str(exc)

    # Compare full contract registry + metrics so even a storage-address divergence is caught.
    cmp_a = (
        {"contracts": res_a["contracts"], "block_timestamp_unix": res_a["block_timestamp_unix"], "metrics": res_a["metrics"]}
        if res_a is not None
        else None
    )
    cmp_b = (
        {"contracts": res_b["contracts"], "block_timestamp_unix": res_b["block_timestamp_unix"], "metrics": res_b["metrics"]}
        if res_b is not None
        else None
    )

    if cmp_a is not None and cmp_b is not None:
        # Flatten top-level sections for readable divergent field names.
        flat_a = {"block_timestamp_unix": res_a["block_timestamp_unix"]}
        flat_b = {"block_timestamp_unix": res_b["block_timestamp_unix"]}
        for k, v in res_a["contracts"].items():
            flat_a[f"contracts.{k}"] = v
        for k, v in res_b["contracts"].items():
            flat_b[f"contracts.{k}"] = v
        for sec, mapping in res_a["metrics"].items():
            for k, v in mapping.items():
                flat_a[f"{sec}.{k}"] = v
        for sec, mapping in res_b["metrics"].items():
            for k, v in mapping.items():
                flat_b[f"{sec}.{k}"] = v
        agreement, divergence, divergent_fields = compare_snapshots(flat_a, flat_b)
    else:
        agreement, divergence, divergent_fields = compare_snapshots(cmp_a, cmp_b)

    chosen = res_a or res_b
    block_ts = chosen["block_timestamp_unix"] if chosen else None
    as_of_utc = (
        datetime.fromtimestamp(block_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if block_ts is not None
        else None
    )

    top_metrics = None
    top_contracts = None
    simulation = None
    if agreement in ("agreed", "single_source") and chosen is not None:
        top_metrics = chosen["metrics"]
        top_contracts = chosen["contracts"]
        simulation = simulate_rpl_drop(top_metrics, (10.0, 25.0, 40.0, 50.0))

    alerts = evaluate_alerts(top_metrics, agreement)

    snapshot: Dict[str, Any] = {
        "schema_version": "1.0",
        "tool": "rp-health-watch",
        "tool_version": __version__,
        "license": "MIT (code) / CC0-1.0 (data)",
        "network": "ethereum-mainnet",
        "chain_id": 1,
        "rocket_storage": storage_address,
        "block_number": pinned_block,
        "block_timestamp_unix": block_ts,
        "as_of_utc": as_of_utc,
        "collected_at_utc": datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rpc_heads": {"rpc_a": head_a, "rpc_b": head_b},
        "rpc_agreement": agreement,
        "rpc_divergence": divergence,
        "rpc_divergent_fields": divergent_fields,
        "rpc_errors": errors,
        "contracts": top_contracts,
        "metrics": top_metrics,
        "rpl_drop_simulation": simulation,
        "alerts": alerts,
    }
    if agreement == "divergent":
        snapshot["rpc_a"] = res_a
        snapshot["rpc_b"] = res_b
    else:
        snapshot["rpc_sources"] = [
            url for url, res in ((rpc_a_url, res_a), (rpc_b_url, res_b)) if res is not None
        ]
    return snapshot


def snapshot_to_history_row(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Flatten a snapshot into a compact historical record for readings.json/csv."""
    m = snapshot.get("metrics") or {}
    reth = m.get("reth") or {}
    dp = m.get("deposit_pool") or {}
    rpl = m.get("rpl") or {}
    qv = m.get("queues_and_validators") or {}
    ora = m.get("oracles_and_rewards") or {}

    return {
        "as_of_utc": snapshot.get("as_of_utc"),
        "block_number": snapshot.get("block_number"),
        "block_timestamp_unix": snapshot.get("block_timestamp_unix"),
        "rpc_agreement": snapshot.get("rpc_agreement"),
        "rpc_divergence": snapshot.get("rpc_divergence"),
        "reth_exchange_rate": reth.get("exchange_rate"),
        "reth_total_supply": reth.get("total_supply"),
        "reth_implied_eth_backing_eth": reth.get("implied_eth_backing_eth"),
        "reth_total_collateral_eth": reth.get("total_collateral_eth"),
        "reth_burn_buffer_pct": reth.get("burn_buffer_pct"),
        "dp_balance_eth": dp.get("balance_eth"),
        "dp_node_balance_eth": dp.get("node_balance_eth"),
        "dp_user_balance_eth": dp.get("user_balance_eth"),
        "dp_excess_balance_eth": dp.get("excess_balance_eth"),
        "dp_utilization_pct": dp.get("utilization_pct"),
        "rpl_price_eth": rpl.get("price_eth"),
        "rpl_total_staked": rpl.get("total_staked"),
        "rpl_megapool_staked": rpl.get("megapool_staked"),
        "rpl_legacy_staked": rpl.get("legacy_staked"),
        "rpl_staked_pct_of_supply": rpl.get("staked_pct_of_supply"),
        "protocol_rpl_to_reth_backing_pct": rpl.get("protocol_rpl_to_reth_backing_pct"),
        "node_count": qv.get("node_count"),
        "minipool_active_count": qv.get("minipool_active_count"),
        "minipool_staking_count": qv.get("minipool_staking_count"),
        "minipool_finalised_count": qv.get("minipool_finalised_count"),
        "megapool_validator_count": qv.get("megapool_validator_count"),
        "dp_total_queue_length": qv.get("dp_total_queue_length"),
        "dp_express_queue_length": qv.get("dp_express_queue_length"),
        "dp_standard_queue_length": qv.get("dp_standard_queue_length"),
        "prices_lag_blocks": ora.get("prices_lag_blocks"),
        "balances_lag_blocks": ora.get("balances_lag_blocks"),
        "reward_index": ora.get("reward_index"),
        "smoothing_pool_balance_eth": ora.get("smoothing_pool_balance_eth"),
        "alert_count": len(snapshot.get("alerts") or []),
    }


def write_outputs(snapshot: Dict[str, Any], out_dir: Path) -> Dict[str, Path]:
    """Write feed.json, readings.json, readings.csv, and metrics.prom to out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    feed_path = out_dir / "feed.json"
    readings_json_path = out_dir / "readings.json"
    readings_csv_path = out_dir / "readings.csv"
    prom_path = out_dir / "metrics.prom"

    feed_path.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")

    history: List[Dict[str, Any]] = []
    if readings_json_path.exists():
        try:
            loaded = json.loads(readings_json_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except json.JSONDecodeError:
            history = []

    row = snapshot_to_history_row(snapshot)
    block = row.get("block_number")
    history = [item for item in history if item.get("block_number") != block]
    history.append(row)
    history.sort(key=lambda item: int(item.get("block_number") or 0))
    if len(history) > MAX_HISTORY_ROWS:
        history = history[-MAX_HISTORY_ROWS:]

    readings_json_path.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")

    with readings_csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CSV_COLUMNS))
        writer.writeheader()
        for item in history:
            writer.writerow({col: item.get(col, "") for col in CSV_COLUMNS})

    write_prometheus_file(snapshot, prom_path)

    return {
        "feed": feed_path,
        "readings_json": readings_json_path,
        "readings_csv": readings_csv_path,
        "metrics_prom": prom_path,
    }
