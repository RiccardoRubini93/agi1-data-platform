-- One row per (city_id, local_date) for all monitored cities, built on
-- fct_weather_hourly (already deduplicated to one observation per local hour).
-- Same aggregates and same is_complete_day (>= 20 hourly observations) as
-- fct_weather_daily_city, which it matches for the TheLook cities.
-- thelook_country / thelook_city are NULL for the Italian cities.
-- It does not replace fct_weather_daily (last observation of the day, Italian, UTC).
SELECT
  city_id,
  city_name,
  thelook_country,
  thelook_city,
  lat,
  lon,
  timezone,
  local_date,
  COUNT(*) AS n_obs,
  MIN(temp_c) AS temp_min_c,
  MAX(temp_c) AS temp_max_c,
  AVG(temp_c) AS temp_mean_c,
  AVG(humidity_pct) AS humidity_mean_pct,
  MAX(wind_speed_ms) AS wind_max_ms,
  COALESCE(SUM(rain_1h_mm), 0) AS rain_mm,
  COUNTIF(COALESCE(rain_1h_mm, 0) > 0 OR weather_main IN ('Rain', 'Drizzle', 'Thunderstorm')) AS rainy_hours,
  COUNTIF(COALESCE(snow_1h_mm, 0) > 0 OR weather_main = 'Snow') AS snow_hours,
  COUNT(*) >= 20 AS is_complete_day
FROM `${project_id}.${mart_dataset}.fct_weather_hourly`
GROUP BY city_id, city_name, thelook_country, thelook_city, lat, lon, timezone, local_date
