"""Command-line entry point for safe one-shot operations."""

from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from decimal import Decimal

from market_forecast.neighbor_markets import MARKET_BY_CODE


def build_parser() -> argparse.ArgumentParser:
    """Create the top-level CLI parser."""

    parser = argparse.ArgumentParser(
        prog="market-forecast",
        description="Ukraine energy market data foundation",
    )
    parser.add_argument("--version", action="store_true", help="Print the package version and exit.")
    subparsers = parser.add_subparsers(dest="command")
    initialize = subparsers.add_parser("init-db", help="Initialize the configured database.")
    initialize.add_argument("--database", help="Override DATABASE_PATH.")

    collect = subparsers.add_parser("collect", help="Collect one explicit delivery day.")
    collect.add_argument("--date", required=True, type=date.fromisoformat, dest="delivery_date")
    collect.add_argument("--source", required=True, choices=("entsoe", "operator"))
    collect.add_argument("--bidding-zone", help="Required EIC bidding zone for ENTSO-E.")

    refresh = subparsers.add_parser(
        "refresh-operator", help="Collect tomorrow's Operator result and record its status."
    )
    refresh.add_argument(
        "--date",
        type=date.fromisoformat,
        dest="delivery_date",
        help="Optional explicit delivery date; defaults to tomorrow in Kyiv.",
    )
    diagnose = subparsers.add_parser(
        "diagnose-operator-conflict",
        help="Compare stored and current Operator rows without writing data.",
    )
    diagnose.add_argument("--date", required=True, type=date.fromisoformat, dest="delivery_date")

    subparsers.add_parser(
        "snapshot-baseline",
        help="Freeze the next operational baseline forecast for later scoring.",
    )
    subparsers.add_parser(
        "refresh-context",
        help="Refresh latest neighbor prices, NBU FX, yesterday flows, and recent volumes.",
    )

    neighbor_backfill = subparsers.add_parser(
        "backfill-neighbors",
        help="Collect ENTSO-E DAM prices for configured neighboring EU markets.",
    )
    neighbor_backfill.add_argument(
        "--market", choices=("all", *MARKET_BY_CODE), default="all"
    )
    neighbor_backfill.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    neighbor_backfill.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    neighbor_backfill.add_argument("--delay-seconds", type=float, default=0.5)
    neighbor_backfill.add_argument("--max-days", type=int, default=366)

    flow_backfill = subparsers.add_parser(
        "backfill-flows",
        help="Collect directed physical flows between Ukraine and neighboring EU zones.",
    )
    flow_backfill.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    flow_backfill.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    flow_backfill.add_argument("--market", choices=("all", *MARKET_BY_CODE), default="all")
    flow_backfill.add_argument("--delay-seconds", type=float, default=0.5)
    flow_backfill.add_argument("--max-days", type=int, default=366)

    fx_backfill = subparsers.add_parser(
        "backfill-fx", help="Collect official NBU EUR exchange rates."
    )
    fx_backfill.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    fx_backfill.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")

    subparsers.add_parser(
        "enrich-operator-volumes",
        help="Fill missing DAM volumes from already stored Operator workbooks.",
    )

    backfill = subparsers.add_parser("backfill", help="Collect an inclusive date range.")
    backfill.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    backfill.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    backfill.add_argument("--source", required=True, choices=("entsoe", "operator"))
    backfill.add_argument("--bidding-zone", help="Required EIC bidding zone for ENTSO-E.")
    backfill.add_argument("--delay-seconds", type=float, default=0.5)
    backfill.add_argument("--max-days", type=int, default=366)

    quality = subparsers.add_parser("quality", help="Report stored hourly coverage.")
    quality.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    quality.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    quality.add_argument("--source", required=True, choices=("entsoe", "operator"))
    quality.add_argument("--format", choices=("text", "json"), default="text")
    report = subparsers.add_parser(
        "export-hermes-report",
        help="Write a sanitized, read-only daily JSON report.",
    )
    report.add_argument("--date", type=date.fromisoformat, dest="delivery_date")
    report.add_argument("--output", required=True)
    gas_import = subparsers.add_parser(
        "import-gas-sheet",
        help="Import one internal gas-price worksheet without modifying Google Sheets.",
    )
    gas_import.add_argument("--month", required=True, type=date.fromisoformat)
    gas_import.add_argument("--sheet", required=True, dest="sheet_name")
    gas_current = subparsers.add_parser(
        "import-gas-current",
        help="Discover and import the current monthly gas worksheet; write only with --write.",
    )
    gas_current.add_argument("--month", type=date.fromisoformat,
                             default=date.today().replace(day=1))
    gas_current.add_argument("--write", action="store_true")
    profile = subparsers.add_parser(
        "import-power-profile",
        help="Import hourly internal electricity consumption/generation profile; write only with --write.",
    )
    profile.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    profile.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    profile.add_argument("--write", action="store_true")
    gas_fact_import = subparsers.add_parser(
        "import-gas-fact-sheet",
        help="Validate one commercial gas-consumption fact sheet; write only with --write.",
    )
    gas_fact_import.add_argument("--month", required=True, type=date.fromisoformat)
    gas_fact_import.add_argument("--sheet", required=True, dest="sheet_name")
    gas_fact_import.add_argument("--write", action="store_true")
    gas_fact_import.add_argument("--allow-partial", action="store_true")
    gas_fact_import.add_argument("--total-tolerance-m3", type=Decimal, default=Decimal(0))
    annual = subparsers.add_parser("import-gas-year", help="Validate annual gas history; write only with --write.")
    annual.add_argument("--year", type=int, required=True)
    annual.add_argument("--sheet", required=True, dest="sheet_name")
    annual.add_argument("--write", action="store_true")
    price_history = subparsers.add_parser(
        "import-gas-price-history",
        help="Validate audited hidden monthly price worksheets; write only with --write.",
    )
    price_history.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    price_history.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    price_history.add_argument("--write", action="store_true")
    combined_price_history = subparsers.add_parser(
        "import-gas-price-snapshot",
        help="Validate the audited combined price sheet; write only price points with --write.",
    )
    combined_price_history.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    combined_price_history.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    combined_price_history.add_argument("--sheet", required=True, dest="sheet_name")
    combined_price_history.add_argument("--write", action="store_true")
    legacy_price = subparsers.add_parser(
        "import-gas-legacy-price-sheet",
        help="Validate one audited legacy gas-price worksheet; write only with --write.",
    )
    legacy_price.add_argument("--month", required=True, type=date.fromisoformat)
    legacy_price.add_argument("--sheet", required=True, dest="sheet_name")
    legacy_price.add_argument("--write", action="store_true")
    intraday = subparsers.add_parser(
        "import-idm-quarter",
        help="Validate one official VDR quarter; write only with --write.",
    )
    intraday.add_argument("--year", required=True, type=int)
    intraday.add_argument("--quarter", required=True, type=int, choices=(1, 2, 3, 4))
    intraday.add_argument("--write", action="store_true")
    intraday.add_argument(
        "--allow-partial-quarter", action="store_true",
        help="Accept only a contiguous prefix of a still-published official quarter.",
    )
    gas_indices = subparsers.add_parser(
        "import-gas-indices",
        help="Validate public gas-market indicators; write only with --write.",
    )
    gas_indices.add_argument("--write", action="store_true")
    monthly = subparsers.add_parser("import-ueex-monthly", help="Recover missing UEEX calendar prices.")
    monthly.add_argument("--month", type=date.fromisoformat, help="Quote month YYYY-MM-01")
    monthly.add_argument("--write", action="store_true")
    gas_history = subparsers.add_parser(
        "import-gas-history",
        help="Backfill official UEEX daily margin and monthly gas indicators; write only with --write.",
    )
    gas_history.add_argument("--from", required=True, type=date.fromisoformat, dest="date_from")
    gas_history.add_argument("--to", required=True, type=date.fromisoformat, dest="date_to")
    gas_history.add_argument("--month", required=True, type=date.fromisoformat, dest="month")
    gas_history.add_argument("--write", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the CLI without triggering network or persistence side effects."""

    args = build_parser().parse_args(argv)
    if args.version:
        from market_forecast import __version__

        print(__version__)
        return 0
    if args.command == "init-db":
        from pathlib import Path

        from market_forecast.config import Settings
        from market_forecast.persistence import SQLiteMarketRepository, create_market_repository

        settings = Settings.from_environment()
        path = Path(args.database) if args.database else settings.database_path
        repository = (
            SQLiteMarketRepository(path)
            if args.database
            else create_market_repository(path, settings.database_url)
        )
        repository.initialize()
        print("Initialized configured market database")
        return 0
    if args.command == "import-ueex-monthly":
        from datetime import datetime, timezone

        from market_forecast.config import Settings
        from market_forecast.parsers.gas_indices import parse_ueex_month
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.sources.gas_indices import fetch_ueex_monthly_for_month

        settings = Settings.from_environment()
        retrieved_at = datetime.now(timezone.utc)
        month = args.month or retrieved_at.date().replace(day=1)
        raw = fetch_ueex_monthly_for_month(month)
        RawArtifactStore(settings.raw_data_directory).save(
            raw.content, "gas-ueex-monthly-history", month, "html"
        )
        result = parse_ueex_month(raw, retrieved_at, month)
        written = None
        if args.write:
            written = create_market_repository(
                settings.database_path, settings.database_url
            ).store_gas_market_indices(result.observations, insert_only=True)
        print(json.dumps({
            "month": month.isoformat(), "observations": len(result.observations),
            "latest": max(row.quote_date for row in result.observations).isoformat(),
            "missing_prices": result.missing_prices, "inserted": written,
        }))
        return 0
    if args.command == "import-gas-indices":
        from datetime import datetime, timezone

        from market_forecast.config import Settings
        from market_forecast.parsers.gas_indices import (
            parse_ceghix, parse_ueex, parse_ueex_margin,
        )
        from market_forecast.persistence import create_market_repository
        from market_forecast.persistence.raw_artifacts import RawArtifactStore
        from market_forecast.sources.gas_indices import fetch_gas_index

        settings = Settings.from_environment()
        artifact_store = RawArtifactStore(settings.raw_data_directory)
        parsed = []
        for source, parser in (
            ("ceghix", parse_ceghix),
            ("ueex", parse_ueex),
            ("ueex_margin", parse_ueex_margin),
        ):
            retrieved_at = datetime.now(timezone.utc)
            raw = fetch_gas_index(source)
            artifact_store.save(raw.content, f"gas-{source}", retrieved_at.date(), "raw")
            result = parser(raw, retrieved_at)
            parsed.append((source, result))

        observations = [observation for _source, result in parsed for observation in result.observations]
        written = None
        if args.write:
            written = create_market_repository(
                settings.database_path, settings.database_url
            ).store_gas_market_indices(observations)
        print(json.dumps({
            "mode": "write" if args.write else "dry-run",
            "observations": len(observations),
            "written": written,
            "sources": {
                source: {
                    "accepted": len(result.observations),
                    "missing_prices": result.missing_prices,
                    "unsupported_contracts": result.unsupported_contracts,
                    "unsupported_vat_rows": result.unsupported_vat_rows,
                }
                for source, result in parsed
            },
        }, default=str))
        return 0
    if args.command == "import-gas-history":
        from datetime import datetime, timezone

        from market_forecast.config import Settings
        from market_forecast.parsers.gas_indices import parse_ueex_month, parse_ueex_margin
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.sources.gas_indices import (
            fetch_ueex_margin_for_date, fetch_ueex_monthly_for_month,
        )

        if args.date_to < args.date_from:
            raise SystemExit("--to must not precede --from")
        if (args.date_to - args.date_from).days > 31:
            raise SystemExit("Historical gas import is limited to 32 calendar days per run")
        if args.month.day != 1:
            raise SystemExit("--month must be the first day of a month")

        settings = Settings.from_environment()
        artifact_store = RawArtifactStore(settings.raw_data_directory)
        retrieved_at = datetime.now(timezone.utc)
        observations = []
        available_days = []
        missing_days = []
        for offset in range((args.date_to - args.date_from).days + 1):
            gas_day = args.date_from.fromordinal(args.date_from.toordinal() + offset)
            raw = fetch_ueex_margin_for_date(gas_day.isoformat())
            artifact_store.save(raw.content, "gas-ueex-margin-history", gas_day, "raw")
            if b"zero-result" in raw.content or "Відсутні результати".encode("utf-8") in raw.content:
                missing_days.append(gas_day.isoformat())
                continue
            result = parse_ueex_margin(raw, retrieved_at, historical=True)
            observations.extend(result.observations)
            available_days.append(gas_day.isoformat())

        monthly_raw = fetch_ueex_monthly_for_month(args.month)
        artifact_store.save(monthly_raw.content, "gas-ueex-monthly-history", args.month, "html")
        monthly_result = parse_ueex_month(monthly_raw, retrieved_at, args.month)
        observations.extend(monthly_result.observations)

        written = None
        if args.write:
            written = create_market_repository(
                settings.database_path, settings.database_url
            ).store_gas_market_indices(observations)
        print(json.dumps({
            "mode": "write" if args.write else "dry-run",
            "observations": len(observations),
            "written": written,
            "daily_margin": {
                "available_days": available_days,
                "missing_days": missing_days,
                "observations": len(available_days) * 3,
            },
            "monthly": {
                "month": args.month.isoformat(),
                "observations": len(monthly_result.observations),
                "missing_prices": monthly_result.missing_prices,
            },
        }, default=str))
        return 0
    if args.command == "import-idm-quarter":
        from datetime import datetime, timezone
        from zoneinfo import ZoneInfo
        if args.allow_partial_quarter:
            quarter_start = date(args.year, (args.quarter - 1) * 3 + 1, 1)
            quarter_end = (date(args.year + 1, 1, 1) if args.quarter == 4
                           else date(args.year, args.quarter * 3 + 1, 1))
            if not quarter_start <= datetime.now(ZoneInfo("Europe/Kyiv")).date() < quarter_end:
                raise SystemExit("--allow-partial-quarter is only valid for the current Kyiv quarter")
        from market_forecast.config import Settings
        from market_forecast.parsers import parse_operator_intraday_csv
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.sources import OperatorIntradaySource

        settings = Settings.from_environment()
        raw = OperatorIntradaySource(
            timeout_seconds=settings.request_timeout_seconds
        ).fetch_quarter(args.year, args.quarter)
        results = parse_operator_intraday_csv(
            raw.content, args.year, args.quarter, args.allow_partial_quarter
        )
        inserted = None
        raw_sha256 = None
        if args.write:
            quarter_start = date(args.year, (args.quarter - 1) * 3 + 1, 1)
            artifact = RawArtifactStore(settings.raw_data_directory).save(
                raw.content, "operator_intraday", quarter_start, "csv"
            )
            repository = create_market_repository(settings.database_path, settings.database_url)
            _, inserted = repository.store_intraday_collection(
                artifact, raw.source_url, raw.content_type, datetime.now(timezone.utc), results
            )
            raw_sha256 = artifact.sha256
        print(json.dumps({
            "mode": "write" if args.write else "dry-run",
            "year": args.year, "quarter": args.quarter, "records": len(results),
            "days": len({row.delivery_start_utc.astimezone(ZoneInfo("Europe/Kyiv")).date() for row in results}),
            "inserted": inserted, "raw_sha256": raw_sha256,
        }))
        return 0
    if args.command == "collect":
        from market_forecast.config import Settings
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.services import MarketCollectionService
        from market_forecast.sources import EntsoeSource, OperatorMarketSource

        settings = Settings.from_environment()
        service = MarketCollectionService(
            create_market_repository(settings.database_path, settings.database_url),
            RawArtifactStore(settings.raw_data_directory),
        )
        if args.source == "entsoe":
            if not args.bidding_zone:
                raise SystemExit("--bidding-zone is required for ENTSO-E")
            result = service.collect_entsoe(
                args.delivery_date,
                EntsoeSource(
                    settings.require_entsoe_token(),
                    timeout_seconds=settings.request_timeout_seconds,
                ),
                args.bidding_zone,
            )
        else:
            result = service.collect_operator_artifact(
                args.delivery_date,
                OperatorMarketSource(timeout_seconds=settings.request_timeout_seconds),
            )
            if result is None:
                print("Market Operator result is not published.")
                return 2
        print(
            f"Collected {result.source} {result.delivery_date}: "
            f"parsed={result.parsed_records}, inserted={result.inserted_records}, "
            f"sha256={result.artifact_sha256}"
        )
        return 0
    if args.command == "backfill":
        from market_forecast.config import Settings
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.services import MarketCollectionService, run_backfill
        from market_forecast.sources import EntsoeSource, OperatorMarketSource

        settings = Settings.from_environment()
        service = MarketCollectionService(
            create_market_repository(settings.database_path, settings.database_url),
            RawArtifactStore(settings.raw_data_directory),
        )
        if args.source == "entsoe":
            if not args.bidding_zone:
                raise SystemExit("--bidding-zone is required for ENTSO-E")
            source = EntsoeSource(
                settings.require_entsoe_token(),
                timeout_seconds=settings.request_timeout_seconds,
            )
            collect_day = lambda day: service.collect_entsoe(day, source, args.bidding_zone)
        else:
            source = OperatorMarketSource(timeout_seconds=settings.request_timeout_seconds)
            collect_day = lambda day: service.collect_operator_artifact(day, source)
        results = run_backfill(
            args.date_from,
            args.date_to,
            collect_day,
            delay_seconds=args.delay_seconds,
            max_days=args.max_days,
        )
        for item in results:
            details = f" inserted={item.inserted_records}" if item.status == "collected" else ""
            message = f" error={item.message}" if item.message else ""
            print(f"{item.delivery_date} {item.status}{details}{message}")
        failures = sum(item.status == "failed" for item in results)
        unpublished = sum(item.status == "unpublished" for item in results)
        print(
            f"Backfill summary: requested={len(results)}, failed={failures}, "
            f"unpublished={unpublished}"
        )
        return 1 if failures else 0
    if args.command == "refresh-operator":
        from market_forecast.config import Settings
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.services import (
            MarketCollectionService,
            next_delivery_date,
            refresh_operator_day,
        )
        from market_forecast.sources import OperatorMarketSource

        settings = Settings.from_environment()
        repository = create_market_repository(settings.database_path, settings.database_url)
        service = MarketCollectionService(
            repository,
            RawArtifactStore(settings.raw_data_directory),
        )
        delivery_date = args.delivery_date or next_delivery_date()
        result = refresh_operator_day(
            delivery_date,
            service,
            OperatorMarketSource(timeout_seconds=settings.request_timeout_seconds),
            repository,
        )
        details = f" inserted={result.inserted_records}" if result.status == "collected" else ""
        message = f" error={result.message}" if result.message else ""
        print(f"{result.delivery_date} {result.status}{details}{message}")
        if result.status == "collected":
            from market_forecast.services import generate_baseline_snapshot

            snapshot = generate_baseline_snapshot(repository)
            snapshot_status = "created" if snapshot.created else "already_exists"
            print(
                f"Forecast snapshot {snapshot_status}: target={snapshot.target_delivery_date} "
                f"model={snapshot.model_name}@{snapshot.model_version} "
                f"points={snapshot.points}"
            )
            return 0
        return 2 if result.status == "unpublished" else 1
    if args.command == "diagnose-operator-conflict":
        from market_forecast.config import Settings
        from market_forecast.persistence import create_market_repository
        from market_forecast.services import diagnose_operator_conflict
        from market_forecast.sources import OperatorMarketSource

        settings = Settings.from_environment()
        result = diagnose_operator_conflict(
            args.delivery_date,
            create_market_repository(settings.database_path, settings.database_url),
            OperatorMarketSource(timeout_seconds=settings.request_timeout_seconds),
        )
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0 if result["status"] in {"identical", "conflict"} else 2
    if args.command == "snapshot-baseline":
        from market_forecast.config import Settings
        from market_forecast.persistence import create_market_repository
        from market_forecast.services import generate_baseline_snapshot

        settings = Settings.from_environment()
        result = generate_baseline_snapshot(
            create_market_repository(settings.database_path, settings.database_url)
        )
        status = "created" if result.created else "already_exists"
        print(
            f"Forecast snapshot {status}: target={result.target_delivery_date} "
            f"model={result.model_name}@{result.model_version} points={result.points}"
        )
        return 0
    if args.command == "refresh-context":
        from market_forecast.config import Settings
        from market_forecast.services import refresh_market_context

        results = refresh_market_context(Settings.from_environment())
        for item in results:
            message = f" error={item.message}" if item.message else ""
            print(
                f"{item.source} {item.delivery_date} {item.status} "
                f"records={item.records}{message}"
            )
        return 1 if any(item.status == "failed" for item in results) else 0
    if args.command == "backfill-neighbors":
        from market_forecast.config import Settings
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.services import MarketCollectionService, run_backfill
        from market_forecast.sources import EntsoeSource

        settings = Settings.from_environment()
        source = EntsoeSource(
            settings.require_entsoe_token(),
            timeout_seconds=settings.request_timeout_seconds,
        )
        service = MarketCollectionService(
            create_market_repository(settings.database_path, settings.database_url),
            RawArtifactStore(settings.raw_data_directory),
        )
        markets = (
            list(MARKET_BY_CODE.values())
            if args.market == "all"
            else [MARKET_BY_CODE[args.market]]
        )
        failures = 0
        unpublished = 0
        for market in markets:
            results = run_backfill(
                args.date_from,
                args.date_to,
                lambda day, item=market: service.collect_entsoe(
                    day, source, item.bidding_zone_eic
                ),
                delay_seconds=args.delay_seconds,
                max_days=args.max_days,
            )
            market_failures = sum(item.status == "failed" for item in results)
            market_unpublished = sum(item.status == "unpublished" for item in results)
            failures += market_failures
            unpublished += market_unpublished
            inserted = sum(item.inserted_records for item in results)
            print(
                f"{market.code} summary: requested={len(results)} "
                f"inserted={inserted} failed={market_failures} "
                f"unpublished={market_unpublished}"
            )
        return 1 if failures else 0
    if args.command == "backfill-fx":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.persistence import create_market_repository
        from market_forecast.sources import NbuExchangeRateSource

        settings = Settings.from_environment()
        repository = create_market_repository(settings.database_path, settings.database_url)
        rates = NbuExchangeRateSource(
            timeout_seconds=settings.request_timeout_seconds
        ).fetch_eur_rates(args.date_from, args.date_to)
        changed = repository.store_exchange_rates(rates, datetime.now(timezone.utc))
        print(f"NBU EUR rates: received={len(rates)} stored={changed}")
        return 0
    if args.command == "enrich-operator-volumes":
        from market_forecast.config import Settings
        from market_forecast.parsers import parse_operator_market_workbook
        from market_forecast.persistence import create_market_repository

        settings = Settings.from_environment()
        repository = create_market_repository(settings.database_path, settings.database_url)
        repository.initialize()
        updated = 0
        failed = 0
        artifacts = repository.list_latest_artifact_paths("operator_market")
        for delivery_date, path in artifacts:
            try:
                records = parse_operator_market_workbook(path.read_bytes(), delivery_date)
                updated += repository.enrich_price_volumes(records)
            except (OSError, ValueError):
                failed += 1
        print(
            f"Operator volume enrichment: days={len(artifacts)} "
            f"updated={updated} failed={failed}"
        )
        return 1 if failed else 0
    if args.command == "backfill-flows":
        from market_forecast.config import Settings
        from market_forecast.persistence import RawArtifactStore, create_market_repository
        from market_forecast.services import MarketCollectionService, run_backfill
        from market_forecast.sources import EntsoeSource

        settings = Settings.from_environment()
        service = MarketCollectionService(
            create_market_repository(settings.database_path, settings.database_url),
            RawArtifactStore(settings.raw_data_directory),
        )
        source = EntsoeSource(
            settings.require_entsoe_token(),
            timeout_seconds=settings.request_timeout_seconds,
        )
        markets = list(MARKET_BY_CODE.values()) if args.market == "all" else [MARKET_BY_CODE[args.market]]
        ukraine_zone = "10Y1001C--00003F"
        failures = 0
        for market in markets:
            for source_zone, target_zone, label in (
                (market.bidding_zone_eic, ukraine_zone, "import"),
                (ukraine_zone, market.bidding_zone_eic, "export"),
            ):
                results = run_backfill(
                    args.date_from,
                    args.date_to,
                    lambda day, src=source_zone, dst=target_zone: service.collect_entsoe_flow(
                        day, source, src, dst
                    ),
                    delay_seconds=args.delay_seconds,
                    max_days=args.max_days,
                )
                failed = sum(item.status == "failed" for item in results)
                failures += failed
                inserted = sum(item.inserted_records for item in results)
                print(f"{market.code} {label}: requested={len(results)} stored={inserted} failed={failed}")
        return 1 if failures else 0
    if args.command == "quality":
        from market_forecast.config import Settings
        from market_forecast.persistence import create_market_repository
        from market_forecast.services import build_quality_report

        settings = Settings.from_environment()
        repository = create_market_repository(settings.database_path, settings.database_url)
        repository.initialize()
        source = "operator_market" if args.source == "operator" else "entsoe"
        report = build_quality_report(repository, args.date_from, args.date_to, source)
        if args.format == "json":
            print(json.dumps([item.to_dict() for item in report], ensure_ascii=False, indent=2))
        else:
            for item in report:
                values = ""
                if item.actual_periods:
                    values = (
                        f" min={item.minimum_price} max={item.maximum_price} "
                        f"avg={item.average_price.quantize(Decimal('0.01'))}"
                    )
                print(
                    f"{item.delivery_date} {item.status} "
                    f"periods={item.actual_periods}/{item.expected_periods}{values}"
                )
        return 1 if any(item.status != "complete" for item in report) else 0
    if args.command == "export-hermes-report":
        from pathlib import Path
        from market_forecast.config import Settings
        from market_forecast.persistence import create_market_repository
        from market_forecast.services import (
            build_daily_report,
            latest_operator_delivery_date,
            write_daily_report,
        )

        settings = Settings.from_environment()
        repository = create_market_repository(settings.database_path, settings.database_url)
        repository.initialize()
        delivery_date = args.delivery_date or latest_operator_delivery_date(repository)
        report_payload = build_daily_report(repository, delivery_date)
        write_daily_report(report_payload, Path(args.output))
        print(
            f"Hermes report written: date={delivery_date} "
            f"status={report_payload['status']} output={args.output}"
        )
        return 0 if report_payload["status"] == "complete" else 2
    if args.command == "import-gas-year":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.parsers.gas_history_csv import parse_gas_history_csv
        from market_forecast.persistence import create_market_repository
        from market_forecast.persistence.raw_artifacts import RawArtifactStore
        from market_forecast.sources import GoogleSheetsGasSource

        settings = Settings.from_environment()
        response = GoogleSheetsGasSource(
            settings.require_gas_spreadsheet_id(),
            access_token=settings.google_sheets_access_token,
        ).fetch_worksheet(args.sheet_name)
        artifact = RawArtifactStore(settings.raw_data_directory).save(
            response.require_content(), "gas-annual", date(args.year, 1, 1), "csv"
        )
        months = parse_gas_history_csv(response.content, args.year)
        inserted = None
        if args.write:
            repository = create_market_repository(settings.database_path, settings.database_url)
            inserted = repository.store_gas_history(
                months, response.source_url, args.sheet_name, artifact.sha256, datetime.now(timezone.utc)
            )
        print(json.dumps({"mode": "write" if args.write else "dry-run", "months": len(months),
                          "inserted": inserted, "total_volume_m3": str(sum(m.total_volume_m3 for m in months)),
                          "amount_uah": str(sum(m.amount_uah for m in months)), "raw_sha256": artifact.sha256}))
        return 0
    if args.command == "import-gas-sheet":
        from datetime import datetime, timezone

        from market_forecast.config import Settings
        from market_forecast.parsers import parse_gas_procurement_csv
        from market_forecast.persistence import create_market_repository
        from market_forecast.sources import GoogleSheetsGasSource

        settings = Settings.from_environment()
        if args.month.day != 1:
            raise SystemExit("--month must be the first day of a month (YYYY-MM-01)")
        response = GoogleSheetsGasSource(
            settings.require_gas_spreadsheet_id(),
            timeout_seconds=settings.request_timeout_seconds,
            access_token=settings.google_sheets_access_token,
        ).fetch_worksheet(args.sheet_name)
        month, days = parse_gas_procurement_csv(
            response.require_content(), args.month, args.sheet_name
        )
        repository = create_market_repository(settings.database_path, settings.database_url)
        stored_months, stored_days = repository.store_gas_procurement(
            month, days, datetime.now(timezone.utc)
        )
        actual_days = sum(item.actual_volume_m3 is not None for item in days)
        print(
            f"Gas procurement imported: month={args.month:%Y-%m} "
            f"months={stored_months} days={stored_days} actual_days={actual_days}"
        )
        return 0
    if args.command == "import-gas-current":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.parsers import parse_gas_procurement_csv
        from market_forecast.persistence import create_market_repository
        from market_forecast.services.gas_procurement_discovery import current_gas_worksheet_candidates
        from market_forecast.sources import GoogleSheetsGasSource

        if args.month.day != 1:
            raise SystemExit("--month must be the first day of a month (YYYY-MM-01)")
        settings = Settings.from_environment()
        source = GoogleSheetsGasSource(
            settings.require_gas_spreadsheet_id(), settings.request_timeout_seconds,
            settings.google_sheets_access_token,
        )
        failures = []
        for sheet_name in current_gas_worksheet_candidates(args.month):
            try:
                response = source.fetch_worksheet(sheet_name)
                month, days = parse_gas_procurement_csv(response.require_content(), args.month, sheet_name)
                break
            except Exception as exc:
                failures.append(f"{sheet_name}: {exc}")
        else:
            raise SystemExit("No current gas worksheet matched the audited naming convention. "
                             + " | ".join(failures))
        stored = None
        if args.write:
            repository = create_market_repository(settings.database_path, settings.database_url)
            stored = repository.store_gas_procurement(month, days, datetime.now(timezone.utc))
        print(json.dumps({"mode": "write" if args.write else "dry-run", "month": args.month.isoformat(),
                          "sheet": sheet_name, "stored": stored, "days": len(days)}, ensure_ascii=False))
        return 0
    if args.command == "import-power-profile":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.persistence import create_market_repository
        from market_forecast.sources.power_profile import (
            fetch_month_values, list_worksheet_names, monthly_sheet_name, parse_month_values,
        )

        if args.date_from.day != 1 or args.date_to.day != 1 or args.date_from > args.date_to:
            raise SystemExit("--from and --to must be ordered first-of-month dates")
        settings = Settings.from_environment()
        observations = []
        sheets = []
        skipped_sheets = []
        available_sheets = list_worksheet_names(
            settings.require_power_profile_spreadsheet_id(),
            settings.require_google_sheets_access_token(),
            settings.request_timeout_seconds,
        )
        month = args.date_from
        while month <= args.date_to:
            sheet_name = monthly_sheet_name(month)
            if sheet_name not in available_sheets:
                skipped_sheets.append(sheet_name)
                month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
                continue
            parsed = parse_month_values(
                fetch_month_values(settings.require_power_profile_spreadsheet_id(), sheet_name,
                                   settings.require_google_sheets_access_token(),
                                   settings.request_timeout_seconds),
                month, sheet_name,
            )
            observations.extend(parsed)
            sheets.append(sheet_name)
            month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        stored = None
        if args.write:
            repository = create_market_repository(settings.database_path, settings.database_url)
            stored = repository.store_power_profile(observations, datetime.now(timezone.utc))
        print(json.dumps({"mode": "write" if args.write else "dry-run", "observations": len(observations),
                          "stored": stored, "sheets": sheets, "skipped_sheets": skipped_sheets},
                         ensure_ascii=False))
        return 0
    if args.command == "import-gas-legacy-price-sheet":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.parsers import parse_legacy_gas_price_csv
        from market_forecast.persistence import create_market_repository
        from market_forecast.persistence.raw_artifacts import RawArtifactStore
        from market_forecast.sources import GoogleSheetsGasSource

        if args.month.day != 1:
            raise SystemExit("--month must be the first day of a month (YYYY-MM-01)")
        settings = Settings.from_environment()
        response = GoogleSheetsGasSource(
            settings.require_gas_spreadsheet_id(), settings.request_timeout_seconds,
            settings.google_sheets_access_token,
        ).fetch_worksheet(args.sheet_name)
        artifact = RawArtifactStore(settings.raw_data_directory).save(
            response.require_content(), "gas-legacy-price", args.month, "csv"
        )
        month = parse_legacy_gas_price_csv(response.require_content(), args.month, args.sheet_name)
        written = None
        if args.write:
            written = create_market_repository(
                settings.database_path, settings.database_url
            ).store_gas_price_history(month, response.source_url, artifact.sha256, datetime.now(timezone.utc))
        print(json.dumps({"mode": "write" if args.write else "dry-run", "month": args.month.isoformat(),
                          "commodity_price": str(month.commodity_price_uah_per_1000m3),
                          "total_price": str(month.total_price_uah_per_1000m3), "written": written,
                          "sheet": args.sheet_name, "raw_sha256": artifact.sha256}))
        return 0
    if args.command == "import-gas-fact-sheet":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.parsers import parse_gas_consumption_fact_csv
        from market_forecast.persistence import create_market_repository
        from market_forecast.persistence.raw_artifacts import RawArtifactStore
        from market_forecast.sources import GoogleSheetsGasSource

        if args.month.day != 1:
            raise SystemExit("--month must be the first day of a month (YYYY-MM-01)")
        settings = Settings.from_environment()
        response = GoogleSheetsGasSource(
            settings.require_gas_spreadsheet_id(), settings.request_timeout_seconds,
            settings.google_sheets_access_token,
        ).fetch_worksheet(args.sheet_name)
        artifact = RawArtifactStore(settings.raw_data_directory).save(
            response.require_content(), "gas-consumption-fact", args.month, "csv"
        )
        days = parse_gas_consumption_fact_csv(
            response.require_content(), args.month, args.sheet_name,
            total_tolerance_m3=args.total_tolerance_m3,
            allow_partial=args.allow_partial,
        )
        written = None
        if args.write:
            written = create_market_repository(
                settings.database_path, settings.database_url
                ).store_gas_consumption_days(
                    days, datetime.now(timezone.utc), allow_missing_actual=args.allow_partial
                )
        print(json.dumps({"mode": "write" if args.write else "dry-run", "days": len(days),
                          "actual_total_m3": str(sum(
                              item.actual_volume_m3 for item in days
                              if item.actual_volume_m3 is not None
                          )),
                          "written": written, "month": args.month.isoformat(),
                          "sheet": args.sheet_name, "total_tolerance_m3": str(args.total_tolerance_m3),
                          "raw_sha256": artifact.sha256}))
        return 0
    if args.command == "import-gas-price-snapshot":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.parsers import parse_gas_price_snapshot_csv
        from market_forecast.persistence import create_market_repository
        from market_forecast.persistence.raw_artifacts import RawArtifactStore
        from market_forecast.sources import GoogleSheetsGasSource

        if args.date_from.day != 1 or args.date_to.day != 1 or args.date_to < args.date_from:
            raise SystemExit("Gas price snapshot range must use ordered first-of-month dates")
        settings = Settings.from_environment()
        response = GoogleSheetsGasSource(
            settings.require_gas_spreadsheet_id(), settings.request_timeout_seconds,
            settings.google_sheets_access_token,
        ).fetch_worksheet(args.sheet_name)
        artifact = RawArtifactStore(settings.raw_data_directory).save(
            response.require_content(), "gas-price-snapshot", args.date_from, "csv"
        )
        months = [month for month in parse_gas_price_snapshot_csv(
            response.require_content(), args.sheet_name
        ) if args.date_from <= month.reporting_month <= args.date_to]
        if not months:
            raise ValueError("Gas price snapshot has no requested reporting months")
        written = None
        if args.write:
            repository = create_market_repository(settings.database_path, settings.database_url)
            written = sum(repository.store_gas_price_history(
                month, response.source_url, artifact.sha256, datetime.now(timezone.utc)
            ) for month in months)
        print(json.dumps({"mode": "write" if args.write else "dry-run", "months": len(months),
                          "written": written, "range": [args.date_from.isoformat(), args.date_to.isoformat()],
                          "sheet": args.sheet_name, "raw_sha256": artifact.sha256}))
        return 0
    if args.command == "import-gas-price-history":
        from datetime import datetime, timezone
        from market_forecast.config import Settings
        from market_forecast.parsers import parse_gas_procurement_csv
        from market_forecast.persistence import create_market_repository
        from market_forecast.persistence.raw_artifacts import RawArtifactStore
        from market_forecast.services.gas_price_history import historical_price_worksheets
        from market_forecast.sources import GoogleSheetsGasSource

        worksheets = historical_price_worksheets(args.date_from, args.date_to)
        if not worksheets:
            raise SystemExit("No audited historical gas price worksheets in the requested range")
        settings = Settings.from_environment()
        source = GoogleSheetsGasSource(
            settings.require_gas_spreadsheet_id(), settings.request_timeout_seconds,
            settings.google_sheets_access_token,
        )
        artifact_store = RawArtifactStore(settings.raw_data_directory)
        parsed = []
        for item in worksheets:
            response = source.fetch_worksheet(item.sheet_name)
            content = response.require_content()
            artifact = artifact_store.save(content, "gas-price-history", item.reporting_month, "csv")
            try:
                month, _days = parse_gas_procurement_csv(
                    content, item.reporting_month, item.sheet_name, include_days=False
                )
            except ValueError as exc:
                raise ValueError(
                    f"Historical gas price worksheet {item.sheet_name!r} failed validation: {exc}"
                ) from exc
            parsed.append((item, response.source_url, artifact.sha256, month))
        written = 0
        if args.write:
            repository = create_market_repository(settings.database_path, settings.database_url)
            for _item, source_url, raw_sha256, month in parsed:
                written += repository.store_gas_price_history(month, source_url, raw_sha256, datetime.now(timezone.utc))
        print(json.dumps({"mode": "write" if args.write else "dry-run", "months": len(parsed),
                          "written": written if args.write else None,
                          "range": [args.date_from.isoformat(), args.date_to.isoformat()],
                          "sheets": [item.sheet_name for item, *_ in parsed]}))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
