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

## Secrets and variables (Space settings, never in files)

| Name | Kind | What it is |
|---|---|---|
| `DARKCRAWL_API_KEY` | secret | DarkCrawl API key |
| `ANTHROPIC_API_KEY` | secret | Anthropic API key for Claude |
| `DEMO_PASSCODE` | secret | The passcode reviewers type to run a live check: at least 16 characters |
| `SOURCE_URL` | variable, optional | An https link to the source code; without it the link is hidden |
| `LIVE_DAILY_CAP` | variable, optional | Live checks allowed per day in all, from 1 to 200 (default 25) |

Generate the passcode with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(18))"
```

The live tab is switched off unless both keys are set and the passcode has at least 16
characters. The demo tab always works.

## Limits on live checks

All of these are enforced on the server:

- **Two steps.** A fast step checks the passcode, the input and the caps, then issues a one-use
  ticket that expires after two minutes. Only a valid ticket starts the slow step, the live run.
  One live run goes at a time. A refused click never waits behind a running check, and the demo
  keeps working meanwhile.
- **Passcode.** It is compared in constant time, and a wrong one is answered after 1.5 seconds.
  The wait holds nothing shared, so it delays no one else. There is no lockout, so other
  people's wrong guesses can never block a right passcode. The length requirement is what makes
  guessing hopeless.
- **Caps.** Each visitor gets at most 5 live checks a day, and the page allows `LIVE_DAILY_CAP`
  in all. The queue holds up to 50 waiting events, and the page's API is closed (`api_open`
  off).
- **Time.** Each run stops within the agent's own time limits: about 5 minutes of research, then
  a bounded analysis.
- **Nothing stored.** The report exists only on the page. The log holds counts, not domains,
  brands, addresses or error text. Keys never appear on the page or in the log.
- **Input.** Live checks refuse onion addresses, IP addresses, public suffixes such as gov.in or
  myshopify.com, and names that do not end in a known public suffix.

**Visitor identity.** A visitor is a salted hash of the rightmost `X-Forwarded-For` entry, which
is the one the hosting edge adds; entries to its left can be forged. IPv6 addresses are grouped
by /64. Without that header, the peer address is used unless it is a private address, which
would be the proxy itself. With no usable identity, only the page-wide daily cap applies:
visitors are never put into one shared bucket. On the first request, the log records the
header's shape (a count of entries, no addresses), so this can be confirmed on the host.

**Known limits.** The counters and tickets live in memory, so a restart resets them. A restart
means a rebuild, or the Space waking from sleep.
