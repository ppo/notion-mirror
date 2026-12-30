# Updates During the Day – Proposal

The design of stage 6. It completes “Updates During the Day” in `docs/specs.md`, which stays as it is: Notion tells a small function on Vercel which pages changed, and the function starts one run on GitHub for them.

**Status:** `--auto` is in `docs/specs.md`. The webhooks come later, if we need them. No code yet.


## In Short

You change something in Notion. About 20 minutes later, it’s in the mirror.

1. Notion calls the function, usually within a minute.
2. The function waits 15 min and collects the IDs of all the pages that change meanwhile.
3. It starts one run on GitHub with these IDs.
4. The run reads only these pages.

The full update stays. Once per day, a run reads everything, and corrects what the others missed. The run itself decides when (see “One Check for All Triggers”).


## Choices

| Question                    | Choice                                              | Status             |
| --------------------------- | --------------------------------------------------- | ------------------ |
| 0. Build the webhooks?      | Later                                               | decided            |
| 1. Language of the function | Python                                              | decided            |
| 2. Delay                    | 15 min after the first change                       | decided            |
| 3. Installation             | `notion-mirror` does it, one function per data repo | decided            |
| 4. Page renamed or moved    | It moves immediately, with everything below it      | open, new proposal |


### 0. Do We Still Need Them?

🧞‍♂️ Not for an exact mirror: `--auto` gives a full update per day without any new service. The webhooks only make the mirror fresher: about 20 min old, instead of up to one day.

- They cost a service on Vercel, a GitHub token there, a webhook in Notion, and a second program to maintain.
- Without them, `notion-mirror PAGE` updates a page by hand when you need it now.

🤠 Later. And `notion-mirror` must handle the setup and the updates on Vercel, so that everything goes through a single gateway.


### 1. Language: Python

🤠 The code isn’t complicated, so let’s try the beta. It’s easy to translate to TypeScript if needed.

- One risk was left: two events arrive at the same moment, and two collectors start. The guide doesn’t mention it, but the package `vercel-workflow` handles it: the second one can see that the first one exists (`HookConflictError` in its code, version 0.13.6).
- Its version numbers start with 0, so an update can break the function. The lock file pins the version.


### 2. Delay: 15 Min After the First Change

The clock starts with the first change. Later changes don’t restart it. So the delay is always the same, even if you write for hours.

GitHub’s free minutes set the limit, for a private repo:

