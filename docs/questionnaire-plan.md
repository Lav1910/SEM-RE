# Client content questionnaire: plan

Status: **plan, for Lav's review.** Nothing is built yet. Drafted 18 Dec 2026.

## What it does

An AM picks a client in Keystone. In one click, Keystone researches what people in that client's market are searching
for right now and drafts 20–30 questions for the client. The team reviews them, then publishes a form styled in the
client's own brand. The client answers through a private Keystone link with no login. Their answers come back into
Keystone as source material for GBP posts and blogs.

The goal is first-hand material we can't invent: real projects, prices they're happy to share, local know-how, and
the questions their customers ask them.

## Where it lives

**Questionnaires** gets its own item in the left rail, directly under Campaigns, with its own icon (a clipboard
with a question mark, drawn in the same style as the other rail icons). It has its own screens and side menu,
separate from Campaigns:

- **All questionnaires:** every client with a status (none, draft, sent, partly answered, answered, closed), the
  date it was sent, how many questions are answered, and a **New** button for each client.
- **Settings:** the monthly spending cap, the default number of questions, link expiry and the AM email.
- **Clients:** the client list, each opening that client's questionnaires.

**A client's screen** has three tabs:

- **Research:** the signals used, with sources and dates.
- **Questions:** the editor, with a live themed preview beside it.
- **Answers:** what the client has answered, plus the check-and-confirm step.

**Visibility:** like Campaigns, everyone with Delivery access can open it. Only Delivery owners can run research
(which costs money), publish or close forms, and confirm answers.

## How it works

1. **Start (Questionnaires → pick a client → New).** Keystone shows the research it will run and the estimated cost
   before running it (see *Costs*).
2. **Research (background job, about 1–2 minutes).** Every input is stored with its source and date, so each
   question can show why it's being asked.
   - **The client's facts in Keystone:** services, service area, package, and the AM from Delivery.
   - **Search Console, through DataWise's stored copy (free):** the last 90 days of queries, especially long
     questions and phrases that are rising.
   - **Google Trends, through our existing DataForSEO account:** interest over the last 12 months and the related
     rising searches for the client's 3–5 core services in their state or metro area. This shows what's in season
     and what's starting to grow.
   - **"People also ask" and related searches, through DataForSEO:** what Google shows for "{service} {city}"
     searches.
   - **Already covered:** blogs and GBP posts from ClickUp for the last 6 months, so we don't ask about topics
     we've already written up.
   - **Seasonality:** what's coming in the next 3 months for the client's trade, from the Trends data.
