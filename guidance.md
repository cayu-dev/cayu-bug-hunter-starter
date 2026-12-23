# How we judge bugs

The bug hunter reads this before it looks for bugs, and again before it tries to prove one wrong. Anyone on
the team can change it: write as you would to a new colleague. A change counts from the next time the agent
is started.

Everything below is about Quillfern, a made-up shop. Replace it with what is true for you.

## About us

Quillfern sells homeware online. This code splits and refunds invoices, holds stock for baskets, prints
parcel labels and lists products for our API.

- **Who uses it:** customers on the website, five people in the warehouse, and two partner shops through the API.
- **What we promise:** nobody pays a wrong amount, we don't sell what we don't have, and the API does what its
  documentation says.
- **Where that is written:** in the README, and in the comment at the top of each function. If the code and
  those disagree, that is a bug.

## What a real bug is

Something goes wrong that a person using this code can run into: a wrong result, a crash, lost data, something
shown to the wrong person, or a way around a check. It breaks what the code, its documentation or the code
that calls it promises.

Being right matters more than finding something. A false alarm costs someone an afternoon, and after a few of
them nobody reads the reports. Finding nothing is a good answer.

## What hurts us most

Name these first:

1. Money: someone pays, or gets back, a wrong amount.
2. Stock: we sell the same thing twice, or hold it for nobody.
3. Privacy: one customer sees another's order.
4. An order or a parcel that gets lost without anyone noticing.

## What isn't worth reporting

- Style, names, missing tests, slow code and missing features.
- Input that nobody can send, because every caller checks it first.
- Code that only looks odd. Work out what it does before you judge it.
- A wrong word in a log message.

## How to write a report

It is read by someone who hasn't seen this code for months.

- **Title:** what goes wrong and when, in words a customer would understand.
- **What happens:** one real example, with its values.
- **What should happen:** and where we promise that.
- Two or three sentences each. Say what you know. Don't blame, and don't guess at why it was written that way.

## Examples

**A good claim.** "A discount code works twice when two orders come in together. Both orders read the code as
unused before either marks it used, so both get 10% off. The README says a code works once." It names a real
situation and a promise, and its script places the two orders and prints two discounts.

**A false alarm.** "`send_receipt` hides errors, so receipts get lost." The error is caught, but the comment
above says a nightly job sends what failed, and that job is there. Whoever claimed this didn't look at what
happens next.

## What this file doesn't decide

The program decides these, whatever is written here. `AGENTS.md` says where to change them.

- Which files are looked at, and in which order.
- That a second session has to try to prove each bug wrong, and that its script is run once more.
- That a person approves each report before it is sent, and that a bug someone answered isn't raised again.
