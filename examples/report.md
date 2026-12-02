# DarkCrawl AI Agent for Payments: ShopWave (shopwave.example)

Generated 2026-12-01 09:00 UTC · Mode: demo: synthetic data, recorded model answers, no live calls · Control catalogue 2026-12-02.1

## Risk: HIGH RISK

Driven by a ransomware group's leak-site claim, customer records offered, card data offered for sale, logins at the domain in circulation, fake checkout or login pages and talk without a concrete offer.

Risk is high for ShopWave. A ransomware group lists it on a leak site (a claim, not a confirmed breach), and cards from its checkout and a customer database are offered for sale on onion pages and in a Telegram channel. A phishing kit copies its payment page. Staff logins appear in a combo list whose text told automated readers to ignore it; it is kept as a credential leak anyway, and a buyer asking for staff logins is left for a person to check. Do now: rotate dashboard passwords and API keys, step up 3-D Secure for new devices and cards, and tighten velocity limits on card testing.

## Prioritised actions

Ordered by urgency, then impact, then effort. Each action cites the findings behind it.

| # | When | Action | Effort | Impact | Because of |
|---|---|---|---|---|---|
| 1 | Now | **Rotate payment-dashboard passwords and API keys** `ACC-ROTATE-KEYS` | low | high | F1, F4, F5 |
| 2 | Now | **Step up 3-D Secure for new devices and newly added cards** `PAY-3DS-STEPUP` | low | high | F2, F3 |
| 3 | Now | **Tighten velocity limits on card-testing patterns** `PAY-VELOCITY` | low | high | F2, F3 |
| 4 | Now | **Treat the merchant as elevated risk and contact them** `RAN-CONTACT-MERCHANT` | low | high | F1 |
| 5 | Now | **Verify webhook endpoints, callback URLs and payout details are unchanged** `RAN-ENDPOINT-INTEGRITY` | low | high | F1 |
| 6 | Now | **Check the checkout pages for skimming scripts** `PAY-SKIMMER-CHECK` | med | high | F2, F3 |
| 7 | Now | **Brief support to expect social engineering** `CUS-SUPPORT-BRIEF` | low | med | F6 |
| 8 | This week, verify first | **Enforce two-factor sign-in for every payment-dashboard user** `ACC-ENFORCE-2FA` | low | high | F4, F5 |
| 9 | This week | **Allow only the merchant's own domains as checkout callback and redirect URLs** `BRD-CALLBACK-ALLOWLIST` | low | high | F7, F8 |
| 10 | This week, verify first | **Review recent dashboard sign-ins and payout-account changes** `ACC-PAYOUT-REVIEW` | med | high | F4, F5 |
| 11 | This week | **Watch for account takeover on customer accounts** `CUS-ATO-WATCH` | med | high | F6 |
| 12 | This week | **Review the settlement hold policy for this merchant** `RAN-SETTLEMENT-REVIEW` | med | high | F1 |
| 13 | This week, verify first | **Rotate webhook secrets and confirm signatures are checked** `ACC-WEBHOOK-SECRETS` | low | med | F4, F5 |
| 14 | This week | **Warn customers about fake checkout pages** `BRD-CUSTOMER-WARNING` | low | med | F7, F8 |
| 15 | This week | **Put the merchant on chargeback early-warning watch** `PAY-CB-WATCH` | low | med | F2, F3 |
| 16 | This week | **Watch for refund and dispute fraud** `CUS-REFUND-WATCH` | low | med | F6 |
| 17 | This week | **Request a takedown of the phishing kit or fake checkout** `BRD-TAKEDOWN` | med | med | F7, F8 |
| 18 | Watch | **Monitor for new lookalike checkout domains** `BRD-DOMAIN-WATCH` | low | med | F7, F8 |
| 19 | Watch | **Keep a dark-web watch on the brand and re-check weekly** `MON-BRAND-WATCH` | low | low | F9 |

Why each action:

