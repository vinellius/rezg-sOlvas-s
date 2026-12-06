import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

st.set_page_config(layout="wide")

css = (Path(__file__).parent / "assets" / "styles.css").read_text(encoding="utf-8")

st.markdown(
    f"""<style>
{css}
</style>

<div class="brand-label">FaileD - a preventative detector</div>""",
    unsafe_allow_html=True,
)

with st.container(border=True, key="image-gallery"):
    for row in range(2):
        image_columns = st.columns(3)

        for column_index, column in enumerate(image_columns):
            image_index = row * 3 + column_index
            small_image = "assets/on.png" if image_index == 5 else "assets/iksz.png"

            with column:
                with st.container(key=f"gallery-big-{image_index}"):
                    st.image("assets/fan1.png", width="stretch")

                with st.container(key=f"gallery-small-{image_index}"):
                    st.image(small_image, width="stretch")

st.markdown('<h2 class="chart-heading">BMI160 Dashboard</h2>', unsafe_allow_html=True)

AXES = ["X", "Y", "Z"]
LIVE_SECONDS = 10
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
BASELINE_DATE = "2026-12-06"
ALARM_SIGMAS = 3
PACKET_TIMEOUT_SECONDS = 3
CONSTANT_SIGNAL_SECONDS = 5
SATURATION_LIMIT_G = 1.99


def line_chart(frame, y_title):
    data = frame.rename_axis("time").reset_index().melt("time", var_name="axis", value_name="value")
    chart = (
        alt.Chart(data)
        .mark_line(point=len(frame) <= 30)  
        .encode(
            x=alt.X("time:T", title=None, axis=alt.Axis(format="%H:%M:%S")),
            y=alt.Y("value:Q", title=y_title),
            color=alt.Color("axis:N", title="Axis"),
        )
    )
    st.altair_chart(chart, width="stretch")


def detect_sensor_errors(raw, now_timestamp):
    if raw.empty:
        return ["Nem érkezik adatcsomag a szenzortól."]

    ordered = raw.sort_values("t")
    values = ordered[["ax", "ay", "az"]].astype(float)
    errors = []

    if now_timestamp - ordered["t"].iloc[-1] > PACKET_TIMEOUT_SECONDS:
        errors.append(
            f"Nem érkezett új adatcsomag {PACKET_TIMEOUT_SECONDS} másodperce."
        )

    lsb = values * 16384
    latest = lsb.iloc[-1]
    if latest.eq(0).all() or latest.eq(-1).all():
        errors.append("A BMI160 nem válaszol (érvénytelen, állandó tengelyérték).")

    recent = ordered.loc[ordered["t"] >= now_timestamp - CONSTANT_SIGNAL_SECONDS]
    recent_values = recent[["ax", "ay", "az"]].astype(float)
    if (
        len(recent_values) >= 2
        and recent["t"].iloc[-1] - recent["t"].iloc[0] >= CONSTANT_SIGNAL_SECONDS - 0.5
        and recent_values.nunique().eq(1).all()
    ):
        errors.append(
            f"Mindhárom tengely változatlan legalább {CONSTANT_SIGNAL_SECONDS} másodperce."
        )

    saturated = values.abs().ge(SATURATION_LIMIT_G).any()
    if saturated.any():
        axes = ", ".join(axis.upper() for axis in values.columns[saturated])
        errors.append(
            f"Mérési tartomány telítődik: {axes} tengely elérte a ±{SATURATION_LIMIT_G:.2f} g határt."
        )

    intervals = ordered["t"].diff().dropna()
    typical_interval = intervals[intervals > 0].median()
    if pd.notna(typical_interval):
        gap_limit = max(0.1, typical_interval * 5)
        if intervals.gt(gap_limit).any():
            errors.append(
                f"Hiányzó adatcsomag: {intervals.max():.2f} mp-es mintaköz észlelhető."
            )

    return errors


