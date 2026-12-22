"""MoneyPrint masaüstü uygulamasını başlatır (çift tıkla ya da: python MoneyPrint.pyw)."""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()  # paketlenmiş exe'de "tam güç" yardımcı süreçleri buradan açılır
    if len(sys.argv) > 2 and sys.argv[1] == "--ogrenme":
        from moneyprint.lab.worker import main as learn

        learn(sys.argv[2:])
    elif len(sys.argv) > 2 and sys.argv[1] == "--ogrenme-test":
        from moneyprint.lab.worker import selftest

        selftest(sys.argv[2])
    else:
        from moneyprint.app.main import main

        main()
