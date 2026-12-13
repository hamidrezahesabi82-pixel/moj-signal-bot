
import os
import logging
import requests
import pandas as pd

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
INS_CODE = "67141987086032267"

BASE_URL = "https://cdn.tsetmc.com/api"
HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

logging.basicConfig(level=logging.INFO)
last_alert = None


def get_json(url):
    response = requests.get(
        url, headers=HEADERS, timeout=20
    )
    response.raise_for_status()
    return response.json()


def get_market_data():
    url = f"{BASE_URL}/ClosingPrice/GetClosingPriceInfo/{INS_CODE}"
    data = get_json(url)["closingPriceInfo"]

    return {
        "last": float(data["pDrCotVal"]),
        "close": float(data["pClosing"]),
        "yesterday": float(data["priceYesterday"]),
        "volume": int(data["qTotTran5J"]),
    }


def get_history():
    url = (
        f"{BASE_URL}/ClosingPrice/"
        f"GetClosingPriceDailyList/{INS_CODE}/100"
    )
    data = get_json(url)["closingPriceDaily"]

    df = pd.DataFrame(data)

    if "pClosing" not in df.columns:
        raise ValueError("Closing price data unavailable")

    df["close"] = pd.to_numeric(
        df["pClosing"], errors="coerce"
    )
    df = df.dropna(subset=["close"])

    return df.sort_values("dEven").reset_index(drop=True)


def analyze():
    market = get_market_data()
    df = get_history()

    if len(df) < 50:
        raise ValueError("Not enough historical data")

    prices = df["close"].astype(float)

    ema20 = prices.ewm(span=20, adjust=False).mean()
    ema50 = prices.ewm(span=50, adjust=False).mean()

    delta = prices.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(
        alpha=1/14, adjust=False
    ).mean()
    avg_loss = loss.ewm(
        alpha=1/14, adjust=False
    ).mean()

    rs = avg_gain / avg_loss.replace(0, float("nan"))
    rsi = 100 - (100 / (1 + rs))
    current_rsi = float(rsi.iloc[-1])

    current_price = market["last"]
    e20 = float(ema20.iloc[-1])
    e50 = float(ema50.iloc[-1])

    if current_price > e20 and e20 > e50 and current_rsi < 75:
        signal = "نگهداری"
        reason = "روند میان‌مدت هنوز مثبت است."

    elif current_price < e20 and e20 < e50:
        signal = "فروش / بررسی خروج"
        reason = "روند نزولی تأیید اولیه گرفته است."

    elif current_rsi < 35 and current_price > e50:
        signal = "بررسی خرید"
        reason = "RSI در محدوده پایین قرار دارد."

    else:
        signal = "صبر"
        reason = "شرایط ورود یا خروج هنوز روشن نیست."

    return {
        "market": market,
        "ema20": e20,
        "ema50": e50,
        "rsi": current_rsi,
        "signal": signal,
        "reason": reason,
    }


def format_analysis():
    result = analyze()
    market = result["market"]

    return (
        "📊 تحلیل صندوق موج فیروزه\n\n"
        f"آخرین قیمت: {market['last']:,.0f} ریال\n"
        f"قیمت پایانی: {market['close']:,.0f} ریال\n"
        f"حجم معاملات: {market['volume']:,}\n\n"
        f"EMA 20: {result['ema20']:,.0f}\n"
        f"EMA 50: {result['ema50']:,.0f}\n"
        f"RSI 14: {result['rsi']:.1f}\n\n"
        f"📍 وضعیت: {result['signal']}\n"
        f"دلیل: {result['reason']}\n\n"
        "⚠️ این خروجی آزمایشی است و توصیه قطعی معامله نیست."
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام! ربات تحلیل موج آماده است.\n\n"
        "/price - قیمت\n"
        "/analyze - تحلیل تکنیکال\n"
        "/signal - وضعیت سیگنال"
    )


async def price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        market = get_market_data()
        await update.message.reply_text(
            f"قیمت آخر: {market['last']:,.0f} ریال\n"
            f"قیمت پایانی: {market['close']:,.0f} ریال\n"
            f"حجم: {market['volume']:,}"
        )
    except Exception as error:
        logging.exception("Price error")
        await update.message.reply_text(
            "دریافت قیمت ناموفق بود. لطفاً بعداً امتحان کن."
        )


async def analysis(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        await update.message.reply_text(format_analysis())
    except Exception:
        logging.exception("Analysis error")
        await update.message.reply_text(
            "دریافت داده یا تحلیل ناموفق بود."
        )


async def signal(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        result = analyze()
        await update.message.reply_text(
            f"سیگنال موج: {result['signal']}\n"
            f"دلیل: {result['reason']}\n"
            "این سیگنال آزمایشی است."
        )
    except Exception:
        logging.exception("Signal error")
        await update.message.reply_text(
            "فعلاً امکان محاسبه سیگنال وجود ندارد."
        )


async def monitor(context: ContextTypes.DEFAULT_TYPE):
    global last_alert

    try:
        result = analyze()
        current_signal = result["signal"]

        if current_signal != last_alert:
            chat_id = os.getenv("TELEGRAM_CHAT_ID")

            if chat_id:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=(
                        "🔔 تغییر وضعیت صندوق موج\n\n"
                        f"وضعیت جدید: {current_signal}\n"
                        f"دلیل: {result['reason']}"
                    ),
                )

            last_alert = current_signal

    except Exception:
        logging.exception("Monitoring error")


def main():
    if not TOKEN:
        raise ValueError("TELEGRAM_BOT_TOKEN is missing")

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("price", price))
    app.add_handler(CommandHandler("analyze", analysis))
    app.add_handler(CommandHandler("signal", signal))

    if app.job_queue:
        app.job_queue.run_repeating(
            monitor, interval=300, first=30
        )

    app.run_polling()


if __name__ == "__main__":
    main()

