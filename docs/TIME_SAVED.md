# Time-Saved Report

This report separates **measured** figures (from this repository) from **assumptions** (labelled as such).
We did not run a timed study with real founders. Section 3 explains how to time it yourself.

## 1. What GrantPilot replaces

A pre-seed founder who wants to know which French public schemes might apply usually has to:

1. find the official pages for each scheme (Service-Public, impots.gouv, BOFiP, Bpifrance, URSSAF, France Travail,
   EU portal);
2. read the eligibility sections in French administrative language;
3. compare each condition with their own company facts;
4. note what is missing, what needs an expert, and the deadlines;
5. prepare a summary for an adviser or a Bpifrance / Initiative France meeting.

## 2. Figures

### Measured

| Item | Value | How it was measured |
|---|---|---|
| Programmes covered | 11 (9 with readable official sources) | catalogue |
| Rules checked per founder | 59 (35 deterministic, 12 AI-assisted, 12 flagged for an expert) | catalogue |
| Official French text behind those rules | **19,716 words** across 9 captured source snapshots | word count of `catalogue/snapshots/` |
| Deterministic assessment of all programmes | **4.2 ms** median | `assess_all`, repeated runs |
| Ranking, key dates and brief | **1.6 ms** | same |
| AI qualitative assessment (5 calls) | **≈ 5 s** in total (0.8–1.3 s per call) | call log |
| AI draft | **1.6–2.0 s** | call log |

### Assumptions

| Item | Value | Basis |
|---|---|---|
| Reading speed for dense French administrative text | 150–200 words/min | assumption; slower for non-native readers |
| Founder's own effort in GrantPilot | 10–15 min | assumption: about 5 min to enter facts and description, 5–10 min to review the AI verdicts and the draft |

### Estimate

| Task | Manual (assumed) | With GrantPilot |
|---|---|---|
| Reading the eligibility text (19,716 words at 150–200 words/min) | 1 h 40 – 2 h 10 | 0 (only the quoted passages that matter, shown next to each rule) |
| Finding the sources | 30–60 min (assumption) | 0 (links and capture dates included) |
| Comparing 59 conditions with your facts | 45–90 min (assumption) | under 1 s, plus your review |
| Meeting brief, key dates and a first draft | 60–90 min (assumption) | seconds, plus your review |
| **Total** | **≈ 4–6 hours** | **≈ 10–15 minutes** |

GrantPilot does not remove the expert step. It flags 12 rules where an adviser or the programme team must decide,
so a founder can bring a precise list of questions instead of starting from zero.

## 3. Time it yourself

1. Pick two programmes (for example JEI and i-Lab). Start a timer, open the official pages linked in the catalogue,
   and decide for the demo company which conditions are met. Stop the timer.
2. Open the fictional demo in GrantPilot, run the AI assessment, review the verdicts and confirm. Time that too.
3. Compare. Also count the conditions you missed or misread compared with GrantPilot's list, and the reverse:
   GrantPilot can be wrong, which is why every verdict has its source quote.
