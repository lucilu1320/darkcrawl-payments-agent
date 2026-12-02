---
title: DarkCrawl AI Agent for Payments
colorFrom: gray
colorTo: indigo
sdk: gradio
sdk_version: 6.33.0
python_version: "3.13"
app_file: app.py
pinned: false
short_description: Dark-web signals turned into payment-risk actions
---

# DarkCrawl AI Agent for Payments: try it

Give it a merchant's domain. The agent searches DarkCrawl's dark-web data (leak sites, stored
onion pages, Telegram channels), with Claude choosing the follow-up searches. It turns what it
finds into a short, prioritised list of payment-risk actions, and each action cites its evidence.

- **Demo (no keys):** a made-up merchant on synthetic data with recorded model answers. It makes
  no live calls, and it produces the same report as `payments-agent check shopwave.example --demo`.
- **Live check:** a real merchant domain, against DarkCrawl and Claude. It needs the review
  passcode.

Results come from DarkCrawl's dark-web data. A listing is a claim, not proof, and "not found" does
not mean safe.

## Secrets (Space settings, never in files)

| Secret | What it is |
|---|---|
| `DARKCRAWL_API_KEY` | DarkCrawl API key |
| `ANTHROPIC_API_KEY` | Anthropic API key for Claude |
| `DEMO_PASSCODE` | The passcode reviewers type to run a live check |
| `LIVE_DAILY_CAP` (optional variable) | Live checks allowed per day in all, from 1 to 200 (default 25) |

The live tab is switched off unless all three secrets are set. The demo tab always works.

## Limits on live checks

All of these are enforced on the server:

- The passcode is compared in constant time. Five wrong passcodes within an hour lock that
  visitor out for an hour.
- Each visitor gets at most 5 live checks a day, and the page allows `LIVE_DAILY_CAP` in all.
  Only one check runs at a time, and at most 5 more wait in the queue.
- Each run stops within the agent's own time limits: about 5 minutes of research, then a bounded
  analysis.
- Nothing is stored. The report exists only on the page. The log holds counts, not domains,
  brands, addresses or error text. Keys never appear on the page or in the log.
- Live checks refuse onion addresses, IP addresses, hosting-platform suffixes such as
  myshopify.com, and names that do not end in a known public suffix.

**Known limits.** The counters live in memory, so a restart (a rebuild, or the Space waking from
sleep) resets them. A visitor is identified by a salted hash of the address the page sees. If the
hosting proxy hides visitors' addresses, visitors share one identity. The per-visitor limits then
act as page-wide limits: stricter, never looser.
