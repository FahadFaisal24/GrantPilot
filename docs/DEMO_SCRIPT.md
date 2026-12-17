# Demo video script (≤ 3:00)

Record on the live site (https://fahadfaisal24.github.io/GrantPilot/) at 1280×720 or higher, zoomed to 110 %.
Open it once before recording so the in-browser engine is cached. On the live site the demo's AI answers are
replayed recordings, so say that in the narration. The AI draft needs the local server version with a Groq key.
Skip it, or record that step locally.

| Time | Screen | Narration (suggested) |
|---|---|---|
| 0:00–0:15 | Home page | "French founders lose hours reading official texts to find out which public funding they might get. GrantPilot checks 11 programmes against official sources, and keeps you in control." |
| 0:15–0:35 | Click **Open the fictional demo**, then the Results tab | "Lumora Health Labs is a fictional Lyon medtech. Each programme has an outcome. EIC Accelerator is *not eligible*: technology readiness 4 is below 6. JEI shows *information missing*: GrantPilot never assumes a missing fact." |
| 0:35–0:55 | Expand a JEI rule: show the French quote, the source link and the capture date | "Every rule cites the official text word for word, checked against a stored snapshot of the source." |
| 0:55–1:15 | **Facts & description**: set R&D ratio to 0.22 and ACRE already obtained to Yes, then save. Back to Results | "Add two facts, and JEI, ACRE and ARCE move to *preliminary match*. Not 'eligible': a preliminary match." |
| 1:15–1:55 | **Review**: click **Assess (recorded answers)**, then open one verdict | "**This is the human checkpoint.** The AI, an open-weight model on Groq's free tier (replayed here from a recorded run), reads only the project description. Each verdict shows the criterion and the quotes it relied on, and every quote is verified to exist in the description. Nothing counts until I approve it." Approve one verdict. Click **Decide differently** on another, type a reason and save. |
| 1:55–2:10 | Click **Confirm results** | "Once everything is reviewed, I confirm. The results are frozen and hashed, and any later edit re-opens the case." |
| 2:10–2:40 | **Deliverables**: ranking, key dates (download .ics), brief, then open the dossier | "Then the deliverables: a ranking, deadlines for my calendar, and a meeting brief. With a Groq key, GrantPilot also drafts a French presentation and flags any number or eligibility claim the facts don't support. The dossier leaves out personal data unless I choose to include it." |
| 2:40–2:55 | **Audit trail**: click the integrity check | "Every step is logged in a hash-chained audit trail." |
| 2:55–3:00 | Title card | "GrantPilot: sourced, auditable, and works without AI, too." |

Make sure the video shows:
- the human checkpoint (approve, and override with a reason);
- the confirmation gate;
- the "fictional demo" label.
