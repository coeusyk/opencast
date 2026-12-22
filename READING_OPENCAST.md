# How to read OpenCast

OpenCast shows how chess openings scored in 2000-rated blitz on Lichess between January 2023 and March 2026, and how those results compare with an engine-derived reference. The dataset is frozen. Every number describes games that were played in that period.

## Pages

**Overview** has the broadest figures: how many openings had a rising or falling win rate, the largest gaps to the engine reference, and the average score per ECO family.

**Openings** lists the whole ECO catalog. It can be searched and sorted. Openings without data are listed too, with empty values.

**Families** groups the openings by the first letter of their ECO code. It is a summary view, and an average over a family says little about a single opening in it.

**Engine** has the comparison with the reference score for the 216 openings that have one.

**An opening's own page** has a short text built from its record, a board with a curated main line, its monthly win rate and up to three next moves.

## Win rate and trend

The win rate is the share of games White won. Draws are left out of the wins, which is why most values are below 50%.

A trend is a straight line through the observed months since the last detected break, or through the last 12 months. The dashed line on the chart covers exactly those months. Much of the movement from one month to the next is sampling noise, most of all for openings with few games.

A possible break is the month where a scan found the largest change in the line. The scan also reports breaks in about 11% of series that contain none, so a single break can be chance.

## The engine comparison

Two different things are put side by side, both from White's point of view:

- **Human expected score** is observed. It is White's average result, where a win counts 1, a draw 0.5 and a loss 0. A score of 52% is higher than the win rate of the same opening, because draws add to it.
- **Engine reference score** is calculated. Stockfish evaluates the position in centipawns, and a published Lichess curve turns that into a number on the same scale. It serves as a yardstick and makes no prediction for these players.

Delta is the first minus the second, in percentage points. A delta of +4 pp means that White's observed score is four points above the yardstick.

The delta is descriptive. Nothing in the data shows why a gap exists, or whether an opening is difficult. It gives no advice on what to play. In these positions human results hardly change with the engine's score, so a large gap mostly tells you that the engine has a strong opinion.

Compare the order of openings rather than exact values. A different curve or Stockfish version changes the size of the gaps by more than the number of games does. Deltas published before December 2026 were calculated differently. For openings that end on Black's turn they used an engine score with the wrong sign, so they cannot be compared with current ones.

## Next moves

The move table shows up to three replies with their share of games and win rate in the last month used. The shift compares that win rate with the same month a year earlier. It is left out when either month has fewer than 100 games with the move.

## Tiers

- **Tier 1** has at least 1,000 games a month on average and at least 24 months of data. These openings have a trend and an engine comparison.
- **Tier 2** has 400 to 999 games a month and a trend.
- **Tier 3** has fewer games or none. In this dataset no Tier 3 opening has usable data.

## Limitations

- "Analysis up to" is the newest month that passed the completeness checks. "Latest observed month" is the newest month with any games, followed by its status. April and May 2026 hold about half and a third of the usual games. They are stored but left out of every chart and number.
- The checks compare a month with earlier ones. They find large losses and can miss small ones.
- A month can be missing inside a series. It stays a gap.
- The engine reference was fitted on rapid games between players rated 2300 and above. It is probably too steep for 2000-rated blitz.
- The openings overlap, so their game counts must not be added up. Three pairs of catalog entries are the same position: B10 and B12, C20 and C30, D70 and D80.
- All results are for one rating group and one time control. They do not transfer to others without a check.
