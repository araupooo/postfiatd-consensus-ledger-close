# Postfiatd Consensus and Ledger-Close Assessment

Pinned source: postfiatd commit
`0085a1ff885d6a446369cf73a4430f75af22be55`. All line numbers are
from a local checkout of that commit, verified with `grep -n`.
Permalinks: `PERMALINKS.md`. Generated inventory:
`consensus-inventory.md`. Runnable model:
`scripts/consensus_harness.py` (217 deterministic cases, 0 failures,
217/217 distinct full SHA-256 case digests, asserted in the harness).

**Model vs measurement.** The harness is a deterministic Python
transcription of the extracted rules with identical integer
arithmetic and strict/non-strict comparisons. It does not run
postfiatd, does not join a network, and measures nothing live.
Every number below is either (a) a constant read from the pinned
source, or (b) an output of that model on stated inputs. No live
ledger timing, proposer count, or validation latency is claimed.

## Headline finding: three separate 67% thresholds in this fork

Upstream XRPL uses 80% for validation quorum, consensus declaration,
and (post-fix) amendment majority. This fork lowers all three to
67%, in three independent places that must not be conflated:

| Threshold | This fork | Where |
|---|---|---|
| Validation quorum | `max(ceil(effectiveUNL*0.67), ceil(UNL*0.6))` | `ValidatorList::calculateQuorum`, `src/xrpld/app/misc/detail/ValidatorList.cpp:1845` |
| Consensus declaration | `minCONSENSUS_PCT = 67` | `src/xrpld/consensus/ConsensusParms.h` |
| Amendment majority (post-fix) | ratio `67/100`, strict `>` | `include/xrpl/protocol/SystemParameters.h`, `AmendmentSet::passes` `src/xrpld/app/misc/detail/AmendmentTable.cpp:360` |

The quorum code states the rationale and its own caveat in source:
"Use a 67% quorum to balance fork safety, liveness, and required UNL
overlap. Note: Original XRPL uses 80%, but this fork uses 67% for
devnet/testnet. For mainnet, this should be reverted to 80%."
(`ValidatorList.cpp`, in `calculateQuorum`). The accompanying
overlap derivation requires two UNLs' unique validators to sum to
less than 0.33 of the smaller UNL for fork safety under the cited
theorem. Whether deployed UNLs satisfy that is a deployment fact
this pack does not measure.

## Claims

### Lifecycle

- **C1. Three phases, one direction, one reset.** `ConsensusPhase`
  is exactly `open, establish, accepted`
  (`src/xrpld/consensus/ConsensusTypes.h`). `startRoundInternal`
  (`Consensus.h:698`) enters `open`; `closeLedger`
  (`Consensus.h:1435`) enters `establish`; `phaseEstablish`
  (`Consensus.h:1367`) enters `accepted` and calls
  `adaptor_.onAccept`. A wrong prior ledger returns the round to
  `open` only if acquiring the correct ledger succeeds; on
  failure the mode becomes `wrongLedger` and the phase is
  unchanged (`Consensus.h` handleWrongLedger). Harness:
  `lifecycle-*`.
- **C2. Modes are orthogonal to phases.** `ConsensusMode` is
  `proposing, observing, wrongLedger, switchedLedger`. Observing
  nodes still compute positions and disputed-tx votes (C10) but do
  not propose.
- **C3. Accept requires the consensus gate and close-time
  consensus.** `phaseEstablish` returns early unless
  `haveConsensus()` and `haveCloseTimeConsensus_` both hold, and
  unless `shouldPause()` is false. `haveConsensus`
  (`Consensus.h:1689`) is not only tx agreement: `Yes` and
  `MovedOn` proceed, and `Expired` also proceeds once
  `establishCounter >= 4 * avMIN_ROUNDS` (8), calling
  `leaveConsensus` first. Harness: `accept-gate-*`.
