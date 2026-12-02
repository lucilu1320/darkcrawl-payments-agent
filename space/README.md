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
| `DEMO_PASSCODE` | secret | The passcode reviewers type to run a live check: at least 16 characters, 10 of them different |
| `SOURCE_URL` | variable, optional | An https link to the source code; without it the link is hidden |
| `LIVE_DAILY_CAP` | variable, optional | Live checks allowed per day in all, from 1 to 200 (default 25) |

Generate the passcode with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(18))"
```

The live tab is switched off unless both keys are set and the passcode has at least 16
characters, 10 of them different. The demo tab always works.

## Limits on live checks

All of these are enforced on the server:

- **Two steps.** A fast step checks the passcode, the input, the live queue and the caps. Only
  then does it reserve a run and issue a one-use ticket. The slow step is the live run, and
  only one goes at a time.
  - At most 4 approved checks wait behind the running one; a fifth is told the queue is full,
    without spending a run.
  - A browser session holds one waiting check. Clicking again replaces it, and the replaced
    check's run is given back. A known visitor holds one waiting check across sessions; a second
    is told "You already have a check waiting."
  - A ticket stays valid for the worst wait: (research limit + analysis budget) × 5, capped at
    45 minutes. With the defaults that is 45 minutes.
  - A ticket that expires unused gives its run back, to both the page-wide count and the
    visitor's.
  - A request to join the live queue is checked when it arrives. Without an unexpired, unused
    ticket for its session, it is turned away and takes no place in the queue. The run itself
    uses up the ticket, so it can start only once.
  - A refused click never waits behind a running check, and the demo keeps working meanwhile.
- **Passcode.** It is compared in constant time, and a wrong one is answered after 1.5 seconds.
  The wait holds nothing shared, so it delays no one else. There is no lockout, so other
  people's wrong guesses can never block a right passcode. The length and variety requirement is
  what makes guessing hopeless.
- **Caps.** Each visitor gets at most 5 live checks a day, and the page allows `LIVE_DAILY_CAP`
  in all. The queue holds up to 50 waiting events, and the page's API is closed (`api_open`
  off).
- **Time.** Each run stops within the agent's own time limits: about 5 minutes of research, then
  a bounded analysis.
- **Nothing stored.** The report exists only on the page. The log holds counts, not domains,
  brands, addresses or error text. Keys never appear on the page or in the log.
- **Input.** Live checks refuse onion addresses, IP addresses, public suffixes such as gov.in or
  myshopify.com, and names that do not end in a known public suffix.

**Visitor identity.** A visitor is a salted hash of the rightmost public `X-Forwarded-For`
entry. The hosting edge adds that entry, and only private internal hops can follow it, so those
are skipped. Entries to its left can be forged by the client and are never used. A malformed
entry ends the search. IPv6 addresses are grouped by /64. Without that header, the peer address is used unless it is a private address, which
would be the proxy itself. With no usable identity, only the page-wide daily cap applies:
visitors are never put into one shared bucket. On the first request, the log records the
header's shape (a count of entries, no addresses), so this can be confirmed on the host.

**Known limits.** The counters and tickets live in memory, so a restart resets them. A restart
means a rebuild, or the Space waking from sleep.
