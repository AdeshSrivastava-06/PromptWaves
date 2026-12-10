# Quantitative Model Comparison Report

- **Training Universe**: 49 Nifty 50 stocks (`quant_training_prices`), >= 5y daily history
- **Untouched Evaluation Window**: 2026-01-13 to 2026-11-11 (203 trading days, purged + 20d embargo)
- **Calibration Selected**: `platt`

## Untouched Period Metrics (12-Stock App Universe, Apples-to-Apples)

| Model | Hit Rate | Brier Score | Log Loss | ROC AUC | Samples |
| --- | ---: | ---: | ---: | ---: | ---: |
| Naive 50% Baseline | 0.4486 | 0.2500 | 0.6931 | 0.5000 | 2434 |
| Base-Rate Constant (`p=0.4486`) / Always-Underperform | 0.5514 | 0.2474 | 0.6879 | 0.5000 | 2434 |
| Old Quant Model (7-feat LogReg) | 0.5111 | 0.2497 | 0.6925 | 0.5563 | 2434 |
| New Purged Stack (platt) | -- | 0.2506 | 0.6943 | 0.5224 | 2434 |

## Untouched Period Metrics (All 49 Nifty 50 Stocks)
- New Purged Stack: Brier=0.2501, Log Loss=0.6932, AUC=0.5006 (n=9936)
- Naive 50% Baseline: Brier=0.2500, Log Loss=0.6931

## Reliability Table (New Purged Stack on Untouched Period)

| Prob Bin | Count | Predicted Mean | Actual Outperform Rate |
| --- | ---: | ---: | ---: |
| [0.40, 0.60] | 9936 | 0.5057 | 0.4913 |

## Decision
- Beats Old Model on untouched 12-stock Brier: **NO** (0.2506 vs 0.2497).
- **Edge vs Base Rate**: Neither the old model (`Brier=0.2497`, `Log Loss=0.6925`, `Hit Rate=51.11%`) nor the new stack (`Brier=0.2506`, `Log Loss=0.6943`) beats the base-rate constant forecast (`p=0.4486`, `Brier=0.2474`, `Log Loss=0.6879`) or the always-underperform hit rate (`55.14%`) on this untouched period. The model has no proven statistical edge over the base rate.