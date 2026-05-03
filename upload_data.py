import pandas as pd
import gspread
import pickle
import os
import numpy as np
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

# ── CONFIG ──────────────────────────────────────────────────────────────────
TRANSACTIONS_SHEET_ID  = "1s87Lh4PCaHaaL0Q20tYgxrk-Ik1v3sn1JDI0e9GEuHY"
SEGMENTS_SHEET_ID      = "1WEXy4UMACR5KqE1Z4R1YbuSfFFfrWEnGRQtAHtuvP8U"
EXCEL_FILE             = "Online Retail.xlsx"
SCOPES                 = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

# ── STEP 1: AUTHENTICATE ────────────────────────────────────────────────────
def get_gspread_client():
    creds = None
    if os.path.exists("token.pickle"):
        with open("token.pickle", "rb") as f:
            creds = pickle.load(f)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            creds = flow.run_local_server(port=0)
        with open("token.pickle", "wb") as f:
            pickle.dump(creds, f)
    return gspread.authorize(creds)


# ── STEP 2: LOAD & CLEAN TRANSACTIONS (UCI Online Retail) ───────────────────
def clean_transactions():
    print("\n[1/4] Loading Online Retail.xlsx ...")
    df = pd.read_excel(EXCEL_FILE, dtype={"CustomerID": str})

    print(f"      Raw rows: {len(df):,}")

    # Drop rows missing CustomerID or Description
    df = df.dropna(subset=["CustomerID", "Description"])

    # Remove cancelled orders (InvoiceNo starts with C)
    df = df[~df["InvoiceNo"].astype(str).str.startswith("C")]

    # Remove negative or zero quantities/prices
    df = df[(df["Quantity"] > 0) & (df["UnitPrice"] > 0)]

    # Add revenue column
    df["Revenue"] = (df["Quantity"] * df["UnitPrice"]).round(2)

    # Clean up date
    df["InvoiceDate"] = pd.to_datetime(df["InvoiceDate"]).dt.strftime("%Y-%m-%d")

    # Clean CustomerID
    df["CustomerID"] = df["CustomerID"].str.strip().str.replace(".0", "", regex=False)

    # Add spend tier segmentation
    customer_spend = df.groupby("CustomerID")["Revenue"].sum()
    def spend_tier(total):
        if total >= 1000: return "High"
        elif total >= 300: return "Mid"
        else: return "Low"
    df["SpendTier"] = df["CustomerID"].map(customer_spend).apply(spend_tier)

    # Keep only needed columns
    df = df[[
        "InvoiceNo", "InvoiceDate", "CustomerID", "Country",
        "StockCode", "Description", "Quantity", "UnitPrice",
        "Revenue", "SpendTier"
    ]]

    # Limit to 4000 rows so Sheets upload is fast
    df = df.head(4000).reset_index(drop=True)

    print(f"      Clean rows: {len(df):,}")
    print(f"      Columns: {list(df.columns)}")
    return df


# ── STEP 3: BUILD CONSUMER SEGMENTS from the transactions data ──────────────
def build_segments(df):
    print("\n[2/4] Building consumer segments ...")

    seg = df.groupby("CustomerID").agg(
        Country        = ("Country",     "first"),
        TotalOrders    = ("InvoiceNo",   "nunique"),
        TotalItems     = ("Quantity",    "sum"),
        TotalRevenue   = ("Revenue",     "sum"),
        AvgOrderValue  = ("Revenue",     "mean"),
        SpendTier      = ("SpendTier",   "first"),
        FirstPurchase  = ("InvoiceDate", "min"),
        LastPurchase   = ("InvoiceDate", "max"),
    ).reset_index()

    seg["TotalRevenue"]  = seg["TotalRevenue"].round(2)
    seg["AvgOrderValue"] = seg["AvgOrderValue"].round(2)

    # Purchase frequency label
    def freq_label(n):
        if n >= 10: return "Frequent"
        elif n >= 4: return "Regular"
        else: return "One-time"
    seg["PurchaseFrequency"] = seg["TotalOrders"].apply(freq_label)

    # Top product per customer
    top_product = (
        df.groupby(["CustomerID", "Description"])["Quantity"]
        .sum()
        .reset_index()
        .sort_values("Quantity", ascending=False)
        .drop_duplicates("CustomerID")
        .set_index("CustomerID")["Description"]
    )
    seg["TopProduct"] = seg["CustomerID"].map(top_product).fillna("N/A")

    print(f"      Segments built: {len(seg):,} customers")
    print(f"      Columns: {list(seg.columns)}")
    return seg


# ── STEP 4: UPLOAD TO GOOGLE SHEETS ─────────────────────────────────────────
def upload_to_sheet(gc, sheet_id, df, sheet_name):
    print(f"\n[uploading] {sheet_name} → {len(df):,} rows ...")
    sh = gc.open_by_key(sheet_id)
    ws = sh.sheet1
    ws.clear()

    # Replace NaN with empty string for Sheets compatibility
    df = df.replace({np.nan: ""})

    # Upload header + data
    data = [df.columns.tolist()] + df.astype(str).values.tolist()
    ws.update(data, value_input_option="USER_ENTERED")
    print(f"      Done — {sheet_name} uploaded successfully")


# ── MAIN ─────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("=" * 55)
    print("  Consumer Insights — Phase 2 Data Upload")
    print("=" * 55)

    gc           = get_gspread_client()
    transactions = clean_transactions()
    segments     = build_segments(transactions)

    print("\n[3/4] Uploading transactions sheet ...")
    upload_to_sheet(gc, TRANSACTIONS_SHEET_ID, transactions, "transactions")

    print("\n[4/4] Uploading consumer_segments sheet ...")
    upload_to_sheet(gc, SEGMENTS_SHEET_ID, segments, "consumer_segments")

    print("\n" + "=" * 55)
    print("  Phase 2 COMPLETE — both sheets are live!")
    print("  transactions    → 4,000 rows of cleaned retail data")
    print("  consumer_segments → one row per customer with segments")
    print("=" * 55)