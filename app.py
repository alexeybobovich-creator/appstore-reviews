import re
import time
from datetime import datetime
from io import BytesIO

import pandas as pd
import requests
import streamlit as st


# ---------- Helpers ----------
def parse_app_store_url(url: str) -> tuple[str, str]:
    """
    Extracts country code and app_id from App Store URL.
    Example: https://apps.apple.com/us/app/.../id503519713
    Returns: (country, app_id)
    """
    url = (url or "").strip()

    m_country = re.search(r"apps\.apple\.com/([a-z]{2})/", url, re.IGNORECASE)
    country = m_country.group(1).lower() if m_country else "us"

    m_id = re.search(r"/id(\d+)", url)
    app_id = m_id.group(1) if m_id else ""

    if not app_id:
        raise ValueError("Не нашёл app_id в ссылке. Убедись, что в URL есть .../id123456789")

    return country, app_id


def fetch_reviews_rss(
    country: str,
    app_id: str,
    max_reviews: int = 2000,
    sleep_s: float = 0.3,
    timeout_s: int = 30,
    progress_cb=None,
    status_cb=None,
) -> pd.DataFrame:
    """
    Pulls reviews from Apple RSS feed (most recent). ~50 items/page.
    """
    out: list[dict] = []
    page = 1
    session = requests.Session()
    headers = {"User-Agent": "Mozilla/5.0"}

    while len(out) < max_reviews:
        url = (
            "https://itunes.apple.com/rss/customerreviews/"
            f"page={page}/id={app_id}/sortby=mostrecent/json?cc={country}"
        )

        r = session.get(url, headers=headers, timeout=timeout_s)
        if r.status_code != 200:
            if status_cb:
                status_cb(f"⚠️ page {page}: HTTP {r.status_code}. Остановился.")
            break

        data = r.json()
        entries = data.get("feed", {}).get("entry", [])
        if not isinstance(entries, list) or not entries:
            break

        added = 0
        for e in entries:
            # Skip non-review entries (often the app "card" entry on first page)
            if "content" not in e or "im:rating" not in e or "author" not in e:
                continue

            out.append(
                {
                    "date": e.get("updated", {}).get("label"),
                    "user_name": e.get("author", {}).get("name", {}).get("label"),
                    "title": e.get("title", {}).get("label"),
                    "review": e.get("content", {}).get("label"),
                    "rating": e.get("im:rating", {}).get("label"),
                    "version": e.get("im:version", {}).get("label"),
                    "id": e.get("id", {}).get("label"),
                }
            )
            added += 1
            if len(out) >= max_reviews:
                break

        if status_cb:
            status_cb(f"✅ page {page}: +{added} (total {len(out)})")

        if added == 0:
            break

        page += 1
        if progress_cb:
            # rough progress, capped at 1.0
            progress_cb(min(1.0, len(out) / max_reviews))
        time.sleep(max(0.0, sleep_s))

    return pd.DataFrame(out)


def df_to_csv_bytes(df: pd.DataFrame) -> bytes:
    # UTF-8 with BOM for Excel friendliness
    return df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")


# ---------- Streamlit UI ----------
st.set_page_config(page_title="App Store Reviews → CSV", layout="wide")
st.title("App Store отзывы → CSV")

with st.sidebar:
    st.header("Настройки")
    url = st.text_input(
        "Ссылка на App Store",
        value="https://apps.apple.com/us/app/zrx-zombies-run/id503519713",
        help="Пример: https://apps.apple.com/us/app/.../id503519713",
    )
    max_reviews = st.number_input("Сколько отзывов собрать", min_value=50, max_value=50000, value=2000, step=50)
    sleep_s = st.slider("Пауза между страницами (сек)", min_value=0.0, max_value=2.0, value=0.25, step=0.05)
    country_override = st.text_input("Переопределить страну (необязательно)", value="", help="Напр. us, ru, gb")
    start = st.button("Собрать отзывы", type="primary")

st.caption("Работает через Apple RSS (без ломания зависимостей Colab/Streamlit).")

if start:
    try:
        country, app_id = parse_app_store_url(url)
        if country_override.strip():
            country = country_override.strip().lower()

        st.info(f"Parsed: country={country}, app_id={app_id}")

        progress = st.progress(0.0)
        status = st.empty()

        df = fetch_reviews_rss(
            country=country,
            app_id=app_id,
            max_reviews=int(max_reviews),
            sleep_s=float(sleep_s),
            progress_cb=progress.progress,
            status_cb=status.write,
        )

        if df.empty:
            st.error(
                "Не удалось получить отзывы. "
                "Попробуй увеличить паузу (0.5–1.0) или сменить страну (us/gb/au/ru)."
            )
        else:
            st.success(f"Готово: {len(df)} отзывов")
            st.dataframe(df, use_container_width=True, height=420)

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"appstore_reviews_{country}_{app_id}_{ts}.csv"
            csv_bytes = df_to_csv_bytes(df)

            st.download_button(
                label="Скачать CSV",
                data=csv_bytes,
                file_name=filename,
                mime="text/csv",
            )

    except Exception as e:
        st.error(f"Ошибка: {e}")
