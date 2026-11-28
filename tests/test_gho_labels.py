"""P-11.21: GHO's backing figure is worded as covering GHO issued on Ethereum, and its
multisig row carries DET-68's A3. No network: a fake reader answers the Safe."""

from __future__ import annotations

import pathlib
import tomllib
import types

import jinja2
import pytest

from factory.adapters.gho import with_signers
from factory.config import load
from factory.report import llm
from factory.run import AssemblyStop
from factory.schema import AdminRow
from factory.validate import harness

REPO = pathlib.Path(__file__).resolve().parents[1]
W = tomllib.loads((REPO / "templates/wording.toml").read_text(encoding="utf-8"))
GUARDIAN = "0x2cfe3ec4d5a6811f4b8067f0de7e47dfa938aa30"
FREEZER = "0x6e51936e0ed4256f9da4794b536b619c88ff0047"


class Rpc:
    run_block = 7

    def read(self, calls):
        answers = {"getThreshold()": 4, "getOwners()": ["0x" + str(i) * 40 for i in range(7)]}
        return [types.SimpleNamespace(one=lambda v=answers[c.signature]: v) for c in calls]


def _rows():
    absence = {"kind": "absence_read", "contract": GUARDIAN, "method": "selector_absence_scan",
               "evidence": "x", "block": 7}
    return [AdminRow(power="pause", holder_address=GUARDIAN, holder_type="multisig",
                     delay_bucket="none", provenance=absence),
            AdminRow(power="pause", holder_address=FREEZER, holder_type="contract_automated",
                     delay_bucket="none", provenance=absence)]


def test_the_multisig_row_takes_its_signers_from_the_safe_and_the_signed_identity():
    got, reads = with_signers(Rpc(), load(REPO / "config", "GHO"), _rows())
    guardian, freezer = got
    assert (guardian.signers.threshold, guardian.signers.count, guardian.signers.identity) == (
        4, 7, "undisclosed")
    assert set(guardian.reads) == {"signers_threshold", "signers_owners", "signers_identity"}
    assert freezer.signers is None and reads == 2


def test_an_unlisted_multisig_stops_the_run():
    cfg = load(REPO / "config", "LUSD")
    with pytest.raises(AssemblyStop, match="admin_signers"):
        with_signers(Rpc(), cfg, _rows())


def test_det68_asks_a3_of_every_multisig_row():
    nine = ("mint", "set_ceiling", "upgrade", "pause", "freeze_asset", "blacklist_address",
            "set_oracle", "set_parameters", "seize")
    rows = _rows() + [AdminRow(power=p, holder_address=None, holder_type="none",
                               provenance={"kind": "absence_read", "contract": GUARDIAN,
                                           "method": "selector_absence_scan",
                                           "evidence": "x", "block": 7})
                      for p in nine if p != "pause"]
    bundle = types.SimpleNamespace(admin_surface=rows,
                                   header=types.SimpleNamespace(token="GHO"))
    with pytest.raises(harness.Level3, match="without A3"):
        harness.det_68(bundle, {})
    filled, _ = with_signers(Rpc(), load(REPO / "config", "GHO"), rows)
    harness.det_68(types.SimpleNamespace(admin_surface=filled, header=bundle.header), {})


def test_gho_words_the_backing_figure_and_no_other_token_moves():
    gho = llm.token_wording(W, "GHO")
    assert "issued on Ethereum" in llm.plain_label("tree.root.backing_value", "x", gho["labels"])
    assert "whether or not it has been issued" in llm.plain_label(
        "tree.root.backed_supply", "x", gho["labels"])
    assert gho["supply_covered_row"] != W["supply_covered_row"]
    for token in ("crvUSD", "LUSD", "BOLD", "USDe"):
        w = llm.token_wording(W, token)
        assert "backing_scope" not in w and w["supply_covered_row"] == "supply the tree covers"
        assert llm.plain_label("tree.root.backing_value", "x", w["labels"]) == \
            "value of all backing collateral"
    assert not any(ch.isdigit() for ch in gho["backing_scope"].replace("{backing}", ""))


def test_the_page_prints_the_scope_sentence_only_where_it_is_worded():
    src = (REPO / "templates/index.html.j2").read_text(encoding="utf-8")
    line = next(x for x in src.splitlines() if "data-line=\"backing-scope\"" in x)
    out = jinja2.Template(line + "{% endif %}").render(
        w=llm.token_wording(W, "GHO"), c=lambda f: "$331.6M")
    assert "stands behind GHO issued on Ethereum" in out and "$331.6M" in out
    assert jinja2.Template(line + "{% endif %}").render(
        w=llm.token_wording(W, "crvUSD"), c=lambda f: "x") == ""


def test_the_writer_is_told_not_to_set_backing_against_supply():
    slots = llm.prompts(REPO)["slots"]
    assert "never set an amount of backing against the supply" in \
        slots["structural_summary"]["obligations"]