3. **Draft (one AI request).** The AI writes 20–30 questions in fixed sections. Each question records the
   content it unlocks (for example "2 GBP posts" or "blog: deck permits in {city}") and the research signal it
   came from. The sections:
   1. Recent projects and photos
   2. How you work (process and timeline)
   3. Costs and what drives them (only ranges they're happy to publish)
   4. Local knowledge (permits, HOAs, terrain, climate, neighbourhoods)
   5. Seasonal and trending topics
   6. Questions customers ask you
   7. Team, credentials and warranties
   8. Stories and reviews

   Answer types are short text, long text, choice, yes/no, number and date.
4. **Automatic checks before anyone sees the draft:**
   - **Removed:** duplicates, and questions about facts already verified in Keystone.
   - **Blocked:** anything that asks for passwords, payment or account numbers, or customers' personal details.
   - **Review questions:** worded neutrally, with no review gating and no incentives.
   - **Location:** every question names the client's real service area, never a placeholder town.
5. **Team review (the client's Questions tab).** The AM edits, reorders, removes or adds questions, previews the
   form in the client's theme on desktop and phone, then publishes.
6. **The form (`/q/<private link>`).**
   - **Layout:** the same structure for every client, but the logo, colours, fonts, greeting and examples are
     theirs.
   - **For the client:** sections with a progress bar. It saves as they type, they can stop and come back, every
     question can be skipped, and there's a thank-you page at the end.
   - **Safety:** the link is long and unguessable, hidden from Google, expires after 60 days (adjustable), and
     can be closed at any time.
7. **Answers.**
   - **Where they show:** in Keystone as they arrive, with an email to the AM when the client submits.
   - **Status:** every answer is marked *from the client, not yet checked* until an AM confirms it. Only
     confirmed answers become usable content facts.
   - **Content ideas:** answers that unlock content show which GBP post or blog they feed.

## Client theme (the hard part)

I tested reading colours and fonts straight from six client sites' code. It isn't reliable enough:

- **Builder defaults:** HBM's site and Crockett's both expose Elementor's default palette, not their brand.
- **Widget colours:** Google review widgets add Google's colours.
- **Framework colours:** Anderson's site only shows the alert colours of the framework it's built on.
- **What worked:** Conrad & Conrad's real navy and gold came through, and fonts were mostly right (Archivo,
  Jost, Poppins, Playfair Display).

The plan is to read the site the way a visitor sees it:

- **A new serverless browser function** (Chromium, which Keystone already uses for PDFs) opens the client's
  homepage. It's only allowed to load the client's own domain and its assets, never internal addresses.
- **It reads the displayed styles** of the header, the main call-to-action button, headings, links and body
  text, plus the colours in the logo Keystone already stores.
- **It ignores known noise:** builder defaults, review-widget colours and the framework's alert colours.
- **Result:** a theme of primary, accent, ink and background colours, a heading font and a body font. Fonts come
  from Google Fonts only, with a close match when the client's font isn't there.
- **Contrast:** if a brand colour can't carry readable text, it's darkened or lightened until it can.
- **The AM can adjust it** with colour pickers and a live preview before publishing.

## Costs (checked 18 Dec 2026, to confirm on our DataForSEO bill)

| Item | Price | Per form |
|---|---|---|
| Google Trends through DataForSEO (live) | $0.011 per lookup ([DataForSEO pricing](https://dataforseo.com/pricing/keywords-data/google-trends)) | 5–10 lookups: about $0.06–0.11 |
| "People also ask" and related searches (DataForSEO results) | a few tenths of a cent per search | 5–10 searches: about $0.02–0.05 |
| AI draft (OpenAI, already connected) | depends on model and length | about $0.02–0.10 |
| Search Console (DataWise), ClickUp, the client's site | free | — |

That comes to **about $0.10–0.30 per questionnaire**. Keystone shows the estimate before running and records the
real charge in its spend ledger. I suggest a monthly cap per client, as the content module has; $5 a client would
be plenty.

Google's own Trends API is still an invite-only trial with no public pricing
([summary](https://dev.to/clearpull/google-trends-api-in-2026-five-ways-to-get-the-data-compared-3jmb)). The
free Python library most people used, pytrends, was archived in April 2025. Scraping Google Trends directly is
unreliable and against Google's terms. DataForSEO, which we already pay for, is the practical source.

## What Keystone stores

- **`qn_forms`:** client, private link, status (draft, published, answered or closed), theme, research summary,
  created and published by, expiry, and cost.
- **`qn_research`:** each signal used, with its source, period, place, date read and raw values.
- **`qn_questions`:** form, section, order, wording, help text, answer type, options, what it feeds, the signal it
  came from, and whether it was edited by a person.
- **`qn_answers`:** question, value, saved time, and checked-by and checked-at.

## Phases

1. **Research and draft:** the Questionnaires item in the left rail and its own screens, the data model, research
   job, AI draft, automatic checks, and the review and edit screen. *Done when:* a draft for a real client shows 20–30 questions, each with its signal and source date,
   and the actual cost is recorded.
2. **Theme:** the browser function, picking the theme, the adjust-and-preview screen, and contrast checks. *Done
   when:* themes for five real clients look like their sites to Lav and pass contrast checks.
3. **Client form:** the public link, autosave, progress, expiry and close, the thank-you page, and the AM email.
   *Done when:* a test client completes the form on a phone and the answers appear in Keystone. Only test links are
   used in testing.
4. **Answers to content:** check and confirm answers, and a "content this unlocks" list for each form. If the
   content module is live by then, confirmed answers become facts in its facts sheet.

Each phase ships on its own after your review, the same way Campaigns did.

## Decisions I need from you

1. **Spending:** OK to use our DataForSEO account at about $0.10–0.30 per questionnaire, with a $5-a-month cap per
   client?
2. **Photo uploads:** should clients be able to upload project photos in the form? They're very useful for GBP
   posts, but it needs file storage (for example Vercel Blob), which is a new service and possibly a monthly cost.
   Without it, the form asks for a shared folder link instead.
3. **The content module:** connect answers to its facts sheet later (it's still on hold on its own branch), or
   restart it first?
4. **Who sends the link to the client:** Keystone only creates the link, and the AM sends it themselves. Keystone
   doesn't email clients.
