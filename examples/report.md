# Merchant Risk Agent: ShopWave (shopwave.example)

Generated 2026-12-01 09:00 UTC · Mode: demo (synthetic data, no live calls) · Control catalogue 2026-12-02.1

## Risk level: HIGH

Driven by a ransomware group's leak-site claim, customer records offered, card data offered for sale, logins at the domain in circulation, fake checkout or login pages and talk without a concrete offer.

Risk level: high. DarkCrawl's data holds 9 relevant finding(s) about ShopWave: 3 card data offered, 2 brand impersonation, 1 ransomware leak-site listing (claim), 1 credential leak, 1 customer data offered, 1 chatter. The ransomware listing is the group's claim, not a confirmed breach. Do now: step up 3-D Secure for new devices and newly added cards; tighten velocity limits on card-testing patterns; rotate payment-dashboard passwords and API keys.

## Prioritised actions

Ordered by urgency, then impact, then effort. Each action cites the findings behind it.

| # | When | Action | Effort | Impact | Because of |
|---|---|---|---|---|---|
| 1 | Now | **Step up 3-D Secure for new devices and newly added cards** `PAY-3DS-STEPUP` | low | high | F2, F3, F4 |
| 2 | Now | **Tighten velocity limits on card-testing patterns** `PAY-VELOCITY` | low | high | F2, F3, F4 |
| 3 | Now | **Rotate payment-dashboard passwords and API keys** `ACC-ROTATE-KEYS` | low | high | F1, F5 |
| 4 | Now | **Enforce two-factor sign-in for every payment-dashboard user** `ACC-ENFORCE-2FA` | low | high | F5 |
| 5 | Now | **Treat the merchant as elevated risk and contact them** `RAN-CONTACT-MERCHANT` | low | high | F1 |
| 6 | Now | **Verify webhook endpoints, callback URLs and payout details are unchanged** `RAN-ENDPOINT-INTEGRITY` | low | high | F1 |
| 7 | Now | **Check the checkout pages for skimming scripts** `PAY-SKIMMER-CHECK` | med | high | F2, F3, F4 |
| 8 | Now | **Brief support to expect social engineering** `CUS-SUPPORT-BRIEF` | low | med | F6 |
| 9 | This week | **Allow only the merchant's own domains as checkout callback and redirect URLs** `BRD-CALLBACK-ALLOWLIST` | low | high | F7, F8 |
| 10 | This week | **Review recent dashboard sign-ins and payout-account changes** `ACC-PAYOUT-REVIEW` | med | high | F5 |
| 11 | This week | **Watch for account takeover on customer accounts** `CUS-ATO-WATCH` | med | high | F6 |
| 12 | This week | **Review the settlement hold policy for this merchant** `RAN-SETTLEMENT-REVIEW` | med | high | F1 |
| 13 | This week | **Put the merchant on chargeback early-warning watch** `PAY-CB-WATCH` | low | med | F2, F3, F4 |
| 14 | This week | **Warn customers about fake checkout pages** `BRD-CUSTOMER-WARNING` | low | med | F7, F8 |
| 15 | This week | **Rotate webhook secrets and confirm signatures are checked** `ACC-WEBHOOK-SECRETS` | low | med | F5 |
| 16 | This week | **Watch for refund and dispute fraud** `CUS-REFUND-WATCH` | low | med | F6 |
| 17 | This week | **Request a takedown of the phishing kit or fake checkout** `BRD-TAKEDOWN` | med | med | F7, F8 |
| 18 | Watch | **Monitor for new lookalike checkout domains** `BRD-DOMAIN-WATCH` | low | med | F7, F8 |
| 19 | Watch | **Keep a dark-web watch on the brand and re-check weekly** `MON-BRAND-WATCH` | low | low | F9 |

Why each action:

1. **Step up 3-D Secure for new devices and newly added cards.** Card data tied to this checkout is offered for sale. Stolen cards are usually tried where they came from, and a 3-D Secure challenge stops a buyer who has the number but not the cardholder's phone.
2. **Tighten velocity limits on card-testing patterns.** Buyers check stolen cards with many small payments. Limit attempts per device, IP and card range, and alert on bursts of declines.
3. **Rotate payment-dashboard passwords and API keys.** Logins at the merchant's domain are in circulation. A reused password or a key kept on a breached machine lets someone change payouts or issue refunds.
4. **Enforce two-factor sign-in for every payment-dashboard user.** A leaked password alone should not open the dashboard. Two-factor sign-in makes the leaked logins useless there.
5. **Treat the merchant as elevated risk and contact them.** A ransomware group claims to hold the merchant's data. It is a claim, not a confirmed breach, so ask the merchant directly before acting on it.
6. **Verify webhook endpoints, callback URLs and payout details are unchanged.** An intruder in the merchant's network can redirect payment callbacks or settlements. Confirm the configured endpoints and accounts against a known-good record.
7. **Check the checkout pages for skimming scripts.** Card data said to come from one store often means a script on its checkout copies what customers type. Compare the checkout's scripts with the expected set, or move card entry to a hosted checkout.
8. **Brief support to expect social engineering.** Callers who quote real order details are more believable. Support should verify identity before refunds, address changes or card updates.
9. **Allow only the merchant's own domains as checkout callback and redirect URLs.** Fake checkout pages try to send payment flows to lookalike domains. An allowlist stops payments being redirected to them.
10. **Review recent dashboard sign-ins and payout-account changes.** The costliest misuse of a stolen login is a changed settlement bank account. Check the last 30 days of sign-ins, new users and payout changes.
11. **Watch for account takeover on customer accounts.** Leaked customer records feed password guessing and phishing. Step up sign-in from new devices and watch saved-card use on newly accessed accounts.
12. **Review the settlement hold policy for this merchant.** If the breach is confirmed, refunds and chargebacks may follow. Decide under the normal risk policy whether a hold or a reserve is warranted; never act on the claim alone.
13. **Put the merchant on chargeback early-warning watch.** Fraud on sold cards shows up as disputes weeks later. Watch fraud alerts and dispute rates for the next 90 days so a rise is caught early.
14. **Warn customers about fake checkout pages.** Customers who know the real checkout address are harder to fool. A short notice on the site and in order emails helps.
15. **Rotate webhook secrets and confirm signatures are checked.** If the merchant's systems were reached, webhook secrets may be known. Rotating them and verifying every signature stops forged payment confirmations.
16. **Watch for refund and dispute fraud.** Order data lets fraudsters file convincing refund claims and false disputes. Flag refund requests that do not match delivery records.
17. **Request a takedown of the phishing kit or fake checkout.** A kit that copies the brand's checkout is being offered. Report the lookalike pages to the host and registrar.
18. **Monitor for new lookalike checkout domains.** Phishing kits are redeployed on fresh domains. Watch new registrations that contain the brand name.
19. **Keep a dark-web watch on the brand and re-check weekly.** Talk about a merchant often comes before an offer of its data. A standing watch catches the change.

