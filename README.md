# rp-health-watch

Open-source, zero-dependency Ethereum Mainnet monitor for Rocket Pool covering rETH backing, deposit pool capacity, Saturn 1 megapool and legacy RPL staking, validator queues, individual node operator checks, RPL price-drop stress testing, and Prometheus export.

- Live dashboard: https://baijl9924.github.io/rp-health-watch/
- Machine-readable JSON feed (CC0): https://baijl9924.github.io/rp-health-watch/feed.json
- Hourly history JSON (CC0): https://baijl9924.github.io/rp-health-watch/readings.json
- Hourly history CSV (CC0): https://baijl9924.github.io/rp-health-watch/readings.csv
- Prometheus scrape file (CC0): https://baijl9924.github.io/rp-health-watch/metrics.prom

## What It Tracks

Every snapshot resolves 18 contract addresses dynamically from `RocketStorage` (`0x1d8f8f00cfa6758d7bE78336684788Fb0ee0Fa46`) via `getAddress(keccak256("contract.address", name))`, keeping it compatible across protocol upgrades including Saturn 1 megapools:

- rETH exchange rate, total supply, implied ETH backing, direct burn collateral buffer, and oracle balance utilization.
- Deposit pool vault balance, node balance, signed user balance (detecting negative ETH deficits when validators are queued), excess ETH, max deposit cap, and deposit/assignment flags.
- Oracle RPL/ETH price, total RPL supply, and Saturn 1 staked RPL split (`getTotalStakedRPL`, `getTotalMegapoolStakedRPL`, `getTotalLegacyStakedRPL`), plus live DAO `getMinimumLegacyRPLStake()`.
- Node operator count, Saturn 1 megapool validator count, legacy minipool counts (total, active, staking, finalised, vacant), express/standard/legacy queue lengths, and queue head assignment status/age.
- Oracle price and balance lag blocks, rewards interval index, pending RPL/ETH rewards, and live `RocketSmoothingPool` ETH balance.

## Dual-RPC Consensus and Precision

Calls run against two independent public Ethereum Mainnet RPCs (`https://ethereum-rpc.publicnode.com` and `https://eth.drpc.org`), pinned to `min(head_a, head_b) - 2`. All Wei figures are stored as exact base-10 integer strings, and ratios use integer/Decimal truncation (`ROUND_DOWN`). If the two endpoints disagree on any contract address or metric, `rpc_agreement` becomes `"divergent"`, `rpc_divergence` becomes `true`, top-level `metrics` is set to `null`, and both endpoint payloads are preserved. See [METHODOLOGY.md](METHODOLOGY.md) for full formulas and alert thresholds.

## Install and CLI Usage

Requires Python 3.10+. No external runtime packages are needed.

```bash
git clone https://github.com/baijl9924/rp-health-watch.git
cd rp-health-watch
pip install -e .
```

Run directly with `rp-health-watch` (or `python3 -m rp_health_watch.cli`):

```bash
# Dual-RPC pinned Mainnet snapshot (dry run)
rp-health-watch snapshot --dry-run

# Update site/feed.json, readings.json, readings.csv, and metrics.prom
rp-health-watch snapshot --out-dir site

# Verify RocketStorage dynamic contract resolution across two RPCs
rp-health-watch verify-registry

# Run exact integer RPL/ETH price-drop stress scenarios
rp-health-watch simulate-rpl-drop --drop-pct 10,25,40

# Inspect a live Rocket Pool node operator (legacy minipools + Saturn 1 megapool)
rp-health-watch node 0xff886445598d9427CE2C9b356Fa662029E8D4281 --simulate-drop 10,25,40

# Print Prometheus metrics or run an HTTP /metrics exporter
rp-health-watch prom --feed site/feed.json
rp-health-watch prom --serve --host 127.0.0.1 --port 9108
```

## Tests

```bash
pytest -v
# or without pytest:
python3 -m unittest discover -s tests -v
```

## Automation

`.github/workflows/monitor.yml` runs hourly (`7 * * * *`), on manual dispatch, and on code pushes to `main`. It runs the test suite, collects a fresh dual-RPC pinned snapshot, updates `site/feed.json`, `site/readings.json`, `site/readings.csv`, and `site/metrics.prom`, commits changes, and deploys `site/` to GitHub Pages.

## Licenses

- Source code: [MIT](LICENSE)
- Generated public data feeds (`site/feed.json`, `site/readings.json`, `site/readings.csv`, `site/metrics.prom`): [CC0-1.0](DATA_LICENSE)
