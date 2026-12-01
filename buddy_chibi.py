"""The buddy's chibi look: a big-headed little person drawn with vector paths.

draw(painter, rect, accent, face, tick) paints one frame into rect. The figure
lives in a 100x160 box, scaled uniformly and bottom-centred in rect. `accent`
(the agent's colour) dyes the raglan sleeves; `face` is one of FACES. Every
pose is animated from `tick` (10 per second): breathing, blinking, a head that
sways, and arms that type, wave, cheer or droop. Needs PySide6.
"""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen

FACES = ("idle", "work", "alert", "sleep", "happy", "sad")
SKIN = QColor("#f7d3b7")
SKIN_SHADE = QColor("#e9b596")
OUTLINE = QColor("#6b4434")
HAIR = QColor("#1f1d24")
HAIR_SHINE = QColor("#3a3946")
SHIRT = QColor("#d9dce1")
PANTS = QColor("#23252c")
SHOES = QColor("#4a3326")
IRIS = QColor("#6b4a2e")
INK = QColor("#2a1d1a")
WIDE, TALL = 100.0, 160.0


def sleeve_color(accent):
    """A deeper, calmer version of the agent's colour, like dyed cotton."""
    color = QColor(accent)
    h, s, v, _ = color.getHsvF()
    return QColor.fromHsvF(max(h, 0.0), min(1.0, s * 0.75 + 0.15), min(v, 0.72))


def pen(color, width=1.8):
    return QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def blink(t):
    return (t % 4.1) < 0.14


class Pose:
    """Angles and offsets for one frame, so drawing code stays declarative."""

    def __init__(self, face, t):
        self.face, self.t = face, t
        self.breath = math.sin(t * (1.4 if face == "sleep" else 2.4))
        self.head_tilt = math.sin(t * 0.9) * 2.5
        self.head_drop = 0.0
        self.body_lean = 0.0
        self.jump = 0.0
        # Arm angles in degrees from hanging straight down; positive swings outward.
        self.left_arm, self.right_arm = 8 + self.breath, 8 - self.breath
        self.left_bend = self.right_bend = 0.0  # forearm bend
        self.left_hand_hidden = True  # hand in pocket while relaxed
        if face == "work":
            self.head_tilt = math.sin(t * 1.3) * 1.5
            self.head_drop = 2.0
            tap = math.sin(t * 15)
            self.left_arm, self.right_arm = -38 + tap * 3, -38 - tap * 3
            self.left_bend = self.right_bend = -55
            self.left_hand_hidden = False
        elif face == "alert":
            self.head_tilt = -5 + math.sin(t * 5) * 2
            self.right_arm = 128 + math.sin(t * 9) * 10  # waving beside the head
            self.right_bend = 22 + math.sin(t * 9) * 16
            self.left_arm = 12
        elif face == "happy":
            self.jump = abs(math.sin(t * 3.2)) * 10
            cheer = math.sin(t * 6.4) * 8
            self.left_arm, self.right_arm = 155 + cheer, 155 - cheer
            self.left_bend = self.right_bend = -10
            self.left_hand_hidden = False
            self.head_tilt = math.sin(t * 3.2) * 5
        elif face == "sad":
            self.head_tilt, self.head_drop, self.body_lean = 4, 5, 2
            self.left_arm, self.right_arm = 3, 3
            self.left_hand_hidden = False
        elif face == "sleep":
            self.head_tilt = 14 + math.sin(t * 1.4) * 1.5
            self.head_drop = 4
            self.left_arm, self.right_arm = 4, 4
            self.left_hand_hidden = False


def draw(painter, rect, accent, face, tick):
    t = tick / 10.0
    pose = Pose(face, t)
    scale = min(rect.width() / WIDE, rect.height() / TALL)
    painter.save()
    painter.setRenderHint(painter.RenderHint.Antialiasing)
    painter.translate(rect.center().x() - WIDE * scale / 2, rect.bottom() - TALL * scale)
    painter.scale(scale, scale)

    # Shadow stays on the ground while the body jumps.
    spread = 44 - pose.jump * 1.2
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(0, 0, 0, 65))
    painter.drawEllipse(QRectF(50 - spread / 2, 153, spread, 6))

    painter.translate(0, -pose.jump)
    sleeves = sleeve_color(accent)
    draw_legs(painter, pose)
    # The far arm goes behind the torso, the near one in front.
    draw_arm(painter, pose, side=-1, sleeves=sleeves)
    draw_torso(painter, pose, sleeves)
    draw_arm(painter, pose, side=1, sleeves=sleeves)
    if face == "work":
        draw_laptop(painter, t)
    draw_head(painter, pose)
    if face == "happy":
        draw_sparkles(painter, t)
    elif face == "sad":
        draw_cloud(painter, t)
    painter.restore()