- **C4. Establish has a floor and a pause.** No position update
  before `ledgerMIN_CONSENSUS` (1950 ms) of round time.
  `shouldPause` (`Consensus.h:1244`) pauses for laggards only when
  the node is a validator that has validated, is ahead of the
  validated ledger, and round time is within
  `ledgerMAX_CONSENSUS` (15 s).

### Closing the open ledger

- **C5. `shouldCloseLedger` order matters** (`Consensus.cpp:27`):
  (1) anomalous timing (previous round < -1 s or > 10 min, or
  > 10 min since previous close) closes immediately, even with no
  transactions; (2) more than half of previous proposers already
  closed/validated (`closed+validated > prev/2`, integer division)
  closes immediately, bypassing minimum-open checks; (3) with no
  transactions, close only at the idle interval supplied by the
  caller, `max(ledgerIDLE_INTERVAL, 2 * prevCloseResolution)`
  (`Consensus.h` phaseOpen) — 60 s at the default 30 s resolution,
  not 15 s. Harness: `idle-interval-*`;
  (4) otherwise require open time >= `ledgerMIN_CLOSE` (2 s) and
  >= half the previous round time. Harness: `should-close-*`
  (16 cases, all boundaries inclusive/exclusive as written).

### Declaring consensus

- **C6. 67% with integer truncation.** `checkConsensusReached`
  (`Consensus.cpp:106`) computes `(agreeing*100)/total >= 67`.
  Truncation bites at small counts: 2 of 3 peers is 66%, not
  consensus; counting self (proposing) makes it 3/4 = 75%.
  Counting self can also dilute: 6 of 10 peers plus self is
  7/11 = 63%. Harness: `check-consensus-*`.
- **C7. Four outcomes.** `checkConsensus` (`Consensus.cpp:177`)
  returns `No` at or below 1950 ms regardless of agreement; `No`
  while fewer than 3/4 of previous proposers are present and
  `prevAgree + 1950 ms` has not elapsed; `Yes` on agreement (or
  stalled, C11); `MovedOn` when 67% of current proposers have
  validated past this ledger (self never counted); `Expired` past
  `clamp(10 * prevAgree, 15 s, 120 s)`, strict `>`.
- **C8. Alone is not consensus until max duration.** With zero
  current proposers, consensus is declared only once round time
  exceeds `ledgerMAX_CONSENSUS` (15 s), a deliberate anti-desync
  delay. Harness: `check-consensus-10/11`.

### Proposals and disputed transactions

- **C9. Proposal freshness.** Peer proposals older than
  `proposeFRESHNESS` (20 s) are removed and their disputed-tx
  votes withdrawn (`updateOurPositions`, `Consensus.h:1493`);
  our own position is refreshed at `proposeINTERVAL` (12 s) or on
  any position/close-time change. Bowed-out positions are not
  re-shared.
- **C10. Avalanche inclusion thresholds.** Disputed-tx yes-weight
  required rises with round progress relative to the previous
  round (floored at `avMIN_CONSENSUS_TIME`, 5 s):
  init 50% -> mid 65% (at 50% time) -> late 70% (85%) ->
  stuck 95% (200%), one step per `updateVote` call, each step
  gated by `avMIN_ROUNDS` (2) calls in the current state
  (`getNeededWeight`, `ConsensusParms.h:173`;
  `DisputedTx::updateVote`, `DisputedTx.h:279`). Proposing weight
  includes self and must be **strictly greater** than the required
  percent: exactly 50% weight at init votes no. Observing nodes
  use plain `yays > nays`. Unanimous peer votes short-circuit
  before any state advance. Harness: `avalanche-*`,
  `dispute-*` (incl. a 7-yes/3-no progression flipping only at
  stuck, weight 72%).
