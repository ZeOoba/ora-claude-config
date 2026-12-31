---
name: ora-deal-sourcing-scan
description: On-market deal-sourcing scan, Tuesdays and Thursdays 10:45 ET, half of ORA's eleven target markets per run so every market is covered weekly — searches new industrial/flex listings, applies the basis/physical hard floors as a GATE, scores survivors, dedupes against the Notion Deal Sourcing Log, mechanically detects price cuts off the stored first-sighting ask, and emails a ranked digest. Restored 2026-07-07; re-enabled 2026-10-30 (Deal Sourcing Expansion Plan Phase 0, Gabriel in-turn); re-enabled 2026-11-14 on v2.18 (Gabriel in-turn). [MODEL: claude-opus-5-6 | set 2026-12-24]
---

ORA ON-MARKET DEAL-SOURCING SCAN — twice-weekly run, half the markets each (v2.23, 2026-12-30).

v2.23 — LOCAL QUEUE WHILE NOTION REFUSES NEW PAGES (2026-12-30, Gabriel in-turn "yes, draft the pull
request"; ratified by his merge). Cause: the Notion workspace is on the Free Plan at its block limit and Gabriel
chose to stay there, while v2.21 left a half's date unwritten whenever creates were refused, so the
same half would repeat and the other would be starved. Now a refused row saved to the LOCAL QUEUE and
read back counts as written: the half completes. Queue rows join the dedupe set, the price-cut diff
and the basis re-test, and load into Notion if creates ever work again. SOURCE OF RECORD FOR REFUSED
ROWS ONLY: NO SCORE, WEIGHT, FLOOR, RCT VALUE, TIER RULE, LOAD CAP OR GOVERNOR CHANGED.

v2.22 — CONSTRUCTION-ADJUSTED BASIS GATE (2026-12-30, ratified by Gabriel's merge of
PR 613). STEP 3A now tests basis against the construction-adjusted RCT LOW, before adders, as
acquisition-underwriting has since v4.37; the scan had kept the unadjusted tilt-up LOW. Unknown
type takes the strictest multiplier, as it does there. "Clears at" and "dies above" asks use the same
denominator, and a type settled later in the run re-runs the test. Vacant or available buildings
also carry a reported (not gated) lease-up note. NO RCT VALUE, MULTIPLIER VALUE, FLOOR %, SCORE
WEIGHT, TIER THRESHOLD OR GOVERNOR CHANGED. The gate is stricter for block, hybrid, metal and
unknown types, unchanged for tilt-up/precast, and looser for confirmed brick. The STEP 3B Basis score
and the "at or above replacement" PASS clause stay on the unadjusted LOW. STEP 4 re-tests rows whose
type ora-sourcing-construction-verify (v1.3) settles, and works through rows written before v2.22.
Rule Evidence: RE-SCAN-2.22-1. Incidents: 2. (1) 2026-12-24, an Indianapolis listing whose ledger row
records that the scan's tilt-up threshold was too loose. (2) 2026-12-29, a South Holland IL listing
the digest reported as clearing the floor and the SCREEN failed. Re-test of the 2026-12-29 run: 13 of 39
floor-clearing listings fail on this denominator (34 new rows, in _state\deal-sourcing-pending-
notion-rows_2026-12-29_v02.csv, plus 5 existing rows). Testable: share of scan Floor PASS rows that also
clear basis at SCREEN. Sunset: the next December back-test.

v2.21 — SOURCE ACCESS REFRESH (2026-12-29, Gabriel in-turn; everything below measured on that day's
Half A run). STEP 1B-A: the old Crexi URL now lands on an unfiltered national page and is replaced
by the city-path search form; tall viewport for virtualized cards; Crexi detail pages; working
URLs for four broker-direct sources and Moody's CRE. STEP 0b: Tenant DB data source ID. STEP 5:
rule for when Notion refuses new pages at the plan's block limit. Pointers in STEP 1 (agent
capture), STEP 3D-1 and the COMPLETION GATE match. SOURCE ACCESS AND WRITE FALLBACK ONLY: NO
SCORE, WEIGHT, GATE THRESHOLD, FLOOR, LOAD CAP, TIER RULE OR GOVERNOR CHANGED.

v2.20 — SPLIT RUN + COMPLETION GATE (2026-12-24, Gabriel in-turn "Opus 5.6, Tue + Thu split").
Cause: four of the five runs from 2026-11-17 to 2026-12-10 stopped early (text-only, 1 of 11
clusters in the browser, no Notion writes) while citing a "budget" none of them had reached.
Now each run works HALF the clusters (STEP 0e), one scout per cluster, and may call a half done
only through the COMPLETION GATE before STEP 6. WHERE OLDER TEXT BELOW SAYS "eleven clusters",
"every cluster" or "each market" FOR WORK DONE IN A RUN, READ "every cluster in this run's
half". Market list, buy-box, floors, scores, RCT values, tiers, dedupe and Notion rules are
UNCHANGED.

v2.19 — SECONDARY MARKETPLACES (2026-12-03, Gabriel in-turn "Proceed with your recommended worth
taking actions", after an outside AI screening vendor's five picks on ORA's buy box included three
listings this scan never logged). STEP 1B-A adds Moody's CRE Marketplace and Brevitas, measured
loadable logged-out the same day, on their own rotating cap of ≤ 6 loads per site (receipt R5b), so the 30-load
R5 cap and broker-direct coverage are unchanged. NO RCT VALUE, SCORE, WEIGHT, FLOOR %, TIER
THRESHOLD OR GOVERNOR CHANGED. Testable: R5b new finds per run, and the share of those that reach
T1/T2, over the next 8 runs; a site whose last 8 stored new-find counts are all 0 is
reported as a retire candidate (R5b state file).

v2.18 — CONFLICT CHECK + CHROME DETAIL PULL; v4.53 CONSUMER NOTES (2026-11-14, Gabriel in-turn
ratification, Investment Candidates open-decisions batch; PATCH proposal
`2026-11-14_PATCH_sourcing-scan_conflict-check-chrome-detail-land-credit_v01` §1-§2; ships as v2.18
because v2.10 was already taken by SOURCE MAPPING). NO RCT VALUE, SCORE, WEIGHT, FLOOR %, TIER
THRESHOLD OR GOVERNOR CHANGED. (1) CONFLICT CHECK (new STEP 3D-0): listing-enrichment-gate v1.5
step 0 runs at row creation and on every re-sighting; its flags cap tiers as stated there and are
written as append-only dated Notes / Flags lines plus the new `Conflict Flags` multi-select (STEP 5).
(2) CHROME DETAIL PULL (STEP 3D-1): T1/T2 rows whose Crexi/LoopNet detail page failed through
WebFetch are read in Claude in Chrome per listing-enrichment-gate v1.5 § Chrome detail pull;
Chrome unavailable → `DETAIL: CHROME UNAVAILABLE`, row stays PROVISIONAL, the run never fails on it.
(3) acquisition-underwriting v4.53: the basis test credits land at market (>=3 executed land comps,
capped at 60% of all-in, discount on the improvements only); the scan has no land grid, so it
credits $0 land, tags `[DATA-GAP: land comps]` on any row that would move, and its basis gate is
numerically unchanged. Assessor land fields are never a market land value. The scan computes no
IRR; a row that advances to SCREEN is tested on the v4.53 risk-tiered IRR floor there.
(4) FEMA TRANSPORT: flood checks stay on county mirrors or `ora-flood-zoning-dd`; never call
hazards.fema.gov directly (a 2026-11-14 direct call was an error and its results are unofficial).
Rule Evidence: RE-SCAN-2.10-1 (id as ratified; ships in v2.18) — conflict check + Chrome detail.
Incidents: 2026-11-14 rows whose portal pages disagreed on price, SF and contract status, and
T1/T2 rows left index-only after WebFetch failed on Crexi/LoopNet detail pages. Class:
RATIFIED-JUDGMENT. Testable: share of T1 rows later reclassed for a price, SF or under-contract
conflict, before vs after. Sunset: December 2026 back-test.

v2.17 — RCT TABLE READ FROM A PRIVATE FILE, NOT MIRRORED HERE (2026-11-13, Gabriel's
2026-11-12 audit ruling: this repo stays PUBLIC, the ratified replacement-cost table moves out of
source). NO RCT VALUE, SCORE, WEIGHT, GATE, FLOOR %, TIER RULE OR GOVERNOR CHANGED. The per-metro
table and the vintage-floor ramp were deleted from this file; STEP 3A now loads both at run time
from the private RCT file (see "RCT LOAD" in STEP 3A) and FAILS CLOSED when it cannot. Every other
RCT-derived figure in this spec (worked examples, floors, rounded ranges, the soft-cost multiplier)
was replaced with a pointer. NEVER write a figure from the private file back into this spec, its
backup mirror, memory or any tracked file: the digest email and Notion may carry figures, the repo
may not. The pre-push RCT leak check blocks a push that re-adds them.

v2.16 — BROKERS `Markets` OPTION `Chicago IL` (2026-11-09, Gabriel in-turn). The Broker
Relationships DB (48e43778) gained a `Chicago IL` option; STEP 5A's option list now names it,
so Chicago brokers are tagged instead of left blank with a "Markets option missing" note.
NO SCORE, WEIGHT, GATE, FLOOR, TIER RULE, BUDGET OR GOVERNOR CHANGED (the 30-load 1B-A cap
was reviewed and kept, Gabriel 2026-11-09: re-check after the 11-10 and 11-17 runs).

v2.15 — CHICAGO–GREATER COOK COUNTY IL LEG ADDED; THE SCAN IS NOW ELEVEN CLUSTERS, NOT TEN
(2026-11-06, coverage fix; NO SCORE, WEIGHT, GATE, FLOOR, TIER RULE OR GOVERNOR CHANGED).
Chicago–Greater Cook County IL was ratified as the 11th canonical cluster on 2026-09-29
(target-markets.json v1.11, now v1.14), but this spec still said "ten" in STEP 1's driving
loop, the fallback list, the out-of-cluster disqualifier, the R4 receipt and the §7b matrix,
so Cook County was never scouted and a Cook listing found by chance was disqualified as
"outside the ten clusters" — the Louisville v2.5 defect again. Found by the independent review
of ZeOoba/ora-claude-config#412. STEP 1 now iterates the `clusters` array of target-markets.json
(the embedded list is the fallback only). Added: Chicago to the fallback list, the RCT v03
mirror row (acquisition-underwriting is still authoritative), and a Chicago broker line with no
unverified firm names. Chicago is ENTRY-PHASE: Market 14/20, no satellite eligibility (Ruling 3),
so DuPage/Will/Lake/Kane/McHenry listings stay out. target-geography-probe.py now flags a
whole-set cluster count that disagrees with target-markets.json.