def draw_legs(painter, pose):
    shift = math.sin(pose.t * 0.8) * 0.8 if pose.face == "idle" else 0
    for x, offset in ((37.5, shift), (51.5, -shift)):
        painter.setPen(pen(QColor("#111216"), 1.6))
        painter.setBrush(PANTS)
        painter.drawRoundedRect(QRectF(x, 112 + offset * 0.3, 11, 38), 4, 4)
        painter.setPen(pen(QColor("#2a1a12"), 1.4))
        painter.setBrush(SHOES)
        toe = -2.5 if x < 50 else 2.5
        painter.drawRoundedRect(QRectF(x - 1.5 + toe, 147, 14, 6.5), 3, 3)


def draw_torso(painter, pose, sleeves):
    swell = pose.breath * 0.6
    painter.save()
    painter.translate(50, 116)
    painter.rotate(pose.body_lean)
    painter.translate(-50, -116)
    body = QPainterPath()
    body.moveTo(34, 84 - swell)
    body.quadTo(50, 79 - swell, 66, 84 - swell)
    body.lineTo(67.5, 116)
    body.quadTo(50, 119, 32.5, 116)
    body.closeSubpath()
    painter.setPen(pen(QColor("#8d9199")))
    painter.setBrush(SHIRT)
    painter.drawPath(body)
    # Raglan shoulders in the sleeve colour.
    for side in (-1, 1):
        yoke = QPainterPath()
        yoke.moveTo(50 + side * 16, 84 - swell)
        yoke.quadTo(50 + side * 12, 84, 50 + side * 7.5, 81 - swell)
        yoke.lineTo(50 + side * 12, 80.5 - swell)
        yoke.quadTo(50 + side * 17, 81, 50 + side * 18, 86)
        yoke.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(sleeves)
        painter.drawPath(yoke)
    # Collar and neck.
    painter.setPen(Qt.NoPen)
    painter.setBrush(SKIN_SHADE)
    painter.drawRoundedRect(QRectF(45, 74, 10, 9), 3, 3)
    painter.setPen(pen(sleeves.darker(120), 2))
    painter.setBrush(Qt.NoBrush)
    painter.drawArc(QRectF(43.5, 77 - swell, 13, 7), 200 * 16, 140 * 16)
    painter.restore()


def draw_arm(painter, pose, side, sleeves):
    angle = pose.right_arm if side == 1 else pose.left_arm
    bend = pose.right_bend if side == 1 else pose.left_bend
    hidden = side == -1 and pose.left_hand_hidden
    painter.save()
    painter.translate(50 + side * 16, 86 - pose.breath * 0.6)
    painter.rotate(-side * angle)
    painter.setPen(pen(sleeves.darker(150), 1.6))
    painter.setBrush(sleeves)
    painter.drawRoundedRect(QRectF(-4.8, -2, 9.6, 16), 4.5, 4.5)  # upper arm
    painter.translate(0, 13)
    painter.rotate(-side * bend)
    if hidden:
        # Forearm bending into the pocket.
        painter.rotate(side * 25)
        painter.drawRoundedRect(QRectF(-4.5, -2, 9, 12), 4.5, 4.5)
    else:
        painter.drawRoundedRect(QRectF(-4.5, -2, 9, 15), 4.5, 4.5)
        painter.setPen(pen(OUTLINE, 1.3))
        painter.setBrush(SKIN)
        painter.drawEllipse(QRectF(-4.2, 11, 8.4, 8))
    painter.restore()


