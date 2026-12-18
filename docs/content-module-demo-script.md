# Content module: 3-minute demo script

Every number below comes from the content-staging branch on Dec 18, 2026. Run the demo on `http://127.0.0.1:8110/content`, signed in.

**Before the demo (not on camera):** verify Bulger's facts F5 (primary service), F15 (12-step process), F17 (permits) and F21 (words to avoid). Then press **Write a new version** on the blog (item 1), using the same note. It takes 1–2 minutes and about $0.11. Read the claims and costs for step 3 off that page; they replace the version-2 numbers below.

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

- Open the blog: **"Planning a Winnipeg Backyard Renovation in Winter"**. It was the top idea without a clash.
- Point at the **Facts check** panel.
  - > "Every claim about the client has to match a verified fact. Green means backed by a verified fact, amber needs a fact verified, red has nothing behind it. Amber or red blocks approval."
  - The proof, from staging: a test sentence was run through the check. "Design-build firm", "3D design model" and "permits and utility locates" each came back **needs verification**, pointing at their facts. "25 years of experience" and "lifetime warranty" came back **unsupported**. **5 problems blocked approval, for $0.008.**
  - > "Before the facts were verified, the writer wouldn't state them. It wrote 'ask Bulger whether…' instead. Once you verify, the next version states them and they turn green."
- Scroll to **AI calls for this item**:
  - version 1: draft **$0.0491**, edit **$0.0513**, check **$0.0200**, check again **$0.0093**
  - version 2: draft **$0.0513**, edit **$0.0529**, check **$0.0099**
  - **Blog total so far: $0.24.**
- Open the GBP post, **"Before Snow Clearing Begins, Pick a Place for the Snow"**.
  - It has no contact details in the text, and its link carries `utm_campaign=gbp&utm_content=post-2026-12-snow-removal-winnipeg`.
  - The draft, edit and check together cost **$0.079**.
- > "All AI spend on staging so far: **$0.52**. Caps are $25 text and $15 images per client per month, and images are switched off."

## 2:30–3:00 · Someone else can run it

- Open `docs/content-module-runbook.md`.
  - > "One page. Set up once, start it with one command, then facts, topics, draft and check."
  - > "There's an API for drafting from Claude Code or Codex. Those drafts get the same facts check."
- Close on the guardrails:
  - > "It runs on a copy of Keystone's data."
  - > "It never writes to ClickUp or posts to a client's site."
  - > "Words a client doesn't want, like 'landscaper' or 'cheap' for Bulger, block approval."
