"""Komut satırı.

    python -m moneyprint backtest --csv veri.csv --symbol BTC_TRY
    python -m moneyprint backtest --fetch 2000           (Binance TR'den veri çeker)
    python -m moneyprint download --symbol BTC_TRY --bars 2000 --out btc.csv
    python -m moneyprint run                            (paper ya da canlı döngü)
"""

from __future__ import annotations

import argparse
import logging

from .backtest import fetch_history, load_csv, run_backtest, save_csv
from .bot import run
from .config import Settings
from .exchange import BinanceTRClient


def _print_summary(engine) -> None:
    s = engine.summary()
    print("\n=== Backtest sonucu ===")
    print(f"Başlangıç sermayesi : {s['baslangic']:,.2f}")
    print(f"Son değer           : {s['son_deger']:,.2f}  ({s['getiri_yuzde']:+.2f}%)")
    print(f"İşlem sayısı        : {s['islem_sayisi']}")
    print(f"Kazanma oranı       : {s['kazanma_orani']:.1f}%")
    print(f"Kenara ayrılan kâr  : {s['kenara_ayrilan_kar']:,.2f}")
    print("Not: Geçmiş performans gelecekte aynı sonucu garanti etmez.")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="moneyprint", description="Binance TR al-sat botu")
    p.add_argument("--env", default=".env", help=".env dosyası")
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("backtest", help="geçmiş veriyle test")
    b.add_argument("--csv", help="CSV dosyası (tek sembol)")
    b.add_argument("--symbol", help="sembol, ör. BTC_TRY (varsayılan: .env SYMBOLS)")
    b.add_argument("--fetch", type=int, default=0, help="Binance TR'den bu kadar mum çek")

    d = sub.add_parser("download", help="geçmiş mumları CSV'ye indir")
    d.add_argument("--symbol", required=True)
    d.add_argument("--bars", type=int, default=2000)
    d.add_argument("--out", required=True)

    r = sub.add_parser("run", help="paper/canlı döngü")
    r.add_argument("--state", help="durum dosyası (varsayılan: bot_state_<mod>.json)")
    r.add_argument("--once", action="store_true", help="tek tur çalış ve çık")

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.from_env(args.env)

    if args.cmd == "backtest":
        symbols = [args.symbol.upper()] if args.symbol else settings.symbols
        if args.csv:
            data = {symbols[0]: load_csv(args.csv)}
        elif args.fetch:
            client = BinanceTRClient()
            data = {s: fetch_history(client, s, settings.interval, args.fetch) for s in symbols}
        else:
            p.error("--csv ya da --fetch vermelisin")
        _print_summary(run_backtest(settings, data))
    elif args.cmd == "download":
        candles = fetch_history(BinanceTRClient(), args.symbol.upper(), settings.interval, args.bars)
        save_csv(args.out, candles)
        print(f"{len(candles)} mum kaydedildi: {args.out}")
    elif args.cmd == "run":
        mode = "live" if settings.is_live else "paper"
        run(settings, state_path=args.state or f"bot_state_{mode}.json", once=args.once)


if __name__ == "__main__":
    main()
