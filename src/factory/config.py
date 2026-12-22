"""Config loading: discovery roots, label config, sheet mirror.

Config is read-only. Nothing in the pipeline writes it back; corrections are
logged analyst events (P-3.15).
"""

from __future__ import annotations

import datetime as _dt
import tomllib
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


@dataclass(frozen=True)
class Root:
    """A discovery root — analyst-supplied, staleness-tracked (DET-04, R-1)."""

    id: str
    address: str
    role: str
    source: str
    date: _dt.date

    def stale_days(self, today: _dt.date) -> int:
        return (today - self.date).days


@dataclass(frozen=True)
class LabelRow:
    """A §4 label config row (DET-02). `label` is None where the label is only
    knowable at run time — tBTC, resolved by FR-36's WalletRegistry read (A5)."""

    address: str
    symbol: str
    node_class: str
    lst_discount_applies: bool
    label_source: str
    date: _dt.date
    label: str | None = None
    # P-4.08: an `unlabeled` row is a config state, not a tree state - it says
    # a ruling is OWED. `reason` and `share` travel with it into the node's
    # flags so the disclosure names which wedge of the tree is unruled.
    reason: str | None = None
    share: str | None = None


@dataclass(frozen=True)
class CategoryNode:
    """An archetype-#2 node (E6, P-10.05): a disclosure category keyed by `category` +
    `attestation_ref` in place of an address (memo #2 §2 Q2's one exception; DET-02
    per A-44). Tree weight comes from these alone (D1)."""

    category: str
    attestation_ref: str
    label: str
    node_class: str
    lst_discount_applies: bool
    label_source: str
    date: _dt.date
    reason: str | None = None
    line: str | None = None          # archetype #3: the sheet's `line_*` examination key


@dataclass(frozen=True)
class SymbolLabelRow:
    """An archetype-#2 label row (E6, D18): keyed by symbol, zero tree weight; an
    asset the backing-assets route lists. `address = "none"` with `chain = "other"`
    for an asset with no Ethereum address (USDT0, sGHO); `as_` names the row whose
    label and disclosure it carries."""

    symbol: str
    address: str
    chain: str
    label: str
    recurses_into: str
    roles: tuple[str, ...]
    label_source: str
    date: _dt.date
    as_: str | None = None


class LendState(Enum):
    """Three states, never two (P-3.17).

    An absent or empty lend list must never render as "no lend markets exist";
    that would silently assert the Morpho double-count is impossible.
    """

    NOT_CONFIGURED = "not_configured"
    EXPLICIT_EMPTY = "explicit_empty"
    POPULATED = "populated"


@dataclass(frozen=True)
class LendFactories:
    state: LendState
    addresses: tuple[str, ...] = ()
    # Full signed rows, in file order. `rows` carries the per-factory
    # enumeration surface (3.1b): the two factories differ - OneWayLending
    # exposes `vaults(i)`, the V2 factory exposes `markets(i)` - so the getter
    # signature is config data, established by probe, never a constant in code.
    rows: tuple[dict, ...] = ()

    @property
    def market_count_field(self) -> str | int:
        """What `counts.lend_market_count` renders as, per state."""
        if self.state is LendState.NOT_CONFIGURED:
            return "unknown - no lend exclusion data configured"
        if self.state is LendState.EXPLICIT_EMPTY:
            return "n/a - no lend factories exist"
        return len(self.addresses)

    @property
    def det07_exercisable(self) -> bool:
        """DET-07's mint/lend exclusion can only be exercised with real data."""
        return self.state is LendState.POPULATED


@dataclass(frozen=True)
class PairedAsset:
    """A DET-11 paired-asset label row. Deliberately NOT a LabelRow: paired
    stables are not crvUSD tree nodes and owe no sell-side parameter (DET-52)
    or disclosure cadence (DET-76(e)). Keeping the classes distinct is what
    stops the tree-node checks sweeping them in (P-3.24 binding)."""

    address: str
    symbol: str
    label: str
    label_source: str
    date: _dt.date
    note: str | None = None


