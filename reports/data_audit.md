# Data audit (Milestone 1)

Generated 2026-11-12 09:46 UTC by `python -m ground.pipeline audit`. Do not edit by hand; rerun instead.
Grid `yaba-bariga-r8-v1`, issue hour 12:00 UTC, 24 h windows. All times UTC. Read-only: the hold-out is not touched.

## Flags

- 34 issue days have incomplete forecast windows
- observed rainfall imerg-early not downloaded (D-014)
- observed rainfall imerg-late not downloaded (D-014)
- observed rainfall imerg-final not downloaded (D-014)
- no flood evidence collected: Milestone 0 needs at least one usable source (stop rule, §16)

## 1. Sources (manifest)

| provider | records | files | missing_files | checksum_mismatch | first_retrieved | last_retrieved | licence | repeated_records |
|---|---|---|---|---|---|---|---|---|
| cop30 | 1 | 1 | 0 | 0 | 2026-10-29 | 2026-10-29 | Copernicus DEM licence (free, with attribution: produced using Copernicus WorldDEM-30) | 0 |
| fabdem | 1 | 1 | 0 | 0 | 2026-10-29 | 2026-10-29 | CC BY-NC-SA 4.0 (FABDEM V1-2, University of Bristol) | 0 |
| open-meteo-previous-runs | 28 | 28 | 0 | 0 | 2026-10-29 | 2026-10-29 | CC BY 4.0 (Open-Meteo); free for non-commercial use | 0 |
| osm-overpass | 32 | 32 | 0 | 0 | 2026-11-12 | 2026-11-12 | ODbL 1.0 (© OpenStreetMap contributors) | 0 |

## 2. Grid

| cells | duplicate_cell_ids | cv_blocks | cells_per_block | area_km2 | grid_version |
|---|---|---|---|---|---|
| 55 | 0 | 14 | 1–7 | 33.2 | yaba-bariga-r8-v1 |

## 3. Forecast rows (Open-Meteo Previous Runs)

| rows_stored | duplicate_rows | conflicting_keys | unique_rows |
|---|---|---|---|
| 8,803,080 | 59,400 | 0 | 8,743,680 |

Per model and lead (`lead_offset_days`), after removing duplicates:

| model | lead_offset_days | rows | null_share | valid_from | valid_to | first_non_null |
|---|---|---|---|---|---|---|
| ecmwf_ifs025 | 1 | 971,520 | 5.0% | 2023-12-29 | 2026-01-02 23:00 | 2024-02-03 22:00 |
| ecmwf_ifs025 | 2 | 971,520 | 5.2% | 2023-12-29 | 2026-01-02 23:00 | 2024-02-04 22:00 |
| ecmwf_ifs025 | 3 | 971,520 | 5.3% | 2023-12-29 | 2026-01-02 23:00 | 2024-02-05 22:00 |
| gfs_seamless | 1 | 971,520 | 2.9% | 2023-12-29 | 2026-01-02 23:00 | 2024-01-19 12:00 |
| gfs_seamless | 2 | 971,520 | 3.1% | 2023-12-29 | 2026-01-02 23:00 | 2024-01-20 12:00 |
| gfs_seamless | 3 | 971,520 | 3.2% | 2023-12-29 | 2026-01-02 23:00 | 2024-01-21 12:00 |
| icon_seamless | 1 | 971,520 | 2.9% | 2023-12-29 | 2026-01-02 23:00 | 2024-01-19 12:00 |
| icon_seamless | 2 | 971,520 | 3.1% | 2023-12-29 | 2026-01-02 23:00 | 2024-01-20 12:00 |
| icon_seamless | 3 | 971,520 | 3.2% | 2023-12-29 | 2026-01-02 23:00 | 2024-01-21 12:00 |

Share of missing day-1 values per month:

| month | ecmwf_ifs025 | gfs_seamless | icon_seamless |
|---|---|---|---|
| 2023-12 | 100.0% | 100.0% | 100.0% |
| 2024-01 | 100.0% | 59.7% | 59.7% |
| 2024-02 | 10.1% | 0.0% | 0.0% |
| 2024-03 | 0.0% | 0.0% | 0.0% |
| 2024-04 | 0.0% | 0.0% | 0.0% |
| 2024-05 | 0.0% | 0.0% | 0.0% |
| 2024-06 | 0.0% | 0.0% | 0.0% |
| 2024-07 | 0.0% | 0.0% | 0.0% |
| 2024-08 | 0.0% | 0.0% | 0.0% |
| 2024-09 | 0.0% | 0.0% | 0.0% |
| 2024-10 | 0.0% | 0.0% | 0.0% |
| 2024-11 | 0.0% | 0.0% | 0.0% |
| 2024-12 | 0.0% | 0.0% | 0.0% |
| 2025-01 | 0.0% | 0.0% | 0.0% |
| 2025-02 | 0.0% | 0.0% | 0.0% |
| 2025-03 | 0.0% | 0.0% | 0.0% |
| 2025-04 | 0.0% | 0.0% | 0.0% |
| 2025-05 | 0.0% | 0.0% | 0.0% |
| 2025-06 | 0.0% | 0.0% | 0.0% |
| 2025-07 | 0.0% | 0.0% | 0.0% |
| 2025-08 | 0.0% | 0.0% | 0.0% |
| 2025-09 | 0.0% | 0.0% | 0.0% |
| 2025-10 | 0.0% | 0.0% | 0.0% |
| 2025-11 | 0.0% | 0.0% | 0.0% |
| 2025-12 | 0.0% | 0.0% | 0.0% |
| 2026-01 | 0.0% | 0.0% | 0.0% |

