Each experiment vs the model it competes with (marked *), decided on 2024-25 validation.
CSI = hits / (hits + misses + false alarms). Leads are minute-precise (scoring15.py).

| Experiment | Model | Val RMSE 1h high | Val RMSE 3h high | Val hits | Val misses | Val false alarms | Val CSI | Val median lead (min) | Test hits / onsets | Test false alarms | Test CSI |
|---|---|---|---|---|---|---|---|---|---|---|---|
| current model | hourly, 1-3 h, airport rain * | 1.287 | 3.547 | 179 | 142 | 135 | 0.393 | 45.000 | 20 / 24 | 8 | 0.625 |
| step15 | 15-minute steps | 1.268 | 3.554 | 276 | 45 | 331 | 0.423 | 30.000 | 23 / 24 | 15 | 0.590 |
| horizon6 | 1-6 h horizons | 1.287 | 3.547 | 187 | 134 | 188 | 0.367 | 45.000 | 20 / 24 | 9 | 0.606 |
| tune_hourly | hourly, warning sensitivity f tuned on validation (f=0) | n/a | n/a | 179 | 142 | 135 | 0.393 | 45.000 | 20 / 24 | 8 | 0.625 |
| tune15 | 15-minute steps, f tuned on validation (f=-0.05) = NEW HEADLINE | n/a | n/a | 253 | 68 | 221 | 0.467 | 30.000 | 18 / 24 | 11 | 0.514 |
| mrms15 | 15-min, same span, airport rain * | n/a | n/a | 221 | 100 | 228 | 0.403 | 30.000 | 15 / 24 | 14 | 0.395 |
| mrms15 | 15-min, same span, airport + MRMS radar | n/a | n/a | 236 | 85 | 241 | 0.420 | 30.000 | 15 / 24 | 14 | 0.395 |
| mrms15_full | 15-min, all years, airport + MRMS radar (blank before Oct 2020) | n/a | n/a | 243 | 78 | 204 | 0.463 | 30.000 | 16 / 24 | 12 | 0.444 |
| pergauge | pooled model, 6 biggest rivers * | 0.634 | 3.377 | 4 | 0 | 2 | 0.667 | 52.500 | 7 / 7 | 1 | 0.875 |
| pergauge | one model per gauge, 6 biggest rivers | 0.504 | 3.042 | 4 | 0 | 3 | 0.571 | 52.500 | 6 / 7 | 0 | 0.857 |
| mrms | same span, airport rain only * | 1.340 | 3.658 | 158 | 163 | 136 | 0.346 | 45.000 | 18 / 24 | 6 | 0.600 |
| mrms | same span, airport + MRMS radar | 1.295 | 3.623 | 173 | 148 | 134 | 0.380 | 45.000 | 18 / 24 | 7 | 0.581 |
| mrms | same span, MRMS radar only | 1.361 | 3.826 | 144 | 177 | 91 | 0.349 | 45.000 | 11 / 24 | 2 | 0.423 |
| usgsrain | 2023 only, airport rain * | 1.476 | 4.075 | 110 | 211 | 141 | 0.238 | 45.000 | n/a | n/a | n/a |
| usgsrain | 2023 only, airport + USGS rain gauges | 1.373 | 3.937 | 150 | 171 | 254 | 0.261 | 45.000 | n/a | n/a | n/a |