# P-4.06: one file set per token, separate files rather than one keyed file.
# crvUSD's names are untouched, so its four hashes do not move on this change.
# The GHO frozen set is ABSENT until its freeze; absence is the first-run state,
# not an error, so the loader never reads it — `frozen_set_path` is resolved and
# the caller checks existence.
TOKEN_FILES: dict[str, dict[str, str]] = {
    "crvUSD": {"roots": "discovery_roots.toml", "labels": "labels.toml",
               "sheet": "crvusd_sheet.toml", "frozen_set": "frozen_set_crvusd.json"},
    "GHO": {"roots": "gho_roots.toml", "labels": "gho_labels.toml",
            "sheet": "gho_sheet.toml", "frozen_set": "frozen_set_gho.json"},
    # P-4.15: declared with the sheet edit so `lusd_sheet.toml` is loadable and
    # the mirror's reproduce test can cover three tokens. `lusd_roots.toml` and
    # `lusd_labels.toml` are the BUILD session's and do not exist yet, so
    # `load(config_dir, "LUSD")` raises FileNotFoundError today. That is the
    # honest state: the declaration says which files LUSD will read, not that
    # they are there.
    "LUSD": {"roots": "lusd_roots.toml", "labels": "lusd_labels.toml",
             "sheet": "lusd_sheet.toml", "frozen_set": "frozen_set_lusd.json"},
    # P-11.10: BOLD, declared with its roots and labels; the frozen set lands at its freeze.
    "BOLD": {"roots": "bold_roots.toml", "labels": "bold_labels.toml",
             "sheet": "bold_sheet.toml", "frozen_set": "frozen_set_bold.json"},
    # P-10.05 (ruling 1(a) of P-10.02): declared together with its roots and labels,
    # because `tree.analyzed_set` loads every declared token's config. The frozen
    # set stays absent until the first freeze; the loader never reads it.
    "USDe": {"roots": "usde_roots.toml", "labels": "usde_labels.toml",
             "sheet": "usde_sheet.toml", "frozen_set": "frozen_set_usde.json"},
    # P-12.04: USDtb (archetype #3), declared with its roots and labels; the frozen set
    # lands at its first freeze.
    "USDtb": {"roots": "usdtb_roots.toml", "labels": "usdtb_labels.toml",
              "sheet": "usdtb_sheet.toml", "frozen_set": "frozen_set_usdtb.json"},
    # P-13.04: USDS / DAI (archetype #4); the frozen set lands at its first freeze.
    "USDS": {"roots": "usds_roots.toml", "labels": "usds_labels.toml",
             "sheet": "usds_sheet.toml", "frozen_set": "frozen_set_usds.json"},
    # P-14.04: RLUSD (archetype #3, A-80); the frozen set lands at its first freeze.
    "RLUSD": {"roots": "rlusd_roots.toml", "labels": "rlusd_labels.toml",
              "sheet": "rlusd_sheet.toml", "frozen_set": "frozen_set_rlusd.json"},
}