def draw_head(painter, pose):
    painter.save()
    painter.translate(50, 77 + pose.head_drop)
    painter.rotate(pose.head_tilt)
    painter.translate(-50, -77)
    painter.setPen(pen(OUTLINE, 1.8))
    painter.setBrush(SKIN)
    painter.drawEllipse(QRectF(19, 48, 9, 13))  # ears
    painter.drawEllipse(QRectF(72, 48, 9, 13))
    painter.setPen(pen(SKIN_SHADE, 1.4))
    painter.drawArc(QRectF(21.5, 51, 5, 7), 90 * 16, 180 * 16)
    painter.drawArc(QRectF(73.5, 51, 5, 7), 270 * 16, 180 * 16)
    face = QPainterPath()
    face.moveTo(24, 40)
    face.cubicTo(24, 18, 76, 18, 76, 40)
    face.cubicTo(77, 60, 66, 76, 50, 77)
    face.cubicTo(34, 76, 23, 60, 24, 40)
    painter.setPen(pen(OUTLINE, 1.8))
    painter.setBrush(SKIN)
    painter.drawPath(face)
    draw_hair(painter, pose)
    draw_face(painter, pose)
    painter.restore()


def draw_hair(painter, pose):
    sway = math.sin(pose.t * 2.0) * 0.8
    # Spiky crown: points around the top of the head.
    spikes = [(22, 46), (19, 33), (24, 30), (21, 19), (30, 22), (31, 9), (39, 16), (44, 4),
              (50, 13), (57, 3), (61, 14), (70, 8), (70, 20), (80, 18), (76, 30), (82, 33), (78, 46)]
    hair = QPainterPath()
    hair.moveTo(*spikes[0])
    for index, (x, y) in enumerate(spikes[1:], 1):
        lift = sway * (1 if index % 2 else 0)
        hair.lineTo(x + lift, y - lift * 0.5)
    # Fringe along the forehead.
    hair.quadTo(76, 36, 72, 34)
    hair.lineTo(66, 40)
    hair.lineTo(62, 32)
    hair.lineTo(54, 39)
    hair.lineTo(49, 31)
    hair.lineTo(42, 38)
    hair.lineTo(38, 31)
    hair.lineTo(31, 39)
    hair.lineTo(28, 34)
    hair.quadTo(24, 36, 22, 46)
    hair.closeSubpath()
    painter.setPen(pen(QColor("#0c0b10"), 1.6))
    painter.setBrush(HAIR)
    painter.drawPath(hair)
    painter.setPen(pen(HAIR_SHINE, 2))
    painter.drawLine(QPointF(36, 18), QPointF(42, 13))
    painter.drawLine(QPointF(55, 12), QPointF(62, 16))


def draw_face(painter, pose):
    face, t = pose.face, pose.t
    eyes = (QPointF(38.5, 52), QPointF(61.5, 52))
    look = {"work": QPointF(0, 2.2), "sad": QPointF(0, 1.8)}.get(face, QPointF(math.sin(t * 0.6) * 1.2, 0))
    # Blush.
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 130, 130, 70))
    painter.drawEllipse(QRectF(28, 59, 9, 5))
    painter.drawEllipse(QRectF(63, 59, 9, 5))
    closed = pen(INK, 2.2)
    if face == "sleep" or (face in ("idle", "work", "alert") and blink(t)):
        painter.setPen(closed)
        painter.setBrush(Qt.NoBrush)
        for eye in eyes:
            painter.drawArc(QRectF(eye.x() - 5.5, eye.y() - 2.5, 11, 6), 200 * 16, 140 * 16)
    elif face == "happy":
        painter.setPen(closed)
        painter.setBrush(Qt.NoBrush)
        for eye in eyes:
            painter.drawArc(QRectF(eye.x() - 5.5, eye.y() - 2, 11, 9), 20 * 16, 140 * 16)
    else:
        wide = 1.15 if face == "alert" else 1.0
        for eye in eyes:
            painter.setPen(pen(INK, 1.4))
            painter.setBrush(QColor("white"))
            painter.drawEllipse(QRectF(eye.x() - 6 * wide, eye.y() - 4.8 * wide, 12 * wide, 9.6 * wide))
            iris = eye + look
            painter.setPen(Qt.NoPen)
            painter.setBrush(IRIS)
            painter.drawEllipse(iris, 3.8 * wide, 4.2 * wide)
            painter.setBrush(INK)
            painter.drawEllipse(iris, 2 * wide, 2.3 * wide)
            painter.setBrush(QColor("white"))
            painter.drawEllipse(QRectF(iris.x() - 2.6, iris.y() - 3, 2.2, 2.2))
            # Upper lid line for that slightly serious look.
            painter.setPen(pen(INK, 2.2))
            painter.drawArc(QRectF(eye.x() - 6.3 * wide, eye.y() - 5 * wide, 12.6 * wide, 9 * wide), 20 * 16, 140 * 16)
    # Eyebrows: thick, angled by mood.
    brow = {"alert": (-2, -3.5), "sad": (3.5, 1), "happy": (-2, -2), "sleep": (0, 1.5)}.get(face, (1.5, 0))
    painter.setPen(pen(HAIR, 2.6))
    for side, eye in ((-1, eyes[0]), (1, eyes[1])):
        inner = QPointF(eye.x() - side * 5, eye.y() - 8.5 + brow[1] - brow[0] * 0.5)
        outer = QPointF(eye.x() + side * 5, eye.y() - 9.5 + brow[1] + brow[0] * 0.5)
        painter.drawLine(inner, outer)
    # Nose and mouth.
    painter.setPen(pen(SKIN_SHADE.darker(115), 1.4))
    painter.drawLine(QPointF(50, 59), QPointF(48.8, 62))
    painter.setPen(pen(QColor("#8a4a3c"), 1.8))
    painter.setBrush(Qt.NoBrush)
    if face == "alert":
        painter.setBrush(QColor("#7a3434"))
        painter.drawEllipse(QRectF(46.8, 65, 6.4, 5 + math.sin(t * 6) * 0.8))
    elif face == "happy":
        painter.setBrush(QColor("#7a3434"))
        smile = QPainterPath()
        smile.moveTo(44.5, 65)
        smile.quadTo(50, 72, 55.5, 65)
        smile.closeSubpath()
        painter.drawPath(smile)
    elif face == "sad":
        painter.drawArc(QRectF(46, 67, 8, 5), 30 * 16, 120 * 16)
    elif face == "sleep":
        painter.drawEllipse(QRectF(48.5, 66, 3, 2.5 + math.sin(t * 1.4) * 0.6))
    elif face == "work":
        painter.drawLine(QPointF(47, 67), QPointF(53, 66.5))
    else:
        painter.drawArc(QRectF(46.5, 64, 7, 4), 200 * 16, 140 * 16)