- **C11. Stalled disputes end consensus below 67% agreement.**
  `DisputedTx::stalled` (`DisputedTx.h:88`) requires the stuck
  avalanche state, counter gates, and support **strictly** above
  67% or **strictly** below 33% (exactly 67/33 is not stalled).
  `haveConsensus` then lets `checkConsensus` return `Yes` via the
  stalled path. Note the gate as written is an AND:
  `peersUnchanged < 4 && (proposing && voteCounter < 4)` blocks
  stalling, so for a proposing node whose own vote is unchanged
  for 4 rounds, stalled can be true even if peers changed votes
  in the most recent round. Harness: `stalled-*` pins this.
- **C12. Vote accounting is exact.** `setVote` returns change only
  on new/flipped votes; `unVote` (stale proposal removal) restores
  counts. Harness: `dispute-vote-accounting`.

### Close time

- **C13. Close-time vote.** Bins are peer proposal close times
  (plus ours if proposing). A bin must reach
  `participantsNeeded(participants, neededWeight)` to be adopted
  as our position and `participantsNeeded(participants, 75)` for
  close-time consensus. `participantsNeeded`
  (`Consensus.h:1484`) is `((p*pct)+(pct/2))/100`, minimum 1, and
  is documented imprecise (5 participants at 70% -> 3, i.e. 60%).
  Bins are walked highest-first with the threshold raised to each
  qualifying bin's count, so among tied maxima the **earliest**
  close time wins. With no peers, our time has consensus by
  definition. Harness: `participants-*`, `close-time-vote-*`.
- **C14. Rounding.** `roundCloseTime` (`LedgerTiming.h:133`)
  rounds to the nearest resolution multiple, midpoint up; epoch
  (0) is preserved. `effCloseTime` (`LedgerTiming.h:156`) floors
  at prior close + 1 s. Harness: `round-*` (all 6 resolutions),
  `eff-close-*`.
- **C15. Resolution adaptation.** Possible resolutions are
  10/20/30/60/90/120 s; default 30 s, genesis 10 s. On agreement
  the bin width **decreases** (finer precision) every 8 ledgers;
  on disagreement it **increases** (coarser) every ledger, both
  clamped at the ends (`getNextLedgerTimeResolution`,
  `LedgerTiming.h:80`). Harness: `next-res-*`.

### Validations and quorum

- **C16. Validation quorum (this fork).** `calculateQuorum`
  returns `max(ceil(effectiveUNL*0.67f), ceil(UNL*0.6f))` in
  **binary32** arithmetic; the 60% floor is the negative-UNL
  absolute minimum. Binary32 matters: `0.6f` exceeds 0.6 exactly,
  so `ceil(100*0.6f) = 61`, not 60. Examples from the model
  (binary32-faithful): UNL 100/effective 100 -> 67;
  100/50 -> 61 (floor binds, inflated by float error);
  100/90 -> 61; 3/3 -> 3 (ceil makes
  small UNLs effectively unanimous); 10/10 -> 7. A command-line
  minimum quorum overrides unconditionally (logged as potentially
  unsafe). If unavailable publishers reach
  `min(listThreshold, publishers-listThreshold+1)`, quorum is
  `SIZE_MAX` — validation is disabled rather than weakened.
  Harness: `quorum-*`.
- **C17. Validation currency as written.** `isCurrent`
  (`Validations.h:149`) accepts sign time in
  `(now-3min, now+5min)` and seen time unset or `< now+3min`, all
  strict. Note the parameter names/comments
  (`validationCURRENT_WALL` 5 min "after close time",
  `validationCURRENT_EARLY` 3 min "pre-close") do not map
  literally onto the comparisons as written; the harness models
  the comparisons, and the boundary cases pin them.
  `SeqEnforcer` rejects non-increasing validation sequences,
  resetting after `validationSET_EXPIRES` (10 min).
  `ValStatus`: current, stale, badSeq, multiple, conflicting.
  Harness: `val-current-*`, `seq-enforcer`.

### Amendment and fee voting