@dataclass(frozen=True)
class Config:
    token: str
    frozen_set_path: Path
    roots: dict[str, Root]
    labels: dict[str, LabelRow]
    paired: dict[str, PairedAsset]
    lend: LendFactories
    sheet: dict
    bridges: list[dict] = field(default_factory=list)
    reference_feeds: list[dict] = field(default_factory=list)
    por_feeds: list[dict] = field(default_factory=list)
    oracle_constituents: dict[str, list[str]] = field(default_factory=dict)
    wallet_registries: list[dict] = field(default_factory=list)
    # DET-10(d)-ii's factory-side pin, signed 2026-09-07: one row per
    # frozen pool, `{pool, factory_root, index, found_at_block, date}`.
    frozen_pool_index: list[dict] = field(default_factory=list)
    # DET-28's dated fallback (P-4.08 ruling 1). Consulted ONLY for a
    # facilitator the selector probe returns `unresolved`; absence keeps it.
    facilitator_classes: dict[str, dict] = field(default_factory=dict)
    unlabeled_by_threshold: dict | None = None
    # DET-68 A4 for off-chain-governed holders (P-5.01 R13): dated analyst rows
    # keyed by lower-cased HOLDER ADDRESS, never by holder type - two crvUSD
    # holders share `dao_governance` with different delays. Absent is not an
    # error here; the adapter stops on a holder that needs a row and has none.
    admin_delays: dict[str, dict] = field(default_factory=dict)
    # crvUSD (2026-11-28): the owner proxy the sheet names as the factory admin, and the
    # member identity of each multisig holder, both dated sheet rows
    admin_proxy: dict | None = None
    admin_signers: dict[str, dict] = field(default_factory=dict)
    # DET-52 (B-3a): `{address: {value, source, date}}` from the mirror's
    # `[[sell_side_capacity]]` rows, which the generator emits only for a sheet
    # row carrying all three cells. EMPTY until B-3b's signed edit lands Amin's
    # 19 values, which is what keeps the check inert rather than half-armed.
    sell_side: dict[str, dict] = field(default_factory=dict)
    # C5 (P-7.01 R8): DET-38's `m4_fields[]` and DET-53's `bias_table[]`, read
    # from the mirror, which the generator derives from the stamped sheet. EMPTY
    # when a mirror predates C5; `_m4_keys` fails closed on an empty tuple.
    m4_fields: tuple[str, ...] = ()
    bias_table: list[dict] = field(default_factory=list)
    # B-9: DET-76(e)'s disclosure rows keyed by NODE ADDRESS (joined here from
    # the mirror's sheet rows), DET-54/55's signed feed rows keyed by node
    # address, and DET-73's structured audit block.
    disclosures: dict[str, dict] = field(default_factory=dict)
    oracle_feeds: dict[str, dict] = field(default_factory=dict)
    audit_status: dict = field(default_factory=dict)
    # Archetype #2 (P-10.05; E6, Q4, Q6, Q10, Q21, Q18). Empty on archetype-#1 tokens.
    category_nodes: dict[str, CategoryNode] = field(default_factory=dict)
    label_rows: dict[str, SymbolLabelRow] = field(default_factory=dict)
    attested_rows: dict[str, dict] = field(default_factory=dict)       # DET-55, A-35
    reserve_fund: dict = field(default_factory=dict)
    # archetype #3: the reference market feed (memo #3 §4), never backing
    market_feed: dict = field(default_factory=dict)
    supply_classes: tuple[dict, ...] = ()
    pool_set: dict = field(default_factory=dict)
    attestation_wallets: dict = field(default_factory=dict)
    # archetype #4 (P-13.04): sleeves labelled by registry class, and the two feed lists
    class_nodes: dict[int, dict] = field(default_factory=dict)
    usds_reference_feeds: tuple[dict, ...] = ()
    usds_por_feeds: tuple[dict, ...] = ()
    lookthrough: tuple[dict, ...] = ()                       # FR-U24 (P-13.06)
    # P-15.03 (A-82): dated per-ilk ceilings for a prior bundle that predates `ceilings`
    ledger_baseline: tuple[dict, ...] = ()

    def root(self, root_id: str) -> Root:
        if root_id not in self.roots:
            raise KeyError(f"discovery root '{root_id}' absent from config")
        return self.roots[root_id]


def sell_side_for(cfg, address: str, node_class: str) -> dict | None:
    """DET-52's parameter for one node, from the mirror, or None.

    Only volatile nodes carry one, and only once the sheet does: `cfg.sell_side`
    is empty until B-3b's signed edit, so this returns None everywhere today and
    the bundles stay shape-compatible. Shared by both adapters that have
    volatile nodes; LUSD's single node routes through the same path.
    """
    if node_class != "volatile":
        return None
    row = cfg.sell_side.get(address)
    if row is None:
        return None
    return {"value": row["value"], "source": row["source"],
            "date": str(row["date"])}


