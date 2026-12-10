import csv
from io import StringIO

from app.neon import MAX_PORTFOLIO_HOLDINGS, Holding, Portfolio
from pydantic import ValidationError

COLUMNS = {"ticker": "Instrument", "quantity": "Qty.", "buy_price": "Avg. cost"}


def parse_zerodha_holdings(data: bytes) -> Portfolio:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Save the Zerodha holdings file as a UTF-8 CSV.") from exc

    reader = csv.DictReader(StringIO(text, newline=""), strict=True)
    holdings: list[Holding] = []
    try:
        reader.fieldnames = [name.strip() for name in reader.fieldnames or []]
        if any(reader.fieldnames.count(column) != 1 for column in COLUMNS.values()):
            raise ValueError(
                "Use a Zerodha holdings CSV with Instrument, Qty., and Avg. cost columns."
            )

        for row in reader:
            if len(holdings) >= MAX_PORTFOLIO_HOLDINGS:
                raise ValueError(
                    f"Import up to {MAX_PORTFOLIO_HOLDINGS} holdings at a time."
                )
            if None in row or any(row[column] is None for column in COLUMNS.values()):
                raise ValueError(
                    f"CSV row {reader.line_num} has the wrong number of columns."
                )

            values = {field: row[column].strip() for field, column in COLUMNS.items()}
            ticker = values["ticker"].upper()
            if ticker and not ticker.endswith((".NS", ".BO")):
                # Kite's holdings CSV omits exchange. Numeric symbols are BSE codes.
                ticker += ".BO" if ticker.isascii() and ticker.isdecimal() else ".NS"
            values["ticker"] = ticker
            try:
                holdings.append(Holding.model_validate(values))
            except ValidationError as exc:
                field = exc.errors(include_input=False)[0]["loc"][0]
                column = COLUMNS[field]
                raise ValueError(
                    f"CSV row {reader.line_num} has an invalid {column} value."
                ) from exc
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV near row {max(1, reader.line_num)}.") from exc

    if not holdings:
        raise ValueError("The CSV has no stock holdings.")
    return Portfolio(holdings)
