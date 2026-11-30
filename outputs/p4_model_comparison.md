Error = RMSE of predicted water level, in feet (lower is better).
"High water" = hours when the real level was at/above the gauge's high-water threshold.

| Model | Split | 1h all | 1h high water | 2h all | 2h high water | 3h all | 3h high water |
|---|---|---|---|---|---|---|---|
| Persistence (no change) | Validation 2024-25 | 0.211 | 1.723 | 0.372 | 3.160 | 0.503 | 4.266 |
| Linear (ridge) | Validation 2024-25 | 0.173 | 1.569 | 0.324 | 2.957 | 0.452 | 4.014 |
| Gradient boosting | Validation 2024-25 | 0.150 | 1.287 | 0.273 | 2.518 | 0.378 | 3.547 |
| Gradient boosting, pre-2022 data only | Validation 2024-25 | 0.150 | 1.293 | 0.276 | 2.537 | 0.380 | 3.567 |
| Persistence (no change) | Test: Aug 2022 event | 0.533 | 1.503 | 0.972 | 2.874 | 1.325 | 3.994 |
| Linear (ridge) | Test: Aug 2022 event | 0.392 | 1.113 | 0.818 | 2.294 | 1.193 | 3.318 |
| Gradient boosting | Test: Aug 2022 event | 0.350 | 0.966 | 0.695 | 2.005 | 0.962 | 3.021 |
| Gradient boosting, pre-2022 data only | Test: Aug 2022 event | 0.361 | 1.048 | 0.703 | 2.082 | 0.970 | 3.038 |

val: rows per horizon = 613,986, high-water rows (1h) = 2,055
test: rows per horizon = 5,446, high-water rows (1h) = 221