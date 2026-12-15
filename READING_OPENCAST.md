# How to Read OpenCast

OpenCast is a release dashboard for chess-opening behavior. It shows how human results compare with an engine-derived reference, and whether openings are strengthening or weakening over time.

## Dashboard Views

The overview page is the entry point. It shows the broadest signals: the forecast panel, the engine-vs-human delta panel, and the ECO-family summary. Use it when you want the release-level picture.

The openings table is for comparison work. It is the fastest way to scan all tracked ECOs, sort by forecast direction, and jump into a single opening.

The family view aggregates openings by ECO family. It is useful when you care about structural shifts across A, B, C, D, and E families rather than a single line.

The opening detail page combines the trend chart with the interactive board. Read it top-to-bottom as: what is this opening, what has the win-rate trend done, and what does the curated main line look like?

## What The Charts Mean

The forecast chart shows the historical white win rate and the next three projected months. The shaded interval is the model’s uncertainty band; a narrow band means the model is more confident, not that the line is guaranteed.

The engine-delta chart puts two different things side by side, both from White's point of view:

- **Human expected score** is observed. It is White's average result in 2000-rated blitz games on Lichess, where a win counts 1, a draw 0.5 and a loss 0. A score of 52% is not the same as winning 52% of games. The win rate on the other charts leaves draws out and is therefore lower.
- **Engine reference score** is calculated. Stockfish evaluates the position in centipawns, and a published Lichess curve turns that into a number on the same 0 to 100% scale. It is a yardstick, not a forecast of how these players will score.

Delta is the first minus the second, in percentage points. A delta of +4 pp means that White's observed score is four points above the yardstick. It does not mean that the opening is easy, practical or well played, and a negative delta does not mean that it is hard or often misplayed. In these positions human results hardly change with the engine's score, so a large gap mostly tells you that the engine has a strong opinion.

Compare the order of openings rather than exact values. A different curve or Stockfish version changes the size of the gaps by more than the number of games does. Deltas published before version 2.0.0 (December 2026) were calculated differently. For openings that end on Black's turn they used an engine score with the wrong sign. They cannot be compared with current ones.

The family chart is a summary view only. It is good for spotting balance across families, but it should not be used to infer detailed opening quality without drilling into the opening detail page.

## Interactive Board

The board is a curated line preview, not a full repertoire explorer. It exists to orient the reader before the forecast chart, so the page answers both "what is this opening?" and "where is it heading?".

On desktop, the board and move list sit side-by-side. On mobile, they stack vertically before the forecast chart.

## Tier Meaning

Tier 1 openings are the highest-priority analytical set. They have enough monthly volume for model-selected forecasting and engine delta analysis.

Tier 2 openings are lower-volume trend openings. They still receive forecasting, but the system prefers simpler, more stable models. Tier 2 forecast intervals are wider and less reliable than Tier 1, so treat Tier 2 forecasts as directional signals rather than precise estimates.

Tier 3 openings are descriptive only. They are useful for context and coverage, but they do not carry the same forecasting guarantees as Tier 1 or Tier 2.

Opening detail pages also surface a forecast confidence badge (`High`, `Medium`, `Low`) derived from offline evaluation quality (`mae_pp`) and interval coverage (`coverage_95`). Use this badge as a quick reliability indicator before acting on a forecast.

## Limitations

- "Analysis up to" is the newest month that passed the completeness checks. "Latest observed month" is the newest month with any games, followed by its status. A month marked "suspected partial" or "unverified" is stored but left out of every chart and number. April and May 2026 are such months: they hold about half and a third of the usual games.
- The checks compare a month with earlier ones. They find large losses, not small ones, and cannot prove that every game is there.
- A month can be missing inside a series. It stays a gap. Forecasts for such openings are a plain average and are marked with low confidence.
- The engine reference was fitted on rapid games between players rated 2300 and above. It is probably too steep for 2000-rated blitz.
- Small sample sizes can move forecasts sharply from month to month.
- Sparse openings can look stable even when they are mostly data-poor.
- Confidence intervals are empirical guides, not hard guarantees.
- The interactive board only exists when a curated line has been provided for that ECO.
- All engine-delta and forecast signals here are based on the 2000-rated blitz population and do not automatically transfer to other ratings or time controls.
