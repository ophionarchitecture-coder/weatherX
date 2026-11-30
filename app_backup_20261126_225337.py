# --------------------------------------------------------------------
# LEGACY SNAPSHOT — not the current app. Kept for reference.
# Fixed for Python 3 syntax + Open-Meteo field name so it at least runs.
# NOTE: unlike the main app, this draft silently falls back to invented
# weather values when live data fails; prefer app.py. Run: streamlit run app.py
# --------------------------------------------------------------------
import streamlit as st
import datetime
import requests

# --- 1. CORE SYNOP ENCODER ENGINE ---
def encode_synop(station_id, temp_c, dew_point_c, wind_dir_deg, wind_speed_kt):
    try:
        now = datetime.datetime.utcnow()
        YYGGiw = f"{now.day:02d}{now.hour:02d}4" # 4 = wind speed in knots
        IIiii = str(station_id).zfill(5)
        
        # Wind Group
        dd = f"{int(round(wind_dir_deg / 10)):02d}" if wind_dir_deg > 0 else "00"
        ff = f"{int(round(wind_speed_kt)):02d}"
        Nddff = f"0{dd}{ff}"
        
        # Air Temp Group (1snTTT)
        sn_t = "1" if temp_c < 0 else "0"
        TTT = f"{int(abs(round(temp_c * 10))):03d}"
        group_1 = f"1{sn_t}{TTT}"
        
        # Dew Point Group (2snTdTdTd)
        sn_dp = "1" if dew_point_c < 0 else "0"
        TdTdTd = f"{int(abs(round(dew_point_c * 10))):03d}"
        group_2 = f"2{sn_dp}{TdTdTd}"
        
        return f"AAXX {YYGGiw} {IIiii} {Nddff} {group_1} {group_2}"
    except Exception as e:
        return f"Encoding Error: {str(e)}"

# --- 2. LIVE DATA FETCHING ENGINE ---
def fetch_live_weather(lat, lon):
    """Fetches real-time parameters from Open-Meteo API"""
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        # Requesting current surface temperature, relative humidity, dewpoint, and wind parameters
        "current": ["temperature_2m", "relative_humidity_2m", "dew_point_2m", "wind_speed_10m", "wind_direction_10m"],
        "timezone": "auto"
    }
    try:
        response = requests.get(url, params=params)
        if response.status_code == 200:
            return response.json().get("current", {})
    except Exception:
        pass
    return None

# --- 3. STREAMLIT APP CONFIG & INTERFACE ---
st.set_page_config(page_title="AgriMeteo Pro & Live Encoder", layout="wide", page_icon="🌤️")

st.title("🌤️ Automated Weather Intelligence Platform")
st.write("Live data sourced directly from open telemetry matrices, instantly translated across user roles.")

# Preset real global locations linked to arbitrary virtual WMO station numbers
CITIES = {
    "Lagos, Nigeria": {"lat": 6.5244, "lon": 3.3792, "wmo": 65201},
    "London, UK": {"lat": 51.5074, "lon": -0.1278, "wmo": 3772},
    "New York, USA": {"lat": 40.7128, "lon": -74.0060, "wmo": 74486},
    "Tokyo, Japan": {"lat": 35.6764, "lon": 139.6500, "wmo": 47662},
    "Nairobi, Kenya": {"lat": -1.2921, "lon": 36.8219, "wmo": 63740}
}

# --- CHOOSE REAL CITY ---
st.subheader("📡 Live Feed Connection")
selected_city = st.selectbox("Select a target region to establish a live feed connection:", list(CITIES.keys()))

city_meta = CITIES[selected_city]
wmo_station_id = city_meta["wmo"]

# --- FETCH REAL METRICS ---
live_data = fetch_live_weather(city_meta["lat"], city_meta["lon"])