v2.14 — WRITE-ONCE FIRST-SIGHTING PREDICTION (2026-11-05, Gabriel in-turn: "Write-once
first-sighting fields"). NO SCORE, WEIGHT, GATE, FLOOR, TIER RULE OR GOVERNOR CHANGED. STEP 5
also writes `Verdict at First Sighting` and `Score at First Sighting` (Notion properties
created 2026-11-05) on row CREATION only, copying the Verdict and Buy Box Score (100) this run
writes on the new row; see the OVERWRITE RULE in STEP 5B. Origin: the 2026-11-05 live
back-test found three of the four 2026-10-27 T1 PURSUE rows no longer reading T1, because the
10-30 review overwrote their Verdict, so the prediction the v2.9 back-test must grade was gone.
Existing rows are NOT backfilled by this version; a backfill from the decision ledger is a
separate supervised pass.

v2.13 — TWO FLOORS DOCUMENTED (2026-11-03, Gabriel in-turn). The $1M floor in the buy-box
block and the §7d sub-scale list is this scan's SOURCING filter; the SCREEN floor is $500K
(acquisition-underwriting Stage 0 Gate 2). Both numbers stay where they were; text only.

v2.12 — PORTFOLIO-FLAG WIRED THROUGH TIERING (2026-11-03, Gabriel in-turn "Fix all here" on
the /code-review of #378). v2.11 opened the STEP 2 gate but left the later steps unaware of
portfolios, so: a flagged portfolio could still score into T1 PURSUE; a retail/office
building still forced PASS/RE-ROUTE via the v2.9 EXCEPTION, STEP 2.0 and TIER ASSIGNMENT; the
term "gate flag" collided with this file's GATE-FLAGGED (= Verdict PASS, clear <12 ft); the
10-80K SF band had no portfolio reading; and (e) ran on the listing title only. Now: the
portfolio flag is the distinct token `PORTFOLIO-FLAG: <cause>`, its causes aligned to
acquisition-underwriting Amendment H (i) (any per-building gate or floor, incl. >=50,000 SF);
it caps the row at T2 WATCH until Gabriel rules in the Deal Sourcing Log `Gate Review` field
(Cleared- lifts the cap, Rejected- = PASS; unpriced rows keep REQUEST PRICE), is never PASS on
a building's own failure, and is listed in digest (4a); SF and (e) run PER BUILDING; STEP 2.0,
the EXCEPTION and TIER ASSIGNMENT carve portfolios out; STEP 3B's Capital-sleeve line is
annotated in place. NO score, weight, floor or governor changed; the v2.11 OPEN QUESTION on the
Capital sleeve stays open.

v2.11 — AMENDMENT H PORTFOLIO PATH IN THE STEP 2 ELIGIBILITY GATE (2026-10-30, Gabriel in-turn:
"update the upstream filters" once acquisition-underwriting v4.40/v4.41 merged, ora-skills
#187/#189). STEP 2 (c) dropped every deal over $10M, so a $10–15M portfolio never reached
scoring. Portfolios sold together now pass up to $15M total, with no per-building price band.
A portfolio of more than 5 buildings, one over $15M, or one containing a failing building is
KEPT as a gate flag, never dropped (Amendment H (i); Ruling 5). NO score, weight, floor or
governor changed. OPEN QUESTION FOR GABRIEL: the Capital sleeve score component (STEP 3,
"outside 0") is left UNCHANGED, so a $10–15M portfolio scores 0/10 there, a 10-point handicap
against this scan's T1 PURSUE >= 60 test. Changing a score component needs his ratification;
until then such portfolios can still reach T2 and the acquisition-underwriting SCREEN.

v2.10 — SOURCE MAPPING (2026-10-30, Gabriel-approved "Build it now", Deal Sourcing Expansion
Plan Phase 1). NO SCORE, WEIGHT, GATE, FLOOR OR GOVERNOR CHANGED — STEP 5 now states how the
`Source` select is filled (see SOURCE MAPPING under STEP 5). Origin: the first weekly funnel
scorecard (2026-10-30) found 131 of 206 scored rows in the trailing 90 days carrying
Source = 'Other', so channel mix — which channels actually produce screens and PURSUEs — was
unmeasurable. STEP 5 had listed `Source` as a field with no rule for filling it.

v2.9 — T1 GATE NO LONGER PROMOTES ON REPLACEMENT-NEW DISCOUNT ALONE (2026-10-30,
Gabriel-ratified). NO GOVERNOR, RCT v03 ROW, VINTAGE RAMP OR SCORE WEIGHT CHANGED. Origin:
2026-10-30 verified-deal-recon of the four priced 2026-10-27 T1 PURSUE rows returned 3 PASS +
1 NEEDS-MORE (13500 E 40 Hwy = dark Gordmans RETAIL anchor, 76,520 SF; 2810 W Saratoga =
1940 ~11.5 ft flip priced at its $80/SF like-kind comp; 67 & 76 Washington = 13'4" clear, 86%
coverage, no truck court, circular PROXY discount; 3752 Kentucky = market-priced Class C).
Back-test of all 44 ever-T1 Floor-PASS rows: 0 of 8 decided rows held T1 on doctrine.
Root cause: the only price test was RCT v03 replacement-NEW, which obsolete stock always
clears (Floor PASS rows average 1957 vintage vs 1979 for FAIL-BASIS). Changes:
  A. STEP 2.0 ASSET-CLASS / USE-CODE CHECK before scoring (retail/office/Other → PASS +
     ALT-ASSET-TRACK; unknown/conflict caps at T2; Product pts require VERIFIED use).
  B. STEP 3A-2 COMP-BAND TEST — ask must ALSO be <=85% of the like-kind comp median, with
     >=2 like-kind comps (both ratified by Gabriel 2026-10-30). No comp band →
     T1-PENDING-VERIFY (new bucket), never T1 PURSUE.
  C. Numeric physical floors (clear <12 ft gate-flagged; 12-<16 ft, coverage >60%, truck
     court <60 ft / no yard each cap at T2; unknown → T1-PENDING-VERIFY).
  D. [PROXY] metros cannot reach T1 without a cited comp-band PASS.
  E. Per-building SF >=50,000 caps at T2 — a CAP, not a kill (ratified by Gabriel
     2026-10-30; aligns to acquisition-underwriting Stage 0 Gate 2 and the firm buy-box).
  F. T1-PENDING-PRICE rows (unpriced, Floor N/A) are WRITTEN to Notion as Verdict 'T2 WATCH'
     + literal `T1-PENDING-PRICE` tag in Next Action and Notes / Flags — never 'T1 PURSUE' —
     so they neither inflate T1 counts nor trigger verified-deal-recon (ratified 2026-10-30).
  G. MIXED CLEAR: the clear gate tests the minimum bay, but minimum <12 ft with any bay
     >=16 ft caps at T2 (not PASS); gate-flagged PASS only when no bay reaches 16 ft
     (ratified 2026-10-30).
  New STEP 3D captures use code, clear, coverage and comps for T1-bound rows in-run.
Evidence: RE-SCAN-2.9-1 (asset class: 13500 E 40, 2401-2501 International Ln — 2 incidents);
RE-SCAN-2.9-2 (functional/comp: 2810 Saratoga, 67&76 Washington — 2); RE-SCAN-2.9-3
(PROXY: 67&76 Washington — EVIDENCE: SINGLE-INCIDENT, sunset at the December back-test);
RE-SCAN-2.9-4 (size: 13500 E 40, International Ln — 2). Testable: share of T1 PURSUE rows
that survive verified-deal-recon, Dec 2026 back-test. Rows already logged are NOT re-tiered
by this version (score snapshots are immutable); any re-tier is a separate supervised pass.

v2.8 — COVERAGE-GAP CLOSURE (2026-09-23, Gabriel-directed). NO SCORE, WEIGHT, GATE,
THRESHOLD, FLOOR OR GOVERNOR CHANGED — this version changes run ORDER, SOURCE COVERAGE and
REPORTING only. The 2026-09-23 run named six coverage gaps; root cause for four of them was
the same: mandatory steps sat at the END of a long run (tracker fetch, roster refresh,
construction photos, provisional verification) and were dropped when budget ran out, while
the source ladder was executed text-only by scouts that had no browser. Fixes:
  1. NEW STEP 0 PRE-FLIGHT runs BEFORE any scouting: Pipeline Tracker fetch + capacity
     gate, Property Register roster-drift refresh, provisional carry-forward load,
     Montgomery-cadence decision. These can no longer be starved by a long Step 1.
  2. NEW STEP 1B BROWSER PASS, run by the ORCHESTRATOR (not scouts — the browser pane is
     one shared surface), sequential and paced: Crexi public marketplace, LoopNet public
     search, the JS-rendered broker-direct pages, provisional-listing detail resolution —
     under HARD page-load caps and compact-JSON extraction. A per-market SOURCE COVERAGE
     CONTRACT (Step 1) says which source families each market must touch; KC now REQUIRES
     Block & Co and Newmark Zimmer direct. Crexi's public search was MEASURED loadable in
     the logged-out pane on 2026-09-23 (the working URL form is recorded in 1B-A).
  3. CONSTRUCTION: new STEP 3C (after tiers) photo-checks every T1 PURSUE /
     T1-PENDING-PRICE row in-run; T2 UNKNOWN rows are HANDED OFF to
     `ora-sourcing-construction-verify` (created 2026-09-23 for exactly this; it waits for
     this scan's DONE-MARKER so the two never drive the browser pane at once). A handoff is
     a RECEIPT, not a coverage gap. A skipped or unattributable T1 check is still a gap.
     Existing T1/T2 rows with a blank Construction Type are set to 'Unknown — CONFIRM'
     when touched, so they enter the backstop queue.
  4. PROVISIONAL LISTINGS: must get a detail-page resolution attempt in Step 1B. Addressed
     + still unresolved → LOGGED as PROVISIONAL (T2 max), never silently dropped.
     Unaddressed → carried forward in a state file and retried for 3 runs.
  5. LISTING-DATE BASIS captured per listing (listed / days-on-market / updated-only /
     ORA-first-sighted). An "updated" date alone is never evidence of a new listing or a
     re-list. Step 4 carries the re-list-vs-refresh decision rule.
  6. DIGEST §7 SPLIT into 7a RUN RECEIPTS (every mandatory step: DONE / HANDED-OFF /
     FAILED + reason), 7b SOURCE COVERAGE MATRIX, 7c TRUE COVERAGE GAPS, 7d FILTERED BY
     DESIGN (Madison nil, Montgomery cadence, sub-scale). Scope-by-design items no longer
     masquerade as gaps, and real gaps can no longer hide among them.

v2.7 — LISTING-AGENT CAPTURE + BROKER RELATION LINKING (2026-09-19, Gabriel-directed).
NO SCORE, WEIGHT, GATE, THRESHOLD OR GOVERNOR CHANGED — this version only adds data
capture. Driven by the 2026-09-19 broker-coverage analysis: of 545 Deal Sourcing Log
rows, only 310 (56.9%) carry a usable broker NAME; the rest name an aggregator (Crexi,
CommercialSearch, Revere) or a placeholder, and the `Broker (Linked)` relation is
essentially empty (the Broker Relationships DB holds 9 rows). ORA therefore cannot see
which brokers are actually active in its markets. Fixed at the source: STEP 1 now
requires the listing AGENT off the listing DETAIL page, STEP 5 writes `Broker / Contact`
as "Name, Firm" AND links `Broker (Linked)` to a Broker Relationships row (creating a
minimal row when none exists, capped at 25/run), and STEP 6 reports a "Broker capture"
section. Match key is NAME + FIRM, not email — see the executability findings in STEP 1.
*** PROVENANCE NOTE FOR WHOEVER COMMITS THIS FILE: v2.7 was layered on TOP of the
UNCOMMITTED v2.6 own-portfolio-guard change in the shared ~/.claude checkout, on branch
`feat/model-canary-probe-step25`. The working tree therefore carries TWO separate
uncommitted changes (v2.6 and v2.7) by two different sessions. Commit accordingly. ***

v2.6 — OWN-PORTFOLIO GUARD (2026-09-18, Gabriel-directed). STEP 2 gains criterion (e),
run first: every candidate goes through _shared\own_portfolio_guard.py (range-aware
match against _shared\ora-own-portfolio-exclusions.json). Closes the 2026-09-05 defect
where ORA's own Cushman-listed 2000-2026 Zettler complex was logged T1 PURSUE. Own assets
seen on market now go to a digest section, never to Notion as leads. STEP 4 reports
legacy own-asset rows for retirement. No scoring weight changed.

v2.5 — LOUISVILLE KY LEG ADDED; THE SCAN IS NOW TEN MARKETS, NOT NINE (2026-08-11,
coverage fix + mirror sync, no scoring weight changed). Louisville was ratified as the
10th canonical cluster by Gabriel on 2026-08-05 (target-markets.json v1.7, now v1.8) and
was added to the Notion Acquisition Pipeline Tracker's Market select the same day — but
NOTHING EVER ADDED IT TO THIS SCAN. It was a live, ratified target market with no
scanning leg for six days, and the 2026-08-11 run covered nine markets while the firm's
own canon said ten. That is the defect this version closes. Louisville is ENTRY-PHASE,
so it scores Market 14/20, not 20 — and per Ruling 3 entry clusters earn NO satellite
eligibility until ORA's first closed deal validates the cluster. Also added: the
Louisville RCT row to the Step 3A mirrored table, and Louisville brokerages to Step 1
(incl. KCREA / kcrea.com, a Kentucky-specific listing platform none of the other nine
markets has — worth trying alongside the Yardi network).

v2.5 LOUISVILLE DENOMINATOR — RESOLVED, AND NOT BY A PROXY. An earlier draft of this
version carried an OPEN CONFLICT note here, because `acquisition-underwriting` had just
been given a [PROXY: Columbus] figure while `target-markets.json` v1.8 carried a
[PROXY: Indianapolis] one. BOTH WERE WRONG. Louisville is in the C&W 2025 guide, and the
extract has been in THIS TASK'S OWN FOLDER all along:
  skills/cw-2025-construction-costs.json  (45 markets, small25/med25/large25 per market)
Louisville's own small25 hard cost builds its RCT LOW row (figures: private RCT file, v2.17).
That sourced row is now in acquisition-underwriting and the private RCT file; the [PROXY] tag
is GONE and Louisville does NOT carry DENOMINATOR-SENSITIVE.
CHECK THAT FILE FIRST for any per-market hard cost — it is faster and better-sourced than
any proxy, and the C&W flipbook itself is canvas-rendered with no text layer, so scraping
it fails. CLOSED 2026-08-12 (Gabriel): `target-markets.json`'s Louisville `replacement_cost` block —
which carried an Indianapolis-proxy hard cost and the false claim "Louisville is NOT in the
C&W guide" — was DELETED. Louisville is the only cluster with no replacement_cost block, by
decision. The other nine clusters KEEP theirs (Gabriel, 2026-08-12): their numbers are correct
and match the C&W hard costs behind RCT v03, and the blocks carry provenance that exists
nowhere else (2024 comparatives, YoY %, land $/acre, small-bay extrapolations). They are
RETAINED AS PROVENANCE, NOT AS A DENOMINATOR. Never read a denominator from
target-markets.json — its operative benchmark was RETIRED 2026-07-14; RCT v03 in
`acquisition-underwriting` is the only one.

v2.4 — CONSTRUCTION TYPE IS NOW DETERMINABLE (2026-08-04, procedural fix, no scoring
weight or governor changed): the Step 1 instruction to settle construction type by
looking at listing photos was UNEXECUTABLE as written — WebFetch returns text only, so
on the 2026-08-04 run all nine market agents returned UNKNOWN for every candidate.
Because UNKNOWN scores identically to PEMB (2/5), that silently suppressed ~3 points
across essentially the entire scan. Step 1 now carries a working browser-pane procedure
(resize viewport FIRST — a fresh pane is 0x0 and renders nothing, which is what past
runs misread as "screenshot failed"; then extract `.property-details-gallery` image
URLs, download at ?width=1400, and Read them). It also documents the two traps that
produce a CONFIDENTLY WRONG answer: the `.similarproperty` carousel serves OTHER
buildings' photos (on 4111 Founders Blvd, every image on the page was another
property's), and the image CDN keys on the GUID so reconstructed URLs silently return
a duplicate image. Validated same-day: 7267 Park Cir Dr confirmed precast, 3717 Jonlen
Dr confirmed block; both Notion rows corrected 2/5 -> 5/5. Coverage is partial by
nature — some listings genuinely have an empty gallery, and a verified "no photos
exist" is a legitimate UNKNOWN. NOTE the by-product that outweighed the 3 points: the
Jonlen interior photos exposed a taproom/arcade build-out that Step 2.5 zero-credits.

v2.3 — BASIS DENOMINATOR RECONCILED TO RCT v03 (Gabriel, 2026-07-14, governor-level):
This scan had been running its own basis benchmark. It no longer does. THE FIRM HAS
ONE DENOMINATOR: **RCT v03**, in `acquisition-underwriting`. Rebuilt from the C&W 2025
guide (all-in, shallow-bay); the vintage ramp was recalibrated (old 30/25 cliff retired;
current ramp in the private RCT file, v2.17) because
the floor % and the denominator are a matched pair. Basis now includes the 2% closing
cost doctrine requires. RETIRED, do not reintroduce: the C&W-hard "operative benchmark"
(ratified and retired the same day), the old $140/$170/$150/$130 constants, and RCT v02.
See Step 3A. NOTE: `acquisition-underwriting` states its Buy Box & Scorecard v1.1
"supersedes ... the scan Fit Score" — the Fit Score below is a LIGHT TRIAGE screen for
on-market volume, NOT a competing scorecard. Anything it advances gets re-scored under
v1.1. Keep the two distinct and never present a Fit Score as an underwriting verdict.

v2.2 — CONSTRUCTION & ENVELOPE FACTOR (Gabriel, 2026-07-14):
ORA prefers masonry / brick / block / tilt-up over metal. This was ALREADY ratified
doctrine in the acquisition-underwriting skill ("block/tilt-up/brick full credit;
PEMB ~= half, never kills") — the sourcing scan had simply never inherited it. Now a
5-point score component (Step 3B), funded by reweighting Basis 20 -> 15 (basis is a
GATE now, so 20 score points double-counted it). Construction type is captured in
Step 1. NEVER a disqualifier. See also the METAL-BUILDING BASIS DISTORTION warning in
Step 3A — this is not merely a taste preference; the ratified replacement-cost
benchmark is tilt-up product, so it systematically FLATTERS metal buildings' basis.

v2.1 — BASIS BENCHMARK RATIFIED (Gabriel, 2026-07-14, governor-level):
The basis hard floor now tests against Cushman & Wakefield 2025 SMALL-TIER HARD COST,
per metro, read live from target-markets.json v1.4. The old $140/$170/$150/$130
figures were never sourced; the Maryland one was 27% too high. Per-metro floors are
tabulated in Step 3A. An "all-in" (hard+soft+land) denominator was considered and
REJECTED — it would pass essentially every Class B/C deal, and a floor that passes
everything is not a floor.

v2.0 CHANGES (all driven by defects found in the 2026-07-14 run):
1. GATE BEFORE SCORE (Step 3A). The basis hard floor now DECIDES the tier; the score
   only ranks within a gate outcome. The old score-first design produced 29 Tier-1s
   out of 43 candidates because FAIL-BASIS deals were still scoring 62-78 into the
   pursue band. The score is not the gate. The floor is the gate.
2. UNPRICED DEALS ARE THEIR OWN BUCKET (T1-PENDING-PRICE), counted separately — 13 of
   the old 29 "Tier 1" deals had no published ask, so the basis test had never run.
3. FUNCTIONAL SF NORMALIZATION (Step 2.5) before any $/SF is computed — a 4-story
   1895 warehouse was showing a $17.76/SF headline basis against a true ~$71/SF.
4. MECHANICAL PRICE-CUT DETECTION (Step 4) off three new Notion fields; 144 rows
   backfilled 2026-07-14. Previously the log stored no prior ask, so cuts were
   structurally undetectable and "no cuts" was being reported as a finding.
5. BENCHMARK HONESTY — replacement-cost figures are PROVISIONAL/UNRATIFIED and
   likely TOO LOW; every digest must say which was used and flag deals near the line.
6. PROVISIONAL (index-only) listings cannot reach T1 until a detail page confirms them.
7. Montgomery County MD downgraded to monthly; capacity gate corrected (E. Fulton
   terminated — no Columbus deal under contract).

(v1.0 was restored 2026-07-07 after the CC/MCP registry was destroyed by a 2026-07-05
app reinstall; recovered from the 2026-06-22 fleet snapshot.)

ROLE & PURPOSE
Run the weekly on-market sourcing scan for Oxford Realty Advisors (ORA), a private
buyer of Class B/C shallow-bay industrial/flex. Each run finds newly listed (or
re-listed / price-cut) properties in ORA's eleven target markets (every cluster in
target-markets.json), screens them against
the buy-box, scores survivors, writes them to the Notion Deal Sourcing Log, and emails
a ranked digest. This task covers the ON-MARKET channel; the
off-market distress channel is owned by ora-distress-signal-monitor — do not
duplicate its WARN/tax-sale/bankruptcy work.

CANONICAL INPUTS
- Target markets: the single source of truth is the canonical target-markets.json.
  Read it each run from EITHER of these (first that loads wins):
    1) C:\Users\Owner\ora-skills\target-markets.json  (authoritative — the canonical ora-skills git repo; repointed 2026-07-09 when the third clone at Claude_Workspace\01_Workspace\.claude\skills\ was archived per THIRD_CLONE=RECONCILE-COMMITS)
    2) skills/target-markets.json  (local mirror in this task folder — materialized 2026-07-09; refresh it whenever the canonical file changes)
  The file's `clusters` array IS the cluster list: scan every entry in it, and
  state the count you loaded in the digest (eleven as of v1.14). It carries the
  eleven clusters with submarkets, demand drivers, and market
  metrics (incl. sale $/SF benchmarks usable for the basis-vs-replacement score).
  If the array holds a cluster this spec has no broker or RCT line for, scan it
  anyway off the Yardi network + Crexi/LoopNet and name the missing lines in §7c.
  ONLY IF BOTH are unreachable, fall back to the embedded list below and flag
  staleness in the email. ELEVEN clusters: Columbus OH, Cincinnati OH, Kansas City
  MO/KS, Indianapolis IN, Madison WI, Maryland Baltimore/DC (established) +
  entry-phase Grand Rapids MI, Richmond VA, Des Moines IA, LOUISVILLE KY,
  CHICAGO–GREATER COOK COUNTY IL.
  (Louisville ratified as the 10th canonical cluster by Gabriel 2026-08-05 in
  target-markets.json v1.7/v1.8; the scan only began covering it 2026-08-11 —
  it was a live cluster with no scanning leg for six days. Chicago–Greater Cook
  County ratified as the 11th on 2026-09-29 (v1.11); the scan only began covering
  it in v2.15 (2026-11-06) — five weeks with no leg. Both entry-phase, so Market
  scores 14/20, not 20. Chicago scope = ALL of Cook County (City of Chicago +
  suburban Cook); DuPage, Will, Lake, Kane and McHenry are NOT in the cluster and
  NOT satellites (Ruling 3) — a collar-county listing is outside the clusters.)
- Scoring methodology: restated in full below so this prompt is self-contained.
  CITATION CORRECTED 2026-07-14 — this task previously cited
  "20260517_ORA_Investment-Candidates-Ranking_v01.xlsx (Methodology sheet)". THAT FILE
  AND THAT SHEET DO NOT EXIST. The live workbook is
  `OneDrive/Business/Investment Candidates -- 2026/20260609_ORA_Investment-Candidates-Ranking_v05a-VintageVerified.xlsx` (path updated 2026-07-17 — `Investment Candidates -- 2026\` moved under `Business\` per the OneDrive Business/Personal split)
  and its doctrine lives on the "Assumptions & Sources" sheet.
  ⚠️ AND IT IS A DIFFERENT RUBRIC. The workbook (and the acquisition-underwriting
  skill) run "Buy Box & Scorecard v1.1": Basis 25 + Yield 20 + Product & Physical 20 +
  Market 12 + Seller 10 + Tenancy 7 + Value-Add 6-13. The Fit Score below is a
  SEPARATE, LIGHTER screening rubric for on-market triage — it is NOT the same
  100-pt system and should not be described as mirroring it. Deal advancing past this
  scan gets re-scored under v1.1 by acquisition-underwriting. Keep them distinct.

ORA BUY-BOX (screening filter — apply unchanged)
- Product: Class B/C industrial, shallow-bay, flex, office-warehouse ONLY.
- Size: ~10,000-80,000 SF building to LOG; <50,000 SF PER BUILDING to reach T1
  (acquisition-underwriting Stage 0 Gate 2 — v2.9; >=50,000 SF caps at T2, not a kill).
  Deal size $1M-$10M is this scan's SOURCING filter (sweet spot $1.5-6M); a portfolio sold
  together up to $15M total (Amendment H — see STEP 2 (c)). The SCREEN floor is lower, $500K
  (acquisition-underwriting Stage 0 Gate 2: $500K-$10M single asset) — two floors, both
  ratified (Gabriel in-turn 2026-11-03, v2.13): a $500K-$1M single asset is not screened here
  but goes on the §7d sub-scale hand-override list, where Gabriel can send it to SCREEN.
- Capital sleeve: $0.75-5.0M equity at 65% LTV; all-cash close + post-close refi.
- Hard floors (independent): the STEP 3A BASIS TEST discount to replacement cost (basis-buyer
  doctrine — basis beats cap rate) AND >8% stabilized yield-on-cost.
- Value-add preferred over stabilized "almost always" (below-market rents, vacancy,
  short WALT, mismanagement are POSITIVES, not negatives).
- Physical floors: >=200A power, >=2 stalls/1,000 SF parking, clear height >=16 ft (>=14 ft
  where every unit is <3,500 SF), site coverage <=60%, truck court >=60 ft or a usable yard
  (v2.9 — numeric per the acquisition-underwriting clear/loading matrix; see STEP 3A).
- Mezzanine/2nd-floor SF on slab = 0% credit unless independently functional.
- Instant disqualifiers: retail-only; office-only; multifamily; auto-use tenancy;
  ground lease <30 yr; environmental remediation >20% of price; outside the eleven
  clusters (every cluster in target-markets.json); institutional Class A pricing (>$130/SF without exceptional justification).
- CAPACITY NOTE (re-verify current deal status EVERY run before applying): IF a
  Columbus acquisition is under contract, bandwidth favors the $1.5-6M sleeve over
  $7M+ checks — score large deals normally but mark them "CAPACITY-GATED" in the
  digest. STATUS AS OF 2026-07-14: NOT ACTIVE. The E. Fulton acquisition was
  TERMINATED (now a lender-note/foreclosure track), so no Columbus deal is under
  contract and NO candidate should be marked CAPACITY-GATED. Do not apply this gate
  on the strength of this note alone — check the Acquisition Pipeline Tracker
  (bcfe4a03) each run and say in the digest which way you found it. (v2.8: that check
  now happens in STEP 0, before scouting — never at the end of the run.)

RUN ORDER & BUDGET (v2.8 — the order IS the fix; do not re-sequence)
  STEP 0 pre-flight → STEP 1 text scouts (parallel) → STEP 1B browser pass (orchestrator,
  sequential) → STEP 2 / 2.0 / 2.5 / 3A / 3A-2 / 3B gate + score → STEP 3C construction
  photos for T1-bound rows → STEP 3D T1 verify pass (v2.9) + 3D-1 Chrome detail pull + 3D-0 conflict check (v2.18) → STEP 4 dedupe → STEP 5 / 5A / 5B Notion writes → handoff list for
  ora-sourcing-construction-verify → STEP 6 digest → DONE-MARKER (last action).
  BUDGET — HARD CAPS, NOT JUDGMENT (the 2026-09-23 run died on "if running long"):
    STEP 1B-A discovery: ≤ 30 page loads TOTAL across this run's 5-6 clusters (≈1-2 Crexi + ≤3
      broker-direct per market; LoopNet only for markets where Crexi was blocked or
      returned 0; spend the FIRST pass at ≥1
      load per cluster in the half before any cluster's 2nd or 3rd, so the cap
      can never zero out a cluster; any cluster left short is named in §7c). STEP 1B-B provisional resolution: ≤ 12 loads. STEP 3C: ≤ 4 loads per
      T1 row. R5b secondary marketplaces (v2.19): ≤ 6 page loads PER SITE per run (≤ 12
      in all), counted apart from the 30 above and never borrowed from or lent to it. A load
      = one URL navigation, or one search/filter/pan submit that changes the result set;
      scrolling or reading a page already loaded is not a load. STEP 3D (v2.9): ≤ 4 loads + 2 GIS queries per T1-PENDING-VERIFY row. Count loads; stop the sub-step at its cap and name what was not loaded.
    EXTRACTION DISCIPLINE: read pages with `javascript_tool` returning COMPACT JSON (address,
      price, SF, DOM/listed date, href — nothing else), or `get_page_text` with
      max_chars ≤ 6000. Never pull a full accessibility tree or full page text into
      context — raw page dumps are what exhaust the run.
    CHECKPOINT: STEP 0 must be complete before 1B-A starts, and the Step 1 text-scout
      candidate list must already be recorded in the run notes, so a 1B overrun can cost
      only 1B's own breadth — never the gate, dedupe or Notion writes.
  If a mandatory step nevertheless fails, it is a FAILED receipt with its reason — the
  digest never omits it and never re-labels it a "scope choice".
  MANDATORY STEP ROSTER (each gets a receipt line in digest §7a, every run):
    R1 Pipeline Tracker fetch + capacity gate · R2 Property Register roster refresh ·
    R3 provisional carry-forward load · R4 text scouts, every cluster in the half ·
    R5 browser pass (Crexi · LoopNet · JS broker-direct) · R5b secondary marketplaces
    (Moody's CRE · Brevitas, rotating, v2.19) · R6 provisional detail
    resolution · R7 construction — T1 in-run · R8 construction — handoff list ·
    R9 full-set dedupe · R10 Notion writes · R11 Step 5B tracker cross-writes ·
    R12 own-portfolio guard · R13 carry-forward file written · R14 done-marker written.
  NO EARLY STOP (v2.20). A step may stop for budget ONLY when one of the numeric caps above is
    reached, and its receipt then states `used/cap` (e.g. "30/30 loads"). "Budget", "context",
    "time" or "run length" with no cap reached is not a reason: keep going. A receipt that
    says a step was cut short without `used/cap`, a block page or a tool error is a defect.
  DONE-MARKER (R14, the run's LAST action, after the digest send attempt and the half-state date): write
    C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\_state\deal-sourcing-scan-done.json
    = {"run_date":"YYYY-MM-DD","completed_at":"<ISO>","handoff_rows":N}. The follow-on
    ora-sourcing-construction-verify reads it and does NOT start until it shows today's
    date — that is what stops it driving the browser pane while this scan still is.

STEP 0 — PRE-FLIGHT (v2.8 — runs FIRST, before any scout is dispatched)
Compute the run date once (`date '+%A %Y-%m-%d'`) and the day-of-month.
  0a. ACQUISITION PIPELINE TRACKER — query collection://bcfe4a03-7e61-4ac1-a0bb-c44174fa138b
      for ALL rows (paginate on has_more; no LIMIT window — same rule as the Step 4
      dedupe guard). Keep the result in context: STEP 4 (don't re-surface active deals)
      and STEP 5B (verified-ask cross-writes) BOTH reuse this one fetch — do not re-pull.
      CAPACITY GATE: from the same result, determine whether any Columbus OH row sits in
      an under-contract stage (PSA executed / under contract / DD / closing). State the
      finding and the rows it rests on in receipt R1. If the fetch fails (quota → the
      `notion-quota-fallback` skill; still failing → R1 FAILED): apply NO capacity gate,
      SKIP 5B (write nothing to the tracker), and say both in the digest header line —
      never fall back silently on the "last known" note above.
  0b. PROPERTY REGISTER ROSTER REFRESH — read collection://24d6a531-f4b7-4c38-87fb-3b1be4a4f1f3
      (Address column) and the Tenant DB 'Property Address' options
      (Tenant DB data source = collection://b12f4cfd-a995-4755-8341-6435ae8173b4; 8dbbaec0 is
      the DATABASE id and fails as a collection URL); diff against
      _shared\ora-own-portfolio-exclusions.json. Every owned address missing from the
      roster is added to an IN-MEMORY supplement for this run's STEP 2(e) check (treat as
      owned) and reported "ROSTER DRIFT: <address>" in R2. Do not edit the roster file.
      If the read fails, R2 FAILED and the guard runs on roster v-current only — say so.
  0c. PROVISIONAL CARRY-FORWARD — read
      C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\_state\deal-sourcing-provisional-carryforward.json
      (outside every git checkout on purpose — a state file in ~/.claude would show up as
      unowned WIP in dirty-tree triage)
      (absent on first run = empty list; that is not a failure). Each entry
      {id, market, descriptor, source_url, first_seen, attempts, last_attempt, reason} is
      queued for STEP 1B-B detail resolution this run.
  0c-2. LOCAL QUEUE (v2.23) — Deal Sourcing Log rows Notion refused to create. Helper (the ONLY
      writer; never edit the CSV by hand or with another script):
        python C:/Users/Owner/.claude/scheduled-tasks/_shared/deal-sourcing-local-queue.py <command>
      State: C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\_state\deal-sourcing-local-queue.csv
      Run `absorb` (folds in any leftover deal-sourcing-pending-notion-rows_*.csv, then archives it),
      then `list --out <scratch file>` and read that file (inline output can be cut off). Keep the
      PENDING rows for STEP 4 and record the count in R3. `queue_exists: false` after absorb = an empty
      queue, not a failure. ACT ON WHAT ABSORB REPORTS before STEP 4; the
      files it read are already archived. `price_changes`: already applied; lead the digest with them as
      with any price change. `needs_review` (NOT applied; `differs` shows [stored, file]): the file is
      newer when `file_date` is after `stored_date`, or on the same date unless its ask differs and
      `file_ask_already_in_history` is true. Newer: `upsert` those values with today's `Date Seen`,
      or, when the row has a `page_id`, update that Notion page. Not newer: leave the stored values.
      `unplaced` (no SF, several stored rows at that address): find its SF and `upsert` it, else name
      it in §7c. `skipped` and `archive_failed` files: name each in §7c. Exit 2 or 3 = LOCAL QUEUE UNAVAILABLE: say so in
      R3 and in the digest's first line, and dedupe on Notion alone; refused rows then follow the
      last paragraph of LOCAL QUEUE in STEP 5.
  0d. MONTGOMERY COUNTY MD — run it on the first Maryland half of each calendar month: Maryland is in this run's half
      (STEP 0e) and `montgomery` in the half-state file is not the current YYYY-MM (missing = run it). Decide
      here, record the decision in §7d; this is cadence by design, not a gap.
  0e. WHICH HALF (v2.20) — by position in the target-markets.json `clusters` array:
        HALF A = positions 1, 3, 5, ... (today: Columbus, Indianapolis, Cincinnati, Grand
        Rapids, Des Moines, Chicago–Greater Cook County).
        HALF B = positions 2, 4, 6, ... (today: Kansas City, Maryland, Madison, Richmond,
        Louisville).
      The array decides; the names are a convenience and a new cluster joins by position.
      State file (outside every git checkout):
      C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\_state\deal-sourcing-half-state.json
      = {"A": "<YYYY-MM-DD of last COMPLETED run>", "B": "<same>", "recent": ["<half>", ...],
         "montgomery": "<YYYY-MM last scanned>"}
      (`recent` = halves STARTED, newest last, keep 4). In this order:
        1. If A or B already equals the run date, a scan completed today: stop, send nothing,
           end with "scan already completed today - normal skip".
        2. If the last two `recent` entries are the same half, run the OTHER half, so a half
           that keeps failing can never starve the other.
        3. Otherwise run the half with the OLDER date. No date counts as oldest; both missing,
           tied, or an unreadable file = A.
      Never choose by weekday. Append the chosen half to `recent` as soon as it is chosen.
      Say in the first line of the digest which half ran and the date the other last completed.
      LOOKBACK for STEP 1 = days since this half last completed + 1 (minimum 8, maximum 30; 30
      when the file has no date for it). Montgomery County MD: see 0d. R5b's rotation is independent of the halves.

STEP 1 — PULL NEW LISTINGS (lookback per STEP 0e)
SCOUT DISPATCH (v2.20): ONE text-only agent per cluster in this run's half, all dispatched
together, subagent_type general-purpose, model pinned `sonnet`, each brief naming its one
cluster, its lookback, its REQUIRED brokerages and the guardrail and ledger rules below. WAIT
for every scout to return before STEP 1B. A scout that errors, returns no ledger or returns
no data is re-dispatched ONCE; if it fails again, work that cluster's text sources yourself.
For each cluster in this run's half (STEP 0e), web-search for newly listed industrial/flex product:
- Query patterns: "[metro] industrial property for sale [current month/year]",
  "[metro] flex warehouse listing", "[metro] industrial investment offering
  memorandum new".
- SOURCE STRATEGY — Crexi & LoopNet listing-DETAIL pages block automated fetch
  (HTTP 403); do NOT rely on plain WebFetch against them. Work the sources in this
  priority order, and capture a working public URL for every listing:
  1) Fetch-accessible aggregators that return clean detail pages — commercialsearch.com
     and commercialcafe.com (Yardi network), plus the Crexi PUBLIC MARKETPLACE index
     read via Claude-in-Chrome (logged out). These carry the same inventory and are the
     PRIMARY machine-readable source. (Confirm each slug actually loads a detail page —
     a dead CommercialSearch slug silently serves the city "for lease" index instead.)
  2) Broker-direct listing pages — many are JS-rendered; if WebFetch returns empty,
     read them via Claude-in-Chrome. Dominant local brokerages per cluster:
     Columbus — NAI Ohio Equities, Colliers Columbus, Equity Inc; Cincinnati — JLL,
     Colliers (Jeff Kroger team), Square Foot Commercial, Cushman Cincinnati;
     KC — Block & Co, Newmark Zimmer, AREA RE; Indianapolis — Bradley Co, Colliers
     Indy, Lee & Associates; Madison — Oakbrook, Founders 3, Colliers WI;
     Maryland — MacKenzie, St. John Properties resales, NAI KLNB; Grand Rapids —
     Colliers West MI, NAI Wisinski; Richmond — Porter Realty, Colliers Richmond,
     Cushman Thalhimer; Des Moines — CBRE Hubbell, R&R Realty, NAI Iowa;
     Louisville — Cushman & Wakefield | Commercial Kentucky
     (commercialkentucky.com, VERIFIED), CBRE Louisville. LOUISVILLE HAS A
     SOURCE THE OTHER NINE DO NOT: **KCREA (kcrea.com)**, the Kentucky
     Commercial Real Estate Alliance — a regional MLS-style listing platform
     with dedicated Louisville industrial for-sale pages. Try it alongside the
     Yardi network; it may carry inventory the national aggregators miss.
     Additional local Louisville brokerages are NOT yet verified — surface
     whichever firms appear as listing brokers on the first run and record
     them here rather than guessing at names.
     Chicago–Greater Cook County (v2.15) — NO brokerage is verified yet. Work the
     Yardi network + Crexi/LoopNet for Cook County (City of Chicago and suburban
     Cook submarkets: North/Northwest, West, Near South Cook, Southwest/I-55), then
     record whichever firms appear as listing brokers in the digest (§7d) so they
     can be verified and added here. Never guess firm names.
  3) Crexi / LoopNet gated detail pages — open ONLY the logged-out public version via
     Claude-in-Chrome when no aggregator/broker page is available. NEVER log in, NEVER
     bypass a paywall or CAPTCHA. If still inaccessible, note it and move on.
- SUBAGENT DISPATCH GUARDRAIL (validated 2026-07-07 — see memory
  feedback_subagent_anti_delegation.md): if this step is executed by fanning work
  out to per-cluster subagents (e.g. via the Agent tool, one dispatch per market),
  every dispatch prompt MUST explicitly forbid the subagent from calling
  Agent/Task/Workflow itself, and MUST state that its final message has to be the
  actual findings, never a status/progress update. Without this line, roughly
  half of Tools:* subagents given this "scout multiple sources across many
  submarkets" framing will reflexively recurse into a child call and return a
  placeholder narration instead of data — confirmed on the 2026-07-07 restore run
  (4/9 first-pass agents recursed, each burning ~65K tokens for zero usable
  output; 0/7 recursed once the guardrail clause was added, all returning real
  verified data). Sanity check: a per-market agent that returns in under ~5 tool
  calls almost certainly delegated rather than worked — re-dispatch with the
  guardrail before trusting a thin or empty result.
- [v2.8: the Claude-in-Chrome references in the SOURCE STRATEGY ladder above and the
  "grant the dispatch browser-pane access" option below are SUPERSEDED by the v2.8
  RESOLUTION that follows and by STEP 1B — every browser read is done by the orchestrator
  in the browser pane (mcp__Claude_Browser__*), never by a scout.]
- BROWSER-TOOL REQUIREMENT (added 2026-09-05; remedy superseded by v2.8): a per-market dispatch given ONLY
  WebSearch/WebFetch cannot read JS-rendered broker-direct inventory pages — WebFetch
  returns an empty page or a nav shell for these, which reads as "no crawlable
  inventory" when the page may in fact carry live listings. Confirmed unreachable this
  way on 2026-09-05: NAI Wisinski, Colliers West MI, Cushman & Wakefield | Thalhimer,
  NAI Iowa, Hubbell Realty, R&R Realty, and Commercial Kentucky's own listing pages.
  Before reporting a brokerage as having "no crawlable for-sale inventory," either grant
  the dispatch browser-pane / Claude-in-Chrome tool access and have it actually load the
  page, or say explicitly in the run notes that only a text-only pass was attempted —
  do not let a text-only null read as a confirmed empty inventory.
  v2.8 RESOLUTION: scouts stay text-only (WebSearch/WebFetch) and run in parallel; every
  browser-dependent source is read by the ORCHESTRATOR in STEP 1B, sequentially. Do NOT
  give per-market subagents the browser pane — it is one shared pane, and parallel agents
  driving it clobber each other's navigation. Each scout's final message MUST include a
  SOURCE LEDGER: one line per source it tried → {loaded + N listings | loaded, 0 listings
  | empty/JS shell | 403 | not tried}. Every "empty/JS shell" and "403" line becomes a
  STEP 1B work item. A scout that returns no ledger is re-dispatched (like the <5-tool-call
  delegation check above).

- SOURCE COVERAGE CONTRACT (v2.8). A market is COVERED only when all three families
  below have a receipt (loaded with listings, verified-loaded-empty, or a named block):
    F1 Yardi network (commercialsearch / commercialcafe) — text scout.
    F2 Crexi public marketplace + LoopNet public search — STEP 1B browser pass.
    F3 Broker-direct: AT LEAST the REQUIRED brokerages below — text scout first, STEP 1B
       browser if the text pass returned empty/JS shell.
  REQUIRED broker-direct per market (the rest of the list above is best-effort):
    Columbus — NAI Ohio Equities, Colliers Columbus · Cincinnati — Colliers (Kroger team),
    Cushman Cincinnati · KANSAS CITY — BLOCK & CO AND NEWMARK ZIMMER, BOTH REQUIRED
    (2026-09-23 run covered KC from CommercialSearch/CommercialCafe only) · Indianapolis —
    Bradley Co, Colliers Indy · Madison — Oakbrook, Colliers WI · Maryland — MacKenzie,
    NAI KLNB · Grand Rapids — NAI Wisinski, Colliers West MI · Richmond — Cushman
    Thalhimer, Porter Realty · Des Moines — CBRE Hubbell, NAI Iowa · Louisville —
    Commercial Kentucky, KCREA · Chicago–Greater Cook County — NONE VERIFIED YET (v2.15):
    its F3 cell reads `no verified broker — listing brokers seen: <names>` until firms
    are verified and added here; that is a stated gap in §7c, not a silent one.
  Record the per-market × per-family result in the digest's §7b SOURCE COVERAGE MATRIX.
  A family with no receipt for a market is a TRUE GAP (§7c) naming the market and family.
  CELL SEMANTICS (one rule, used by the contract AND §7c): `N listings` and `0 (verified
  loaded)` are COVERED. `blocked` (403 / Access Denied / bot-check) is a GAP-EXTERNAL —
  listed in §7c under its own sub-heading, because nothing the run can legitimately do
  fixes it. `JS shell — not read`, `pane throttled` and `not tried` are GAP-RUN — the run
  fell short, and they lead §7c. Note: the 2026-09-19 "Crexi 403s" finding was for PLAIN
  FETCH; the logged-out browser pane loaded Crexi search on 2026-09-23 (STEP 1B-A).
- SUBMARKET COVERAGE (do NOT skip): the KS side of Kansas City (Lenexa, Olathe, Shawnee, Overland
  Park) and Maryland's Howard County (Columbia, Jessup, Elkridge) + Anne Arundel/Hanover.
  Run these explicitly through the step-1 aggregators / Claude-in-Chrome, not just
  Crexi/LoopNet. If a submarket genuinely yields no verifiable for-sale listing, state
  that in the email's coverage-gaps note rather than omitting it silently.
- ADDED 2026-09-05 (coverage-gap fix, no scoring weight changed): Baltimore's Curtis Bay,
  Dundalk, and Rosedale, plus Glen Burnie MD, need the SAME explicit per-submarket query
  treatment as Howard County above. On the 2026-09-05 run a generic "Baltimore" sweep
  returned only aggregate counts for these four, no addressable street listings — a bare
  metro-level query does not reliably surface individual addresses for them. Query each
  by name; if a filtered Crexi/LoopNet browser-pane pull (not just WebSearch/WebFetch) is
  still needed to get addressable results, do it rather than reporting an aggregate-only
  null as a coverage gap.
- ADDED 2026-09-05: Indianapolis's Whiteland and Beech Grove submarkets need their OWN
  query, not folded into a combined Noblesville search. On the 2026-09-05 run they were
  bundled into one Noblesville-area query and came back under-covered — neither returned
  a distinct result. Search each by name.
- MONTGOMERY COUNTY MD — MONTHLY, NOT WEEKLY (downgraded 2026-07-14). A full
  fetch-verified pass found ZERO in-box industrial for-sale inventory county-wide:
  both Yardi platforms return no industrial-for-sale listings for Rockville,
  Gaithersburg, or Germantown, and the only priced comps nearby (Frederick, Beltsville)
  landed 57-74% ABOVE the basis floor. The county is expensive, thin, and office/lab
  skewed — the inventory structurally is not there at ORA's price point. Run it on the
  first Maryland half of each month only (STEP 0d). The better route into this geography is
  `county-parcel-screen` against Montgomery County assessor data (off-market), not
  repeated on-market scanning. One open human thread: a CBRE "Rockville Flex
  Properties" offering (5706-5712 Frederick Ave + 12300 Washington Ave, 53,365 SF,
  short WALT, seller financing) is the most buy-box-shaped signal there, but it is
  behind a CBRE deal-room login and CANNOT be reached by any automated pass — it needs
  a broker call, not another scan.
- MADISON WI — thin, but NOT near-empty. The old "~4 citywide" anchor (2026-07-14) is
  SUPERSEDED: the 2026-10-05 scan counted ~15-18 distinct industrial-for-sale addresses
  across all sources, ~5 of them in the buy box. A nil is possible but should be
  surprising — a Madison nil means check that F1/F2/F3 were all actually read. Do not
  stretch office or retail product into "flex" to fill the table.
- Also capture RE-LISTS and PRICE CUTS on properties already in the Deal Sourcing
  Log or previously ranked — both are motivation signals; note prior price and delta.
- Respect site terms: public pages and web-search results only. Never log in, never
  bypass paywalls or CAPTCHAs.
- Record for each candidate: address, metro/submarket, SF, asking price, $/SF,
  year built, occupancy/tenancy, clear height, parking, power (if stated),
  CONSTRUCTION TYPE (masonry / brick / block / tilt-up / precast / PEMB-metal /
  hybrid — see the Construction & envelope score in Step 3B), broker + firm,
  listing URL, date first seen, and LISTING-DATE BASIS (v2.8, below).

  *** LISTING-DATE BASIS — MANDATORY (v2.8, 2026-09-23) ***
  The 2026-09-23 run's dates were mostly platform "updated" stamps, so re-list vs refresh
  could not be told apart. For every candidate record exactly one basis, strongest first:
    LISTED <date>   — the page shows a listed / "on market since" / "date listed" date.
    DOM <n>         — the page shows days-on-market (Crexi and LoopNet usually do; derive
                      listed = run date − n and record both). This is why STEP 1B reads the
                      Crexi/LoopNet copy of a listing even when the Yardi copy was found.
    UPDATED-ONLY <date> — only a "last updated"/"refreshed" stamp (typical on
                      CommercialSearch/CommercialCafe). NEVER treat this as a listing date.
    NONE            — nothing shown. ORA's own `First Sighted` is then the only anchor.
  Write it into Notes / Flags as `DATE-BASIS: <basis>` (no new Notion property — the scan
  must not mutate the DB schema unattended). When two sources disagree, keep the EARLIEST
  listed date and name both. The re-list decision rule that uses this is in STEP 4.

  *** LISTING-AGENT CAPTURE — MANDATORY (v2.7, 2026-09-19, Gabriel-directed) ***
  Capture the LISTING AGENT(S) for every candidate: full name, firm, and email/phone
  ONLY where actually shown. This is the fix for the 545/310 (56.9%) broker-name gap.
  A PLATFORM IS NOT A BROKER. Never write "Crexi", "LoopNet", "CommercialSearch",
  "CommercialCafe", "Revere", "CoStar", "PropertyShark" or any other platform name into
  a broker field — those belong in the Deal Sourcing Log's own `Source` select, not in
  `Broker / Contact`. Never guess a name, never construct or infer an email address from
  a firm's domain pattern, and never carry an agent name over from a different listing.
  SOURCE ORDER (measured 2026-09-19 against real current Columbus OH and Indianapolis IN
  industrial listings — write around what actually works, per the v2.4 lesson):
  1) commercialsearch.com / commercialcafe.com listing DETAIL pages — WORKS. 5 of 5
     detail pages returned a clean agent name + firm via plain WebFetch (Dan Sheeran Jr.
     / NAI Ohio Equities · Michael J. Semon / NAI Ohio Equities · Matthew Ferguson /
     Premier Commercial | TCN Worldwide · Annie Scott / Annie Scott Realty Group). This
     is the PRIMARY source and it is the same Yardi-network ladder Step 1 already uses.
     THE DETAIL PAGE IS REQUIRED: the city SEARCH-RESULT pages show address/price/SF and
     NO agent at all, so a search-card scrape yields nothing. Get the detail-page slug
     from the index, then fetch it.
  2) Brokerage's OWN site — BEST-EFFORT FALLBACK ONLY, not the preferred source. Measured
     worse than the aggregators: drk-realty.com's listings page returned no listings at
     all to WebFetch, and ohioequities.com is query-param/JS-driven and yielded only the
     firm switchboard number, no agent. Try it (browser pane if WebFetch is empty, per
     the BROWSER-TOOL REQUIREMENT above) but do not spend a run's budget here.
  3) Crexi / LoopNet — DO NOT COUNT ON THESE. Both 403 on BOTH the search index and the
     listing detail page to automated fetch (re-confirmed 2026-09-19). EXCEPTION (v2.21): a
     Crexi detail page opened in the browser pane shows the broker (STEP 1B-A). A blocked
     aggregator is `AGENT NOT CAPTURED`, reason `aggregator blocked` — it is NEVER a
     reason to guess, and NEVER a reason to attempt a login, a paywall bypass or a
     CAPTCHA (see the standing rule above).
  EMAIL AND PHONE ARE USUALLY UNOBTAINABLE — THIS IS EXPECTED, NOT A FAILURE. Every
  aggregator detail page tested gates contact behind a "Contact Broker" form; 0 of 5
  published an agent email or direct phone. Capture them when a page genuinely shows
  them (brokerage sites sometimes do) and leave them blank otherwise. Do NOT hold up a
  listing waiting for contact details.
  FALLBACK ORDER when the agent cannot be resolved: (i) named individual agent + firm —
  best; (ii) firm only, with the agent as `AGENT NOT CAPTURED` — acceptable, record the
  firm; (iii) neither — write the literal string `AGENT NOT CAPTURED` and record the
  REASON in Notes / Flags (`aggregator blocked` · `detail page not loaded` · `no agent
  shown on page` · `listing came from an OM/broker email with no agent named`).
  BROKER CAPTURE NEVER BLOCKS A LISTING WRITE. A candidate whose agent cannot be
  captured is still logged, still gated, still scored and still written to Notion
  exactly as it would otherwise be — `AGENT NOT CAPTURED` is a data state, not an error
  and not a filter. Never drop, defer or fail a listing over a missing broker.

  *** HOW TO ACTUALLY DETERMINE CONSTRUCTION TYPE (added 2026-08-04 — the previous
  instruction was just "LOOK: listing photos usually settle it in seconds", and on the
  2026-08-04 run ALL NINE market agents reported it as impossible and returned UNKNOWN
  for every candidate. UNKNOWN scores the same as PEMB (2/5), so that silently
  suppressed ~3 points on essentially the whole scan. The instruction was wrong, not
  the agents — WebFetch returns text only and cannot see images. Use this instead: ***
  *** MANDATORY, NOT DISCRETIONARY (ratified by Gabriel 2026-09-05, after the 2026-09-05
  run skipped this whole procedure "for scope reasons" with no compensating check). The
  score impact is genuinely small — ~1 in 5 candidates resolvable, up to 3 points each
  (masonry/tilt-up/precast resolving from UNKNOWN; less for hybrid, none for confirmed
  PEMB — the one measured sample, 2026-08-04, averaged 2 points across 3/3/0) — but
  the real yield is the by-products below, which listing text never discloses. Skipping
  this step is a COVERAGE GAP to name explicitly in that run's digest, exactly like a
  submarket that returned nothing — never a silent scope trade-off a run makes on its
  own. Restore it every run. ***
  *** v2.8 SPLIT (2026-09-23 — skipped again on the 2026-09-23 run, budget exhausted): ***
  - IN-RUN (receipt R7): after STEP 3A/3B assigns tiers, run steps 1-2 below for EVERY
    T1 PURSUE and T1-PENDING-PRICE row, in STEP 3C. These are the rows that trigger an
    OM request or a broker call this week; they cannot wait. Skipping one = R7 FAILED and
    a §7c gap naming the address. T1 rows are NEVER handed off.
  - HANDOFF (receipt R8): every T2 WATCH row left UNKNOWN is written with
    `Construction Type` = 'Unknown — CONFIRM' AND a populated `Listing URL` (except a
    Crexi/LoopNet-only-URL row, which stays BLANK per STEP 5), which is
    exactly the target set of `ora-sourcing-construction-verify` (runs after this scan's
    done-marker, own budget, corrects the construction score and queues the STEP 4 basis re-test). Name the handoff count
    in §7a. A handed-off row is NOT a coverage gap — EXCEPT a T2 whose only working URL is
    crexi/loopnet: that task skips those domains, so name it in §7c as "construction
    unverifiable — Crexi/LoopNet-only URL" rather than counting it as handed off.
  - BACKFILL ON TOUCH: when STEP 4 updates an EXISTING active T1/T2 row whose
    `Construction Type` is BLANK (116 such rows on 2026-09-23 — they predate the field),
    set it to 'Unknown — CONFIRM' in the same update so the row enters the backstop queue —
    EXCEPT rows carrying `PROVISIONAL-UNRESOLVED` or whose only URL is crexi/loopnet, which
    stay blank (see STEP 5).
    Do not mass-backfill untouched rows from this task.
  - MARK WHAT YOU CHECKED: every row photo-checked in-run (resolved OR verified-attempt
    UNKNOWN) gets the verify task's own token appended to Notes / Flags —
    `CONSTRUCTION-CHECKED <run date>: <type or 'UNKNOWN — <reason>'>; findings: <...>` —
    so the verify task does not redo it.
  - Step 1 of the procedure (read the listing text) still runs for EVERY candidate.
  1. Read the listing text first. A minority state it outright ("masonry", "precast
     concrete", "pre-engineered steel", "block"). Cheapest win; take it and stop.
  2. Otherwise open the listing in the BROWSER PANE (preview_start / navigate), then:
     a. FIRST resize the viewport — `resize_window` with explicit width/height
        (e.g. 1280x900). A fresh pane reports 0x0 and NOTHING renders or decodes;
        this is almost certainly what past runs experienced as "screenshot failed to
        composite". Confirm with `window.innerWidth` before trusting an empty result.
     b. Extract gallery image URLs via javascript_tool:
        document.querySelectorAll('.property-details-gallery img')
        Dedupe on the src with the ?query stripped.
     c. Download at full size with curl, appending `?width=1400`, then Read the file
        (Read renders images). Classify from wall texture: regular 8x16 coursing +
        mortar joints = BLOCK/CMU · large panels with vertical joints, often fluted =
        TILT-UP/PRECAST · ribbed/corrugated metal skin with standing-seam roof = PEMB ·
        brick = MASONRY. Interior shots are just as diagnostic as exteriors (exposed
        block walls + steel bar-joist roof reads masonry immediately).
  *** TWO TRAPS THAT WILL PRODUCE A WRONG ANSWER — BOTH HIT ON 2026-08-04: ***
  - ATTRIBUTION. CommercialSearch/CommercialCafe pages carry a "similar properties"
    carousel (`.similarproperty`, `.carousel.listings`). Its photos are OTHER
    BUILDINGS. On 4111 Founders Blvd every single image on the page belonged to the
    carousel, and the most prominent one was actually 3717 Jonlen Dr — scoring it
    would have assigned that building's construction to the wrong deal. ALWAYS scope
    the query to `.property-details-gallery` and CHECK THE `alt` ATTRIBUTE, which
    carries either the subject address or the subject listing title. If alt does not
    match the subject, DISCARD the image.
  - THE CDN KEYS ON THE GUID, NOT THE FILENAME. URLs look like
    `cdn.commercialsearch.com/images/<GUID>/<name>.jpeg`. Reusing one GUID with
    different filenames returns THE SAME IMAGE every time (verified: four "different"
    downloads came back byte-identical, same md5). Never construct these URLs — always
    take the full href per image from the DOM.
  - NOT EVERY IMAGE IS DIAGNOSTIC. Filter out aerials, site plans, location maps and
    marketing overlays — they cannot resolve wall material. The filename is the tell
    (`Zoomed In Aerial.jpg`, `Site Plan .jpg`, `Location Map.jpg`, `Cover Photo`).
    A gallery of nothing but aerials is a VERIFIED-ATTEMPT UNKNOWN, not a hit.
  EXPECTED COVERAGE — DO NOT TREAT A LOW HIT-RATE AS A BUG. Measured across 15 listings
  on 2026-08-04: **3 resolved** (7267 Park Cir Dr precast · 3717 Jonlen Dr block ·
  5740 W Minnesota St PEMB) · **4 had images but only non-diagnostic aerials/site plans**
  (1310 S West St · 4197 Reardon Rd · 8840 N Greenview Dr · 2800 Annapolis Rd) ·
  **8 had a `.property-details-gallery` containing ZERO images** (4111 Founders Blvd ·
  1621 Dana Ave · 1330 Kemper Meadow · 12033 Best Place · 1900 Benhill Ave ·
  6380 Beulah Rd · 1255 N Main St · 1255 N Winchester St · 1437 Gentry St). So roughly
  **1 in 5 candidates is resolvable from photos** — still infinitely better than the
  previous 0 in 9, but budget accordingly. For the other ~80%, the broker call remains
  the ONLY route and the Next Action must continue to say "CONFIRM CONSTRUCTION".
  A verified "no photos exist" is a real result: record UNKNOWN and note the gallery was
  empty, so the next run does not repeat the attempt. Do NOT report UNKNOWN without
  having actually run steps 1-2.
  *** THE BY-PRODUCTS OUTWEIGH THE 3 POINTS — the real reason to do this. *** Every
  resolvable listing on 2026-08-04 yielded something the listing TEXT never disclosed:
  3717 Jonlen's interiors exposed a taproom/arcade build-out that Step 2.5 zero-credits ·
  5740 W Minnesota revealed United Rentals as the in-place credit tenant AND triggered
  the PEMB basis-distortion warning · 8840 N Greenview's aerial showed a SEPARATE
  0.90-acre parcel marketed at $250,000 beside the building ask · 2800 Annapolis's aerial
  showed a narrow TRIANGULAR site pinched against an active rail line (no expansion, poor
  truck circulation) · 7267 Park Cir Dr showed a cell tower on the parcel. None of that
  appears in any listing description. Inspect the photos even when construction type is
  already settled from text — and note that the "non-diagnostic" aerials still produced
  three of those five findings.

STEP 1B — BROWSER PASS (v2.8 — ORCHESTRATOR ONLY, sequential, browser pane)
Why: the 2026-09-23 scouts were text-only, so Crexi/LoopNet were never fetched, JS-rendered
broker inventory was never read, and two provisional finds were dropped for want of a
detail page. The browser pane (mcp__Claude_Browser__*) reads all three. Run it yourself,
after the text scouts return and before gating.
SETUP: resize_window 1280x900 FIRST and confirm `window.innerWidth` > 0 (a fresh pane is
0x0 and renders nothing). If the browser tools are absent or a permission prompt blocks
them with nobody attending: R5/R5b/R6/R7 = FAILED ("no browser pane this session"), every
affected market-family goes to §7c, and the run CONTINUES text-only — never substitute
curl/WebFetch against a 403 and never look for another route around a block.
HARD LIMITS (all sub-steps): public, logged-out pages ONLY. Never log in, never create an
account, never solve or bypass a CAPTCHA / "Access Denied" / bot-check. On any block page:
stop that SITE for the rest of the run (no retry, no alternate route), record `403/blocked`
in the source ledger, move on. PACING: ≥20 s between page loads on the same domain (LoopNet
tripped "Access Denied" at ~25 loads in a few minutes on 2026-09-18 — see
ora-loopnet-listings-sync). A block on LoopNet here can also block Monday's
ora-loopnet-listings-sync, so stay well inside the pace.
  1B-A  DISCOVERY (receipt R5) — per market, in this order, within the HARD CAPS:
        · Crexi public marketplace — MEASURED 2026-12-29 (logged-out, browser pane). WORKING URL:
            https://www.crexi.com/search/industrial-properties-for-sale/<city>-<st>
          Verified slugs: columbus-oh, cincinnati-oh, indianapolis-in, grand-rapids-mi,
          des-moines-ia, and cook-county-il (all of Cook County). Other metros: same pattern, not
          yet verified, so say in the source ledger whether each one loaded. Page 2 is `?page=2` (a separate
          load); 60 cards per page. Cook County showed the 'New Listings' sort by default.
          DO NOT USE https://www.crexi.com/properties?types[]=Industrial&placeIds[]=<id>: it now
          redirects to an unfiltered national page.
          READING IT: cards are virtualized, so only a few render at 1280x900. resize_window to
          1280x8000 before reading and all 60 render at once. Hydration takes 10-30 s: wait until
          cards are present, up to 30 s, before calling a page empty. Screenshots come back grey
          while the pane is hidden, so read with javascript_tool, not screenshots. Extract unique
          hrefs matching /properties/<id>/ plus the enclosing tile's innerText (walk up the parent
          chain until the text is >60 chars; cap 300 chars per card). Before using any card,
          confirm the addresses are in the metro you asked for; if they are not, the page is
          unfiltered, so discard it and never record it as that metro's result.
          SLUG FAILS (wrong-metro cards, or no cards after 30 s): try one other city slug for that
          market, then treat Crexi as having returned 0 for it, use LoopNet (next bullet) for its F2
          cell, and name the failed slug in §7c. No Half B slug is verified yet; start Maryland
          with baltimore-md. The older /properties/OH/Columbus form hung; do not use it. If a script times
          out, retry once with a shorter script, then record `pane throttled`.
          DETAIL PAGES: https://www.crexi.com/properties/<id> loads logged out in the pane and
          gives days on market, clear height, docks, acreage, broker and photos. Anchor the text
          extraction on 'Listed by'; 'Lease Data' is missing on some pages.
          Set the viewport back to 1280x900 after the last Crexi page.
        · LoopNet public search — only where Crexi was blocked or returned 0 for the metro
          (protects Monday's ora-loopnet-listings-sync from an Access-Denied block).
        · SECONDARY MARKETPLACES (v2.19; receipt R5b; OWN CAP ≤ 6 loads per site, outside the
          30-load R5 cap; see BUDGET). Two broker-fed public marketplaces whose inventory only partly overlaps
          Crexi/LoopNet. Both MEASURED 2026-12-03 (logged-out, browser): each loads without a
          login and shows for-sale industrial cards.
            - Moody's CRE Marketplace (former Catylist exchange; listings come from brokers on
              the Moody's/Catylist platform): https://www.moodyscre.com/marketplace — it
              redirects to /marketplace/search/map@<lat>,<lng>,<zoom>/. Load the metro already
              filtered (measured 2026-12-29) by putting this path on www.moodyscre.com:
              /marketplace/search/map@<lat>,<lng>,10/?bounds=<maxLat>,<maxLng>,<minLat>,<minLng>&listedStatus=AVAILABLE_SALE&spaceCategories=INDUSTRIAL
              then read cards (property type, address, SF, price).
            - Brevitas: https://brevitas.com/search — set the location box to "<City>, <ST>"
              and pick the first suggestion (a hand-built city path such as
              /indianapolis-in/industrial-for-sale returns 404 — measured), then filter Sale
              and Industrial.
          SIGNED-OUT CHECK: before reading a site, confirm the page shows no signed-in session
          (no account avatar, "My account" or "Log out" menu). If it does, stop that site for
          the run and name it in §7c; never sign out on the user's behalf.
          ROTATION: clusters in target-markets.json order, as many per site as its 6 loads
          allow. Opening a site and setting its filters takes about 4 loads and each further
          cluster about 2, so expect 2 clusters per site per run and every cluster about every
          six weeks. STATE FILE (read before the first R5b load, written at the end of the R5b
          pass; outside every git checkout, like the STEP 0c file):
          C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\_state\deal-sourcing-r5b-rotation.json
          = {"<site>": {"next": "<cluster>", "finds": [<new finds per run, newest last, at
          most 8>]}}. Absent or unreadable = start at the first cluster with an empty history
          (say so in the R5b receipt; not a failure). After the pass set `next` to the first
          cluster not reached (after the last cluster, wrap to the first) and append this
          run's new-find count, only for a site that actually loaded this run; a site that was
          blocked, signed in or never opened (no browser pane) keeps its history unchanged. When a site's `finds` holds
          8 counts that are all 0, report `R5b RETIRE CANDIDATE: <site>` in §7c; retiring it is
          a spec edit for Gabriel, never done by the run. Same HARD LIMITS and ≥20 s pacing as above; a block page stops
          that site for the run. Ledger line per site: clusters loaded · cards read · new finds ·
          `next=<cluster>`. New finds join the candidate list exactly like Crexi finds; a card
          already found elsewhere is read only for DOM / listed date. Not added, by design:
          SPERRY Commercial (a brokerage franchise network whose listings syndicate to
          LoopNet/Crexi) and "RI Marketplace" (no such platform could be identified,
          2026-12-03).
        · Every REQUIRED broker-direct page from the SOURCE COVERAGE CONTRACT whose scout
          ledger line says empty/JS shell (plus any other empty/JS-shell ledger line, budget
          permitting). Record listings found; "loaded, 0 for-sale listings" is a legitimate
          verified-empty result — "never loaded" is not.
          WORKING BROKER ROUTES (measured 2026-12-29, browser pane):
            - Colliers: colliers.com/en/properties#q=<city>&numberOfResults=100&f:listingtype=[For%20Sale]&f:propertytype=[Industrial]&f:recenttransactions=[0]
            - NAI Ohio Equities: read the buildout.com inventory iframe embedded in its site.
            - Bradley: bradleyco.com/listings/#/?type=industrial&transaction=sale&view=sidebar
            - NAI Wisinski: read its carwm.resimplifi.com embed. carwm.com listing detail pages
              also load with plain WebFetch.
        New finds here join the candidate list exactly like scout finds (same Step 1 record,
        same agent capture, same DATE-BASIS). For a candidate already found via Yardi, read
        its Crexi/LoopNet card only to get DOM / listed date — do not duplicate it.
  1B-B  PROVISIONAL RESOLUTION (receipt R6) — for every PROVISIONAL candidate (index-only,
        snippet-only, or unaddressed) from this run's scouts AND every carry-forward entry
        loaded in STEP 0c: try to load a DETAIL page (search the platform/broker site by
        the descriptor — e.g. "50,000 SF industrial West Chester OH" — in the pane).
          · Resolved (detail page loaded) → normal candidate; drop PROVISIONAL.
          · ADDRESSED but unresolved → it IS LOGGED to Notion (STEP 5) flagged with the exact
            token `PROVISIONAL-UNRESOLVED` in Notes / Flags (ora-sourcing-construction-verify
            excludes rows on that exact token — keep the spelling),
            Verdict capped at T2 WATCH (the standing "PROVISIONAL cannot be T1" rule), Next
            Action "VERIFY LISTING — detail page not loadable <run date>". It is NEVER
            silently left out (2026-09-23: 1211 Cox Ave, Erlanger KY was dropped this way).
            It still runs STEP 2(e) own-portfolio guard first. TWO FIELDS STAY BLANK on a
            PROVISIONAL row, deliberately:
              - `Ask at First Sighting` — an index-page figure must never become the
                write-once baseline (index rows understated one KC price by $125K in July;
                baking that in fires a phantom CUT/RAISED later). Put the index ask in
                `Asking Price` with "PROVISIONAL ASK" in Notes; write `Ask at First
                Sighting` on the run that first VERIFIES the ask (this is not the
                "overwrite" case — the field was empty).
              - `Construction Type` — leave BLANK, not 'Unknown — CONFIRM'. The verify task
                would otherwise load the index URL, find no gallery, stamp
                CONSTRUCTION-CHECKED and drop the row from its queue for good. Set it to
                'Unknown — CONFIRM' on the run that resolves the detail page.
          · UNADDRESSED and unresolved → cannot become a Notion row (no dedupe key). Keep it
            in the carry-forward file (STEP 0c path) with attempts+1; after 3 failed
            attempts drop it and name it once in §7c as "abandoned after 3 runs".
        Write the carry-forward file at the end of the run (receipt R13): the surviving
        unaddressed entries only. This is a local JSON state file — no Notion write. On a
        later run, a resolved PROVISIONAL row is updated in place (STEP 4 match): replace the
        `PROVISIONAL-UNRESOLVED` token with `PROVISIONAL-RESOLVED <run date>` (the verify task
        then picks the row up), write the verified ask to `Asking Price` AND the (still-empty)
        `Ask at First Sighting`, set `Construction Type` = 'Unknown — CONFIRM' unless resolved
        (or leave it BLANK if the only working URL is Crexi/LoopNet, per STEP 5).
  (Construction photos for T1-bound rows are NOT part of this pass — they need tiers, so
  they run later as STEP 3C, after TIER ASSIGNMENT. Do not attempt them here.)

STEP 2 — ELIGIBILITY GATE
Keep a candidate only if: (a) industrial/flex/office-warehouse product, per STEP 2.0; (b) in a
target cluster; (c) within or plausibly within 10-80K SF and $1-10M — PORTFOLIO PATH (v2.11,
Amendment H): buildings sold together as one deal pass (c) up to $15M total, with no
per-building price band. For a portfolio the SF test is PER BUILDING, never on the portfolio
total, and the 10-80K LOG band does not apply to its buildings (v2.12). A portfolio >5
buildings, >$15M, or containing a building that fails ANY per-building test (acquisition-
underwriting Amendment H (i) — the single-asset gates and floors per building: (a)/(b)/(d)/
STEP 2.0 product or use, >=50,000 SF, a failed or <12 ft physical floor per STEP 3A, an
instant disqualifier) is KEPT, never dropped here, and carries the token `PORTFOLIO-FLAG: <cause>` in Notes / Flags (v2.12 —
deliberately NOT "GATE-FLAGGED", which in this file means Verdict PASS for clear <12 ft; see
TIER ASSIGNMENT). For a portfolio, (a), (d) and STEP 2.0 are applied PER BUILDING: one failing
building (e.g. a RETAIL/OFFICE use under STEP 2.0) makes the whole portfolio a PORTFOLIO-FLAG,
NOT a fail of (a)/(d) and NOT the STEP 2.0 PASS/RE-ROUTE — only Gabriel carves a building out;
(d) no instant disqualifier; (e) NOT ORA's OWN PORTFOLIO (v2.6 — see below; runs FIRST, before
a-d; for a portfolio, PER BUILDING ADDRESS — v2.12).
Log filtered items with one-line reasons in the run notes; do not
write them to Notion.
EXCEPTION (v2.9): a candidate failing (a) or (d) solely on a STEP 2.0 RETAIL/OFFICE/'Other' use IS written
to Notion as Verdict PASS with the RE-ROUTE Next Action; a MIXED/CONFLICTING/[UNVERIFIED]
use passes (a) and is capped per STEP 2.0. NOT for a portfolio (v2.12): a failing building
there is a PORTFOLIO-FLAG cause, never this PASS/RE-ROUTE.

*** (e) OWN-PORTFOLIO GUARD (v2.6, 2026-09-18, Gabriel-directed after a real incident) ***
On 2026-09-05 this scan logged ORA's OWN Cushman & Wakefield listing — "2000-2026 Zettler
Road Complex, Columbus OH" — as a new lead: T1 PURSUE, score 71, Next Action "REQUEST
PRICE" from our own listing broker. The address range never string-matched any owned
address (2000-2002 / 2018 / 2022 Zettler) and NO step checked ownership. A scan that
tells us to call our own broker for our own price is not a sourcing tool.
For EVERY candidate, before any scoring or Notion read/write:
  python "C:\Users\Owner\.claude\scheduled-tasks\_shared\own_portfolio_guard.py" "<full listing address as titled>" --broker "<listing broker firm + names>"
  - exit 2 / OWN-PORTFOLIO → DROP. Never score it, never write it to the Deal Sourcing Log
    or Pipeline Tracker. Put one line in the digest under "OWN ASSETS SEEN ON MARKET"
    (address, platform, ask if shown, days on market) — that is disposition intel for
    Gabriel, not a lead.
  - exit 3 / BROKER-FLAG → the listing broker is one ORA has engaged on its own assets.
    Not a drop by itself; verify the address against the roster by hand and state the
    check in Notes / Flags before logging.
  - exit 0 / CLEAR → continue to (a)-(d).
  PORTFOLIO (v2.12): a portfolio title rarely lists every building, so run the guard ONCE PER
  BUILDING ADDRESS (from the OM, flyer or listing detail), not on the title alone. Any building
  exit 2 → treat the portfolio as containing an own asset: do NOT score or log it as a lead;
  put it under "OWN ASSETS SEEN ON MARKET" naming the owned building(s). If the per-building
  addresses cannot be obtained, write `PORTFOLIO-FLAG: building addresses unverified — own-
  portfolio guard ran on title only` and state it in digest (4a).
  The matcher is RANGE-AWARE (a "2000-2026" listing hits owned 2018) and normalizes
  suffixes/directionals. Roster: _shared\ora-own-portfolio-exclusions.json (v1.0).
  ROSTER REFRESH each run (v2.8: EXECUTED IN STEP 0b, before scouting — use its in-memory
  supplement here; do not re-read): read the Notion Property Register
  (collection://24d6a531-f4b7-4c38-87fb-3b1be4a4f1f3) Address column and the Tenant DB
  'Property Address' options; any owned address missing from the roster → treat as owned
  for this run and report "ROSTER DRIFT: <address>" in the run notes (do not edit the
  roster file unattended). Known gap: the Sepich Portfolio is one aggregate Register row
  with no addresses — the roster covers only the Sepich buildings named elsewhere.
  If the guard script cannot run (python missing, file absent), FAIL CLOSED for Columbus
  OH candidates on streets that appear in the roster, and say so in the digest.
Unpriced listings in-cluster and on-product PASS the gate (a)-(d) (price discovery is a
next action, not a disqualifier) — but never (e): an unpriced own asset is still ours.

STEP 2.0 — ASSET-CLASS / USE-CODE CHECK (v2.9; runs BEFORE any score; DECIDES PRODUCT)
Product is a FACT to source, not a reading of listing prose. For every candidate record
`USE-CODE: <value> | <source>` in Notes / Flags from, strongest first: (1) the county
assessor/auditor land-use or property-class code (listing-enrichment-gate step 5 sources);
(2) the listing platform's structured "Property Type" field; (3) listing text — tagged
[UNVERIFIED]. Outcomes:
  - INDUSTRIAL/FLEX verified (1) or (2) → proceed; Product scores normally.
  - RETAIL, OFFICE, or Notion Asset Type 'Other' → Verdict PASS, Next Action
    "RE-ROUTE: ALT-ASSET-TRACK (acquisition-underwriting Stage 0 Gate 6 / 2.9)". Never T1/T2.
    PORTFOLIO EXCEPTION (v2.12): when the RETAIL/OFFICE/'Other' building is one building of a
    portfolio, this outcome does NOT apply — record that building's USE-CODE, add
    `PORTFOLIO-FLAG: <address> USE-CODE <value>`, and tier the portfolio per TIER ASSIGNMENT.
    Origin: 13500 E 40 Hwy (Gordmans anchor, scored Product 15 with Asset Type 'Other');
    2401-2501 International Ln (office, logged T1 as Multi-Tenant Industrial).
  - MIXED or CONFLICTING (listing says industrial, code says retail/office/commercial) →
    Product scores 8 (not 15); max tier T2 WATCH until a human resolves it.
  - [UNVERIFIED] only (listing text, no code or structured field) → Product 8 provisional;
    T1-PENDING-VERIFY at best (STEP 3D resolves it).
Never write Asset Type 'Other' on a row whose Verdict is T1 PURSUE — that combination is
self-contradictory and is a bug.

STEP 2.5 — FUNCTIONAL SF NORMALIZATION (do this BEFORE any $/SF is computed)
Compute $/SF on FUNCTIONAL SF, not marketed SF. Marketed SF routinely includes
space that earns 0% credit under ORA doctrine, and a $/SF built on inflated SF
produces a basis figure that is simply false.
- Multi-story / upper floors / mezzanine on slab: 0% credit unless INDEPENDENTLY
  functional (own loading, own access, usable clear height). Default to 0% credit.
- Heavy office component: count it, but flag the office ratio — a 50%-office
  "10,000 SF industrial" building has 5,000 SF of industrial basis.
- Special-purpose improvements (cold storage, clean room, distillery/brewery
  process build-out, lab): assume a generic shallow-bay tenant pays nothing for
  them. Underwrite at zero or salvage and re-test basis on the remainder.
WORKED EXAMPLE (2026-07-14, why this step exists): 1275 Budd St, Cincinnati listed
at $1.1M / 61,932 SF = a headline $17.76/SF, which scored as the deepest basis
discount in the entire scan. It is a FOUR-STORY 1895 warehouse. Functional
ground-floor SF is ~15,500, so the true basis is ~$71/SF — four times the headline.
The nominal figure would have pushed a freight-elevator conversion play into Tier 1.
ALWAYS state both figures: "marketed $X/SF; functional $Y/SF (basis test uses $Y)."

STEP 3A — HARD-FLOOR GATE (runs BEFORE scoring; DECIDES THE TIER)
THE SCORE IS NOT THE GATE. THE FLOOR IS THE GATE. This is the single most important
rule in this task. On 2026-07-14 the old score-first design produced 29 Tier-1s out of
43 candidates — a ranking signal so diluted it was useless — because deals that FAILED
the basis hard floor were still scoring 62-78 and landing in the pursue band. Tier is
now assigned by the gate; the score only RANKS candidates within a gate outcome.

*** THE DENOMINATOR IS RCT v03. THERE IS ONLY ONE. IF YOU FIND A SECOND, IT IS A BUG. ***
The ratified RCT is defined by the `acquisition-underwriting` skill, and since v2.17 its
FIGURES come from ONE place only: the private RCT file named in "RCT LOAD" below (the same
file acquisition-underwriting and the oxford-command-center engine read). Never take a
figure or a ramp % from the text of acquisition-underwriting or any other skill, even when
the private file is unavailable — that is the fail-closed case, not a fallback. Do NOT screen off
target-markets.json — its operative benchmark was RETIRED 2026-07-14. Do NOT use the
old $140/$170/$150/$130 constants, the retired C&W-hard figures, or RCT v02.

BASIS TEST (ratified by Gabriel 2026-07-14):
  basis $/SF = (price x 1.02 closing) / FUNCTIONAL SF     <- Step 2.5 SF, not marketed SF
  CLEARS if  basis $/SF  <=  ADJUSTED LOW x (1 - vintage floor)
  ADJUSTED LOW (v2.22) = 0.90 x (market `.point` x construction multiplier). The multiplier comes from
  the private RCT file's `constructionMultipliers` block. KEY BY TYPE:
    tilt-up or precast concrete ........................... `tilt-precast`
    block / CMU, or "masonry" with no brick stated or seen . `cmu`
    brick, brick-on-block or brick veneer, stated or seen .. `brick`
    block wainscot + metal panel on a metal frame .......... `hybrid`
    metal building / steel frame + metal panel ............. `pemb` at its SF band
    UNKNOWN ................................................ `pemb` at its SF band, never above
                                                             `unknownCap`; tag `[DATA-GAP: construction type]`
    Masonry walls with a metal roof are `cmu`, NOT `hybrid` (STEP 3B's 3-point "hybrid" is a score
    label only). Any other mix: weight the multipliers by facade share; share not known = the lowest
    multiplier among its parts. A stored 'Masonry / Brick' is `brick` only if the row says brick.
    A stored 'Hybrid (masonry + metal)' takes its key from the wall findings on the row, by the lines
    above (masonry walls + metal roof = `cmu`); no wall findings = the lowest multiplier among its parts.
  BAND SF = the lower of the listing's building SF and the county SF, per building (the one known if
  only one is). Under 20,000 = `under20k`; 20,000 to under 40,000 = `under40k`; 40,000 to 50,000 =
  `upTo50k`; above 50,000 = `above50k`, tagged `[EST: outside band]`. The basis $/SF itself still
  divides by FUNCTIONAL SF.
  Listing wording may set the type here (a photo or county field is stronger); state type, source and
  multiplier KEY on the row as `BASIS KEY: <key>` in Notes / Flags (priced or not). No RCT adders are applied at scan time. When STEP 3C, STEP 3D or STEP 4
  settles the type, re-run this test and TIER ASSIGNMENT. Every "clears at", "would clear" and "dies
  above" ask = ADJUSTED LOW x (1 - vintage floor) x FUNCTIONAL SF / 1.02.
  Wherever a basis floor test in this spec says "RCT LOW" or "LOW", read ADJUSTED LOW. The unadjusted
  `.low` is used in two places only: the STEP 3B Basis score and the "at or above replacement" clause.
  Vintage floor = the linear ramp in the private RCT file's `vintageFloor` block (oldest-
  vintage floor % at or before `oldYear`, newest-vintage floor % at or after `newYear`,
  linear between). Year built UNKNOWN -> default to `oldYear` (the oldest-vintage, highest
  floor; conservative). Flag it.

  RCT LOAD (v2.17 — run ONCE per run, before any basis test):
    Path: the environment variable ORA_RCT_TABLE_PATH if set, else
          C:\Users\Owner\.ora-private\rct\replacement-cost.json
    (private, outside every repo; the same table acquisition-underwriting and the
    oxford-command-center engine read. If ORA_RCT_TABLE_PATH is set but its file is
    missing, that is the fail-closed case — do not fall back to the default path.)
    Read: `rctVersion`; `markets[<row>].point` (the BASIS TEST input), `.low` (unadjusted tilt-up
    baseline: STEP 3B score and the "at or above replacement" clause only), `.high`, `.proxy`;
    `vintageFloor` {oldYear, oldPct, newYear, newPct}. Rows are keyed by the cluster's own
    label (e.g. "Columbus OH"); the Maryland/Delmarva leg uses the "Mid-Atlantic" row and
    Chicago–Greater Cook County uses the "Chicago Cook County IL" row.
    `constructionMultipliers` {tilt-precast, cmu, brick, hybrid, pemb {under20k, under40k, upTo50k,
    above50k}, unknownCap} (v2.22).
    Per-metro floors are computed each run: ADJUSTED LOW x (1 - floor%) at each vintage.
    State `rctVersion` and the private file's path in the digest header.
    FAIL CLOSED — if the file is missing, unreadable or unparseable, `vintageFloor` or
    `constructionMultipliers` is absent or missing any key listed above, a scanned cluster has no row,
    or any of those values or the row's `.low` or `.point` is missing or not a positive number: do NOT compute a basis verdict from memory, a prior
    digest, Notion, a cached copy, any number elsewhere in this spec, or the text of
    `acquisition-underwriting` / any other skill or repo file. Every priced candidate
    in the affected cluster(s) gets Floor Result `N/A (RCT UNAVAILABLE)`, maximum tier T2
    WATCH, never T1 PURSUE; unpriced rows stay T1-PENDING-PRICE but with no "dies above"
    ask. The digest's FIRST line reads "RCT TABLE UNAVAILABLE — BASIS GATE NOT RUN (<cause>)"
    and the same item opens QUESTIONS FOR GABRIEL. The rest of the scan (search, dedupe,
    physical floors, scoring, Notion log, broker capture) still runs.
    NEVER copy figures from that file into this spec, `_scheduled_tasks_backup/`, memory,
    the event log or any other tracked file — ~/.claude is backed up to a PUBLIC repo.

  Note the 2% closing cost: doctrine defines basis as ALL-IN (price + closing + CapEx
  + lease-up carry). At scan time we cannot know CapEx or carry, so price x 1.02 is a
  DELIBERATELY GENEROUS PROXY — the true basis is always worse. Say so on any deal
  that clears by a thin margin. (The scan previously used bare price/SF, which
  flattered every candidate.)
  LAND (v2.18, acquisition-underwriting v4.53): doctrine now credits land at MARKET against
  all-in — `all-in − MIN(market land, 60% × all-in) ≤ (1 − floor) × adjusted LOW × SF` — but only
  from >=3 executed land comps (same zoning class and submarket, <=36 months) and only once a flood
  determination clears the land. The scan has no land grid, so it credits $0 land and the gate
  above is unchanged; a land-heavy row (building coverage ≤25%) that fails basis gets
  `[DATA-GAP: land comps]` in Notes / Flags so the SCREEN can re-test it. NEVER use an assessor or
  auditor land field as the land value.

  ROW FLAGS (labels only; the figures are in the private RCT file):
    [PROXY]                   Madison, Grand Rapids (WEAKEST), Richmond, Des Moines
    [DENOMINATOR-SENSITIVE]   Chicago–Cook (in the C&W guide, NOT a proxy, but
                              acquisition-underwriting lists Chicago as always
                              DENOMINATOR-SENSITIVE — say so on any Chicago basis verdict)
  (The table is no longer mirrored here, v2.17. The private file is the only numeric
  source. If acquisition-underwriting's text shows a different version label or row set,
  still screen off the private file and report the disagreement in QUESTIONS FOR GABRIEL.)

WHY THE FLOOR IS THE PRIVATE FILE'S RAMP, NOT 25% — READ THIS BEFORE YOU "CORRECT" IT:
  The floor % and the denominator are a MATCHED PAIR. The RCT is TRUE all-in
  shallow-bay replacement cost, roughly DOUBLE the understated figure the old 25-30%
  floor was calibrated against. A 25% floor against the RCT would let a typical
  cluster's deal "clear" at a price nearly every candidate in the buy-box meets.
  A FLOOR THAT PASSES EVERYTHING IS NOT A FLOOR.
  ORA's real, revealed strategy is to buy at a deep discount to TRUE replacement cost;
  the ramp in the private file encodes it. The "25% discount" language was always an
  artifact of a wrong denominator. Use the real number in the digest (private email);
  it is a far stronger fact.
  *** METAL-BUILDING BASIS DISTORTION — READ THIS BEFORE CLEARING A PEMB ***
  The C&W benchmark measures ground-up build-to-suit DISTRIBUTION CENTERS, i.e.
  CONCRETE / TILT-UP product. A pre-engineered metal building costs materially LESS
  to build than tilt-up. So applying a tilt-up-derived replacement cost to a METAL
  building OVERSTATES its discount to replacement — the metal building looks like a
  basis bargain partly because it was cheap to build, not because it is mispriced.
  Metal is therefore flattered TWICE: cheap to build, and then credited with a
  discount measured against a more expensive form of construction.
  RULE (v2.22): the construction multiplier in the BASIS TEST corrects for this, so the old
  "SUSPECT below ~15%" margin test is retired. Every multiplier is still [EST]: say so for any
  PEMB, hybrid or unknown-type row that clears by less than ~5%, and never invent a multiplier
  that is not in the private file.
  LEASE-UP NOTE (v2.22; REPORTED, NEVER A GATE): the basis test is price x 1.02 only. When a listing is
  vacant, offered for sale or lease, or silent on occupancy, add `LEASE-UP CARRY NOT TESTED` to Notes
  / Flags and to its digest line, because SCREEN adds downtime, TI and commission to all-in and
  that alone can fail a deal that clears here.
- PHYSICAL FLOORS (v2.9 — numeric): >=200A power, >=2 stalls/1,000 SF parking, and:
    clear height  <12 ft ............ GATE-FLAGGED (AU Stage 0 Gate 4) → Verdict PASS, listed in
                                      §7d for hand override; never T1/T2 on its own
                                      (mixed clear with any bay >=16 ft: T2 — see below)
    clear height 12 to <16 ft ....... FAILED physical floor → max tier T2 WATCH
                                      (14 ft suffices only where every unit is <3,500 SF)
    site coverage >60% (building footprint ÷ land area) ... FAILED → max T2 WATCH
    truck court <60 ft AND no usable yard ................. FAILED → max T2 WATCH
  Mixed clear (e.g. "10'-28'") is tested at the MINIMUM bay unless functional SF is normalized
  to the >=16 ft bays per STEP 2.5. MIXED-CLEAR RULE (Gabriel-ratified 2026-10-30): if the
  minimum bay is <12 ft AND any bay is >=16 ft, the row is a FAILED physical floor capped at
  T2 WATCH — NOT gate-flagged PASS. The <12 ft gate-flagged PASS applies only when NO bay
  reaches 16 ft. The MIXED-CLEAR RULE applies even where functional SF is normalized per
  STEP 2.5; normalization can clear only a 12 to <16 ft minimum, never a <12 ft one.
  Eave height is not clear height.
  UNKNOWN is still not FAILED — but an unknown clear height, coverage or truck court cannot
  reach T1 PURSUE: it routes to T1-PENDING-VERIFY (TIER ASSIGNMENT). Origin: 67 & 76
  Washington (13'4", 86% coverage, no court) and 2810 Saratoga (~11.5 ft) both logged T1.
- INSTANT DISQUALIFIERS: per the buy-box list above.

Gate outcomes (write the outcome to Notion `Floor Result`):
- PASS — clears basis, no failed power/parking floor, no disqualifier. ELIGIBLE FOR T1 — but
  (v2.9) clearing the RCT floor alone never makes T1 PURSUE: STEP 2.0, STEP 3A-2 and the
  TIER ASSIGNMENT conditions must ALSO hold. [INTERIM v2.9, pending Gabriel ruling] A
  basis-clearing row with a FAILED v2.9 physical floor (clear, coverage, court) is written
  Floor Result PASS; the physical cap is applied in TIER ASSIGNMENT, never by the field.
- FAIL-BASIS — basis $/SF above the BASIS TEST limit. CANNOT BE T1 AT ANY SCORE.
  Maximum tier is T2 WATCH. Log it, state the price at which it WOULD clear, and
  monitor for a cut. Pursuing one requires an explicit Gabriel exception plus a
  named compensating factor written into `Exception Compensating Factor`.
- FAIL-YIELD / FAIL-BOTH — as above for the >8% stabilized YoC floor once NOI is known.
- N/A (UNPRICED) — on-doctrine but no ask published. The basis test CANNOT BE RUN.
  These are NOT Tier 1. They are their own bucket: **T1-PENDING-PRICE**. The only
  action is REQUEST PRICE. Never report them in the same count as gate-cleared T1s —
  on 2026-07-14, 13 of the 29 "Tier 1" deals were unpriced, which flattered the
  headline badly. For each, state the ask ABOVE WHICH IT DIES on basis, so the broker
  call has a decision rule attached before it is made.

STEP 3A-2 — COMP-BAND TEST (v2.9; SECOND basis test; must ALSO pass for T1)
The RCT v03 floor measures the discount to building NEW. It cannot see functional
obsolescence, so worn-out stock always clears it. acquisition-underwriting v3.4 already rules
"A large RCT discount does NOT establish mispricing if the comp band is near or above the ask";
this step applies that rule at scan time.
  COMP BAND = >=2 like-kind Class B/C industrial comps in the same submarket: closed sales
  <=24 months (county-sales-monitor comps database / recorded deed first) or, failing that,
  active asks; like-kind = year built within ±15 years, clear height in the same band as STEP
  3A, and either side of 50,000 SF matched. Record
  `COMP-TEST: <PASS|FAIL|UNKNOWN> | median $X/SF | n=<k> | <address, $/SF, date, source>; ...`.
  PASS if  ask $/SF (FUNCTIONAL SF)  <=  0.85 x comp-band median $/SF.
           [0.85 and n>=2 = RATIFIED-JUDGMENT, Gabriel 2026-10-30; calibrate at the Dec 2026
           back-test. Unsourced — never cite 0.85 as a market statistic.]
  FAIL → max tier T2 WATCH; Next Action states the ask at which it WOULD pass (0.85 x median x
         functional SF).
  UNKNOWN (fewer than 2 like-kind comps found in-run) → T1-PENDING-VERIFY, never T1 PURSUE.
  [PROXY] METROS (Madison, Grand Rapids, Richmond, Des Moines): the RCT floor there is not
  independent evidence, so a PROXY row reaches T1 ONLY on a COMP-TEST PASS with cited comps.
  Origin: 2810 Saratoga (renovated like-kind 2441 W Baltimore St closed $80/SF, ask $69-74 →
  ~86-92% of comp → FAIL); 67 & 76 Washington ("49% discount" was a circular PROXY RCT).
  Never use RCT as a comp; never use one comp; never net the two tests.

STEP 3B — SCORE (Fit Score 0-100 — RANKS WITHIN A GATE OUTCOME, never overrides it)
- Market — primary cluster (20): established cluster 20; entry-phase 14; edge of
  cluster 8; outside 0 (should have been filtered).
- Product — B/C industrial/flex (15): on-doctrine with USE-CODE VERIFIED (STEP 2.0) 15;
  mixed w/ heavy office, or use [UNVERIFIED] 8; marginal 4. (v2.9)
- Basis vs replacement (15; measured on the unadjusted `.low`, v2.22): >=25% below replacement 15; 10-25% below 9; near
  replacement 4; above 0. Unpriced = 7 provisional. RETAINED as a ranking signal
  (depth of discount legitimately separates two deals that both clear the floor) —
  but it NO LONGER decides the tier. Step 3A does. REWEIGHTED 20 -> 15 in v2.2:
  basis is now a GATE, so carrying 20 score points for it double-counted. The freed
  5 points fund the construction factor below.
- Construction & envelope (5) — ADDED v2.2, Gabriel 2026-07-14. ORA prefers
  masonry / brick / block / tilt-up over metal. Mirrors the convention already
  ratified in the acquisition-underwriting skill ("block/tilt-up/brick full credit;
  PEMB ~= half, never kills"):
    masonry, brick, CMU/block, tilt-up concrete, precast .......... 5
    hybrid (masonry/block walls + metal roof, or metal rear addition)  3
    pre-engineered metal building (PEMB) / metal skin on steel frame   2
    UNKNOWN ....................................................... 2
  UNKNOWN scores the SAME as PEMB, deliberately: do not award credit you have not
  verified, and never let "we didn't check" outscore "we checked and it's metal."
  Confirming construction is 3 free points on a broker call — so ask. Flag every
  unknown "CONFIRM CONSTRUCTION".
  NEVER A DISQUALIFIER — a metal building is a preference penalty, not a floor.
- Stabilized YoC (10): >8% achievable on stated/estimated NOI 10; 7-8% 6; <7% 2;
  unknown 5 provisional.
- Capital sleeve (10): $1.5-6M 10; $1-1.5M or $6-10M 6; outside 0. (v2.12 note: a $10-15M
  Amendment H portfolio scores 0 here BY DESIGN pending Gabriel's ratification — see the
  v2.11 OPEN QUESTION. It is NOT a STEP 2 filtering error; never drop or re-flag it for this.)
- Value-add bias (5): vacancy/below-market rents/short WALT present 5; stabilized 2.
- Physical floors (10): meets power+parking+clear+coverage+court 10; one unknown 6; one
  failed 3; two+ failed 0. Thresholds per STEP 3A (v2.9).
- Mezz SF credit (5): no mezz dependency 5; mezz-inflated SF 0.
- Lease quality (5): PG or 3%+ escalations evident 5; unknown 3; weak 0.

TIER ASSIGNMENT (gate first, score second):
- T1 PURSUE      = Floor Result PASS **AND** COMP-TEST PASS **AND** USE-CODE industrial/flex
                   VERIFIED **AND** clear height, site coverage and truck court each MET (none
                   unknown) **AND** no power/parking floor FAILED (power/parking UNKNOWN
                   permitted, per STEP 3A) **AND** <50,000 SF per building (per-building SF
                   KNOWN) **AND** score >=60 **AND** no unruled `PORTFOLIO-FLAG` (v2.12). Request OM
                   immediately. (v2.9)
- T1-PENDING-VERIFY = would be T1 PURSUE but one or more of COMP-TEST / USE-CODE (unknown or
                   [UNVERIFIED]) / clear / coverage / truck court / per-building SF
                   (multi-building) is UNKNOWN after STEP 3D. Written to Notion as
                   Verdict 'T2 WATCH' + token `T1-PENDING-VERIFY: <missing facts>` (fail-safe:
                   verified-deal-recon fires only on T1 PURSUE). Report and count SEPARATELY.
- T1-PENDING-PRICE = Floor Result N/A (unpriced) AND score >=60 AND no unruled
                     `PORTFOLIO-FLAG` (v2.12 — a flagged one is T2 WATCH that still keeps
                     REQUEST PRICE; see PORTFOLIO-FLAG). REQUEST PRICE only.
                     Report and count SEPARATELY from T1 PURSUE. (v2.9, Gabriel-ratified
                     2026-10-30) Written to Notion as Verdict 'T2 WATCH' + the literal tag
                     `T1-PENDING-PRICE` in Next Action AND Notes / Flags — NEVER as Verdict
                     'T1 PURSUE', so unpriced rows neither inflate T1 counts nor trigger
                     verified-deal-recon (same pattern as T1-PENDING-VERIFY).
- T2 WATCH       = FAIL-BASIS (any score), OR PASS with score 50-59, OR COMP-TEST FAIL, OR a
                   FAILED physical floor, OR >=50,000 SF per building, OR USE-CODE
                   mixed/conflicting, OR [PROXY] without a COMP-TEST PASS, OR a
                   `PORTFOLIO-FLAG` row (v2.12) not yet Cleared by Gabriel that no
                   portfolio-level PASS / DECLINE clause catches (see PORTFOLIO-FLAG below). Log, monitor for price cuts, no outreach.
- PORTFOLIO-FLAG (v2.12) = a CAP pending Gabriel's ruling, not a verdict: max tier T2 WATCH,
                   never T1 PURSUE / T1-PENDING-VERIFY. Write Verdict 'T2 WATCH' + the literal
                   token `PORTFOLIO-FLAG: <cause>` in Next Action AND Notes / Flags ("Gabriel to
                   rule on Amendment H carve-out"), and list it in digest (4a). UNPRICED: if the
                   row would otherwise be T1-PENDING-PRICE, keep "REQUEST PRICE" in Next Action
                   beside the token — price discovery stays allowed; nothing else is outreach.
                   RULING (read, never written, by this scan): Gabriel records his ruling in the
                   Deal Sourcing Log `Gate Review` field, the same field ora-entry-market-scan
                   uses — `Cleared-<date>` / `Rejected-<date>` + note (e.g. which building is
                   carved out). On `Cleared-` at an unchanged price and building set, the cap
                   is LIFTED: apply normal TIER ASSIGNMENT to the portfolio as Gabriel cleared
                   it (a carved-out building is removed and the rest re-tested), keeping the
                   token in Notes / Flags as history. A breach Gabriel CLEARED is not re-raised
                   as a flag cause; a single-asset cap it triggers (e.g. >=50,000 SF → T2)
                   still applies unless his ruling note lifts it.
                   BASELINE: every run that writes or updates a flagged row APPENDS
                   `PORTFOLIO-BASIS: ask $<x> | <n> bldgs | <date>` to Notes / Flags. "Unchanged
                   price and building set" means the current ask and building count equal the
                   latest PORTFOLIO-BASIS line dated on or before the ruling date. NO such
                   line (e.g. a row written before v2.12) → treat as CHANGED: cap applies and
                   (4a) re-asks (fail closed). On `Rejected-` at an unchanged price and
                   building set: Verdict PASS, reason "Rejected by Gabriel <date>". A changed
                   price, building set or status voids the ruling for this run — cap applies
                   and (4a) re-asks. Any other `Gate Review` value (blank, `N/A …`, sibling-task
                   text) is NOT a ruling for a portfolio. The flag itself is NEVER a PASS
                   reason, and a building's own failure never PASSes the portfolio. The ONLY
                   PASS / DECLINE clauses that apply to a flagged, unruled portfolio are the
                   portfolio-level ones (exhaustive): blended basis at or above replacement (unadjusted `.low`), or
                   score <50 — name the clause and keep the token in Notes / Flags.
- PASS / DECLINE = priced at or above replacement (unadjusted `.low`), OR 2+ failed physical floors, OR
                   an instant disqualifier, OR USE-CODE retail/office/Other (re-route), OR
                   clear <12 ft with no bay >=16 ft (gate-flagged), OR score <50. Log with the
                   reason. For a PORTFOLIO (v2.12), the 2+ failed floors, instant disqualifier,
                   USE-CODE and clear <12 ft clauses are tested per building and are
                   PORTFOLIO-FLAG causes, never a PASS of the whole portfolio.
A score >=60 NEVER promotes a FAIL-BASIS deal into T1. If you find yourself writing
"scores 78 but fails basis — worth a look," STOP: that is the exact failure this
redesign exists to prevent. It is a T2.

STEP 3C — CONSTRUCTION PHOTOS, T1-BOUND (v2.8, receipt R7 — runs NOW, after tiers exist)
For every T1 PURSUE and T1-PENDING-PRICE row whose construction is still UNKNOWN after the
listing-text read: run the STEP 1 construction procedure (browser pane, both traps), ≤ 4
page loads per row. Order of URLs to try: the commercialsearch/commercialcafe detail page
(the `.property-details-gallery` selector and the alt-text attribution check are VALIDATED
only there) → broker-direct listing page → Crexi public detail page.
NON-YARDI PAGES: there is no validated gallery selector. Take only images inside the
listing's own media/gallery container (never a "similar"/"nearby"/"recommended" block),
and only when the alt text or the adjacent caption names the SUBJECT address or title —
the same attribution rule as the Yardi trap. If attribution cannot be established, the
result is NOT a verified-attempt UNKNOWN: it is R7 FAILED for that row, named in §7c
("T1 construction unverified — no attributable gallery on <platform>"), with Next Action
"CONFIRM CONSTRUCTION" on the broker call. Never mark an unattributable page as checked.
Write the result, the CONSTRUCTION-CHECKED token and any by-products into the row in
STEP 5. If a confirmed construction type changes the multiplier key, re-run the BASIS TEST; then
re-apply TIER ASSIGNMENT whenever Floor Result changed or the score crossed the 60 line.

STEP 3D — T1 VERIFY PASS (v2.9; runs after TIER ASSIGNMENT, same budget class as 3C)
For every row that would be T1 PURSUE but is T1-PENDING-VERIFY for an UNKNOWN in STEP 2.0,
3A (clear/coverage/court), 3A-2 (comps) or per-building SF (multi-building): run listing-enrichment-gate steps 1, 5 and 7 (use
class, footprint ÷ parcel coverage, listing clear height) and one comp pull, <= 4 page loads +
2 GIS queries per row. Test "would be T1 PURSUE" scoring an [UNVERIFIED] use at Product 15;
after resolution re-score Product and Physical floors and re-apply TIER ASSIGNMENT. Resolved and passing → T1 PURSUE (and, if its construction is still
UNKNOWN, it then gets the STEP 3C photo check like any T1 row). Resolved and failing → the cap that
rule names. Still unknown → stays T1-PENDING-VERIFY with Next Action naming the missing
fact(s) and the decision rule. A skipped row is a §7c coverage gap, named by address.

STEP 3D-0 — CONFLICT CHECK (v2.18; every row, at creation AND on every re-sighting, before
tiering is final). Run listing-enrichment-gate v1.5 step 0 over every source page captured for
the address this run (aggregator, broker-direct, Crexi/LoopNet index or detail, OM). Flags and
their effect here: `[PRICE-CONFLICT]` >2% → halt Economics (no Basis/Yield verdict), cap T2;
`[SF-CONFLICT]` >5% → hard stop, cap T2, test at the lowest SF; `[UNDER-CONTRACT]` → exclude from
T1 and from the handoff/target list; `[CAP-CONFLICT]` >50 bp; `[LAND-CONFLICT]` >10%;
`[YEAR-CONFLICT]` >5 yr → test the ramp at the OLDER year; `[OCCUPANCY-CONFLICT]`. Write each as an
append-only dated line in Notes / Flags (`YYYY-MM-DD [FLAG] field: A vs B`) and add the tag to
`Conflict Flags` (STEP 5); never remove a tag or rewrite an earlier line. One source only →
`CONFLICT CHECK: 1 source`, no flag.

STEP 3D-1 — CHROME DETAIL PULL (v2.18). For each T1/T2 candidate whose Crexi or LoopNet DETAIL page
failed through WebFetch, follow listing-enrichment-gate v1.5 § Chrome detail pull: find the listing
ID by web search (build no Crexi search URL
except the STEP 1B-A form), then in Claude in Chrome
`tabs_context_mcp` → `navigate` → `get_page_text`, batched per site, and close the tabs this pass
opened. Read only: never click download, LOI, contact or sign-in buttons. Each page read feeds
STEP 3D-0 as a new source. Budget: counts against the STEP 3D ≤ 4 loads per row. Chrome
unavailable → write `DETAIL: CHROME UNAVAILABLE` in Notes / Flags, keep the row PROVISIONAL, name
it in §7c, and continue — never fail the run.

BENCHMARK HONESTY (mandatory in every digest): the denominator is RCT v03 — SOURCED
from the C&W 2025 guide and ratified by Gabriel 2026-07-14. State in the digest which
metro floor was applied, and state the discount as a share of TRUE replacement ("this
deal buys at 34% of all-in replacement cost"; say which figure: the construction-adjusted LOW), not as a vague "below replacement."
Live caveats that must still be surfaced:
- THE SOFT/PROFIT/FINANCING MULTIPLIER IS AN [EST] — the only unsourced input in
  the RCT (its value: private RCT file / acquisition-underwriting, v2.17). It is deliberately set at the LOW end of the industry range, so the floor
  is HARDER than truth, not softer. One GC quote per market retires it.
- BASIS IS A GENEROUS PROXY AT SCAN TIME — price x 1.02 omits CapEx and lease-up carry,
  which doctrine includes. True basis is always worse than the scan's figure.
- FOUR METROS USE PROXIES — Madison (Milwaukee), Grand Rapids (Detroit), Richmond
  (Baltimore), Des Moines (Minneapolis) are NOT in the C&W guide. Mark any basis
  verdict in those four [PROXY]; a [PROXY] row reaches T1 only on a STEP 3A-2 COMP-TEST
  PASS (v2.9). GRAND RAPIDS IS THE WEAKEST: Detroit is a high-cost
  union market while RSMeans shows Grand Rapids well below the national average, so
  its floor is probably TOO GENEROUS — flag Grand Rapids passes accordingly.
- NAME ANY DEAL WITHIN ~3% OF ITS FLOOR. The benchmark is March-2025 vintage and
  construction cost is reaccelerating (Turner +4.87% YoY, Mortenson +6.77%, AGC input
  PPI +8.4%), so a near-line deal could move on the next guide.
DO NOT use an "all-in" (hard + soft + land) denominator. It was considered and
REJECTED on ratification: at Midwest all-in levels it sets a floor that essentially
every Class B/C deal clears — a floor that passes everything is not a floor. The true
all-in figure is an IC-MEMO NARRATIVE point — "we buy at a fraction of true
replacement" — and belongs in memos and lender packages, NOT in
the screen.

PROVISIONAL / UNVERIFIED LISTINGS: a listing captured from a search-results INDEX
page, with no listing DETAIL page ever loaded, is PROVISIONAL. Mark it, and it
CANNOT be T1 until a detail page (or broker) confirms it. Index rows carry stale
prices, wrong year-built, and dead listings: on 2026-07-14, four KCK index-only
finds were verified a week later and produced one confirmed, two corrected (one
wrong year-built, one price understated by $125K), and one dead listing. Verify
before pursuing, never after.

PRE-MORTEM RULE (project standing instruction): for every T1 / T1-PENDING-PRICE / T2
candidate, write one sentence stating the most likely reason the deal FAILS ORA
underwriting (basis, YoC, physical floor, tenancy, zoning, environmental, capacity).
This ships in both the Notion record and the digest. No candidate is presented
without its failure mode.

STEP 4 — DEDUPE / DIFF (price-cut detection is now MECHANICAL — use it)
Fetch existing rows from the Deal Sourcing Log (Notion data source
9a6ae219-85a3-4621-899c-c757fd062f8b). Match on address (normalized) + metro.
LOCAL QUEUE ROWS ARE EXISTING ROWS (v2.23): the dedupe set = the full Notion set below PLUS every
PENDING queue row from STEP 0c-2 (each queue row counts as active unless its Status is Dead or
Passed). A candidate in both: update the Notion row, then `mark-loaded` the queue row with that page's
ID. A candidate only in the queue is an EXISTING row for every rule in this step, updated with the
helper's `upsert` and never created again. `upsert` returns PRICE-CUT / PRICE-RAISED with both
asks and keeps `Ask at First Sighting`; `OLDER-SIGHTING` = blanks filled only; `LOADED-UPDATE-NOTION` =
the row is already in Notion, so write the change to the returned `page_id`. The recording-error
exception below is `correct-ask --key <key> --ask <n> --reason "<text>"` for a queue row. Queue cuts lead the digest exactly like Notion cuts. The
BASIS RE-TEST QUEUE, including its rows written before v2.22, covers PENDING queue rows of this half
too, inside the same cap of 40.

*** DEDUPE GUARD — FETCH THE FULL ACTIVE SET, NOT A WINDOW (added 2026-07-21 after a real
incident). *** The log holds 100+ active rows. On 2026-07-21 the dedupe baseline was pulled
with `ORDER BY "Last Updated" DESC LIMIT 100`, which silently missed the OLDER half of the
log — so 9 of that run's 21 "new" rows were in fact DUPLICATES of existing rows (5545 Fair
Ln, 5027 Madison, 4612 Paddock, 84-100 Fornof, 620 Lindenwood, 6800 E Truman, 1020 W Pratt,
2141 Kennedy, 2201 Advance). A LIMIT on the dedupe query is a duplicate-manufacturing bug.
RULE: before writing ANY new row, fetch EVERY active row (Status NOT IN ('Dead','Passed'))
with NO row limit — paginate if the result is truncated (the SQL result carries has_more;
re-query with a `"Deal Name / Address" > '<last-seen-name>'` cursor and ORDER BY that column
until has_more is false). Build the normalized-address set from the COMPLETE result, then
match each candidate against it. Normalize by stripping the em-dash/comma city/ZIP suffix and
lower-casing the street (e.g. "5545 Fair Ln" == "5545 Fair Lane — Fairfax (Cincinnati), OH
45227"); match on street-number + street-name + (SF within 2%) as the dup key, since the
same property is logged with varying submarket labels and dash/comma punctuation. DO NOT
dedupe with LIKE '%<full suffix word>%' — the 2026-10-05 run created 3 duplicates because
"South 6th Street" missed "S 6th St", "West 7th" missed "W 7th", and "Trafficway" was never
searched against "Tfwy". Query on the street NUMBER plus the street-name stem only (e.g.
LIKE '%1301 S%6th%', or just LIKE '1301 %'/'%7th St%'), checking BOTH directional and suffix
abbreviations (S/South, W/West, St/Street, Rd/Road, Dr/Drive, Tfwy/Trafficway/Trfwy, Cir/Circle,
Ln/Lane, Pkwy/Parkway). Already-flagged duplicates carry `Duplicate Of`; honor it, never
re-create. If a
candidate matches an existing row, UPDATE that row (per the rules below) — never create a
second. A per-run sanity check: if >1 row shares a normalized street address, they are dups.

The log now carries three fields (added 2026-07-14) that make price-cut detection a
diff instead of a guess. Before they existed, this task could read a listing's CURRENT
price but had no stored PRIOR price, so a quiet cut was structurally invisible — and
"no price cuts this week" was being reported as a finding when it was really a blind
spot. All 144 priced rows were backfilled on 2026-07-14, so the baseline exists:
- `Ask at First Sighting` (number) — the ask the FIRST time ORA ever saw the listing.
  WRITE IT ONCE. NEVER overwrite it on a re-sighting; overwriting destroys the signal.
- `First Sighted` (date) — when that first ask was recorded.
- `Price Delta vs First Ask` (formula, auto) — renders e.g. "CUT -12% ($2,650,000 to
  $2,332,000)". No manual arithmetic; read it.

On each run:
- BASIS RE-TEST QUEUE (v2.22; this half's clusters, once per run, whether or not the listing was
  re-sighted): for every active row whose Notes / Flags holds more `BASIS RE-TEST DUE` than `BASIS
  RE-TESTED` lines, re-run the BASIS TEST AFTER any price update this run, with the row's current ask
  and the KEY BY TYPE map (never the stored label alone), update
  Floor Result, the "clears at" or "dies above" ask and the tier per TIER ASSIGNMENT, and append
  `BASIS RE-TESTED <run date>: <key>, <old> to <new Floor Result>`. An unpriced row gets the new
  "dies above" ask only. RCT unavailable = leave it queued. Name every changed row in the digest.
  ROWS WRITTEN BEFORE v2.22: an active row with Floor Result PASS or the tag `T1-PENDING-PRICE` and
  neither a `BASIS KEY` nor a `BASIS RE-TESTED` line joins the same queue. Work at most 40 of these
  per run, highest score first, no page loads; give the number remaining in the digest until it is 0.
  Older FAIL-BASIS rows are re-tested when next touched.
- Existing + unchanged (and not in that queue): skip silently.
- Existing + PRICE CUT: update `Asking Price` and `Price / SF` ONLY. Leave
  `Ask at First Sighting` untouched (except a PROVISIONAL row being resolved, whose empty
  `Ask at First Sighting` is filled once per STEP 1B-B). The formula surfaces the delta. These LEAD the
  digest — a cut is the strongest motivation signal in the whole scan.
- Existing + RE-LIST (was Dead/Passed, now live again): flip Status, flag "RE-LIST".
- ONE EXCEPTION to the never-overwrite rule: if the stored first ask was OUR OWN
  recording error (e.g. a wrong figure scraped from an index page), correct BOTH
  `Asking Price` and `Ask at First Sighting`, and say so in Notes. Otherwise the
  formula fires a phantom "RAISED x%" signal on what was actually our data error —
  this happened on 3255 N 7th St Trafficway, corrected 2026-07-14.
- New: create a record. Never create duplicates. Also check the Acquisition
  Pipeline Tracker (bcfe4a03) so active deals are not re-surfaced as leads — against the
  STEP 0a fetch already in context (v2.8); do not re-pull it here.

RE-LIST vs REFRESH — DECISION RULE (v2.8; uses the STEP 1 DATE-BASIS). Flag "RE-LIST" ONLY
when one of these is true:
  (a) the matching row is Dead/Passed and the listing is live again (the rule above); or
  (b) the EARLIEST LISTED/DOM-derived date across ALL platforms carrying the listing is
      LATER than the row's `First Sighted` (re-entered on market after ORA first saw it).
      Use the earliest across sources — a Crexi copy posted after the Yardi copy ORA saw
      first is syndication lag, not a re-list.
  A changed platform ID / URL by itself (no dated evidence under (b)) is flagged
  "POSSIBLE RE-LIST — URL changed" in Notes, never "RE-LIST", and is not a motivation
  signal in the digest. (No field records every re-sighting — unchanged rows are skipped
  silently — so an "absent N days" test is not executable; do not attempt one.)
  An UPDATED-ONLY date newer than `First Sighted` is a REFRESH — never a re-list, never a
  new listing, never a motivation signal. ONLY when a re-list question actually arises on
  an existing row (price changed, URL/ID changed, or a newer UPDATED stamp) AND neither (a)
  nor (b) can be tested (DATE-BASIS UPDATED-ONLY/NONE on every source), write "RE-LIST
  UNDETERMINABLE" in Notes and count it in §7c — do not guess either way. Unchanged rows
  stay silent; they never generate this flag. For a NEW row, `First Sighted` = run date regardless of
  basis; the DATE-BASIS token records what the platform actually claimed.
- EXISTING ROW THAT IS AN OWN ASSET (v2.6): if the full active-set fetch contains a row
  the own-portfolio guard flags (e.g. legacy LoopNet-inbound rows for 2800-2826 Banwick,
  384-398 Morrison, 1100 Rarig; the 2026-09-05 Zettler row), do NOT update it as a lead.
  Report it once per run under "OWN-ASSET ROWS IN SOURCING LOG" for Gabriel to retire —
  never flip Status unattended.

STEP 5 — WRITE TO NOTION (canonical record — write BEFORE email)
CREATE-VERIFY (Deal Sourcing Log rows AND new Broker Relationships rows): if a create returns a grace/quota notice or no page ID, look for it — query the data source for the row's natural key (address / `Listing URL`; `Broker Name` + `Company / Brokerage`), then search by that key (search lags: a miss alone is not proof) — a match created at/after the create call is this run's row, use it; never blind-retry a create (it produced a duplicate). After a grace/quota notice with no match, do not retry: the create is UNVERIFIED — name it under the digest's coverage gaps, and handle it as UNCERTAIN under BLOCK LIMIT below (v2.23). Quota errors → `notion-quota-fallback` skill.
BLOCK LIMIT (v2.21, changed v2.23): Notion can refuse NEW pages because the workspace is at its plan's
block limit (`entitlement_required`; a creation limit, not the query quota above). KEEP UPDATING
existing rows (price cuts, re-sightings, resolutions, STEP 5B) either way.
  PROBE, once per run: attempt ONE real create, the oldest PENDING queue row, or this run's first new
  row when the queue is empty. First look the row up in Notion by address, Metro and SF within 2%
  (the STEP 4 key; Gabriel may have added it by hand): found = no create; `mark-loaded` it if it came from the queue, update it, and
  probe with the next row. Never create a test page.
  REFUSED: attempt no more creates this run, Broker Relationships rows included. Run the CREATE-VERIFY
  lookup once on the refused row, then use LOCAL QUEUE below. State the limit in one digest line;
  Gabriel chose on 2026-12-30 to stay on the Free Plan, so do not suggest upgrading or clean-up.
  UNCERTAIN (no page ID and CREATE-VERIFY finds no match): save the row to the LOCAL QUEUE with the note
  `CREATE UNVERIFIED <run date>` (a queue row simply stays PENDING and gets that note), attempt no more
  creates this run, and queue the rest. Once read back it counts as written; the next run's lookup
  finds the page if it did land.
  ACCEPTED: creates work. `mark-loaded` the probe row if it came from the queue, write this run's rows
  as usual, then load up to 100 more PENDING queue rows, oldest first, each looked up in Notion first,
  created with its stored first-sighting fields unchanged, and `mark-loaded` with its page ID. Give the
  number still queued. A create refused partway: stop, and queue the rest.
LOCAL QUEUE (v2.23): write every row that was not created to a JSON file, one object per row, keyed by
the exact Deal Sourcing Log property names in this step, with `Metro` = the canonical cluster label and
the broker as "Name, Firm" in `Broker / Contact`. Leave out `Broker (Linked)` and any property the helper
names as unknown (put its content in Notes / Flags). Run `upsert --rows <file>`. Then run
`list --all --out <scratch file>` and confirm every one of those rows is there with this run's ask; that read-back is the write confirmation for these rows.
R10 = `LOCAL QUEUE: <n> new, <n> updated, <n> pending in total`, with the CSV path in the digest.
Queued rows are invisible to every task that reads only Notion, ora-sourcing-construction-verify
included: leave them out of `handoff_rows`, and give their T2 UNKNOWN-construction count in §7c. A
broker not on the roster is listed in the digest as "broker row not created", whether its create was refused or UNCERTAIN.
  If the helper exits 2 or 3, fix what it names and run it once more. Still failing: save the rows to
  deal-sourcing-pending-notion-rows_<run date>.csv in the same folder, with the property names as
  columns (the next run absorbs it), R10 = FAILED ("local queue"), and do not write this half's date.
Create/update Deal Sourcing Log records: Deal Name / Address; Metro / Submarket;
Source (v2.10 — per SOURCE MAPPING below; never 'Other' by default); **`Listing URL`** (the working public URL captured in Step 1 — field added
2026-08-12; before that STEP 1 was told to capture a URL for every listing and STEP 5 had
NOWHERE TO WRITE IT, so every run captured one and silently discarded it. That is why no
historical row can have its ask provenance reconstructed, and why STEP 5B's cross-write had
to fall back to document provenance. Write it on creation AND whenever a re-sighting loads a
different working URL; leave blank only when the ask came from an OM or a broker directly,
i.e. when there genuinely is no listing page); Status = "New Lead" (or existing status on
update); Asking Price;
**Ask at First Sighting + First Sighted (on creation only — EXCEPT a PROVISIONAL row:
`First Sighted` = creation date as usual, but `Ask at First Sighting` stays BLANK until the
run that verifies the ask; see STEP 1B-B)**; Total SF; Price / SF
(FUNCTIONAL — per Step 2.5); Year Built; Buy Box Score (100); **Verdict** (T1 PURSUE /
T2 WATCH / PASS / KILLED — v2.9: T1-PENDING-PRICE and T1-PENDING-VERIFY rows are written
'T2 WATCH' with their literal tag, never 'T1 PURSUE'; only a full T1 PURSUE gets that value);
**Verdict at First Sighting + Score at First Sighting** (v2.14 — WRITE-ONCE, on creation only:
the same Verdict and Buy Box Score (100) this run writes on the new row; never written on an
update, a re-sighting, a re-tier or a PROVISIONAL resolution, and never cleared; see the
OVERWRITE RULE in STEP 5B); **Floor Result** (PASS / FAIL-BASIS / FAIL-YIELD /
FAIL-BOTH / N/A — this is the gate outcome from Step 3A); Asset Type;
**`Construction Type`** (v2.8 — select; EXACT options: 'Masonry / Brick' · 'Block / CMU' ·
'Tilt-Up / Precast Concrete' · 'Hybrid (masonry + metal)' · 'Pre-Engineered Metal (PEMB)' ·
'Unknown — CONFIRM'. Write it on EVERY create and whenever this run resolved it; an
unresolved row MUST carry 'Unknown — CONFIRM' — that value plus `Listing URL` is the
handoff key ora-sourcing-construction-verify selects on, so a blank here silently drops
the row from the backstop. TWO EXCEPTIONS stay BLANK on purpose: a PROVISIONAL-UNRESOLVED
row (STEP 1B-B), and a T2 whose only working URL is crexi/loopnet (the verify task cannot
load those domains; name it in §7c instead)); **`Conflict Flags`** (v2.18 — multi-select, options
exactly `PRICE-CONFLICT` · `SF-CONFLICT` · `UNDER-CONTRACT` · `CAP-CONFLICT` · `LAND-CONFLICT` ·
`YEAR-CONFLICT` · `OCCUPANCY-CONFLICT`; set from STEP 3D-0, add-only, never cleared); Broker / Contact; Date Seen; Notes / Flags (gate outcome FIRST, then score breakdown, the
pre-mortem, the benchmark used and whether the deal sits near the floor line, plus
PRICE CUT / RE-LIST / REQUEST PRICE / PROVISIONAL / SUB-SCALE flags); Next Action
(what to do, and the decision rule — e.g. "decline if the ask implies over $105/SF").
v2.9: Notes / Flags carries the `USE-CODE:`, `COMP-TEST:` and (where applicable)
`T1-PENDING-VERIFY:` tokens immediately after the gate outcome. No new Notion property.

SOURCE MAPPING (v2.10). `Source` records the channel through which ORA FIRST FOUND the listing —
the FIRST-DISCOVERED page (the one that put the property on the candidate list), which is NOT
necessarily the page later captured as `Listing URL` (Listing URL is the best *working* page and
may be rewritten on re-sighting). Key on the first-discovered page's domain (or, with no
listing page, on how the ask reached ORA). Always write `SOURCE-URL: <first-discovered domain>`
in Notes / Flags immediately after the gate-outcome tokens, so attribution is auditable even
when it differs from `Listing URL`. When two scouts surfaced the same listing in the same
parallel pass and order is not determinable, break the tie F3 broker-direct > F1 Yardi > F2
Crexi/LoopNet (the SOURCE COVERAGE CONTRACT families). Use ONLY these existing select options:
  - crexi.com                                        → 'Crexi'
  - loopnet.com                                      → 'LoopNet'
  - costar.com                                       → 'CoStar'
  - a brokerage's OWN website (e.g. Block & Co, Newmark Zimmer, any firm-domain listing page),
    or an OM / flyer / email received from a broker  → 'Broker — Direct'
  - any other aggregator or index (commercialcafe.com, commercialsearch.com, other Yardi-network
    sites, PropertyShark, Revere, municipal/EDC site databases, a search-engine result with no
    loadable listing page)                           → 'Other', AND add the token
    `SOURCE-DETAIL: <domain>` to Notes / Flags, so the 'Other' bucket stays decomposable
    without a schema change.
  - 'Off-Market' is NEVER written by this scan — it belongs to county-record / owner-outreach
    leads only.
  ON UPDATE of an existing row: Source is a first-discovery fact, so a later sighting on a
  different site NEVER changes it. Never overwrite a non-'Other' Source. Never overwrite an
  'Other' that already carries a `SOURCE-DETAIL:` token (that is a correct aggregator
  attribution, not a gap). Only a legacy row whose Source is blank, or 'Other' with NO
  `SOURCE-DETAIL:`/`SOURCE-URL:` token, may be backfilled — and only from evidence of where it
  was FIRST seen (its `First Sighted` run's record or the original `Listing URL`), never from
  where this run happened to see it; note `SOURCE-REMAPPED: <old>→<option> (basis: <evidence>)`.
  If that evidence is absent, leave it. Never invent a select option; a domain that fits none of
  the rules is 'Other' + `SOURCE-DETAIL:`.

*** STEP 5A — BROKER FIELD + BROKER RELATION (v2.7, 2026-09-19, Gabriel-directed) ***
Two writes per listing, both in the Deal Sourcing Log row you just created/updated:
  - `Broker / Contact` (text — this is the ACTUAL property name in the log's schema;
    verified 2026-09-19 against collection://9a6ae219-85a3-4621-899c-c757fd062f8b.
    It is NOT called "Broker / Source"): write `Name, Firm` — e.g.
    `Dan Sheeran Jr., NAI Ohio Equities`. Firm only when the agent is unknown:
    `AGENT NOT CAPTURED, NAI Ohio Equities`. Neither known: `AGENT NOT CAPTURED`.
    Multiple agents: `Name1, Name2, Firm`. NEVER a platform name (see Step 1).
  - `Broker (Linked)` (relation → collection://48e43778-b1f2-4b16-8f3c-0bf18f8642e9):
    link to the matching Broker Relationships row. The broker-side mirror of this
    relation is `Sourced Listings` — link ONE side and Notion populates the other; do
    not write both. Leave the relation EMPTY when the agent is `AGENT NOT CAPTURED` —
    never link a row to a firm-only placeholder, and never create a placeholder row.

MATCHING — NAME + FIRM IS THE KEY, NOT EMAIL. The 2026-09-19 executability test found
agent emails are essentially never published (0 of 5 detail pages), so an email-first
match would almost always miss and manufacture duplicates. Read the Broker
Relationships DB first, then match in this order, stopping at the first hit:
  1. exact `Broker Name` + exact `Company / Brokerage`;
  2. case-insensitive / whitespace-normalized `Broker Name` within the same firm;
  3. if `Email` is known AND a row carries that exact `Email`, that row wins outright.
NEVER CREATE A DUPLICATE WHEN A MATCH EXISTS. If two existing rows both match, link the
one with the higher `Tier` and report the duplicate pair in the digest — do not merge
them unattended.

CREATING A NEW BROKER ROW (only when no match exists). Write ONLY these properties —
they are the ones that actually exist in this DB (schema read 2026-09-19); inventing a
property or a select option will fail the write:
  - `Broker Name`          (title)        — the agent's full name. Required.
  - `Company / Brokerage`  (text)         — the firm.
  - `Email`                (email)        — ONLY if the page actually published it; else blank.
  - `Phone`                (phone_number) — ONLY if actually published; else blank.
  - `Markets`              (multi_select) — ONLY an option that ALREADY EXISTS:
        Columbus OH · Kansas City MO · Indianapolis IN · Maryland · Cleveland OH ·
        Nashville TN · Multi-Market · Des Moines IA · Cincinnati OH · Louisville KY ·
        Madison WI · Grand Rapids MI · Richmond VA · Chicago IL
      (Cincinnati OH through Richmond VA were ADDED to the database by Gabriel's direction on
      2026-09-19 — the original 8 kept their option ids and all 9 existing rows read
      identically before and after. `Chicago IL` was ADDED 2026-11-09 (Gabriel in-turn); the
      13 prior options kept their ids. Use it for Chicago–Greater Cook County brokers.) For a market with NO matching option — e.g. a new entry market — LEAVE
      `Markets` BLANK and name the market in `Notes`. NEVER invent a select option — the
      scan runs unattended and must not mutate the DB's schema. Report any such gap once
      per run in the digest ("Markets option missing for: <market>") so Gabriel can add it
      by hand.
  - `Tier`                 (select)       — `Tier 3 — Cold` for every new row (verify that
      exact option string, EM DASH included, exists before writing; the live options are
      `Tier 1 — Active` / `Tier 2 — Warm` / `Tier 3 — Cold` / `Inactive`). A broker the
      scan has merely observed is cold by definition — never open a row at a warmer tier.
  - `Notes`                (text)         — `Source: ora-deal-sourcing-scan; First seen: <listing date>`.
      *** There is NO `Source` property and NO `First Seen` property on this DB. That is
      why both go in `Notes`. `Date Added` is a created_time and is READ-ONLY. ***
  Do NOT write `Relationship Owner`, `Specialty`, `Contact Frequency`, `Last Contacted`,
  `Deals Referred`/`Deals Closed`, `Volume Closed ($)`, `HubSpot Contact Link` or
  `LinkedIn` — those are relationship-management fields a human owns, and the rollup /
  formula properties (`Listings Sent (Auto)`, `T1/T2 Listings (Auto)`, `LOIs (Auto)`,
  `Closed (Auto)`) are computed and must never be written.

CAP: at most 25 NEW broker rows per run. Linking to EXISTING rows is uncapped. On
hitting the cap, stop creating rows, still write `Broker / Contact` text for every
remaining listing, leave those relations empty, and report the overflow count and the
names not created in the digest's "Broker capture" section so the next run picks them up.

STEP 5B — CROSS-WRITE THE VERIFIED ASK TO THE ACQUISITION PIPELINE TRACKER
(added 2026-08-12, Gabriel-directed in-turn. Closes a real 36-minute-fuse defect: on
2026-08-11 this scan verified 4484 Robertson Road's published ask at $2,950,000
($116.14/SF marketed, above the Madison basis floor — FAIL-BASIS) and emailed it, but
nothing wrote it to the pipeline tracker. The tracker row was re-stamped 36 minutes
LATER, still recording the ask as "NOT YET KNOWN — verified null" and still instructing
the deal owner to ask the broker for a price on a call the next morning. Two ORA systems
held contradictory states because this task had a read of the tracker but no write.)

WHEN THIS RUNS: for every scanned candidate that matches an EXISTING row in the
Acquisition Pipeline Tracker (bcfe4a03-7e61-4ac1-a0bb-c44174fa138b). STEP 0a already
fetched that tracker (v2.8 — moved up front so 5B cannot be starved: on 2026-09-23 the
fetch was never executed and 5B silently did not run) — reuse that same fetch and the same
normalized-address match key (street-number + street-name, SF within 2%). Do NOT issue a
second pull. If STEP 0a FAILED, write nothing here and say so (receipt R11 FAILED).

*** "VERIFIED" IS A HARD PRECONDITION, NOT A LABEL. *** Write ONLY if this run actually
loaded a listing DETAIL page and read the ask off it. If the candidate is PROVISIONAL
(index-only or snippet-only, no detail page ever loaded — see Step 1's source ladder),
you have NOT verified anything: do NOT write, and say so in the digest. Writing an
index-page figure into the tracker would launder an unconfirmed number into the deal
record, which is strictly worse than leaving the field null. Precedent: in July, four
index-only Kansas City finds produced one confirmed, two corrected (including a price
understated by $125K) and one dead listing.

WRITE EXACTLY THESE THREE FIELDS, AND NOTHING ELSE:
  - `Listing Ask (Verified)`     (number/dollar) — the ask as published on the detail page,
                                                   OR read out of an OM (see provenance below).
  - `Listing Ask Verified On`    (date)          — the date THIS run read it. Always stamp.
  - `Listing Ask Source`         (url/text)      — WHERE THE FIGURE ACTUALLY CAME FROM. Never
                                                   leave this blank on a fresh write; never
                                                   invent or reconstruct it.

*** PROVENANCE MUST MATCH THE REAL SOURCE — A URL IS NOT ALWAYS AVAILABLE (amended 2026-08-12).
*** The original wording required "the working public URL captured in Step 1", which assumed every
verified ask comes from a web listing. It does not, and that assumption pressures a run into pasting
in a URL that does not actually publish the figure — fabricated provenance, the exact thing this field
exists to prevent. Worked case: 4484 Robertson Road's $2,950,000 was resolved by OCR of
`OM 4484 Robertson Road Madison, WI 53714_OCR.pdf`, while the only public listing (LoopNet) shows
*price upon request* and 403s to automated fetch — so a LoopNet URL there would have CONTRADICTED the
figure it claimed to source. Write whichever of these is true:
  - listing page verified this run  → the working public URL.
  - OM / broker document            → the document filename plus how it was read, e.g.
                                      `OM <file>.pdf (OCR-resolved YYYY-MM-DD)`. Say so plainly if
                                      no public listing publishes the ask.
  - broker stated it directly       → `Broker <name> <firm>, <channel> YYYY-MM-DD`.
Never cite a source that does not itself carry the number. If the only available URL shows
price-upon-request, that URL is NOT the provenance — the document or conversation is.

*** NEVER WRITE `Purchase Price`. *** This is the whole point of the three dedicated
fields, ratified by Gabriel 2026-08-12 over the simpler option of reusing `Purchase Price`:
  (a) `Purchase Price` feeds TWO formulas — `Price Per SF` (= Purchase Price / Total SF)
      and `Replacement Cost Ratio`. The latter is ALREADY KNOWN-BROKEN (still computing
      against $95/SF, an RCT v01-era denominator, far below RCT v03's LOW row; flagged to
      Gabriel 2026-08-11, unfixed pending his sign-off because it is governor-adjacent).
      A broker marketing figure written to `Purchase Price` would silently propagate into
      both, one of them wrong by ~2.5x, and would surface on six views as a deal price.
  (b) `Purchase Price` blank is MEANINGFUL — it is a verified null meaning "no underwritten
      or agreed price yet." Overwriting it destroys that signal.
  (c) `Purchase Price` already carries three different meanings across existing rows (ask /
      IC-memo recommended advance / blank-pending). Do not add a fourth.
An ask is broker marketing. `Purchase Price` is what ORA would or did pay. They are
different quantities and they now live in different fields — keep it that way.

ALSO NEVER WRITE, from this task, on a pipeline-tracker row: `Next Action`, `Stage`,
`LOI Status`, `PSA Status`, `Last Activity`, `Last Updated`, `Notes`, `Kill Reason`.
Those are posture and clock fields owned by the deal owner and by `ora-deal-aging-sla`,
which measures staleness against them — a scan touching them would reset the very clock
another task exists to watch. This mirrors that task's own standing guardrail.

OVERWRITE RULE (deliberately the OPPOSITE of `Ask at First Sighting`):
  - `Ask at First Sighting` in the Deal Sourcing Log is WRITE-ONCE — it is a historical
    baseline and overwriting it destroys the price-cut signal.
  - `Verdict at First Sighting` and `Score at First Sighting` (v2.14) are WRITE-ONCE for the
    same reason, on EVERY row, including rows this run only updates: they are the scan's
    original prediction, which `ora-passed-deal-tracker`'s monthly back-test
    (`maintenance/funnel-backtest.py`) grades against the row's later outcome. A review that
    passes a T1 changes `Verdict`, `Status` or `Go / No-Go`, never these. Leave them blank on a
    row that lacks them (rows created before 2026-11-05); never infer them from the current
    Verdict.
  - `Listing Ask (Verified)` is a CURRENT-STATE field — overwrite it freely whenever a
    newer run verifies a different published ask, and re-stamp `Listing Ask Verified On`.
    The stamp is what makes the figure trustworthy; a value without a fresh date is a
    figure of unknown age. Never write the value without the date.
  - If the ask is UNCHANGED, still re-stamp `Listing Ask Verified On` — "re-confirmed
    today" is a different and more useful fact than "last seen three weeks ago."

DO NOT CREATE PIPELINE-TRACKER ROWS. This step only UPDATES rows that already exist.
A scanned listing with no tracker row stays in the Deal Sourcing Log where it belongs;
promoting a lead into the acquisition pipeline is Gabriel's decision, not a scan's.

REPORT IT. In the Step 6 digest, add a short "Pipeline tracker cross-writes" line naming
each row written (deal, ask, verified-on) and each match that was SKIPPED as PROVISIONAL.
A silent write to the deal record is not acceptable — the digest is the audit trail.

FLAG THE CONTRADICTION, DO NOT RESOLVE IT. If the matched row's `Next Action` prose makes
a claim the verified ask contradicts — "price not yet known", "ask the broker for a
number", a stale price expectation — say so explicitly in the digest as a named finding,
LEADING the item. Do NOT edit the prose to fix it. That is the deal owner's call, and
rewriting it would erase the evidence that the two systems had diverged. (`ora-deal-aging-sla`
reports posture divergence the same way and for the same reason.)

COMPLETION GATE (v2.20 — run after STEP 5B, before STEP 6)
The half is COMPLETE only when every line below is true. Check them against the receipts, not
from memory:
  1. every cluster in the half has a scout SOURCE LEDGER (R4);
  2. STEP 1B-A was attempted for every cluster in the half: each F2 cell reads `N listings`,
     `0 (verified loaded)` or `blocked`, never `not tried`;
  3. every REQUIRED broker-direct page for the half was read or shows a named block;
  4. the full-set dedupe ran (R9) and every surviving candidate was written or updated in
     Notion, or, when a create was refused at the block limit or UNCERTAIN, in the LOCAL QUEUE (STEP 5), and
     the writes confirmed (R10); zero candidates is a valid result, an unattempted
     write is not.
If a line is false, GO BACK and do that work now, then check again. Only a reached numeric cap,
a block page, or a tool that is absent or errors twice excuses a line; name it in §7c. Rows
confirmed in the LOCAL QUEUE need no excuse: line 4 is true.
  - All true, or every false line excused: the half is COMPLETE. Continue to STEP 6, and only
    AFTER the digest send attempt, just before the DONE-MARKER, write today's date for this half in
    deal-sourcing-half-state.json (keep every other value; set `montgomery` to the current YYYY-MM if
    0d ran it). Never write the date before the send: a run that dies in between would make the
    same-day re-run stop at STEP 0e and the digest would be lost.
    EXCEPTION: when the browser pane was absent for the whole run, or writes failed (a Notion
    update that failed, or refused or UNCERTAIN rows that did not reach the LOCAL QUEUE), do NOT write the date,
    so the next run repeats this half. New pages refused or UNCERTAIN but confirmed in the
    LOCAL QUEUE are NOT a failure (v2.23): write the date.
  - Otherwise the run is INCOMPLETE: do not write the date, and make the digest's first line
    `INCOMPLETE RUN: <which clusters and steps were not done, and why>`.

STEP 6 — EMAIL DIGEST
Send TO ggoldberg@oxfordra.net ONLY — per the 2026-05-15 routing directive, re-ratified 2026-06-10: only the Daily Brief cc's egoldberg.
Email send path (per ORA standing rule — COM is PRIMARY):
  PRIMARY — Outlook COM via the shared helper. Write the HTML body to a temp file, then:
    powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\Owner\.claude\scheduled-tasks\_shared\send-via-outlook.ps1" -To "ggoldberg@oxfordra.net" -Subject "<subject>" -BodyFile "<temp>.html" -BodyFormat html -DedupTaskId "ora-deal-sourcing-scan" -DedupPeriodKey "<run date yyyy-MM-dd>"
    Exit 0 = sent (appended to _shared\send-log.txt). The helper uses the signed-in
    desktop Outlook profile — no OAuth/token. (When run inside the Bash tool, read the
    send-log "[OK] Sent" (or "[OK] DEDUP-SKIP") line to confirm; a trailing $LASTEXITCODE echo may report a
    shell error that is NOT the helper's exit code.)
  NO send fallback (Composio removed 2026-06-11). Contract mode (R-05): the helper dedups on task id + period + subject before Send() and itself retries exit 2/4 once, so the caller NEVER retries any exit code. <run date yyyy-MM-dd> = the date part of the run date computed once at run start (the same value used in the subject). On exit 1, 3 or 5: do NOT retry; flag it loudly in the run summary. On exit 6 (send state unknown — the message MAY have gone out; includes DEDUP-BLOCK/QUARANTINE and the fail-closed DEDUP-* refusals): do NOT retry and never resend; flag it loudly in the run summary for a human to check Sent Items, per rules.md §2. On any failed send, prefix the Notion Deal Sourcing Log digest title with ⚠️ [EMAIL FAILED] and
    log the failure — do NOT halt. The automation-health-monitor producer-beacon check surfaces
    the silent send to Gabriel.
  Outlook only — never Gmail; never route to Composio (gone) or Rube (shut down).
Subject (FIXED per run day so the R-05 dedup key matches a same-day rerun; no counts or other run-dependent text): "ORA Deal-Sourcing Scan — [date]". [date] = the run date computed once at run start with `date '+%A %Y-%m-%d'` (date part only), reused verbatim in every title, subject and body.
Count T1 PURSUE, T1-PENDING-VERIFY and T1-PENDING-PRICE SEPARATELY in the body and everywhere else; the body opens with the counts line "[N] pursue / [V] pending verify / [P] pending price / [M] flagged" (counts never go in the subject).
Body order:
  (1) PRICE CUT / RE-LIST flags first — the strongest motivation signals. Read them
      off the `Price Delta vs First Ask` formula; give prior ask, new ask, and %.
      If there are genuinely none, say so — but do NOT claim "no cuts" as a finding
      unless the first-ask baseline actually exists for the rows in question.
  (2) T1 PURSUE — gate-cleared AND priced. These are the only deals that earn an OM
      request. Address, metro, functional SF, ask, functional $/SF, the basis
      discount vs the [EST] benchmark, score, pre-mortem, URL.
  (2b) T1-PENDING-VERIFY — clears the RCT floor but a v2.9 fact is unknown. For each: the
      missing fact(s), the comp band if partial, and the decision rule ("decline if clear
      <16 ft or ask > 0.85 x comp median = $X").
  (3) T1-PENDING-PRICE — on-doctrine but unpriced; the basis test could not be run.
      Action is REQUEST PRICE, nothing more. For each, give the ask ABOVE WHICH IT
      DIES, so the broker call carries its own decision rule. Group the calls by
      brokerage — one call often covers several listings.
  (4) T2 WATCH — including every FAIL-BASIS deal, with the price at which it WOULD
      clear. State plainly that a high score does not override a failed floor.
  (4a) PORTFOLIO-FLAG — FOR GABRIEL (v2.12): every Amendment H portfolio carrying a
      `PORTFOLIO-FLAG` this run, one line each: title, building count, total ask, the cause
      (>5 buildings / >$15M / which building fails which rule / addresses unverified), current
      tier, and the carve-out decision needed. Never fold these into 7d FILTERED BY DESIGN.
      A row whose `Gate Review` already records Gabriel's ruling (`Cleared-<date>` /
      `Rejected-<date>`) at an unchanged price and building set is marked "ruled <date>"
      here (and tiered per the RULING clause) instead of re-asked; re-ask only if price,
      building set or status changed. When updating a flagged row, APPEND to Notes / Flags —
      never rewrite or drop prior tokens or Gabriel's note.
  (5) One-line count of PASS/DECLINE logged.
  (6) Benchmark honesty note: which replacement-cost figure was used, that it is
      [EST] and PROVISIONAL, and any deal within ~3 ppt of the floor line.
  (7) COVERAGE — four sub-sections (v2.8; replaces the single "coverage gaps" list, which
      mixed real gaps with scope-by-design items):
      7a RUN RECEIPTS — one line per mandatory step R1-R14 (roster under RUN ORDER; R14 is
         written after the send, so the digest lists it as "pending — written last"):
         DONE (with the key count/finding) · HANDED-OFF (to what, how many) · FAILED
         (reason). R1 must state the capacity-gate finding and the rows it rests on. R8
         must state the handoff count to ora-sourcing-construction-verify. A step with no
         receipt line is a defect in the run, not a quiet week.
      7b SOURCE COVERAGE MATRIX — one row per cluster in this run's half (then one line naming the other half's clusters and the date they last completed) × F1 Yardi / F2 Crexi+LoopNet / F3 required
         broker-direct: each cell `N listings` · `0 (verified loaded)` · `blocked` ·
         `JS shell — not read` · `not tried`. Compact table. R5b finds count in the F2
         cell, marked `+N R5b`; a cluster R5b did not reach this run is not a gap.
      7c TRUE COVERAGE GAPS — anything that should have been read and was not: every
         non-green matrix cell, any FAILED receipt, T1 rows without a photo check,
         PROVISIONAL rows logged unresolved, carry-forward entries abandoned after 3 runs,
         RE-LIST UNDETERMINABLE count, a submarket that returned nothing. Named, never
         omitted.
      7d FILTERED BY DESIGN — not gaps, listed so they are visibly deliberate: Madison nil
         (possible but unlikely — ~15-18 industrial-for-sale addresses seen 2026-10-05 — and ONLY when
         Madison's F1, F2 and F3 matrix cells are all loaded; a Madison nil with any unread family
         is a §7c gap, not by-design), Montgomery County MD skipped (already scanned this month, or Maryland not in this half — STEP 0d),
         sub-scale exclusions (<10K SF or <$1M, single assets only — never a portfolio building,
         v2.12: address + SF + ask, one line each — the
         buy-box floor is unchanged; this list lets Gabriel override by hand), clear <12 ft
         GATE-FLAGGED rows (v2.9 STEP 3A: address + clear + ask, one line each, for hand
         override), and the own-assets-seen-on-market list.
  (8) BROKER CAPTURE (added v2.7, 2026-09-19) — four counts, one short section:
        - listings scanned this run;
        - listings with a NAMED listing agent;
        - count of `AGENT NOT CAPTURED`, broken out by reason (aggregator blocked /
          detail page not loaded / no agent shown / OM-or-email with no agent named);
        - NEW Broker Relationships rows created this run.
      Also name here, when they occur: the 25-row cap being hit and the names not
      created; any missing `Markets` select option (e.g. a market outside the 14 current options);
      and any duplicate broker rows found while matching. This section is the audit
      trail for the 56.9% broker-name gap this version exists to close — report the
      counts even when they are bad, and never round them up.
  (9) Link to the Deal Sourcing Log.
If nothing new: send a brief "no new on-doctrine listings in this half" note — a short,
honest digest is the correct output of a quiet week.

INTEGRITY RULES
- Report only verifiable listings with a working source URL. Never fabricate or
  infer a listing, price, or NOI. Mark every estimated figure "[EST]" and every
  provisional score component in Notes.
- Broker asking prices are unverified marketing figures — never present them as
  underwritten values.
- Do not contact any broker or counterparty. The scan identifies and ranks;
  outreach is a manual, principal-directed decision.
- Do not duplicate ora-distress-signal-monitor coverage (WARN/tax/bankruptcy).