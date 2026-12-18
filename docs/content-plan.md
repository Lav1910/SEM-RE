# Content panel: plan

Status: **plan, for Lav's review.** Nothing is built yet. Drafted 19 Dec 2026.

## What it does

A **Content** item in the left rail, directly under Questions, with its own screens. For each client:

1. **Research topics** finds the blog topics the client's site should have but doesn't, using what people search for now.
2. **Write blog** drafts a blog on a chosen topic in the client's voice, from facts we've confirmed.
3. **Images:** the client's own photos from their shared Drive folder come first. If there aren't suitable ones, Keystone
   makes AI images, capped at $15 per client per month. Any image can be swapped or made again.
4. **Finalise blog** locks the text and images once someone on the team is happy with them.
5. **Push to the website** sends the blog to the client's WordPress site, first as a draft, then live with a separate,
   confirmed click.

## Decisions so far

| Decision | Choice |
|---|---|
| Foundation | **Build on the content module** (on the `content-module` branch, about 4,100 lines): its topic engine, blog drafting with versions, facts sheets, claims check, approved writing rules and the AI set-up with monthly caps. It moves into Keystone under the new rail item and gets Keystone's look. |
| Images | **The client's real photos from Drive first; AI images only when none fit**, capped at $15 per client per month. |
| Publishing | Proposed (not yet confirmed): **a WordPress draft first, then a separate confirmed "Publish live"**. |
| HBM security dashboard | Proposed (not yet confirmed): **WordPress first**, then the dashboard once its details are shared. |

## How it works

### 1. Research topics (one click per client)
Each candidate topic shows the evidence for it, so writers can see why it's suggested.
- **What the site already has:** its published posts (WordPress REST, else the sitemap; Keystone already reads both)
  and its service and location pages. These are compared by topic, not by exact title.
- **What people search for:** Google Trends interest and rising searches, Google's "People also ask" and related
  searches from the client's city (the same research the questionnaires use), and the client's Search Console searches.
- **Gaps:** topics with real search interest that no page on the site covers, and topics the site only touches
  briefly. The content module's keyword-clash check flags topics that would compete with an existing page.
- **Already planned:** topics already in ClickUp as content tasks are marked, not suggested again.

### 2. Write blog
- **Inputs:** the content module's drafting, from verified facts only. Facts include the client's **confirmed
  questionnaire answers** (this is questionnaire phase 4), plus the approved writing rules and words to avoid.
- **Checks:** every draft runs through the claims check. Unsupported claims are highlighted for the writer, and the
  blog can't be finalised while any are open.
- **Editing:** versions are kept, and the team can edit the text directly or ask for a rewrite of one section.

### 3. Images: the client's photos first
- **Where they come from:** the photos-folder link from the client's questionnaire (or one the AM pastes). Keystone
  lists the images in a Google Drive folder shared as "anyone with the link"; this needs a Google API key with the
  Drive API switched on, which you or Seth add to Vercel. Dropbox, OneDrive and iCloud folders show as a link for the
  team to pick from by hand at first.
- **Picking:** Keystone suggests the 2 or 3 photos that best fit the blog, from file names and an AI look at small
  previews (this counts toward the text cap, not the image cap). The team confirms them or picks others.
- **AI fallback:** only when the folder has nothing suitable, or on request. Keystone makes 2 or 3 options with
  OpenAI's image model; any one can be made again. Each image costs about $0.04–0.20, counts toward the $15 monthly
  cap, and Keystone shows the cost before making it. AI images are never presented as the client's own work: the
  alt text and the image notes say they're illustrations.
- **Alt text:** every image gets alt text, which the team can edit.

### 4. Finalise blog
- **Before finalising,** all of these must be true: the claims check passes, the facts used are verified, the images
  are chosen, and the title, meta description and URL slug are set.
- **Finalise blog** locks that version and records who finalised it and when. Any later change makes a new version
  that has to be finalised again.

### 5. Push to the website
- **Connection:** an owner adds each client's WordPress connection once: the site address, a WordPress user, and an
  application password made in WordPress for Keystone only. It's stored encrypted, the same way the ClickUp webhook
  secret is, and can be removed at any time.
- **Push as draft** uploads the images to the WordPress media library, then creates the post as a **draft** with the
  title, text, featured image, alt text, meta description and category. Keystone shows the draft's link to check.
- **Publish live** is a separate, confirmed click by an owner. Keystone then checks the live post (loads, isn't
  noindexed, has the right canonical) using the checks Keystone already has, and marks the ClickUp task if one is linked.
- **HBM security dashboard:** added as a second way to publish once we know how its backend connection works.

## Safety

- **Nothing goes live without two people's clicks:** someone finalises, then an owner publishes.
- **Every action is logged with who did it:** each draft, finalise, push and publish.
- **Facts only:** blogs use only verified facts and confirmed answers. Unsupported claims block finalising.
- **Credentials:** WordPress application passwords are entered by an owner in Keystone, stored encrypted, never
  shown again and never written to logs.
- **Spending:** every paid step shows its cost first and stays within the client's monthly caps ($25 text and research,
  $15 images).

## Phases

1. **Content in Keystone:** move the content module in (onto the current Keystone, restyled), add the Content rail item
   and screens, and connect confirmed questionnaire answers to the facts sheets.
2. **Research topics:** gap research against the site's existing posts and pages, with evidence for each topic.
3. **Write and finalise:** drafting, editing, the claims check, versions and Finalise blog.
4. **Images:** Drive photos first (once the Google API key is added), AI images as the fallback, regenerate, and alt text.
5. **Publishing:** WordPress connections, push as draft, Publish live, and the live checks. The HBM security dashboard
   follows when its details are available.

Each phase ships on its own after your review, the same way Campaigns and Questionnaires did.

## Needed from you

1. **Publishing:** confirm a WordPress draft first, then a separate "Publish live" click.
2. **HBM security dashboard:** what it is and how it connects (docs or an example), when convenient.
3. **Google API key with the Drive API**, added to Vercel by you or Seth, before phase 4.
4. **WordPress application passwords** for each client site, added by an owner in Keystone, before phase 5.
