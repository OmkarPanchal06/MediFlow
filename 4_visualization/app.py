"""
MediFlow Global — Professional Intelligence Dashboard v2.2
========================================================
High-fidelity clinical analytics with real-time AI risk prediction.
Features Glassmorphism UI and Predictive Intelligence Gauge.
"""

import sys
from pathlib import Path
from typing import Dict, Any

import dash
import dash_bootstrap_components as dbc
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import dcc, html, dash_table, Input, Output, State

# Correctly import from core.config
sys.path.append(str(Path(__file__).parent.parent))
import core.config as config

# Import prediction logic (can also use API call via requests, but direct load is faster for demo)
try:
    from 8_api_layer.api import get_model
except ImportError:
    # Fallback if imports are tricky in dash context
    def get_model(): return None

# ─── Configuration & Data ─────────────────────────────────────────────────────

def load_result(name: str) -> pd.DataFrame:
    path = Path(config.get_path("results")) / f"{name}.csv"
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)

df_kpi = load_result("overall_kpis")
df_dept = load_result("readmission_by_department")
df_ses = load_result("ses_disparity_analysis")
df_age = load_result("readmission_by_age_group")
df_proc = load_result("high_risk_procedures")

# ─── App Initialization ───────────────────────────────────────────────────────

app = dash.Dash(
    __name__,
    title="MediFlow Global Intelligence",
    external_stylesheets=[dbc.themes.SLATE, dbc.icons.BOOTSTRAP],
    meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}]
)

# ─── UI Components ────────────────────────────────────────────────────────────

def create_glass_card(title: str, content: Any, icon: str = None, color: str = "#00d1ff"):
    return dbc.Card([
        dbc.CardHeader([
            html.I(className=f"bi bi-{icon} me-2") if icon else None,
            html.Span(title, className="fw-bold")
        ], className="border-0 bg-transparent text-uppercase small", style={"letterSpacing": "1px", "color": "#94a3b8"}),
        dbc.CardBody(content)
    ], style={
        "backgroundColor": "rgba(30, 41, 59, 0.7)",
        "backdropFilter": "blur(12px)",
        "border": f"1px solid {color}22",
        "borderRadius": "12px",
        "boxShadow": "0 8px 32px 0 rgba(0, 0, 0, 0.3)"
    }, className="mb-4 h-100")

# ─── Dashboard Layout ────────────────────────────────────────────────────────

app.layout = dbc.Container([
    # Header
    dbc.Row([
        dbc.Col([
            html.Div([
                html.Span("Clinical AI Enabled", className="badge bg-info mb-2 px-3 py-2 rounded-pill"),
                html.H1("MediFlow Global Intelligence", className="display-4 mb-0", style={"color": "#00d1ff", "fontWeight": "800"}),
                html.P("Predictive readmission platform for enterprise health systems | v2.2-Pro", className="text-secondary mb-4")
            ], className="pt-5 pb-3 py-4")
        ])
    ]),

    # Tab System
    dbc.Tabs([
        # Tab 1: Population Health (Existing)
        dbc.Tab(label="Global Health KPIs", children=[
            dbc.Row([
                dbc.Col(create_glass_card("Total Population", html.H2(f"{df_kpi['total_patients'].iloc[0]:,}" if not df_kpi.empty else "0", className="mb-0 text-white"), "people"), md=3),
                dbc.Col(create_glass_card("Avg Readmission", html.H2(f"{df_kpi['readmission_rate_pct'].iloc[0]:.1f}%" if not df_kpi.empty else "0%", className="mb-0", style={"color": "#ff4d4d"}), "activity"), md=3),
                dbc.Col(create_glass_card("Mean LOS", html.H2(f"{df_kpi['avg_los_days'].iloc[0]:.1f} Days" if not df_kpi.empty else "0", className="mb-0", style={"color": "#10b981"}), "clock"), md=3),
                dbc.Col(create_glass_card("Data Freshness", html.H2("24h SLA", className="mb-0 text-info"), "check-circle"), md=3),
            ], className="mt-4"),

            dbc.Row([
                dbc.Col(create_glass_card("Departmental Performance", dcc.Graph(
                    figure=px.bar(df_dept, x='department', y='readmission_rate_pct', color='readmission_rate_pct', template="plotly_dark")
                )), lg=8),
                dbc.Col(create_glass_card("SES Tier Mix", dcc.Graph(
                    figure=px.pie(df_ses, values='patient_count', names='ses_tier', hole=0.5, template="plotly_dark")
                )), lg=4),
            ]),
        ]),

        # Tab 2: Predictive Intelligence (NEW)
        dbc.Tab(label="Risk Prediction Engine", children=[
            dbc.Row([
                # Inputs
                dbc.Col([
                  create_glass_card("Clinical Parameters", [
                    html.Label("Patient Age", className="text-muted small"),
                    dcc.Slider(18, 95, 1, value=65, id='pred-age', marks={18:'18', 45:'45', 65:'65', 95:'95'}, className="mb-4"),
                    
                    html.Label("Admission Department", className="text-muted small"),
                    dcc.Dropdown(config.VALID_DEPARTMENTS, value="Cardiology", id='pred-dept', className="mb-4 text-dark"),
                    
                    html.Label("Projected Length of Stay (Days)", className="text-muted small"),
                    dcc.Slider(1, 30, 1, value=5, id='pred-los', marks={1:'1', 7:'7', 15:'15', 30:'30'}, className="mb-4"),

                    html.Label("Socioeconomic Index (SES)", className="text-muted small"),
                    dcc.Slider(0, 1, 0.1, value=0.6, id='pred-ses', className="mb-4"),

                    dbc.Button([html.I(className="bi bi-cpu me-2"), "Recalculate Risk"], 
                               id="btn-predict", color="info", className="w-100 mt-2 py-3 fw-bold")
                  ], "sliders")
                ], lg=4, className="mt-4"),

                # Output
                dbc.Col([
                    create_glass_card("AI Readmission Risk Assessment", [
                        dcc.Graph(id='risk-gauge', config={'displayModeBar': False}),
                        html.Div(id='risk-explanation', className="text-center mt-3 p-3 rounded", style={"backgroundColor": "rgba(15, 23, 42, 0.5)"})
                    ], "shield-check")
                ], lg=8, className="mt-4")
            ])
        ])
    ])

], fluid=True, style={"backgroundColor": "#0f172a", "minHeight": "100vh", "color": "#f8fafc"})

