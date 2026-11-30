Error = RMSE of predicted water level, in feet (lower is better).
"High water" = hours when the real level was at/above the gauge's high-water threshold.

| Model | Split | 1h all | 1h high water | 2h all | 2h high water | 3h all | 3h high water |
|---|---|---|---|---|---|---|---|
| Persistence (no change) | Validation 2024-25 | 0.208 | 0.696 | 0.367 | 1.277 | 0.496 | 1.723 |
| Linear (ridge) | Validation 2024-25 | 0.171 | 0.635 | 0.320 | 1.196 | 0.446 | 1.623 |
| Gradient boosting | Validation 2024-25 | 0.148 | 0.524 | 0.270 | 1.020 | 0.373 | 1.439 |
| Gradient boosting, pre-2022 data only | Validation 2024-25 | 0.150 | 0.546 | 0.273 | 1.049 | 0.376 | 1.452 |
| Persistence (no change) | Test: Aug 2022 event | 0.533 | 1.504 | 0.969 | 2.857 | 1.322 | 3.978 |
| Linear (ridge) | Test: Aug 2022 event | 0.393 | 1.127 | 0.814 | 2.277 | 1.185 | 3.281 |
| Gradient boosting | Test: Aug 2022 event | 0.349 | 0.978 | 0.699 | 2.042 | 0.968 | 3.049 |
| Gradient boosting, pre-2022 data only | Test: Aug 2022 event | 0.360 | 1.034 | 0.710 | 2.135 | 0.973 | 3.056 |

val: rows per horizon = 631,376, high-water rows (1h) = 12,604
test: rows per horizon = 5,590, high-water rows (1h) = 226