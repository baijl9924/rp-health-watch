"""Comprehensive test suite for rp-health-watch (compatible with pytest and unittest)."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rp_health_watch import ROCKET_STORAGE_MAINNET
from rp_health_watch.cli import main as cli_main
from rp_health_watch.collector import collect_snapshot, snapshot_to_history_row, write_outputs
from rp_health_watch.contracts import (
    CONTRACT_NAMES,
    PROTOCOL_CALL_SPECS,
    build_protocol_requests,
    build_registry_requests,
    decode_protocol_results,
    decode_registry_results,
)
from rp_health_watch.keccak import (
    decode_address,
    decode_address_array,
    decode_bool,
    decode_int256,
    decode_queue_top,
    decode_uint256,
    decode_uint256_array,
    encode_address,
    encode_bytes32,
    encode_call,
    encode_uint256,
    is_zero_address,
    keccak256,
    normalize_address,
    rocket_storage_contract_key,
    selector,
    to_checksum_address,
)
from rp_health_watch.math_engine import (
    WEI,
    bps_trunc,
    build_metrics_payload,
    evaluate_alerts,
    format_bps_pct,
    format_units_trunc,
    simulate_rpl_drop,
)
from rp_health_watch.node_check import inspect_node
from rp_health_watch.prometheus import render_prometheus
from rp_health_watch.rpc import (
    JsonRpcClient,
    RpcError,
    choose_pinned_block,
    compare_snapshots,
)


def _word_uint(val: int) -> str:
    return "0x" + f"{val:064x}"


def _word_int(val: int) -> str:
    if val < 0:
        val = (1 << 256) + val
    return "0x" + f"{val:064x}"


def _word_addr(addr: str) -> str:
    return "0x" + "0" * 24 + normalize_address(addr)[2:]


def _sample_raw() -> dict:
    return {
        "dp_balance_wei": 16 * WEI,
        "dp_node_balance_wei": 2800 * WEI,
        "dp_user_balance_wei": -2784 * WEI,
        "dp_excess_balance_wei": 0,
        "dp_max_deposit_amount_wei": 6_000_000 * WEI,
        "dp_minipool_queue_length": 0,
        "dp_express_queue_length": 200,
        "dp_standard_queue_length": 400,
        "dp_total_queue_length": 600,
        "dp_queue_index": 4000,
        "queue_top_receiver": "0xC97c835F6d89441BC9B4b59A1560fB099be02cff",
        "queue_top_assignment_possible": False,
        "queue_top_head_moved_block": 26_700_000,
        "reth_exchange_rate_wei": 1_178_500_000_000_000_000,
        "reth_total_supply_wei": 300_000 * WEI,
        "reth_total_collateral_wei": 100 * WEI,
        "reth_collateral_rate_wei": 0,
        "rpl_total_supply_wei": 23_000_000 * WEI,
        "rpl_total_staked_wei": 8_000_000 * WEI,
        "rpl_megapool_staked_wei": 3_600_000 * WEI,
        "rpl_legacy_staked_wei": 4_400_000 * WEI,
        "prices_block": 26_712_000,
        "rpl_price_wei": 650_000_000_000_000,  # 0.00065 ETH/RPL
        "balances_block": 26_712_000,
        "balances_timestamp": 1_798_260_000,
        "oracle_total_eth_wei": 353_550 * WEI,
        "oracle_staking_eth_wei": 350_000 * WEI,
        "oracle_reth_supply_wei": 300_000 * WEI,
        "oracle_eth_utilization_wei": 990_000_000_000_000_000,
        "node_count": 4177,
        "minipool_count": 42315,
        "minipool_active_count": 10832,
        "minipool_staking_count": 10822,
        "minipool_finalised_count": 31483,
        "minipool_vacant_count": 0,
        "legacy_queue_length": 0,
        "legacy_queue_effective_capacity_wei": 0,
        "megapool_validator_count": 5755,
        "deposit_enabled": True,
        "assign_deposits_enabled": True,
        "max_deposit_pool_size_wei": 6_000_000 * WEI,
        "deposit_fee_wei": 500_000_000_000_000,
        "express_queue_rate": 4,
        "min_legacy_rpl_stake_wei": 150_000_000_000_000_000,  # 15%
        "max_stake_for_voting_power_wei": 1_500_000_000_000_000_000,  # 150%
        "reduced_bond_wei": 4 * WEI,
        "base_bond_array_wei": [4 * WEI, 8 * WEI],
        "unstaking_period_seconds": 2_419_200,
        "withdrawal_cooldown_seconds": 0,
        "megapool_dissolve_penalty_wei": 50_000_000_000_000_000,
        "megapool_time_before_dissolve_seconds": 31_536_000,
        "reward_index": 57,
        "pending_rpl_rewards_wei": 30_000 * WEI,
        "pending_eth_rewards_wei": 5 * WEI,
        "smoothing_pool_balance_wei": 5 * WEI,
    }


def _fake_registry() -> dict[str, str]:
    return {
        name: to_checksum_address("0x" + f"{idx + 1:040x}")
        for idx, name in enumerate(CONTRACT_NAMES)
    }


def _fake_protocol_rpc_results(raw: dict) -> list[str]:
    out: list[str] = []
    for spec in PROTOCOL_CALL_SPECS:
        if spec.kind == "eth_getBalance":
            out.append(hex(raw[spec.field]))
        elif spec.field == "dp_queue_top":
            w0 = encode_address(raw["queue_top_receiver"])
            w1 = encode_uint256(1 if raw["queue_top_assignment_possible"] else 0)
            w2 = encode_uint256(raw["queue_top_head_moved_block"])
            out.append("0x" + w0 + w1 + w2)
        elif spec.field == "base_bond_array_wei":
            arr = raw[spec.field]
            words = [encode_uint256(32), encode_uint256(len(arr))] + [encode_uint256(v) for v in arr]
            out.append("0x" + "".join(words))
        elif isinstance(raw[spec.field], bool):
            out.append(_word_uint(1 if raw[spec.field] else 0))
        elif spec.field == "dp_user_balance_wei":
            out.append(_word_int(raw[spec.field]))
        else:
            out.append(_word_uint(int(raw[spec.field])))
    return out


class _FakeRpcClient:
    def __init__(self, url: str, head: int, ts: int, registry: dict[str, str], raw: dict, extra: dict | None = None):
        self.url = url
        self._head = head
        self._ts = ts
        self._registry = registry
        self._raw = raw
        self._extra = extra or {}

    def get_block_number(self) -> int:
        return self._head

    def get_block_timestamp(self, block_number: int) -> int:
        return self._ts

    def batch_call(self, calls):
        if len(calls) == len(CONTRACT_NAMES):
            return [_word_addr(self._registry[name]) for name in CONTRACT_NAMES]
        if len(calls) == len(PROTOCOL_CALL_SPECS):
            return _fake_protocol_rpc_results(self._raw)
        return [self._extra[i] for i in range(len(calls))]


class _FailingRpcClient:
    def __init__(self, url: str):
        self.url = url

    def get_block_number(self) -> int:
        raise RpcError("boom")

    def get_block_timestamp(self, block_number: int) -> int:
        raise RpcError("boom")

    def batch_call(self, calls):
        raise RpcError("boom")


class TestKeccakAndAbi(unittest.TestCase):
    def test_keccak256_empty_vector(self):
        self.assertEqual(
            keccak256(b"").hex(),
            "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
        )

    def test_keccak256_abc_vector(self):
        self.assertEqual(
            keccak256(b"abc").hex(),
            "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45",
        )

    def test_keccak256_multi_block_input(self):
        # Exercises rate-136 absorption across multiple blocks.
        digest = keccak256(b"a" * 200)
        self.assertEqual(len(digest), 32)
        self.assertNotEqual(digest, keccak256(b"a" * 199))

    def test_known_erc20_selectors(self):
        self.assertEqual(selector("totalSupply()"), "0x18160ddd")
        self.assertEqual(selector("balanceOf(address)"), "0x70a08231")

    def test_rocket_storage_key_is_32_bytes_and_deterministic(self):
        k1 = rocket_storage_contract_key("rocketDepositPool")
        k2 = rocket_storage_contract_key("rocketDepositPool")
        k3 = rocket_storage_contract_key("rocketTokenRETH")
        self.assertEqual(len(k1), 32)
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, k3)

    def test_eip55_checksum_rocket_storage(self):
        lower = ROCKET_STORAGE_MAINNET.lower()
        self.assertEqual(
            to_checksum_address(lower),
            "0x1d8f8f00cfa6758d7bE78336684788Fb0ee0Fa46",
        )

    def test_invalid_address_rejected(self):
        with self.assertRaises(ValueError):
            normalize_address("0x1234")
        with self.assertRaises(ValueError):
            normalize_address("0x" + "z" * 40)

    def test_zero_address_detection(self):
        self.assertTrue(is_zero_address("0x" + "0" * 40))
        self.assertFalse(is_zero_address(ROCKET_STORAGE_MAINNET))

    def test_decode_signed_int256_negative(self):
        self.assertEqual(decode_int256(_word_int(-2784 * WEI)), -2784 * WEI)
        self.assertEqual(decode_int256(_word_int(42)), 42)

    def test_decode_bool_address_and_queue_top(self):
        self.assertTrue(decode_bool(_word_uint(1)))
        self.assertFalse(decode_bool(_word_uint(0)))
        self.assertEqual(decode_address(_word_addr(ROCKET_STORAGE_MAINNET)), ROCKET_STORAGE_MAINNET)
        data = "0x" + encode_address(ROCKET_STORAGE_MAINNET) + encode_uint256(1) + encode_uint256(123456)
        self.assertEqual(decode_queue_top(data), (ROCKET_STORAGE_MAINNET, True, 123456))

    def test_decode_dynamic_arrays(self):
        u_data = "0x" + encode_uint256(32) + encode_uint256(2) + encode_uint256(4 * WEI) + encode_uint256(8 * WEI)
        self.assertEqual(decode_uint256_array(u_data), [4 * WEI, 8 * WEI])
        a_data = "0x" + encode_uint256(32) + encode_uint256(1) + encode_address(ROCKET_STORAGE_MAINNET)
        self.assertEqual(decode_address_array(a_data), [ROCKET_STORAGE_MAINNET])

    def test_encode_call_and_decode_uint256_validation(self):
        encoded = encode_call("getAddress(bytes32)", encode_bytes32(b"\x01" * 32))
        self.assertEqual(len(encoded), 2 + 8 + 64)
        with self.assertRaises(ValueError):
            decode_uint256("0x1234")


class TestContractRegistry(unittest.TestCase):
    def test_build_registry_requests_matches_names(self):
        reqs = build_registry_requests(ROCKET_STORAGE_MAINNET, hex(26_713_000))
        self.assertEqual(len(reqs), len(CONTRACT_NAMES))
        self.assertEqual(reqs[0]["params"][0]["to"], ROCKET_STORAGE_MAINNET)
        self.assertEqual(reqs[0]["params"][1], hex(26_713_000))

    def test_decode_registry_results_succeeds_when_complete(self):
        reg = _fake_registry()
        raw = [_word_addr(reg[name]) for name in CONTRACT_NAMES]
        decoded = decode_registry_results(CONTRACT_NAMES, raw)
        self.assertEqual(decoded, reg)

    def test_decode_registry_results_raises_on_missing_required(self):
        raw = [_word_addr("0x" + "0" * 40) for _ in CONTRACT_NAMES]
        with self.assertRaises(RuntimeError):
            decode_registry_results(CONTRACT_NAMES, raw)

    def test_build_and_decode_protocol_roundtrip(self):
        reg = _fake_registry()
        reqs = build_protocol_requests(reg, "0x10")
        self.assertEqual(len(reqs), len(PROTOCOL_CALL_SPECS))
        raw = _sample_raw()
        decoded = decode_protocol_results(_fake_protocol_rpc_results(raw))
        self.assertEqual(decoded["dp_user_balance_wei"], -2784 * WEI)
        self.assertEqual(decoded["megapool_validator_count"], 5755)
        self.assertEqual(decoded["base_bond_array_wei"], [4 * WEI, 8 * WEI])


class TestMathAndSimulation(unittest.TestCase):
    def test_format_units_trunc_rounds_down_never_up(self):
        # 1.9999999 should truncate to 1.9999, never round to 2.0000.
        self.assertEqual(format_units_trunc(1_999_999_900_000_000_000, 18, 4), "1.9999")
        self.assertEqual(format_units_trunc(-1_999_999_900_000_000_000, 18, 4), "-1.9999")

    def test_bps_trunc_handles_zero_and_negative(self):
        self.assertIsNone(bps_trunc(100, 0))
        self.assertEqual(bps_trunc(1, 3), 3333)
        self.assertEqual(bps_trunc(-1, 3), -3333)
        self.assertEqual(format_bps_pct(1572), "15.72")

    def test_build_metrics_payload_exact_wei_backing(self):
        m = build_metrics_payload(_sample_raw(), block_number=26_713_000)
        # 300,000 * 1.1785 = 353,550 ETH exact
        self.assertEqual(m["reth"]["implied_eth_backing_wei"], str(353_550 * WEI))
        # 8,000,000 * 0.00065 = 5,200 ETH
        self.assertEqual(m["rpl"]["total_staked_eth_value_wei"], str(5_200 * WEI))
        self.assertEqual(m["deposit_pool"]["user_deficit_wei"], str(2784 * WEI))
        self.assertEqual(m["queues_and_validators"]["minipool_active_non_staking_count"], 10)
        self.assertEqual(m["rpl"]["min_legacy_rpl_stake_bps"], 1500)

    def test_simulate_rpl_drop_protocol_cohorts(self):
        m = build_metrics_payload(_sample_raw(), block_number=26_713_000)
        sim = simulate_rpl_drop(m, [10, 25, 40])
        self.assertEqual(len(sim), 3)
        # At -40%, 0.00065 * 0.60 = 0.00039 ETH/RPL exact
        self.assertEqual(sim[2]["shocked_rpl_price_wei"], str(390_000_000_000_000))
        # 20% cohort * 0.60 = 12% < 15% min legacy
        cohort_20 = [c for c in sim[2]["cohorts"] if c["starting_collateral_pct"] == 20][0]
        self.assertEqual(cohort_20["shocked_collateral_bps"], 1200)
        self.assertFalse(cohort_20["above_min_legacy_threshold"])
        self.assertEqual(cohort_20["breakeven_drop_pct"], "25.00")

    def test_simulate_rpl_drop_with_node_context(self):
        m = build_metrics_payload(_sample_raw(), block_number=26_713_000)
        node_ctx = {
            "legacy_staked_rpl_wei": 30_000 * WEI,
            "total_staked_rpl_wei": 35_000 * WEI,
            "minipool_borrowed_eth_wei": 100 * WEI,
            "total_borrowed_eth_wei": 100 * WEI,
        }
        sim = simulate_rpl_drop(m, [0, 50], node_context=node_ctx)
        # Base price 0.00065 -> 30,000 RPL = 19.5 ETH >= 15 ETH (15% of 100)
        self.assertTrue(sim[0]["node"]["meets_legacy_minimum"])
        # -50% -> 0.000325 -> 30,000 RPL = 9.75 ETH < 15 ETH
        self.assertFalse(sim[1]["node"]["meets_legacy_minimum"])
        self.assertLess(int(sim[1]["node"]["legacy_rpl_surplus_wei"]), 0)

    def test_simulate_rpl_drop_rejects_invalid_pct(self):
        m = build_metrics_payload(_sample_raw(), block_number=26_713_000)
        with self.assertRaises(ValueError):
            simulate_rpl_drop(m, [100])
        with self.assertRaises(ValueError):
            simulate_rpl_drop(m, [-5])


class TestAlertsAndDualRpc(unittest.TestCase):
    def test_choose_pinned_block(self):
        self.assertEqual(choose_pinned_block(100, 104, confirmations=2), 98)
        self.assertEqual(choose_pinned_block(100, None, confirmations=2), 98)
        self.assertEqual(choose_pinned_block(1, 2, confirmations=5), 0)
        with self.assertRaises(RpcError):
            choose_pinned_block(None, None)

    def test_compare_snapshots_states(self):
        self.assertEqual(compare_snapshots({"a": 1}, {"a": 1}), ("agreed", False, []))
        self.assertEqual(compare_snapshots({"a": 1}, {"a": 2}), ("divergent", True, ["a"]))
        self.assertEqual(compare_snapshots({"a": 1}, None), ("single_source", None, []))
        self.assertEqual(compare_snapshots(None, None), ("unavailable", None, []))

    def test_collect_snapshot_agreed(self):
        reg = _fake_registry()
        raw = _sample_raw()
        ca = _FakeRpcClient("https://a", 26_713_002, 1_798_270_000, reg, raw)
        cb = _FakeRpcClient("https://b", 26_713_005, 1_798_270_000, reg, raw)
        snap = collect_snapshot(client_a=ca, client_b=cb)
        self.assertEqual(snap["block_number"], 26_713_000)
        self.assertEqual(snap["rpc_agreement"], "agreed")
        self.assertFalse(snap["rpc_divergence"])
        self.assertIsNotNone(snap["metrics"])
        self.assertIsNotNone(snap["rpl_drop_simulation"])

    def test_collect_snapshot_divergence_suppresses_top_metrics(self):
        reg = _fake_registry()
        raw_a = _sample_raw()
        raw_b = _sample_raw()
        raw_b["dp_balance_wei"] = 999 * WEI
        ca = _FakeRpcClient("https://a", 26_713_002, 1_798_270_000, reg, raw_a)
        cb = _FakeRpcClient("https://b", 26_713_002, 1_798_270_000, reg, raw_b)
        snap = collect_snapshot(client_a=ca, client_b=cb)
        self.assertEqual(snap["rpc_agreement"], "divergent")
        self.assertTrue(snap["rpc_divergence"])
        self.assertIsNone(snap["metrics"])
        self.assertIn("deposit_pool.balance_wei", snap["rpc_divergent_fields"])
        self.assertEqual(snap["alerts"][0]["id"], "rpc_divergence")

    def test_collect_snapshot_single_source_fallback(self):
        reg = _fake_registry()
        raw = _sample_raw()
        ca = _FakeRpcClient("https://a", 26_713_002, 1_798_270_000, reg, raw)
        cb = _FailingRpcClient("https://b")
        snap = collect_snapshot(client_a=ca, client_b=cb)
        self.assertEqual(snap["rpc_agreement"], "single_source")
        self.assertIsNone(snap["rpc_divergence"])
        self.assertIsNotNone(snap["metrics"])
        self.assertTrue(any(a["id"] == "single_rpc_source" for a in snap["alerts"]))

    def test_evaluate_alerts_triggers_expected_warnings(self):
        raw = _sample_raw()
        raw["deposit_enabled"] = False
        raw["prices_block"] = 26_713_000 - 15_000
        raw["dp_excess_balance_wei"] = 600 * WEI
        raw["dp_balance_wei"] = 5_800_000 * WEI  # 96.66% of 6M cap
        m = build_metrics_payload(raw, block_number=26_713_000)
        ids = {a["id"] for a in evaluate_alerts(m, "agreed")}
        self.assertIn("deposits_disabled", ids)
        self.assertIn("oracle_prices_stale", ids)
        self.assertIn("excess_deposit_pool_eth", ids)
        self.assertIn("deposit_pool_utilization", ids)
        self.assertIn("queue_head_stalled", ids)
        self.assertIn("low_reth_burn_buffer", ids)

    def test_rpc_client_batch_limit_fallback(self):
        client = JsonRpcClient("https://fake.rpc", chunk_size=25, retries=0)
        seen_sizes = []

        def fake_post(payload):
            seen_sizes.append(len(payload))
            if len(payload) > 3:
                raise RpcError("HTTP Error 400: Batch of more than 3 requests are not allowed")
            return [{"jsonrpc": "2.0", "id": item["id"], "result": hex(item["id"])} for item in payload]

        with patch.object(client, "_post", side_effect=fake_post):
            res = client.batch_call([{"method": "eth_blockNumber", "params": []} for _ in range(7)])
        self.assertEqual(len(res), 7)
        self.assertGreater(seen_sizes[0], 3)
        self.assertEqual(client.chunk_size, 3)


class TestOutputsPrometheusNodeAndCli(unittest.TestCase):
    def test_write_outputs_deduplicates_by_block(self):
        reg = _fake_registry()
        raw = _sample_raw()
        ca = _FakeRpcClient("https://a", 26_713_002, 1_798_270_000, reg, raw)
        cb = _FakeRpcClient("https://b", 26_713_002, 1_798_270_000, reg, raw)
        snap = collect_snapshot(client_a=ca, client_b=cb)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            paths = write_outputs(snap, out_dir)
            write_outputs(snap, out_dir)  # Same block twice must dedupe.
            rows = json.loads(paths["readings_json"].read_text(encoding="utf-8"))
            self.assertEqual(len(rows), 1)
            with paths["readings_csv"].open(encoding="utf-8") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual(len(csv_rows), 1)
            self.assertEqual(csv_rows[0]["block_number"], str(snap["block_number"]))
            self.assertTrue(paths["metrics_prom"].exists())

    def test_render_prometheus_contains_key_metrics(self):
        reg = _fake_registry()
        raw = _sample_raw()
        ca = _FakeRpcClient("https://a", 26_713_002, 1_798_270_000, reg, raw)
        cb = _FakeRpcClient("https://b", 26_713_002, 1_798_270_000, reg, raw)
        snap = collect_snapshot(client_a=ca, client_b=cb)
        text = render_prometheus(snap)
        self.assertIn("rocketpool_rpc_agreement_status 1", text)
        self.assertIn("rocketpool_reth_exchange_rate_eth 1.1785", text)
        self.assertIn("rocketpool_rpl_megapool_staked 3600000", text)
        self.assertIn("rocketpool_queue_total_length 600", text)
        self.assertIn("rocketpool_megapool_validator_count 5755", text)

    def test_inspect_node_with_megapool_and_simulation(self):
        reg = _fake_registry()
        node_addr = "0xff886445598d9427CE2C9b356Fa662029E8D4281"
        mega_addr = "0x3CEEA4A4D077C24Eaa0A24765b3F23143CC57bB9"

        class NodeFakeRpc:
            url = "https://node.fake"
            def get_block_number(self): return 26_713_002
            def get_block_timestamp(self, _): return 1_798_270_000
            def batch_call(self, calls):
                if len(calls) == len(CONTRACT_NAMES):
                    return [_word_addr(reg[n]) for n in CONTRACT_NAMES]
                if len(calls) == 11:
                    # Megapool calls
                    return [
                        _word_uint(2), _word_uint(2), _word_uint(0), _word_uint(0),
                        _word_uint(0), _word_uint(8 * WEI), _word_uint(56 * WEI),
                        _word_uint(0), _word_uint(0), _word_uint(0), _word_uint(64 * WEI),
                    ]
                return [
                    _word_uint(1), _word_addr(node_addr), _word_addr(node_addr), _word_uint(1), _word_uint(0),
                    _word_uint(10_000 * WEI), _word_uint(10_000 * WEI), _word_uint(0), _word_uint(0), _word_uint(0),
                    _word_uint(8 * WEI), _word_uint(8 * WEI), _word_uint(0),
                    _word_uint(56 * WEI), _word_uint(56 * WEI), _word_uint(0),
                    _word_uint(0), _word_uint(2 * WEI), _word_uint(0),
                    _word_uint(5), _word_uint(0), _word_uint(0), _word_uint(5),
                    _word_uint(1), _word_addr(mega_addr),
                    _word_uint(650_000_000_000_000), _word_uint(150_000_000_000_000_000),
                    _word_uint(1_178_500_000_000_000_000), _word_uint(300_000 * WEI),
                    _word_uint(8_000_000 * WEI), _word_uint(3_600_000 * WEI), _word_uint(4_400_000 * WEI),
                ]

        res = inspect_node(node_addr, drop_pcts=[10, 25], client=NodeFakeRpc())
        self.assertTrue(res["exists"])
        self.assertTrue(res["smoothing_pool_opted_in"])
        self.assertTrue(res["megapool"]["deployed"])
        self.assertEqual(res["megapool"]["validator_count"], 2)
        self.assertEqual(len(res["rpl_drop_simulation"]), 2)
        self.assertTrue(res["rpl"]["meets_legacy_minimum"])

    def test_cli_simulate_and_prom_from_feed(self):
        reg = _fake_registry()
        raw = _sample_raw()
        ca = _FakeRpcClient("https://a", 26_713_002, 1_798_270_000, reg, raw)
        cb = _FakeRpcClient("https://b", 26_713_002, 1_798_270_000, reg, raw)
        snap = collect_snapshot(client_a=ca, client_b=cb)
        with tempfile.TemporaryDirectory() as tmp:
            feed = Path(tmp) / "feed.json"
            prom_out = Path(tmp) / "metrics.prom"
            feed.write_text(json.dumps(snap), encoding="utf-8")
            rc1 = cli_main(["simulate-rpl-drop", "--feed", str(feed), "--drop-pct", "10,25", "--json"])
            rc2 = cli_main(["prom", "--feed", str(feed), "--out", str(prom_out)])
            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            self.assertIn("rocketpool_reth_exchange_rate_eth", prom_out.read_text(encoding="utf-8"))
            row = snapshot_to_history_row(snap)
            self.assertEqual(row["dp_total_queue_length"], 600)


if __name__ == "__main__":
    unittest.main()