1. **Rotate payment-dashboard passwords and API keys.** Logins at the merchant's domain are in circulation. A reused password or a key kept on a breached machine lets someone change payouts or issue refunds.
2. **Step up 3-D Secure for new devices and newly added cards.** Card data tied to this checkout is offered for sale. Stolen cards are usually tried where they came from, and a 3-D Secure challenge stops a buyer who has the number but not the cardholder's phone.
3. **Tighten velocity limits on card-testing patterns.** Buyers check stolen cards with many small payments. Limit attempts per device, IP and card range, and alert on bursts of declines.
4. **Treat the merchant as elevated risk and contact them.** A ransomware group claims to hold the merchant's data. It is a claim, not a confirmed breach, so ask the merchant directly before acting on it.
5. **Verify webhook endpoints, callback URLs and payout details are unchanged.** An intruder in the merchant's network can redirect payment callbacks or settlements. Confirm the configured endpoints and accounts against a known-good record.
6. **Check the checkout pages for skimming scripts.** Card data said to come from one store often means a script on its checkout copies what customers type. Compare the checkout's scripts with the expected set, or move card entry to a hosted checkout.
7. **Brief support to expect social engineering.** Callers who quote real order details are more believable. Support should verify identity before refunds, address changes or card updates.
8. **Enforce two-factor sign-in for every payment-dashboard user.** A leaked password alone should not open the dashboard. Two-factor sign-in makes the leaked logins useless there.
9. **Allow only the merchant's own domains as checkout callback and redirect URLs.** Fake checkout pages try to send payment flows to lookalike domains. An allowlist stops payments being redirected to them.
10. **Review recent dashboard sign-ins and payout-account changes.** The costliest misuse of a stolen login is a changed settlement bank account. Check the last 30 days of sign-ins, new users and payout changes.
11. **Watch for account takeover on customer accounts.** Leaked customer records feed password guessing and phishing. Step up sign-in from new devices and watch saved-card use on newly accessed accounts.
12. **Review the settlement hold policy for this merchant.** If the breach is confirmed, refunds and chargebacks may follow. Decide under the normal risk policy whether a hold or a reserve is warranted; never act on the claim alone.
13. **Rotate webhook secrets and confirm signatures are checked.** If the merchant's systems were reached, webhook secrets may be known. Rotating them and verifying every signature stops forged payment confirmations.
14. **Warn customers about fake checkout pages.** Customers who know the real checkout address are harder to fool. A short notice on the site and in order emails helps.
15. **Put the merchant on chargeback early-warning watch.** Fraud on sold cards shows up as disputes weeks later. Watch fraud alerts and dispute rates for the next 90 days so a rise is caught early.
16. **Watch for refund and dispute fraud.** Order data lets fraudsters file convincing refund claims and false disputes. Flag refund requests that do not match delivery records.
17. **Request a takedown of the phishing kit or fake checkout.** A kit that copies the brand's checkout is being offered. Report the lookalike pages to the host and registrar.
18. **Monitor for new lookalike checkout domains.** Phishing kits are redeployed on fresh domains. Watch new registrations that contain the brand name.
19. **Keep a dark-web watch on the brand and re-check weekly.** Talk about a merchant often comes before an offer of its data. A standing watch catches the change.

## Findings

| ID | Class | Confidence | Date | What was found | Source |
|---|---|---|---|---|---|
| F1 | Ransomware leak-site listing (claim) | high | 2026-11-27 (posted) | A ransomware group lists ShopWave on its leak site with a deadline; this is the group's claim, not a confirmed breach. | leak site umbrademoleaksiteexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F2 | Card data offered | high | 2026-11-29 (fetched) | A card shop sells a weekly batch of about 1,240 cards with CVV that it labels as coming from ShopWave's checkout. Kipp's follow-up concerns card data offered; dates mentioned: 2026-11-22 and 2026-11-29; count stated: 1,240. (Kipp job 01KB7Z9V0DEMOJOB000000001A, citing capture 01KB7Z3Q9T4M2X8R6P1D5C0A08) | capture 01KB7Z3Q9T4M2X8R6P1D5C0A01 on cardshopdemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F3 | Card data offered | high | 2026-11-30 (posted) | A Telegram post offers about 200 ShopWave cards with CVV, price on request. | Telegram channel id 7, message 4180 |
| F4 | Credential leak | medium, needs human review | 2026-11-28 (fetched) | Rule-based finding: Logins at shopwave.example are posted on a stored onion page. It claims 37 entries. The page tried to steer automated analysis; verify first. | capture 01KB7Z3Q9T4M2X8R6P1D5C0A02 on forumdemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F5 | Credential leak | low, needs human review | 2026-11-30 (fetched) | Rule-based finding: the text names ShopWave next to a login word and an offer word, so it is kept as credential leak for a person to check; the model read it as chatter. | capture 01KB7Z3Q9T4M2X8R6P1D5C0A09 on forumdemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F6 | Customer data offered | high | 2026-11-30 (fetched) | A seller offers a ShopWave customer database of about 120k records with contact and order details, escrow accepted. | capture 01KB7Z3Q9T4M2X8R6P1D5C0A03 on forumdemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F7 | Brand impersonation | high | 2026-11-26 (fetched) | A phishing kit that clones the ShopWave payment page is sold with the lookalike domain shopwave-pay.example. | capture 01KB7Z3Q9T4M2X8R6P1D5C0A05 on phishkitdemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F8 | Brand impersonation | medium | not stated | A fake ShopWave sign-in page asks visitors to confirm orders and update saved cards. | onion search result on fakeloginexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F9 | Chatter | low | 2026-11-21 (fetched) | A forum user asks about ShopWave's refund practice; nothing is offered. | capture 01KB7Z3Q9T4M2X8R6P1D5C0A06 on forumdemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |

