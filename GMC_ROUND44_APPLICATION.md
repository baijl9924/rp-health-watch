## Name of Retrospective Award

rp-health-watch: Dual-RPC Saturn 1 Rocket Pool Health Monitor, Node CLI, Stress Simulator, and Prometheus Exporter

### Who is the proposed retrospective award recipient?

`baijl9924` (GitHub: https://github.com/baijl9924), direct EVM payout address `0xFBBD870b7e1C522008C1619835977bfA496A1ef9` (happy to sign a verification message from this address on request).

### What specific project or work is the retrospective award in recognition of?

Please detail what the project or work entailed and the duration over which it took place.

Built, verified live against Ethereum Mainnet, and deployed `rp-health-watch` (completed December 26, 2026), an open-source, zero-dependency monitoring suite updated for Rocket Pool's Saturn 1 megapool architecture:

- GitHub repository: https://github.com/baijl9924/rp-health-watch
- Live dashboard: https://baijl9924.github.io/rp-health-watch/
- Machine-readable JSON feed (CC0): https://baijl9924.github.io/rp-health-watch/feed.json
- Hourly history JSON / CSV (CC0): https://baijl9924.github.io/rp-health-watch/readings.json and https://baijl9924.github.io/rp-health-watch/readings.csv
- Prometheus exposition file (CC0): https://baijl9924.github.io/rp-health-watch/metrics.prom

The tool implements a pure-Python Keccak-256 and ABI layer with zero external runtime dependencies, resolving all 18 protocol contracts dynamically from immutable `RocketStorage` (`0x1d8f8f00cfa6758d7bE78336684788Fb0ee0Fa46`) so it survives future contract upgrades. Every snapshot queries two independent public Ethereum Mainnet RPCs (`ethereum-rpc.publicnode.com` and `eth.drpc.org`) pinned to `min(head_a, head_b) - 2`, preserves raw signed/unsigned Wei strings, truncates decimal ratios with `ROUND_DOWN`, and suppresses top-level metrics if the two RPCs diverge on any contract address or field.

It tracks rETH exchange rate, implied backing, direct burn collateral buffer, deposit pool balances (including negative user ETH deficits), Saturn 1 express/standard vs legacy minipool queues, queue head age, `getTotalStakedRPL` split across megapool and legacy staking, live DAO `getMinimumLegacyRPLStake()`, oracle lag blocks, rewards pool pending balances, and `RocketSmoothingPool` ETH balance. It also includes:

- `rp-health-watch node <address>` to inspect any live node operator's legacy minipools, Saturn 1 megapool contract (validators, debt, bond, pending rewards), smoothing pool opt-in, express tickets, and RPL collateral ratio.
- `rp-health-watch simulate-rpl-drop` (plus an interactive BigInt slider on the dashboard) to stress-test protocol cohorts and individual nodes under RPL/ETH price drops in exact integer basis-point math.
- `rp-health-watch prom` to print or serve Prometheus 0.0.4 `/metrics` for self-hosted Grafana/Alertmanager stacks.
- Hourly GitHub Actions automation deploying fresh CC0 snapshots and history datasets to GitHub Pages, verified by 32 passing unit tests.

On initial live Mainnet verification at pinned block `26713280` (`2026-12-26T08:17:47Z`), both RPCs agreed across all 18 resolved contracts and metrics, surfacing `-2787.6636 ETH` net user deficit, `701` queued validators (`236` express, `465` standard), `48140` blocks since queue head moved, `0.00%` direct rETH burn buffer (`13` wei), and `8311588.23 RPL` staked (`3718817.93` megapool vs `4592770.29` legacy).

### Are the subjects of this award entirely open source (MIT, GPL, Apache, CC BY license or similar)?

Yes. All source code is licensed under MIT (`LICENSE`). All published data feeds (`site/feed.json`, `site/readings.json`, `site/readings.csv`, `site/metrics.prom`) are dedicated to the public domain under CC0 1.0 Universal (`DATA_LICENSE`).

## Benefit

| Group | Benefits |
|---|---|
| Potential rETH holders | Shows live rETH exchange rate, deposit pool cap headroom, direct burn buffer status, and dual-RPC-verified backing before minting. |
| rETH holders | Surfaces burn buffer depletion, oracle submission lag, deposit pause flags, and validator queue backlog in a public hourly dashboard and CC0 feed. |
| Potential NOs | Reports live Saturn 1 express/standard queue depth, queue head wait age, bond options, and DAO `getMinimumLegacyRPLStake()` before deploying capital. |
| NOs | Provides a zero-dependency CLI to inspect individual legacy minipool and Saturn 1 megapool nodes, run exact RPL/ETH drop stress tests, and export Prometheus metrics locally. |
| Community | Publishes open hourly CC0 JSON/CSV datasets and dynamically verified `RocketStorage` contract registries that researchers, bots, and dashboards can consume directly without API keys. |
| RPL holders | Tracks total staked RPL share of supply and the live Saturn 1 migration split between megapool staked RPL and legacy staked RPL, alongside RPL/ETH backing stress scenarios. |

## Costs

### How much USD $ is the applicant requesting be awarded to the recipient?

`$1,500 USD` (payable in RPL or USDC at the GMC's standard conversion mechanism/preference) to `0xFBBD870b7e1C522008C1619835977bfA496A1ef9`.

## Conflict of Interest

### Does the person or persons requesting the retrospective award have any conflicts of interest to disclose?

None. The applicant is not a member of the GMC and is not nominating a member of the GMC.