## 4. Window features

| rows | cells | issue_days | first_issue | last_issue | duplicate_cell_issue | rows_without_available_at | rows_available_after_issue | complete_share | windows_missing_a_model | median_spread_across_cells_mm |
|---|---|---|---|---|---|---|---|---|---|---|
| 40,205 | 55 | 731 | 2024-01-01 12:00 | 2025-12-31 12:00 | 0 | 990 | 0 | 95.3% | 825 | 0.033 |

By split (a window counts only if it lies entirely inside a split):

| split | issue_days | rows | complete_share | mean_missing_hours | first_issue | last_issue |
|---|---|---|---|---|---|---|
| development | 145 | 7,975 | 100.0% | 0.000 | 2025-08-08 12:00 | 2025-12-30 12:00 |
| none (gap or boundary) | 9 | 495 | 100.0% | 0.000 | 2025-07-31 12:00 | 2025-12-31 12:00 |
| train | 577 | 31,735 | 94.1% | 1.4 | 2024-01-01 12:00 | 2025-07-30 12:00 |

By month (`wet_windows` = share of cell-windows with forecast rain ≥ 5 mm):

| month | issue_days | complete_share | rain_median | rain_p90 | rain_max | wet_windows |
|---|---|---|---|---|---|---|
| 2024-01 | 31 | 0.0% | 0.000 | 0.000 | 0.050 | 0.0% |
| 2024-02 | 29 | 89.7% | 0.233 | 2.0 | 6.9 | 3.4% |
| 2024-03 | 31 | 100.0% | 0.967 | 2.3 | 5.1 | 3.0% |
| 2024-04 | 30 | 100.0% | 1.1 | 3.8 | 7.1 | 3.3% |
| 2024-05 | 31 | 100.0% | 3.9 | 8.4 | 10.7 | 35.5% |
| 2024-06 | 30 | 100.0% | 6.5 | 16.9 | 54.0 | 63.2% |
| 2024-07 | 31 | 100.0% | 3.9 | 17.4 | 31.0 | 37.2% |
| 2024-08 | 31 | 100.0% | 1.2 | 7.5 | 18.2 | 19.4% |
| 2024-09 | 30 | 100.0% | 4.0 | 9.3 | 29.3 | 40.0% |
| 2024-10 | 31 | 100.0% | 5.0 | 17.3 | 30.7 | 51.6% |
| 2024-11 | 30 | 100.0% | 0.800 | 3.6 | 10.8 | 10.0% |
| 2024-12 | 31 | 100.0% | 0.033 | 0.567 | 0.800 | 0.0% |
| 2025-01 | 31 | 100.0% | 0.500 | 1.5 | 2.4 | 0.0% |
| 2025-02 | 28 | 100.0% | 1.1 | 2.6 | 9.4 | 3.6% |
| 2025-03 | 31 | 100.0% | 1.4 | 3.0 | 3.9 | 0.0% |
| 2025-04 | 30 | 100.0% | 1.7 | 5.4 | 16.8 | 13.3% |
| 2025-05 | 31 | 100.0% | 2.7 | 8.8 | 37.3 | 29.0% |
| 2025-06 | 30 | 100.0% | 5.4 | 12.3 | 38.9 | 56.5% |
| 2025-07 | 31 | 100.0% | 1.4 | 23.4 | 34.5 | 29.0% |
| 2025-08 | 31 | 100.0% | 1.4 | 9.3 | 15.3 | 22.6% |
| 2025-09 | 30 | 100.0% | 4.4 | 14.3 | 19.0 | 44.9% |
| 2025-10 | 31 | 100.0% | 4.2 | 7.6 | 32.7 | 48.2% |
| 2025-11 | 30 | 100.0% | 1.3 | 4.5 | 10.3 | 8.2% |
| 2025-12 | 31 | 100.0% | 1.2 | 2.4 | 6.8 | 3.2% |

Largest lead offset used per window: N=1: 55, N=2: 39,160, N=none: 990

