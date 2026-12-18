# HBM content writing rules

Draft for Lav's approval (revised 2026-12-18 with the review changes). The content module edits and checks every blog and Google Business Profile (GBP) post against these rules. A draft that breaks a **hard rule** can't be approved.

## Hard rules

1. **Only verified client facts.** Every claim about the client must match a *verified* line in the client's facts sheet. This covers services, areas served, warranties, guarantees, years in business, licences, certifications, awards, memberships, financing, prices, phone, address and team names. A claim backed only by an unverified fact, or by nothing, blocks approval.
2. **Never invent warranties, guarantees or services.** No "lifetime warranty", "satisfaction guaranteed", "free estimates", "licensed and insured", "family owned" or "same-day service" unless a verified fact says so, in those words or the same meaning.
3. **No made-up proof.** No invented projects, customer quotes, reviews, ratings, statistics, prices, timelines or outcomes. Quote a testimonial only word for word from a verified fact. Don't present an AI image or a stock photo as the client's own work.
4. **No made-up local experience.** Name only the cities and areas in the client's verified service area. Don't claim an office, a showroom or projects in a place unless they're verified.
5. **Numbers need a source.** Costs, permit rules, code requirements and statistics need either a verified client range or a cited, current public source (with its name and date). Otherwise leave them out or say they vary, and explain what drives them.
6. **No guarantees of results.** Never promise outcomes such as "pass inspection", "increase your home value by X%" or "done in two weeks".
7. **Real names only.** Name an owner, author, reviewer, team member or customer only if the verified facts sheet lists that person. Never invent a person or a byline.
8. **No contact details in GBP post text.** No phone numbers, email addresses, social handles or extra web addresses in the text of a GBP post. The call goes on the post's Call button (it uses the profile's verified number) and the link goes on the post's button. Google may remove posts with unverified contact information in them.

## Local and specific

- Write for the client's real market. Use the city and service-area names, local conditions (climate, soil, terrain, HOA and permit steps), and the client's actual services and process, all from verified facts.
- Answer what a homeowner here is really asking: cost drivers, timeline, permits, materials, choosing a builder and what happens next.
- Every section must add something specific. If a paragraph would read the same for any builder in any city, rewrite it or cut it.
- Respect each client's own "words to avoid" in their facts sheet (for example "affordable" or "landscaper").

## One main keyword per post

- Each blog and GBP post targets one main keyword.
- Before a topic is used, it's checked against the client's existing posts and pages:
  - **Blocked:** the keyword nearly matches an existing page's title, path or main heading. It can only go ahead with a written reason, and the reason is logged.
  - **Flagged:** the keyword is close to an existing page. It can go ahead, and the flag stays on the item for the reviewer.

## Structure (blogs)

- **Title:** clear, specific, with the topic and, where it fits naturally, the place. No clickbait.
- **Meta description:** one or two plain sentences saying what the reader will learn. It's click copy, not a ranking lever.
- **One H1** that says what the page is about. Then H2s that each answer one real question.
- **Answer first:** start each section with the direct answer in one or two sentences, then the detail.
- **Use tables or lists** where they help, for example for comparisons, steps, cost drivers or a checklist.
- **FAQ:** 3–5 genuine questions homeowners ask, with short, direct answers. Don't repeat the body.
- **No FAQPage markup.** Keep the visible FAQ section, but don't suggest FAQPage schema: Google shows FAQ rich results only for well-known government and health sites since 2023. Suggest only schema the page really shows (usually BlogPosting), and never review or rating markup.
- **Links out:** 2–4 links to the client's own relevant service, location or project pages, with descriptive anchors. Use only real URLs from the client's site. Never "click here".
- **One link in:** name one existing page on the client's site that should link to the new post, with the exact sentence and anchor. This is an instruction for the developer who posts it. The app never edits the site.
- **Call to action:** one clear next step that matches the client's real enquiry route (estimate form, call or consultation).

## GBP posts

- Keep it short: about 80–200 words. One idea per post, such as a recent project type, a seasonal tip, a service or an offer the client really runs.
- No contact details in the text (hard rule 8). Use the button: Learn more, Book or Call.
- Link to the most relevant page on the client's site, not the homepage by default.
- **Tag the link** so GBP post clicks show separately in GA4:
  `?utm_source=google&utm_medium=organic&utm_campaign=gbp&utm_content=post-YYYY-MM-short-topic`
  This matches the tags already on Nordic's profile website link (`utm_campaign=gbp&utm_content=website`), so profile and post clicks sit under the same campaign. Anderson's and Bulger's profile website links have no tags today. Tagging them with `utm_content=website` would be a change to the profile, so it's only a suggestion for the AM.
- No keyword-stuffed text, no prices or offers the client hasn't approved, and no "best in [city]" claims.

## Voice

- Plain, confident, helpful. Write like an experienced builder explaining things to a homeowner.
- Short sentences. Active voice. Use "you" for the homeowner and the client's name or "we" for the business, consistently.
- US English for US clients and Canadian English for Canadian clients, with their own units, terms and currency.

## Banned generic AI phrasing

Don't use these or close variants:

- "In today's fast-paced world", "In the ever-evolving landscape", "When it comes to"
- "Look no further", "Whether you're X or Y, we've got you covered"
- "Dream home come true", "Elevate your space", "Unlock the potential", "Take it to the next level"
- "Seamless", "Nestled", "Boasts", "Delve", "Embark", "Navigate the complexities", "A testament to", "Tapestry"
- "It's important to note that", "It's worth noting", "At the end of the day", "Rest assured"
- "Not only X but also Y" as a habit, lists of three by reflex, and a summary paragraph that only repeats the post
- Exclamation marks in body copy, and emoji

## Images

- Image generation is switched off for now (creative team only). When images come back: the client's own project photos come first, AI images are labelled as AI inside the app and never shown as the client's completed project, and every approved image gets plain alt text.

## Before approval (checklist)

- [ ] Every client claim matches a verified fact
- [ ] Every person named is in the verified facts
- [ ] No banned phrases, and no contact details in GBP post text
- [ ] Local details are real and in the verified service area
- [ ] Numbers are sourced or left out
- [ ] Links point to real pages on the client's site; GBP links carry the UTM tags
- [ ] The incoming-link instruction names a real page, sentence and anchor
- [ ] The CTA matches the client's real enquiry route
