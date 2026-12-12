#!/usr/bin/env python3
"""Extract consensus / ledger-close inventory from pinned postfiatd source.

Stdlib only. Reads the exact files listed in FILES from --source (a tree
extracted from pinned git objects by run_all.sh, or a clean checkout at
the pinned commit), parses constants/enums/anchors, asserts the values
this assessment relies on, and writes inventories.json plus
consensus-inventory.md under --out (pack root).
SPDX-License-Identifier: MIT
"""
import argparse, json, re, sys
from pathlib import Path

PIN = "0085a1ff885d6a446369cf73a4430f75af22be55"
FILES = [
    "src/xrpld/consensus/ConsensusParms.h",
    "src/xrpld/consensus/ConsensusTypes.h",
    "src/xrpld/consensus/Consensus.h",
    "src/xrpld/consensus/Consensus.cpp",
    "src/xrpld/consensus/DisputedTx.h",
    "src/xrpld/consensus/LedgerTiming.h",
    "src/xrpld/consensus/Validations.h",
    "src/xrpld/consensus/ConsensusProposal.h",
    "src/xrpld/app/consensus/RCLConsensus.h",
    "src/xrpld/app/consensus/RCLConsensus.cpp",
    "src/xrpld/app/misc/detail/ValidatorList.cpp",
    "src/xrpld/app/misc/detail/AmendmentTable.cpp",
    "src/xrpld/app/misc/FeeVoteImpl.cpp",
    "src/xrpld/app/ledger/Ledger.h",
    "src/xrpld/app/ledger/Ledger.cpp",
    "include/xrpl/protocol/SystemParameters.h",
    "src/xrpld/core/Config.h",
    "src/xrpld/core/detail/Config.cpp",
]
ANCHORS = {  # file -> [regex, label]
    "src/xrpld/consensus/Consensus.cpp": [
        (r"^shouldCloseLedger\(", "shouldCloseLedger"),
        (r"^checkConsensusReached\(", "checkConsensusReached"),
        (r"^checkConsensus\(", "checkConsensus")],
    "src/xrpld/consensus/Consensus.h": [
        (r"Consensus<Adaptor>::startRoundInternal", "startRoundInternal"),
        (r"Consensus<Adaptor>::phaseOpen", "phaseOpen"),
        (r"Consensus<Adaptor>::phaseEstablish", "phaseEstablish"),
        (r"Consensus<Adaptor>::closeLedger", "closeLedger"),
        (r"Consensus<Adaptor>::updateOurPositions", "updateOurPositions"),
        (r"Consensus<Adaptor>::haveConsensus", "haveConsensus"),
        (r"Consensus<Adaptor>::shouldPause", "shouldPause"),
        (r"^participantsNeeded\(", "participantsNeeded")],
    "src/xrpld/consensus/DisputedTx.h": [
        (r"DisputedTx<Tx_t, NodeID_t>::updateVote", "DisputedTx::updateVote"),
        (r"bool\s*\n\s*stalled\(", "DisputedTx::stalled")],
    "src/xrpld/consensus/LedgerTiming.h": [
        (r"^getNextLedgerTimeResolution\(", "getNextLedgerTimeResolution"),
        (r"^roundCloseTime\(", "roundCloseTime"),
        (r"^effCloseTime\(", "effCloseTime")],
    "src/xrpld/consensus/Validations.h": [
        (r"^isCurrent\(", "isCurrent (validation)")],
    "src/xrpld/app/misc/detail/ValidatorList.cpp": [
        (r"^ValidatorList::calculateQuorum\(", "ValidatorList::calculateQuorum")],
    "src/xrpld/app/misc/detail/AmendmentTable.cpp": [
        (r"computeThreshold\(int", "AmendmentSet::computeThreshold"),
        (r"passes\(uint256", "AmendmentSet::passes"),
        (r"^AmendmentTableImpl::doVoting\(", "AmendmentTableImpl::doVoting")],
    "src/xrpld/app/misc/FeeVoteImpl.cpp": [
        (r"^VotableValue::getVotes", "VotableValue::getVotes"),
        (r"^FeeVoteImpl::doVoting\(", "FeeVoteImpl::doVoting")],
    "src/xrpld/app/consensus/RCLConsensus.cpp": [
        (r"RCLConsensus::Adaptor::onClose", "Adaptor::onClose"),
        (r"RCLConsensus::Adaptor::onAccept", "Adaptor::onAccept")],
    "src/xrpld/consensus/ConsensusParms.h": [
        (r"^getNeededWeight\(", "getNeededWeight")],
}

