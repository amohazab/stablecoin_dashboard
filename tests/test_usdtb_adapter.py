"""P-12.04: the USDtb adapter's pure parts, the sheet mirror's reserve tables and the
archetype-#3 instances of the shared S1 checks (A-67)."""

import pathlib
from types import SimpleNamespace as NS

import pytest

from factory import mirror
from factory.adapters.usdtb import ethena_addresses, largest_fall
from factory.config import load
from factory.rpc import Call, RpcClient, RpcReadError
from factory.validate.harness import det_08, det_61, det_63, det_65

REPO = pathlib.Path(__file__).resolve().parents[1]
SHEET = REPO / "docs/context/intake-sheet-usdtb.md"


def test_mirror_is_the_generator_output_and_carries_the_reserve_tables():
    have = (REPO / "config/usdtb_sheet.toml").read_text(encoding="utf-8")
    assert mirror.generate(SHEET, "USDtb") == have
    x = mirror.parse_examination(SHEET, "USDtb")
    assert x["reserves_total"] == "538401872" and x["as_of"] == "2026-09-30T23:59:59Z"
    assert mirror.parse_comparands(SHEET, "USDtb")["default_admin"].startswith("0xd93826bb")


def test_config_ties_each_category_node_to_an_examination_line():
    cfg = load(REPO / "config", "USDtb")
    assert sorted(n.line for n in cfg.category_nodes.values()) == ["buidl", "cash"]
    assert cfg.market_feed["description"] == "USDtb / USD"
    assert cfg.pool_set["member2_target"] == "none"


def test_ethena_addresses_come_from_the_signed_usde_sheet():
    got = ethena_addresses(REPO)
    assert got[0] == "0x2b5ab59163a6e93b4486f6055d33ca4a115dd4d5"
    assert got[1] == "0xe3490297a08d6fc8da46edb7b6142e4f461b62d3"
    assert len(got) == len(set(got)) == 14


def test_largest_fall_replays_the_start_and_finds_the_window():
    # start 100 at block 0; -10 at 20, -40 at 25, +5 at 200; end supply 55
    events = [(20, -10), (25, -40), (200, 5)]
    got = largest_fall(events, end_supply=55, start_block=0, end_block=300, window=10)
    assert got["start_supply"] == 100
    assert got["fall"] == pytest.approx(0.5) and got["to_block"] - got["from_block"] == 10
    assert (got["from_supply"], got["to_supply"]) == (100, 50)


def test_the_second_pin_reads_total_supply_only():
    client = RpcClient.__new__(RpcClient)
    client._run_block = 100
    with pytest.raises(RpcReadError, match="totalSupply"):
        client.read_as_of(Call("0x" + "11" * 20, "paused()", ("bool",)), 90)
    with pytest.raises(RpcReadError, match="after run_block"):
        client.read_as_of(Call("0x" + "11" * 20, "totalSupply()", ("uint256",)), 101)


def _bundle(lines, chains=("ethereum", "solana"), first=False):
    return NS(reserve=NS(lines=lines, chains=list(chains)), nodes=[], synthetic=None,
              header=NS(first_run=first, token="USDtb"), first_run_literals=None)


def test_a67_near_bound_below_100_10_percent():
    def ctx(reserves):
        return {"sheet": {"examination": {"reserves_total": reserves,
                                          "tokens_total": "1000000"}}}
    assert det_61(_bundle({}), ctx("1001000")) is None
    assert det_61(_bundle({}), ctx("1000999")) == ("T-07", 1)


def test_a67_chain_added_removed_share_shift_and_unlisted_line():
    prior = {"prior_bundle": _bundle({"cash": 10, "buidl": 90})}
    same = _bundle({"cash": 10, "buidl": 90})
    assert det_63(same, prior) is None and det_65(same, prior) is None
    assert det_63(_bundle({}, ("ethereum", "solana", "base")), prior) == ("T-06", 1)
    assert det_63(_bundle({}, ("ethereum",)), prior) == ("T-12", 2)
    assert det_65(_bundle({"cash": 25, "buidl": 75}), prior) == ("T-04", 1)
    nodes = {"category_nodes": {"c": NS(line="cash"), "b": NS(line="buidl")}}
    assert det_08(same, nodes) is None
    assert det_08(_bundle({"cash": 10, "buidl": 87, "tbills": 3}), nodes) == ("T-01", 1)
    assert det_08(_bundle({"cash": 10, "buidl": 80, "tbills": 10}), nodes) == ("T-09", 2)


def test_a67_a_line_leaving_the_top_three_fires_t04_without_a_10pp_shift():
    prior = {"prior_bundle": _bundle({"cash": 5, "buidl": 95})}
    assert det_65(_bundle({"buidl": 95}), prior) == ("T-04", 1)