if live_data:
    # Safely convert Open-Meteo km/h wind metrics to standard knots (Divide km/h by 1.852)
    wind_knots = round(live_data.get("wind_speed_10m", 0) / 1.852, 1)
    
    # Establish local state values from the actual live payload
    current_temp = live_data.get("temperature_2m", 20.0)
    current_dp = live_data.get("dew_point_2m", 12.0)
    current_wind_speed = int(round(wind_knots))
    current_wind_dir = live_data.get("wind_direction_10m", 0)
    current_humidity = live_data.get("relative_humidity_2m", 60)
    
    st.success(f" Connected successfully to live matrices for {selected_city}!")
else:
    st.error("Failed to intercept live telemetry stream. Defaulting to fallback parameters.")
    current_temp, current_dp, current_wind_speed, current_wind_dir, current_humidity = 15.0, 8.0, 10, 180, 50

# --- SIDEBAR INTERFACE OVERRIDE ---
st.sidebar.header("🌍 Live Telemetry Overrides")
st.sidebar.write("The current data is derived live. You can override values manually if needed:")

station = st.sidebar.number_input("WMO Station ID", value=wmo_station_id)
temp = st.sidebar.slider("Air Temperature (°C)", -30.0, 50.0, float(current_temp), step=0.1)
dew_point = st.sidebar.slider("Dew Point (°C)", -40.0, 40.0, float(current_dp), step=0.1)
wind_speed = st.sidebar.slider("Wind Speed (knots)", 0, 120, int(current_wind_speed))
wind_dir = st.sidebar.slider("Wind Direction (°)", 0, 360, int(current_wind_dir), step=5)
humidity = st.sidebar.slider("Humidity (%)", 0, 100, int(current_humidity))

# --- APP MULTI-PERSONA INTERFACES ---
tab1, tab2, tab3 = st.tabs(["🌾 Farmer Mode", "🏠 Everyday User", "🧪 Meteorologist Workspace"])

# 1. FARMER MODE
with tab1:
    st.header(f"Precision Agriculture Metrics — {selected_city}")
    col1, col2 = st.columns(2)
    with col1:
        st.metric("Soil/Air Moisture Content", f"{humidity}%")
        if humidity < 40:
            st.warning("⚠️ Critical Alert: Soil levels are parched. Irrigation activation recommended.")
        elif 40 <= humidity <= 75:
            st.success("✅ Optimal soil moisture range maintained for root system absorption.")
        else:
            st.info("ℹ️ Saturated soil matrix detected. Pause supplementary irrigation systems.")
    with col2:
        st.metric("Thermal Frost Risk", f"{temp}°C")
        if temp <= 2.0:
            st.error("🚨 Severe Frost Warning: Ambient temperature critical for crops. Deploy protection frameworks.")
        else:
            st.success("✅ Safe thermal zone. No immediate freezing hazards flagged.")

# 2. EVERYDAY USER MODE
with tab2:
    st.header("Simple English Weather Insight")
    wind_desc = "calm breeze" if wind_speed < 10 else "strong blustery winds"
    feel = "crisp and cold" if temp < 12 else "comfortably warm" if temp < 28 else "intensely hot"
    
    st.info(
        f"Right now in **{selected_city}** (Station {station}), the weather conditions feel **{feel}** at **{temp}°C**. "
        f"There are **{wind_desc}** traveling at **{wind_speed} knots** from a direction of **{wind_dir}°**. "
        f"Relative humidity is sitting at **{humidity}%**."
    )

# 3. METEOROLOGIST WORKSPACE
with tab3:
    st.header("WMO Alphanumeric Telemetry Stream")
    st.markdown("### 🛰️ Real-Time Encoded SYNOP Transmissions")
    
    # Process dynamically fetched values directly through Option B encoder
    generated_code = encode_synop(station, temp, dew_point, wind_dir, wind_speed)
    st.code(generated_code, language="plaintext")
    
    st.markdown("#### Code Sequence Structural Analysis")
    st.markdown(f"""
    * **AAXX**: Standard WMO identifier flag for a land-based surface weather report.
    * **{station}**: Unique international index coordinate representing the observation station block.
    * **1{ '1' if temp < 0 else '0'}{int(abs(round(temp * 10))):03d}**: Core temperature chunk displaying positive/negative status flags.
    """)
