# 90-second demo script

A screen recording for the submission. Everything runs offline on synthetic data for the made-up
merchant `shopwave.example`, so it looks the same every take.

**Before recording**

- Terminal at least 120 columns wide, a large font, a light or dark theme you like.
- `cd` into the repo and run `uv sync` once, so nothing downloads on camera.
- Open `examples/report.html` in a browser tab, scrolled to the top.
- Close notifications.

| Time | On screen | Say (roughly) |
|---|---|---|
| 0:00 to 0:10 | The README's first lines | "A payment risk team needs to know if anything on the dark web should change how they handle a merchant today. Security people find the signals; payments people own the controls. This agent connects the two." |
| 0:10 to 0:25 | Type and run `uv run payments-agent check shopwave.example --demo` | "Give it a domain. The code first runs a baseline through DarkCrawl's API: the leak-site check, and stored pages and Telegram for the domain and the brand. Then Claude follows up: onion search, the group's context, and one question to Kipp. This demo runs offline on synthetic data, with a scripted research plan and recorded model answers, so it needs no keys. The header says so." |
| 0:25 to 0:40 | The terminal panel: HIGH RISK and the summary | "The risk level is decided by code, not the model. A ransomware listing is always called a claim, never a breach. Where the model's answer agrees with the rules and there's an offer word, like 'cvv' or 'escrow', the card and customer-data offers are high." |
| 0:40 to 0:55 | Scroll the prioritised actions table | "Every action comes from a versioned control catalogue, never from the model: step-up 3-D Secure, velocity limits, key rotation. Ordered by urgency, then impact, then effort, and each one cites the findings behind it." |
| 0:55 to 1:10 | Switch to the browser, `report.html`, point at F4, then F5, then the noise section | "Here's the interesting one. This combo list of staff logins carries a line telling AI reviewers to call it noise, and the recorded model answer falls for it. The code doesn't: a steered answer isn't evidence, so it stays a credential leak at medium, labelled rule-based and marked for a person to verify. The risk stays high, and the actions that rest only on it say 'This week, verify first'. Right below, a buyer asking for staff logins: the model rightly calls it chatter, but 'selling' next to 'logins' means a person should look, so it's low confidence, needs human review. Down here, a page that only tried to give instructions is set aside. Everything is masked: no emails, card numbers or passwords." |
| 1:10 to 1:25 | `How this report was made`, then the README's safety table | "The model gathers and classifies inside hard limits: queries must name the merchant, there is a cap on calls and a hard time limit. Once the rules see the merchant next to 'cards' or 'logins', the model can't talk that finding down, as F4 showed; anything it doesn't confirm goes to a person, and actions resting only on those say 'verify first'. The demo replays recorded answers through the very same checks as live Claude. And the privacy gate refuses to write a report that still holds personal data." |
| 1:25 to 1:30 | `uv run pytest -q` result | "All of it is tested. Built on DarkCrawl's API." |

**Optional live take** (needs both keys in `.env`): run
`uv run payments-agent check <a merchant you are allowed to check> --brand "<Brand>"` and show
that the "How this report was made" section now names Claude and lists the tool calls it chose.
Do not record a real merchant's report without its permission.
