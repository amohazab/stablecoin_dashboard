"""P-13.03 (A-72): archetype #4's S1 entries DET-94..97 on a minimal balance-sheet block."""

import types

import pytest

from factory.schema import BalanceSheetBlock, LedgerIlk
from factory.validate.harness import Level3, det_94, det_95, det_96, det_97

RAD, WAD = 10 ** 45, 10 ** 18
SIGNED = {"usds_implementation": "0xAb", "pause_delay": "172800", "dai_wards": ["0x01"]}


def bundle(**kw):
    base = dict(reads={}, vat_debt=110 * RAD, vice=10 * RAD, psm_tin=0, psm_tout=0,
                ilks=[LedgerIlk(ilk="ETH-A", registry_class=1, in_registry=True, debt=60 * RAD,
                                clip_stopped=0),
                      LedgerIlk(ilk="LSE", registry_class=7, in_registry=True, debt=40 * RAD,
                                clip_stopped=0)],
                comparands={"usds_implementation": "0xab", "pause_delay": 172800,
                            "dai_wards": ["0x01"]})
    base.update(kw)
    return types.SimpleNamespace(balance_sheet=BalanceSheetBlock(**base))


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