def _row_symbols(row: dict) -> set[str]:
    """The symbols a sheet node-table row names: its first cell after any `→`
    with a parenthetical stripped, and its memo-row cell."""
    key = row["row_key"].split("→")[-1].split(" (")[0].strip()
    return {key, row["memo_row"].strip()}


def join_disclosures(labels: dict, sheet_raw: dict) -> dict[str, dict]:
    """DET-76(e) (B-9): each `recurses` `[[node]]` row gets exactly one sheet
    disclosure row, matched by symbol text and KEYED BY ADDRESS - the symbol only
    locates sheet prose, never filters collateral (named default, P-7.05). A
    pass-through wrapper inherits its underlying's row by the sheet's own
    sentence. No row, or two, raises: an unmatched node is a loader error, not a
    quiet null that DET-76(e) would later have to catch."""
    rows = sheet_raw.get("disclosure", [])
    inherit = {d["symbol"]: d["from"] for d in sheet_raw.get("disclosure_inherit", [])}
    if not rows:
        return {}
    by_symbol = {}
    for r in labels.values():
        if r.label != "recurses":
            continue
        src_symbol = inherit.get(r.symbol, r.symbol)
        hits = [d for d in rows if src_symbol in _row_symbols(d)]
        if len(hits) != 1:
            raise ValueError(f"DET-76(e): {r.symbol} ({r.address}) matches {len(hits)} "
                             "disclosure rows; exactly one required")
        by_symbol[r.address] = dict(hits[0], inherited_from=(src_symbol
                                                              if src_symbol != r.symbol
                                                              else None))
    return by_symbol


def _label_rows(labels_raw: dict) -> dict[str, SymbolLabelRow]:
    """E6: `[[label_row]]` keyed by symbol; an address is unique unless it is "none"."""
    out: dict[str, SymbolLabelRow] = {}
    seen: set[str] = set()
    for r in labels_raw.get("label_row", []):
        row = SymbolLabelRow(symbol=r["symbol"], address=r["address"].lower(),
                             chain=r["chain"], label=r["label"],
                             recurses_into=r["recurses_into"], roles=tuple(r["roles"]),
                             label_source=r["label_source"], date=_date(r["date"]),
                             as_=r.get("as"))
        if row.symbol in out:
            raise ValueError(f"duplicate label_row symbol: {row.symbol}")
        if (row.address == "none") != (row.chain == "other"):
            raise ValueError(f"{row.symbol}: address 'none' iff chain 'other' (E6)")
        if row.address != "none":
            if row.address in seen:
                raise ValueError(f"duplicate label_row address: {row.address}")
            seen.add(row.address)
        out[row.symbol] = row
    return out


# DET-55 / A-35 (Q10): every category node's oracle row is fixed by the ruling, not
# signed per node, so config.load builds it here; the mirror carries no such table.
ATTESTED_ROW = {"literal": "no on-chain price source; attested value",
                "update_condition_type": "attested",
                "staleness_check": "not_applicable_attested",
                "assumption_applied": "attested_value", "counterfactual_ref": None}


def attested_rows(categories: dict) -> dict[str, dict]:
    return {c: dict(ATTESTED_ROW, key=(c, "—")) for c in categories}


