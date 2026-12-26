"""Prometheus text exposition format (0.0.4) exporter and optional HTTP server."""

from __future__ import annotations

from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .math_engine import WEI

_AGREEMENT_CODE = {
    "agreed": 1,
    "single_source": 0,
    "divergent": -1,
    "unavailable": -2,
}


def _wei_to_float_str(wei_str: str) -> str:
    val = (Decimal(int(wei_str)) / Decimal(WEI)).normalize()
    text = format(val, "f")
    return "0" if text in ("-0", "-0.0") else text


def render_prometheus(snapshot: Dict[str, Any]) -> str:
    """Render a feed.json snapshot into Prometheus exposition text format."""
    lines: List[str] = []

    def gauge(name: str, help_text: str, value: Any, labels: Optional[Dict[str, str]] = None) -> None:
        if value is None:
            return
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} gauge")
        if labels:
            lstr = ",".join(f'{k}="{v}"' for k, v in sorted(labels.items()))
            lines.append(f"{name}{{{lstr}}} {value}")
        else:
            lines.append(f"{name} {value}")

    agreement = snapshot.get("rpc_agreement", "unavailable")
    gauge(
        "rocketpool_rpc_agreement_status",
        "Dual-RPC agreement status (1=agreed, 0=single_source, -1=divergent, -2=unavailable).",
        _AGREEMENT_CODE.get(agreement, -2),
    )
    if snapshot.get("block_number") is not None:
        gauge("rocketpool_pinned_block_number", "Pinned Ethereum Mainnet block height.", snapshot["block_number"])
    if snapshot.get("block_timestamp_unix") is not None:
        gauge("rocketpool_pinned_block_timestamp_seconds", "Pinned block timestamp (Unix seconds).", snapshot["block_timestamp_unix"])
    if snapshot.get("rpc_divergence") is not None:
        gauge(
            "rocketpool_rpc_divergence",
            "1 if the two RPC endpoints disagreed on pinned-block state, 0 otherwise.",
            1 if snapshot["rpc_divergence"] else 0,
        )

    alerts = snapshot.get("alerts") or []
    sev_counts = {"info": 0, "warning": 0, "critical": 0}
    for alert in alerts:
        sev = alert.get("severity", "info")
        if sev in sev_counts:
            sev_counts[sev] += 1
    lines.append("# HELP rocketpool_active_alerts Number of active operational alerts by severity.")
    lines.append("# TYPE rocketpool_active_alerts gauge")
    for sev, count in sorted(sev_counts.items()):
        lines.append(f'rocketpool_active_alerts{{severity="{sev}"}} {count}')

    metrics = snapshot.get("metrics")
    if metrics is None:
        return "\n".join(lines) + "\n"

    reth = metrics["reth"]
    dp = metrics["deposit_pool"]
    rpl = metrics["rpl"]
    qv = metrics["queues_and_validators"]
    ora = metrics["oracles_and_rewards"]

    gauge("rocketpool_reth_exchange_rate_eth", "ETH backing per 1 rETH.", _wei_to_float_str(reth["exchange_rate_wei"]))
    gauge("rocketpool_reth_total_supply", "Total on-chain rETH supply.", _wei_to_float_str(reth["total_supply_wei"]))
    gauge("rocketpool_reth_implied_eth_backing_eth", "Implied ETH backing (totalSupply * exchangeRate).", _wei_to_float_str(reth["implied_eth_backing_wei"]))
    gauge("rocketpool_reth_total_collateral_eth", "Direct ETH burn buffer available for rETH.", _wei_to_float_str(reth["total_collateral_wei"]))
    if reth["burn_buffer_bps"] is not None:
        gauge("rocketpool_reth_burn_buffer_bps", "Direct rETH burn buffer in basis points of implied backing.", reth["burn_buffer_bps"])
    gauge("rocketpool_oracle_total_eth", "Oracle-reported total ETH balance.", _wei_to_float_str(reth["oracle_total_eth_wei"]))
    gauge("rocketpool_oracle_staking_eth", "Oracle-reported staking ETH balance.", _wei_to_float_str(reth["oracle_staking_eth_wei"]))
    gauge("rocketpool_oracle_eth_utilization_ratio", "Oracle-reported ETH utilization ratio (0 to 1).", _wei_to_float_str(reth["oracle_eth_utilization_wei"]))

    gauge("rocketpool_deposit_pool_balance_eth", "Total ETH balance held in RocketDepositPool vault.", _wei_to_float_str(dp["balance_wei"]))
    gauge("rocketpool_deposit_pool_node_balance_eth", "Node-owned ETH balance queued in RocketDepositPool.", _wei_to_float_str(dp["node_balance_wei"]))
    gauge("rocketpool_deposit_pool_user_balance_eth", "User ETH balance (negative indicates validator deficit).", _wei_to_float_str(dp["user_balance_wei"]))
    gauge("rocketpool_deposit_pool_excess_balance_eth", "Deposit pool ETH exceeding validator queue capacity.", _wei_to_float_str(dp["excess_balance_wei"]))
    gauge("rocketpool_deposit_pool_max_size_eth", "DAO maximum deposit pool cap in ETH.", _wei_to_float_str(dp["max_deposit_pool_size_wei"]))
    gauge("rocketpool_deposit_pool_max_deposit_amount_eth", "Current maximum single deposit accepted in ETH.", _wei_to_float_str(dp["max_deposit_amount_wei"]))
    if dp["utilization_bps"] is not None:
        gauge("rocketpool_deposit_pool_utilization_bps", "Deposit pool balance utilization in basis points.", dp["utilization_bps"])
    gauge("rocketpool_deposit_enabled", "1 if rETH deposits are enabled, 0 otherwise.", 1 if dp["deposit_enabled"] else 0)
    gauge("rocketpool_assign_deposits_enabled", "1 if deposit assignments are enabled, 0 otherwise.", 1 if dp["assign_deposits_enabled"] else 0)

    gauge("rocketpool_rpl_price_eth", "Oracle RPL/ETH ratio.", _wei_to_float_str(rpl["price_eth_wei"]))
    gauge("rocketpool_rpl_total_supply", "Total RPL supply.", _wei_to_float_str(rpl["total_supply_wei"]))
    gauge("rocketpool_rpl_total_staked", "Total staked RPL across megapools and legacy minipools.", _wei_to_float_str(rpl["total_staked_wei"]))
    gauge("rocketpool_rpl_megapool_staked", "Total megapool staked RPL (Saturn 1).", _wei_to_float_str(rpl["megapool_staked_wei"]))
    gauge("rocketpool_rpl_legacy_staked", "Total legacy minipool staked RPL.", _wei_to_float_str(rpl["legacy_staked_wei"]))
    gauge("rocketpool_rpl_total_staked_eth_value", "ETH value of total staked RPL at oracle price.", _wei_to_float_str(rpl["total_staked_eth_value_wei"]))
    if rpl["protocol_rpl_to_reth_backing_bps"] is not None:
        gauge("rocketpool_rpl_to_reth_backing_bps", "Total staked RPL ETH value vs implied rETH backing (bps).", rpl["protocol_rpl_to_reth_backing_bps"])
    if rpl["min_legacy_rpl_stake_bps"] is not None:
        gauge("rocketpool_min_legacy_rpl_stake_bps", "DAO minimum legacy RPL stake ratio (bps).", rpl["min_legacy_rpl_stake_bps"])

    gauge("rocketpool_node_count", "Total registered Rocket Pool nodes.", qv["node_count"])
    gauge("rocketpool_minipool_total_count", "Total legacy minipools ever created.", qv["minipool_total_count"])
    gauge("rocketpool_minipool_active_count", "Active (non-finalised) legacy minipools.", qv["minipool_active_count"])
    gauge("rocketpool_minipool_staking_count", "Staking legacy minipools.", qv["minipool_staking_count"])
    gauge("rocketpool_minipool_finalised_count", "Finalised legacy minipools.", qv["minipool_finalised_count"])
    gauge("rocketpool_megapool_validator_count", "Total Saturn 1 megapool validators.", qv["megapool_validator_count"])
    gauge("rocketpool_queue_total_length", "Total validators waiting in deposit assignment queue.", qv["dp_total_queue_length"])
    gauge("rocketpool_queue_express_length", "Validators waiting in Saturn 1 express queue.", qv["dp_express_queue_length"])
    gauge("rocketpool_queue_standard_length", "Validators waiting in Saturn 1 standard queue.", qv["dp_standard_queue_length"])
    gauge("rocketpool_queue_minipool_length", "Legacy minipools waiting in deposit queue.", qv["dp_minipool_queue_length"])
    gauge("rocketpool_queue_top_assignment_possible", "1 if head of deposit queue can currently be assigned.", 1 if qv["queue_top_assignment_possible"] else 0)
    gauge("rocketpool_queue_head_age_blocks", "Blocks since queue head moved.", qv["queue_head_age_blocks"])

    gauge("rocketpool_oracle_prices_lag_blocks", "Blocks since last RPL price oracle update.", ora["prices_lag_blocks"])
    gauge("rocketpool_oracle_balances_lag_blocks", "Blocks since last network balances oracle update.", ora["balances_lag_blocks"])
    gauge("rocketpool_reward_index", "Current Rocket Pool rewards interval index.", ora["reward_index"])
    gauge("rocketpool_pending_rpl_rewards", "Pending RPL rewards in RocketRewardsPool.", _wei_to_float_str(ora["pending_rpl_rewards_wei"]))
    gauge("rocketpool_pending_eth_rewards_eth", "Pending ETH rewards in RocketRewardsPool.", _wei_to_float_str(ora["pending_eth_rewards_wei"]))
    gauge("rocketpool_smoothing_pool_balance_eth", "Current ETH balance held in RocketSmoothingPool.", _wei_to_float_str(ora["smoothing_pool_balance_wei"]))

    return "\n".join(lines) + "\n"


def serve_metrics(
    load_snapshot: Callable[[], Dict[str, Any]],
    host: str = "127.0.0.1",
    port: int = 9108,
) -> None:
    """Start a lightweight HTTP server exposing /metrics and /healthz."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] == "/healthz":
                body = b"ok\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.split("?", 1)[0] not in ("/", "/metrics"):
                self.send_response(404)
                self.end_headers()
                return
            payload = render_prometheus(load_snapshot()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    server = ThreadingHTTPServer((host, port), Handler)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def write_prometheus_file(snapshot: Dict[str, Any], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_prometheus(snapshot), encoding="utf-8")
