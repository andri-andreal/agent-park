"""The buddy's cartoon look: a round, soft cat drawn with vector paths.

draw(painter, rect, fur, face, tick) paints one frame into rect (square looks
best). `fur` is the agent's colour; `face` is one of FACES. Everything is drawn
in a 100x100 box and scaled, so it stays smooth at any size. Needs PySide6.
"""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen

FACES = ("idle", "work", "alert", "sleep", "happy", "sad")
CREAM = "#fff4e2"
INK = "#2b2233"
BLUSH = QColor(255, 128, 150, 110)


def tone(hex_color, factor):
    color = QColor(hex_color)
    return color.lighter(int(factor * 100)) if factor >= 1 else color.darker(int(100 / factor))


def soften(hex_color):
    """Agent colours are bright terminal shades; pastel them a little for a cartoon."""
    color = QColor(hex_color)
    h, s, v, _ = color.getHsvF()
    return QColor.fromHsvF(max(h, 0.0), min(s, 0.62), min(1.0, max(v, 0.82) + 0.05))


def draw(painter, rect, fur, face, tick):
    painter.save()
    painter.setRenderHint(painter.RenderHint.Antialiasing)
    painter.translate(rect.left(), rect.top())
    painter.scale(rect.width() / 100.0, rect.height() / 100.0)
    body = soften(fur)
    line = QPen(tone(body.name(), 0.42), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    t = tick / 10.0  # seconds, at the buddy's 10 frames per second

    breathe = {"sleep": 0.035 * math.sin(t * 1.6), "work": 0.012 * math.sin(t * 8)}.get(face, 0.02 * math.sin(t * 2.4))
    # Shadow.
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(0, 0, 0, 60))
    painter.drawEllipse(QRectF(22, 92, 56, 7))

    # Squash and stretch around the feet.
    painter.save()
    painter.translate(50, 94)
    painter.scale(1 - breathe * 0.6, 1 + breathe)
    painter.translate(-50, -94)

    draw_tail(painter, body, line, face, t)
    draw_ears(painter, body, line, face, t)
    # Body: one soft blob that is head and belly in one.
    blob = QPainterPath()
    blob.moveTo(50, 26)
    blob.cubicTo(80, 26, 90, 50, 89, 70)
    blob.cubicTo(88, 88, 74, 94, 50, 94)
    blob.cubicTo(26, 94, 12, 88, 11, 70)
    blob.cubicTo(10, 50, 20, 26, 50, 26)
    painter.setPen(line)
    painter.setBrush(body)
    painter.drawPath(blob)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(CREAM))
    painter.drawEllipse(QRectF(31, 66, 38, 26))
    # Forehead stripes.
    painter.setPen(QPen(tone(body.name(), 0.7), 2.2, Qt.SolidLine, Qt.RoundCap))
    for dx in (-6, 0, 6):
        painter.drawLine(QPointF(50 + dx, 30), QPointF(50 + dx * 0.8, 36))

    draw_face(painter, face, t)
    painter.restore()

    draw_paws(painter, body, line, face, t)
    if face == "work":
        draw_laptop(painter, t)
    elif face == "happy":
        draw_sparkles(painter, t)
    elif face == "sad":
        draw_drop(painter, t)
    painter.restore()


def draw_ears(painter, body, line, face, t):
    droop = 6 if face in ("sad", "sleep") else 0
    twitch = 2.5 * max(0.0, math.sin(t * 3.1)) if face == "alert" else 0
    for side in (-1, 1):
        ear = QPainterPath()
        base_out, base_in = 50 + side * 36, 50 + side * 12
        tip = QPointF(50 + side * (33 + droop * 0.8), 9 + droop - twitch)
        ear.moveTo(base_out, 46)
        ear.quadTo(QPointF(50 + side * 38, 22 + droop), tip)
        ear.quadTo(QPointF(50 + side * 20, 18 + droop), QPointF(base_in, 30))
        ear.closeSubpath()
        painter.setPen(line)
        painter.setBrush(body)
        painter.drawPath(ear)
        inner = QPainterPath()
        inner.moveTo(50 + side * 32, 38)
        inner.quadTo(QPointF(50 + side * 33, 24 + droop), QPointF(tip.x() - side * 2, tip.y() + 7))
        inner.quadTo(QPointF(50 + side * 22, 24 + droop), QPointF(50 + side * 19, 32))
        inner.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#ffb3c4"))
        painter.drawPath(inner)


