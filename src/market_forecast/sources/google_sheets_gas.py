"""Read-only transport for one Google Sheets worksheet CSV export."""

from __future__ import annotations

import csv
from io import StringIO
from urllib.parse import quote

import requests

from .base import RawResponse


class GoogleSheetsGasSource:
    """Fetch evaluated values from an explicitly configured worksheet."""

    def __init__(
        self,
        spreadsheet_id: str,
        timeout_seconds: float = 30.0,
        access_token: str | None = None,
    ) -> None:
        if not spreadsheet_id.strip() or not spreadsheet_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Invalid Google spreadsheet id")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.spreadsheet_id = spreadsheet_id
        self.timeout_seconds = timeout_seconds
        self.access_token = access_token.strip() if access_token else None

    def fetch_worksheet(self, sheet_name: str) -> RawResponse:
        """Fetch one named worksheet as CSV without making any Sheet changes."""

        if not sheet_name.strip():
            raise ValueError("sheet_name must not be empty")
        export_url = (
            f"https://docs.google.com/spreadsheets/d/{self.spreadsheet_id}/gviz/tq"
            f"?tqx=out:csv&sheet={quote(sheet_name, safe='')}"
        )
        if self.access_token:
            return self._fetch_authorized_worksheet(sheet_name)
        response = requests.get(
            export_url,
            headers={"Accept": "text/csv", "User-Agent": "RDN-Market-Intelligence/1.0"},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if "text/csv" not in content_type.lower():
            raise ValueError("Google Sheets response is not CSV; check read access")
        return RawResponse(response.content, content_type, response.status_code, export_url)

    def _fetch_authorized_worksheet(self, sheet_name: str) -> RawResponse:
        """Read a private worksheet through the OAuth-protected Sheets API."""

        url = f"https://sheets.googleapis.com/v4/spreadsheets/{self.spreadsheet_id}/values:batchGet"
        response = requests.get(
            url,
            params={"majorDimension": "ROWS", "ranges": f"{sheet_name}!A:ZZ"},
            headers={
                "Authorization": f"Bearer {self.access_token}",
                "Accept": "application/json",
                "User-Agent": "RDN-Market-Intelligence/1.0",
            },
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()
        ranges = payload.get("valueRanges")
        values = ranges[0].get("values") if ranges else None
        if not isinstance(values, list):
            raise ValueError("Google Sheets API response has no values array")
        output = StringIO()
        csv.writer(output, lineterminator="\n").writerows(values)
        return RawResponse(output.getvalue().encode("utf-8"), "text/csv", response.status_code, url)
