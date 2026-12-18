# Content module: 3-minute demo script

Every number below comes from the content-staging branch on Dec 18, 2026. Run the demo on `http://127.0.0.1:8110/content`, signed in.

**Already done on staging:**
- Bulger's facts F5 (primary service), F15 (client process), F17 (permits in pre-construction prep) and F21 (words to avoid) were verified against the Oct 20 onboarding source. F6 (snow clearing) stays unverified.
- Version 3 of the blog was written and checked with only those facts.
- Writing rules version `2fff5f97fdd0` is the one in use. Its approval history is on the Writing rules page.

---

## 0:00–0:30 · The problem, in the grid

> "Every client's blogs and Google Business Profile posts for December, taken from the scope already in Keystone. Nobody types the scope in again."

- Point at the strip: **26 red, 1 amber, 1 grey** out of 28 active clients.
- > "Red isn't 'not finished yet'. It means two or more items are behind their target dates, one is a week late, or the month ended short. Green needs everything live and checked."
- Open **Bulger Brothers Landscaping**. It owes **8 blogs and 12 GBP posts**, **0 are live**, and it's **10 items behind**: 4 blogs and 6 posts.

## 0:30–1:15 · Topic ideas, with their sources and a blocked clash

- Scroll to **Topic ideas, then Blogs**. The run line reads:
  - **Search Console:** data through Dec 12
  - **Live research (Perplexity):** 30 sources
  - **AEO Snapshot:** no finished audit for this domain
  - **SE Ranking:** switched off for now
- > "Each idea says which sources it rests on. Missing sources are named, not hidden."
- > "That run cost **$0.033** for 6 ideas."
- Point at **"Commercial Snow Removal Contracts in Winnipeg"**.
  - Its reason: the query had **1,527 impressions at average position 4.2**.
  - It's marked **Keyword clash: blocked**. Open "Overlaps with": Bulger already has **3 posts** on commercial snow removal in Winnipeg.
  - > "It can only be used with a written reason, and the reason is logged."
- Across the three pilot clients: **36 ideas, 2 blocked, 12 flagged as close to an existing page.**

## 1:15–2:30 · A draft, its claims check and the cost of each call

- Open the blog, **"Planning a Winnipeg Backyard Renovation in Winter"**, at version 3.
- Point at the **Automated checks** panel: **passed, 5 claims supported by verified facts.**
  - > "Automated checks passed doesn't mean every rule is met. The panel lists what a reviewer still reads for, such as place names against the verified service area."
  - "Bulger Brothers Landscaping is a design-build firm for outdoor living." → **F5, F21**
  - "For its design-build projects, … an on-site design consultation, then builds and presents a 3D design model before the proposal and construction." → **F15**
  - "Pre-construction prep includes site mapping, permits and utility locates before construction starts." → **F15, F17**
  - > "It says permits are part of prep. It doesn't say who handles them, because the facts don't say that."
- > "Before those facts were verified, version 2 wouldn't state them; it asked the reader to check instead. And in a test, invented claims like '25 years of experience' and 'a lifetime warranty' came back **unsupported** and blocked approval."
- Scroll to **AI calls for this item**:
  - version 3: draft **$0.0500**, edit **$0.0530**, check **$0.0135**
  - the blog's three versions together: **$0.36**
- Open the GBP post, **"Before Snow Clearing Begins, Pick a Place for the Snow"**.
  - It has no contact details in the text. That's HBM's conservative rule: Google may remove posts with unverified contact details, so the call goes on the Call button.
  - Its link carries `utm_campaign=gbp&utm_content=post-2026-12-snow-removal-winnipeg`.
  - It wasn't rewritten, because snow clearing (F6) isn't verified.
- > "All AI spend on staging so far: **$0.64**. Caps are $25 text and $15 images per client per month, and images are switched off."

## 2:30–3:00 · Someone else can run it

- Open `docs/content-module-runbook.md`.
  - > "One page. Set up once, start it with one command, then facts, topics, draft and check."
  - > "There's an API for drafting from Claude Code or Codex. Those drafts get the same facts check."
- Close on the guardrails:
  - > "It runs on a copy of Keystone's data."
  - > "It never writes to ClickUp or posts to a client's site."
  - > "Words a client doesn't want, like 'landscaper' or 'cheap' for Bulger, block approval."
  - > "The rules can only be approved in the exact version shown on the page."