Columns with missing values: `wx_fc_rain_window_sum` 2.5%, `wx_fc_rain_window_max_1h` 2.5%, `wx_fc_model_spread` 2.5%, `fc_max_lead_offset_days` 2.5%, `max_available_at` 2.5%

Issue days with incomplete windows (34): 2024-01-01, 2024-01-02, 2024-01-03, 2024-01-04, 2024-01-05, 2024-01-06, 2024-01-07, 2024-01-08, 2024-01-09, 2024-01-10, 2024-01-11, 2024-01-12, 2024-01-13, 2024-01-14, 2024-01-15 … and 19 more

## 5. Static features (terrain, built environment)

| product | feature | cells | missing | min | median | max |
|---|---|---|---|---|---|---|
| terrain cop30 | phy_elev_mean | 55 | 0 | 0.000 | 5.1 | 19.2 |
| terrain cop30 | phy_hand_p10 | 55 | 0 | 0.000 | 0.000 | 9.6 |
| terrain cop30 | phy_hand_median | 55 | 0 | 0.000 | 2.0 | 13.3 |
| terrain cop30 | phy_low_hand_frac | 55 | 0 | 0.000 | 0.300 | 1.0 |
| terrain cop30 | phy_twi_mean | 55 | 0 | 8.0 | 8.7 | 12.5 |
| terrain cop30 | phy_slope_mean | 55 | 0 | 0.000 | 2.0 | 3.6 |
| terrain cop30 | phy_water_frac | 55 | 0 | 0.000 | 0.000 | 1.0 |
| terrain cop30 | (cells absent from file) | 55 | 0 | – | – | – |
| terrain fabdem | phy_elev_mean | 55 | 0 | 0.000 | 2.7 | 16.5 |
| terrain fabdem | phy_hand_p10 | 55 | 0 | 0.000 | 0.030 | 7.8 |
| terrain fabdem | phy_hand_median | 55 | 0 | 0.000 | 0.970 | 11.7 |
| terrain fabdem | phy_low_hand_frac | 55 | 0 | 0.000 | 0.506 | 1.0 |
| terrain fabdem | phy_twi_mean | 55 | 0 | 9.2 | 10.4 | 12.4 |
| terrain fabdem | phy_slope_mean | 55 | 0 | 0.000 | 0.417 | 1.5 |
| terrain fabdem | phy_water_frac | 55 | 0 | 0.000 | 0.000 | 1.0 |
| terrain fabdem | (cells absent from file) | 55 | 0 | – | – | – |
| OSM 20240101 | built_impervious_frac | 55 | 0 | 0.000 | 0.186 | 0.503 |
| OSM 20240101 | built_building_frac | 55 | 0 | 0.000 | 0.107 | 0.454 |
| OSM 20240101 | built_building_per_km2 | 55 | 0 | 0.000 | 466.1 | 8,214.6 |
| OSM 20240101 | built_road_km_per_km2 | 55 | 0 | 0.000 | 13.9 | 20.8 |
| OSM 20240101 | built_drain_km_per_km2 | 55 | 0 | 0.000 | 0.000 | 15.5 |
| OSM 20240101 | (cells absent from file) | 55 | 0 | – | – | – |
| OSM 20260331 | built_impervious_frac | 55 | 0 | 0.000 | 0.325 | 0.483 |
| OSM 20260331 | built_building_frac | 55 | 0 | 0.000 | 0.225 | 0.444 |
| OSM 20260331 | built_building_per_km2 | 55 | 0 | 0.000 | 1,205.5 | 7,768.0 |
| OSM 20260331 | built_road_km_per_km2 | 55 | 0 | 0.000 | 14.9 | 21.1 |
| OSM 20260331 | built_drain_km_per_km2 | 55 | 0 | 0.000 | 0.000 | 11.1 |
| OSM 20260331 | (cells absent from file) | 55 | 0 | – | – | – |

## 6. Observed rainfall (IMERG)

| product | status |
|---|---|
| imerg-early | not downloaded |
| imerg-late | not downloaded |
| imerg-final | not downloaded |

## 7. Flood evidence and label readiness

Evidence items by the period their event started in (counts only; labels come from the protocol):

| split | items | assigned_to_cell | qualifying_severity | distinct_cell_days | source_groups |
|---|---|---|---|---|---|
| train | 0 | 0 | 0 | 0 | 0 |
| development | 0 | 0 | 0 | 0 | 0 |
| holdout | 0 | 0 | 0 | 0 | 0 |

Labels possible today (every other cell-window is **unknown**, never negative):

| split | cell_windows | evidence_cell_days | negative_basis_available | max_known_share |
|---|---|---|---|---|
| development | 7,975 | 0 | no (no Final rain yet) | 0.0% |
| train | 31,735 | 0 | no (no Final rain yet) | 0.0% |
