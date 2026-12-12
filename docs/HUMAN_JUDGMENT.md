# Human Judgment

GrantPilot is designed so that **a person decides at every point where an error would matter**. This page lists
where that happens in the product, and the concrete cases during the build where human review changed the result.

## 1. Checkpoints in the product

| Step | What the AI or the code proposes | What the human does | What is enforced |
|---|---|---|---|
| Catalogue rules | Draft rules, each with a French quote from the official source | A curator reviews each rule and marks it validated or rejected; rejecting requires a note | Quotes must match the hashed source snapshot or the build fails. All 59 rules are currently *curated* (not yet validated), and the UI says so. |
| Qualitative criteria | A verdict (met / not met / insufficient evidence) with quotes from the founder's description | The founder approves or overrides each verdict; overriding requires a reason | Until reviewed, the programme shows *Awaiting your review*. Quotes not found in the description are discarded. |
| Expert-only criteria | Nothing: no verdict is produced | The founder asks an adviser or the programme team | These criteria never count as met. |
| Confirmation | The full result set | The founder confirms | Deliverables are blocked (HTTP 409) until confirmation. Any later edit re-opens the case and logs it. |
| AI draft | A French project presentation | The founder edits and approves it | Automatic checks flag numbers not in the facts, eligibility claims ("éligible", "assuré", …) and unknown facts. The draft stays *provisional* until approved and is marked *stale* if the results change. |
| Exports | A dossier (Markdown/HTML) | The founder chooses whether to include personal data | Personal data is excluded by default. |

Every decision is written to a hash-chained, append-only audit log that the founder can verify in the UI.

## 2. Cases where human judgment changed the result

1. **AI extraction was not reliable enough to trust alone.** The first automated extraction of rules from
   official pages produced mistakes, including misread thresholds and conditions merged together. We
   redesigned the rule format (v2: typed conditions, OR-groups, explicit "expert review" rules) and curated every
   programme by hand from the source text. The AI output became a starting point, not the catalogue.
2. **French Tech Tremplin: an override that wrongly excluded a founder.** When a founder said "no" to one diversity
   criterion, the programme turned *Not eligible*, although the programme accepts several alternative criteria. We
   rebuilt it as an OR-group. We also changed the engine so that an option only an expert can judge leaves the
   group *Information missing*, never *Not eligible*.
3. **CIR "research carried out in the EU".** In a test run, the AI's verdict on this criterion rested on weak
   evidence from the description. The quote was real, but it only implied where the work takes place. The quote
   check cannot catch this, because the quote is genuine. Only a human reading the evidence can, so the checkpoint
   shows the official criterion and the quote side by side, and asks for a reason when the founder decides
   differently.
4. **Errors in the AI draft caught at review.** The first live draft:
   - invented a funding need that was not in the facts;
   - wrote "22 % of revenue" where the fact was 22 % of deductible expenses;
   - claimed the company was "éligible".

   We corrected the draft by hand, then added automatic checks (unsupported numbers, eligibility wording) and
   stricter prompt rules so the same errors are flagged in future.
5. **Bpifrance blocked automated access (HTTP 403).** We chose not to work around it. The Bourse French Tech and
   related Bpifrance sources are marked *manual only* and shown as *Source not verified*, with no statement made.
6. **Personal data in the dossier.** A review of the first export showed founder personal facts (age,
   unemployment benefits) in the dossier, including inside rule explanations. They are now excluded by default and
   included only if the founder ticks the option.
7. **Catalogue validation was not done on the user's behalf.** The developer delegated the review, but marking rules
   *validated* is a statement of human verification. We left all rules *curated* and documented the review tool
   (`scripts/review_catalogue.py`) for a qualified person.

## 3. What is deliberately not automated

- The final eligibility decision. GrantPilot only gives *preliminary match*, never "eligible".
- Criteria that need professional judgment, such as the nature of R&D or the applicant category. These are
  flagged for an expert.
- Submitting applications or contacting any organisation.
