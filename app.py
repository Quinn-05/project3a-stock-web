from flask import Flask, render_template, request
import os
import csv
import io
import base64
from datetime import datetime
import requests

import matplotlib
matplotlib.use("Agg")  # Use non-GUI backend for Docker/server
import matplotlib.pyplot as plt

app = Flask(__name__)

# Path to the S&P stocks CSV
CSV_PATH = os.path.join(os.path.dirname(__file__), "stocks.csv")


def load_symbols():
    """
    Load stock symbols and names from stocks.csv.
    stocks.csv should have at least a 'Symbol' column,
    usually also a 'Name' column.
    """
    symbols = []
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            symbol = (row.get("Symbol") or row.get("symbol") or "").strip()
            name = (row.get("Name") or row.get("name") or "").strip()
            if symbol:
                symbols.append({"symbol": symbol, "name": name})
    return symbols


def fetch_stock_data(symbol, function_name):
    """
    Call the Alpha Vantage API and return a sorted list of (date, close) tuples.
    """
    api_key = os.environ.get("ALPHAVANTAGE_API_KEY")
    if not api_key:
        raise RuntimeError("ALPHAVANTAGE_API_KEY environment variable is not set.")

    url = "https://www.alphavantage.co/query"
    params = {
        "function": function_name,
        "symbol": symbol,
        "apikey": api_key,
        "outputsize": "full"
    }

    response = requests.get(url, params=params, timeout=15)
    response.raise_for_status()
    data = response.json()

    # Find the time series key (e.g., 'Time Series (Daily)')
    time_series_key = next((k for k in data.keys() if "Time Series" in k), None)
    if not time_series_key:
        raise RuntimeError("Unexpected response from Alpha Vantage. Check your API key and symbol.")

    time_series = data[time_series_key]

    records = []
    for date_str, values in time_series.items():
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        close_str = values.get("4. close") or values.get("4. Close")
        if close_str is None:
            continue
        close_price = float(close_str)
        records.append((dt, close_price))

    # Sort by date ascending
    records.sort(key=lambda x: x[0])
    return records


def filter_by_date(records, start_date, end_date):
    """
    Filter (date, close) tuples by the given date range.
    """
    return [(d, c) for (d, c) in records if start_date <= d <= end_date]


def create_chart(records, symbol, chart_type):
    """
    Create a chart (line or bar) and return it as a base64 string for embedding in HTML.
    """
    dates = [d for d, _ in records]
    closes = [c for _, c in records]

    fig, ax = plt.subplots(figsize=(8, 4))

    if chart_type == "line":
        ax.plot(dates, closes)
    elif chart_type == "bar":
        ax.bar(dates, closes)
    else:
        ax.plot(dates, closes)

    ax.set_title(f"{symbol} Closing Prices")
    ax.set_xlabel("Date")
    ax.set_ylabel("Closing Price (USD)")
    fig.autofmt_xdate()
    plt.tight_layout()

    img = io.BytesIO()
    fig.savefig(img, format="png")
    plt.close(fig)
    img.seek(0)

    return base64.b64encode(img.getvalue()).decode("utf-8")


@app.route("/", methods=["GET", "POST"])
def index():
    symbols = load_symbols()

    # Default form values
    form_values = {
        "symbol": "",
        "chart_type": "",
        "time_series": "TIME_SERIES_DAILY",
        "start_date": "",
        "end_date": "",
    }

    errors = {}
    chart_data = None

    if request.method == "POST":
        # Get form values
        form_values["symbol"] = (request.form.get("symbol") or "").strip()
        form_values["chart_type"] = (request.form.get("chart_type") or "").strip()
        form_values["time_series"] = (request.form.get("time_series") or "").strip()
        form_values["start_date"] = (request.form.get("start_date") or "").strip()
        form_values["end_date"] = (request.form.get("end_date") or "").strip()

        # --- Symbol input error checking ---
        valid_symbols = {s["symbol"] for s in symbols}
        if not form_values["symbol"]:
            errors["symbol"] = "Please select a stock symbol."
        elif form_values["symbol"] not in valid_symbols:
            errors["symbol"] = "Invalid stock symbol."

        # --- Chart Type input error checking ---
        valid_chart_types = {"line", "bar"}
        if form_values["chart_type"] not in valid_chart_types:
            errors["chart_type"] = "Please choose Line or Bar chart."

        # --- Time Series input error checking ---
        valid_time_series = {
            "TIME_SERIES_DAILY",
            "TIME_SERIES_WEEKLY",
            "TIME_SERIES_MONTHLY",
        }
        if form_values["time_series"] not in valid_time_series:
            errors["time_series"] = "Please select a valid time series option."

        # --- Start/End Date error checking ---
        start_dt = None
        end_dt = None

        if not form_values["start_date"]:
            errors["start_date"] = "Start date is required."
        else:
            try:
                start_dt = datetime.strptime(form_values["start_date"], "%Y-%m-%d")
            except ValueError:
                errors["start_date"] = "Start date must be in YYYY-MM-DD format."

        if not form_values["end_date"]:
            errors["end_date"] = "End date is required."
        else:
            try:
                end_dt = datetime.strptime(form_values["end_date"], "%Y-%m-%d")
            except ValueError:
                errors["end_date"] = "End date must be in YYYY-MM-DD format."

        # --- End Date after Start Date error checking ---
        if start_dt and end_dt:
            if end_dt < start_dt:
                errors["date_order"] = "End date must be after start date."

        # If everything is valid, query API and build chart
        if not errors:
            try:
                records = fetch_stock_data(form_values["symbol"], form_values["time_series"])
                filtered_records = filter_by_date(records, start_dt, end_dt)

                if not filtered_records:
                    errors["no_data"] = "No data available for that date range."
                else:
                    chart_data = create_chart(
                        filtered_records,
                        form_values["symbol"],
                        form_values["chart_type"],
                    )
            except Exception as e:
                errors["api"] = f"Error retrieving data from Alpha Vantage: {e}"

    return render_template(
        "index.html",
        symbols=symbols,
        form_values=form_values,
        errors=errors,
        chart_data=chart_data,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5067, debug=True)