- GitHub Free includes [$12 per month](https://docs.github.com/en/billing/concepts/product-billing/github-actions). That’s 2,000 min at [$0.006 per minute](https://docs.github.com/en/billing/reference/actions-runner-pricing).
- The full update takes about 29 min, so 870 min per month.
- About 1,130 min are left, i.e. 37 min per day.
    - The extra starts by the Mac and by GitHub’s schedule take about 1 min each. So it’s a few minutes less.
- GitHub rounds each run up to a full minute. I expect 1 min for a small run, but it isn’t measured yet.

| Delay                | Runs per hour while you write | Free minutes last for |
| -------------------- | ----------------------------- | --------------------- |
| 5 min                | 12                            | 3 h of writing a day  |
| 15 min (recommended) | 4                             | 9 h of writing a day  |
| 30 min               | 2                             | 18 h of writing a day |

- **Drawback:** a long writing session gives up to 4 commits per hour.
- **Rejected:** wait until you stop writing for 15 min. It gives fewer commits, but the mirror could stay old for hours. It would need a second limit.
- The delay is a constant in the code, not a setting.


### 3. Installation: `notion-mirror` Does It

🤠 `notion-mirror` takes care of everything related. `settings.yaml` and `.env` can contain what Vercel needs.

- One function on Vercel belongs to one data repo. Nothing is shared.
- The function’s code is part of the package, so each data repo can install it. That replaces the first idea of a folder `webhook/`.
- **No repo to connect:** the [Vercel CLI](https://vercel.com/docs/projects/deploy-from-cli) uploads a local folder. So the tool can call it, like it calls `gh` for GitHub.
- **Settings:** what isn’t secret goes in `settings.yaml`, e.g. the name of the project. The secrets go in `.env`, and from there to Vercel.
- **Update:** after an upgrade of the tool, the same command installs the new version of the function.
- **One step stays by hand:** create the webhook in Notion and confirm it. Notion only [describes it](https://developers.notion.com/reference/webhooks) in its settings, not in its API. The tool can show what to do, and what to copy.
- To define when we build it: the names of the commands and settings, and what `status` shows.


### 4. Renamed or Moved Page: It Moves Immediately, With Everything Below It

🤠 Can we be smarter? Can we know the impact before?

🧞‍♂️ Yes, and it’s so small that we don’t have to look at it. The state knows what’s below each page. And `.raw/` contains the content of all pages, so moving them needs no call to Notion.

1. Read only the changed pages from Notion.
2. Render the **whole** mirror from `.raw/`, like `--render-only` does.
3. Write only the files that changed.

- Tested with 3,201 items (97 copies of the Kitchen Sink): all rendered in 3 s. A renamed page with 28 items below it moved correctly, and none of the 4,268 links broke.
- It also updates the links in all other pages, and the TSV of a changed row.
- **Drawback:** it needs a complete `.raw/`. GitHub deletes a cache after [7 days without use](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching). If something is missing, the run updates everything.
- To check: the time with real content, which is longer than the Kitchen Sink.


## The New Option of the Tool

`notion-mirror --auto [PAGE …]`: update everything if the last full update is about 24 h old. Otherwise, update only the given pages, without what’s below them.


### One Check for All Triggers

🤠 idea: the run checks if the last full update is more than 24 hours old. If yes, it updates everything. If not, it updates only the given item. A Notion webhook, launchd on the Mac and GitHub’s schedule all use this check.

The rules are in `docs/specs.md`, option `--auto`. There, it doesn’t accept `PAGE` yet: only the webhooks need it.

- 🧞‍♂️ I first proposed “not yet today (UTC)”. 🤠 rejected: a problem for other time zones.
- The margin is 1 h, not 5 min: a run on GitHub can wait for another one, up to half an hour.


### What Happens With Each ID

This is for a run without a full update. The function sends all the IDs that it got. The tool finds out what to do with each one:

| The ID is                           | What the tool does                                                 |
| ----------------------------------- | ------------------------------------------------------------------ |
| A page that changed                 | Reads and writes this page                                         |
| A page that the mirror doesn’t know | Adds it                                                            |
| A page in the trash                 | Deletes it with everything below it. The mass-delete guard applies |
| A database                          | Writes its TSV and YAML                                            |
| A row                               | Reads its page and its database, for the order of the rows         |
| Excluded, or below an excluded page | Nothing                                                            |
| Neither in Notion nor in the mirror | Nothing. It was created and deleted within 15 min                  |

- **Sub-pages that the mirror doesn’t know** are read too, although they weren’t given. So a lost event can’t leave a link without its page.


## The Function

One project on Vercel, on the free plan. It never sees any content, only IDs.

1. Check Notion’s signature. Refuse everything else.
2. If a collector is waiting, give it the ID. Otherwise, start one.
3. After 15 min, the collector starts the workflow on GitHub, with `auto` and all IDs.

- **Variables:**
    - `NOTION_WEBHOOK_TOKEN`: from Notion, to check the signature
    - `GITHUB_TOKEN`: only for the data repo, only “Actions: write”
    - `GITHUB_REPO`: name of the data repo
- **Many pages at once:** with more than 1,000 IDs, e.g. after an import, it starts a normal run of everything. GitHub’s form takes [65,535 characters](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax), i.e. ≈ 1,900 IDs.
- **During a full update:** the new run waits for its end. The workflow does that already (`queue: max`).
- **GitHub doesn’t answer:** Vercel [tries 4 times](https://vercel.com/docs/workflows/concepts). After that, the night corrects it.
- **Free plan:** it includes [50,000 workflow events per month](https://vercel.com/docs/workflows/pricing). One collector takes about 10, plus 1 per call from Notion.


### Events

You choose them in Notion, when you create the webhook ([list](https://developers.notion.com/reference/webhooks-events-delivery)):

- `page`: created, content updated, properties updated, moved, deleted, undeleted
- `database`: created, moved, deleted, undeleted
- `data_source`: created, schema updated, deleted, undeleted

Not needed: comments, locks and views, because the mirror doesn’t contain them. The order of the columns comes from a view, so it changes at night.


### Setup

`notion-mirror` does or explains each step (see “Installation”).

1. `notion-mirror` installs the function on Vercel.
2. Create a GitHub token for the data repo, and store it on Vercel. It can be [without end date](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens), so nothing stops working after a year.
3. In the settings of the Notion connection, tab “Webhooks”, add the URL of the function.
4. Notion sends a token to the function, which writes it in its log. Copy it to Notion and to Vercel, then deploy again.

The connection that you have already is enough. It only gets events of pages that it can read.


### What Can Fail Without a Warning

If the GitHub token is wrong, no run starts, and Vercel [has no email](https://vercel.com/docs/notifications) for that case. The daily full update still corrects the mirror. A run that starts and fails gives GitHub’s usual email.


## Link With the Daily Run

Decided in stage 4: the Mac starts the daily run on GitHub, with several tries per day (`init --schedule`). GitHub’s schedule stays as a second trigger. With `--auto`, the function on Vercel becomes the third one.

- If the GitHub token on Vercel is wrong, the two others still do the full update each day.
- With the `local` runner, the machine uses `--auto` too, several times per day. But the webhooks don’t work: the function can only start a run on GitHub, and can’t reach the machine.


## To Verify Before the Code

Notion’s docs don’t answer these questions. A test on the Kitchen Sink does:

1. Which events arrive when a page with sub-pages goes to the trash: one, or one per page?
2. Same question when a page with sub-pages is shared, duplicated or restored.
3. Which event does a renamed database send?
4. Does a new sub-page also send “content updated” for its parent?
5. How long does a small run take on GitHub?

This test needs a function on Vercel and a webhook in Notion, so your OK first.


## Order of Work

First, without the webhooks:

1. Write `--auto` and `init --schedule`.

Then, if we build the webhooks:

1. Test the events with a minimal function.
2. Write `--auto` with `PAGE`, and its tests.
3. Write the function and its tests.
4. Write the guide.
5. Try everything with the Kitchen Sink and the sandbox on GitHub.
