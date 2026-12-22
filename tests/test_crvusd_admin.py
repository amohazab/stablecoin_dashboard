"""crvUSD's admin surface under the owner proxy (sheet signed 2026-11-28): the DAO's route
with its vote delay and, beside it, the Emergency DAO's direct calls with no delay. No
network: a fake reader answers the proxy, the regulator and the Safe."""

from __future__ import annotations

import dataclasses
import pathlib
import types

import pytest

from factory.config import load
from factory.run import AssemblyStop, crvusd_admin_rows
from factory.validate import harness

REPO = pathlib.Path(__file__).resolve().parents[1]
PROXY = "0xeda010c47aef0574fe98d02b0de3648f81daf149"  # P-15.01 (gate 14 E)
DAO = "0x40907540d8a6c65c637785e8f8b742ae6b0b9968"
EM = "0x467947ee34af926cf1dcac093870f613c96b1e0c"
CF, REG = "0xc9332fdcb1c491dcc683bae86fe3cb70360738bc", "0x36a04caffc681fa179558b2aaba30395cddd855f"
CTL, ORA, ORA2 = "0x" + "a" * 40, "0x" + "b" * 40, "0x" + "c" * 40


class Rpc:
    def __init__(self, **over):
        self.answers = {(CF, "admin()"): PROXY, (PROXY, "dao()"): DAO,
                        (PROXY, "emergency_dao()"): EM, (REG, "emergency_admin()"): EM,
                        (EM, "getThreshold()"): 5,
                        (EM, "getOwners()"): ["0x" + str(i) * 40 for i in range(1, 10)]}
        self.answers.update(over.get("answers", {}))

    def read(self, calls):
        out = []
        for c in calls:
            value = self.answers[(c.target.lower(), c.signature)]
            out.append(types.SimpleNamespace(one=lambda v=value: v, ok=True))
        return out


def rows(rpc=None, cfg=None):
    cfg = cfg or load(REPO / "config", "crvUSD")
    scans = dict.fromkeys(("FR-18", "FR-29", "FR-30"), "absent")
    return crvusd_admin_rows(
        rpc or Rpc(), cfg, CF, REG, 1, immutable=True,
        markets=[types.SimpleNamespace(address=CTL)],
        oracle_rows=[types.SimpleNamespace(feed_or_source=ORA, use_chainlink=False),
                     types.SimpleNamespace(feed_or_source=ORA2, use_chainlink=None)],
        scans=scans)


def test_the_emergency_daos_direct_calls_sit_beside_the_daos_route():
    got = {(r.power, r.holder_address): r for r in rows()}
    assert len({p for p, _ in got}) == 9 and len(got) == 12
    for power in ("mint", "set_ceiling", "set_oracle", "set_parameters"):
        dao = got[(power, DAO)]
        assert (dao.holder_type, dao.delay_seconds, dao.delay_bucket, dao.veto_address) == (
            "dao_governance", 604800, "1–7d", None)
    for power in ("set_ceiling", "set_oracle", "set_parameters", "pause"):
        em = got[(power, EM)]
        assert (em.holder_type, em.delay_seconds, em.delay_bucket, em.veto_address) == (
            "multisig", 0, "none", None)
        assert (em.signers.threshold, em.signers.count) == (5, 9)
        assert em.signers.identity in ("disclosed", "partial", "undisclosed")
    assert ("mint", EM) not in got
    assert got[("set_oracle", EM)].scope == [ORA]          # only the switchable oracle
    assert got[("set_parameters", EM)].scope == [CTL]
    assert got[("set_parameters", DAO)].live_model_input is True
    assert got[("set_parameters", EM)].live_model_input is False
    assert got[("pause", EM)].live_model_input is True


def test_any_other_factory_admin_or_a_split_emergency_stops_the_run():
    with pytest.raises(AssemblyStop, match="DET-68 A4"):
        rows(Rpc(answers={(CF, "admin()"): "0x" + "f" * 40}))
    with pytest.raises(AssemblyStop, match="emergency_admin"):
        rows(Rpc(answers={(REG, "emergency_admin()"): "0x" + "e" * 40}))


