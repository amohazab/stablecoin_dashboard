"""
Light-sample verification — one pinned get_dy per token through your own RPC.
B-11d: the sheets and blocks are read from the newest stress-<run_block>.md filenames.

Run from the repo root (reads ETH_RPC_URL from .env or the environment):
    python tools/light_sample_check.py
    python tools/light_sample_check.py --usde 26285908     (USDe, P-10.16)
    python tools/light_sample_check.py --usdtb 26519713    (USDtb, Step 12)
    python tools/light_sample_check.py --usds 26523310     (USDS, Step 13)
    python tools/light_sample_check.py --rlusd 26685617    (RLUSD, Step 14)
    python tools/light_sample_check.py --usds-lockstake <block>   (USDS FR-U12, gate (d))

Parses the first get_dy line of §4 in each new spot-check sheet, calls get_dy(i, j, dx)
at run_block with the block pinned in the JSON-RPC body, decodes the first 32-byte word
(old-Vyper pools answer with a padded buffer), and compares to the sheet's value.
No web3 dependency; stdlib only.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request

TOKENS = ("crvUSD", "GHO", "LUSD")


def latest_sheets():
    """B-11d: each token's newest stress spot-check sheet, block read from the
    filename `stress-<run_block>.md` - no constants to edit per run."""
    sheets, blocks = {}, {}
    for token in TOKENS:
        d = os.path.join("out", "spotcheck", token)
        found = sorted((int(m.group(1)), f) for f in (os.listdir(d) if os.path.isdir(d) else [])
                       if (m := re.fullmatch(r"stress-(\d+)\.md", f)))
        if found:
            blocks[token], name = found[-1]
            sheets[token] = os.path.join(d, name)
        else:
            sheets[token] = os.path.join(d, "stress-<none>.md")
    return sheets, blocks


LINE = re.compile(
    r"`(0x[0-9a-fA-F]{40})`\s*→\s*`get_dy\(i=(-?\d+),\s*j=(-?\d+),\s*dx=(\d+)\)`\s*=\s*(\d+)"
)
SELECTOR = "5e0d443f"  # get_dy(int128,int128,uint256)


def rpc_url():
    url = os.environ.get("ETH_RPC_URL")
    if not url and os.path.exists(".env"):
        for line in open(".env", encoding="utf-8"):
            if line.startswith("ETH_RPC_URL="):
                url = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not url:
        sys.exit("ETH_RPC_URL not set (env or .env)")
    return url


def int128_word(v: int) -> str:
    return (v & ((1 << 256) - 1)).to_bytes(32, "big").hex()


def eth_call(url, to, data, block):
    body = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "eth_call",
        "params": [{"to": to, "data": data}, hex(block)],
    }).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.load(r)
    if "error" in resp:
        raise RuntimeError(resp["error"])
    return resp["result"]


# P-10.16 (Q34, ruling (a)): USDe's three pinned reads. The call (contract, function,
# argument, block) comes from the run sheet out/spotcheck/USDe/<block>.md; the value the
# run recorded comes from the committed bundle out/bundles/USDe/<block>.json (the sheet
# lists calls, not values). Selectors precomputed (stdlib only, no keccak).
USDE_READS = {"FR-U03": ("totalSupply()", "18160ddd"),
              "FR-U06": ("balanceOf(address)", "70a08231"),
              "FR-U04": ("cooldownDuration()", "35269315")}
SHEET_ROW = re.compile(r"^\| (FR-U0[346]) \| `(0x[0-9a-fA-F]{40})` \| `([^`]+)` \| ([^|]+) \| (\d+) \|",
                       re.M)


def usde_check(url: str, block: int) -> bool:
    sheet = os.path.join("out", "spotcheck", "USDe", f"{block}.md")
    bundle = os.path.join("out", "bundles", "USDe", f"{block}.json")
    for p in (sheet, bundle):
        if not os.path.exists(p):
            print(f"USDe: not found: {p}")
            return False
    reads = json.load(open(bundle, encoding="utf-8"))["synthetic"]["reads"]
    rows = {m.group(1): m.groups()[1:] for m in SHEET_ROW.finditer(
        open(sheet, encoding="utf-8").read())}
    ok_all = True
    for tag, (fn, sel) in USDE_READS.items():
        contract, sheet_fn, arg, blk = rows[tag]
        if sheet_fn != fn or int(blk) != block:
            print(f"USDe {tag}: sheet row reads {sheet_fn} @ {blk}, expected {fn} @ {block}")
            ok_all = False
            continue
        data = "0x" + sel + (arg.strip().lower()[2:].rjust(64, "0") if arg.strip() != "—" else "")
        got = int(eth_call(url, contract, data, block)[2:66], 16)
        expected = int(reads[tag]["value"])
        ok = got == expected
        ok_all &= ok
        print(f"USDe @{block} {tag} {contract} {fn}" + (f"({arg.strip()})" if arg.strip() != "—" else ""))
        print(f"   bundle   = {expected}")
        print(f"   rpc      = {got}   [{'MATCH' if ok else 'MISMATCH'}]")
    return ok_all


def usdtb_check(url: str, block: int, tok: str = "USDtb") -> bool:
    """Step 12: three pinned reads against the committed bundle and stress file - supply at
    run_block, supply at the as-of block (the second pin, A-64) and the frozen pool's
    get_dy at the exit-depth point."""
    bundle = json.load(open(os.path.join("out", "bundles", tok, f"{block}.json"),
                            encoding="utf-8"))
    stress = json.load(open(os.path.join("out", "stress", tok, f"{block}.json"),
                            encoding="utf-8"))
    token = bundle["supply"]["reads"]["total_supply"]["source_contract"]
    as_of = bundle["reserve"]["as_of"]
    truth = stress["exit_depth"]["ground_truth"][0]
    ij = stress["reserve"]["pool_indices"][truth["pool"]]
    reads = [("totalSupply() at the report's block", token, "0x18160ddd", block,
              int(bundle["supply"]["total_supply"])),
             ("totalSupply() at the as-of block", token, "0x18160ddd", int(as_of["block"]),
              int(as_of["total_supply"])),
             (f"get_dy({ij['i']},{ij['j']},{truth['dx']}) on the frozen pool", truth["pool"],
              "0x" + SELECTOR + int128_word(ij["i"]) + int128_word(ij["j"])
              + int128_word(int(truth["dx"])), block, int(truth["onchain_dy_at_dx"]))]
    ok_all = True
    for name, to, data, blk, expected in reads:
        got = int(eth_call(url, to, data, blk)[2:66], 16)
        ok = got == expected
        ok_all &= ok
        print(f"{tok} @{blk} {to} {name}")
        print(f"   artifact = {expected}")
        print(f"   rpc      = {got}   [{'MATCH' if ok else 'MISMATCH'}]")
    return ok_all


def usds_check(url: str, block: int) -> bool:
    """Step 13: three pinned reads against the committed bundle - the ledger's total debt
    (FR-U04), DAI's totalSupply (FR-U06) and the swap module pocket's USDC balance (FR-U07),
    all at run_block."""
    bundle = json.load(open(os.path.join("out", "bundles", "USDS", f"{block}.json"),
                            encoding="utf-8"))
    r = bundle["balance_sheet"]["reads"]

    def prov(fr, fn):
        return next(p for p in r[fr]["provenance"] if p.get("function") == fn)

    debt = prov("FR-U04", "debt()")
    dai = bundle["supply"]["reads"]["dai_total_supply"]
    gem = r["FR-U07"]["value"]["gem"].lower()
    pocket = next(p for p in r["FR-U07"]["provenance"]
                  if p.get("function") == "balanceOf(address)" and p["source_contract"] == gem)
    who = pocket["args"][0].lower().removeprefix("0x").rjust(64, "0")
    reads = [("vat.debt()", debt["source_contract"], "0x0dca59c1",
              int(r["FR-U04"]["value"]["vat_debt"])),
             ("DAI.totalSupply()", dai["source_contract"], "0x18160ddd",
              int(r["FR-U06"]["value"]["dai"])),
             ("USDC.balanceOf(pocket)", pocket["source_contract"], "0x70a08231" + who,
              int(r["FR-U07"]["value"]["pocket_gem"]))]
    ok_all = True
    for name, to, data, expected in reads:
        got = int(eth_call(url, to, data, block)[2:66], 16)
        ok = got == expected
        ok_all &= ok
        print(f"USDS @{block} {to} {name}")
        print(f"   artifact = {expected}")
        print(f"   rpc      = {got}   [{'MATCH' if ok else 'MISMATCH'}]")
    return ok_all


def rpc_post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:      # a provider's range cap answers 400
        return {"error": f"HTTP {exc.code}"}


def usds_lockstake_check(url: str, block: int) -> bool:
    """Gate (d) B item 10 (R17 hand check of FR-U12): the lockstake engine's urns from its
    `Open` logs through your RPC (the address, topic and first block from the bundle's
    pointer), each urn's `vat.urns(ilk, urn).ink` at run_block, summed, against the
    bundle's ink and urn count; and lsSKY totalSupply against the same figure."""
    bundle = json.load(open(os.path.join("out", "bundles", "USDS", f"{block}.json"),
                            encoding="utf-8"))
    r = bundle["balance_sheet"]["reads"]
    v = r["FR-U12"]["value"]
    ptr = v["pointer"]
    vat = r["FR-U12"]["provenance"][0]["source_contract"]
    entries = r["FR-U01"]["value"]["entries"]
    # POINTER: the engine's Open logs through Etherscan (your RPC's free tier caps
    # eth_getLogs at 10 blocks), the adapter's own walk; VERDICT: every ink through your RPC
    import pathlib as _pl
    sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[1] / "src"))
    from factory.logs_pointer import default_transport, env, get_logs
    repo = _pl.Path(__file__).resolve().parents[1]
    op = get_logs(ptr["address"], [ptr["topics"][0]], int(ptr["from_block"]), block,
                  default_transport(repo), env(repo, "ETHERSCAN_API_KEY"))
    urns = {"0x" + row.data[-40:].lower() for row in op.rows}
    ilk = v["ilk"].encode().ljust(32, b"\0").hex()
    urns = sorted(urns)
    ink = 0
    import time as _t
    for k in range(0, len(urns), 25):
        batch = [{"jsonrpc": "2.0", "id": j, "method": "eth_call",
                  "params": [{"to": vat, "data": "0x2424be5c" + ilk + u[2:].rjust(64, "0")},
                             hex(block)]} for j, u in enumerate(urns[k:k + 25])]
        for attempt in range(10):                # the free tier rate-limits batches
            out = rpc_post(url, batch)
            bad = [x for x in out if "error" in x] if isinstance(out, list) else [out]
            if not bad:
                break
            _t.sleep(min(30, 2 ** attempt))
        else:
            raise RuntimeError(f"batch {k}: {bad[0]}")
        ink += sum(int(x["result"][2:66], 16) for x in out)
        _t.sleep(0.2)
    for attempt in range(10):
        one = rpc_post(url, {"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                             "params": [{"to": entries["LOCKSTAKE_SKY"], "data": "0x18160ddd"},
                                        hex(block)]})
        if "error" not in one:
            break
        _t.sleep(min(30, 2 ** attempt))
    lssky = int(one["result"][2:66], 16)
    checks = [("urns from the engine's Open logs (Etherscan pointer)", int(v["urns"]), len(urns)),
              ("sum of vat.urns(LSEV2-SKY-A, urn).ink", int(v["ink"]), ink),
              ("lsSKY totalSupply()", int(v["lssky_total_supply"]), lssky)]
    ok_all = True
    for name, expected, got in checks:
        ok = expected == got
        ok_all &= ok
        print(f"USDS @{block} {name}")
        print(f"   bundle   = {expected}")
        print(f"   rpc      = {got}   [{'MATCH' if ok else 'MISMATCH'}]")
    return ok_all


