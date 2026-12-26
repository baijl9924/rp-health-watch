"""CLI entrypoint for rp-health-watch."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional, Sequence

from . import DEFAULT_RPC_A, DEFAULT_RPC_B, ROCKET_STORAGE_MAINNET
from .collector import collect_snapshot, write_outputs
from .contracts import CONTRACT_NAMES, build_registry_requests, decode_registry_results
from .math_engine import simulate_rpl_drop
from .node_check import inspect_node
from .prometheus import render_prometheus, serve_metrics
from .rpc import JsonRpcClient, choose_pinned_block, compare_snapshots


def _parse_drop_pcts(raw: str) -> List[float]:
    vals: List[float] = []
    for part in raw.split(","):
        stripped = part.strip()
        if not stripped:
            continue
        val = float(stripped)
        if val < 0.0 or val >= 100.0:
            raise argparse.ArgumentTypeError(f"drop percentage must be in [0, 100), got {stripped}")
        vals.append(val)
    if not vals:
        raise argparse.ArgumentTypeError("Provide at least one drop percentage (e.g. 10,25,40)")
    return vals


def _load_or_fetch_snapshot(
    feed_path: Optional[Path],
    rpc_a: str,
    rpc_b: str,
    block: Optional[int],
) -> dict:
    if feed_path is not None and feed_path.exists():
        data = json.loads(feed_path.read_text(encoding="utf-8"))
        if data.get("metrics") is not None:
            return data
    return collect_snapshot(rpc_a_url=rpc_a, rpc_b_url=rpc_b, pinned_block=block)


def _print_snapshot_summary(snap: dict) -> None:
    print(f"Rocket Pool Mainnet Snapshot | Block {snap['block_number']} ({snap['as_of_utc']})")
    print(f"RPC Agreement: {snap['rpc_agreement']} (divergence={snap['rpc_divergence']})")
    m = snap.get("metrics")
    if not m:
        print(f"Divergent fields: {snap.get('rpc_divergent_fields')}")
        return
    reth = m["reth"]
    dp = m["deposit_pool"]
    rpl = m["rpl"]
    qv = m["queues_and_validators"]
    ora = m["oracles_and_rewards"]
    print(f"rETH: rate={reth['exchange_rate']} ETH | supply={reth['total_supply']} rETH | backing={reth['implied_eth_backing_eth']} ETH | burn_buffer={reth['total_collateral_eth']} ETH ({reth['burn_buffer_pct']}%)")
    print(f"Deposit Pool: bal={dp['balance_eth']} ETH | node={dp['node_balance_eth']} ETH | user={dp['user_balance_eth']} ETH | excess={dp['excess_balance_eth']} ETH | util={dp['utilization_pct']}%")
    print(f"RPL: price={rpl['price_eth']} ETH | staked={rpl['total_staked']} ({rpl['staked_pct_of_supply']}% supply) [megapool={rpl['megapool_staked']}, legacy={rpl['legacy_staked']}] | backing_ratio={rpl['protocol_rpl_to_reth_backing_pct']}%")
    print(f"Validators: nodes={qv['node_count']} | megapool_vals={qv['megapool_validator_count']} | minipools active={qv['minipool_active_count']} staking={qv['minipool_staking_count']} finalised={qv['minipool_finalised_count']}")
    print(f"Queue: total={qv['dp_total_queue_length']} (express={qv['dp_express_queue_length']}, standard={qv['dp_standard_queue_length']}, legacy={qv['dp_minipool_queue_length']}) | head_assignable={qv['queue_top_assignment_possible']} | head_age={qv['queue_head_age_blocks']} blocks")
    print(f"Oracles: prices_lag={ora['prices_lag_blocks']} blk | balances_lag={ora['balances_lag_blocks']} blk | reward_idx={ora['reward_index']} | smoothing_pool={ora['smoothing_pool_balance_eth']} ETH")
    for alert in snap.get("alerts") or []:
        print(f"ALERT [{alert['severity'].upper()}] {alert['id']}: {alert['title']} ({alert['value']})")


def _print_sim(sim: list[dict], block: Optional[int], rpl_price_eth: str) -> None:
    hdr = f"RPL Price-Drop Stress Simulation (base RPL/ETH={rpl_price_eth}"
    if block is not None:
        hdr += f", block={block}"
    print(hdr + ")")
    for s in sim:
        print(
            f"\nDrop -{s['drop_pct']}% -> RPL/ETH={s['shocked_rpl_price_eth']} | "
            f"Staked RPL value={s['shocked_total_staked_eth']} ETH | "
            f"RPL/rETH backing={s['shocked_rpl_to_reth_backing_pct']}%"
        )
        if "node" in s:
            n = s["node"]
            status = "OK" if n["meets_legacy_minimum"] else "BELOW_MIN_LEGACY"
            print(
                f"  Node: total_collat={n['shocked_total_collateral_pct']}% | "
                f"legacy_collat={n['shocked_legacy_collateral_pct']}% | "
                f"legacy_surplus={n['legacy_rpl_surplus_rpl']} RPL [{status}]"
            )
        else:
            ok_cohorts = [f"{c['starting_collateral_pct']}%" for c in s["cohorts"] if c["above_min_legacy_threshold"]]
            fail_cohorts = [f"{c['starting_collateral_pct']}%" for c in s["cohorts"] if not c["above_min_legacy_threshold"]]
            print(f"  Legacy min ({s['min_legacy_threshold_pct']}%): PASS={ok_cohorts or ['none']} | FAIL={fail_cohorts or ['none']}")


def _print_node(res: dict) -> None:
    print(f"Node Operator: {res['node_address']} | exists={res['exists']} | block={res['block_number']} ({res['as_of_utc']})")
    print(f"Withdrawal: {res['withdrawal_address']} | RPL Withdrawal: {res['rpl_withdrawal_address']}")
    print(f"Smoothing Pool: {res['smoothing_pool_opted_in']} | Express Tickets: {res['express_ticket_count']}")
    r = res["rpl"]
    e = res["eth"]
    mp = res["minipools"]
    mg = res["megapool"]
    print(f"RPL: staked={r['total_staked']} (megapool={r['megapool_staked']}, legacy={r['legacy_staked']}, unstaking={r['unstaking']}, locked={r['locked']})")
    print(f"Collateral: total={r['total_collateral_pct']}% | legacy={r['legacy_collateral_pct']}% | min_legacy_req={r['min_legacy_required']} RPL | legacy_surplus={r['legacy_surplus']} RPL | meets_min={r['meets_legacy_minimum']}")
    print(f"ETH: bonded={e['bonded_eth']} | borrowed={e['borrowed_eth']} | credit={e['credit_balance_eth']}")
    print(f"Minipools: total={mp['total']} active={mp['active']} staking={mp['staking']} finalised={mp['finalised']}")
    if mg["deployed"]:
        print(f"Megapool ({mg['address']}): vals={mg['validator_count']} active={mg['active_validator_count']} exiting={mg['exiting_validator_count']} debt={mg['debt_eth']} ETH bond={mg['node_bond_eth']} ETH pending_rewards={mg['pending_rewards_eth']} ETH")
    else:
        print(f"Megapool: not deployed (expected {mg['address']})")
    if "rpl_drop_simulation" in res:
        _print_sim(res["rpl_drop_simulation"], res["block_number"], r["price_eth"])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rp-health-watch",
        description="Dual-RPC Ethereum Mainnet Rocket Pool health, queue, RPL collateral & megapool monitor.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_snap = sub.add_parser("snapshot", help="Collect a dual-RPC pinned Rocket Pool Mainnet snapshot.")
    p_snap.add_argument("--out-dir", type=Path, default=None, help="Directory to write feed.json, readings.json/csv, metrics.prom.")
    p_snap.add_argument("--block", type=int, default=None, help="Pin to a specific Ethereum block number.")
    p_snap.add_argument("--dry-run", action="store_true", help="Do not write output files.")
    p_snap.add_argument("--json", action="store_true", help="Print JSON output to stdout.")
    p_snap.add_argument("--rpc-a", default=DEFAULT_RPC_A, help="Primary Ethereum JSON-RPC URL.")
    p_snap.add_argument("--rpc-b", default=DEFAULT_RPC_B, help="Secondary Ethereum JSON-RPC URL.")

    p_sim = sub.add_parser("simulate-rpl-drop", help="Run exact integer RPL/ETH price-drop stress scenarios.")
    p_sim.add_argument("--drop-pct", type=_parse_drop_pcts, default=[10.0, 25.0, 40.0, 50.0], help="Comma-separated drop percentages (e.g. 10,25,40).")
    p_sim.add_argument("--feed", type=Path, default=None, help="Optional local feed.json to run offline without RPC calls.")
    p_sim.add_argument("--block", type=int, default=None, help="Pin to a specific block when fetching live.")
    p_sim.add_argument("--json", action="store_true", help="Print JSON output.")
    p_sim.add_argument("--rpc-a", default=DEFAULT_RPC_A)
    p_sim.add_argument("--rpc-b", default=DEFAULT_RPC_B)

    p_node = sub.add_parser("node", help="Inspect a Rocket Pool node operator live on Mainnet.")
    p_node.add_argument("address", help="Node operator Ethereum address.")
    p_node.add_argument("--simulate-drop", type=_parse_drop_pcts, default=None, help="Optional comma-separated RPL drop percentages.")
    p_node.add_argument("--block", type=int, default=None, help="Optional pinned block number.")
    p_node.add_argument("--rpc", default=DEFAULT_RPC_A, help="Ethereum JSON-RPC URL.")
    p_node.add_argument("--json", action="store_true", help="Print JSON output.")

    p_prom = sub.add_parser("prom", help="Export Prometheus text metrics (stdout, file, or HTTP server).")
    p_prom.add_argument("--feed", type=Path, default=None, help="Optional local feed.json.")
    p_prom.add_argument("--out", type=Path, default=None, help="Write metrics to file instead of stdout.")
    p_prom.add_argument("--serve", action="store_true", help="Run an HTTP /metrics exporter server.")
    p_prom.add_argument("--host", default="127.0.0.1")
    p_prom.add_argument("--port", type=int, default=9108)
    p_prom.add_argument("--rpc-a", default=DEFAULT_RPC_A)
    p_prom.add_argument("--rpc-b", default=DEFAULT_RPC_B)

    p_reg = sub.add_parser("verify-registry", help="Cross-check RocketStorage contract resolution across two RPCs.")
    p_reg.add_argument("--block", type=int, default=None)
    p_reg.add_argument("--rpc-a", default=DEFAULT_RPC_A)
    p_reg.add_argument("--rpc-b", default=DEFAULT_RPC_B)
    p_reg.add_argument("--json", action="store_true")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "snapshot":
        snap = collect_snapshot(
            rpc_a_url=args.rpc_a,
            rpc_b_url=args.rpc_b,
            pinned_block=args.block,
        )
        if args.out_dir is not None and not args.dry_run:
            write_outputs(snap, args.out_dir)
        if args.json:
            print(json.dumps(snap, indent=2))
        else:
            _print_snapshot_summary(snap)
        return 0 if snap["rpc_agreement"] != "unavailable" else 2

    if args.command == "simulate-rpl-drop":
        snap = _load_or_fetch_snapshot(args.feed, args.rpc_a, args.rpc_b, args.block)
        if snap.get("metrics") is None:
            print("Cannot simulate: snapshot has no consensus metrics (rpc_divergence or unavailable).", file=sys.stderr)
            return 2
        sim = simulate_rpl_drop(snap["metrics"], args.drop_pct)
        if args.json:
            print(
                json.dumps(
                    {
                        "block_number": snap["block_number"],
                        "as_of_utc": snap["as_of_utc"],
                        "base_rpl_price_eth": snap["metrics"]["rpl"]["price_eth"],
                        "scenarios": sim,
                    },
                    indent=2,
                )
            )
        else:
            _print_sim(sim, snap["block_number"], snap["metrics"]["rpl"]["price_eth"])
        return 0

    if args.command == "node":
        res = inspect_node(
            args.address,
            rpc_url=args.rpc,
            block_number=args.block,
            drop_pcts=args.simulate_drop,
        )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            _print_node(res)
        return 0

    if args.command == "prom":
        if args.serve:
            def _load() -> dict:
                if args.feed is not None and args.feed.exists():
                    return json.loads(args.feed.read_text(encoding="utf-8"))
                return collect_snapshot(rpc_a_url=args.rpc_a, rpc_b_url=args.rpc_b)
            serve_metrics(_load, host=args.host, port=args.port)
            return 0
        snap = _load_or_fetch_snapshot(args.feed, args.rpc_a, args.rpc_b, None)
        text = render_prometheus(snap)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0

    if args.command == "verify-registry":
        ca = JsonRpcClient(args.rpc_a)
        cb = JsonRpcClient(args.rpc_b)
        block = args.block
        if block is None:
            block = choose_pinned_block(ca.get_block_number(), cb.get_block_number(), confirmations=2)
        tag = hex(block)
        reg_a = decode_registry_results(CONTRACT_NAMES, ca.batch_call(build_registry_requests(ROCKET_STORAGE_MAINNET, tag)))
        reg_b = decode_registry_results(CONTRACT_NAMES, cb.batch_call(build_registry_requests(ROCKET_STORAGE_MAINNET, tag)))
        agreement, divergence, diff = compare_snapshots(reg_a, reg_b)
        payload = {
            "block_number": block,
            "rocket_storage": ROCKET_STORAGE_MAINNET,
            "rpc_agreement": agreement,
            "rpc_divergence": divergence,
            "divergent_contracts": diff,
            "contracts": reg_a if agreement == "agreed" else None,
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print(f"RocketStorage registry check @ block {block}: {agreement} ({len(reg_a)} contracts)")
            if diff:
                print(f"Divergent contracts: {diff}")
            else:
                for name, addr in reg_a.items():
                    print(f"  {name:38s} {addr}")
        return 0 if agreement == "agreed" else 1

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