@st.fragment(run_every=1)
def show_live_readings():
    db_path = Path(__file__).parent / "readings.db"
    if not db_path.exists():
        st.error("Szenzorhiba: nincs adatbázis/adatfolyam.")
        return

    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        with closing(sqlite3.connect(db_path, timeout=5)) as connection:
            df = pd.read_sql_query(
                """
                SELECT timestamp, ax, ay, az, vx, vy, vz
                FROM readings
                WHERE timestamp >= ? AND timestamp < ? AND vx + vy + vz > 0
                ORDER BY timestamp
                """,
                connection,
                params=(
                    today.strftime(TIME_FORMAT),
                    (today + timedelta(days=1)).strftime(TIME_FORMAT),
                ),
            )
            baseline = pd.read_sql_query(
                """
                SELECT ax, ay, az
                FROM readings
                WHERE timestamp >= ? AND timestamp < ? AND vx + vy + vz > 0
                """,
                connection,
                params=(
                    f"{BASELINE_DATE} 00:00:00",
                    (
                        datetime.strptime(BASELINE_DATE, "%Y-%m-%d") + timedelta(days=1)
                    ).strftime(TIME_FORMAT),
                ),
            )
            raw = pd.read_sql_query(
                "SELECT t, ax, ay, az FROM samples WHERE t >= ? ORDER BY t",
                connection,
                params=(now.timestamp() - LIVE_SECONDS,),
            )
    except (sqlite3.Error, pd.errors.DatabaseError):
        st.info("The database has no vibration data yet. Start udpLogger.py.")
        return

    # rezgés mg-ban
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    valid_readings = df.dropna(subset=["timestamp", "ax", "ay", "az", "vx", "vy", "vz"])
    axis_readings = (
        valid_readings.set_index("timestamp")[["ax", "ay", "az"]]
        .astype(float)
        .sort_index()
    )
    vibration = valid_readings.set_index("timestamp")[["vx", "vy", "vz"]].astype(float) * 1000
    vibration.columns = AXES
    sensor_errors = detect_sensor_errors(raw, now.timestamp())
    for error in sensor_errors:
        st.error(f"Szenzorhiba: {error}")

    fan_level_one = st.toggle(
        "Ventilátor 1-es fokozaton üzemel",
        value=False,
        key="fan_level_one",
        help="Kapcsold be a referenciaalapú riasztás engedélyezéséhez.",
    )

    if not fan_level_one:
        st.info("A riasztás ki van kapcsolva, mert a ventilátor kikapcsolt állapotúként van megadva.")
    elif sensor_errors:
        st.info("A rezgésriasztás szenzorhiba miatt most nem értékelhető.")
    elif len(baseline) < 2:
        st.warning(f"Alarm baseline unavailable: need valid readings from {BASELINE_DATE}.")
    elif not axis_readings.empty:
        baseline_mean = baseline[["ax", "ay", "az"]].mean()
        baseline_std = baseline[["ax", "ay", "az"]].std(ddof=0)
        limits = baseline_std * ALARM_SIGMAS
        outside = axis_readings.sub(baseline_mean).abs().gt(limits)
        alarm_rows = outside.any(axis=1)

        if alarm_rows.any():
            alarm_time = alarm_rows[alarm_rows].index[-1]
            alarm_axes = outside.loc[alarm_time]
            alarm_details = ", ".join(
                f"{axis.upper()}={axis_readings.loc[alarm_time, axis]:.4f} g "
                f"(reference {baseline_mean[axis]:.4f} ± {limits[axis]:.4f} g)"
                for axis in ("ax", "ay", "az")
                if alarm_axes[axis]
            )
            st.error(
                f"VIBRATION ALARM: measurement outside the {ALARM_SIGMAS}σ "
                f"baseline from {BASELINE_DATE} at {alarm_time:%H:%M:%S}. "
                f"{alarm_details}"
            )
        else:
            st.success(
                f"All readings today are within ±{ALARM_SIGMAS}σ of the "
                f"{BASELINE_DATE} baseline."
            )

    lsb = raw[["ax", "ay", "az"]].astype(float) * 16384
    invalid_sample = lsb.eq(0).all(axis=1) | lsb.eq(-1).all(axis=1)
    raw = raw[~invalid_sample]

    # élő jel mg-ban, a gravitáció (átlag) levonásával
    wave = raw[["ax", "ay", "az"]].astype(float) * 1000
    wave -= wave.mean()
    wave.columns = AXES

    left, middle, right = st.columns(3)
    left.metric("Readings today (1-second)", len(df))
    if len(raw) < 2:
        middle.metric("Vibration now (RMS)", "no signal")
        right.metric("Measured sample rate", "no signal")
    else:
        rms = (wave ** 2).sum(axis=1).mean() ** 0.5
        rate = (len(raw) - 1) / max(raw["t"].iloc[-1] - raw["t"].iloc[0], 0.001)
        middle.metric("Vibration now (RMS)", f"{rms:.1f} mg")
        right.metric("Measured sample rate", f"{rate:.0f} Hz")

    st.subheader(f"Live signal (last {LIVE_SECONDS} seconds, gravity removed)")
    if raw.empty:
        st.caption("No valid samples. Check the sensor and that udpLogger.py is running.")
    else:
        local_zone = now.astimezone().tzinfo
        wave.index = (
            pd.to_datetime(raw["t"], unit="s", utc=True).dt.tz_convert(local_zone).dt.tz_localize(None)
        )
        line_chart(wave, "Acceleration (mg)")

    chart_windows = [
        ("Vibration, last minute (1-second RMS)", pd.Timedelta(minutes=1), "1s"),
        ("Vibration, last hour (1-minute RMS)", pd.Timedelta(hours=1), "1min"),
        ("Vibration, last day (15-minute RMS)", pd.Timedelta(days=1), "15min"),
    ]
    for title, duration, interval in chart_windows:
        st.subheader(title)
        window_start = pd.Timestamp(now) - duration
        recent = vibration.loc[(vibration.index >= window_start) & (vibration.index <= now)]
        # az RMS értékeket négyzetes középpel átlagoljuk
        chart_data = (recent ** 2).resample(interval, origin=window_start).mean().dropna(how="all") ** 0.5
        if chart_data.empty:
            st.caption("No readings in this time window yet.")
        else:
            line_chart(chart_data, "RMS (mg)")


show_live_readings()