def main():
    url = rpc_url()
    if len(sys.argv) == 3 and sys.argv[1] == "--usds-lockstake":
        ok = usds_lockstake_check(url, int(sys.argv[2]))
        print("\nALL MATCHED to the unit" if ok else
              "\nAt least one mismatch - do not confirm; paste this output to the design chat")
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--usds":
        ok = usds_check(url, int(sys.argv[2]))
        print("\nALL MATCHED to the unit" if ok else
              "\nAt least one mismatch - do not confirm; paste this output to the design chat")
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--rlusd":          # P-14.06: USDtb's three reads
        ok = usdtb_check(url, int(sys.argv[2]), "RLUSD")
        print("\nALL MATCHED to the unit" if ok else
              "\nAt least one mismatch - do not confirm; paste this output to the design chat")
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--usdtb":
        ok = usdtb_check(url, int(sys.argv[2]))
        print("\nALL MATCHED to the unit" if ok else
              "\nAt least one mismatch - do not confirm; paste this output to the design chat")
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--usde":
        ok = usde_check(url, int(sys.argv[2]))
        print("\nALL MATCHED to the unit" if ok else
              "\nAt least one mismatch — do not confirm; paste this output to the design chat")
        return
    ok_all = True
    SHEETS, BLOCKS = latest_sheets()
    for token, path in SHEETS.items():
        if not os.path.exists(path):
            print(f"{token}: sheet not found at {path}")
            ok_all = False
            continue
        text = open(path, encoding="utf-8", errors="replace").read()
        m = LINE.search(text)
        if not m:
            print(f"{token}: no get_dy line found in {path}")
            ok_all = False
            continue
        pool, i, j, dx, expected = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
        data = "0x" + SELECTOR + int128_word(i) + int128_word(j) + int128_word(dx)
        raw = eth_call(url, pool, data, BLOCKS[token])
        word = raw[2:66]  # first 32-byte word; the rest is padding on old Vyper
        got = int(word, 16)
        status = "MATCH" if got == expected else "MISMATCH"
        ok_all &= got == expected
        print(f"{token} @{BLOCKS[token]} {pool} get_dy({i},{j},{dx})")
        print(f"   sheet    = {expected}")
        print(f"   rpc      = {got}   [{status}]   (returned {len(raw)//2 - 1} bytes)")
    print("\nALL MATCHED to the wei" if ok_all else "\nAt least one mismatch — do not confirm; paste this output to the design chat")


if __name__ == "__main__":
    main()