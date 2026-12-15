# How it works

## States

A track moves through these states:

`Pending → Searching → Matching → Downloading → Processing → Completed`

It can also end up as `Awaiting approval`, `Failed`, `Unavailable`, `Watching`, or `Cancelled`.

One module, `backend/app/core/state_machine.py`, allows or rejects every change, and each change is written to the
track's timeline. Separately, a track already in your library is marked `Missing` if the reconcile task can't find
its file.

## Scoring

Each candidate file gets a score. All the thresholds can be changed.

| Score | What happens |
|---|---|
| 80 or higher | Downloaded automatically |
| 40 to 79 | Goes to **Approvals** |
| Below 40 | **Unavailable**, with an option to Watch |

Lossy files below 256 kbps (the default minimum) are never accepted. If a download fails validation, Groovarr
blacklists that source and tries the next candidate, up to three times.

## Rate limits

Set in Settings → Limits. The default, balanced, allows:

- 2 searches at once, at least 2 seconds apart
- about 200 searches an hour, with a little room for bursts
- 4 downloads at once

The **Conservative** preset cuts most of these in half. Search results are cached for a short time. Watch retries
only run when there's room left in the search budget, and anything you start yourself always goes first.

## Processing

Files are processed in a temp folder under `/config/tmp`. The finished file is copied to the library disk under a
temp name and then renamed, so Navidrome never sees a half-written file. After that, the original is deleted from
`/downloads`, or moved to `/music-originals` if you've turned on archiving.

## Navidrome scans

Groovarr starts a scan when 60 seconds pass with no new completions, or 10 minutes after the first completion in a
batch, whichever comes first. If Navidrome is down, it tries again later. There's also a daily scan, plus manual
buttons.
