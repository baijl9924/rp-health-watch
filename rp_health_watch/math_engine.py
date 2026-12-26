"""Exact Wei integer math, Decimal ROUND_DOWN formatting, RPL stress simulator, and alerts."""

from __future__ import annotations

from decimal import Decimal, ROUND_DOWN
from typing import Any, Dict, List, Optional, Sequence

WEI = 10**18
BPS_SCALE = 10_000
REFERENCE_COLLATERAL_PCTS: tuple[int, ...] = (10, 15, 20, 30, 50, 100, 150)

# Threshold constants documented in METHODOLOGY.md.
DP_UTIL_WARN_BPS = 8_500
DP_UTIL_CRIT_BPS = 9_500
EXCESS_DP_WARN_WEI = 500 * WEI
ORACLE_LAG_WARN_BLOCKS = 7_200     # ~24h at 12s/block
ORACLE_LAG_CRIT_BLOCKS = 14_400    # ~48h at 12s/block
QUEUE_STALL_WARN_BLOCKS = 1_800    # ~6h at 12s/block
BURN_BUFFER_LOW_BPS = 50           # 0.50% of implied rETH backing


def format_units_trunc(value_wei: int, decimals: int = 18, display_decimals: int = 6) -> str:
    """Format a signed or unsigned integer amount using Decimal truncation (ROUND_DOWN)."""
    quant = Decimal(1).scaleb(-display_decimals) if display_decimals > 0 else Decimal(1)
    scaled = Decimal(int(value_wei)) / (Decimal(10) ** decimals)
    return str(scaled.quantize(quant, rounding=ROUND_DOWN))


