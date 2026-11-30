"""P-13.03 (A-72): archetype #4's S1 entries DET-94..97 on a minimal balance-sheet block."""

import types

import pytest

from factory.schema import BalanceSheetBlock, LedgerIlk
from factory.validate.harness import Level3, det_94, det_95, det_96, det_97

RAD, WAD = 10 ** 45, 10 ** 18
SIGNED = {"usds_implementation": "0xAb", "pause_delay": "172800", "dai_wards": ["0x01"]}


def bundle(**kw):
    base = dict(reads={}, vat_debt=110 * RAD, vice=10 * RAD, psm_tin=0, psm_tout=0,
                psm_pocket_gem=0,
                ilks=[LedgerIlk(ilk="ETH-A", registry_class=1, in_registry=True, debt=60 * RAD,
                                clip_stopped=0),
                      LedgerIlk(ilk="LSE", registry_class=7, in_registry=True, debt=40 * RAD,
                                clip_stopped=0)],
                comparands={"usds_implementation": "0xab", "pause_delay": 172800,
                            "dai_wards": ["0x01"]})
    base.update(kw)
    return types.SimpleNamespace(balance_sheet=BalanceSheetBlock(**base), reserve=None,
                                 synthetic=None)


def test_identity_holds_within_one_token_and_fails_closed_otherwise():
    assert det_94(bundle(), {}) is None
    assert det_94(bundle(vat_debt=110 * RAD + RAD // 2), {}) is None
    with pytest.raises(Level3) as e:
        det_94(bundle(vat_debt=112 * RAD), {})
    assert e.value.fired == [("T-38", 3)]


def test_debt_outside_the_registry_is_level_3():
    out = LedgerIlk(ilk="X", registry_class=1, in_registry=False, debt=RAD)
    with pytest.raises(Level3, match="outside the registry"):
        det_94(bundle(ilks=bundle().balance_sheet.ilks + [out]), {})


def test_a_stopped_clipper_fires_t36_and_a_halted_module_t37():
    b = bundle()
    b.balance_sheet.ilks[1].clip_stopped = 3
    assert det_95(b, {}) == ("T-36", 1) and det_95(bundle(), {}) is None
    assert det_96(bundle(psm_tout=2 * 10 ** 16), {}) == ("T-37", 1)
    assert det_96(bundle(psm_tin=10 ** 16), {}) is None


def test_comparands_compare_case_blind_and_fire_t39_on_any_move():
    ctx = {"sheet": {"comparands": SIGNED}}
    assert det_97(bundle(), ctx) is None
    moved = bundle(comparands={**bundle().balance_sheet.comparands, "pause_delay": 86400})
    assert det_97(moved, ctx) == ("T-39", 1)


def test_a_bundle_without_the_block_is_level_3_in_each_check():
    for fn in (det_94, det_95, det_96, det_97):
        with pytest.raises(Level3, match="no balance_sheet block"):
            fn(types.SimpleNamespace(balance_sheet=None), {"sheet": {"comparands": SIGNED}})


def test_an_unread_clipper_or_comparand_is_level_3():
    b = bundle()
    b.balance_sheet.ilks[0].clip_stopped = None
    with pytest.raises(Level3, match="no clipper read"):
        det_95(b, {})
    psm = LedgerIlk(ilk="PSM", registry_class=6, in_registry=True, debt=RAD)
    assert det_95(bundle(ilks=bundle().balance_sheet.ilks + [psm]), {}) is None
    gone = {k: v for k, v in bundle().balance_sheet.comparands.items() if k != "dai_wards"}
    with pytest.raises(Level3, match="no read for signed comparands"):
        det_97(bundle(comparands=gone), {"sheet": {"comparands": SIGNED}})


def test_the_usds_mirror_reproduces_and_its_comparands_parse():
    import pathlib

    from factory import mirror
    from factory.config import load
    repo = pathlib.Path(__file__).resolve().parents[1]
    sheet = repo / "docs/context/intake-sheet-usds.md"
    have = (repo / "config/usds_sheet.toml").read_text(encoding="utf-8")
    assert mirror.generate(sheet, "USDS") == have
    cfg = load(repo / "config", "USDS")
    assert cfg.sheet["comparands"]["dai_wards"] == ["MCD_JOIN_DAI"]
    assert set(cfg.class_nodes) == {3, 5} and len(cfg.sheet["first_run_read"]) == 24
    assert mirror.archetype("USDS") == "balance_sheet"


def test_near_bound_instances_and_the_one_path():
    from decimal import Decimal

    from factory.provenance import AnalystSupplied
    from factory.schema import RedemptionPath, SyntheticRead
    from factory.validate.harness import balance_sheet_near_bound, det_61, det_66

    def rd(tag, v):
        return SyntheticRead(tag_id=tag, field_path="x", value=v, provenance=[])
    reads = {"FR-U08": rd("FR-U08", {"PSM": {"line": 100 * RAD}}),
             "FR-U10": rd("FR-U10", {"line_rad": 50 * RAD, "ilk": "LSE"}),
             "FR-U05": rd("FR-U05", {"khump": -200 * RAD, "buffer": -40 * RAD}),
             "FR-U07": rd("FR-U07", {"gem": "0x" + "a" * 40})}
    psm = LedgerIlk(ilk="PSM", registry_class=6, in_registry=True, debt=30 * RAD)
    b = bundle(reads=reads, ilks=bundle().balance_sheet.ilks + [psm])
    u = balance_sheet_near_bound(b)
    assert u == {"auto_line_PSM": Decimal("0.3"), "stusds_line": Decimal("0.8"),
                 "surplus_buffer": Decimal("0.2")}
    assert det_61(b, {"sheet": {}}) == ("T-07", 1)
    path = RedemptionPath(r1_path="module_on_chain", r2_who="anyone",
                          r3_received=["0x" + "a" * 40], r4_rate="face_value", r5_minimum="none",
                          r6_gates=[{"kind": "pausable"}, {"kind": "capacity_limited"}],
                          r7_capacity="balance_sheet.psm_pocket_gem", r8="x",
                          r9_legal_claim="no_pure_protocol",
                          r10_provenance=AnalystSupplied(source="s", date="2026-11-29"))
    b.redemption_paths = [path]
    b.header = types.SimpleNamespace(token="USDS")
    det_66(b, {})
    b.redemption_paths = [path.model_copy(update={"r2_who": "whitelisted"})]
    with pytest.raises(Level3, match="differs from the sheet"):
        det_66(b, {})


def test_the_3pool_port_reproduces_get_dy_and_the_withdrawal_at_a_recorded_block():
    """P-13.05 (R-17): block 26522815, `out/research/USDS/r17-3pool.txt` - the chain's
    `get_dy` and `calc_withdraw_one_coin` against the `plain_2020` port, to the unit."""
    from factory.depth import PoolState, exit_index, get_dy
    st = PoolState(address="0xbebc44782c7db0a1a60cb6fe97d0b483032ff1c7", kind="plain_2020",
                   coins=("dai", "usdc", "usdt"), decimals=(18, 6, 6),
                   balances=(25965122577869551697073767, 24815441057736, 109379519295950),
                   amp=400000, fee=1500000, rates=(10 ** 18, 10 ** 30, 10 ** 30),
                   total_supply=None)
    assert get_dy(st, 0, 1, 10 ** 24) == 999753710861
    assert get_dy(st, 0, 2, 10 ** 25) == 10004414168510
    assert get_dy(st, 1, 0, 10 ** 12) == 999856681056901696212497
    assert get_dy(st, 2, 0, 10 ** 13) == 9984422107655226037784254
    assert exit_index(st, 0) == 2
    assert get_dy(st, 0, 2, 104012392138550063372477067) == 103910203494078
    two = PoolState(address="x", kind="plain_v6", coins=("a", "b"), decimals=(18, 18),
                    balances=(1, 1), amp=1, fee=0, rates=(1, 1))
    assert exit_index(two, 0) == 1 and exit_index(two, 1) == 0


def test_the_promoted_tree_replays_from_its_bundle():
    """P-13.06 (A-75): the first USDS tree folds again from its bundle to the same nodes,
    passes its eleven S2 rows, and its reconciliation gap equals the buffer to rounding."""
    import pathlib
    from decimal import Decimal

    from factory import tree as T
    from factory.config import load
    from factory.schema import Bundle, VerifiabilityTree
    from factory.validate.harness import run_tree_checks
    repo = pathlib.Path(__file__).resolve().parents[1]
    b = Bundle.model_validate_json((repo / "out/bundles/USDS/26522973.json").read_text("utf-8"))
    stored = VerifiabilityTree.model_validate_json(
        (repo / "out/trees/USDS/26522973.json").read_text("utf-8"))
    t = T.fold(b, load(repo / "config", "USDS"))
    assert t.balance_sheet["nodes"] == stored.balance_sheet["nodes"]
    assert t.shares == stored.shares and t.root.backing_value == stored.root.backing_value
    assert all(r.result == "pass" for r in run_tree_checks(b, t))
    rec = t.balance_sheet["reconciliation"]
    assert abs(Decimal(rec["difference"])) < 10 ** 6            # wad rounding, far below a cent
    assert Decimal(t.balance_sheet["ledger_coverage"]) < 1


def test_the_promoted_stress_file_carries_memo_4s_nineteen_cells():
    """P-13.07 (A-76): the first USDS stress file - 19 cells in memo #4 §6's order, the
    headline S1-h05, each row's coverage on the tree's basis; DET-44 holds."""
    import pathlib
    from decimal import Decimal

    from factory.schema import Bundle, StressReport, VerifiabilityTree
    from factory.validate.harness import det_44
    repo = pathlib.Path(__file__).resolve().parents[1]
    r = StressReport.model_validate_json(
        (repo / "out/stress/USDS/26522973.json").read_text("utf-8"))
    t = VerifiabilityTree.model_validate_json(
        (repo / "out/trees/USDS/26522973.json").read_text("utf-8"))
    b = Bundle.model_validate_json((repo / "out/bundles/USDS/26522973.json").read_text("utf-8"))
    assert det_44(b, t, r) == "19 cells, headline S1-h05"
    cells = {c["id"]: c for c in r.balance_sheet["cells"]}
    head = cells["S1-h05"]
    exposure = Decimal(r.balance_sheet["inputs"]["net_allocator_exposure"])
    assert Decimal(head["loss"]) == Decimal("0.05") * exposure
    net = Decimal(t.balance_sheet["net_supply"]["net"])
    assert Decimal(head["post_loss_coverage"]) == (Decimal(t.root.backing_value)
                                                   - Decimal(head["loss"])) / net
    assert all(r_.result == "pass" for r_ in r.checks)


def test_the_report_table_resolves_from_the_promoted_chain():
    """P-13.09 (A-77): the archetype-#4 flat table resolves every row from the bundle, tree,
    stress file, mirror and wording at 26523310, and the assumptions block carries the ten
    required IDs."""
    import json
    import pathlib
    import tomllib

    from factory.report import assumptions, balance_table
    from factory.schema import Bundle
    from factory.validate.harness import balance_sheet_near_bound
    repo = pathlib.Path(__file__).resolve().parents[1]

    def j(p):
        return json.loads((repo / p).read_text("utf-8"))
    b = Bundle.model_validate_json((repo / "out/bundles/USDS/26523310.json").read_text("utf-8"))
    mirror = json.loads(json.dumps(tomllib.loads((repo / "config/usds_sheet.toml").read_text(
        "utf-8")), default=str))
    wording = tomllib.loads((repo / "templates/wording.toml").read_text("utf-8"))
    gate = {"DET-61": {k: str(x) for k, x in balance_sheet_near_bound(b).items()}}
    rows = balance_table.build_rows(j("out/bundles/USDS/26523310.json"),
                                    j("out/trees/USDS/26523310.json"),
                                    j("out/stress/USDS/26523310.json"), mirror, wording, gate)
    ids = {r["field_id"] for r in rows}
    assert {"coverage.ledger", "net.net", "cell.S1-h05.post_loss_coverage",
            "exit.curve.s0.02.total", "mech.stopped.lsev2_sky_a"} <= ids
    got = {a["id"] for a in assumptions.build("USDS", rows) if a["required"]}
    assert got == set(assumptions.REQUIRED_BALANCE) and len(got) == 11


def test_the_backstop_line_stops_when_its_state_moves():
    """P-13.09 (reviewer decision): the backstop line is bound to FR-U05's reads."""
    import pytest

    from factory.report.render import MAX_UINT, BackstopStop, backstop_holds
    mkr = "0x9f8f72aa9304c8b593d555f12ef6589cc3a579a2"

    def rows(sump):
        vals = {"sump": sump, "hump": MAX_UINT, "flop_gem": mkr, "mkr": mkr}
        return {f"ledger.buffer.{k}": {"value": x} for k, x in vals.items()}
    backstop_holds(rows(MAX_UINT))
    with pytest.raises(BackstopStop):
        backstop_holds(rows(50_000 * 10 ** 45))


def test_every_allocator_subproxy_holds_a_mint_row():
    """P-13.11 (gate (d) B item 1; memo #4 §13): each allocator's draw right is a `mint` row
    held through its SubProxy, whatever its debt - Pattern and Interval included."""
    import json
    import pathlib
    repo = pathlib.Path(__file__).resolve().parents[1]
    b = json.loads((repo / "out/bundles/USDS/26524140.json").read_text("utf-8"))
    vaults = b["balance_sheet"]["reads"]["FR-U09"]["value"]["vaults"]
    rows = {a["holder_address"]: a for a in b["admin_surface"] if a["power"] == "mint"}
    for v in vaults.values():
        row = rows[v["subproxy"]]
        assert v["vault"] in row["scope"] and row["delay_bucket"] == "none"


def test_t28_reads_written_sections_withheld_only_when_det80_is_its_only_source():
    """P-13.14 (A-79): T-28's printed title is "written sections withheld" when every T-28
    trigger of the run comes from DET-80; any other source keeps the table's title."""
    from factory.rubric import T28_WITHHELD_TITLE, t28_withheld_only
    assert T28_WITHHELD_TITLE == "written sections withheld"
    assert t28_withheld_only([{"trigger": "T-07", "source_entry": "DET-61"},
                              {"trigger": "T-28", "source_entry": "DET-80"}])
    assert not t28_withheld_only([{"trigger": "T-28", "source_entry": "DET-80"},
                                  {"trigger": "T-28", "source_entry": "DET-18"}])
    assert not t28_withheld_only([{"trigger": "T-07", "source_entry": "DET-61"}])