def join_category_disclosures(categories: dict, label_rows: dict, sheet_raw: dict) -> dict:
    """DET-76(e) for archetype #2 (P-10.05): each disclosure-carrying category node and
    label row gets exactly one mirror row, matched by the row's leading name and KEYED
    BY CATEGORY / SYMBOL. Liquid Stables carries no sheet cadence (round-4a flag 8): its
    row carries its buffer label rows as `issuers`, and the tree takes the worst of them at
    the run's date (`synthetic_tree.worst_issuer`) - the sheet states the rule ("the worst
    issuer cadence"), never a value to mirror."""
    rows = sheet_raw.get("disclosure", [])

    def hit(name: str) -> dict:
        got = [d for d in rows if d["row_key"] == name or d["row_key"].startswith(name + " ")]
        if len(got) != 1:
            raise ValueError(f"DET-76(e): {name} matches {len(got)} disclosure rows; "
                             "exactly one required")
        return got[0]

    out: dict[str, dict] = {}
    buffer = []
    for s, r in label_rows.items():
        if r.label == "recurses" and r.as_ is None and "buffer" in r.roles:
            out[s] = dict(hit(s), inherited_from=None)
            buffer.append(s)
    for s, r in label_rows.items():
        if r.as_ in out:
            out[s] = dict(out[r.as_], inherited_from=r.as_)
    for c in categories:
        if c == "Liquid Stables":
            out[c] = {"row_key": c, "memo_row": "Liquid Stables",
                      "derived": "worst issuer cadence among its label rows",
                      "issuers": {s: out[s] for s in buffer}}
        else:
            out[c] = dict(hit(c), inherited_from=None)
    return out


def _date(v) -> _dt.date:
    return v if isinstance(v, _dt.date) else _dt.date.fromisoformat(str(v))