def draw_laptop(painter, t):
    # Held at the chest, lid towards the person; the back faces you.
    painter.setPen(pen(QColor("#3c4250"), 1.6))
    painter.setBrush(QColor("#c4ccd8"))
    painter.drawRoundedRect(QRectF(31, 96, 38, 22), 2.5, 2.5)
    painter.setBrush(QColor("#8e98a7"))
    painter.drawRoundedRect(QRectF(28, 116, 44, 3.5), 1.5, 1.5)
    glow = 140 + int(90 * (0.5 + 0.5 * math.sin(t * 3)))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(110, 210, 255, glow))
    painter.drawEllipse(QRectF(47, 104, 6, 6))
    painter.setPen(pen(QColor(120, 220, 160, 210), 1.5))
    for i in range(3):
        phase = (t * 1.2 + i / 3) % 1
        x = 22 + i * 28 + math.sin(phase * 6) * 2
        y = 96 - phase * 18
        painter.drawText(QPointF(x, y), "</>"[i])


def star(painter, center, size):
    path = QPainterPath()
    path.moveTo(center.x(), center.y() - size)
    for dx, dy in ((size, 0), (0, size), (-size, 0), (0, -size)):
        path.quadTo(center, QPointF(center.x() + dx, center.y() + dy))
    painter.drawPath(path)


def draw_sparkles(painter, t):
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#ffd34d"))
    for i, (x, y) in enumerate(((8, 40), (92, 30), (14, 12), (88, 70), (6, 80))):
        pulse = 0.5 + 0.5 * math.sin(t * 5 + i * 1.7)
        star(painter, QPointF(x, y), 2.5 + pulse * 3.5)


def draw_cloud(painter, t):
    drift = math.sin(t * 1.2) * 2
    painter.setPen(pen(QColor("#6b7280"), 1.2))
    painter.setBrush(QColor("#9ca3af"))
    for x, y, r in ((74, 12, 6), (81, 9, 7), (88, 13, 5.5)):
        painter.drawEllipse(QPointF(x + drift, y), r, r * 0.8)
    painter.setPen(pen(QColor("#60a5fa"), 1.4))
    for i in range(3):
        fall = (t * 1.5 + i / 3) % 1
        painter.drawLine(QPointF(76 + i * 6 + drift, 18 + fall * 10), QPointF(75 + i * 6 + drift, 21 + fall * 10))
