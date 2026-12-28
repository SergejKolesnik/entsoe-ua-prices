"""SQLite repository for raw artifacts and normalized market prices."""

from __future__ import annotations

import sqlite3
import hashlib
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

from market_forecast.domain import (
    CrossBorderFlow, GasConsumptionDay, GasProcurementMonth,
    HourlyMarketPrice, IntradayMarketResult, PowerProfileObservation, WeatherForecastPoint,
)
from market_forecast.persistence.raw_artifacts import StoredArtifact
from market_forecast.domain.gas_history import GasHistoryMonth
from market_forecast.domain.gas_indices import GasIndexObservation


class SQLiteMarketRepository:
    """Own the transactional SQLite contract for collected market data."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def initialize(self) -> None:
        """Create the database and schema when missing."""

        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection, connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS raw_artifacts (
                    id INTEGER PRIMARY KEY,
                    sha256 TEXT NOT NULL,
                    source TEXT NOT NULL,
                    delivery_date TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    local_path TEXT NOT NULL,
                    byte_count INTEGER NOT NULL CHECK (byte_count > 0),
                    fetched_at_utc TEXT NOT NULL,
                    validation_status TEXT NOT NULL,
                    UNIQUE (source, delivery_date, sha256)
                );

                CREATE TABLE IF NOT EXISTS market_prices (
                    id INTEGER PRIMARY KEY,
                    delivery_start_utc TEXT NOT NULL,
                    delivery_end_utc TEXT NOT NULL,
                    settlement_period INTEGER NOT NULL CHECK (settlement_period > 0),
                    price TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    bidding_zone TEXT NOT NULL,
                    market TEXT NOT NULL,
                    source TEXT NOT NULL,
                    volume_mwh TEXT,
                    source_revision TEXT,
                    raw_artifact_id INTEGER NOT NULL REFERENCES raw_artifacts(id),
                    ingested_at_utc TEXT NOT NULL,
                    UNIQUE (source, market, bidding_zone, delivery_start_utc)
                );

                CREATE INDEX IF NOT EXISTS idx_market_prices_delivery
                ON market_prices (delivery_start_utc, bidding_zone, market);

                CREATE TABLE IF NOT EXISTS intraday_market_results (
                    id INTEGER PRIMARY KEY,
                    delivery_start_utc TEXT NOT NULL,
                    delivery_end_utc TEXT NOT NULL,
                    settlement_period INTEGER NOT NULL CHECK (settlement_period > 0),
                    weighted_price_uah_per_mwh TEXT NOT NULL,
                    minimum_price_uah_per_mwh TEXT NOT NULL,
                    maximum_price_uah_per_mwh TEXT NOT NULL,
                    last_price_uah_per_mwh TEXT NOT NULL,
                    sale_volume_mwh TEXT NOT NULL,
                    purchase_volume_mwh TEXT NOT NULL,
                    declared_sale_volume_mwh TEXT NOT NULL,
                    declared_purchase_volume_mwh TEXT NOT NULL,
                    source TEXT NOT NULL,
                    raw_artifact_id INTEGER NOT NULL REFERENCES raw_artifacts(id),
                    ingested_at_utc TEXT NOT NULL,
                    UNIQUE (source, delivery_start_utc)
                );

                CREATE INDEX IF NOT EXISTS idx_intraday_market_results_delivery
                ON intraday_market_results (delivery_start_utc);

                CREATE TABLE IF NOT EXISTS exchange_rates (
                    effective_date TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    rate_uah_per_unit TEXT NOT NULL,
                    source TEXT NOT NULL,
                    fetched_at_utc TEXT NOT NULL,
                    PRIMARY KEY (effective_date, currency, source)
                );

                CREATE TABLE IF NOT EXISTS cross_border_flows (
                    id INTEGER PRIMARY KEY,
                    delivery_start_utc TEXT NOT NULL,
                    delivery_end_utc TEXT NOT NULL,
                    source_zone TEXT NOT NULL,
                    target_zone TEXT NOT NULL,
                    power_mw TEXT NOT NULL,
                    source TEXT NOT NULL,
                    source_revision TEXT,
                    ingested_at_utc TEXT NOT NULL,
                    UNIQUE (source, source_zone, target_zone, delivery_start_utc)
                );

                CREATE INDEX IF NOT EXISTS idx_cross_border_flows_delivery
                ON cross_border_flows (delivery_start_utc, source_zone, target_zone);

                CREATE TABLE IF NOT EXISTS weather_forecasts (
                    source TEXT NOT NULL,
                    model TEXT NOT NULL,
                    location_id TEXT NOT NULL,
                    latitude TEXT NOT NULL,
                    longitude TEXT NOT NULL,
                    forecast_vintage_utc TEXT NOT NULL,
                    valid_start_utc TEXT NOT NULL,
                    temperature_c TEXT NOT NULL,
                    cloud_cover_percent TEXT NOT NULL,
                    shortwave_radiation_wm2 TEXT NOT NULL,
                    wind_speed_100m_kmh TEXT NOT NULL,
                    raw_artifact_id INTEGER NOT NULL REFERENCES raw_artifacts(id),
                    ingested_at_utc TEXT NOT NULL,
                    PRIMARY KEY (
                        source, model, location_id,
                        forecast_vintage_utc, valid_start_utc
                    )
                );

                CREATE INDEX IF NOT EXISTS idx_weather_forecasts_valid
                ON weather_forecasts (valid_start_utc, forecast_vintage_utc);

                CREATE TABLE IF NOT EXISTS power_profile_observations (
                    delivery_start_local TEXT PRIMARY KEY,
                    delivery_date TEXT NOT NULL,
                    hour INTEGER NOT NULL CHECK (hour >= 0 AND hour < 24),
                    planned_purchase_mwh TEXT,
                    purchased_mwh TEXT,
                    gpu_mwh TEXT,
                    ses_mwh TEXT,
                    grid_export_mwh TEXT,
                    technology_consumption_mwh TEXT,
                    power_consumption_mwh TEXT,
                    imbalance_mwh TEXT,
                    planned_sale_mwh TEXT,
                    sold_mwh TEXT,
                    sale_imbalance_mwh TEXT,
                    source_sheet TEXT NOT NULL,
                    imported_at_utc TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_power_profile_delivery
                ON power_profile_observations (delivery_date);

                CREATE TABLE IF NOT EXISTS collection_attempts (
                    id INTEGER PRIMARY KEY,
                    source TEXT NOT NULL,
                    delivery_date TEXT NOT NULL,
                    attempted_at_utc TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('collected', 'unpublished', 'failed')),
                    inserted_records INTEGER NOT NULL DEFAULT 0 CHECK (inserted_records >= 0),
                    message TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_collection_attempts_latest
                ON collection_attempts (source, attempted_at_utc DESC);

                CREATE TABLE IF NOT EXISTS generation_unavailability (
                    source TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    bidding_zone TEXT NOT NULL,
                    unit_name TEXT,
                    business_type TEXT,
                    available_capacity_mw TEXT,
                    start_utc TEXT,
                    end_utc TEXT,
                    raw_artifact_id INTEGER REFERENCES raw_artifacts(id),
                    ingested_at_utc TEXT NOT NULL,
                    PRIMARY KEY (source, event_id)
                );

                CREATE INDEX IF NOT EXISTS idx_generation_unavailability_period
                ON generation_unavailability (start_utc, end_utc, bidding_zone);

                CREATE TABLE IF NOT EXISTS forecast_runs (
                    id INTEGER PRIMARY KEY,
                    target_delivery_date TEXT NOT NULL,
                    issued_at_utc TEXT NOT NULL,
                    training_cutoff_date TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    model_version TEXT NOT NULL,
                    backtest_days INTEGER NOT NULL CHECK (backtest_days > 0),
                    backtest_observations INTEGER NOT NULL CHECK (backtest_observations > 0),
                    mae TEXT NOT NULL,
                    rmse TEXT NOT NULL,
                    absolute_error_p80 TEXT NOT NULL,
                    UNIQUE (target_delivery_date, model_name, model_version)
                );

                CREATE TABLE IF NOT EXISTS forecast_points (
                    id INTEGER PRIMARY KEY,
                    forecast_run_id INTEGER NOT NULL REFERENCES forecast_runs(id),
                    delivery_start_utc TEXT NOT NULL,
                    predicted_price TEXT NOT NULL,
                    interval_low TEXT NOT NULL,
                    interval_high TEXT NOT NULL,
                    method TEXT NOT NULL,
                    sample_count INTEGER NOT NULL CHECK (sample_count > 0),
                    UNIQUE (forecast_run_id, delivery_start_utc)
                );

                CREATE TABLE IF NOT EXISTS gas_procurement_months (
                    reporting_month TEXT PRIMARY KEY,
                    commodity_price_uah_per_1000m3 TEXT NOT NULL,
                    distribution_price_uah_per_1000m3 TEXT NOT NULL,
                    capacity_price_uah_per_1000m3 TEXT NOT NULL,
                    total_price_uah_per_1000m3 TEXT NOT NULL,
                    planned_volume_m3 TEXT NOT NULL,
                    vat_included INTEGER NOT NULL CHECK (vat_included IN (0, 1)),
                    source_sheet TEXT NOT NULL,
                    imported_at_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS gas_consumption_days (
                    delivery_date TEXT PRIMARY KEY,
                    planned_volume_m3 TEXT NOT NULL,
                    actual_volume_m3 TEXT,
                    source_sheet TEXT NOT NULL,
                    imported_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS gas_monthly_history (
                    reporting_month TEXT PRIMARY KEY,
                    commodity_price_excluding_vat TEXT NOT NULL,
                    commodity_price TEXT NOT NULL,
                    transportation_price TEXT NOT NULL,
                    distribution_price TEXT NOT NULL,
                    total_price TEXT NOT NULL,
                    plant_volume_m3 TEXT NOT NULL,
                    sanatorium_volume_m3 TEXT NOT NULL,
                    total_volume_m3 TEXT NOT NULL,
                    amount_uah TEXT NOT NULL,
                    vat_included INTEGER NOT NULL CHECK (vat_included = 1),
                    source_url TEXT NOT NULL,
                    source_sheet TEXT NOT NULL,
                    raw_sha256 TEXT NOT NULL,
                    imported_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS gas_price_history (
                    reporting_month TEXT PRIMARY KEY,
                    commodity_price TEXT NOT NULL,
                    distribution_price TEXT NOT NULL,
                    capacity_price TEXT NOT NULL,
                    total_price TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    source_sheet TEXT NOT NULL,
                    raw_sha256 TEXT NOT NULL,
                    imported_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS gas_market_indices (
                    series TEXT NOT NULL,
                    quote_date TEXT NOT NULL,
                    delivery_date TEXT NOT NULL,
                    price TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    unit TEXT NOT NULL,
                    vat TEXT NOT NULL,
                    payment_terms TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    raw_sha256 TEXT NOT NULL,
                    available_at_utc TEXT NOT NULL,
                    PRIMARY KEY (series, quote_date, delivery_date, payment_terms)
                );
                CREATE INDEX IF NOT EXISTS idx_gas_market_indices_delivery
                ON gas_market_indices (delivery_date, series);
                """
            )
            columns = {row[1] for row in connection.execute("PRAGMA table_info(gas_monthly_history)")}
            if "commodity_price_excluding_vat" not in columns:
                connection.execute("ALTER TABLE gas_monthly_history ADD COLUMN commodity_price_excluding_vat TEXT")
            profile_columns = {row[1] for row in connection.execute("PRAGMA table_info(power_profile_observations)")}
            for column in ("planned_sale_mwh", "sold_mwh", "sale_imbalance_mwh"):
                if column not in profile_columns:
                    connection.execute(f"ALTER TABLE power_profile_observations ADD COLUMN {column} TEXT")

    def store_gas_history(
        self, months: Iterable[GasHistoryMonth], source_url: str, source_sheet: str,
        raw_sha256: str, imported_at_utc: datetime,
    ) -> int:
        """Insert a complete verified year atomically; reject conflicting history."""
        import re
        rows = list(months)
        if len(rows) != 12 or [r.reporting_month for r in rows] != [
            date(rows[0].reporting_month.year, m, 1) for m in range(1, 13)
        ]:
            raise ValueError("History import requires one complete ordered year")
        if not source_url.startswith("https://docs.google.com/spreadsheets/d/") or not source_sheet.strip():
            raise ValueError("Invalid history source")
        if not re.fullmatch(r"[0-9a-f]{64}", raw_sha256):
            raise ValueError("Invalid history raw hash")
        imported_at = _utc_iso(imported_at_utc, "imported_at_utc")
        self.initialize()
        inserted = 0
        with closing(self._connect()) as connection, connection:
            for row in rows:
                numbers = tuple(getattr(row, name) for name in (
                    "commodity_price_excluding_vat", "commodity_price", "transportation_price", "distribution_price", "total_price",
                    "plant_volume_m3", "sanatorium_volume_m3", "total_volume_m3", "amount_uah",
                ))
                cursor = connection.execute(
                    """INSERT INTO gas_monthly_history (
                         reporting_month, commodity_price_excluding_vat, commodity_price,
                         transportation_price, distribution_price, total_price, plant_volume_m3,
                         sanatorium_volume_m3, total_volume_m3, amount_uah, vat_included,
                         source_url, source_sheet, raw_sha256, imported_at_utc
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(reporting_month) DO NOTHING""",
                    (row.reporting_month.isoformat(), *map(str, numbers), True,
                     source_url, source_sheet, raw_sha256, imported_at),
                )
                inserted += cursor.rowcount
                stored = connection.execute(
                    """SELECT commodity_price_excluding_vat, commodity_price, transportation_price, distribution_price, total_price,
                              plant_volume_m3, sanatorium_volume_m3, total_volume_m3, amount_uah,
                              vat_included, source_url, source_sheet
                       FROM gas_monthly_history WHERE reporting_month = ?""",
                    (row.reporting_month.isoformat(),),
                ).fetchone()
                legacy_price_missing = stored[0] is None
                if legacy_price_missing and tuple(Decimal(v) for v in stored[1:9]) == numbers[1:]:
                    connection.execute(
                        "UPDATE gas_monthly_history SET commodity_price_excluding_vat = ?, raw_sha256 = ?, imported_at_utc = ? WHERE reporting_month = ?",
                        (str(numbers[0]), raw_sha256, imported_at, row.reporting_month.isoformat()),
                    )
                    stored = connection.execute(
                        """SELECT commodity_price_excluding_vat, commodity_price, transportation_price, distribution_price, total_price,
                                  plant_volume_m3, sanatorium_volume_m3, total_volume_m3, amount_uah,
                                  vat_included, source_url, source_sheet
                           FROM gas_monthly_history WHERE reporting_month = ?""",
                        (row.reporting_month.isoformat(),),
                    ).fetchone()
                if (tuple(Decimal(v) for v in stored[:9]) != numbers
                        or not stored[9] or stored[10:] != (source_url, source_sheet)):
                    raise ValueError(f"Conflicting gas history for {row.reporting_month}; no rows committed")
        return inserted

    def list_gas_history(self) -> list[tuple]:
        """Read monthly facts with native VAT and source metadata in date order."""
        self.initialize()
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT reporting_month, commodity_price_excluding_vat, commodity_price, transportation_price, distribution_price,
                          total_price, plant_volume_m3, sanatorium_volume_m3, total_volume_m3,
                          amount_uah, vat_included, source_url, source_sheet, raw_sha256, imported_at_utc
                   FROM gas_monthly_history ORDER BY reporting_month"""
            ).fetchall()
        return [(date.fromisoformat(r[0]), *(Decimal(v) for v in r[1:10]), bool(r[10]),
                 *r[11:14], _parse_utc(r[14])) for r in rows]

    def store_gas_price_history(
        self, month: GasProcurementMonth, source_url: str, raw_sha256: str, imported_at_utc: datetime,
    ) -> int:
        """Store a price-only historical month without any consumption plan or daily facts."""
        import re
        if month.vat_included or not source_url.startswith("https://docs.google.com/spreadsheets/d/"):
            raise ValueError("Historical price source must be VAT-exclusive Google Sheets data")
        if not re.fullmatch(r"[0-9a-f]{64}", raw_sha256):
            raise ValueError("Invalid historical gas price raw hash")
        self.initialize()
        imported_at = _utc_iso(imported_at_utc, "imported_at_utc")
        values = (str(month.commodity_price_uah_per_1000m3), str(month.distribution_price_uah_per_1000m3),
                  str(month.capacity_price_uah_per_1000m3), str(month.total_price_uah_per_1000m3))
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO gas_price_history (
                       reporting_month, commodity_price, distribution_price, capacity_price, total_price,
                       source_url, source_sheet, raw_sha256, imported_at_utc
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(reporting_month) DO UPDATE SET
                       commodity_price = excluded.commodity_price, distribution_price = excluded.distribution_price,
                       capacity_price = excluded.capacity_price, total_price = excluded.total_price,
                       source_url = excluded.source_url, source_sheet = excluded.source_sheet,
                       raw_sha256 = excluded.raw_sha256, imported_at_utc = excluded.imported_at_utc""",
                (month.reporting_month.isoformat(), *values, source_url, month.source_sheet, raw_sha256, imported_at),
            )
        return 1

    def list_gas_price_history(self) -> list[tuple]:
        """Return price-only history, deliberately without any volume columns."""
        self.initialize()
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT reporting_month, commodity_price, distribution_price, capacity_price, total_price, "
                "source_url, source_sheet, raw_sha256, imported_at_utc FROM gas_price_history ORDER BY reporting_month"
            ).fetchall()
        return [(date.fromisoformat(row[0]), *(Decimal(value) for value in row[1:5]), *row[5:8], _parse_utc(row[8]))
                for row in rows]

    def store_gas_market_indices(
        self, observations: Iterable[GasIndexObservation], *, insert_only: bool = False,
    ) -> int:
        """Store indicators, optionally preserving existing quotes during recovery."""

        rows = list(observations)
        if not rows:
            raise ValueError("Gas market index import has no observations")
        on_conflict = "NOTHING" if insert_only else """UPDATE SET
                           price = excluded.price, currency = excluded.currency, unit = excluded.unit,
                           vat = excluded.vat, source_url = excluded.source_url,
                           raw_sha256 = excluded.raw_sha256, available_at_utc = excluded.available_at_utc"""
        written = 0
        self.initialize()
        with closing(self._connect()) as connection, connection:
            for row in rows:
                cursor = connection.execute(
                    """INSERT INTO gas_market_indices (
                           series, quote_date, delivery_date, price, currency, unit, vat,
                           payment_terms, source_url, raw_sha256, available_at_utc
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(series, quote_date, delivery_date, payment_terms) DO """ + on_conflict,
                    (
                        row.series, row.quote_date.isoformat(), row.delivery_date.isoformat(),
                        str(row.price), row.currency, row.unit, row.vat, row.payment_terms,
                        row.source_url, row.raw_sha256, _utc_iso(row.available_at, "available_at_utc"),
                    ),
                )
                written += cursor.rowcount
        return written

    def list_gas_market_indices(
        self, date_from: date | None = None, date_to: date | None = None,
    ) -> list[tuple]:
        """Return public gas indicators by gas/delivery date without filling gaps."""

        self.initialize()
        query = """SELECT series, quote_date, delivery_date, price, currency, unit, vat,
                          payment_terms, source_url, raw_sha256, available_at_utc
                   FROM gas_market_indices WHERE 1 = 1"""
        parameters: list[str] = []
        if date_from is not None:
            query += " AND delivery_date >= ?"
            parameters.append(date_from.isoformat())
        if date_to is not None:
            query += " AND delivery_date <= ?"
            parameters.append(date_to.isoformat())
        query += " ORDER BY delivery_date, series, payment_terms"
        with closing(self._connect()) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [(
            row[0], date.fromisoformat(row[1]), date.fromisoformat(row[2]), Decimal(row[3]),
            *row[4:10], _parse_utc(row[10])
        ) for row in rows]

    def store_gas_procurement(
        self,
        month: GasProcurementMonth,
        days: Iterable[GasConsumptionDay],
        imported_at_utc: datetime,
    ) -> tuple[int, int]:
        """Upsert one mutable source month and its daily actual observations."""

        imported_at = _utc_iso(imported_at_utc, "imported_at_utc")
        rows = list(days)
        if any(item.delivery_date.replace(day=1) != month.reporting_month for item in rows):
            raise ValueError("Gas daily rows must belong to reporting_month")
        self.initialize()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO gas_procurement_months (
                       reporting_month, commodity_price_uah_per_1000m3,
                       distribution_price_uah_per_1000m3,
                       capacity_price_uah_per_1000m3, total_price_uah_per_1000m3,
                       planned_volume_m3, vat_included, source_sheet, imported_at_utc
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(reporting_month) DO UPDATE SET
                       commodity_price_uah_per_1000m3 = excluded.commodity_price_uah_per_1000m3,
                       distribution_price_uah_per_1000m3 = excluded.distribution_price_uah_per_1000m3,
                       capacity_price_uah_per_1000m3 = excluded.capacity_price_uah_per_1000m3,
                       total_price_uah_per_1000m3 = excluded.total_price_uah_per_1000m3,
                       planned_volume_m3 = excluded.planned_volume_m3,
                       vat_included = excluded.vat_included,
                       source_sheet = excluded.source_sheet,
                       imported_at_utc = excluded.imported_at_utc""",
                (
                    month.reporting_month.isoformat(),
                    str(month.commodity_price_uah_per_1000m3),
                    str(month.distribution_price_uah_per_1000m3),
                    str(month.capacity_price_uah_per_1000m3),
                    str(month.total_price_uah_per_1000m3),
                    str(month.planned_volume_m3), month.vat_included,
                    month.source_sheet, imported_at,
                ),
            )
            for item in rows:
                connection.execute(
                    """INSERT INTO gas_consumption_days (
                           delivery_date, planned_volume_m3, actual_volume_m3,
                           source_sheet, imported_at_utc
                       ) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(delivery_date) DO UPDATE SET
                           planned_volume_m3 = excluded.planned_volume_m3,
                           actual_volume_m3 = excluded.actual_volume_m3,
                           source_sheet = excluded.source_sheet,
                           imported_at_utc = excluded.imported_at_utc""",
                    (
                        item.delivery_date.isoformat(), str(item.planned_volume_m3),
                        str(item.actual_volume_m3) if item.actual_volume_m3 is not None else None,
                        item.source_sheet, imported_at,
                    ),
                )
        return 1, len(rows)

    def store_gas_consumption_days(
        self, days: Iterable[GasConsumptionDay], imported_at_utc: datetime,
        *, allow_missing_actual: bool = False,
    ) -> int:
        """Upsert a complete, price-free monthly fact source without inventing prices."""

        rows = list(days)
        if not rows:
            raise ValueError("Gas consumption fact import has no daily rows")
        if len({item.delivery_date for item in rows}) != len(rows):
            raise ValueError("Gas consumption fact import has duplicate delivery dates")
        if not allow_missing_actual and any(item.actual_volume_m3 is None for item in rows):
            raise ValueError("Gas consumption fact import requires explicit commercial facts")
        imported_at = _utc_iso(imported_at_utc, "imported_at_utc")
        self.initialize()
        with closing(self._connect()) as connection, connection:
            for item in rows:
                connection.execute(
                    """INSERT INTO gas_consumption_days (
                           delivery_date, planned_volume_m3, actual_volume_m3,
                           source_sheet, imported_at_utc
                       ) VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(delivery_date) DO UPDATE SET
                           planned_volume_m3 = excluded.planned_volume_m3,
                           actual_volume_m3 = excluded.actual_volume_m3,
                           source_sheet = excluded.source_sheet,
                           imported_at_utc = excluded.imported_at_utc""",
                     (item.delivery_date.isoformat(), str(item.planned_volume_m3),
                      str(item.actual_volume_m3) if item.actual_volume_m3 is not None else None,
                      item.source_sheet, imported_at),
                )
        return len(rows)

    def list_gas_procurement_months(self) -> list[tuple]:
        """Return normalized monthly price composition in chronological order."""

        self.initialize()
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT reporting_month, commodity_price_uah_per_1000m3,
                          distribution_price_uah_per_1000m3,
                          capacity_price_uah_per_1000m3, total_price_uah_per_1000m3,
                          planned_volume_m3, vat_included, source_sheet, imported_at_utc
                   FROM gas_procurement_months ORDER BY reporting_month"""
            ).fetchall()
        return [
            (date.fromisoformat(row[0]), *(Decimal(value) for value in row[1:6]),
             bool(row[6]), row[7], _parse_utc(row[8]))
            for row in rows
        ]

    def list_gas_consumption_days(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[tuple]:
        """Return daily gas plan and actuals inside an optional inclusive range."""

        self.initialize()
        query = """SELECT delivery_date, planned_volume_m3, actual_volume_m3,
                          source_sheet, imported_at_utc
                   FROM gas_consumption_days WHERE 1 = 1"""
        parameters: list[str] = []
        if date_from is not None:
            query += " AND delivery_date >= ?"
            parameters.append(date_from.isoformat())
        if date_to is not None:
            query += " AND delivery_date <= ?"
            parameters.append(date_to.isoformat())
        query += " ORDER BY delivery_date"
        with closing(self._connect()) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [
            (
                date.fromisoformat(row[0]),
                Decimal(row[1]),
                Decimal(row[2]) if row[2] is not None else None,
                row[3],
                _parse_utc(row[4]),
            )
            for row in rows
        ]

    def store_power_profile(
        self, observations: Iterable[PowerProfileObservation], imported_at_utc: datetime
    ) -> int:
        """Upsert validated hourly internal consumption and generation observations."""

        rows = list(observations)
        if not rows:
            raise ValueError("power profile import has no observations")
        imported_at = _utc_iso(imported_at_utc, "imported_at_utc")
        self.initialize()
        with closing(self._connect()) as connection, connection:
            for item in rows:
                delivery_start = f"{item.delivery_date.isoformat()}T{item.hour:02d}:00:00"
                connection.execute(
                    """INSERT INTO power_profile_observations (
                           delivery_start_local, delivery_date, hour,
                           planned_purchase_mwh, purchased_mwh, gpu_mwh, ses_mwh,
                           grid_export_mwh, technology_consumption_mwh,
                           power_consumption_mwh, imbalance_mwh, planned_sale_mwh, sold_mwh,
                           sale_imbalance_mwh, source_sheet, imported_at_utc
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(delivery_start_local) DO UPDATE SET
                           planned_purchase_mwh = excluded.planned_purchase_mwh,
                           purchased_mwh = excluded.purchased_mwh,
                           gpu_mwh = excluded.gpu_mwh,
                           ses_mwh = excluded.ses_mwh,
                           grid_export_mwh = excluded.grid_export_mwh,
                           technology_consumption_mwh = excluded.technology_consumption_mwh,
                           power_consumption_mwh = excluded.power_consumption_mwh,
                           imbalance_mwh = excluded.imbalance_mwh,
                           planned_sale_mwh = excluded.planned_sale_mwh,
                           sold_mwh = excluded.sold_mwh,
                           sale_imbalance_mwh = excluded.sale_imbalance_mwh,
                           source_sheet = excluded.source_sheet,
                           imported_at_utc = excluded.imported_at_utc""",
                    (delivery_start, item.delivery_date.isoformat(), item.hour,
                     *(str(value) if value is not None else None for value in (
                         item.planned_purchase_mwh, item.purchased_mwh, item.gpu_mwh,
                         item.ses_mwh, item.grid_export_mwh,
                         item.technology_consumption_mwh, item.power_consumption_mwh,
                         item.imbalance_mwh, item.planned_sale_mwh, item.sold_mwh,
                         item.sale_imbalance_mwh)), item.source_sheet, imported_at),
                )
        return len(rows)

    def list_power_profile(
        self, date_from: date | None = None, date_to: date | None = None
    ) -> list[tuple]:
        """Return internal profile observations in local-date order."""

        self.initialize()
        query = """SELECT delivery_date, hour, planned_purchase_mwh, purchased_mwh,
                          gpu_mwh, ses_mwh, grid_export_mwh, technology_consumption_mwh,
                          power_consumption_mwh, imbalance_mwh, planned_sale_mwh, sold_mwh,
                          sale_imbalance_mwh, source_sheet, imported_at_utc
                   FROM power_profile_observations WHERE 1 = 1"""
        parameters: list[str] = []
        if date_from is not None:
            query += " AND delivery_date >= ?"
            parameters.append(date_from.isoformat())
        if date_to is not None:
            query += " AND delivery_date <= ?"
            parameters.append(date_to.isoformat())
        query += " ORDER BY delivery_date, hour"
        with closing(self._connect()) as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [(
            date.fromisoformat(row[0]), row[1],
            *(Decimal(value) if value is not None else None for value in row[2:13]),
            row[13], _parse_utc(row[14])
        ) for row in rows]

    def store_collection(
        self,
        artifact: StoredArtifact,
        source: str,
        delivery_date: date,
        source_url: str,
        content_type: str,
        fetched_at_utc: datetime,
        prices: Iterable[HourlyMarketPrice],
        validation_status: str,
    ) -> tuple[int, int]:
        """Store an artifact and idempotently insert its normalized price rows."""

        fetched_at = _utc_iso(fetched_at_utc, "fetched_at_utc")
        if validation_status not in {"validated", "raw_only"}:
            raise ValueError("Unsupported validation_status")
        rows = list(prices)
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO raw_artifacts (
                    sha256, source, delivery_date, source_url, content_type,
                    local_path, byte_count, fetched_at_utc, validation_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, delivery_date, sha256) DO UPDATE SET
                    validation_status = CASE
                        WHEN raw_artifacts.validation_status = 'validated'
                        THEN raw_artifacts.validation_status
                        ELSE excluded.validation_status
                    END
                """,
                (
                    artifact.sha256,
                    source,
                    delivery_date.isoformat(),
                    source_url,
                    content_type,
                    str(artifact.path),
                    artifact.byte_count,
                    fetched_at,
                    validation_status,
                ),
            )
            artifact_row = connection.execute(
                """SELECT id FROM raw_artifacts
                   WHERE source = ? AND delivery_date = ? AND sha256 = ?""",
                (source, delivery_date.isoformat(), artifact.sha256),
            ).fetchone()
            if artifact_row is None:
                raise RuntimeError("Raw artifact could not be persisted")
            artifact_id = int(artifact_row[0])

            inserted = 0
            for item in rows:
                cursor = connection.execute(
                    """
                    INSERT INTO market_prices (
                        delivery_start_utc, delivery_end_utc, settlement_period,
                        price, currency, bidding_zone, market, source, volume_mwh,
                        source_revision, raw_artifact_id, ingested_at_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source, market, bidding_zone, delivery_start_utc)
                    DO NOTHING
                    """,
                    (
                        _utc_iso(item.delivery_start_utc, "delivery_start_utc"),
                        _utc_iso(item.delivery_end_utc, "delivery_end_utc"),
                        item.settlement_period,
                        str(item.price),
                        item.currency,
                        item.bidding_zone,
                        item.market,
                        item.source,
                        str(item.volume_mwh) if item.volume_mwh is not None else None,
                        item.source_revision,
                        artifact_id,
                        fetched_at,
                    ),
                )
                inserted += cursor.rowcount
                if cursor.rowcount == 0:
                    existing = connection.execute(
                        """SELECT delivery_end_utc, settlement_period, price, currency,
                                  volume_mwh, source_revision
                           FROM market_prices
                           WHERE source = ? AND market = ? AND bidding_zone = ?
                             AND delivery_start_utc = ?""",
                        (
                            item.source,
                            item.market,
                            item.bidding_zone,
                            _utc_iso(item.delivery_start_utc, "delivery_start_utc"),
                        ),
                    ).fetchone()
                    expected = (
                        _utc_iso(item.delivery_end_utc, "delivery_end_utc"),
                        item.settlement_period,
                        str(item.price),
                        item.currency,
                        str(item.volume_mwh) if item.volume_mwh is not None else None,
                        item.source_revision,
                    )
                    price_conflict_fields = _price_conflict_fields(existing, expected)
                    price_fields_match = not price_conflict_fields
                    volumes_match = _optional_decimal_text_equal(
                        existing[4], expected[4]
                    )
                    if (
                        price_fields_match
                        and not volumes_match
                        and existing[4] is None
                    ):
                        connection.execute(
                            """UPDATE market_prices
                               SET volume_mwh = ?, source_revision = COALESCE(?, source_revision)
                               WHERE source = ? AND market = ? AND bidding_zone = ?
                                 AND delivery_start_utc = ?""",
                            (
                                expected[4], expected[5], item.source, item.market,
                                item.bidding_zone,
                                _utc_iso(item.delivery_start_utc, "delivery_start_utc"),
                            ),
                        )
                    elif not price_fields_match:
                        raise ValueError(
                            "Conflicting market price already exists for the same source interval; "
                            f"fields={','.join(price_conflict_fields)}"
                        )
                    elif not volumes_match:
                        raise ValueError(
                            "Conflicting market volume already exists for the same source interval"
                        )
                    elif existing[5] != expected[5]:
                        raise ValueError(
                            "Conflicting source revision already exists for the same source interval"
                        )
        return artifact_id, inserted

    def store_intraday_collection(
        self,
        artifact: StoredArtifact,
        source_url: str,
        content_type: str,
        fetched_at_utc: datetime,
        results: Iterable[IntradayMarketResult],
    ) -> tuple[int, int]:
        """Store validated VDR rows in batches while retaining conflict checks."""

        rows = list(results)
        if not rows:
            raise ValueError("Intraday collection has no results")
        fetched_at = _utc_iso(fetched_at_utc, "fetched_at_utc")
        delivery_date = rows[0].delivery_start_utc.date()
        self.initialize()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO raw_artifacts (
                       sha256, source, delivery_date, source_url, content_type,
                       local_path, byte_count, fetched_at_utc, validation_status
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'validated')
                   ON CONFLICT(source, delivery_date, sha256) DO NOTHING""",
                (artifact.sha256, "operator_intraday", delivery_date.isoformat(),
                 source_url, content_type, str(artifact.path), artifact.byte_count, fetched_at),
            )
            artifact_row = connection.execute(
                """SELECT id FROM raw_artifacts
                   WHERE source = ? AND delivery_date = ? AND sha256 = ?""",
                ("operator_intraday", delivery_date.isoformat(), artifact.sha256),
            ).fetchone()
            if artifact_row is None:
                raise RuntimeError("Intraday raw artifact could not be persisted")
            artifact_id = int(artifact_row[0])
            entries = [
                (_utc_iso(result.delivery_start_utc, "delivery_start_utc"),
                 _utc_iso(result.delivery_end_utc, "delivery_end_utc"), result.settlement_period,
                 str(result.weighted_price_uah_per_mwh), str(result.minimum_price_uah_per_mwh),
                 str(result.maximum_price_uah_per_mwh), str(result.last_price_uah_per_mwh),
                 str(result.sale_volume_mwh), str(result.purchase_volume_mwh),
                 str(result.declared_sale_volume_mwh), str(result.declared_purchase_volume_mwh),
                 result.source, artifact_id, fetched_at)
                for result in rows
            ]
            existing: dict[str, tuple[object, ...]] = {}
            for start in range(0, len(entries), 500):
                batch = entries[start:start + 500]
                placeholders = ", ".join("?" for _ in batch)
                found = connection.execute(
                    """SELECT delivery_start_utc, delivery_end_utc, settlement_period,
                              weighted_price_uah_per_mwh, minimum_price_uah_per_mwh,
                              maximum_price_uah_per_mwh, last_price_uah_per_mwh,
                              sale_volume_mwh, purchase_volume_mwh,
                              declared_sale_volume_mwh, declared_purchase_volume_mwh
                       FROM intraday_market_results
                       WHERE source = ? AND delivery_start_utc IN (""" + placeholders + ")",
                    (batch[0][11], *(item[0] for item in batch)),
                ).fetchall()
                existing.update({str(item[0]): item[1:] for item in found})
            for entry in entries:
                current = existing.get(entry[0])
                if current is not None and not _intraday_result_equal(current, entry[1:11]):
                    raise ValueError("Conflicting intraday market result already exists for the same interval")
            connection.executemany(
                """INSERT INTO intraday_market_results (
                       delivery_start_utc, delivery_end_utc, settlement_period,
                       weighted_price_uah_per_mwh, minimum_price_uah_per_mwh,
                       maximum_price_uah_per_mwh, last_price_uah_per_mwh,
                       sale_volume_mwh, purchase_volume_mwh,
                       declared_sale_volume_mwh, declared_purchase_volume_mwh,
                       source, raw_artifact_id, ingested_at_utc
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(source, delivery_start_utc) DO NOTHING""",
                entries,
            )
        return artifact_id, len(entries) - len(existing)

    def list_intraday_results(
        self, date_from: date, date_to: date, source: str = "operator_intraday"
    ) -> list[tuple]:
        """Return all stored VDR rows for an inclusive Kyiv delivery-date range."""

        if date_to < date_from:
            raise ValueError("date_to must not precede date_from")
        kyiv = ZoneInfo("Europe/Kyiv")
        start = datetime.combine(date_from, datetime.min.time(), kyiv).astimezone(timezone.utc)
        end = datetime.combine(date_to + timedelta(days=1), datetime.min.time(), kyiv).astimezone(timezone.utc)
        self.initialize()
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT delivery_start_utc, delivery_end_utc, settlement_period,
                          weighted_price_uah_per_mwh, minimum_price_uah_per_mwh,
                          maximum_price_uah_per_mwh, last_price_uah_per_mwh,
                          sale_volume_mwh, purchase_volume_mwh,
                          declared_sale_volume_mwh, declared_purchase_volume_mwh
                   FROM intraday_market_results
                   WHERE source = ? AND delivery_start_utc >= ? AND delivery_start_utc < ?
                   ORDER BY delivery_start_utc""",
                (source, _utc_iso(start, "date_from"), _utc_iso(end, "date_to")),
            ).fetchall()
        return [
            (_parse_utc(row[0]), _parse_utc(row[1]), int(row[2]),
             *(Decimal(value) for value in row[3:]))
            for row in rows
        ]

    def store_exchange_rates(
        self, rates: dict[date, Decimal], fetched_at_utc: datetime
    ) -> int:
        """Upsert official NBU EUR rates without changing market-price rows."""

        fetched_at = _utc_iso(fetched_at_utc, "fetched_at_utc")
        self.initialize()
        changed = 0
        with closing(self._connect()) as connection, connection:
            for effective_date, rate in rates.items():
                cursor = connection.execute(
                    """INSERT INTO exchange_rates (
                           effective_date, currency, rate_uah_per_unit, source, fetched_at_utc
                       ) VALUES (?, 'EUR', ?, 'nbu', ?)
                       ON CONFLICT(effective_date, currency, source) DO UPDATE SET
                           rate_uah_per_unit = excluded.rate_uah_per_unit,
                           fetched_at_utc = excluded.fetched_at_utc""",
                    (effective_date.isoformat(), str(rate), fetched_at),
                )
                changed += cursor.rowcount
        return changed

    def list_exchange_rates(self, date_from: date, date_to: date) -> dict[date, Decimal]:
        """Return stored official EUR rates for an inclusive range."""

        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT effective_date, rate_uah_per_unit FROM exchange_rates
                   WHERE currency = 'EUR' AND source = 'nbu'
                     AND effective_date >= ? AND effective_date <= ?
                   ORDER BY effective_date""",
                (date_from.isoformat(), date_to.isoformat()),
            ).fetchall()
        return {date.fromisoformat(row[0]): Decimal(row[1]) for row in rows}

    def store_flows(self, flows: Iterable[CrossBorderFlow], fetched_at_utc: datetime) -> int:
        """Idempotently persist normalized ENTSO-E physical flows."""

        fetched_at = _utc_iso(fetched_at_utc, "fetched_at_utc")
        self.initialize()
        inserted = 0
        with closing(self._connect()) as connection, connection:
            for flow in flows:
                cursor = connection.execute(
                    """INSERT INTO cross_border_flows (
                           delivery_start_utc, delivery_end_utc, source_zone,
                           target_zone, power_mw, source, source_revision, ingested_at_utc
                       ) VALUES (?, ?, ?, ?, ?, 'entsoe', ?, ?)
                       ON CONFLICT(source, source_zone, target_zone, delivery_start_utc)
                       DO UPDATE SET power_mw = excluded.power_mw,
                                     delivery_end_utc = excluded.delivery_end_utc,
                                     source_revision = excluded.source_revision,
                                     ingested_at_utc = excluded.ingested_at_utc""",
                    (
                        _utc_iso(flow.delivery_start_utc, "delivery_start_utc"),
                        _utc_iso(flow.delivery_end_utc, "delivery_end_utc"),
                        flow.source_zone, flow.target_zone, str(flow.power_mw),
                        flow.source_revision, fetched_at,
                    ),
                )
                inserted += cursor.rowcount
        return inserted

    def store_generation_unavailability(
        self,
        artifact: StoredArtifact,
        source_url: str,
        fetched_at_utc: datetime,
        bidding_zone: str,
        records: Iterable[object],
    ) -> int:
        """Persist the raw A80 artifact and idempotent availability records."""

        rows = list(records)
        if not rows:
            return 0
        fetched_at = _utc_iso(fetched_at_utc, "fetched_at_utc")
        self.initialize()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO raw_artifacts (
                       sha256, source, delivery_date, source_url, content_type,
                       local_path, byte_count, fetched_at_utc, validation_status
                   ) VALUES (?, 'entsoe_outage', DATE(?), ?, 'application/xml', ?, ?, ?, 'validated')
                   ON CONFLICT(source, delivery_date, sha256) DO NOTHING""",
                (
                    artifact.sha256, fetched_at, source_url, str(artifact.path),
                    artifact.byte_count, fetched_at,
                ),
            )
            artifact_row = connection.execute(
                """SELECT id FROM raw_artifacts
                   WHERE source = 'entsoe_outage' AND delivery_date = DATE(?) AND sha256 = ?""",
                (fetched_at, artifact.sha256),
            ).fetchone()
            artifact_id = int(artifact_row[0]) if artifact_row else None
            changed = 0
            for item in rows:
                event_id = item.event_id or _availability_fallback_id(item)
                cursor = connection.execute(
                    """INSERT INTO generation_unavailability (
                           source, event_id, bidding_zone, unit_name, business_type,
                           available_capacity_mw, start_utc, end_utc,
                           raw_artifact_id, ingested_at_utc
                       ) VALUES ('entsoe', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(source, event_id) DO UPDATE SET
                           unit_name = excluded.unit_name,
                           business_type = excluded.business_type,
                           available_capacity_mw = excluded.available_capacity_mw,
                           start_utc = excluded.start_utc,
                           end_utc = excluded.end_utc,
                           raw_artifact_id = excluded.raw_artifact_id,
                           ingested_at_utc = excluded.ingested_at_utc""",
                    (
                        event_id, bidding_zone, item.unit_name, item.business_type,
                        str(item.available_capacity_mw) if item.available_capacity_mw is not None else None,
                        _optional_utc_iso(item.start), _optional_utc_iso(item.end),
                        artifact_id, fetched_at,
                    ),
                )
                changed += cursor.rowcount
        return changed

    def list_generation_unavailability(
        self, period_start_utc: datetime, period_end_utc: datetime, bidding_zone: str
    ) -> list[tuple[str | None, str | None, Decimal | None, datetime | None, datetime | None]]:
        """Return current/future A80 records for one bidding zone."""

        start = _utc_iso(period_start_utc, "period_start_utc")
        end = _utc_iso(period_end_utc, "period_end_utc")
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT unit_name, business_type, available_capacity_mw, start_utc, end_utc
                   FROM generation_unavailability
                   WHERE bidding_zone = ?
                     AND (end_utc IS NULL OR end_utc >= ?)
                     AND (start_utc IS NULL OR start_utc < ?)
                   ORDER BY start_utc, unit_name""",
                (bidding_zone, start, end),
            ).fetchall()
        return [
            (
                row[0], row[1], Decimal(row[2]) if row[2] is not None else None,
                _parse_utc(row[3]) if row[3] else None,
                _parse_utc(row[4]) if row[4] else None,
            )
            for row in rows
        ]

    def list_flows(
        self, period_start_utc: datetime, period_end_utc: datetime
    ) -> list[tuple[datetime, datetime, str, str, Decimal]]:
        """Return physical flows inside one UTC interval."""

        start = _utc_iso(period_start_utc, "period_start_utc")
        end = _utc_iso(period_end_utc, "period_end_utc")
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT delivery_start_utc, delivery_end_utc,
                          source_zone, target_zone, power_mw
                   FROM cross_border_flows
                   WHERE delivery_start_utc >= ? AND delivery_start_utc < ?
                   ORDER BY delivery_start_utc, source_zone, target_zone""",
                (start, end),
            ).fetchall()
        return [
            (_parse_utc(row[0]), _parse_utc(row[1]), row[2], row[3], Decimal(row[4]))
            for row in rows
        ]

    def store_weather_forecast(
        self,
        artifact: StoredArtifact,
        source_url: str,
        fetched_at_utc: datetime,
        points: Iterable[WeatherForecastPoint],
    ) -> int:
        """Persist an immutable regional forecast vintage and its raw JSON."""

        rows = list(points)
        if not rows:
            raise ValueError("Weather forecast must contain points")
        fetched_at = _utc_iso(fetched_at_utc, "fetched_at_utc")
        delivery_date = min(point.valid_start_utc for point in rows).date()
        self.initialize()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO raw_artifacts (
                       sha256, source, delivery_date, source_url, content_type,
                       local_path, byte_count, fetched_at_utc, validation_status
                   ) VALUES (?, 'open_meteo', ?, ?, 'application/json', ?, ?, ?, 'validated')
                   ON CONFLICT(source, delivery_date, sha256) DO NOTHING""",
                (
                    artifact.sha256,
                    delivery_date.isoformat(),
                    source_url,
                    str(artifact.path),
                    artifact.byte_count,
                    fetched_at,
                ),
            )
            artifact_row = connection.execute(
                """SELECT id FROM raw_artifacts
                   WHERE source = 'open_meteo' AND delivery_date = ? AND sha256 = ?""",
                (delivery_date.isoformat(), artifact.sha256),
            ).fetchone()
            if artifact_row is None:
                raise RuntimeError("Weather raw artifact could not be persisted")
            inserted = 0
            for point in rows:
                cursor = connection.execute(
                    """INSERT INTO weather_forecasts (
                           source, model, location_id, latitude, longitude,
                           forecast_vintage_utc, valid_start_utc, temperature_c,
                           cloud_cover_percent, shortwave_radiation_wm2,
                           wind_speed_100m_kmh, raw_artifact_id, ingested_at_utc
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(source, model, location_id,
                                   forecast_vintage_utc, valid_start_utc)
                       DO NOTHING""",
                    (
                        point.source, point.model, point.location_id,
                        str(point.latitude), str(point.longitude),
                        _utc_iso(point.forecast_vintage_utc, "forecast_vintage_utc"),
                        _utc_iso(point.valid_start_utc, "valid_start_utc"),
                        str(point.temperature_c), str(point.cloud_cover_percent),
                        str(point.shortwave_radiation_wm2),
                        str(point.wind_speed_100m_kmh), int(artifact_row[0]), fetched_at,
                    ),
                )
                inserted += cursor.rowcount
        return inserted

    def list_weather_forecasts(
        self,
        period_start_utc: datetime,
        period_end_utc: datetime,
        forecast_vintage_utc: datetime | None = None,
    ) -> list[WeatherForecastPoint]:
        """Return one explicit vintage or the newest vintage for each valid hour."""

        start = _utc_iso(period_start_utc, "period_start_utc")
        end = _utc_iso(period_end_utc, "period_end_utc")
        with closing(self._connect()) as connection:
            if forecast_vintage_utc is not None:
                rows = connection.execute(
                    """SELECT location_id, latitude, longitude, forecast_vintage_utc,
                              valid_start_utc, temperature_c, cloud_cover_percent,
                              shortwave_radiation_wm2, wind_speed_100m_kmh, source, model
                       FROM weather_forecasts
                       WHERE valid_start_utc >= ? AND valid_start_utc < ?
                         AND forecast_vintage_utc = ?
                       ORDER BY location_id, valid_start_utc""",
                    (start, end, _utc_iso(forecast_vintage_utc, "forecast_vintage_utc")),
                ).fetchall()
            else:
                rows = connection.execute(
                    """SELECT location_id, latitude, longitude, forecast_vintage_utc,
                              valid_start_utc, temperature_c, cloud_cover_percent,
                              shortwave_radiation_wm2, wind_speed_100m_kmh, source, model
                       FROM (
                           SELECT *, ROW_NUMBER() OVER (
                               PARTITION BY source, model, location_id, valid_start_utc
                               ORDER BY forecast_vintage_utc DESC
                           ) AS position
                           FROM weather_forecasts
                           WHERE valid_start_utc >= ? AND valid_start_utc < ?
                       ) WHERE position = 1
                       ORDER BY location_id, valid_start_utc""",
                    (start, end),
                ).fetchall()
        return [
            WeatherForecastPoint(
                location_id=row[0], latitude=Decimal(row[1]), longitude=Decimal(row[2]),
                forecast_vintage_utc=_parse_utc(row[3]), valid_start_utc=_parse_utc(row[4]),
                temperature_c=Decimal(row[5]), cloud_cover_percent=Decimal(row[6]),
                shortwave_radiation_wm2=Decimal(row[7]),
                wind_speed_100m_kmh=Decimal(row[8]), source=row[9], model=row[10],
            )
            for row in rows
        ]

    def list_weather_forecasts_as_of(
        self,
        period_start_utc: datetime,
        period_end_utc: datetime,
        available_at_utc: datetime,
    ) -> list[WeatherForecastPoint]:
        """Return the latest forecast known no later than one explicit cutoff."""

        start = _utc_iso(period_start_utc, "period_start_utc")
        end = _utc_iso(period_end_utc, "period_end_utc")
        cutoff = _utc_iso(available_at_utc, "available_at_utc")
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT location_id, latitude, longitude, forecast_vintage_utc,
                          valid_start_utc, temperature_c, cloud_cover_percent,
                          shortwave_radiation_wm2, wind_speed_100m_kmh, source, model
                   FROM (
                       SELECT *, ROW_NUMBER() OVER (
                           PARTITION BY source, model, location_id, valid_start_utc
                           ORDER BY forecast_vintage_utc DESC
                       ) AS position
                       FROM weather_forecasts
                       WHERE valid_start_utc >= ? AND valid_start_utc < ?
                         AND forecast_vintage_utc <= ?
                   ) WHERE position = 1
                   ORDER BY location_id, valid_start_utc""",
                (start, end, cutoff),
            ).fetchall()
        return [
            WeatherForecastPoint(
                location_id=row[0], latitude=Decimal(row[1]), longitude=Decimal(row[2]),
                forecast_vintage_utc=_parse_utc(row[3]), valid_start_utc=_parse_utc(row[4]),
                temperature_c=Decimal(row[5]), cloud_cover_percent=Decimal(row[6]),
                shortwave_radiation_wm2=Decimal(row[7]),
                wind_speed_100m_kmh=Decimal(row[8]), source=row[9], model=row[10],
            )
            for row in rows
        ]

    def list_price_volumes(
        self, source: str, period_start_utc: datetime, period_end_utc: datetime
    ) -> list[tuple[datetime, Decimal | None]]:
        """Return ordered accepted market volumes alongside timestamps."""

        start = _utc_iso(period_start_utc, "period_start_utc")
        end = _utc_iso(period_end_utc, "period_end_utc")
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT delivery_start_utc, volume_mwh FROM market_prices
                   WHERE source = ? AND delivery_start_utc >= ? AND delivery_start_utc < ?
                   ORDER BY delivery_start_utc""",
                (source, start, end),
            ).fetchall()
        return [(_parse_utc(row[0]), Decimal(row[1]) if row[1] is not None else None) for row in rows]

    def list_latest_artifact_paths(self, source: str) -> list[tuple[date, Path]]:
        """Return the newest validated raw artifact path for each delivery day."""

        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT artifact.delivery_date, artifact.local_path
                   FROM raw_artifacts AS artifact
                   JOIN (
                       SELECT delivery_date, MAX(id) AS latest_id
                       FROM raw_artifacts
                       WHERE source = ? AND validation_status = 'validated'
                       GROUP BY delivery_date
                   ) AS latest ON latest.latest_id = artifact.id
                   ORDER BY artifact.delivery_date""",
                (source,),
            ).fetchall()
        return [(date.fromisoformat(row[0]), Path(row[1])) for row in rows]

    def enrich_price_volumes(self, prices: Iterable[HourlyMarketPrice]) -> int:
        """Fill missing volumes only when the stored price identity still matches."""

        updated = 0
        with closing(self._connect()) as connection, connection:
            for item in prices:
                if item.volume_mwh is None:
                    continue
                row = connection.execute(
                    """SELECT price, currency, volume_mwh FROM market_prices
                       WHERE source = ? AND market = ? AND bidding_zone = ?
                         AND delivery_start_utc = ?""",
                    (
                        item.source, item.market, item.bidding_zone,
                        _utc_iso(item.delivery_start_utc, "delivery_start_utc"),
                    ),
                ).fetchone()
                if row is None:
                    raise ValueError("Cannot enrich volume without a stored market price")
                if Decimal(row[0]) != item.price or row[1] != item.currency:
                    raise ValueError("Cannot enrich volume for a conflicting market price")
                if row[2] is None:
                    cursor = connection.execute(
                        """UPDATE market_prices SET volume_mwh = ?
                           WHERE source = ? AND market = ? AND bidding_zone = ?
                             AND delivery_start_utc = ? AND volume_mwh IS NULL""",
                        (
                            str(item.volume_mwh), item.source, item.market,
                            item.bidding_zone,
                            _utc_iso(item.delivery_start_utc, "delivery_start_utc"),
                        ),
                    )
                    updated += cursor.rowcount
                elif Decimal(row[2]) != item.volume_mwh:
                    raise ValueError("Stored market volume conflicts with the official artifact")
        return updated

    def count_prices(self) -> int:
        """Return the current normalized price row count."""

        with closing(self._connect()) as connection:
            row = connection.execute("SELECT COUNT(*) FROM market_prices").fetchone()
        return int(row[0]) if row else 0

    def forecast_feature_coverage(
        self,
    ) -> dict[str, tuple[str | None, str | None, int, int]]:
        """Return compact aggregate coverage for forecast-relevant data families.

        The result contains earliest value, latest value, record count, and
        distinct calendar-day count. It deliberately avoids returning raw rows,
        keeping the dashboard read-only and inexpensive on PostgreSQL.
        """

        queries = {
            "ua_prices": """SELECT MIN(delivery_start_utc), MAX(delivery_start_utc),
                                    COUNT(*), COUNT(DISTINCT DATE(delivery_start_utc))
                             FROM market_prices WHERE source = 'operator_market'""",
            "ua_volumes": """SELECT MIN(delivery_start_utc), MAX(delivery_start_utc),
                                     COUNT(*), COUNT(DISTINCT DATE(delivery_start_utc))
                              FROM market_prices
                              WHERE source = 'operator_market' AND volume_mwh IS NOT NULL""",
            "neighbor_prices": """SELECT MIN(delivery_start_utc), MAX(delivery_start_utc),
                                          COUNT(*), COUNT(DISTINCT DATE(delivery_start_utc))
                                   FROM market_prices WHERE source = 'entsoe'""",
            "fx": """SELECT MIN(effective_date), MAX(effective_date),
                             COUNT(*), COUNT(DISTINCT effective_date)
                      FROM exchange_rates""",
            "flows": """SELECT MIN(delivery_start_utc), MAX(delivery_start_utc),
                                 COUNT(*), COUNT(DISTINCT DATE(delivery_start_utc))
                          FROM cross_border_flows""",
            "weather": """SELECT MIN(valid_start_utc), MAX(valid_start_utc),
                                   COUNT(*), COUNT(DISTINCT DATE(valid_start_utc))
                            FROM weather_forecasts""",
        }
        coverage: dict[str, tuple[str | None, str | None, int, int]] = {}
        with closing(self._connect()) as connection:
            for key, query in queries.items():
                row = connection.execute(query).fetchone()
                coverage[key] = (
                    str(row[0]) if row and row[0] is not None else None,
                    str(row[1]) if row and row[1] is not None else None,
                    int(row[2]) if row else 0,
                    int(row[3]) if row else 0,
                )
        return coverage

    def list_prices(
        self,
        source: str,
        period_start_utc: datetime,
        period_end_utc: datetime,
        bidding_zone: str | None = None,
    ) -> list[tuple[datetime, Decimal]]:
        """Return ordered price values inside one explicit UTC interval."""

        start = _utc_iso(period_start_utc, "period_start_utc")
        end = _utc_iso(period_end_utc, "period_end_utc")
        with closing(self._connect()) as connection:
            query = """SELECT delivery_start_utc, price
                       FROM market_prices
                       WHERE source = ? AND delivery_start_utc >= ?
                         AND delivery_start_utc < ?"""
            parameters: list[str] = [source, start, end]
            if bidding_zone is not None:
                query += " AND bidding_zone = ?"
                parameters.append(bidding_zone)
            query += " ORDER BY delivery_start_utc"
            rows = connection.execute(query, parameters).fetchall()
        return [(_parse_utc(row[0]), Decimal(row[1])) for row in rows]

    def list_price_details(
        self,
        source: str,
        period_start_utc: datetime,
        period_end_utc: datetime,
        bidding_zone: str | None = None,
    ) -> list[
        tuple[datetime, datetime, int, Decimal, str, str, str, Decimal | None, datetime]
    ]:
        """Return validated price fields needed by read-only report consumers."""

        start = _utc_iso(period_start_utc, "period_start_utc")
        end = _utc_iso(period_end_utc, "period_end_utc")
        with closing(self._connect()) as connection:
            query = """SELECT delivery_start_utc, delivery_end_utc,
                              settlement_period, price, currency, bidding_zone,
                              market, volume_mwh, ingested_at_utc
                       FROM market_prices
                       WHERE source = ? AND delivery_start_utc >= ?
                         AND delivery_start_utc < ?"""
            parameters: list[str] = [source, start, end]
            if bidding_zone is not None:
                query += " AND bidding_zone = ?"
                parameters.append(bidding_zone)
            query += " ORDER BY delivery_start_utc"
            rows = connection.execute(query, parameters).fetchall()
        return [
            (
                _parse_utc(row[0]),
                _parse_utc(row[1]),
                int(row[2]),
                Decimal(row[3]),
                row[4],
                row[5],
                row[6],
                Decimal(row[7]) if row[7] is not None else None,
                _parse_utc(row[8]),
            )
            for row in rows
        ]

    def available_period(
        self, source: str, bidding_zone: str | None = None
    ) -> tuple[datetime, datetime] | None:
        """Return the earliest and latest stored delivery timestamps for a source."""

        with closing(self._connect()) as connection:
            query = """SELECT MIN(delivery_start_utc), MAX(delivery_start_utc)
                       FROM market_prices WHERE source = ?"""
            parameters = [source]
            if bidding_zone is not None:
                query += " AND bidding_zone = ?"
                parameters.append(bidding_zone)
            row = connection.execute(query, parameters).fetchone()
        if row is None or row[0] is None or row[1] is None:
            return None
        return _parse_utc(row[0]), _parse_utc(row[1])

    def record_collection_attempt(
        self,
        source: str,
        delivery_date: date,
        attempted_at_utc: datetime,
        status: str,
        inserted_records: int = 0,
        message: str | None = None,
    ) -> None:
        """Persist one scheduler outcome for freshness reporting and diagnostics."""

        if status not in {"collected", "unpublished", "failed"}:
            raise ValueError("Unsupported collection attempt status")
        if inserted_records < 0:
            raise ValueError("inserted_records must not be negative")
        attempted_at = _utc_iso(attempted_at_utc, "attempted_at_utc")
        self.initialize()
        with closing(self._connect()) as connection, connection:
            connection.execute(
                """INSERT INTO collection_attempts (
                       source, delivery_date, attempted_at_utc, status,
                       inserted_records, message
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    source,
                    delivery_date.isoformat(),
                    attempted_at,
                    status,
                    inserted_records,
                    message,
                ),
            )

    def latest_collection_attempt(
        self, source: str
    ) -> tuple[date, datetime, str, int, str | None] | None:
        """Return the newest scheduler outcome for a source."""

        with closing(self._connect()) as connection:
            row = connection.execute(
                """SELECT delivery_date, attempted_at_utc, status,
                          inserted_records, message
                   FROM collection_attempts
                   WHERE source = ?
                   ORDER BY attempted_at_utc DESC, id DESC
                   LIMIT 1""",
                (source,),
            ).fetchone()
        if row is None:
            return None
        return date.fromisoformat(row[0]), _parse_utc(row[1]), row[2], int(row[3]), row[4]

    def latest_collection_attempts(
        self, sources: Iterable[str]
    ) -> dict[str, tuple[date, datetime, str, int, str | None]]:
        """Return the newest scheduler outcome for each requested source."""

        source_list = list(dict.fromkeys(sources))
        if not source_list:
            return {}
        placeholders = ", ".join("?" for _ in source_list)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"""SELECT source, delivery_date, attempted_at_utc, status,
                           inserted_records, message
                    FROM (
                        SELECT source, delivery_date, attempted_at_utc, status,
                               inserted_records, message,
                               ROW_NUMBER() OVER (
                                   PARTITION BY source
                                   ORDER BY attempted_at_utc DESC, id DESC
                               ) AS position
                        FROM collection_attempts
                        WHERE source IN ({placeholders})
                    )
                    WHERE position = 1""",
                source_list,
            ).fetchall()
        return {
            row[0]: (
                date.fromisoformat(row[1]),
                _parse_utc(row[2]),
                row[3],
                int(row[4]),
                row[5],
            )
            for row in rows
        }

    def store_forecast_snapshot(
        self,
        *,
        target_delivery_date: date,
        issued_at_utc: datetime,
        training_cutoff_date: date,
        model_name: str,
        model_version: str,
        backtest_days: int,
        backtest_observations: int,
        mae: Decimal,
        rmse: Decimal,
        absolute_error_p80: Decimal,
        points: Iterable[tuple[datetime, Decimal, Decimal, Decimal, str, int]],
    ) -> tuple[int, bool]:
        """Insert one immutable forecast vintage, returning its id and creation flag."""

        issued_at = _utc_iso(issued_at_utc, "issued_at_utc")
        point_rows = list(points)
        if not point_rows:
            raise ValueError("Forecast snapshot must contain points")
        self.initialize()
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """INSERT INTO forecast_runs (
                       target_delivery_date, issued_at_utc, training_cutoff_date,
                       model_name, model_version, backtest_days,
                       backtest_observations, mae, rmse, absolute_error_p80
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(target_delivery_date, model_name, model_version)
                   DO NOTHING""",
                (
                    target_delivery_date.isoformat(),
                    issued_at,
                    training_cutoff_date.isoformat(),
                    model_name,
                    model_version,
                    backtest_days,
                    backtest_observations,
                    str(mae),
                    str(rmse),
                    str(absolute_error_p80),
                ),
            )
            created = cursor.rowcount == 1
            run_row = connection.execute(
                """SELECT id FROM forecast_runs
                   WHERE target_delivery_date = ? AND model_name = ? AND model_version = ?""",
                (target_delivery_date.isoformat(), model_name, model_version),
            ).fetchone()
            if run_row is None:
                raise RuntimeError("Forecast run could not be persisted")
            run_id = int(run_row[0])
            if created:
                for timestamp, predicted, low, high, method, sample_count in point_rows:
                    connection.execute(
                        """INSERT INTO forecast_points (
                               forecast_run_id, delivery_start_utc, predicted_price,
                               interval_low, interval_high, method, sample_count
                           ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            run_id,
                            _utc_iso(timestamp, "delivery_start_utc"),
                            str(predicted),
                            str(low),
                            str(high),
                            method,
                            sample_count,
                        ),
                    )
            else:
                stored = connection.execute(
                    """SELECT delivery_start_utc, predicted_price, interval_low,
                              interval_high, method, sample_count
                       FROM forecast_points WHERE forecast_run_id = ?
                       ORDER BY delivery_start_utc""",
                    (run_id,),
                ).fetchall()
                expected = sorted(
                    (
                        _utc_iso(timestamp, "delivery_start_utc"),
                        str(predicted),
                        str(low),
                        str(high),
                        method,
                        sample_count,
                    )
                    for timestamp, predicted, low, high, method, sample_count in point_rows
                )
                if not _forecast_point_rows_equal(stored, expected):
                    raise ValueError("Conflicting immutable forecast snapshot already exists")
        return run_id, created

    def list_forecast_runs(
        self, limit: int = 30
    ) -> list[tuple[int, date, datetime, date, str, str, int, int, Decimal, Decimal, Decimal]]:
        """Return newest immutable forecast vintages for monitoring."""

        if limit <= 0:
            raise ValueError("limit must be positive")
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT id, target_delivery_date, issued_at_utc,
                          training_cutoff_date, model_name, model_version,
                          backtest_days, backtest_observations, mae, rmse,
                          absolute_error_p80
                   FROM forecast_runs
                   ORDER BY target_delivery_date DESC, issued_at_utc DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        return [
            (
                int(row[0]),
                date.fromisoformat(row[1]),
                _parse_utc(row[2]),
                date.fromisoformat(row[3]),
                row[4],
                row[5],
                int(row[6]),
                int(row[7]),
                Decimal(row[8]),
                Decimal(row[9]),
                Decimal(row[10]),
            )
            for row in rows
        ]

    def list_forecast_points(
        self, forecast_run_id: int
    ) -> list[tuple[datetime, Decimal, Decimal, Decimal, str, int]]:
        """Return ordered points for one immutable forecast vintage."""

        with closing(self._connect()) as connection:
            rows = connection.execute(
                """SELECT delivery_start_utc, predicted_price, interval_low,
                          interval_high, method, sample_count
                   FROM forecast_points
                   WHERE forecast_run_id = ?
                   ORDER BY delivery_start_utc""",
                (forecast_run_id,),
            ).fetchall()
        return [
            (
                _parse_utc(row[0]),
                Decimal(row[1]),
                Decimal(row[2]),
                Decimal(row[3]),
                row[4],
                int(row[5]),
            )
            for row in rows
        ]

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.execute("PRAGMA foreign_keys = ON")
        return connection


def _utc_iso(value: datetime, name: str) -> str:
    if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(None):
        raise ValueError(f"{name} must use UTC")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _optional_utc_iso(value: datetime | None) -> str | None:
    return _utc_iso(value, "timestamp") if value is not None else None


def _availability_fallback_id(item: object) -> str:
    values = "|".join(
        str(getattr(item, name, None))
        for name in ("unit_name", "business_type", "available_capacity_mw", "start", "end")
    )
    return hashlib.sha256(values.encode("utf-8")).hexdigest()


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc)


def _decimal_text_equal(left: object, right: object) -> bool:
    """Compare persisted decimal representations by value, not display scale."""

    try:
        return Decimal(str(left)) == Decimal(str(right))
    except (ArithmeticError, ValueError):
        return False


def _optional_decimal_text_equal(left: object, right: object) -> bool:
    """Compare nullable decimal representations without treating missing as zero."""

    if left is None or right is None:
        return left is right
    return _decimal_text_equal(left, right)


def _utc_text_equal(left: object, right: object) -> bool:
    """Compare UTC timestamp representations by instant, not ISO spelling."""

    try:
        return _parse_utc(str(left)) == _parse_utc(str(right))
    except (TypeError, ValueError):
        return False


def _price_conflict_fields(
    existing: tuple[object, ...], expected: tuple[object, ...]
) -> list[str]:
    """Return safe field names that differ without exposing market values."""

    conflicts = []
    if not _utc_text_equal(existing[0], expected[0]):
        conflicts.append("delivery_end")
    if existing[1] != expected[1]:
        conflicts.append("settlement_period")
    if not _decimal_text_equal(existing[2], expected[2]):
        conflicts.append("price")
    if existing[3] != expected[3]:
        conflicts.append("currency")
    return conflicts


def _forecast_point_rows_equal(
    stored: list[tuple[object, ...]], expected: list[tuple[object, ...]]
) -> bool:
    """Compare immutable forecast points by typed value across SQL backends."""

    if len(stored) != len(expected):
        return False
    for existing, current in zip(stored, expected, strict=True):
        if not _utc_text_equal(existing[0], current[0]):
            return False
        if any(
            not _decimal_text_equal(existing[index], current[index])
            for index in (1, 2, 3)
        ):
            return False
        if existing[4] != current[4] or existing[5] != current[5]:
            return False
    return True


def _intraday_result_equal(
    existing: tuple[object, ...], expected: tuple[object, ...]
) -> bool:
    """Compare VDR values by instant and decimal value across SQL backends."""

    if not _utc_text_equal(existing[0], expected[0]) or existing[1] != expected[1]:
        return False
    return all(
        _decimal_text_equal(existing[index], expected[index])
        for index in range(2, len(expected))
    )
