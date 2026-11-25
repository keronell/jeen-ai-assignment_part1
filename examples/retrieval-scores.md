# Retrieval quality and the `--min-score` threshold

Live results from `gemini-embedding-001` (768 dimensions) over `docs/support-guide.pdf` and
`docs/billing-faq.docx`, each searched with `--strategy paragraph --top-k 1`. The queries are
paraphrases and share few or no keywords with the expected passage.

| Query | Expected passage | Top result | Similarity |
|---|---|---|---|
| I forgot my credentials | Password Recovery | Password Recovery (support-guide.pdf) | 0.6863 |
| login issue | Password Recovery | Password Recovery (support-guide.pdf) | 0.6285 |
| Where can I find last month's invoice? | Invoices and Billing History | Invoices and Billing History (support-guide.pdf) | 0.7681 |
| How do I stop my plan? | Cancelling Your Subscription | Cancelling Your Subscription (support-guide.pdf) | 0.7239 |
| my card was declined, what now? | What happens when a payment fails? | What happens when a payment fails? (billing-faq.docx) | 0.6590 |
| can I get my money back? | How do refunds work? | How do refunds work? (billing-faq.docx) | 0.6828 |
| What is the capital of France? | none (off-topic) | Billing FAQ: payment methods | 0.5135 |
| recipe for chocolate cake | none (off-topic) | Invoices and Billing History | 0.4978 |
| who won the football world cup | none (off-topic) | Billing FAQ: VAT invoices | 0.5051 |

**Result:** all 6 on-topic queries rank the expected passage first. On-topic top scores range from
0.6285 to 0.7681; off-topic top scores range from 0.4978 to 0.5135.

**Threshold:** `--min-score 0.60` sits in the gap between the two groups (about 0.09 above the
highest off-topic score and 0.03 below the lowest on-topic score). The threshold is optional: by
default `search.py` returns the nearest passages, because similarity scores depend on the corpus
and the model. Re-measure before relying on 0.60 for other documents.

## Threshold demo

Without a threshold, an off-topic query still returns its nearest (irrelevant) passages:

```
$ python search.py --query "What is the capital of France?" --strategy paragraph --top-k 3
Top 3 result(s) for "What is the capital of France?":

#1  similarity 0.5135  |  billing-faq.docx  |  strategy=paragraph  chunk=0  id=15
    Acme Cloud Billing FAQ Which payment methods do you accept? We accept major credit cards, e.g.
    Visa, Mastercard and American Express, as well as bank transfers for annual plans. Payments are
    processed in U.S. dollars by default. Customers in the EU can switch the billing currency to
    euros in Settings.

#2  similarity 0.5087  |  billing-faq.docx  |  strategy=paragraph  chunk=3  id=18
    Can I get invoices with my company's VAT number? Yes. Add your company name, address and VAT
    number under Settings, then Billing details. New invoices will include them automatically.
    Contact Dr. Rivera's finance team if you need an earlier invoice reissued

#3  similarity 0.4978  |  billing-faq.docx  |  strategy=paragraph  chunk=1  id=16
    How do refunds work? If you cancel within fourteen days of a new annual subscription, you
    receive a full refund. After that period, unused months are not refunded, but your plan stays
    active until the end of the term. Refunds are returned to the original payment method within
    five to ten business days.

[exit code 0]
```

With `--min-score 0.6`, the same query returns nothing:

```
$ python search.py --query "What is the capital of France?" --strategy paragraph --min-score 0.6
No relevant passages found for this query (min score 0.6).
[exit code 0]
```

An on-topic query still passes the same threshold. The expected passage ranks first; the two
passages after it (cancellation and failed payments) are related money topics that also score
above 0.60, so the threshold removes unrelated results but does not reduce results to one:

```
$ python search.py --query "can I get my money back?" --strategy paragraph --min-score 0.6
Top 3 result(s) for "can I get my money back?":

#1  similarity 0.6828  |  billing-faq.docx  |  strategy=paragraph  chunk=1  id=16
    How do refunds work? If you cancel within fourteen days of a new annual subscription, you
    receive a full refund. After that period, unused months are not refunded, but your plan stays
    active until the end of the term. Refunds are returned to the original payment method within
    five to ten business days.

#2  similarity 0.6286  |  support-guide.pdf, page 1  |  strategy=paragraph  chunk=2  id=3
    Cancelling Your Subscription You can end your plan at any time without calling us. Go to
    Settings, select Subscription, and click Cancel plan. Your workspace remains fully available
    until the end of the current billing period, after which it switches to read-only mode. We keep
    your data for ninety days after cancellation, so you can export it or reactivate the plan
    without losing anything.

#3  similarity 0.6073  |  billing-faq.docx  |  strategy=paragraph  chunk=2  id=17
    What happens when a payment fails? When a card payment fails we retry it automatically three
    times over the following week, and each retry is announced by email to the billing contact so
    that someone on your team has the chance to update the card details, confirm that the bank has
    not blocked the charge, or switch to a bank transfer before the final attempt, because after the
    third failed attempt the workspace is moved to read-only mode until the outstanding balance is
    paid in full and the account is reactivated by our billing team, which usually happens within
    one business day of the payment arriving.

[exit code 0]
```