# ─── Callbacks ────────────────────────────────────────────────────────────────

@app.callback(
    [Output('risk-gauge', 'figure'),
     Output('risk-explanation', 'children')],
    [Input('btn-predict', 'n_clicks')],
    [State('pred-age', 'value'),
     State('pred-dept', 'value'),
     State('pred-los', 'value'),
     State('pred-ses', 'value')]
)
def update_prediction(n_clicks, age, dept, los, ses):
    model_pack = get_model()
    
    if not model_pack:
        # Static demo if model not trained
        prob = 0.15 
        explanation = "AI Model not discovered. Displaying static threshold."
    else:
        # Real-time inference
        X_df = pd.DataFrame([{
            "age": age,
            "gender": "M",
            "department": dept,
            "length_of_stay": los,
            "socioeconomic_status_index": ses
        }])
        
        # Encode
        for col, le in model_pack["encoders"].items():
            X_df[col] = X_df[col].apply(lambda x: le.transform([x])[0] if x in le.classes_ else 0)
        
        prob = model_pack["model"].predict_proba(X_df[model_pack["features"]])[0, 1]
        
        risk_tier = "LOW"
        color = "#10b981"
        if prob > 0.6: 
            risk_tier = "HIGH"
            color = "#ef4444"
        elif prob > 0.3:
            risk_tier = "MEDIUM"
            color = "#f59e0b"
            
        explanation = [
            html.H4(f"{risk_tier} RISK CATEGORY", style={"color": color, "fontWeight": "700"}),
            html.P(f"Based on clinical parameters, this patient has a {prob*100:.1f}% probability of 30-day readmission.", className="mb-0")
        ]

    # Create Gauge
    fig = go.Figure(go.Indicator(
        mode = "gauge+number",
        value = prob * 100,
        domain = {'x': [0, 1], 'y': [0, 1]},
        title = {'text': "Readmission Risk Score (%)", 'font': {'size': 24, 'color': '#00d1ff'}},
        gauge = {
            'axis': {'range': [0, 100], 'tickwidth': 1, 'tickcolor': "white"},
            'bar': {'color': "#00d1ff"},
            'bgcolor': "rgba(0,0,0,0)",
            'borderwidth': 2,
            'bordercolor': "#334155",
            'steps': [
                {'range': [0, 30], 'color': 'rgba(16, 185, 129, 0.2)'},
                {'range': [30, 60], 'color': 'rgba(245, 158, 11, 0.2)'},
                {'range': [60, 100], 'color': 'rgba(239, 68, 68, 0.2)'}
            ],
            'threshold': {
                'line': {'color': "red", 'width': 4},
                'thickness': 0.75,
                'value': 90
            }
        }
    ))
    fig.update_layout(paper_bgcolor='rgba(0,0,0,0)', font={'color': "white", 'family': "Inter"})
    return fig, explanation

if __name__ == "__main__":
    app.run_server(debug=False, port=8050)