def load(config_dir: Path, token: str) -> Config:
    if token not in TOKEN_FILES:
        raise KeyError(f"no config file set declared for token '{token}'")
    files = TOKEN_FILES[token]
    roots_raw = tomllib.loads((config_dir / files["roots"]).read_text(encoding="utf-8"))
    labels_raw = tomllib.loads((config_dir / files["labels"]).read_text(encoding="utf-8"))
    sheet_raw = tomllib.loads((config_dir / files["sheet"]).read_text(encoding="utf-8"))

    roots: dict[str, Root] = {}
    for r in roots_raw.get("root", []):
        root = Root(r["id"], r["address"].lower(), r["role"], r["source"], _date(r["date"]))
        if root.id in roots:
            raise ValueError(f"duplicate discovery root id: {root.id}")
        roots[root.id] = root

    labels: dict[str, LabelRow] = {}
    categories: dict[str, CategoryNode] = {}
    for n in labels_raw.get("node", []):
        if ("category" in n) == ("address" in n):                     # DET-02 / A-44
            raise ValueError(f"[[node]] needs exactly one of `address` / `category`: {n}")
        if "category" in n:
            cn = CategoryNode(category=n["category"], attestation_ref=n["attestation_ref"],
                              label=n["label"], node_class=n["node_class"],
                              lst_discount_applies=bool(n["lst_discount_applies"]),
                              label_source=n["label_source"], date=_date(n["date"]),
                              reason=n.get("reason"), line=n.get("line"))
            if cn.category in categories:
                raise ValueError(f"duplicate category node: {cn.category}")
            if cn.lst_discount_applies and cn.node_class != "volatile":
                raise ValueError(f"{cn.category}: lst_discount_applies requires volatile")
            categories[cn.category] = cn
            continue
        row = LabelRow(
            address=n["address"].lower(),
            symbol=n["symbol"],
            node_class=n["node_class"],
            lst_discount_applies=bool(n["lst_discount_applies"]),
            label_source=n["label_source"],
            date=_date(n["date"]),
            label=n.get("label"),
            reason=n.get("reason"),
            share=n.get("share"),
        )
        if row.address in labels:  # DET-02: unique address per row
            raise ValueError(f"duplicate label config address: {row.address}")
        if row.lst_discount_applies and row.node_class != "volatile":
            # DET-02 clause (i)
            raise ValueError(f"{row.symbol}: lst_discount_applies requires node_class=volatile")
        labels[row.address] = row

    if "lend_factory" not in roots_raw:
        lend = LendFactories(LendState.NOT_CONFIGURED)
    else:
        rows = tuple(roots_raw["lend_factory"])
        addrs = tuple(f["address"].lower() for f in rows)
        lend = LendFactories(
            LendState.EXPLICIT_EMPTY if not addrs else LendState.POPULATED, addrs,
            rows
        )

    paired: dict[str, PairedAsset] = {}
    for a in labels_raw.get("paired_asset", []):
        row = PairedAsset(
            address=a["address"].lower(), symbol=a["symbol"], label=a["label"],
            label_source=a["label_source"], date=_date(a["date"]), note=a.get("note"),
        )
        if row.address in paired:
            raise ValueError(f"duplicate paired-asset address: {row.address}")
        if row.address in labels:
            raise ValueError(f"{row.symbol}: address is both a node and a paired asset")
        paired[row.address] = row

    # P-4.07: a `[[bridge]]` row is read from EITHER file. crvUSD's three sit
    # in `discovery_roots.toml` where P-3.35 signed them and do not move; GHO's
    # CCIP row sits in `gho_labels.toml`. One reader, two homes, no duplication.
    bridges = [{"address": b["address"].lower(), "bridge_type": b["bridge_type"],
                "source": b["source"], "date": _date(b["date"])}
               for b in list(roots_raw.get("bridge", [])) + list(labels_raw.get("bridge", []))]
    refs = [{"node_address": r["node_address"].lower(), "kind": r["kind"],
             "feed_address": r.get("feed_address"), "source": r["source"],
             # P-11.10: the signed description() text BOLD's adapter checks on chain
             "description": r.get("description"),
             "date": _date(r["date"])} for r in labels_raw.get("reference_feed", [])]
    pors = [{"node_address": r["node_address"].lower(),
             "feed_address": r["feed_address"].lower(), "source": r["source"],
             "description": r["description"], "heartbeat": int(r["heartbeat"]),
             "date": _date(r["date"])} for r in labels_raw.get("por_feed", [])]

    ocs = {r["oracle_address"].lower(): [p.lower() for p in r["pools"]]
           for r in labels_raw.get("oracle_constituents", [])}
    wrs = [{"node_address": r["node_address"].lower(),
            "bridge_address": r["bridge_address"].lower(),
            "registry_address": r["registry_address"].lower(),
            "locator_read": r["locator_read"], "source": r["source"],
            "date": _date(r["date"])}
           for r in labels_raw.get("wallet_registry", [])]

    frozen_pool_index = list(roots_raw.get("frozen_pool_index", []))
    fac_cls = {}
    for f in labels_raw.get("facilitator_class", []):
        a = f["address"].lower()
        if a in fac_cls:
            raise ValueError(f"duplicate facilitator_class address: {a}")
        fac_cls[a] = {"facilitator_class": f["facilitator_class"],
                      "classified_on": _date(f["classified_on"]), "source": f["source"]}
    admin_delays = {}
    for d in list(roots_raw.get("admin_delay", [])) + list(labels_raw.get("admin_delay", [])):
        a = d["holder_address"].lower()
        if a in admin_delays:
            raise ValueError(f"duplicate admin_delay holder_address: {a}")
        admin_delays[a] = {"holder_name": d["holder_name"],
                           "delay_seconds": int(d["delay_seconds"]),
                           "delay_bucket": d["delay_bucket"],
                           "source": d["source"], "date": _date(d["date"])}
    proxies = list(roots_raw.get("admin_proxy", []))
    if len(proxies) > 1:
        raise ValueError("more than one admin_proxy row")
    admin_proxy = ({"address": proxies[0]["address"].lower(), "source": proxies[0]["source"],
                    "date": _date(proxies[0]["date"])} if proxies else None)
    admin_signers = {}
    for r in roots_raw.get("admin_signers", []):
        a = r["holder_address"].lower()
        if a in admin_signers:
            raise ValueError(f"duplicate admin_signers holder_address: {a}")
        admin_signers[a] = {"identity": r["identity"], "source": r["source"],
                            "date": _date(r["date"])}
    sell_side = {}
    for r in sheet_raw.get("sell_side_capacity", []):
        a = r["address"].lower()
        if a in sell_side:
            raise ValueError(f"duplicate sell_side_capacity address: {a}")
        sell_side[a] = {"value": r["value"], "source": r["source"],
                        "date": _date(r["date"])}
    feeds = {}
    for r in sheet_raw.get("oracle_feed", []):
        a = r["node_address"].lower()
        if a in feeds:
            raise ValueError(f"duplicate oracle_feed node_address: {a}")
        feeds[a] = dict(r)
    label_rows = _label_rows(labels_raw)
    # P-10.09: an archetype-#2 label row with the `pool_pair` role is a DET-11 paired
    # asset of a modeled pool (FRAX, USDT) - the par-eligibility the freeze and the
    # per-run pool pass read through `cfg.paired`.
    for row in label_rows.values():
        if "pool_pair" in row.roles and row.address != "none":
            if row.address in paired:
                raise ValueError(f"duplicate paired-asset address: {row.address}")
            paired[row.address] = PairedAsset(address=row.address, symbol=row.symbol,
                                              label=row.label, label_source=row.label_source,
                                              date=row.date)
    # P-13.04 (P-10.09's form on an archetype-#4 `[[node]]`): a node row marked
    # `pool_pair` is also a modeled pool's paired leg, par-eligible by that row (P-3.27)
    for n in labels_raw.get("node", []):
        if n.get("pool_pair") and "address" in n:
            a = n["address"].lower()
            if a in paired:
                raise ValueError(f"duplicate paired-asset address: {a}")
            paired[a] = PairedAsset(address=a, symbol=n["symbol"], label=n["label"],
                                    label_source=n["label_source"], date=_date(n["date"]))
    disclosures = join_disclosures(labels, sheet_raw)
    if categories:
        disclosures.update(join_category_disclosures(categories, label_rows, sheet_raw))
    return Config(token=token, frozen_set_path=config_dir / files["frozen_set"],
                  category_nodes=categories, label_rows=label_rows,
                  attested_rows=attested_rows(categories),
                  reserve_fund=dict(roots_raw.get("reserve_fund", {})),
                  market_feed=dict(roots_raw.get("market_feed", {})),
                  supply_classes=tuple(roots_raw.get("supply_class", [])),
                  pool_set=dict(roots_raw.get("pool_set", {})),
                  attestation_wallets=dict(roots_raw.get("attestation_wallets", {})),
                  class_nodes={int(c["registry_class"]): dict(c)
                               for c in labels_raw.get("class_node", [])},
                  usds_reference_feeds=tuple(roots_raw.get("usds_reference_feed", [])),
                  usds_por_feeds=tuple(roots_raw.get("usds_por_feed", [])),
                  ledger_baseline=tuple(dict(r, date=_date(r["date"]))
                                        for r in roots_raw.get("ledger_baseline", [])),
                  lookthrough=tuple(dict(r, address=r["address"].lower())
                                    for r in labels_raw.get("lookthrough", [])),
                  sell_side=sell_side,
                  disclosures=disclosures,
                  oracle_feeds=feeds, audit_status=dict(sheet_raw.get("audit_status", {})),
                  m4_fields=tuple(sheet_raw.get("m4_fields", ())),
                  bias_table=[dict(r, date=_date(sheet_raw["bias_table_date"]))
                              for r in sheet_raw.get("bias_table", [])],
                  facilitator_classes=fac_cls, admin_delays=admin_delays,
                  admin_proxy=admin_proxy, admin_signers=admin_signers,
                  unlabeled_by_threshold=labels_raw.get("unlabeled_by_threshold"),
                  roots=roots, labels=labels, paired=paired, lend=lend, sheet=sheet_raw,
                  bridges=bridges, reference_feeds=refs, por_feeds=pors,
                  oracle_constituents=ocs, wallet_registries=wrs,
                  frozen_pool_index=frozen_pool_index)
