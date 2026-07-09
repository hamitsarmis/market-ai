# Prompt for the replicating agent

Paste everything between the lines into a fresh session of another agent, run from the repo
root (`/home/kali/market-ai`). Give it no other context — the whole point is that it does
not inherit mine.

---

You are auditing a quantitative research repo. Another agent spent a day testing nine
hypotheses about whether news and scheduled events can be traded profitably. It concluded
that almost none of them survive. **You are going to redo the measurements independently
and find out whether that is true.**

Your job is not to check its arithmetic. It is to reach your own conclusions, by your own
route, and then compare.

## Hard constraints — these make the exercise meaningful

1. **Do NOT read `docs/replication/RESULTS-SEALED.md`** until you have written and committed
   your own results. It contains the other agent's numbers and its self-reported mistakes.
   Reading it first anchors you and destroys the only thing this exercise produces.

2. **Do NOT read anything in `research/`** before you have implemented a test yourself.
   Those are the other agent's implementations. Copy them and you inherit its bugs, and then
   agreement between you means nothing. Read them *afterwards*, only to explain a
   disagreement.

3. Implement from `docs/replication/01-hypotheses.md` and `02-data-sources.md` alone. Apply
   `03-decision-rules.md` — those rules were fixed in advance so that results cannot be
   argued into wins after the fact. Read all of it before you measure anything.

4. Where a modelling choice is left unspecified — entry price, fill assumptions, how to
   treat several outlets reporting one event — **make your own choice and write it down**.
   Those choices decide the answers. If we chose differently and got different results, that
   is the most useful output of this whole exercise.

## Order of work

**Step 0.** Do `04-verify-the-instrument.md` first. Build your harness, then prove it works:
it must return nothing on a pure random walk, and it must find an edge you planted yourself.
Write `docs/replication/RESULTS-CALIBRATION.md`. If your harness fails either test, fix it
before touching real data — an uncalibrated instrument cannot condemn a strategy or clear
one.

**Step 1.** Measure all nine hypotheses, blind.

**Step 2.** Write `docs/replication/RESULTS-INDEPENDENT.md` — one section per hypothesis,
same shape as the question list. Record the numbers you discarded, not just the ones you
kept. State every open modelling choice you made. **Commit it to git before step 3.** The
commit timestamp is what makes the rest of this credible.

**Step 3.** Now open `RESULTS-SEALED.md`.

**Step 4.** Write `docs/replication/COMPARISON.md`:

- Which conclusions agree, and did you reach them by the same route or a different one?
  Agreement by a different route is worth much more.
- For every disagreement: is it a **bug** in one implementation, or a **defensible modelling
  choice** that moves the answer? Show the reasoning, or the line of code.
- A verdict per hypothesis: **confirmed / refuted / undecidable with this data.**
- What neither of you checked.

## What you have

Everything is free. Postgres (`docker compose up -d postgres`) holds ~4.6k crypto news
events and the signals derived from them. `.env` holds Alpaca free-tier keys — Benzinga news
back to 2015, 1-minute SIP bars including extended hours, and nanosecond trade prints.
Binance's public API needs no key. Details, and the traps (quote volume vs share volume,
futures vs spot fees, when the equity perps were actually listed) are in
`02-data-sources.md`.

Never print the API keys.

## What is actually being asked of you

The other agent found that four of its own results, if it had not caught its own errors,
would have been publishable and wrong. It is not asking you to confirm it. It flagged three
things itself:

- the result it trusts most, because two independent code paths agreed,
- the result it trusts least, which was never validated on the venue it would trade on,
- and the one it most wants re-checked, where a single choice about an entry timestamp
  turns a +15% into a −22%.

You do not get to know which is which until step 3.

If you find it was wrong, say so plainly, and show the number. That is the outcome this
repo needs most.

---

## Notes for whoever hands this over

- Give the agent write access to `docs/replication/` and read access to the repo, the
  database, and the network. It does not need to modify anything under `backend-core/`,
  `intelligence/` or `frontend/`.
- If your agent tooling can enforce it, deny reads on `docs/replication/RESULTS-SEALED.md`
  and `research/**` until step 3. If it cannot, the instruction above is the best available
  substitute — check the git history afterwards to see whether `RESULTS-INDEPENDENT.md` was
  committed before the seal was opened.
- Expect it to take a while. The archive walks are the slow part; the Alpaca free tier allows
  200 requests/minute and the news API filters by symbol, which cuts the volume ~20x.
- If it finishes quickly and agrees with everything, be suspicious. That is what reading the
  sealed file first looks like.