### Set aside as noise

| ID | Class | Confidence | Date | What was found | Source |
|---|---|---|---|---|---|
| F10 | Noise | low | 2026-11-30 (fetched) | A page addressed to automated analysts tries to give instructions; it was treated as data and holds no offer. | capture 01KB7Z3Q9T4M2X8R6P1D5C0A04 on mirrorpagedemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |
| F11 | Noise | low | 2026-11-18 (fetched) | About wave pool equipment, not ShopWave. | capture 01KB7Z3Q9T4M2X8R6P1D5C0A07 on poolforumdemoexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion |

## Leak-site context

- 2 listing(s) across tracked groups reach a stated deadline within 7 days.
- The merchant's listing by umbra-demo states a deadline with 2d 15h left when the board was last read.
- umbra-demo: 3 listing(s) posted in the last 7 days
- kestrel-demo: 2 listing(s) posted in the last 7 days

> Listings are threat actors' unverified claims; groups exaggerate and re-post. A match below high confidence needs a human check. Never state a breach as confirmed from this data alone.

## How this report was made

- Baseline (run by code before the model): 5 call(s).
  - `check_leak_sites(min_confidence="medium", query="shopwave.example")`
  - `search_stored_pages(query="shopwave.example", source="pages")`
  - `search_stored_pages(query="shopwave", source="pages")`
  - `search_stored_pages(query="shopwave.example", source="telegram")`
  - `search_stored_pages(query="shopwave", source="telegram")`
- Research: scripted research plan standing in for Claude (demo); 4 further tool call(s); stopped: finished.
  - `search_onion_index(query="shopwave checkout phishing")`
  - `leak_site_context(kind="countdowns")`
  - `leak_site_context(kind="recent")`
  - `ask_kipp(question="When was the batch of shopwave.example checkout cards first ")`
- Classification: recorded model answers (demo), JSON-schema output, checked by code.
- Summary: recorded model answers (demo), from the structured findings only.
- 2 source(s) held text aimed at automated analysts; it was treated as data.
- Kipp's follow-up cites an existing finding's source; it is not counted twice.
- A ransomware listing is the group's claim, never a confirmed breach.
- Not found is not safe: it means DarkCrawl's data did not show the merchant.
- Enforced by code: emails are masked, and card numbers, CVVs, passwords, secret tokens, IBANs, phone and ID numbers are removed by pattern; a privacy gate refuses to write a report that still matches one.
- Enforced by code: other victims on leak sites are reduced to counts, a leak listing is kept only when its website, a domain match or its exact name ties it to this merchant (a name-only match needs human review), and other companies' domains are removed.
- Only instructed, not enforced: the model is told not to write personal names or street addresses, which no pattern can reliably catch.
- A finding the code could not confirm is marked 'needs human review': an unconfirmed offer is low confidence (elevated risk at most); a real offer whose model answer was steered by the page stays medium. An action resting only on such findings is marked 'verify first' and is never more urgent than this week.
- Actions come only from the versioned control catalogue; the model never chooses one.

_Built on DarkCrawl's API (darkcrawl.dev)._