def fail(msg):
    print(f"extract_inventory: FAIL: {msg}"); sys.exit(1)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    src, out = Path(a.source), Path(a.out)
    text = {}
    for f in FILES:
        p = src / f
        if not p.is_file():
            fail(f"missing pinned input {f}")
        text[f] = p.read_text()
    inv = {"pin": PIN, "files": FILES}

    # ConsensusParms constants: name = [std::chrono::unit{]N[}]
    parms = {}
    for m in re.finditer(
            r"std::(?:chrono::(\w+)|size_t) const (\w+) =\s*"
            r"(?:std::chrono::(\w+)\{)?(\d+)\}?", text[FILES[0]]):
        unit = m.group(3) or m.group(1) or "count"
        parms[m.group(2)] = {"value": int(m.group(4)), "unit": unit}
    # ledgerIDLE_INTERVAL etc. span lines with std::chrono::seconds{15}
    for m in re.finditer(r"const (\w+) =\s*\n?\s*std::chrono::(\w+)\{(\d+)\}",
                         text[FILES[0]]):
        parms[m.group(1)] = {"value": int(m.group(3)), "unit": m.group(2)}
    inv["consensus_parms"] = dict(sorted(parms.items()))
    expect = {"minCONSENSUS_PCT": 67, "avCT_CONSENSUS_PCT": 75,
              "avMIN_ROUNDS": 2, "avSTALLED_ROUNDS": 4,
              "ledgerABANDON_CONSENSUS_FACTOR": 10}
    for k, v in expect.items():
        if parms.get(k, {}).get("value") != v:
            fail(f"ConsensusParms {k}={parms.get(k)} != {v}")
    # avalanche cutoffs {state, {time, pct, next}}
    av = {}
    for m in re.finditer(r"\{(init|mid|late|stuck), \{(\d+), (\d+), (\w+)\}\}",
                         text[FILES[0]]):
        av[m.group(1)] = {"time_pct": int(m.group(2)),
                          "consensus_pct": int(m.group(3)),
                          "next": m.group(4)}
    if av != {"init": {"time_pct": 0, "consensus_pct": 50, "next": "mid"},
              "mid": {"time_pct": 50, "consensus_pct": 65, "next": "late"},
              "late": {"time_pct": 85, "consensus_pct": 70, "next": "stuck"},
              "stuck": {"time_pct": 200, "consensus_pct": 95, "next": "stuck"}}:
        fail(f"avalanche cutoffs {av}")
    inv["avalanche_cutoffs"] = av

    # Enums
    def enum_vals(file, name):
        m = re.search(r"enum class " + name + r" \{(.*?)\n\};",
                      text[file], re.S)
        if not m: fail(f"enum {name} not found")
        vals = []
        for ln in m.group(1).splitlines():
            ln = re.sub(r"//.*", "", ln).strip().rstrip(",")
            if ln and re.fullmatch(r"\w+", ln):
                vals.append(ln)
        return vals
    inv["enums"] = {
        "ConsensusPhase": enum_vals(FILES[1], "ConsensusPhase"),
        "ConsensusMode": enum_vals(FILES[1], "ConsensusMode"),
        "ConsensusState": enum_vals(FILES[1], "ConsensusState"),
        "ValStatus": enum_vals("src/xrpld/consensus/Validations.h", "ValStatus"),
    }
    if inv["enums"]["ConsensusPhase"] != ["open", "establish", "accepted"]:
        fail("ConsensusPhase values changed")

    # LedgerTiming resolutions
    m = re.search(r"ledgerPossibleTimeResolutions\[\] = \{(.*?)\};",
                  text["src/xrpld/consensus/LedgerTiming.h"], re.S)
    res = [int(x) for x in re.findall(r"seconds\{(\d+)\}", m.group(1))]
    if res != [10, 20, 30, 60, 90, 120]:
        fail(f"time resolutions {res}")
    inv["close_time"] = {
        "resolutions_s": res, "default_index": 2, "genesis_index": 0,
        "increase_every": int(re.search(
            r"increaseLedgerTimeResolutionEvery = (\d+)",
            text["src/xrpld/consensus/LedgerTiming.h"]).group(1)),
        "decrease_every": int(re.search(
            r"decreaseLedgerTimeResolutionEvery = (\d+)",
            text["src/xrpld/consensus/LedgerTiming.h"]).group(1))}

    # ValidationParms
    vp = {}
    for m in re.finditer(r"std::chrono::seconds (\w+) = std::chrono::(\w+)\{(\d+)\}",
                         text["src/xrpld/consensus/Validations.h"]):
        vp[m.group(1)] = {"value": int(m.group(3)), "unit": m.group(2)}
    inv["validation_parms"] = dict(sorted(vp.items()))
    if len(vp) != 5:
        fail(f"ValidationParms count {len(vp)}")

    # Quorum coefficients (this fork)
    vl = text["src/xrpld/app/misc/detail/ValidatorList.cpp"]
    m = re.search(r"std::ceil\(effectiveUnlSize \* ([\d.]+)f\), "
                  r"std::ceil\(unlSize \* ([\d.]+)f\)", vl)
    if not m or (m.group(1), m.group(2)) != ("0.67", "0.6"):
        fail(f"quorum coefficients {m.groups() if m else None}")
    inv["validation_quorum"] = {"effective_coeff": 0.67, "floor_coeff": 0.6,
        "publisher_unavailable_disables": "unavailable >= errorThreshold" in vl,
        "minimum_quorum_override": "minimumQuorum_ > 0" in vl}

    # Amendment thresholds + majority time + flag interval
    sp = text["include/xrpl/protocol/SystemParameters.h"]
    pre = re.search(r"ratio<(\d+), (\d+)> preFixAmendmentMajorityCalcThreshold", sp)
    post = re.search(r"ratio<(\d+), (\d+)> postFixAmendmentMajorityCalcThreshold", sp)
    if (pre.groups(), post.groups()) != (("204", "256"), ("67", "100")):
        fail(f"amendment ratios {pre.groups()} {post.groups()}")
    inv["amendment"] = {"pre_fix_ratio": [204, 256], "post_fix_ratio": [67, 100],
        "default_majority_time": "weeks{2}" if "weeks{2}" in sp else fail("majority time"),
        "config_floor_minutes_15": "AMENDMENT_MAJORITY_TIME < minutes(15)"
            in text["src/xrpld/core/detail/Config.cpp"]}
    flag = int(re.search(r"FLAG_LEDGER_INTERVAL = (\d+)",
                         text["src/xrpld/app/ledger/Ledger.h"]).group(1))
    if flag != 256: fail(f"FLAG_LEDGER_INTERVAL {flag}")
    inv["flag_ledger_interval"] = flag

    # Proposal staleness / bow-out surface
    cp = text["src/xrpld/consensus/ConsensusProposal.h"]
    inv["proposal_methods"] = sorted(set(re.findall(
        r"\b(isStale|isBowOut|changePosition|bowOut|closeTime|position|nodeID)\(",
        cp)))

    # Function anchors with pinned line numbers (local checkout, grep-verified)
    anchors = []
    for f, specs in ANCHORS.items():
        lines = text[f].splitlines()
        for pat, label in specs:
            hits = [i + 1 for i, ln in enumerate(lines)
                    if re.search(pat, ln)]
            if not hits:
                # stalled() signature spans lines; fall back to name search
                hits = [i + 1 for i, ln in enumerate(lines)
                        if label.split("::")[-1] + "(" in ln]
            if not hits:
                fail(f"anchor {label} not found in {f}")
            anchors.append({"file": f, "name": label, "line": hits[0]})
    inv["anchors"] = anchors

    (out / "scripts/outputs").mkdir(parents=True, exist_ok=True)
    (out / "scripts/outputs/inventories.json").write_text(
        json.dumps(inv, indent=2, sort_keys=True) + "\n")

    md = [f"# Consensus and Ledger-Close Inventory (generated)\n",
          f"Pinned postfiatd commit `{PIN}`. Generated by "
          "`scripts/extract_inventory.py` from pinned git objects; "
          "regeneration must diff empty (see `scripts/run_all.sh`).\n",
          "## ConsensusParms\n",
          "| Constant | Value | Unit |", "|---|---|---|"]
    for k, v in inv["consensus_parms"].items():
        md.append(f"| `{k}` | {v['value']} | {v['unit']} |")
    md += ["\n## Avalanche cutoffs\n",
           "| State | Time % of prior round | Yes % required | Next |",
           "|---|---|---|---|"]
    for s in ("init", "mid", "late", "stuck"):
        c = av[s]
        md.append(f"| {s} | {c['time_pct']} | {c['consensus_pct']} | {c['next']} |")
    md += ["\n## Enums\n"]
    for k, v in inv["enums"].items():
        md.append(f"- `{k}`: {', '.join(v)}")
    md += ["\n## Close-time resolutions\n",
           f"- Possible (seconds): {res}; default index 2 (30s), "
           "genesis index 0 (10s); bin width decreases (finer) every "
           f"{inv['close_time']['increase_every']} ledgers on agreement, "
           f"increases (coarser) every {inv['close_time']['decrease_every']} "
           "on disagreement.",
           "\n## ValidationParms\n",
           "| Constant | Value | Unit |", "|---|---|---|"]
    for k, v in inv["validation_parms"].items():
        md.append(f"| `{k}` | {v['value']} | {v['unit']} |")
    md += ["\n## Thresholds (this fork)\n",
           "- Validation quorum (binary32): `max(ceil(effectiveUNL*0.67f), "
           "ceil(UNL*0.6f))` (so ceil(100*0.6f)=61); publisher-unavailable "
           "at/above error threshold disables quorum (`SIZE_MAX`); command-line "
           "minimum quorum overrides.",
           "- Consensus declaration: `minCONSENSUS_PCT = 67` "
           "(integer percent, `agreeing*100/total >= 67`).",
           "- Close-time consensus: `avCT_CONSENSUS_PCT = 75` via "
           "`participantsNeeded`.",
           "- Amendment majority: pre-fix ratio 204/256, post-fix "
           "67/100; default majority hold 2 weeks (config floor "
           "15 minutes).",
           f"- Flag ledger interval: {flag} (fee/amendment voting "
           "pseudo-transactions on the ledger after a flag ledger, "
           "standalone/proposing mode only, only with at least quorum "
           "trusted validations).",
           "\n## Function anchors (pinned line numbers)\n",
           "| Function | File | Line |", "|---|---|---|"]
    for a_ in anchors:
        md.append(f"| `{a_['name']}` | `{a_['file']}` | {a_['line']} |")
    md.append("")
    (out / "consensus-inventory.md").write_text("\n".join(md))
    print(f"extract_inventory: pin={PIN}")
    print(f"extract_inventory: parms={len(parms)} avalanche={len(av)} "
          f"enums={sum(len(v) for v in inv['enums'].values())} "
          f"resolutions={len(res)} validation_parms={len(vp)} "
          f"anchors={len(anchors)} files={len(FILES)}")
    print("extract_inventory: ALL CHECKS PASSED")

if __name__ == "__main__":
    main()
