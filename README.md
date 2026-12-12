# Postfiatd Consensus and Ledger-Close Evidence Pack

Source-referenced assessment of postfiatd consensus lifecycle
(open/establish/accepted), proposal exchange and freshness,
consensus declaration thresholds, disputed-transaction avalanche
voting, close-time voting/rounding/resolution adaptation,
validation quorum and currency, and amendment/fee voting, pinned
to postfiatd commit `0085a1ff885d6a446369cf73a4430f75af22be55`,
with a script-extracted inventory and a deterministic model of
the extracted rules.

**Measured totals.** 17 ConsensusParms constants, 4 avalanche
cutoffs, 16 enum values across 4 enums, 6 close-time resolutions,
5 ValidationParms, 26 function anchors, 18 pinned input files.
Harness: 217 deterministic cases, 0 failures, covering close
decisions, consensus declaration (Yes/No/MovedOn/Expired/stalled),
avalanche transitions, disputed-tx inclusion thresholds,
close-time votes, rounding and resolution steps, validation
quorum boundaries, validation currency, amendment majority, and
fee plurality. Every case prints a full SHA-256 over
case-id + case-name + inputs + result; all 217 digests are
distinct, asserted in the harness.

**Headline.** This fork lowers three independent thresholds to
67% (validation quorum with a 60% floor, consensus declaration,
post-fix amendment majority) where upstream XRPL uses 80%. See
`consensus-report.md`.

## Contents

- `consensus-report.md` — assessment, claims C1-C23, implemented
  vs assumed, open questions.
- `consensus-inventory.md` — generated inventory (parameters,
  cutoffs, enums, resolutions, thresholds, function anchors).
- `claim-evidence-index.md` — every claim mapped to a runnable
  check or pinned source permalink.
- `PERMALINKS.md` — pinned source permalinks and pack-file templates.
- `fresh-clone-repro.md` — clean-checkout reproduction.
- `scripts/extract_inventory.py` — inventory extractor (stdlib only).
- `scripts/consensus_harness.py` — consensus/ledger-close model + cases.
- `scripts/run_all.sh` — suite driver with digest verification and
  tamper negative tests.
- `scripts/outputs/` — unedited logs, `inventories.json`, `SHA256SUMS`.
- `.github/workflows/ci.yml` — assess + pages jobs.

## Reproduce

```sh
cd scripts
sh run_all.sh --verify-digests
```

Expected: exit 0, final line `run_all: ALL HARNESSES PASSED`.
Committed deterministic outputs are verified against `SHA256SUMS`
before any regeneration; the pinned postfiatd commit is cloned
shallow by SHA (or taken from `$POSTFIATD_SOURCE`), the inventory
is regenerated from the pinned git objects and must diff empty
against the committed file, and tampered outputs are proven to
fail verification.

## Boundary

The harness models rules extracted from the pinned source; it does
not run postfiatd and measures no live network. See
`consensus-report.md`, "Model vs measurement".