def test_a_multisig_without_a_signer_row_stops():
    cfg = dataclasses.replace(load(REPO / "config", "crvUSD"), admin_signers={})
    with pytest.raises(AssemblyStop, match="admin_signers"):
        rows(cfg=cfg)


def test_det68_and_the_banner():
    from factory.tree import QUALIFYING  # DET-70, archetype #1
    admin = rows()
    bundle = types.SimpleNamespace(admin_surface=admin,
                                   header=types.SimpleNamespace(token="crvUSD"))
    harness.det_68(bundle, {})
    bad = [r.model_copy(update={"signers": None}) if r.power == "pause" else r for r in admin]
    with pytest.raises(harness.Level3, match="without A3"):
        harness.det_68(types.SimpleNamespace(admin_surface=bad, header=bundle.header), {})
    from factory.tree import qualifier_of
    got, banner = qualifier_of(bundle)
    assert [q.signer_disclosure for q in got] == ["n/a", "n/a", "disclosed"]
    assert banner.endswith("set_oracle — multisig + none")
    held = [(r.power, r.holder_type, r.delay_bucket) for r in admin
            if r.power in QUALIFYING and r.holder_type != "none"]
    assert held == [("mint", "dao_governance", "1–7d"), ("set_oracle", "dao_governance", "1–7d"),
                    ("set_oracle", "multisig", "none")]


def test_a_row_without_signers_serialises_as_before():
    plain = rows()[0]
    assert plain.signers is None and "signers" not in plain.model_dump(mode="json")


def test_pools_under_the_proxy_enter_the_emergency_scope():
    """P-15.01 / M1b (gate 14 E): a PegKeeper pool and an oracle constituent pool whose
    factory names the proxy join the Emergency DAO's `set_parameters` and `set_oracle`
    scope; a pool whose factory has another admin does not."""
    cfg = load(REPO / "config", "crvUSD")
    facs = {k: r.address.lower() for k, r in cfg.roots.items() if k.startswith("pool_factory_")}
    sng, tri = facs["pool_factory_stable_ng"], facs["pool_factory_tricrypto"]
    keeper, hop, other = "0x" + "d" * 40, "0x" + "e" * 40, "0x" + "f" * 40
    answers = {(f, "admin()"): ("0x" + "9" * 40) for f in facs.values()}
    answers |= {(sng, "admin()"): PROXY, (tri, "admin()"): PROXY}

    class PoolRpc(Rpc):
        def read(self, calls):
            out = []
            for c in calls:
                key = (c.target.lower(), c.signature)
                if c.signature == "get_n_coins(address)":
                    # only stable-ng has the getter; elsewhere it reverts, as on chain
                    v = 2 if (c.target.lower(), c.args[0]) == (sng, keeper) else 0
                    ok = c.target.lower() == sng
                elif c.signature == "get_coins(address)":
                    # stable-ng answers a dynamic array: never asked once get_n_coins answered
                    assert c.target.lower() != sng
                    hit = (c.target.lower(), c.args[0]) == (tri, hop) and "3" in c.outputs[0]
                    v, ok = (["0x" + "1" * 40] * 3 if hit else ["0x" + "0" * 40] * 2), True
                else:
                    v, ok = self.answers[key], True
                out.append(types.SimpleNamespace(one=lambda v=v: v, ok=ok))
            return out

    ora = types.SimpleNamespace(feed_or_source=ORA, use_chainlink=False, update_condition=
                                types.SimpleNamespace(constituents=[{"hop": hop, "via": "pool"},
                                                                    {"hop": other, "via": "pool"}]))
    got = crvusd_admin_rows(
        PoolRpc(answers=answers), cfg, CF, REG, 1, immutable=True,
        markets=[types.SimpleNamespace(address=CTL)], oracle_rows=[ora],
        scans=dict.fromkeys(("FR-18", "FR-29", "FR-30"), "absent"), keeper_pools=(keeper, other))
    em = {r.power: r.scope for r in got if r.holder_address == EM}
    assert em["set_oracle"] == [ORA, hop]
    assert em["set_parameters"] == [CTL, keeper]
