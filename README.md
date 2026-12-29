# argy-data

Market data feed for BYMA-listed Argentine shares.

| What | When | Output |
|---|---|---|
| Daily mark: BYMA closes for the 70-share universe, CCL rate, MSCI Merval close | Weekdays 18:50 and 21:50 Buenos Aires | `data/marks/YYYY-MM-DD.json` |
| Intraday prices and reference closes (1D, 5D, 1M, 3M, YTD, 1Y) | About every 15 minutes, weekdays 11:00 to 17:45 Buenos Aires | `data/live/latest.json` |
| Liquidity refresh: 3-month and 1-month ADTV in USD per share | 3 Jan, 3 Apr, 3 Jul, 3 Oct | `data/adtv/YYYY-MM-DD.csv`, `data/adtv/latest.csv` |

Public market data only: no positions, trades or account details belong in this repository.

## Sources
- Closes: data912.com `/live/arg_stocks`, field `c` (BYMA peso lines).
- Volume history: data912.com `/historical/stocks/{ticker}` (`c` x `v`).
- CCL: ArgentinaDatos `/v1/cotizaciones/dolares/contadoconliqui`, `venta`.
- MSCI Merval: BYMA free API. History from `/chart/index-historical-series/history`, symbol `M`, with closes before 19 Oct 2026 divided by 28.48945 to match the rebased index; the level during the day from `/index-price`, symbol `MMSCI`.

A mark is written only for a trading day (the index or the CCL has a print for that date), so holidays don't create marks. Each file lists missing tickers and warnings.

## Run by hand
Actions tab, pick the workflow, "Run workflow". The daily one takes an optional date.

Universe: `data/universe.csv` (from the BYMA universe file of 29 September 2026).
