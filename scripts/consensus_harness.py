#!/usr/bin/env python3
"""Deterministic model of postfiatd consensus / ledger-close rules.

Every function transcribes the pinned source (commit
0085a1ff885d6a446369cf73a4430f75af22be55) with identical integer
arithmetic and strict/non-strict comparisons. This is a MODEL of the
extracted rules, not a run of postfiatd and not a live-network
measurement. Each case prints a full SHA-256 over
case-id|name|inputs|result; all digests are asserted distinct.
SPDX-License-Identifier: MIT
"""
import hashlib, math, struct, sys

# ConsensusParms (extracted; see consensus-inventory.md)
MIN_PCT = 67; AV_CT_PCT = 75; AV_MIN_ROUNDS = 2; AV_STALLED_ROUNDS = 4
LEDGER_MIN_CLOSE = 2000; LEDGER_MIN_CONSENSUS = 1950
LEDGER_MAX_CONSENSUS = 15000; LEDGER_ABANDON = 120000; ABANDON_FACTOR = 10
AV_MIN_TIME = 5000; PROPOSE_FRESH = 20; PROPOSE_INTERVAL = 12
CUTOFFS = {"init": (0, 50, "mid"), "mid": (50, 65, "late"),
           "late": (85, 70, "stuck"), "stuck": (200, 95, "stuck")}
RESOLUTIONS = [10, 20, 30, 60, 90, 120]

def should_close(any_tx, prev, closed, validated, prev_round_ms,
                 since_prev_ms, open_ms, idle_ms):
    if prev_round_ms < -1000 or prev_round_ms > 600000 or since_prev_ms > 600000:
        return True
    if closed + validated > prev // 2:
        return True
    if not any_tx:
        return since_prev_ms >= idle_ms
    if open_ms < LEDGER_MIN_CLOSE:
        return False
    if open_ms < prev_round_ms // 2:
        return False
    return True

def reached(agreeing, total, count_self, reached_max, stalled):
    if total == 0:
        return reached_max
    if stalled:
        return True
    if count_self:
        agreeing += 1; total += 1
    return (agreeing * 100) // total >= MIN_PCT

