"""P-14.04: RLUSD's config round - the mirror's six-role comparand sets and network list,
the profile's tag map, and the MultiSign holder probe."""

import pathlib
import tomllib
from types import SimpleNamespace as NS

from factory import mirror
from factory import reserve_profile as rp
from factory.adapters.rlusd import ripple_holder_kind

REPO = pathlib.Path(__file__).resolve().parents[1]
SHEET = REPO / "docs/context/intake-sheet-rlusd.md"


def test_the_mirror_is_the_generators_output_and_parses_whole():
    assert (REPO / "config/rlusd_sheet.toml").read_text(encoding="utf-8") == \
        mirror.generate(SHEET, "RLUSD")
    m = tomllib.loads((REPO / "config/rlusd_sheet.toml").read_text(encoding="utf-8"))
    assert len(m["first_run_read"]) == mirror.count_first_run_tags(SHEET, "RLUSD")  # DET-75
    assert m["networks"][:2] == ["XRP Ledger", "Ethereum"]          # a top-level key
    c = m["comparands"]
    assert set(c) == {"implementation", *rp.profile("RLUSD")["roles"]}
    assert isinstance(c["burner"], list) and len(c["minter"]) == 2
    assert "adj_timing" in m["examination"] and "line_timing" not in m["examination"]


def test_the_tag_map_names_each_sheets_own_registry():
    assert [rp.tag("USDtb", k) for k in ("feed", "supply_fall", "ethena")] == \
        ["FR-T10", "FR-T12", "FR-T15"]
    assert [rp.tag("RLUSD", k) for k in ("feed", "supply_fall", "ethena")] == \
        ["FR-R09", "FR-R11", "FR-R14"]


class _Rpc:
    def __init__(self, code, answers):
        self._code, self._answers = code, answers

    def code(self, addr):
        return self._code

    def read(self, calls):
        out = []
        for c in calls:
            v = self._answers.get(c.signature)
            out.append(NS(ok=v is not None, one=lambda v=v: v))
        return out


def test_a_ripple_multisign_is_a_weighted_multisig():
    rpc = _Rpc("0x60", {"quorum()": 7, "signers()": ["0x" + "1" * 40, "0x" + "2" * 40],
                        "signerWeight(address)": 3})
    assert ripple_holder_kind(rpc, "0xab") == ("multisig", None,
                                               {"quorum": 7, "signers": 2, "weight_sum": 6})
    assert ripple_holder_kind(_Rpc("0x", {}), "0xab")[0] == "eoa"