- **C18. Voting cadence and quorum gate.** Fee/amendment
  pseudo-transactions are added to the initial position only in
  standalone or proposing mode (an observing node adds none) and
  when the previous ledger is a flag ledger (seq % 256 == 0,
  `FLAG_LEDGER_INTERVAL = 256`, `src/xrpld/app/ledger/Ledger.h`)
  and trusted validations for the parent reach quorum
  (`Adaptor::onClose`, `RCLConsensus.cpp:319`). Negative-UNL
  voting runs on voting ledgers (seq+1 % 256 == 0) instead,
  only if `featureNegativeUNL` is enabled in the previous
  ledger's rules.
  Below quorum, no fee/amendment votes are cast that round.
- **C19. Amendment majority.** Threshold is
  `max(1, trusted * ratio)` with integer division: pre-fix
  204/256 (~79.7%) with `>=`, post-fix 67/100 with strict `>`
  (single-validator exception uses `>=`). So at 100 trusted
  validations post-fix, 67 yes votes do **not** pass; 68 do.
  Pre-fix, 79 of 100 passes. Harness: `amendment-*`.
- **C20. Amendment lifecycle.** `AmendmentTableImpl::doVoting`
  (`AmendmentTable.cpp:847`): validation majority without ledger
  majority (and local vote up) -> `tfGotMajority`; loss ->
  `tfLostMajority`; majority held for `majorityTime` **and local
  vote still up** -> enable action (value 0); a vetoed amendment
  with an aged ledger majority is not enabled by this node;
  (default 2 weeks, `defaultAmendmentMajorityTime`; config floor
  15 minutes in `src/xrpld/core/detail/Config.cpp`) ->
  enable. Harness: `amendment-action-*`.
- **C21. Fee voting is clamped plurality, not median.**
  `VotableValue` (`FeeVoteImpl.cpp:70`) seeds our target vote,
  counts missing/illegal votes as the current value, and picks
  the most-voted value **within [current, target]**; out-of-range
  votes are ignored entirely, and ties resolve to the lowest
  value (ascending map walk, strict `>`). A fee pseudo-transaction
  is emitted only if some chosen value differs from current.
  Harness: `fee-vote-*`.

### Adaptor surface

- **C22. RCL adaptor.** `RCLConsensus::Adaptor` supplies
  acquire/share/propose/onClose/onAccept/validate around the
  generic algorithm (`src/xrpld/app/consensus/RCLConsensus.h`);
  `onClose` builds the initial tx set from the open ledger plus
  pseudo-transactions (C18); `onAccept`
  (`RCLConsensus.cpp:443`) builds the closed ledger and validates
  it if validating. The generic `Consensus` template is explicitly
  not thread-safe; the adaptor owns locking.
- **C23. Convergence clock.** `convergePercent = roundTime*100 /
  max(prevRoundTime, 5s)` (integer). A fast previous round cannot
  make avalanche thresholds advance faster than the 5 s floor
  allows. Harness: `converge-*`.

## Implemented vs assumed

Implemented in the model, boundary-pinned: C5-C8, C10-C21, C23,
lifecycle transitions (C1). Read from source, not modelled:
proposal wire format and signing, tx-set acquisition/compare,
censorship detection, negative-UNL vote details, ledger building
in `onAccept`, validation trie/preferred-ledger selection,
`shouldPause` laggard arithmetic beyond its gates (C4).
Assumed nowhere: no live network values. Quorum float arithmetic
is modelled in binary32 exactly as written (C16); for very large
UNL sizes the `size_t`-to-float conversion itself loses integer
precision in the source, which the model reproduces via the same
conversion.

## Open questions

1. The quorum comment says 67% "should be reverted to 80% for
   mainnet" — is there a tracked decision, and do the three 67%
   thresholds (C16/C6/C19) revert together or independently?
2. `isCurrent` comparisons vs parameter comments (C17): intended
   window, or a sign/parameter swap inherited from upstream?
3. The stalled AND-gate (C11): intended that a proposing node's
   own unchanged vote suffices, or should peer-unchanged also be
   required?
4. With small UNLs, ceil effects make quorum near-unanimous
   (3/3) while consensus declaration needs only 67% of
   proposers — is the intended validator set size documented?
