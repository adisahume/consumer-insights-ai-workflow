import os
import json
import pickle
import sqlite3
import pandas as pd
from flask import Blueprint, jsonify
from openai import OpenAI
from dotenv import load_dotenv
import gspread
from google.auth.transport.requests import Request
from datetime import datetime

load_dotenv()

client      = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
agent_bp    = Blueprint("agent", __name__)

TRANSACTIONS_SHEET_ID = "1s87Lh4PCaHaaL0Q20tYgxrk-Ik1v3sn1JDI0e9GEuHY"
SEGMENTS_SHEET_ID     = "1WEXy4UMACR5KqE1Z4R1YbuSfFFfrWEnGRQtAHtuvP8U"
INSIGHTS_SHEET_ID     = "1oBYydcSgh0ahewQ-opkTuELlKC24GZmLw5wFLPssdH0"

# ── DATA LOADING ─────────────────────────────────────────────────────────────
def get_gspread_client():
    creds = None
    if os.path.exists("token.pickle"):
        with open("token.pickle", "rb") as f:
            creds = pickle.load(f)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return gspread.authorize(creds)


def load_data():
    gc              = get_gspread_client()
    sh_t            = gc.open_by_key(TRANSACTIONS_SHEET_ID).sheet1
    sh_s            = gc.open_by_key(SEGMENTS_SHEET_ID).sheet1
    transactions_df = pd.DataFrame(sh_t.get_all_records())
    segments_df     = pd.DataFrame(sh_s.get_all_records())
    conn            = sqlite3.connect(":memory:")
    transactions_df.to_sql("transactions", conn, index=False, if_exists="replace")
    segments_df.to_sql("segments",         conn, index=False, if_exists="replace")
    return conn


# ── AGENT TOOLS (functions the AI can call) ──────────────────────────────────
def get_revenue_by_country(conn, limit=10):
    """Agent tool: revenue breakdown by country"""
    df = pd.read_sql(f"""
        SELECT Country,
               COUNT(DISTINCT CustomerID)        AS customers,
               ROUND(SUM(CAST(Revenue AS REAL)), 2) AS total_revenue,
               ROUND(AVG(CAST(Revenue AS REAL)), 2) AS avg_order_value,
               ROUND(SUM(CAST(Revenue AS REAL)) * 100.0 /
                     (SELECT SUM(CAST(Revenue AS REAL)) FROM transactions), 1)
                                                 AS pct_of_total
        FROM transactions
        GROUP BY Country
        ORDER BY total_revenue DESC
        LIMIT {limit}
    """, conn)
    return df.to_dict(orient="records")


def get_segment_analysis(conn):
    """Agent tool: spend tier and purchase frequency breakdown"""
    tiers = pd.read_sql("""
        SELECT SpendTier,
               COUNT(*)                              AS customers,
               ROUND(AVG(CAST(TotalRevenue AS REAL)), 2) AS avg_revenue,
               ROUND(SUM(CAST(TotalRevenue AS REAL)), 2) AS total_revenue
        FROM segments
        GROUP BY SpendTier
        ORDER BY total_revenue DESC
    """, conn).to_dict(orient="records")

    freq = pd.read_sql("""
        SELECT PurchaseFrequency,
               COUNT(*)                              AS customers,
               ROUND(AVG(CAST(TotalRevenue AS REAL)), 2) AS avg_revenue
        FROM segments
        GROUP BY PurchaseFrequency
        ORDER BY avg_revenue DESC
    """, conn).to_dict(orient="records")

    return {"spend_tiers": tiers, "purchase_frequency": freq}


def get_top_products(conn, limit=8):
    """Agent tool: top products by units sold and revenue"""
    df = pd.read_sql(f"""
        SELECT Description                           AS product,
               SUM(CAST(Quantity AS INTEGER))        AS units_sold,
               ROUND(SUM(CAST(Revenue AS REAL)), 2)  AS revenue,
               COUNT(DISTINCT CustomerID)            AS unique_buyers
        FROM transactions
        GROUP BY Description
        ORDER BY units_sold DESC
        LIMIT {limit}
    """, conn)
    return df.to_dict(orient="records")


def get_customer_deep_dive(conn, country=None, spend_tier=None):
    """Agent tool: drill into a specific country or spend tier"""
    filters = []
    if country:
        filters.append(f"t.Country = '{country}'")
    if spend_tier:
        filters.append(f"t.SpendTier = '{spend_tier}'")
    where = ("WHERE " + " AND ".join(filters)) if filters else ""

    df = pd.read_sql(f"""
        SELECT t.CustomerID,
               t.Country,
               t.SpendTier,
               COUNT(DISTINCT t.InvoiceNo)           AS orders,
               ROUND(SUM(CAST(t.Revenue AS REAL)), 2) AS total_spent,
               s.PurchaseFrequency,
               s.TopProduct
        FROM transactions t
        LEFT JOIN segments s ON t.CustomerID = s.CustomerID
        {where}
        GROUP BY t.CustomerID
        ORDER BY total_spent DESC
        LIMIT 10
    """, conn)
    return df.to_dict(orient="records")


