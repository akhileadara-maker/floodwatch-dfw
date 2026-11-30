Error = RMSE of predicted water level, in feet (lower is better).
"High water" = hours when the real level was at/above the gauge's high-water threshold.

| Model | Split | 1h all | 1h high water | 2h all | 2h high water | 3h all | 3h high water |
|---|---|---|---|---|---|---|---|
| Persistence (no change) | Validation 2024-25 | 0.241 | 2.010 | 0.425 | 3.712 | 0.571 | 4.937 |
| Linear (ridge) | Validation 2024-25 | 0.193 | 1.801 | 0.370 | 3.563 | 0.518 | 4.811 |
| Gradient boosting | Validation 2024-25 | 0.168 | 1.487 | 0.310 | 3.017 | 0.429 | 4.236 |
| Gradient boosting, pre-2022 data only | Validation 2024-25 | 0.168 | 1.492 | 0.312 | 3.018 | 0.430 | 4.207 |
| Persistence (no change) | Test: Aug 2022 event | 0.623 | 1.626 | 1.143 | 3.235 | 1.554 | 4.480 |
| Linear (ridge) | Test: Aug 2022 event | 0.461 | 1.236 | 0.983 | 2.465 | 1.431 | 3.705 |
| Gradient boosting | Test: Aug 2022 event | 0.374 | 0.959 | 0.760 | 2.166 | 1.087 | 3.346 |
| Gradient boosting, pre-2022 data only | Test: Aug 2022 event | 0.386 | 0.993 | 0.769 | 2.143 | 1.096 | 3.388 |

val: rows per horizon = 208,820, high-water rows (1h) = 904
test: rows per horizon = 1,849, high-water rows (1h) = 97