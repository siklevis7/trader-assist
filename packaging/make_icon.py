"""Draws the app icon (rising candlesticks) and saves packaging/icon.ico."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath

app = QGuiApplication(sys.argv)
out = Path(__file__).with_name("icon.ico")
img = QImage(256, 256, QImage.Format_ARGB32)
img.fill(Qt.transparent)
p = QPainter(img)
p.setRenderHint(QPainter.Antialiasing)
path = QPainterPath()
path.addRoundedRect(QRectF(8, 8, 240, 240), 48, 48)
p.fillPath(path, QColor("#1F3A5F"))
candles = [(52, 150, 196, 160, 190, "#E5534B"), (100, 110, 180, 120, 170, "#3FB950"),
           (148, 80, 150, 90, 140, "#3FB950"), (196, 40, 120, 50, 100, "#3FB950")]
for x, hi, lo, top, bot, col in candles:
    p.setPen(QColor(col))
    p.drawLine(x, hi, x, lo)
    p.fillRect(QRectF(x - 14, top, 28, bot - top), QColor(col))
p.end()
if not img.save(str(out)):
    img.save(str(out.with_suffix(".png")))
    raise SystemExit("ICO writer unavailable; saved PNG instead")
print("wrote", out)
