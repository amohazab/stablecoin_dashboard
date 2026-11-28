"""Step 11 round C-1 (gate 6): Q49's labels (LUSD alone names the Stability Pool depositors) and
Q38's Member-2 target symbol. No network."""

from __future__ import annotations

import pathlib
import re
import tomllib

from factory.report import llm

REPO = pathlib.Path(__file__).resolve().parents[1]
W = tomllib.loads((REPO / "templates/wording.toml").read_text(encoding="utf-8"))


def test_the_label_overlay_is_lusd_only_and_q49_words_the_sp_label():
    assert llm.token_wording(W, "LUSD")["labels"]["lp_flight_share"] == \
        "share of liquidity providers and Stability Pool depositors leaving"
    for tok in ("crvUSD", "USDe"):
        assert llm.token_wording(W, tok) is W
        assert W["labels"]["lp_flight_share"] == (
            "share of liquidity providers leaving in this scenario")
    gho = llm.token_wording(W, "GHO")                  # P-11.21: GHO's backing words only
    assert gho["labels"]["lp_flight_share"] == W["labels"]["lp_flight_share"]
    assert W["labels"]["sp_effective_cell"] == \
        "Stability Pool balance less the scenario's depositor-flight share"


def test_the_member2_symbol_table_and_the_page_line():
    assert W["member2_symbol"] == {"0xdac17f958d2ee523a2206206994597c13d831ec7": "USDT",
                                   # P-11.12: BOLD's Member-2 target
                                   "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": "USDC",
                                   # P-11.22: paired stablecoins that can lead exit depth
                                   "0x6c3ea9036406852006290770bedfcaba0e23a0e8": "PYUSD",
                                   "0xcacd6fd266af91b8aed52accc382b4e165586e29": "frxUSD"}
    src = (REPO / "templates/index.html.j2").read_text(encoding="utf-8")
    line = next(x for x in src.splitlines() if "Depeg scenario target" in x)
    assert "exit.member2_target_symbol" in line and "<code>" in line
    import jinja2
    out = jinja2.Template(re.sub(r"^.*?Depeg", "Depeg", line)).render(
        rows={"exit.member2_target_symbol": 1}, v=lambda f: {"exit.member2_target_symbol": "USDT",
                                                           "exit.member2_target": "0xdac1…1ec7"}[f])
    assert "USDT (<code>0xdac1…1ec7</code>)" in out
    bare = jinja2.Template(re.sub(r"^.*?Depeg", "Depeg", line)).render(
        rows={}, v=lambda f: "0xdac1…1ec7")
    assert "target: <code>0xdac1…1ec7</code>" in bare


def test_gho_names_the_usde_link_beside_its_susde_truncation():
    addr = "0x9d39a5de30e57443bff2a8307a4256c8797a3497"                    # GHO's sUSDe node
    assert W["truncated_link"][addr]["token"] == "USDe"
    assert "truncated_link" in (REPO / "templates/index.html.j2").read_text(encoding="utf-8")
    import json
    tree = json.loads(max((REPO / "out/trees/GHO").glob("2*.json")).read_text(encoding="utf-8"))
    assert addr in {n["address"] for n in tree["truncated_nodes"]}         # the page row it joins


def test_crvusd_susde_paired_row_carries_the_cross_reference_treatment():
    from factory.config import load
    row = load(REPO / "config", "crvUSD").paired[
        "0x9d39a5de30e57443bff2a8307a4256c8797a3497"]
    assert row.label == "recurses_truncated" and "analyzed-set link" in row.label_source
