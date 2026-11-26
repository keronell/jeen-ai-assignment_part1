# Retrieval quality and the `--min-score` threshold

Live results from `gemini-embedding-001` (768 dimensions) over `docs/support-guide.pdf`,
`docs/billing-faq.docx` and `docs/product-handbook.pdf`, each searched with
`--strategy paragraph --top-k 1`. The queries are paraphrases and share few or no keywords with the
expected passage.

| Query | Expected passage | Top result | Similarity |
|---|---|---|---|
| I forgot my credentials | Password Recovery | Password Recovery (support-guide.pdf) | 0.6863 |
| login issue | Password Recovery | Troubleshooting: two-factor codes are rejected (product-handbook.pdf, p. 3) | 0.6301 |
| Where can I find last month's invoice? | Invoices and Billing History | Invoices and Billing History (support-guide.pdf) | 0.7681 |
| How do I stop my plan? | Cancelling Your Subscription | Cancelling Your Subscription (support-guide.pdf) | 0.7239 |
| my card was declined, what now? | What happens when a payment fails? | What happens when a payment fails? (billing-faq.docx) | 0.6590 |
| can I get my money back? | How do refunds work? | How do refunds work? (billing-faq.docx) | 0.6828 |
| how long can I undo changes to a file? | Versions and backups | Versions and backups (product-handbook.pdf, p. 1) | 0.7229 |
| someone deleted lots of projects, can you roll back the whole workspace? | Versions and backups (crosses pages 1–2) | Versions and backups (product-handbook.pdf, p. 1) | 0.7824 |
| how many API calls am I allowed per minute? | REST API limits | REST API limits (product-handbook.pdf, p. 2) | 0.7016 |
| I get too many emails from the app | Notifications | Notifications (product-handbook.pdf, p. 2) | 0.6571 |
| what can a guest do in a workspace? | Roles: Guest | Roles: Guest (product-handbook.pdf, p. 1) | 0.7832 |
| my authenticator codes are not accepted | Troubleshooting: two-factor codes | Troubleshooting: two-factor codes (product-handbook.pdf, p. 3) | 0.7214 |
| when is customer support open? | Getting Help | Getting Help (product-handbook.pdf, p. 3) | 0.6900 |
| can I connect Slack to my projects? | Integrations | Integrations (product-handbook.pdf, p. 2) | 0.7312 |
| what refund do I get if I cancel a monthly plan? | Refund table: Monthly row | Refund table: Monthly row (billing-faq.docx) | 0.7916 |
| What is the capital of France? | none (off-topic) | Billing FAQ: payment methods | 0.5135 |
| recipe for chocolate cake | none (off-topic) | Troubleshooting: integration stopped posting | 0.5100 |
| who won the football world cup | none (off-topic) | Billing FAQ: VAT invoices | 0.5051 |

**Result:** 14 of 15 on-topic queries rank the expected passage first. The miss is the vaguest
query, "login issue": the two-factor troubleshooting item (0.6301), itself a login problem, edges out
Password Recovery (0.6285, ranked second). On-topic top scores range from 0.6301 to 0.7916;
off-topic top scores range from 0.5051 to 0.5135.

**Threshold:** `--min-score 0.60` sits in the gap between the two groups (about 0.09 above the
highest off-topic score and 0.03 below the lowest on-topic score). The threshold is optional: by
default `search.py` returns the nearest passages, because similarity scores depend on the corpus
and the model. Re-measure before relying on 0.60 for other documents.

## Threshold demo

Without a threshold, an off-topic query still returns its nearest (irrelevant) passages:

```
$ python search.py --query "What is the capital of France?" --strategy paragraph --top-k 3
Top 3 result(s) for "What is the capital of France?":

#1  similarity 0.5135  |  billing-faq.docx  |  strategy=paragraph  chunk=0  id=37
    Acme Cloud Billing FAQ Which payment methods do you accept? We accept major credit cards, e.g.
    Visa, Mastercard and American Express, as well as bank transfers for annual plans. Payments are
    processed in U.S. dollars by default. Customers in the EU can switch the billing currency to
    euros in Settings.

#2  similarity 0.5087  |  billing-faq.docx  |  strategy=paragraph  chunk=6  id=43
    Can I get invoices with my company's VAT number? Yes. Add your company name, address and VAT
    number under Settings, then Billing details. New invoices will include them automatically.
    Contact Dr. Rivera's finance team if you need an earlier invoice reissued

#3  similarity 0.5040  |  billing-faq.docx  |  strategy=paragraph  chunk=3  id=40
    Plan: Annual | Cancel within: 14 days of purchase | Refund: The whole annual charge

[exit code 0]
```

With `--min-score 0.6`, the same query returns nothing:

```
$ python search.py --query "What is the capital of France?" --strategy paragraph --min-score 0.6
No relevant passages found for this query (min score 0.6).
[exit code 0]
```

An on-topic query still passes the same threshold. The expected passage ranks first; the two
passages after it are rows of the refund table, which also score above 0.60, so the threshold
removes unrelated results but does not reduce results to one:

```
$ python search.py --query "can I get my money back?" --strategy paragraph --min-score 0.6
Top 3 result(s) for "can I get my money back?":

#1  similarity 0.6828  |  billing-faq.docx  |  strategy=paragraph  chunk=1  id=38
    How do refunds work? If you cancel within fourteen days of a new annual subscription, you
    receive a full refund. After that period, unused months are not refunded, but your plan stays
    active until the end of the term. Refunds are returned to the original payment method within
    five to ten business days.

#2  similarity 0.6604  |  billing-faq.docx  |  strategy=paragraph  chunk=3  id=40
    Plan: Annual | Cancel within: 14 days of purchase | Refund: The whole annual charge

#3  similarity 0.6557  |  billing-faq.docx  |  strategy=paragraph  chunk=2  id=39
    Plan: Monthly | Cancel within: 48 hours of a renewal | Refund: That month's charge in full

[exit code 0]
```
