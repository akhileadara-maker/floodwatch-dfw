Error = RMSE of predicted water level, in feet (lower is better).
"High water" = hours when the real level was at/above the gauge's high-water threshold.

| Model | Split | 1h all | 1h high water | 2h all | 2h high water | 3h all | 3h high water |
|---|---|---|---|---|---|---|---|
| Persistence (no change) | Validation 2024-25 | 0.211 | 1.723 | 0.372 | 3.160 | 0.503 | 4.266 |
| Linear (ridge) | Validation 2024-25 | 0.173 | 1.569 | 0.324 | 2.957 | 0.452 | 4.014 |
| Gradient boosting | Validation 2024-25 | 0.150 | 1.287 | 0.273 | 2.518 | 0.378 | 3.547 |
| Persistence (no change) | Test: Aug 2022 event | 0.533 | 1.503 | 0.972 | 2.874 | 1.325 | 3.994 |
| Linear (ridge) | Test: Aug 2022 event | 0.392 | 1.113 | 0.818 | 2.294 | 1.193 | 3.318 |
| Gradient boosting | Test: Aug 2022 event | 0.350 | 0.966 | 0.695 | 2.005 | 0.962 | 3.021 |

STRICT CHECK: model, cleaning statistics and thresholds all from data before Aug 10, 2022
(its own dataset and thresholds, so compare it with persistence on the same rows):

| Model | Split | 1h all | 1h high water | 2h all | 2h high water | 3h all | 3h high water |
|---|---|---|---|---|---|---|---|
| Persistence (no change) | Validation 2024-25 | 0.212 | 1.736 | 0.373 | 3.157 | 0.504 | 4.285 |
| Gradient boosting, strict | Validation 2024-25 | 0.150 | 1.295 | 0.274 | 2.554 | 0.379 | 3.587 |
| Persistence (no change) | Test: Aug 2022 event | 0.533 | 1.564 | 0.972 | 2.941 | 1.325 | 4.094 |
| Gradient boosting, strict | Test: Aug 2022 event | 0.354 | 1.019 | 0.702 | 2.137 | 0.983 | 3.167 |

val: rows per horizon = 613,986, high-water rows (1h) = 2,055
test: rows per horizon = 5,446, high-water rows (1h) = 221