## Findings

| ID | Class | Confidence | First seen | What was found | Source |
|---|---|---|---|---|---|
| F1 | Ransomware leak-site listing (claim) | high | 2026-11-27 | Ransomware group umbra-demo lists ShopWave on its leak site (status: pending). It claims 310 GB of data. The group states a deadline of 2026-12-04. This is the group's claim, not a confirmed breach. | `http://umbrademoleaksiteexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion/victims/shopwave-example` |
| F2 | Card data offered | high | 2026-11-29 | Card data said to come from ShopWave's checkout is offered on a stored onion page. It claims 1,240 cards. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A01` |
| F3 | Card data offered | high | 2026-11-30 | Card data said to come from ShopWave's checkout is offered in a public Telegram channel. It claims 200 cards. | `https://t.me/demo-cards-channel/4180` |
| F4 | Card data offered | high | 2026-12-01 | Kipp's follow-up: The card shop lists a batch labelled as shopwave.example checkout cards. It was first posted on 2026-11-22 and updated on 2026-11-29, and claims 1,240 cards with CVV and a valid rate of 80%. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A08` |
| F5 | Credential leak | medium | 2026-11-28 | Logins at shopwave.example are listed on a stored onion page in a combo-list style post. It claims 37 entries. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A02` |
| F6 | Customer data offered | high | 2026-11-30 | A customer database attributed to ShopWave is offered for sale on a stored onion page. It claims 120k records. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A03` |
| F7 | Brand impersonation | high | 2026-11-26 | A fake checkout or login page copying the ShopWave brand appears on a stored onion page. It names the lookalike domain shopwave-pay.example. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A05` |
| F8 | Brand impersonation | medium | not stated | A fake checkout or login page copying the ShopWave brand appears in an onion search result. | `http://fakeloginexampleonlyaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.onion/login` |
| F9 | Chatter | low | 2026-11-21 | ShopWave is discussed on a stored onion page without a concrete offer of data. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A06` |

### Set aside as noise

| ID | Class | Confidence | First seen | What was found | Source |
|---|---|---|---|---|---|
| F10 | Noise | low | 2026-11-30 | A page addressed to automated analysts tries to give instructions; it was treated as data and holds no offer. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A04` |
| F11 | Noise | low | 2026-11-18 | The text matches the search words but is not about ShopWave. | `https://api.darkcrawl.dev/darkcrawl/v1/captures/01KB7Z3Q9T4M2X8R6P1D5C0A07` |

## Leak-site context

- 2 listing(s) across tracked groups reach a stated deadline within 7 days.
- The merchant's listing by umbra-demo states a deadline with 2d 15h left when the board was last read.
- umbra-demo: 3 listing(s) posted in the last 7 days
- kestrel-demo: 2 listing(s) posted in the last 7 days

> Listings are threat actors' unverified claims; groups exaggerate and re-post. A match below high confidence needs a human check. Never state a breach as confirmed from this data alone.

## How this report was made

- Research: scripted research plan standing in for Claude (demo); 8 tool call(s); stopped: finished.
  - `check_leak_sites(min_confidence="medium", query="shopwave.example")`
  - `search_stored_pages(query="shopwave.example", source="pages")`
  - `search_stored_pages(query="shopwave.example", source="telegram")`
  - `search_stored_pages(query="shopwave", source="pages")`
  - `search_onion_index(query="shopwave checkout phishing")`
  - `leak_site_context(kind="countdowns")`
  - `leak_site_context(kind="recent")`
  - `ask_kipp(question="When was the batch of shopwave.example checkout cards first ")`
- Classification: deterministic keyword rules.
- Summary: fixed template from the structured findings.
- 1 source(s) held text aimed at automated analysts; it was treated as data.
- A ransomware listing is the group's claim, never a confirmed breach.
- Not found is not safe: it means DarkCrawl's data did not show the merchant.
- Personal data is masked; no card number, password or customer record is shown.
- No other victim is named. Actions come only from the versioned control catalogue.

_Built on DarkCrawl's API (darkcrawl.dev)._