def check_consensus(prev, current, agree, finished, prev_ms, cur_ms,
                    stalled, proposing):
    if cur_ms <= LEDGER_MIN_CONSENSUS:
        return "No"
    if current < (prev * 3 // 4) and cur_ms < prev_ms + LEDGER_MIN_CONSENSUS:
        return "No"
    if reached(agree, current, proposing, cur_ms > LEDGER_MAX_CONSENSUS, stalled):
        return "Yes"
    if reached(finished, current, False, cur_ms > LEDGER_MAX_CONSENSUS, False):
        return "MovedOn"
    if cur_ms > max(LEDGER_MAX_CONSENSUS,
                     min(prev_ms * ABANDON_FACTOR, LEDGER_ABANDON)):
        return "Expired"
    return "No"

def needed_weight(state, pct_time, rounds, min_rounds):
    _, pct, nxt = CUTOFFS[state]
    if nxt != state and rounds >= min_rounds:
        nt, npct, _ = CUTOFFS[nxt]
        if pct_time >= nt:
            return npct, nxt
    return pct, None

class Dispute:
    def __init__(self, our):
        self.our = our; self.yays = 0; self.nays = 0
        self.state = "init"; self.av_counter = 0; self.vote_counter = 0
        self.votes = {}
    def set_vote(self, peer, yes):
        old = self.votes.get(peer)
        if old is None:
            self.votes[peer] = yes
            self.yays += yes; self.nays += (not yes); return True
        if old == yes:
            return False
        self.votes[peer] = yes
        self.yays += 1 if yes else -1; self.nays += -1 if yes else 1
        return True
    def unvote(self, peer):
        if peer in self.votes:
            yes = self.votes.pop(peer)
            self.yays -= yes; self.nays -= (not yes)
    def update(self, pct_time, proposing):
        if self.our and self.nays == 0: return False
        if not self.our and self.yays == 0: return False
        self.av_counter += 1
        req, new = needed_weight(self.state, pct_time,
                                 self.av_counter, AV_MIN_ROUNDS)
        if new:
            self.state = new; self.av_counter = 0
        if proposing:
            weight = (self.yays * 100 + (100 if self.our else 0)) // \
                     (self.nays + self.yays + 1)
            new_pos = weight > req          # strict >
        else:
            weight = -1; new_pos = self.yays > self.nays
        if new_pos == self.our:
            self.vote_counter += 1; return False
        self.vote_counter = 0; self.our = new_pos; return True
    def stalled(self, proposing, peers_unchanged):
        cur, nxt = CUTOFFS[self.state], CUTOFFS[CUTOFFS[self.state][2]]
        if nxt[0] > cur[0] or self.av_counter < AV_MIN_ROUNDS:
            return False
        if proposing and self.vote_counter < AV_MIN_ROUNDS:
            return False
        if peers_unchanged < AV_STALLED_ROUNDS and \
           (proposing and self.vote_counter < AV_STALLED_ROUNDS):
            return False
        total = self.nays + self.yays + (1 if proposing else 0)
        if not total: return False
        weight = ((self.yays + (1 if proposing and self.our else 0)) * 100) // total
        return weight > MIN_PCT or weight < 100 - MIN_PCT   # strict both

def participants_needed(participants, percent):
    r = ((participants * percent) + (percent // 2)) // 100
    return 1 if r == 0 else r

def close_time_vote(votes, proposing, our_time, pct_time, state):
    """votes: dict time->peer count. Returns (winner, have_consensus, state)."""
    votes = dict(votes)
    if not votes:
        return our_time, True, state
    need, new = needed_weight(state, pct_time, 0, 0)
    if new: state = new
    participants = sum(votes.values())
    if proposing:
        votes[our_time] = votes.get(our_time, 0) + 1; participants += 1
    thresh_vote = participants_needed(participants, need)
    thresh_cons = participants_needed(participants, AV_CT_PCT)
    winner, have = 0, False
    for t in sorted(votes, reverse=True):   # highest first; tie -> earliest
        v = votes[t]
        if v >= thresh_vote:
            winner = t; thresh_vote = v
            if thresh_vote >= thresh_cons:
                have = True
    return winner, have, state

def round_close(t, res):
    if t == 0: return 0
    t2 = t + res // 2
    return t2 - (t2 % res)

def eff_close(t, res, prior):
    if t == 0: return 0
    return max(round_close(t, res), prior + 1)

def next_resolution(prev, agree, seq):
    i = RESOLUTIONS.index(prev)
    if not agree and seq % 1 == 0:
        if i + 1 < len(RESOLUTIONS):
            return RESOLUTIONS[i + 1]
    if agree and seq % 8 == 0:
        if i > 0:
            return RESOLUTIONS[i - 1]
    return prev

def quorum(unl, eff, min_q=0, publishers=0, threshold=1, unavailable=0):
    if min_q > 0: return min_q
    if publishers:
        err = min(threshold, publishers - threshold + 1)
        if unavailable >= err: return math.inf   # SIZE_MAX: disabled
    # C++ binary32: size_t * float literal, std::ceil on the float.
    # 0.6f > 0.6 exactly, so e.g. ceil(100*0.6f) = 61, not 60.
    f32 = lambda x: struct.unpack('f', struct.pack('f', x))[0]
    return max(math.ceil(f32(f32(eff) * f32(0.67))),
               math.ceil(f32(f32(unl) * f32(0.6))))

def val_current(now, sign, seen):
    # isCurrent as written: sign in (now-3m, now+5m), seen < now+3m or unset
    return (sign > now - 180) and (sign < now + 300) and \
           (seen == 0 or seen < now + 180)

class SeqEnforcer:
    def __init__(self): self.seq = 0; self.when = 0
    def __call__(self, now, s):
        if now > self.when + 600: self.seq = 0
        if s <= self.seq: return False
        self.seq = s; self.when = now; return True

def amendment(trusted, votes, post_fix):
    num, den = (67, 100) if post_fix else (204, 256)
    thr = max(1, trusted * num // den)
    passes = votes >= thr if (not post_fix or trusted == 1) else votes > thr
    return thr, passes

def amendment_action(val_majority, ledger_majority_time, close_time,
                     majority_time=1209600, vetoed=False):
    if val_majority and ledger_majority_time is None and not vetoed:
        return "tfGotMajority"
    if not val_majority and ledger_majority_time is not None:
        return "tfLostMajority"
    if ledger_majority_time is not None and \
       ledger_majority_time + majority_time <= close_time and not vetoed:
        return "enable(action=0)"
    if val_majority and ledger_majority_time is not None:
        return "holding"
    return "none"

def fee_vote(current, target, peer_votes):
    """peer_votes: list of values or None (noVote -> current)."""
    m = {target: 1}                      # our own vote seeded
    for v in peer_votes:
        # missing or illegal (|v| > INITIAL_XRP drops) -> noVote
        k = current if v is None or abs(v) > 100_000_000_000_000_000 else v
        m[k] = m.get(k, 0) + 1
    our, weight = current, 0
    for k in sorted(m):                  # std::map ascending; strict >
        if min(target, current) <= k <= max(target, current) and m[k] > weight:
            our, weight = k, m[k]
    return our, our != current

def converge_pct(round_ms, prev_ms):
    return round_ms * 100 // max(prev_ms, AV_MIN_TIME)

CASES = []
def case(name, inputs, got, want):
    CASES.append((name, inputs, got, want))

def build():
    # shouldCloseLedger boundaries
    for i, (args, want) in enumerate([
        ((True,10,0,0,4000,3000,2000,15000), True),    # open==MIN_CLOSE, ==prev/2
        ((True,10,0,0,4000,3000,1999,15000), False),
        ((True,10,0,0,6000,3000,2999,15000), False),   # < prev/2
        ((True,10,0,0,6000,3000,3000,15000), True),
        ((False,10,0,0,4000,14999,100,15000), False),  # idle not reached
        ((False,10,0,0,4000,15000,100,15000), True),
        ((True,10,5,0,4000,100,100,15000), False),     # 5 > 10//2 false
        ((True,10,6,0,4000,100,100,15000), True),      # >half closed
        ((True,10,3,3,4000,100,100,15000), True),
        ((True,10,0,0,-1001,100,100,15000), True),     # anomalous prev
        ((True,10,0,0,-1000,100,100,15000), False),
        ((True,10,0,0,600001,100,100,15000), True),
        ((False,10,0,0,4000,600001,100,15000), True),  # anomaly beats idle
        ((True,0,0,0,0,0,2000,15000), True),
        ((True,11,5,0,4000,3000,100,15000), False),    # 5 > 11//2=5 false
        ((True,11,6,0,4000,3000,100,15000), True)]):
        case(f"should-close-{i}", args, should_close(*args), want)
    # checkConsensus / reached: 67% integer truncation boundaries
    for i, (args, want) in enumerate([
        ((10,10,7,0,4000,1950,False,False), "No"),     # <= MIN_CONSENSUS
        ((10,10,7,0,4000,1951,False,False), "Yes"),    # 70%
        ((10,10,6,0,4000,3000,False,True), "Yes"),     # (6+1)/11=63? no->see below
        ((10,10,6,0,4000,3000,False,False), "No"),     # 60%
        ((3,3,2,0,4000,3000,False,False), "No"),       # 66% trunc <67
        ((3,3,2,0,4000,3000,False,True), "Yes"),       # 3/4=75
        ((100,100,67,0,4000,3000,False,False), "Yes"),
        ((100,100,66,0,4000,3000,False,False), "No"),
        ((100,100,0,67,4000,3000,False,False), "MovedOn"),
        ((100,100,0,66,4000,3000,False,False), "No"),
        ((10,0,0,0,4000,15000,False,False), "No"),     # alone, not >MAX
        ((10,0,0,0,4000,15001,False,True), "Yes"),     # alone past MAX
        ((10,10,1,0,4000,3000,True,False), "Yes"),     # stalled overrides %
        ((20,10,10,0,4000,5000,False,False), "No"),    # <3/4 prev, too fast
        ((20,10,10,0,4000,5950,False,False), "Yes"),   # prev+1950 reached
        ((10,10,1,0,2000,20001,False,False), "Expired"),  # clamp low=MAX? 2000*10=20000
        ((10,10,1,0,2000,20000,False,False), "No"),
        ((10,10,1,0,1000,15001,False,False), "Expired"),  # floor MAX_CONSENSUS
        ((10,10,1,0,100000,120001,False,False), "Expired"),  # cap ABANDON
        ((10,10,1,0,100000,120000,False,False), "No")]):
        got = check_consensus(*args)
        if i == 2: want = "No"  # (6+1)*100//11 = 63 < 67: self-count dilutes
        case(f"check-consensus-{i}", args, got, want)
    # avalanche getNeededWeight: rounds gate + time gate, one step only
    for i, (args, want) in enumerate([
        (("init",0,2,2), (50,None)), (("init",49,2,2), (50,None)),
        (("init",50,1,2), (50,None)), (("init",50,2,2), (65,"mid")),
        (("init",500,2,2), (65,"mid")),          # one step even far past
        (("mid",84,2,2), (65,None)), (("mid",85,2,2), (70,"late")),
        (("late",199,2,2), (70,None)), (("late",200,2,2), (95,"stuck")),
        (("stuck",10000,99,2), (95,None)),       # stuck loops
        (("init",50,0,0), (65,"mid"))]):         # close-time: 0 rounds
        case(f"avalanche-{i}", args, needed_weight(*args), want)
    # disputed tx: strict > required pct (proposing), observing majority
    def dispute_case(name, our, yays, nays, pct, proposing, want_our):
        d = Dispute(our)
        for j in range(yays): d.set_vote(f"y{j}", True)
        for j in range(nays): d.set_vote(f"n{j}", False)
        changed = d.update(pct, proposing)
        case(name, (our,yays,nays,pct,proposing), (d.our, changed),
             (want_our, want_our != our))
    dispute_case("dispute-init-exact50", False, 1, 1, 0, True, False)  # (100)/(3)=33
    dispute_case("dispute-init-yes", False, 2, 0, 0, True, True)       # 200/3=66>50
    dispute_case("dispute-unanimous-yes", True, 3, 0, 500, True, True) # early return
    dispute_case("dispute-unanimous-no", False, 0, 3, 500, True, False)
    dispute_case("dispute-exact-threshold", True, 1, 1, 0, True, True)   # 200/3=66>50 stays yes
    # exact 50 weight: yays=1,nays=2,our=False -> 100/4=25; construct 50:
    dispute_case("dispute-weight50", False, 3, 2, 0, True, False)  # 300/6=50 not >50
    dispute_case("dispute-weight51", False, 51, 48, 0, True, True) # 5100/100=51
    dispute_case("dispute-observing-tie", True, 2, 2, 0, False, False)
    dispute_case("dispute-observing-yes", False, 3, 2, 0, False, True)
    dispute_case("dispute-stuck95", True, 19, 0, 500, True, True)  # unanimous peers
    dispute_case("dispute-stuck-flip", True, 9, 1, 500, True, True) # rounds gate: still init 50, 1000/11=90>50
    # multi-round avalanche progression on one dispute
    d = Dispute(False)
    for j in range(7): d.set_vote(f"y{j}", True)
    for j in range(3): d.set_vote(f"n{j}", False)
    seq = []
    for pct in (0, 60, 60, 90, 90, 250, 250):
        d.update(pct, True); seq.append((d.state, d.our))
    case("dispute-progression", "7y3n pcts", seq,
         [("init",True),("mid",True),("mid",True),("late",True),
          ("late",True),("stuck",False),("stuck",False)])  # weight 72>70 late, <95 stuck
    # vote change / unvote accounting
    d = Dispute(True); d.set_vote("a", True); d.set_vote("b", False)
    r = [d.set_vote("a", True), d.set_vote("a", False), (d.yays, d.nays)]
    d.unvote("b"); r.append((d.yays, d.nays)); d.unvote("zz"); r.append((d.yays, d.nays))
    case("dispute-vote-accounting", "a,b", r,
         [False, True, (0, 2), (0, 1), (0, 1)])
    # stalled(): strict >67 / <33, state+counter gates
    def stalled_case(name, yays, nays, our, proposing, peers, want):
        d = Dispute(our)
        for j in range(yays): d.set_vote(f"y{j}", True)
        for j in range(nays): d.set_vote(f"n{j}", False)
        d.state = "stuck"; d.av_counter = 2; d.vote_counter = 4
        case(name, (yays,nays,our,proposing,peers),
             d.stalled(proposing, peers), want)
    stalled_case("stalled-68", 68, 32, False, False, 4, True)
    stalled_case("stalled-67-exact", 67, 33, False, False, 4, False)  # not >67
    stalled_case("stalled-32", 32, 68, False, False, 4, True)         # <33
    stalled_case("stalled-33-exact", 33, 67, False, False, 4, False)
    stalled_case("stalled-peers-moving", 90, 10, True, True, 0, True)  # AND-gate: vote_counter>=4 alone suffices
    d = Dispute(True); d.set_vote("y", True); d.state = "late"
    d.av_counter = 99; d.vote_counter = 99
    case("stalled-not-stuck-state", "late", d.stalled(True, 99), False)
    # participantsNeeded rounding (documented imprecision)
    for p, pct, want in [(5,70,3),(5,75,4),(4,75,3),(1,75,1),(0,75,1),
                         (10,75,7),(10,50,5),(3,95,3),(20,65,13),(7,65,4)]:
        case(f"participants-{p}-{pct}", (p,pct),
             participants_needed(p, pct), want)
    # close-time votes
    for i, (args, want) in enumerate([
        (({}, True, 100, 0, "init"), (100, True, "init")),
        (({100:3,110:1}, False, 999, 0, "init"), (100, True, "init")),  # 3>=threshC3
        (({100:2,110:2}, False, 999, 0, "init"), (100, False, "init")), # tie earliest, 2<3
        (({100:1,110:3}, False, 999, 0, "init"), (110, True, "init")),
        (({100:2,110:1}, True, 110, 0, "init"), (100, False, "init")),  # tie 2-2 earliest
        (({100:1}, True, 100, 0, "init"), (100, True, "init")),
        (({100:6,110:4}, False, 999, 60, "init"), (100, False, "mid")),  # need65:thr7>6? winner0
        ]):
        got = close_time_vote(*args)
        if i == 6: want = (100, False, "mid")  # threshVote=6 met, threshConsensus=7 not
        case(f"close-time-vote-{i}", str(args), got, want)
    # round/eff close time, all resolutions, midpoint rounds up
    for res in RESOLUTIONS:
        for t in (0, 1, res // 2 - 1, res // 2, res - 1, res, 1000, 12345):
            want = 0 if t == 0 else ((t + res // 2) // res) * res
            case(f"round-{res}-{t}", (t,res), round_close(t, res), want)
    for i, (args, want) in enumerate([
            ((100,30,200), 201), ((100,30,50), 90), ((0,30,200), 0),
            ((95,10,99), 100), ((94,10,0), 90)]):
        case(f"eff-close-{i}", args, eff_close(*args), want)
    # next resolution: agree narrows bin every 8, disagree widens every 1
    for i, (args, want) in enumerate([
            ((30,True,8),20),((30,True,7),30),((10,True,8),10),
            ((30,False,7),60),((120,False,7),120),((90,False,1),120),
            ((20,True,16),10),((60,True,24),30)]):
        case(f"next-res-{i}", args, next_resolution(*args), want)
    # validation quorum boundaries (67 eff / 60 floor)
    for i, (args, want) in enumerate([
            ((100,100),67),((100,50),61),((100,90),61),((3,3),3),  # binary32: ceil(100*0.6f)=61
            ((1,1),1),((10,10),7),((10,5),6),((35,35),24),
            ((100,100,5),5),                       # min-quorum override
            ((100,100,0,4,2,2),math.inf),          # unavailable>=err(2)
            ((100,100,0,4,2,1),67),
            ((100,100,0,1,1,1),math.inf)]):
        case(f"quorum-{i}", args, quorum(*args), want)
    # validation currency + seq enforcer
    for i, (args, want) in enumerate([
            ((1000,1000,1000),True),((1000,820,1000),False),  # sign==now-180 strict
            ((1000,821,1000),True),((1000,1300,1000),False),  # sign==now+300 strict
            ((1000,1299,1000),True),((1000,1000,0),True),
            ((1000,1000,1180),False),((1000,1000,1179),True)]):
        case(f"val-current-{i}", args, val_current(*args), want)
    e = SeqEnforcer()
    seq = [e(0,5), e(10,5), e(10,4), e(10,6), e(611,1), e(611,1)]
    case("seq-enforcer", "5,5,4,6,expire,1", seq,
         [True,False,False,True,True,False])
    # amendment thresholds pre/post fix (strict > post-fix)
    for i, (args, want) in enumerate([
            ((100,67,True),(67,False)),((100,68,True),(67,True)),
            ((100,80,False),(79,True)),((100,79,False),(79,True)),
            ((100,78,False),(79,False)),((1,1,True),(1,True)),
            ((3,2,True),(2,False)),((3,3,True),(2,True)),
            ((35,24,True),(23,True)),((35,23,True),(23,False))]):
        case(f"amendment-{i}", args, amendment(*args), want)
    for i, (args, want) in enumerate([
            ((True,None,1000),"tfGotMajority"),
            ((False,500,1000),"tfLostMajority"),
            ((True,0,1209600),"enable(action=0)"),
            ((True,0,1209599),"holding"),
            ((False,None,1000),"none"),
            ((True,None,1000,1209600,True),"none"),  # vetoed: no got-majority
            ((True,0,1209600,1209600,True),"holding")]):  # vetoed: no enable
        case(f"amendment-action-{i}", args, amendment_action(*args), want)
    # fee VotableValue: seeded own vote, clamp to [current,target], ties low
    for i, (args, want) in enumerate([
            ((10,20,[20,20,10]),(20,True)),
            ((10,20,[10,10,10]),(10,False)),
            ((10,20,[15,15,15]),(15,True)),
            ((10,20,[99,99,99]),(20,True)),      # out-of-range ignored, own vote
            ((20,10,[10,10,20,20]),(10,True)),   # tie 2? own10+2=3 vs 20:2
            ((10,20,[None,None]),(10,False)),    # noVote = current
            ((10,10,[10]),(10,False)),
            ((10,20,[12,18]),(12,True)),          # all weight1, lowest in range wins
            ((10,20,[2**63,2**63]),(10,False))]):  # illegal -> noVote=current
        case(f"fee-vote-{i}", args, fee_vote(*args), want)
    # converge percent + proposal freshness constants
    for i, (args, want) in enumerate([
            ((2500,5000),50),((2500,1000),50),((10000,5000),200),
            ((4250,5000),85),((0,5000),0)]):
        case(f"converge-{i}", args, converge_pct(*args), want)
    case("proposal-freshness", (PROPOSE_FRESH,PROPOSE_INTERVAL),
         PROPOSE_FRESH > PROPOSE_INTERVAL, True)
    # C18 voting gate: standalone/proposing + flag ledger + quorum
    def voting_gate(standalone, mode, prev_seq, validations, quorum_n, negunl=True):
        if not (standalone or mode == "proposing"):
            return "none"
        if prev_seq % 256 == 0:
            return "fee+amendment" if validations >= quorum_n else "none"
        if (prev_seq + 1) % 256 == 0 and negunl:
            return "negativeUNL"
        return "none"
    for i,(args,want) in enumerate([
            ((False,"proposing",256,67,67),"fee+amendment"),
            ((False,"proposing",256,66,67),"none"),
            ((False,"observing",256,100,67),"none"),
            ((True,"observing",256,67,67),"fee+amendment"),
            ((False,"proposing",255,0,67),"negativeUNL"),
            ((False,"observing",255,0,67),"none"),
            ((False,"proposing",257,100,67),"none"),
            ((False,"proposing",255,0,67,False),"none")]):  # featureNegativeUNL off
        case(f"voting-gate-{i}", args, voting_gate(*args), want)
    # phase lifecycle model: open->establish->accepted->open, wrong-ledger reset
    def lifecycle(events):
        phase = "accepted"; trace = []
        for ev in events:
            if ev == "startRound" and phase == "accepted": phase = "open"
            elif ev == "close" and phase == "open": phase = "establish"
            elif ev == "consensus" and phase == "establish": phase = "accepted"
            elif ev == "wrongLedgerAcquired" and phase in ("establish","accepted"):
                phase = "open"
            elif ev == "wrongLedgerFailed":
                pass  # mode=wrongLedger, phase unchanged
            trace.append(phase)
        return trace
    case("lifecycle-normal", "sr,close,cons,sr",
         lifecycle(["startRound","close","consensus","startRound"]),
         ["open","establish","accepted","open"])
    case("lifecycle-wrong-ledger", "sr,close,wrong,close,cons",
         lifecycle(["startRound","close","wrongLedgerAcquired","close","consensus"]),
         ["open","establish","open","establish","accepted"])
    case("lifecycle-no-skip", "cons in open",
         lifecycle(["startRound","consensus","close"]),
         ["open","open","establish"])
    case("lifecycle-wrong-ledger-failed", "acquire fails",
         lifecycle(["startRound","close","wrongLedgerFailed","consensus"]),
         ["open","establish","establish","accepted"])
    # haveConsensus gates: Yes/MovedOn proceed; Expired needs counter>=8
    def accept_gate(state, counter):
        if state == "No": return False
        if state == "Expired" and counter < 4 * AV_MIN_ROUNDS: return False
        return True
    for st, ctr, want in [("Yes",0,True),("MovedOn",0,True),("No",99,False),
                          ("Expired",7,False),("Expired",8,True)]:
        case(f"accept-gate-{st}-{ctr}", (st,ctr), accept_gate(st,ctr), want)
    # idle interval supplied by caller: max(15s, 2*prev resolution)
    for res_s, want in [(10,20000),(30,60000),(120,240000)]:
        case(f"idle-interval-{res_s}", res_s,
             max(15000, 2*res_s*1000), want)

def main():
    build()
    digests, failures = [], 0
    for idx, (name, inputs, got, want) in enumerate(CASES, 1):
        ok = got == want
        failures += (not ok)
        payload = f"{idx}|{name}|{inputs!r}|{got!r}"
        digest = hashlib.sha256(payload.encode()).hexdigest()
        digests.append(digest)
        print(f"case {idx:03d} {name}: {'PASS' if ok else 'FAIL'} "
              f"got={got!r} want={want!r} sha256={digest}")
    distinct = len(set(digests)) == len(digests)
    print(f"consensus_harness: cases={len(CASES)} failures={failures} "
          f"distinct_digests={len(set(digests))}/{len(digests)}")
    if failures or not distinct:
        print("consensus_harness: FAIL"); return 1
    print("consensus_harness: ALL CHECKS PASSED")
    return 0

if __name__ == "__main__":
    sys.exit(main())
