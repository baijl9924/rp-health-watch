"""Live Rocket Pool node operator health inspector (legacy minipools + Saturn 1 megapools)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Sequence

from . import DEFAULT_RPC_A, ROCKET_STORAGE_MAINNET
from .contracts import (
    CONTRACT_NAMES,
    build_registry_requests,
    decode_registry_results,
)
from .keccak import (
    decode_address,
    decode_bool,
    decode_uint256,
    encode_address,
    encode_call,
    normalize_address,
    to_checksum_address,
)
from .math_engine import (
    BPS_SCALE,
    WEI,
    bps_trunc,
    format_bps_pct,
    format_units_trunc,
    simulate_rpl_drop,
)
from .rpc import JsonRpcClient


def inspect_node(
    node_address: str,
    rpc_url: str = DEFAULT_RPC_A,
    block_number: Optional[int] = None,
    storage_address: str = ROCKET_STORAGE_MAINNET,
    drop_pcts: Optional[Sequence[float]] = None,
    client: Optional[JsonRpcClient] = None,
) -> Dict[str, Any]:
    """Query a node operator's live RPL collateral, minipools, megapool, and smoothing pool status."""
    checksum = to_checksum_address(normalize_address(node_address))
    addr_word = encode_address(checksum)
    rpc = client or JsonRpcClient(rpc_url)

    if block_number is None:
        block_number = max(0, rpc.get_block_number() - 2)
    block_tag = hex(block_number)
    block_ts = rpc.get_block_timestamp(block_number)

    reg_raw = rpc.batch_call(build_registry_requests(storage_address, block_tag, CONTRACT_NAMES))
    registry = decode_registry_results(CONTRACT_NAMES, reg_raw)

    nm = registry["rocketNodeManager"]
    ns = registry["rocketNodeStaking"]
    dp = registry["rocketDepositPool"]
    mm = registry["rocketMinipoolManager"]
    mf = registry["rocketMegapoolFactory"]
    np = registry["rocketNetworkPrices"]
    sn = registry["rocketDAOProtocolSettingsNode"]
    reth = registry["rocketTokenRETH"]

    calls = [
        ("exists", nm, "getNodeExists(address)", addr_word, decode_bool),
        ("withdrawal_address", nm, "getNodeWithdrawalAddress(address)", addr_word, decode_address),
        ("rpl_withdrawal_address", nm, "getNodeRPLWithdrawalAddress(address)", addr_word, decode_address),
        ("smoothing_pool", nm, "getSmoothingPoolRegistrationState(address)", addr_word, decode_bool),
        ("express_tickets", nm, "getExpressTicketCount(address)", addr_word, decode_uint256),
        ("rpl_staked_wei", ns, "getNodeStakedRPL(address)", addr_word, decode_uint256),
        ("rpl_megapool_staked_wei", ns, "getNodeMegapoolStakedRPL(address)", addr_word, decode_uint256),
        ("rpl_legacy_staked_wei", ns, "getNodeLegacyStakedRPL(address)", addr_word, decode_uint256),
        ("rpl_unstaking_wei", ns, "getNodeUnstakingRPL(address)", addr_word, decode_uint256),
        ("rpl_locked_wei", ns, "getNodeLockedRPL(address)", addr_word, decode_uint256),
        ("eth_bonded_wei", ns, "getNodeETHBonded(address)", addr_word, decode_uint256),
        ("eth_megapool_bonded_wei", ns, "getNodeMegapoolETHBonded(address)", addr_word, decode_uint256),
        ("eth_minipool_bonded_wei", ns, "getNodeMinipoolETHBonded(address)", addr_word, decode_uint256),
        ("eth_borrowed_wei", ns, "getNodeETHBorrowed(address)", addr_word, decode_uint256),
        ("eth_megapool_borrowed_wei", ns, "getNodeMegapoolETHBorrowed(address)", addr_word, decode_uint256),
        ("eth_minipool_borrowed_wei", ns, "getNodeMinipoolETHBorrowed(address)", addr_word, decode_uint256),
        ("min_legacy_rpl_wei", ns, "getNodeMinimumLegacyRPLStake(address)", addr_word, decode_uint256),
        ("eth_collat_ratio_wei", ns, "getNodeETHCollateralisationRatio(address)", addr_word, decode_uint256),
        ("credit_balance_wei", dp, "getNodeCreditBalance(address)", addr_word, decode_uint256),
        ("mp_total", mm, "getNodeMinipoolCount(address)", addr_word, decode_uint256),
        ("mp_active", mm, "getNodeActiveMinipoolCount(address)", addr_word, decode_uint256),
        ("mp_staking", mm, "getNodeStakingMinipoolCount(address)", addr_word, decode_uint256),
        ("mp_finalised", mm, "getNodeFinalisedMinipoolCount(address)", addr_word, decode_uint256),
        ("megapool_deployed", mf, "getMegapoolDeployed(address)", addr_word, decode_bool),
        ("megapool_address", mf, "getExpectedAddress(address)", addr_word, decode_address),
        ("rpl_price_wei", np, "getRPLPrice()", "", decode_uint256),
        ("dao_min_legacy_rpl_wei", sn, "getMinimumLegacyRPLStake()", "", decode_uint256),
        ("reth_rate_wei", reth, "getExchangeRate()", "", decode_uint256),
        ("reth_supply_wei", reth, "totalSupply()", "", decode_uint256),
        ("total_staked_rpl_wei", ns, "getTotalStakedRPL()", "", decode_uint256),
        ("total_megapool_rpl_wei", ns, "getTotalMegapoolStakedRPL()", "", decode_uint256),
        ("total_legacy_rpl_wei", ns, "getTotalLegacyStakedRPL()", "", decode_uint256),
    ]

    rpc_reqs = [
        {"method": "eth_call", "params": [{"to": to, "data": encode_call(sig, arg) if arg else encode_call(sig)}, block_tag]}
        for _, to, sig, arg, _ in calls
    ]
    raw_res = rpc.batch_call(rpc_reqs)
    d = {name: dec(res) for (name, _, _, _, dec), res in zip(calls, raw_res)}

    megapool_info: Dict[str, Any] = {
        "deployed": bool(d["megapool_deployed"]),
        "address": d["megapool_address"],
    }
    if d["megapool_deployed"]:
        mp_addr = d["megapool_address"]
        mega_calls = [
            ("validator_count", "getValidatorCount()"),
            ("active_validator_count", "getActiveValidatorCount()"),
            ("exiting_validator_count", "getExitingValidatorCount()"),
            ("locked_validator_count", "getLockedValidatorCount()"),
            ("debt_wei", "getDebt()"),
            ("node_bond_wei", "getNodeBond()"),
            ("user_capital_wei", "getUserCapital()"),
            ("node_queued_bond_wei", "getNodeQueuedBond()"),
            ("user_queued_capital_wei", "getUserQueuedCapital()"),
            ("pending_rewards_wei", "getPendingRewards()"),
            ("assigned_value_wei", "getAssignedValue()"),
        ]
        m_res = rpc.batch_call(
            [{"method": "eth_call", "params": [{"to": mp_addr, "data": encode_call(sig)}, block_tag]} for _, sig in mega_calls]
        )
        m = {k: decode_uint256(val) for (k, _), val in zip(mega_calls, m_res)}
        megapool_info.update(
            {
                "validator_count": m["validator_count"],
                "active_validator_count": m["active_validator_count"],
                "exiting_validator_count": m["exiting_validator_count"],
                "locked_validator_count": m["locked_validator_count"],
                "debt_wei": str(m["debt_wei"]),
                "debt_eth": format_units_trunc(m["debt_wei"], 18, 4),
                "node_bond_wei": str(m["node_bond_wei"]),
                "node_bond_eth": format_units_trunc(m["node_bond_wei"], 18, 4),
                "user_capital_wei": str(m["user_capital_wei"]),
                "user_capital_eth": format_units_trunc(m["user_capital_wei"], 18, 4),
                "node_queued_bond_wei": str(m["node_queued_bond_wei"]),
                "node_queued_bond_eth": format_units_trunc(m["node_queued_bond_wei"], 18, 4),
                "user_queued_capital_wei": str(m["user_queued_capital_wei"]),
                "user_queued_capital_eth": format_units_trunc(m["user_queued_capital_wei"], 18, 4),
                "pending_rewards_wei": str(m["pending_rewards_wei"]),
                "pending_rewards_eth": format_units_trunc(m["pending_rewards_wei"], 18, 6),
                "assigned_value_wei": str(m["assigned_value_wei"]),
                "assigned_value_eth": format_units_trunc(m["assigned_value_wei"], 18, 4),
            }
        )

    rpl_price = int(d["rpl_price_wei"])
    total_staked = int(d["rpl_staked_wei"])
    mega_staked = int(d["rpl_megapool_staked_wei"])
    legacy_staked = int(d["rpl_legacy_staked_wei"])
    borrowed = int(d["eth_borrowed_wei"])
    mp_borrowed = int(d["eth_minipool_borrowed_wei"])
    min_legacy_req = int(d["min_legacy_rpl_wei"])

    total_rpl_eth = (total_staked * rpl_price) // WEI
    legacy_rpl_eth = (legacy_staked * rpl_price) // WEI
    effective_legacy_surplus_rpl = legacy_staked - min_legacy_req

    total_collat_bps = bps_trunc(total_rpl_eth, borrowed)
    legacy_collat_bps = bps_trunc(legacy_rpl_eth, mp_borrowed)

    # Effective stake cap comparison against 150% borrowed ETH (governance/legacy reference).
    max_effective_eth = (borrowed * 150) // 100
    max_effective_rpl = (max_effective_eth * WEI) // rpl_price if rpl_price > 0 else 0
    effective_staked_rpl_150_cap = min(total_staked, max_effective_rpl) if borrowed > 0 else 0

    result: Dict[str, Any] = {
        "schema_version": "1.0",
        "node_address": checksum,
        "exists": bool(d["exists"]),
        "block_number": block_number,
        "block_timestamp_unix": block_ts,
        "as_of_utc": datetime.fromtimestamp(block_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rpc_url": rpc_url,
        "withdrawal_address": d["withdrawal_address"],
        "rpl_withdrawal_address": d["rpl_withdrawal_address"],
        "smoothing_pool_opted_in": bool(d["smoothing_pool"]),
        "express_ticket_count": int(d["express_tickets"]),
        "rpl": {
            "price_eth_wei": str(rpl_price),
            "price_eth": format_units_trunc(rpl_price, 18, 8),
            "total_staked_wei": str(total_staked),
            "total_staked": format_units_trunc(total_staked, 18, 4),
            "megapool_staked_wei": str(mega_staked),
            "megapool_staked": format_units_trunc(mega_staked, 18, 4),
            "legacy_staked_wei": str(legacy_staked),
            "legacy_staked": format_units_trunc(legacy_staked, 18, 4),
            "unstaking_wei": str(d["rpl_unstaking_wei"]),
            "unstaking": format_units_trunc(int(d["rpl_unstaking_wei"]), 18, 4),
            "locked_wei": str(d["rpl_locked_wei"]),
            "locked": format_units_trunc(int(d["rpl_locked_wei"]), 18, 4),
            "total_staked_eth_value_wei": str(total_rpl_eth),
            "total_staked_eth_value": format_units_trunc(total_rpl_eth, 18, 4),
            "effective_staked_150_cap_wei": str(effective_staked_rpl_150_cap),
            "effective_staked_150_cap": format_units_trunc(effective_staked_rpl_150_cap, 18, 4),
            "min_legacy_required_wei": str(min_legacy_req),
            "min_legacy_required": format_units_trunc(min_legacy_req, 18, 4),
            "legacy_surplus_wei": str(effective_legacy_surplus_rpl),
            "legacy_surplus": format_units_trunc(effective_legacy_surplus_rpl, 18, 4),
            "total_collateral_bps": total_collat_bps,
            "total_collateral_pct": format_bps_pct(total_collat_bps),
            "legacy_collateral_bps": legacy_collat_bps,
            "legacy_collateral_pct": format_bps_pct(legacy_collat_bps),
            "meets_legacy_minimum": (mp_borrowed == 0) or (legacy_staked >= min_legacy_req),
        },
        "eth": {
            "bonded_wei": str(d["eth_bonded_wei"]),
            "bonded_eth": format_units_trunc(int(d["eth_bonded_wei"]), 18, 4),
            "megapool_bonded_wei": str(d["eth_megapool_bonded_wei"]),
            "megapool_bonded_eth": format_units_trunc(int(d["eth_megapool_bonded_wei"]), 18, 4),
            "minipool_bonded_wei": str(d["eth_minipool_bonded_wei"]),
            "minipool_bonded_eth": format_units_trunc(int(d["eth_minipool_bonded_wei"]), 18, 4),
            "borrowed_wei": str(borrowed),
            "borrowed_eth": format_units_trunc(borrowed, 18, 4),
            "megapool_borrowed_wei": str(d["eth_megapool_borrowed_wei"]),
            "megapool_borrowed_eth": format_units_trunc(int(d["eth_megapool_borrowed_wei"]), 18, 4),
            "minipool_borrowed_wei": str(mp_borrowed),
            "minipool_borrowed_eth": format_units_trunc(mp_borrowed, 18, 4),
            "credit_balance_wei": str(d["credit_balance_wei"]),
            "credit_balance_eth": format_units_trunc(int(d["credit_balance_wei"]), 18, 4),
            "contract_eth_collateral_ratio_wei": str(d["eth_collat_ratio_wei"]),
        },
        "minipools": {
            "total": int(d["mp_total"]),
            "active": int(d["mp_active"]),
            "staking": int(d["mp_staking"]),
            "finalised": int(d["mp_finalised"]),
        },
        "megapool": megapool_info,
    }

    if drop_pcts:
        implied_backing = (int(d["reth_supply_wei"]) * int(d["reth_rate_wei"])) // WEI
        min_legacy_bps = bps_trunc(int(d["dao_min_legacy_rpl_wei"]), WEI) or 1500
        synth_metrics = {
            "rpl": {
                "price_eth_wei": str(rpl_price),
                "total_staked_wei": str(d["total_staked_rpl_wei"]),
                "megapool_staked_wei": str(d["total_megapool_rpl_wei"]),
                "legacy_staked_wei": str(d["total_legacy_rpl_wei"]),
                "min_legacy_rpl_stake_bps": min_legacy_bps,
            },
            "reth": {
                "implied_eth_backing_wei": str(implied_backing),
            },
        }
        node_ctx = {
            "legacy_staked_rpl_wei": legacy_staked,
            "total_staked_rpl_wei": total_staked,
            "minipool_borrowed_eth_wei": mp_borrowed,
            "total_borrowed_eth_wei": borrowed,
        }
        result["rpl_drop_simulation"] = simulate_rpl_drop(synth_metrics, drop_pcts, node_context=node_ctx)

    return result
