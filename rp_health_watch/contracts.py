"""RocketStorage dynamic contract registry resolver and Saturn 1 ABI call specs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Tuple

from .keccak import (
    decode_address,
    decode_bool,
    decode_int256,
    decode_queue_top,
    decode_uint256,
    decode_uint256_array,
    encode_bytes32,
    encode_call,
    is_zero_address,
    rocket_storage_contract_key,
)

# Canonical ordered list of Rocket Pool contracts resolved dynamically via RocketStorage.
CONTRACT_NAMES: Tuple[str, ...] = (
    "rocketDepositPool",
    "rocketTokenRETH",
    "rocketTokenRPL",
    "rocketNodeStaking",
    "rocketNodeManager",
    "rocketMinipoolManager",
    "rocketMinipoolQueue",
    "rocketNetworkPrices",
    "rocketNetworkBalances",
    "rocketRewardsPool",
    "rocketSmoothingPool",
    "rocketDAOProtocolSettingsDeposit",
    "rocketDAOProtocolSettingsNode",
    "rocketDAOProtocolSettingsMinipool",
    "rocketDAOProtocolSettingsMegapool",
    "rocketMegapoolManager",
    "rocketMegapoolFactory",
    "rocketVault",
)

# Subset strictly required for a core protocol health snapshot.
REQUIRED_CONTRACTS: Tuple[str, ...] = (
    "rocketDepositPool",
    "rocketTokenRETH",
    "rocketTokenRPL",
    "rocketNodeStaking",
    "rocketNodeManager",
    "rocketMinipoolManager",
    "rocketMinipoolQueue",
    "rocketNetworkPrices",
    "rocketNetworkBalances",
    "rocketRewardsPool",
    "rocketSmoothingPool",
    "rocketDAOProtocolSettingsDeposit",
    "rocketDAOProtocolSettingsNode",
    "rocketDAOProtocolSettingsMegapool",
    "rocketMegapoolManager",
    "rocketMegapoolFactory",
)


@dataclass(frozen=True)
class CallSpec:
    field: str
    contract: str
    signature: str
    decoder: Callable[[str], Any]
    kind: str = "eth_call"  # "eth_call" or "eth_getBalance"


PROTOCOL_CALL_SPECS: Tuple[CallSpec, ...] = (
    # Deposit pool & queue state (Saturn 1 + legacy compatible)
    CallSpec("dp_balance_wei", "rocketDepositPool", "getBalance()", decode_uint256),
    CallSpec("dp_node_balance_wei", "rocketDepositPool", "getNodeBalance()", decode_uint256),
    CallSpec("dp_user_balance_wei", "rocketDepositPool", "getUserBalance()", decode_int256),
    CallSpec("dp_excess_balance_wei", "rocketDepositPool", "getExcessBalance()", decode_uint256),
    CallSpec("dp_max_deposit_amount_wei", "rocketDepositPool", "getMaximumDepositAmount()", decode_uint256),
    CallSpec("dp_minipool_queue_length", "rocketDepositPool", "getMinipoolQueueLength()", decode_uint256),
    CallSpec("dp_express_queue_length", "rocketDepositPool", "getExpressQueueLength()", decode_uint256),
    CallSpec("dp_standard_queue_length", "rocketDepositPool", "getStandardQueueLength()", decode_uint256),
    CallSpec("dp_total_queue_length", "rocketDepositPool", "getTotalQueueLength()", decode_uint256),
    CallSpec("dp_queue_index", "rocketDepositPool", "getQueueIndex()", decode_uint256),
    CallSpec("dp_queue_top", "rocketDepositPool", "getQueueTop()", decode_queue_top),
    # rETH token & burn buffer
    CallSpec("reth_exchange_rate_wei", "rocketTokenRETH", "getExchangeRate()", decode_uint256),
    CallSpec("reth_total_supply_wei", "rocketTokenRETH", "totalSupply()", decode_uint256),
    CallSpec("reth_total_collateral_wei", "rocketTokenRETH", "getTotalCollateral()", decode_uint256),
    CallSpec("reth_collateral_rate_wei", "rocketTokenRETH", "getCollateralRate()", decode_uint256),
    # RPL supply & node staking (Saturn 1 megapool + legacy split)
    CallSpec("rpl_total_supply_wei", "rocketTokenRPL", "totalSupply()", decode_uint256),
    CallSpec("rpl_total_staked_wei", "rocketNodeStaking", "getTotalStakedRPL()", decode_uint256),
    CallSpec("rpl_megapool_staked_wei", "rocketNodeStaking", "getTotalMegapoolStakedRPL()", decode_uint256),
    CallSpec("rpl_legacy_staked_wei", "rocketNodeStaking", "getTotalLegacyStakedRPL()", decode_uint256),
    # Oracle prices & balances
    CallSpec("prices_block", "rocketNetworkPrices", "getPricesBlock()", decode_uint256),
    CallSpec("rpl_price_wei", "rocketNetworkPrices", "getRPLPrice()", decode_uint256),
    CallSpec("balances_block", "rocketNetworkBalances", "getBalancesBlock()", decode_uint256),
    CallSpec("balances_timestamp", "rocketNetworkBalances", "getBalancesTimestamp()", decode_uint256),
    CallSpec("oracle_total_eth_wei", "rocketNetworkBalances", "getTotalETHBalance()", decode_uint256),
    CallSpec("oracle_staking_eth_wei", "rocketNetworkBalances", "getStakingETHBalance()", decode_uint256),
    CallSpec("oracle_reth_supply_wei", "rocketNetworkBalances", "getTotalRETHSupply()", decode_uint256),
    CallSpec("oracle_eth_utilization_wei", "rocketNetworkBalances", "getETHUtilizationRate()", decode_uint256),
    # Nodes, legacy minipools, legacy queue, Saturn 1 megapool validators
    CallSpec("node_count", "rocketNodeManager", "getNodeCount()", decode_uint256),
    CallSpec("minipool_count", "rocketMinipoolManager", "getMinipoolCount()", decode_uint256),
    CallSpec("minipool_active_count", "rocketMinipoolManager", "getActiveMinipoolCount()", decode_uint256),
    CallSpec("minipool_staking_count", "rocketMinipoolManager", "getStakingMinipoolCount()", decode_uint256),
    CallSpec("minipool_finalised_count", "rocketMinipoolManager", "getFinalisedMinipoolCount()", decode_uint256),
    CallSpec("minipool_vacant_count", "rocketMinipoolManager", "getVacantMinipoolCount()", decode_uint256),
    CallSpec("legacy_queue_length", "rocketMinipoolQueue", "getTotalLength()", decode_uint256),
    CallSpec("legacy_queue_effective_capacity_wei", "rocketMinipoolQueue", "getEffectiveCapacity()", decode_uint256),
    CallSpec("megapool_validator_count", "rocketMegapoolManager", "getValidatorCount()", decode_uint256),
    # Protocol DAO settings
    CallSpec("deposit_enabled", "rocketDAOProtocolSettingsDeposit", "getDepositEnabled()", decode_bool),
    CallSpec("assign_deposits_enabled", "rocketDAOProtocolSettingsDeposit", "getAssignDepositsEnabled()", decode_bool),
    CallSpec("max_deposit_pool_size_wei", "rocketDAOProtocolSettingsDeposit", "getMaximumDepositPoolSize()", decode_uint256),
    CallSpec("deposit_fee_wei", "rocketDAOProtocolSettingsDeposit", "getDepositFee()", decode_uint256),
    CallSpec("express_queue_rate", "rocketDAOProtocolSettingsDeposit", "getExpressQueueRate()", decode_uint256),
    CallSpec("min_legacy_rpl_stake_wei", "rocketDAOProtocolSettingsNode", "getMinimumLegacyRPLStake()", decode_uint256),
    CallSpec("max_stake_for_voting_power_wei", "rocketDAOProtocolSettingsNode", "getMaximumStakeForVotingPower()", decode_uint256),
    CallSpec("reduced_bond_wei", "rocketDAOProtocolSettingsNode", "getReducedBond()", decode_uint256),
    CallSpec("base_bond_array_wei", "rocketDAOProtocolSettingsNode", "getBaseBondArray()", decode_uint256_array),
    CallSpec("unstaking_period_seconds", "rocketDAOProtocolSettingsNode", "getUnstakingPeriod()", decode_uint256),
    CallSpec("withdrawal_cooldown_seconds", "rocketDAOProtocolSettingsNode", "getWithdrawalCooldown()", decode_uint256),
    CallSpec("megapool_dissolve_penalty_wei", "rocketDAOProtocolSettingsMegapool", "getDissolvePenalty()", decode_uint256),
    CallSpec("megapool_time_before_dissolve_seconds", "rocketDAOProtocolSettingsMegapool", "getTimeBeforeDissolve()", decode_uint256),
    # Rewards & smoothing pool
    CallSpec("reward_index", "rocketRewardsPool", "getRewardIndex()", decode_uint256),
    CallSpec("pending_rpl_rewards_wei", "rocketRewardsPool", "getPendingRPLRewards()", decode_uint256),
    CallSpec("pending_eth_rewards_wei", "rocketRewardsPool", "getPendingETHRewards()", decode_uint256),
    CallSpec("smoothing_pool_balance_wei", "rocketSmoothingPool", "eth_getBalance", decode_uint256, kind="eth_getBalance"),
)


def build_registry_requests(
    storage_address: str,
    block_tag: str,
    names: Tuple[str, ...] = CONTRACT_NAMES,
) -> List[Dict[str, Any]]:
    """Build JSON-RPC eth_call payloads resolving contract names from RocketStorage."""
    requests: List[Dict[str, Any]] = []
    for name in names:
        key = rocket_storage_contract_key(name)
        calldata = encode_call("getAddress(bytes32)", encode_bytes32(key))
        requests.append(
            {
                "method": "eth_call",
                "params": [{"to": storage_address, "data": calldata}, block_tag],
            }
        )
    return requests


def decode_registry_results(
    names: Tuple[str, ...],
    results: List[str],
    required: Tuple[str, ...] = REQUIRED_CONTRACTS,
) -> Dict[str, str]:
    """Decode resolved contract addresses and ensure required contracts are non-zero."""
    if len(names) != len(results):
        raise ValueError(f"Expected {len(names)} registry results, got {len(results)}")
    registry: Dict[str, str] = {}
    for name, raw in zip(names, results):
        addr = decode_address(raw)
        if not is_zero_address(addr):
            registry[name] = addr
    missing = [name for name in required if name not in registry]
    if missing:
        raise RuntimeError(f"Missing required Rocket Pool contracts in RocketStorage: {missing}")
    return registry


def build_protocol_requests(
    registry: Dict[str, str],
    block_tag: str,
    specs: Tuple[CallSpec, ...] = PROTOCOL_CALL_SPECS,
) -> List[Dict[str, Any]]:
    """Build JSON-RPC requests for all protocol metrics at a pinned block."""
    reqs: List[Dict[str, Any]] = []
    for spec in specs:
        target = registry[spec.contract]
        if spec.kind == "eth_getBalance":
            reqs.append({"method": "eth_getBalance", "params": [target, block_tag]})
        else:
            reqs.append(
                {
                    "method": "eth_call",
                    "params": [{"to": target, "data": encode_call(spec.signature)}, block_tag],
                }
            )
    return reqs


def decode_protocol_results(
    results: List[str],
    specs: Tuple[CallSpec, ...] = PROTOCOL_CALL_SPECS,
) -> Dict[str, Any]:
    """Decode JSON-RPC protocol metric responses into typed Python values."""
    if len(results) != len(specs):
        raise ValueError(f"Expected {len(specs)} protocol results, got {len(results)}")
    decoded: Dict[str, Any] = {}
    for spec, raw in zip(specs, results):
        if spec.kind == "eth_getBalance":
            decoded[spec.field] = int(raw, 16)
        elif spec.field == "dp_queue_top":
            receiver, possible, head_block = spec.decoder(raw)
            decoded["queue_top_receiver"] = receiver
            decoded["queue_top_assignment_possible"] = possible
            decoded["queue_top_head_moved_block"] = head_block
        else:
            decoded[spec.field] = spec.decoder(raw)
    return decoded