def bps_trunc(numerator: int, denominator: int) -> Optional[int]:
    """Compute floor(numerator * 10000 / denominator); return None if denominator is 0."""
    if denominator == 0:
        return None
    if numerator >= 0 and denominator > 0:
        return (numerator * BPS_SCALE) // denominator
    # Preserve truncation toward zero for negative signed numerators (e.g. negative user balance).
    sign = -1 if (numerator < 0) ^ (denominator < 0) else 1
    return sign * ((abs(numerator) * BPS_SCALE) // abs(denominator))


def format_bps_pct(bps: Optional[int]) -> Optional[str]:
    if bps is None:
        return None
    return format_units_trunc(bps, decimals=2, display_decimals=2)


def _int_str(value: int) -> str:
    return str(int(value))


def build_metrics_payload(raw: Dict[str, Any], block_number: int) -> Dict[str, Any]:
    """Convert raw decoded contract outputs into exact stringified Wei + derived integer metrics."""
    reth_rate = int(raw["reth_exchange_rate_wei"])
    reth_supply = int(raw["reth_total_supply_wei"])
    reth_collateral = int(raw["reth_total_collateral_wei"])
    reth_collateral_rate = int(raw["reth_collateral_rate_wei"])

    dp_balance = int(raw["dp_balance_wei"])
    dp_node_balance = int(raw["dp_node_balance_wei"])
    dp_user_balance = int(raw["dp_user_balance_wei"])
    dp_excess = int(raw["dp_excess_balance_wei"])
    dp_max_deposit = int(raw["dp_max_deposit_amount_wei"])
    max_dp_size = int(raw["max_deposit_pool_size_wei"])

    rpl_price = int(raw["rpl_price_wei"])
    rpl_supply = int(raw["rpl_total_supply_wei"])
    rpl_total_staked = int(raw["rpl_total_staked_wei"])
    rpl_megapool_staked = int(raw["rpl_megapool_staked_wei"])
    rpl_legacy_staked = int(raw["rpl_legacy_staked_wei"])

    oracle_total_eth = int(raw["oracle_total_eth_wei"])
    oracle_staking_eth = int(raw["oracle_staking_eth_wei"])
    oracle_reth_supply = int(raw["oracle_reth_supply_wei"])
    oracle_eth_util = int(raw["oracle_eth_utilization_wei"])

    prices_block = int(raw["prices_block"])
    balances_block = int(raw["balances_block"])
    head_moved_block = int(raw["queue_top_head_moved_block"])

    mp_count = int(raw["minipool_count"])
    mp_active = int(raw["minipool_active_count"])
    mp_staking = int(raw["minipool_staking_count"])
    mp_finalised = int(raw["minipool_finalised_count"])
    mp_vacant = int(raw["minipool_vacant_count"])
    mp_active_non_staking = max(0, mp_active - mp_staking)

    total_q_len = int(raw["dp_total_queue_length"])

    # Exact integer derived values.
    implied_eth_backing_wei = (reth_supply * reth_exchange_rate_wei_safe(reth_rate)) // WEI
    oracle_implied_rate_wei = (oracle_total_eth * WEI) // oracle_reth_supply if oracle_reth_supply > 0 else 0
    oracle_supply_delta_wei = reth_supply - oracle_reth_supply

    total_staked_rpl_eth_wei = (rpl_total_staked * rpl_price) // WEI
    megapool_staked_rpl_eth_wei = (rpl_megapool_staked * rpl_price) // WEI
    legacy_staked_rpl_eth_wei = (rpl_legacy_staked * rpl_price) // WEI

    dp_util_bps = bps_trunc(dp_balance, max_dp_size)
    dp_user_util_bps = bps_trunc(max(0, dp_user_balance), max_dp_size)
    dp_user_deficit_wei = max(0, -dp_user_balance)

    reth_burn_buffer_bps = bps_trunc(reth_collateral, implied_eth_backing_wei)
    rpl_staked_supply_bps = bps_trunc(rpl_total_staked, rpl_supply)
    rpl_megapool_share_bps = bps_trunc(rpl_megapool_staked, rpl_total_staked)
    rpl_legacy_share_bps = bps_trunc(rpl_legacy_staked, rpl_total_staked)
    rpl_to_reth_backing_bps = bps_trunc(total_staked_rpl_eth_wei, implied_eth_backing_wei)
    legacy_rpl_to_reth_backing_bps = bps_trunc(legacy_staked_rpl_eth_wei, implied_eth_backing_wei)
    megapool_rpl_to_reth_backing_bps = bps_trunc(megapool_staked_rpl_eth_wei, implied_eth_backing_wei)

    min_legacy_rpl_wei = int(raw["min_legacy_rpl_stake_wei"])
    max_vp_stake_wei = int(raw["max_stake_for_voting_power_wei"])
    min_legacy_rpl_bps = bps_trunc(min_legacy_rpl_wei, WEI)
    max_vp_stake_bps = bps_trunc(max_vp_stake_wei, WEI)

    prices_lag = max(0, block_number - prices_block)
    balances_lag = max(0, block_number - balances_block)
    queue_head_age = max(0, block_number - head_moved_block) if (total_q_len > 0 and head_moved_block > 0) else 0

    return {
        "reth": {
            "exchange_rate_wei": _int_str(reth_rate),
            "exchange_rate": format_units_trunc(reth_rate, 18, 6),
            "total_supply_wei": _int_str(reth_supply),
            "total_supply": format_units_trunc(reth_supply, 18, 4),
            "implied_eth_backing_wei": _int_str(implied_eth_backing_wei),
            "implied_eth_backing_eth": format_units_trunc(implied_eth_backing_wei, 18, 4),
            "total_collateral_wei": _int_str(reth_collateral),
            "total_collateral_eth": format_units_trunc(reth_collateral, 18, 6),
            "contract_collateral_rate_wei": _int_str(reth_collateral_rate),
            "burn_buffer_bps": reth_burn_buffer_bps,
            "burn_buffer_pct": format_bps_pct(reth_burn_buffer_bps),
            "oracle_total_eth_wei": _int_str(oracle_total_eth),
            "oracle_total_eth": format_units_trunc(oracle_total_eth, 18, 4),
            "oracle_staking_eth_wei": _int_str(oracle_staking_eth),
            "oracle_staking_eth": format_units_trunc(oracle_staking_eth, 18, 4),
            "oracle_reth_supply_wei": _int_str(oracle_reth_supply),
            "oracle_implied_exchange_rate_wei": _int_str(oracle_implied_rate_wei),
            "oracle_supply_delta_wei": _int_str(oracle_supply_delta_wei),
            "oracle_eth_utilization_wei": _int_str(oracle_eth_util),
            "oracle_eth_utilization_pct": format_units_trunc(oracle_eth_util * 100, 18, 2),
        },
        "deposit_pool": {
            "balance_wei": _int_str(dp_balance),
            "balance_eth": format_units_trunc(dp_balance, 18, 4),
            "node_balance_wei": _int_str(dp_node_balance),
            "node_balance_eth": format_units_trunc(dp_node_balance, 18, 4),
            "user_balance_wei": _int_str(dp_user_balance),
            "user_balance_eth": format_units_trunc(dp_user_balance, 18, 4),
            "user_deficit_wei": _int_str(dp_user_deficit_wei),
            "user_deficit_eth": format_units_trunc(dp_user_deficit_wei, 18, 4),
            "excess_balance_wei": _int_str(dp_excess),
            "excess_balance_eth": format_units_trunc(dp_excess, 18, 4),
            "max_deposit_pool_size_wei": _int_str(max_dp_size),
            "max_deposit_pool_size_eth": format_units_trunc(max_dp_size, 18, 2),
            "max_deposit_amount_wei": _int_str(dp_max_deposit),
            "max_deposit_amount_eth": format_units_trunc(dp_max_deposit, 18, 2),
            "utilization_bps": dp_util_bps,
            "utilization_pct": format_bps_pct(dp_util_bps),
            "user_utilization_bps": dp_user_util_bps,
            "user_utilization_pct": format_bps_pct(dp_user_util_bps),
            "deposit_enabled": bool(raw["deposit_enabled"]),
            "assign_deposits_enabled": bool(raw["assign_deposits_enabled"]),
            "deposit_fee_wei": _int_str(int(raw["deposit_fee_wei"])),
            "deposit_fee_pct": format_units_trunc(int(raw["deposit_fee_wei"]) * 100, 18, 4),
            "express_queue_rate": int(raw["express_queue_rate"]),
        },
        "rpl": {
            "price_eth_wei": _int_str(rpl_price),
            "price_eth": format_units_trunc(rpl_price, 18, 8),
            "total_supply_wei": _int_str(rpl_supply),
            "total_supply": format_units_trunc(rpl_supply, 18, 2),
            "total_staked_wei": _int_str(rpl_total_staked),
            "total_staked": format_units_trunc(rpl_total_staked, 18, 2),
            "megapool_staked_wei": _int_str(rpl_megapool_staked),
            "megapool_staked": format_units_trunc(rpl_megapool_staked, 18, 2),
            "legacy_staked_wei": _int_str(rpl_legacy_staked),
            "legacy_staked": format_units_trunc(rpl_legacy_staked, 18, 2),
            "total_staked_eth_value_wei": _int_str(total_staked_rpl_eth_wei),
            "total_staked_eth_value": format_units_trunc(total_staked_rpl_eth_wei, 18, 2),
            "megapool_staked_eth_value_wei": _int_str(megapool_staked_rpl_eth_wei),
            "legacy_staked_eth_value_wei": _int_str(legacy_staked_rpl_eth_wei),
            "staked_pct_of_supply_bps": rpl_staked_supply_bps,
            "staked_pct_of_supply": format_bps_pct(rpl_staked_supply_bps),
            "megapool_share_bps": rpl_megapool_share_bps,
            "megapool_share_pct": format_bps_pct(rpl_megapool_share_bps),
            "legacy_share_bps": rpl_legacy_share_bps,
            "legacy_share_pct": format_bps_pct(rpl_legacy_share_bps),
            "protocol_rpl_to_reth_backing_bps": rpl_to_reth_backing_bps,
            "protocol_rpl_to_reth_backing_pct": format_bps_pct(rpl_to_reth_backing_bps),
            "legacy_rpl_to_reth_backing_bps": legacy_rpl_to_reth_backing_bps,
            "megapool_rpl_to_reth_backing_bps": megapool_rpl_to_reth_backing_bps,
            "min_legacy_rpl_stake_wei": _int_str(min_legacy_rpl_wei),
            "min_legacy_rpl_stake_bps": min_legacy_rpl_bps,
            "min_legacy_rpl_stake_pct": format_bps_pct(min_legacy_rpl_bps),
            "max_stake_for_voting_power_wei": _int_str(max_vp_stake_wei),
            "max_stake_for_voting_power_bps": max_vp_stake_bps,
            "max_stake_for_voting_power_pct": format_bps_pct(max_vp_stake_bps),
            "unstaking_period_seconds": int(raw["unstaking_period_seconds"]),
            "withdrawal_cooldown_seconds": int(raw["withdrawal_cooldown_seconds"]),
        },
        "queues_and_validators": {
            "node_count": int(raw["node_count"]),
            "minipool_total_count": mp_count,
            "minipool_active_count": mp_active,
            "minipool_staking_count": mp_staking,
            "minipool_active_non_staking_count": mp_active_non_staking,
            "minipool_finalised_count": mp_finalised,
            "minipool_vacant_count": mp_vacant,
            "megapool_validator_count": int(raw["megapool_validator_count"]),
            "dp_minipool_queue_length": int(raw["dp_minipool_queue_length"]),
            "dp_express_queue_length": int(raw["dp_express_queue_length"]),
            "dp_standard_queue_length": int(raw["dp_standard_queue_length"]),
            "dp_total_queue_length": total_q_len,
            "dp_queue_index": int(raw["dp_queue_index"]),
            "legacy_queue_length": int(raw["legacy_queue_length"]),
            "legacy_queue_effective_capacity_wei": _int_str(int(raw["legacy_queue_effective_capacity_wei"])),
            "queue_top_receiver": raw["queue_top_receiver"],
            "queue_top_assignment_possible": bool(raw["queue_top_assignment_possible"]),
            "queue_top_head_moved_block": head_moved_block,
            "queue_head_age_blocks": queue_head_age,
            "reduced_bond_wei": _int_str(int(raw["reduced_bond_wei"])),
            "reduced_bond_eth": format_units_trunc(int(raw["reduced_bond_wei"]), 18, 2),
            "base_bond_array_eth": [format_units_trunc(int(x), 18, 2) for x in raw["base_bond_array_wei"]],
            "megapool_dissolve_penalty_wei": _int_str(int(raw["megapool_dissolve_penalty_wei"])),
            "megapool_time_before_dissolve_seconds": int(raw["megapool_time_before_dissolve_seconds"]),
        },
        "oracles_and_rewards": {
            "prices_block": prices_block,
            "prices_lag_blocks": prices_lag,
            "balances_block": balances_block,
            "balances_timestamp": int(raw["balances_timestamp"]),
            "balances_lag_blocks": balances_lag,
            "reward_index": int(raw["reward_index"]),
            "pending_rpl_rewards_wei": _int_str(int(raw["pending_rpl_rewards_wei"])),
            "pending_rpl_rewards": format_units_trunc(int(raw["pending_rpl_rewards_wei"]), 18, 2),
            "pending_eth_rewards_wei": _int_str(int(raw["pending_eth_rewards_wei"])),
            "pending_eth_rewards": format_units_trunc(int(raw["pending_eth_rewards_wei"]), 18, 4),
            "smoothing_pool_balance_wei": _int_str(int(raw["smoothing_pool_balance_wei"])),
            "smoothing_pool_balance_eth": format_units_trunc(int(raw["smoothing_pool_balance_wei"]), 18, 4),
        },
    }


def reth_exchange_rate_wei_safe(rate_wei: int) -> int:
    if rate_wei < 0:
        raise ValueError("rETH exchange rate cannot be negative")
    return rate_wei


def simulate_rpl_drop(
    metrics: Dict[str, Any],
    drop_pcts: Sequence[float] = (10.0, 25.0, 40.0, 50.0),
    node_context: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Simulate RPL/ETH price drops in exact integer basis-point math.

    Models protocol-wide RPL-to-rETH backing ratios and legacy node collateral
    cohort status against the live DAO `min_legacy_rpl_stake` threshold (and
    optional node-specific stake/borrow numbers).
    """
    rpl = metrics["rpl"]
    reth = metrics["reth"]

    rpl_price_wei = int(rpl["price_eth_wei"])
    total_staked_wei = int(rpl["total_staked_wei"])
    megapool_staked_wei = int(rpl["megapool_staked_wei"])
    legacy_staked_wei = int(rpl["legacy_staked_wei"])
    implied_eth_backing_wei = int(reth["implied_eth_backing_wei"])
    min_legacy_bps = int(rpl["min_legacy_rpl_stake_bps"]) if rpl["min_legacy_rpl_stake_bps"] is not None else 1500

    results: List[Dict[str, Any]] = []
    for raw_pct in drop_pcts:
        pct = float(raw_pct)
        if pct < 0.0 or pct >= 100.0:
            raise ValueError(f"drop_pct must be in [0, 100), got {raw_pct}")
        drop_bps = round(pct * 100)
        keep_bps = BPS_SCALE - drop_bps

        shocked_price_wei = (rpl_price_wei * keep_bps) // BPS_SCALE
        shocked_total_eth_wei = (total_staked_wei * shocked_price_wei) // WEI
        shocked_mega_eth_wei = (megapool_staked_wei * shocked_price_wei) // WEI
        shocked_legacy_eth_wei = (legacy_staked_wei * shocked_price_wei) // WEI
        shocked_backing_bps = bps_trunc(shocked_total_eth_wei, implied_eth_backing_wei)

        cohorts: List[Dict[str, Any]] = []
        for start_pct in REFERENCE_COLLATERAL_PCTS:
            start_bps = start_pct * 100
            shocked_collat_bps = (start_bps * keep_bps) // BPS_SCALE
            breakeven_drop_bps = (
                0 if start_bps <= min_legacy_bps else ((start_bps - min_legacy_bps) * BPS_SCALE) // start_bps
            )
            cohorts.append(
                {
                    "starting_collateral_pct": start_pct,
                    "shocked_collateral_bps": shocked_collat_bps,
                    "shocked_collateral_pct": format_bps_pct(shocked_collat_bps),
                    "above_min_legacy_threshold": shocked_collat_bps >= min_legacy_bps,
                    "breakeven_drop_pct": format_bps_pct(breakeven_drop_bps),
                }
            )

        scenario: Dict[str, Any] = {
            "drop_pct": format_bps_pct(drop_bps),
            "drop_bps": drop_bps,
            "shocked_rpl_price_wei": _int_str(shocked_price_wei),
            "shocked_rpl_price_eth": format_units_trunc(shocked_price_wei, 18, 8),
            "shocked_total_staked_eth_wei": _int_str(shocked_total_eth_wei),
            "shocked_total_staked_eth": format_units_trunc(shocked_total_eth_wei, 18, 2),
            "shocked_megapool_staked_eth_wei": _int_str(shocked_mega_eth_wei),
            "shocked_legacy_staked_eth_wei": _int_str(shocked_legacy_eth_wei),
            "shocked_rpl_to_reth_backing_bps": shocked_backing_bps,
            "shocked_rpl_to_reth_backing_pct": format_bps_pct(shocked_backing_bps),
            "min_legacy_threshold_pct": format_bps_pct(min_legacy_bps),
            "cohorts": cohorts,
        }

        if node_context is not None:
            node_legacy_rpl_wei = int(node_context["legacy_staked_rpl_wei"])
            node_total_rpl_wei = int(node_context["total_staked_rpl_wei"])
            node_mp_borrowed_wei = int(node_context["minipool_borrowed_eth_wei"])
            node_total_borrowed_wei = int(node_context["total_borrowed_eth_wei"])

            shocked_total_rpl_eth = (node_total_rpl_wei * shocked_price_wei) // WEI
            shocked_legacy_rpl_eth = (node_legacy_rpl_wei * shocked_price_wei) // WEI
            min_legacy_req_eth = (node_mp_borrowed_wei * min_legacy_bps) // BPS_SCALE
            min_legacy_req_rpl = (min_legacy_req_eth * WEI) // shocked_price_wei if shocked_price_wei > 0 else 0
            legacy_delta_rpl = node_legacy_rpl_wei - min_legacy_req_rpl
            total_collat_bps = bps_trunc(shocked_total_rpl_eth, node_total_borrowed_wei)
            legacy_collat_bps = bps_trunc(shocked_legacy_rpl_eth, node_mp_borrowed_wei)

            scenario["node"] = {
                "shocked_total_collateral_bps": total_collat_bps,
                "shocked_total_collateral_pct": format_bps_pct(total_collat_bps),
                "shocked_legacy_collateral_bps": legacy_collat_bps,
                "shocked_legacy_collateral_pct": format_bps_pct(legacy_collat_bps),
                "min_legacy_required_rpl_wei": _int_str(min_legacy_req_rpl),
                "min_legacy_required_rpl": format_units_trunc(min_legacy_req_rpl, 18, 4),
                "legacy_rpl_surplus_wei": _int_str(legacy_delta_rpl),
                "legacy_rpl_surplus_rpl": format_units_trunc(legacy_delta_rpl, 18, 4),
                "meets_legacy_minimum": (node_mp_borrowed_wei == 0) or (node_legacy_rpl_wei >= min_legacy_req_rpl),
            }

        results.append(scenario)
    return results


def evaluate_alerts(metrics: Optional[Dict[str, Any]], rpc_agreement: str) -> List[Dict[str, str]]:
    """Evaluate transparent operational alerts from a pinned protocol snapshot."""
    alerts: List[Dict[str, str]] = []
    if rpc_agreement == "divergent":
        alerts.append(
            {
                "id": "rpc_divergence",
                "severity": "critical",
                "title": "Dual-RPC divergence detected",
                "detail": "The two Ethereum RPC endpoints disagreed on pinned-block contract state. Top-level metrics are suppressed until consensus resumes.",
                "value": "divergent",
                "threshold": "agreed",
            }
        )
        return alerts
    if metrics is None:
        alerts.append(
            {
                "id": "rpc_unavailable",
                "severity": "critical",
                "title": "No RPC data available",
                "detail": "Neither configured Ethereum RPC endpoint returned a valid pinned snapshot.",
                "value": "unavailable",
                "threshold": "agreed",
            }
        )
        return alerts
    if rpc_agreement == "single_source":
        alerts.append(
            {
                "id": "single_rpc_source",
                "severity": "warning",
                "title": "Single-RPC fallback active",
                "detail": "Only one Ethereum RPC endpoint responded; cross-check verification is temporarily degraded.",
                "value": "single_source",
                "threshold": "agreed",
            }
        )

    dp = metrics["deposit_pool"]
    qv = metrics["queues_and_validators"]
    ora = metrics["oracles_and_rewards"]
    reth = metrics["reth"]

    if not dp["deposit_enabled"]:
        alerts.append(
            {
                "id": "deposits_disabled",
                "severity": "critical",
                "title": "rETH deposits disabled",
                "detail": "RocketDAOProtocolSettingsDeposit.getDepositEnabled() returned false.",
                "value": "false",
                "threshold": "true",
            }
        )
    if not dp["assign_deposits_enabled"]:
        alerts.append(
            {
                "id": "assign_deposits_disabled",
                "severity": "critical",
                "title": "Deposit assignments disabled",
                "detail": "RocketDAOProtocolSettingsDeposit.getAssignDepositsEnabled() returned false.",
                "value": "false",
                "threshold": "true",
            }
        )

    util_bps = dp["utilization_bps"]
    if util_bps is not None:
        if util_bps >= DP_UTIL_CRIT_BPS:
            alerts.append(
                {
                    "id": "deposit_pool_utilization",
                    "severity": "critical",
                    "title": "Deposit pool near capacity",
                    "detail": f"Deposit pool balance is at {format_bps_pct(util_bps)}% of max cap.",
                    "value": f"{format_bps_pct(util_bps)}%",
                    "threshold": f"{format_bps_pct(DP_UTIL_CRIT_BPS)}%",
                }
            )
        elif util_bps >= DP_UTIL_WARN_BPS:
            alerts.append(
                {
                    "id": "deposit_pool_utilization",
                    "severity": "warning",
                    "title": "Deposit pool elevated",
                    "detail": f"Deposit pool balance is at {format_bps_pct(util_bps)}% of max cap.",
                    "value": f"{format_bps_pct(util_bps)}%",
                    "threshold": f"{format_bps_pct(DP_UTIL_WARN_BPS)}%",
                }
            )

    excess_wei = int(dp["excess_balance_wei"])
    if excess_wei >= EXCESS_DP_WARN_WEI:
        alerts.append(
            {
                "id": "excess_deposit_pool_eth",
                "severity": "warning",
                "title": "High excess deposit pool ETH",
                "detail": f"{dp['excess_balance_eth']} ETH exceeds validator queue demand.",
                "value": f"{dp['excess_balance_eth']} ETH",
                "threshold": f"{format_units_trunc(EXCESS_DP_WARN_WEI, 18, 0)} ETH",
            }
        )

    user_deficit_wei = int(dp["user_deficit_wei"])
    if user_deficit_wei > 0 and qv["dp_total_queue_length"] > 0:
        alerts.append(
            {
                "id": "queue_waiting_for_user_eth",
                "severity": "info",
                "title": "Validator queue waiting for user ETH",
                "detail": (
                    f"{qv['dp_total_queue_length']} validators queued "
                    f"({qv['dp_express_queue_length']} express, {qv['dp_standard_queue_length']} standard); "
                    f"user ETH balance is {dp['user_balance_eth']} ETH."
                ),
                "value": f"{dp['user_balance_eth']} ETH",
                "threshold": "0 ETH",
            }
        )

    if (
        qv["dp_total_queue_length"] > 0
        and not qv["queue_top_assignment_possible"]
        and qv["queue_head_age_blocks"] >= QUEUE_STALL_WARN_BLOCKS
    ):
        alerts.append(
            {
                "id": "queue_head_stalled",
                "severity": "warning",
                "title": "Queue head waiting > 6h for assignment",
                "detail": (
                    f"Head of deposit queue last moved at block {qv['queue_top_head_moved_block']} "
                    f"({qv['queue_head_age_blocks']} blocks ago) and assignmentPossible is false."
                ),
                "value": f"{qv['queue_head_age_blocks']} blocks",
                "threshold": f"{QUEUE_STALL_WARN_BLOCKS} blocks",
            }
        )

    burn_bps = reth["burn_buffer_bps"]
    if burn_bps is not None and burn_bps < BURN_BUFFER_LOW_BPS:
        alerts.append(
            {
                "id": "low_reth_burn_buffer",
                "severity": "warning",
                "title": "Direct rETH burn buffer depleted",
                "detail": (
                    f"On-chain rETH burn collateral is {reth['total_collateral_eth']} ETH "
                    f"({reth['burn_buffer_pct']}% of implied backing); burns rely on secondary DEX liquidity or new deposits."
                ),
                "value": f"{reth['burn_buffer_pct']}%",
                "threshold": f"{format_bps_pct(BURN_BUFFER_LOW_BPS)}%",
            }
        )

    for label, lag_key in (("prices", "prices_lag_blocks"), ("balances", "balances_lag_blocks")):
        lag = int(ora[lag_key])
        if lag >= ORACLE_LAG_CRIT_BLOCKS:
            alerts.append(
                {
                    "id": f"oracle_{label}_stale",
                    "severity": "critical",
                    "title": f"Oracle {label} submission stale",
                    "detail": f"rocketNetwork{label.title()} is {lag} blocks behind the pinned block.",
                    "value": f"{lag} blocks",
                    "threshold": f"{ORACLE_LAG_CRIT_BLOCKS} blocks",
                }
            )
        elif lag >= ORACLE_LAG_WARN_BLOCKS:
            alerts.append(
                {
                    "id": f"oracle_{label}_stale",
                    "severity": "warning",
                    "title": f"Oracle {label} submission delayed",
                    "detail": f"rocketNetwork{label.title()} is {lag} blocks behind the pinned block.",
                    "value": f"{lag} blocks",
                    "threshold": f"{ORACLE_LAG_WARN_BLOCKS} blocks",
                }
            )

    return alerts
