import os
import json
import pickle
import sqlite3
import pandas as pd
from flask import Flask, request, jsonify
from flask_cors import CORS
from openai import OpenAI
from dotenv import load_dotenv
import gspread
from google.auth.transport.requests import Request

load_dotenv()

app = Flask(__name__)
CORS(app)

from agent import agent_bp
app.register_blueprint(agent_bp)

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

TRANSACTIONS_SHEET_ID = "1s87Lh4PCaHaaL0Q20tYgxrk-Ik1v3sn1JDI0e9GEuHY"
SEGMENTS_SHEET_ID     = "1WEXy4UMACR5KqE1Z4R1YbuSfFFfrWEnGRQtAHtuvP8U"
INSIGHTS_SHEET_ID     = "PASTE_YOUR_INSIGHTS_SHEET_ID_HERE"

def get_gspread_client():
    creds = None
    if os.path.exists("token.pickle"):
        with open("token.pickle", "rb") as f:
            creds = pickle.load(f)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return gspread.authorize(creds)

def fetch_sheet_as_df(gc, sheet_id):
    sh   = gc.open_by_key(sheet_id)
    ws   = sh.sheet1
    data = ws.get_all_records()
    return pd.DataFrame(data)

def run_sql_analysis(transactions_df, segments_df):
    conn = sqlite3.connect(":memory:")
    transactions_df.to_sql("transactions", conn, index=False, if_exists="replace")
    segments_df.to_sql("segments",         conn, index=False, if_exists="replace")
    results = {}
    results["revenue_by_country"] = pd.read_sql("""
        SELECT Country,
               COUNT(DISTINCT CustomerID) AS customers,
               ROUND(SUM(CAST(Revenue AS REAL)), 2) AS total_revenue,
               ROUND(AVG(CAST(Revenue AS REAL)), 2) AS avg_order_value
        FROM transactions GROUP BY Country
        ORDER BY total_revenue DESC LIMIT 5
    """, conn).to_dict(orient="records")
    results["revenue_by_tier"] = pd.read_sql("""
        SELECT SpendTier,
               COUNT(DISTINCT CustomerID) AS customers,
               ROUND(SUM(CAST(Revenue AS REAL)), 2) AS total_revenue
        FROM transactions GROUP BY SpendTier
        ORDER BY total_revenue DESC
    """, conn).to_dict(orient="records")
    results["top_products"] = pd.read_sql("""
        SELECT Description AS product,
               SUM(CAST(Quantity AS INTEGER)) AS units_sold,
               ROUND(SUM(CAST(Revenue AS REAL)), 2) AS revenue
        FROM transactions GROUP BY Description
        ORDER BY units_sold DESC LIMIT 5
    """, conn).to_dict(orient="records")
    results["frequency_breakdown"] = pd.read_sql("""
        SELECT PurchaseFrequency,
               COUNT(*) AS customers,
               ROUND(AVG(CAST(TotalRevenue AS REAL)), 2) AS avg_revenue
        FROM segments GROUP BY PurchaseFrequency
        ORDER BY avg_revenue DESC
    """, conn).to_dict(orient="records")
    results["high_value_summary"] = pd.read_sql("""
        SELECT COUNT(*) AS high_value_customers,
               ROUND(AVG(CAST(TotalRevenue AS REAL)), 2) AS avg_revenue,
               ROUND(AVG(CAST(TotalOrders AS INTEGER)), 1) AS avg_orders
        FROM segments WHERE SpendTier = 'High'
    """, conn).to_dict(orient="records")
    conn.close()
    return results

def generate_insights(sql_results):
    prompt = f"""
You are a senior consumer insights analyst at a tech company like Microsoft.
Here are SQL analysis results on retail transaction data:
{json.dumps(sql_results, indent=2)}
Write a concise executive insight report with exactly 3 sections:
1. KEY FINDING
2. SEGMENT OPPORTUNITY
3. RECOMMENDED ACTION
Keep it under 200 words. Write like a real analyst.
"""
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=400,
        temperature=0.7
    )
    return response.choices[0].message.content.strip()

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "message": "Consumer Insights API is running"})

@app.route("/preview", methods=["GET"])
def preview():
    try:
        gc              = get_gspread_client()
        transactions_df = fetch_sheet_as_df(gc, TRANSACTIONS_SHEET_ID)
        segments_df     = fetch_sheet_as_df(gc, SEGMENTS_SHEET_ID)
        sql_results     = run_sql_analysis(transactions_df, segments_df)
        insight_text    = generate_insights(sql_results)
        return jsonify({"status": "success", "sql_results": sql_results, "ai_insight": insight_text})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/analyze", methods=["POST"])
def analyze():
    try:
        gc              = get_gspread_client()
        transactions_df = fetch_sheet_as_df(gc, TRANSACTIONS_SHEET_ID)
        segments_df     = fetch_sheet_as_df(gc, SEGMENTS_SHEET_ID)
        sql_results     = run_sql_analysis(transactions_df, segments_df)
        insight_text    = generate_insights(sql_results)
        return jsonify({"status": "success", "sql_results": sql_results, "ai_insight": insight_text})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

if __name__ == "__main__":
    print("=" * 55)
    print("  Consumer Insights API + Agent")
    print("  Running at http://localhost:5000")
    print("  Endpoints:")
    print("    GET  /health   — health check")
    print("    GET  /preview  — fixed pipeline report")
    print("    POST /analyze  — n8n fixed pipeline")
    print("    GET  /agent    — AI agent (autonomous)")
    print("=" * 55)
    app.run(debug=True, port=5000)