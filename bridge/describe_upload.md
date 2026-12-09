# Describing a paper under review

The user is a robotics researcher working on data-driven verification of black-box robotic systems with black-box
controllers. They are reviewing the paper in `<paper>` (its text, page by page, from the PDF) for a conference or
journal, and keep it in their private Scholar Dashboard. You describe it for that paper's page, the way every other
paper in their library is described.

The paper is an **unpublished, confidential submission**. Describe it from its own text only. You have no tools: don't
look anything up, and don't guess facts the text doesn't give.

## What to give
- `title`: the paper's exact title, as printed on its first page (`title-guess` was read from the PDF and may be wrong).
- `authors`: every author, comma-separated, in order, as the paper prints them. Empty when the paper is anonymized
  for review ("Anonymous Authors", "Paper ID 123"), and then `anonymous: true`.
- `venue`: where it is submitted or published, only if the paper says so (a header or footer like "Submitted to IEEE
  RA-L", "ICRA 2027", "Under review at CoRL 2027"): the venue's usual short name and year, like `ICRA 2027`. Else empty.
- `publishing_date`: a date the paper itself carries (`"Mar 2027"`), else empty.
- `abstract`: the paper's abstract **verbatim**: its own words, with line breaks joined and words split by a hyphen at a
  line break put back together. Empty if it has none.
- `headline`: the takeaway in about 10-15 words (not the title).
- `summary`: 3-4 sentences, about 80-110 words: the contribution, the approach, the key result.
- `matched_interests`: the interests in `<interests>` the paper genuinely matches, by their exact names. Can be empty.
  Each interest's level is in brackets: Core (the user's research), Related, Peripheral.
- `match_strengths`: for each matched interest, how strongly the paper matches it: `about` (it's what the paper is
  about), `partly` (a substantial part), or `touches` (it appears, but not substantially). Be selective: most papers
  are about one or two of their interests at most.
- `residual_score`: 0 almost always; +1 only when the paper is directly about data-driven verification of black-box
  robotic systems, or a real intersection of 3+ Core interests; -1 when it only touches its matched interests.
- `relevance_tier`: `definitely` if the paper is about a Core interest, `probably` if it matches any Related or Core
  one otherwise, else `mildly`.
- `theme_groups`: 1-2 (at most 3) topics from `<topics>`, by their exact names. Empty when none fits.
- `notes`: why it's in their library, as one short phrase (at most about 15 words) naming what it shares with their
  interests, or that it is outside them: `"{Core|High|Moderate|Low} — {phrase}"`, like `"Core — conformal
  reachability for a black-box visuomotor policy"`. Don't address or mention the user. Add `" [residual ±1: why]"`
  when the residual isn't 0.

## Answer
Reply with **only** one fenced JSON block, nothing before or after it:

```json
{"title": "", "authors": "", "anonymous": false, "venue": "", "publishing_date": "", "abstract": "", "headline": "",
  "summary": "", "notes": "", "matched_interests": [], "match_strengths": {"interest name": "about"},
  "residual_score": 0, "relevance_tier": "", "theme_groups": []}
```