# ── TOOL REGISTRY ─────────────────────────────────────────────────────────────
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "get_revenue_by_country",
            "description": "Get revenue breakdown by country. Use this first to spot geographic concentration or anomalies.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Number of countries to return. Default 10.",
                        "default": 10
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_segment_analysis",
            "description": "Get customer segmentation by spend tier (High/Mid/Low) and purchase frequency (Frequent/Regular/One-time).",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_top_products",
            "description": "Get top products by units sold and revenue. Use this to spot product concentration or unusual bestsellers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": "integer",
                        "description": "Number of products to return. Default 8.",
                        "default": 8
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_customer_deep_dive",
            "description": "Drill into customers for a specific country or spend tier. Use this after spotting something unusual to investigate further.",
            "parameters": {
                "type": "object",
                "properties": {
                    "country": {
                        "type": "string",
                        "description": "Filter by country name e.g. 'United Kingdom'"
                    },
                    "spend_tier": {
                        "type": "string",
                        "description": "Filter by spend tier: 'High', 'Mid', or 'Low'",
                        "enum": ["High", "Mid", "Low"]
                    }
                },
                "required": []
            }
        }
    }
]


# ── TOOL DISPATCHER ───────────────────────────────────────────────────────────
def run_tool(tool_name, tool_args, conn):
    print(f"  [tool] {tool_name}({tool_args})")
    if tool_name == "get_revenue_by_country":
        return get_revenue_by_country(conn, **tool_args)
    elif tool_name == "get_segment_analysis":
        return get_segment_analysis(conn)
    elif tool_name == "get_top_products":
        return get_top_products(conn, **tool_args)
    elif tool_name == "get_customer_deep_dive":
        return get_customer_deep_dive(conn, **tool_args)
    else:
        return {"error": f"Unknown tool: {tool_name}"}


# ── AGENT LOOP ────────────────────────────────────────────────────────────────
def run_agent(user_goal="Analyze our customer data and find anything unusual. Dig deeper into anything that stands out."):
    print(f"\n[agent] Starting with goal: {user_goal}")

    conn     = load_data()
    messages = [
        {
            "role": "system",
            "content": (
                "You are a senior consumer insights analyst. "
                "You have access to tools that run SQL queries on retail customer data. "
                "Your job is to investigate the data by calling tools, "
                "spotting anomalies or opportunities, digging deeper where needed, "
                "and then writing a concise executive report. "
                "Always start broad, then drill down into anything unusual. "
                "Call at least 2 tools before writing your final report. "
                "When you have enough data, write your report directly without calling more tools."
            )
        },
        {
            "role": "user",
            "content": user_goal
        }
    ]

    tool_calls_log = []
    max_iterations = 8
    iteration      = 0

    while iteration < max_iterations:
        iteration += 1
        print(f"\n[agent] Iteration {iteration} — calling GPT...")

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            tools=TOOL_DEFINITIONS,
            tool_choice="auto",
            max_tokens=1000,
            temperature=0.3
        )

        msg = response.choices[0].message

        # Agent is done — it wrote its final report
        if msg.tool_calls is None:
            print(f"[agent] Done after {iteration} iterations and {len(tool_calls_log)} tool calls")
            conn.close()
            return {
                "status":          "success",
                "goal":            user_goal,
                "iterations":      iteration,
                "tools_called":    tool_calls_log,
                "agent_report":    msg.content
            }

        # Agent wants to call tools
        messages.append(msg)

        for tool_call in msg.tool_calls:
            tool_name = tool_call.function.name
            tool_args = json.loads(tool_call.function.arguments or "{}")

            result = run_tool(tool_name, tool_args, conn)
            tool_calls_log.append({"tool": tool_name, "args": tool_args})

            messages.append({
                "role":         "tool",
                "tool_call_id": tool_call.id,
                "content":      json.dumps(result)
            })

    conn.close()
    return {"status": "error", "message": "Agent exceeded max iterations"}


# ── SAVE AGENT REPORT TO SHEETS ───────────────────────────────────────────────
def save_agent_report(result):
    try:
        gc = get_gspread_client()
        sh = gc.open_by_key(INSIGHTS_SHEET_ID)
        ws = sh.sheet1

        if not ws.get_all_values():
            ws.append_row([
                "Timestamp", "Type", "Tools Called",
                "Iterations", "Agent Report"
            ])

        ws.append_row([
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            "AGENT",
            ", ".join([t["tool"] for t in result.get("tools_called", [])]),
            result.get("iterations", 0),
            result.get("agent_report", "")
        ])
        print("[agent] Report saved to insights_output sheet")
    except Exception as e:
        print(f"[agent] Could not save to sheet: {e}")


# ── FLASK ROUTE (called by n8n) ───────────────────────────────────────────────
@agent_bp.route("/agent", methods=["GET", "POST"])
def agent_endpoint():
    print("\n=== /agent called ===")
    try:
        result = run_agent()
        save_agent_report(result)
        return jsonify(result)
    except Exception as e:
        print(f"[agent] ERROR: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500