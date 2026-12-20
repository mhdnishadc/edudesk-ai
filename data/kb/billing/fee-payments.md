---
title: Online Fee Payments
category: billing
language: en
---
# Online Fee Payments

Parents can pay school fees online from the EduDesk parent app or the web portal using debit card, credit card, net banking, UPI or Apple Pay. School admins see every transaction under **Finance > Transactions**.

## Payment successful but fee still shows as pending

After a successful payment the gateway confirms the transaction to EduDesk through a callback. Most payments are reflected within 15 minutes. If the bank debited the parent but the fee still shows as **Pending**, the callback was delayed or lost.

EduDesk runs an automatic reconciliation job every 2 hours that matches gateway settlements against pending invoices. If the payment is still not reflected after **2 working days**, the school admin should open **Finance > Transactions**, search by the gateway reference number (it starts with `PG-`), and use **Reconcile manually**. Support can check the fee status for a student on request.

Never ask the parent to pay again while a payment is pending reconciliation. This is the most common cause of duplicate payments.

## Payment declined (ERR-402)

Error `ERR-402` means the card issuer declined the transaction. Common reasons are insufficient funds, international transactions disabled on the card, or the card's online transaction limit. The parent should contact their bank or try another payment method. No money is debited on ERR-402.

## Payment failed but money was debited (ERR-409)

Error `ERR-409` means the gateway timed out after the bank debited the amount. The gateway automatically reverses the debit to the parent's account within 5 to 7 working days. If the reversal does not arrive, the parent should share the bank statement with the school so the admin can raise a dispute with the gateway.

## Partial payments and instalments

Schools can enable instalments under **Finance > Settings > Instalment plans**. When instalments are disabled, the parent app only accepts the full outstanding amount.
