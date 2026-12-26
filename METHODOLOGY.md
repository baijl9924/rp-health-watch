# Methodology

`rp-health-watch` reads Rocket Pool protocol state directly from Ethereum Mainnet smart contracts using two independent public JSON-RPC endpoints, with zero third-party SDK dependencies.

## Dynamic Contract Resolution

Instead of hardcoding upgradeable contract addresses, every snapshot and node check resolves 18 contract names directly from immutable `RocketStorage` (`0x1d8f8f00cfa6758d7bE78336684788Fb0ee0Fa46`) via:

```text
getAddress(keccak256(abi.encodePacked("contract.address", contractName)))
```

Resolved contracts include core rETH, deposit pool, node staking, legacy minipool, and Saturn 1 megapool contracts (`rocketMegapoolManager`, `rocketMegapoolFactory`, `rocketDAOProtocolSettingsMegapool`). All resolved addresses are published in `site/feed.json` and compared across both RPCs so contract upgrades or address mismatches are surfaced immediately.

## Dual-RPC Pinning and Divergence Handling

- Default endpoints are `https://ethereum-rpc.publicnode.com` and `https://eth.drpc.org`.
- Each run queries `eth_blockNumber` on both endpoints and pins every subsequent `eth_call`, `eth_getBalance`, and `eth_getBlockByNumber` to `min(head_a, head_b) - 2`.
- When free-tier endpoints reject large JSON-RPC batch arrays (HTTP 400 / batch limit), `JsonRpcClient` automatically steps down chunk size (25 -> 3 -> 1) and retries within the same pinned block.
- If both endpoints succeed and every contract address, block timestamp, and metric matches identically, `rpc_agreement` is `"agreed"` and `rpc_divergence` is `false`.
- If the two endpoints disagree on any field, `rpc_agreement` is `"divergent"`, `rpc_divergence` is `true`, top-level `metrics` and `contracts` are set to `null`, `rpc_divergent_fields` lists every mismatch, and both `rpc_a` and `rpc_b` payloads are preserved.
- If only one endpoint succeeds, `rpc_agreement` is `"single_source"`, `rpc_divergence` is `null`, and a `single_rpc_source` warning alert is emitted.

## Exact Integer Math and Rounding

- Raw Wei values are preserved as base-10 integer strings (including signed `int256` values such as `RocketDepositPool.getUserBalance()`, which turns negative when queued validators exceed vault ETH).
- Implied rETH ETH backing: `(reth_total_supply_wei * reth_exchange_rate_wei) // 10^18`.
- Total staked RPL ETH value: `(total_staked_rpl_wei * rpl_price_wei) // 10^18`.
- Ratios in basis points use integer truncation toward zero (`bps_trunc`).
- Formatted decimal strings use Python `Decimal.quantize(..., rounding=ROUND_DOWN)` (and BigInt floor division in the browser dashboard) so figures never round optimistically upward.

## Saturn 1 Protocol Notes

- Legacy `getTotalEffectiveRPLStake()` was removed during protocol upgrades. `rp-health-watch` tracks Saturn 1's on-chain split directly via `getTotalStakedRPL()`, `getTotalMegapoolStakedRPL()`, and `getTotalLegacyStakedRPL()`, alongside `rocketMegapoolManager.getValidatorCount()` and `rocketDepositPool` express/standard/minipool queue lengths.
- Legacy minipool collateral thresholds read the live DAO value `rocketDAOProtocolSettingsNode.getMinimumLegacyRPLStake()` (15% at block `26713280`) rather than assuming a hardcoded constant.
- `simulate-rpl-drop` uses exact basis-point integer scaling (`shocked_price = (price * (10000 - drop_bps)) // 10000`) for both protocol-wide cohorts (`10%`, `15%`, `20%`, `30%`, `50%`, `100%`, `150%`) and individual node checks.

## Operational Alert Thresholds

| Alert ID | Severity | Condition |
| --- | --- | --- |
| `rpc_divergence` | `critical` | Both RPCs responded with different values at the pinned block |
| `rpc_unavailable` | `critical` | Neither RPC returned a valid pinned snapshot |
| `single_rpc_source` | `warning` | Only one RPC responded |
| `deposits_disabled` | `critical` | `getDepositEnabled()` is `false` |
| `assign_deposits_disabled` | `critical` | `getAssignDepositsEnabled()` is `false` |
| `deposit_pool_utilization` | `warning` / `critical` | Vault balance >= 85% / >= 95% of max cap |
| `excess_deposit_pool_eth` | `warning` | `getExcessBalance()` >= 500 ETH |
| `queue_waiting_for_user_eth` | `info` | `user_balance < 0` and `total_queue_length > 0` |
| `queue_head_stalled` | `warning` | `total_queue_length > 0`, `assignmentPossible == false`, and head age >= 1,800 blocks (~6h) |
| `low_reth_burn_buffer` | `warning` | `getTotalCollateral()` < 0.50% of implied rETH backing |
| `oracle_prices_stale` | `warning` / `critical` | `prices_block` lag >= 7,200 (~24h) / >= 14,400 (~48h) blocks |
| `oracle_balances_stale` | `warning` / `critical` | `balances_block` lag >= 7,200 (~24h) / >= 14,400 (~48h) blocks |

## Known Limitations

- Free public RPC endpoints enforce rate limits and batch-size caps; operators running tight Prometheus scrape intervals should point `--rpc-a` and `--rpc-b` at their own execution nodes or paid RPC endpoints.
- Historical data begins when the GitHub Actions workflow was enabled and retains the most recent 2,160 readings (90 days at hourly cadence).
- `rp-health-watch` reads execution-layer Rocket Pool state only; beacon-chain attestation effectiveness and MEV-Boost relay uptime are out of scope.
