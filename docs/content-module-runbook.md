# Content module: how to run it (one page)

Keystone's content module tracks blogs and Google Business Profile (GBP) posts per client, suggests topics, writes drafts and checks every claim against the client's verified facts. It runs as its own **staging app on your laptop**, on a **copy** of Keystone's database (a Neon branch). It never touches live Keystone, never writes to ClickUp, and never posts anything to a client's site.

## 1. One-time setup (about 10 minutes)

1. **Get access from Lav:**
   - Your Keystone login (an @homebuildermarketers.com account).
   - The `content-module` branch of the Keystone repo.
   - The connection string for the **content-staging** Neon branch. Never use the live database.
2. **Get the code:**
   ```bash
   git clone <the Keystone repo> && cd Keystone && git checkout content-module
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```
3. **API keys.** Run `.venv/bin/python setup_keys.py` and type each key yourself: OpenAI and Perplexity are the ones this module uses. Keys stay in `~/.config/hbm-aeo/keys.env` on your laptop and never go in the repo.
4. **Create `.env` in the Keystone folder** with these two lines:
   ```
   DATABASE_URL=<the content-staging branch connection string>
   COMMAND_CENTER_EMAILS=<your @homebuildermarketers.com email>
   ```
   `.env` is git-ignored: never commit it. `COMMAND_CENTER_EMAILS` makes you an admin on *your* staging copy.

## 2. Start it

```bash
.venv/bin/python content_serve.py
```

It takes about 25 seconds, then prints `Content staging on http://127.0.0.1:8110/content`.

- **Check the database line first.** The terminal prints the database host it connected to. Confirm it's the staging branch.
- **Sign in** at `http://127.0.0.1:8110/login`. Your normal Keystone password works. If you use "Email me a sign-in code" instead, no email is sent: the code prints in the terminal.
- **Stop it** with Ctrl+C. Nothing runs in the background while it's off.

## 3. Do the work (Content in the left rail)

1. **All clients:** red, amber and green for this month's blogs and GBP posts, with "items behind" on each card.
   - Red means two or more items are behind their target dates, or one is a week late, or the month ended short.
   - Only pilot clients (Anderson, Bulger and Nordic) have AI switched on.
2. **Open a client, then Facts sheet:**
   - Verify the facts you can stand behind.
   - Business facts are marked **AM**: service area, years and projects, licences and memberships, warranties, and prices. Only the client's AM can verify those (an admin, if the client has no AM).
   - Check each fact against its linked source before verifying it, and verify only what the source actually says. For example, "permits are part of pre-construction prep" doesn't mean "we handle your permits".
   - Rejected and edited facts are logged. An edited fact goes back to unverified.
   - **Words this client never wants used:** set on the client page, under Settings (an admin only). Any of them in a draft blocks approval, including plurals and hyphenated forms.
3. **Topic ideas, then Suggest:** one Perplexity search and one OpenAI ranking, a few cents.
   - Every idea shows its reasons and source labels. SE Ranking is switched off for now.
   - **Keyword clash: blocked** means it nearly matches an existing page: pick it only with a written reason, which is logged. **Close to an existing page** is a warning.
   - Press **Use this topic** to create the item.
4. **On the item page, press Write the first draft.** It runs draft, edit and check on OpenAI (1–2 minutes), and the cost shows after.
   - **Automated checks:** green is backed by a verified fact or a named source, amber needs a fact verified, and red has nothing behind it. Any amber or red claim, or a rules problem it finds, blocks approval.
   - **"Automated checks passed" is not a full rules review.** Some rules aren't checked automatically: place names against the verified service area (rule 4), whether links go to service, location or project pages, US or Canadian English, and others. The item page and the Writing rules page list what's checked and what still needs a reviewer.
   - **Fixing a draft:** verify the facts it needs, then press **Check again**. Or type a note and press **Write a new version**. Every version is kept with its cost and model.
   - **Read the copy as well as the check.** With nothing verified, the writer may turn a claim into a question for the reader ("ask whether…"). The check passes, but the copy isn't usable yet: verify the facts and write a new version.
5. **AM review, client review, approval and ClickUp updates** come in the next phase. For now, a draft that passes the check is the end point.

## 4. Drafting outside the app (Claude Code, Codex)

1. **Create a token:** in Keystone, go to Account, then the AI tab, and create an access token.
2. **List what's owed:**
   ```bash
   curl -H "Authorization: Bearer <token>" http://127.0.0.1:8110/content/api/owed
   ```
   Each item comes with its topic, facts (with their status), the approved writing rules, the site's real URLs and the JSON shape to return.
3. **Send the draft back.** `post_to` is the address that item's entry in the list gives you:
   ```bash
   curl -X POST -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
     -d '{"draft": {...}, "model": "claude-code"}' <post_to>
   ```
   It goes through the same check and versioning, and the answer includes the check result.

## 5. Limits and rules

- **Costs:** each client has a monthly cap of $25 for text and $15 for images. Every AI call and its cost is listed under **AI models and costs**.
- **Images:** off (creative team only).
- **Writing rules:** under **Writing rules**. Drafts use the approved version only. Changing `docs/content-writing-rules.md` needs approving again.
  - **Approving:** the button names the version on screen ("Approve version …"), and only that version can be approved.
  - **Stale pages:** a page opened before the rules changed is refused. Reload and read the new version first.
  - **History:** every approval and refusal is listed on the page, with the signed-in account it came from.
  - **Rule 8 (no contact details in GBP post text)** is HBM's conservative choice. Google may remove posts with *unverified* contact details, so the call goes on the Call button instead.
- **Never:**
  - push to `main` or deploy
  - commit `.env`
  - point `DATABASE_URL` at the live database
  - post a draft to a client's site

## 6. If something's off

- **"We couldn't find that page" (404):** you're not signed in on this app, or you have no content role. Ask Lav to add you on **Team and roles**.
- **"Approve the writing rules first":** the rules changed since they were approved.
- **"Nothing was approved: this page showed version …":** the rules changed after you opened the page. Reload, read the current version, and approve it if it's right.
- **"Pilot clients only":** an admin ticks **Pilot client** on the client page.
- **"cap … is used up":** the client hit its monthly AI cap. An admin can change caps on **AI models and costs**.
- **The facts check won't pass:** read the red and amber claims. Usually a fact needs verifying, or the claim should come out of the draft.
