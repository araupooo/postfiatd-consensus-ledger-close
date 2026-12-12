# Claim-Evidence Index

Pinned commit `0085a1ff885d6a446369cf73a4430f75af22be55`.
Harness cases are in `scripts/outputs/consensus_harness.log`
(unedited; each line carries its full SHA-256). Source anchors are
in `consensus-inventory.md`; permalinks in `PERMALINKS.md`.

| Claim | Evidence |
|---|---|
| C1 lifecycle | harness `lifecycle-*`; `ConsensusTypes.h`, `Consensus.h:698/1367/1435` |
| C2 modes | inventory enums; `ConsensusTypes.h` |
| C3 tx+CT consensus both required | `Consensus.h:1367` phaseEstablish |
| C4 establish floor/pause | `Consensus.h:1244/1367`; inventory ConsensusParms |
| C5 shouldCloseLedger | harness `should-close-*` (16); `Consensus.cpp:27` |
| C6 67% truncation | harness `check-consensus-*`; `Consensus.cpp:106` |
| C7 four outcomes | harness `check-consensus-*`; `Consensus.cpp:177` |
| C8 alone past max | harness `check-consensus-10/11` |
| C9 proposal freshness | `Consensus.h:1493`; inventory proposeFRESHNESS/INTERVAL |
| C10 avalanche thresholds | harness `avalanche-*`, `dispute-*`; `ConsensusParms.h:173`, `DisputedTx.h:279` |
| C11 stalled | harness `stalled-*`; `DisputedTx.h:88` |
| C12 vote accounting | harness `dispute-vote-accounting` |
| C13 close-time vote | harness `participants-*`, `close-time-vote-*`; `Consensus.h:1484/1493` |
| C14 rounding | harness `round-*`, `eff-close-*`; `LedgerTiming.h:133/156` |
| C15 resolution adaptation | harness `next-res-*`; `LedgerTiming.h:80` |
| C16 validation quorum | harness `quorum-*`; `ValidatorList.cpp:1845` |
| C17 validation currency | harness `val-current-*`, `seq-enforcer`; `Validations.h:149` |
| C18 voting cadence/gate | `RCLConsensus.cpp:319`; inventory flag interval |
| C19 amendment majority | harness `amendment-*`; `AmendmentTable.cpp:326/360`, `SystemParameters.h` |
| C20 amendment lifecycle | harness `amendment-action-*`; `AmendmentTable.cpp:847` |
| C21 fee plurality | harness `fee-vote-*`; `FeeVoteImpl.cpp:70/196` |
| C22 RCL adaptor | `RCLConsensus.h`, `RCLConsensus.cpp:319/443` |
| C23 convergence clock | harness `converge-*`; `Consensus.h:1367` |