def draw_tail(painter, body, line, face, t):
    speed, reach = {"alert": (7, 9), "work": (4, 4), "happy": (6, 8), "sleep": (1, 2)}.get(face, (2.2, 5))
    sway = math.sin(t * speed) * reach
    tail = QPainterPath()
    tail.moveTo(82, 84)
    tail.cubicTo(98, 82, 96 + sway * 0.3, 62, 90 + sway, 50)
    painter.setPen(QPen(line.color(), 11, Qt.SolidLine, Qt.RoundCap))
    painter.setBrush(Qt.NoBrush)
    painter.drawPath(tail)
    painter.setPen(QPen(body, 6.5, Qt.SolidLine, Qt.RoundCap))
    painter.drawPath(tail)


def blink(t):
    """Closed for a tenth of a second every ~3.7 seconds."""
    return (t % 3.7) < 0.15


def draw_face(painter, face, t):
    ink = QColor(INK)
    look = {"work": QPointF(0, 2.5), "sad": QPointF(0, 1.5)}.get(face, QPointF(math.sin(t * 0.7) * 1.2, 0))
    eyes = (QPointF(37, 55) + look, QPointF(63, 55) + look)
    painter.setPen(Qt.NoPen)
    painter.setBrush(BLUSH)
    painter.drawEllipse(QRectF(21, 61, 12, 7))
    painter.drawEllipse(QRectF(67, 61, 12, 7))

    closed = QPen(ink, 2.6, Qt.SolidLine, Qt.RoundCap)
    if face == "sleep" or (face in ("idle", "work") and blink(t)):
        painter.setPen(closed)
        painter.setBrush(Qt.NoBrush)
        for eye in eyes:
            painter.drawArc(QRectF(eye.x() - 5, eye.y() - 3, 10, 6), 200 * 16, 140 * 16)
    elif face == "happy":
        painter.setPen(closed)
        painter.setBrush(Qt.NoBrush)
        for eye in eyes:
            painter.drawArc(QRectF(eye.x() - 5, eye.y() - 2, 10, 8), 20 * 16, 140 * 16)
    else:
        big = 1.25 if face == "alert" else 1.0
        w, h = 7.5 * big, 9.5 * big
        for eye in eyes:
            painter.setPen(Qt.NoPen)
            painter.setBrush(ink)
            painter.drawEllipse(QRectF(eye.x() - w / 2, eye.y() - h / 2, w, h))
            painter.setBrush(QColor("white"))
            painter.drawEllipse(QRectF(eye.x() - w / 2 + 1.2, eye.y() - h / 2 + 1.2, w * 0.42, h * 0.38))
            painter.drawEllipse(QRectF(eye.x() + w * 0.12, eye.y() + h * 0.18, w * 0.2, h * 0.17))
        if face == "sad":
            painter.setPen(QPen(ink, 2.2, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(31, 45), QPointF(40, 42))
            painter.drawLine(QPointF(69, 45), QPointF(60, 42))

    # Nose and mouth.
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#ff8fa6"))
    nose = QPainterPath()
    nose.moveTo(47.5, 60.5)
    nose.lineTo(52.5, 60.5)
    nose.lineTo(50, 63)
    nose.closeSubpath()
    painter.drawPath(nose)
    mouth = QPen(ink, 2, Qt.SolidLine, Qt.RoundCap)
    painter.setPen(mouth)
    painter.setBrush(Qt.NoBrush)
    if face == "alert":
        painter.setBrush(QColor("#7a2f3f"))
        painter.drawEllipse(QRectF(46.5, 64, 7, 6 + math.sin(t * 6)))
    elif face == "happy":
        painter.setBrush(QColor("#7a2f3f"))
        open_smile = QPainterPath()
        open_smile.moveTo(44, 64)
        open_smile.quadTo(50, 73, 56, 64)
        open_smile.closeSubpath()
        painter.drawPath(open_smile)
    elif face == "sad":
        painter.drawArc(QRectF(45, 66, 10, 6), 20 * 16, 140 * 16)
    else:  # the little "w" cat mouth
        painter.drawArc(QRectF(44.5, 61.5, 5.5, 5), 180 * 16, 180 * 16)
        painter.drawArc(QRectF(50, 61.5, 5.5, 5), 180 * 16, 180 * 16)


def draw_paws(painter, body, line, face, t):
    painter.setPen(line)
    painter.setBrush(body)
    if face == "alert":
        # Right paw waving high.
        angle = math.sin(t * 9) * 18
        painter.save()
        painter.translate(84, 66)
        painter.rotate(-40 + angle)
        painter.drawRoundedRect(QRectF(-5, -24, 11, 26), 5.5, 5.5)
        painter.restore()
        painter.drawEllipse(QRectF(28, 86, 14, 9))
        return
    if face == "work":
        left = 1.8 * math.sin(t * 14)
        right = 1.8 * math.sin(t * 14 + 2.2)
        painter.drawEllipse(QRectF(32, 73 - max(left, 0), 13, 9))
        painter.drawEllipse(QRectF(55, 73 - max(right, 0), 13, 9))
        return
    painter.drawEllipse(QRectF(32, 86, 14, 9))
    painter.drawEllipse(QRectF(54, 86, 14, 9))


def draw_laptop(painter, t):
    # Seen from behind: the lid faces the cat, the glowing logo faces you.
    painter.setPen(QPen(QColor("#3c4250"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    painter.setBrush(QColor("#c9d1dc"))
    painter.drawRoundedRect(QRectF(27, 78, 46, 19), 3, 3)
    painter.setBrush(QColor("#8f99a8"))
    painter.drawRoundedRect(QRectF(22, 95, 56, 4), 2, 2)
    glow = 150 + int(80 * (0.5 + 0.5 * math.sin(t * 3)))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 200, 80, glow))
    painter.drawEllipse(QRectF(46.5, 84, 7, 7))
    # Typing marks floating up.
    painter.setPen(QPen(QColor(120, 220, 160, 200), 1.6, Qt.SolidLine, Qt.RoundCap))
    for i in range(3):
        phase = (t * 1.3 + i / 3) % 1
        x, y = 18 + i * 31 + math.sin(phase * 6) * 2, 74 - phase * 16
        painter.drawLine(QPointF(x - 2, y), QPointF(x + 2, y))


def star(painter, center, size):
    path = QPainterPath()
    path.moveTo(center.x(), center.y() - size)
    path.quadTo(center, QPointF(center.x() + size, center.y()))
    path.quadTo(center, QPointF(center.x(), center.y() + size))
    path.quadTo(center, QPointF(center.x() - size, center.y()))
    path.quadTo(center, QPointF(center.x(), center.y() - size))
    painter.drawPath(path)


def draw_sparkles(painter, t):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#ffd34d"))
    for i, (x, y) in enumerate(((10, 40), (90, 30), (16, 18), (84, 60))):
        pulse = 0.5 + 0.5 * math.sin(t * 5 + i * 1.7)
        star(painter, QPointF(x, y), 2.5 + pulse * 3.5)


def draw_drop(painter, t):
    y = 36 + (t * 12) % 14
    drop = QPainterPath()
    drop.moveTo(80, y)
    drop.quadTo(86, y + 9, 80, y + 10)
    drop.quadTo(74, y + 9, 80, y)
    painter.setPen(QPen(QColor("#4a90c8"), 1.2))
    painter.setBrush(QColor("#9fd3ff"))
    painter.drawPath(drop)
