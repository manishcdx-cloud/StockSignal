
"""
StockSignal - ICICI Direct Breeze Data Client

Read-only market data integration.
No order placement or execution functionality.
"""

from datetime import datetime, date
from typing import Optional

import pandas as pd

try:
    from breeze_connect import BreezeConnect
except ImportError:
    BreezeConnect = None


INDEX_CODES = {
    "NIFTY": "NIFTY",
    "BANK NIFTY": "CNXBAN",
}


class BreezeDataClient:

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        session_token: str,
    ):

        if BreezeConnect is None:
            raise ImportError(
                "Breeze SDK is not installed. "
                "Install it using: pip install breeze-connect"
            )

        if not api_key or not api_secret or not session_token:
            raise ValueError(
                "Breeze API key, secret and session token are required."
            )

        self.client = BreezeConnect(api_key=api_key)

        try:
            self.client.generate_session(
                api_secret=api_secret,
                session_token=session_token,
            )
        except Exception as exc:
            raise ConnectionError(
                "Breeze authentication failed. "
                "Check your API credentials and daily session token."
            ) from exc

    @staticmethod
    def format_expiry_date(expiry_date):

        if isinstance(expiry_date, datetime):
            expiry_date = expiry_date.date()

        if isinstance(expiry_date, date):
            expiry_date = expiry_date.isoformat()

        try:
            parsed_date = datetime.strptime(
                str(expiry_date),
                "%Y-%m-%d"
            )
        except ValueError as exc:
            raise ValueError(
                "Expiry date must be in YYYY-MM-DD format."
            ) from exc

        return parsed_date.strftime(
            "%Y-%m-%dT06:00:00.000Z"
        )

    @staticmethod
    def _extract_records(response):

        if not isinstance(response, dict):
            raise RuntimeError(
                "Unexpected response received from Breeze."
            )

        error = response.get("Error")

        if error:
            raise RuntimeError(
                f"Breeze API error: {error}"
            )

        records = response.get("Success")

        if records is None:
            raise RuntimeError(
                "Breeze returned no successful option-chain response."
            )

        if isinstance(records, dict):
            records = [records]

        if not isinstance(records, list):
            raise RuntimeError(
                "Invalid option-chain response format."
            )

        return records

    def _fetch_option_type(
        self,
        stock_code: str,
        expiry_date: str,
        right: str,
    ):

        response = self.client.get_option_chain_quotes(
            stock_code=stock_code,
            exchange_code="NFO",
            product_type="options",
            expiry_date=expiry_date,
            right=right,
            strike_price="",
        )

        records = self._extract_records(response)

        if not records:
            return pd.DataFrame()

        frame = pd.DataFrame(records)

        frame["option_type"] = right.upper()

        return frame

    def get_option_chain(
        self,
        index: str,
        expiry_date: str,
    ) -> pd.DataFrame:

        index = index.strip().upper()

        if index not in INDEX_CODES:
            raise ValueError(
                f"Unsupported index: {index}"
            )

        stock_code = INDEX_CODES[index]

        formatted_expiry = self.format_expiry_date(
            expiry_date
        )

        calls = self._fetch_option_type(
            stock_code=stock_code,
            expiry_date=formatted_expiry,
            right="call",
        )

        puts = self._fetch_option_type(
            stock_code=stock_code,
            expiry_date=formatted_expiry,
            right="put",
        )

        if calls.empty and puts.empty:
            raise RuntimeError(
                "No option-chain records returned. "
                "Verify the expiry date and instrument code."
            )

        chain = pd.concat(
            [calls, puts],
            ignore_index=True,
        )

        rename_columns = {
            "strike_price": "strike",
            "ltp": "last_price",
            "open_interest": "oi",
            "chnge_oi": "change_oi",
            "total_quantity_traded": "volume",
            "best_bid_price": "bid_price",
            "best_offer_price": "ask_price",
            "best_bid_quantity": "bid_quantity",
            "best_offer_quantity": "ask_quantity",
            "spot_price": "spot_price",
            "ltt": "last_trade_time",
            "ltp_percent_change": "price_change_pct",
        }

        chain = chain.rename(
            columns=rename_columns
        )

        numeric_columns = [
            "strike",
            "last_price",
            "oi",
            "change_oi",
            "volume",
            "bid_price",
            "ask_price",
            "bid_quantity",
            "ask_quantity",
            "spot_price",
            "price_change_pct",
        ]

        for column in numeric_columns:
            if column in chain.columns:
                chain[column] = pd.to_numeric(
                    chain[column],
                    errors="coerce",
                )

        required_columns = [
            "strike",
            "option_type",
            "last_price",
            "oi",
            "change_oi",
            "volume",
            "bid_price",
            "ask_price",
            "spot_price",
            "last_trade_time",
        ]

        for column in required_columns:
            if column not in chain.columns:
                chain[column] = None

        chain["index"] = index

        chain["expiry_date"] = str(expiry_date)

        chain = chain.sort_values(
            by=["strike", "option_type"]
        ).reset_index(drop=True)

        return chain

    def test_connection(self):

        try:
            response = self.client.get_customer_details()

            if not isinstance(response, dict):
                return {
                    "success": False,
                    "message": "Unexpected Breeze response."
                }

            if response.get("Error"):
                return {
                    "success": False,
                    "message": str(response["Error"])
                }

            return {
                "success": True,
                "message": "Breeze connection successful."
            }

        except Exception as exc:
            return {
                "success": False,
                "message": str(exc)
            }
