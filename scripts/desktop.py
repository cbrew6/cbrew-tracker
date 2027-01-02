"""cbrew Tracker setup and system tray. Shared by Windows and macOS."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.request
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE if (HERE / "analysis").is_dir() else HERE.parent
HOME = Path.home() / ".ptcgl-tracker"
sys.path[:0] = [str(HERE), str(ROOT / "analysis"), str(HOME / "qt-6.8.3")]
import deploy
import modinstall
import preferences as prefs
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QLockFile, QSize
from PySide6.QtGui import QAction, QCursor, QIcon, QPixmap, QPainter, QColor, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QStyle, QStyleOptionButton,
    QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QSizePolicy, QSystemTrayIcon,
    QTabBar, QVBoxLayout, QWidget)

VERSION = (ROOT / "VERSION").read_text().strip()
RELEASES = "https://api.github.com/repos/cbrew6/cbrew-tracker/releases/latest"
LABELS = {"log": "Battle Log", "elo": "Both Players’ Ratings",
          "deckinfo": "Deck Info and Stats"}
DETAILS = {"log": "Full log, usernames, card draws and battle stats for both players",
           "elo": "Elo if both players have positive Elo, otherwise points (0 counts in Ranked)",
           "deckinfo": "Cards, quantities, deck name, wins, losses, source and edit count"}
STYLE = """
QWidget { color:#F2F6F9; font-size:14px }
QDialog, QScrollArea, QWidget#content { background:#101519 }
QFrame#header, QFrame#footer, QFrame#columnTitles { background:#1E272E }
QFrame#footer { border-top:1px solid #2A363E }
QFrame#box, QFrame#destination { background:#171F25; border:1px solid #2A363E; border-radius:10px }
QFrame#destination[selected="true"] { background:#1E272E; border-color:#F0A32E }
QFrame#warning { background:#171F25; border-left:3px solid #F0A32E; border-radius:10px }
QFrame#columnTitles { border-top-left-radius:9px; border-top-right-radius:9px }
QFrame#divider { background:#222C33 }
QLabel#brand { font-size:16px; font-weight:700 }
QLabel#version { color:#AEBCC5; font-size:12px; padding-left:12px; border-left:1px solid #35434D }
QLabel#heading { font-size:21px; font-weight:700 }
QLabel#step { color:#AEBCC5; font-size:12px; font-weight:600; padding:6px 0 }
QLabel#step[selected="true"] { color:#F0A32E }
QFrame#track { background:#35434D; border-radius:1px }
QFrame#track[selected="true"] { background:#F0A32E }
QLabel#lead { font-size:14px; color:#C4D0D9 }
QLabel#section { font-size:15px; font-weight:600 }
QLabel#hint, QLabel#column { color:#AEBCC5; font-size:12px }
QLabel#column { font-weight:600 }
QLabel#notice, QLabel#state { color:#F0A32E; font-size:13px }
QLabel#state { font-weight:600 }
QLabel#error { color:#FA8297; font-size:13px }
QLabel#summary { background:#1E272E; border-radius:8px; padding:10px 12px; font-size:13px }
QLabel#risk { font-size:13px; font-weight:600 }
QLineEdit, QPushButton, QMenu { background:#171F25; border:1px solid #2A363E;
    border-radius:8px; padding:7px 12px; font-size:13px }
QPushButton { font-weight:550; min-height:18px }
QPushButton#flat { background:transparent; border-color:transparent; color:#F0A32E }
QPushButton#edit[selected="true"] { color:#F0A32E; font-weight:650 }
QPushButton#edit { padding:5px 9px; min-height:20px }
QLineEdit { padding:8px 10px; selection-background-color:#F0A32E; selection-color:#101519 }
QLineEdit:disabled, QPushButton:disabled { color:#86959F }
QPushButton#save, QMenu::item:selected { background:#F0A32E; border-color:#F0A32E; color:#101519; font-weight:600 }
QPushButton#save:disabled { color:#191E20; background:#835F2C; border-color:#835F2C }
QPushButton:enabled:hover, QPushButton#flat:hover, QLineEdit:focus { border-color:#F0A32E }
QPushButton#save:enabled:hover { background:#FFB94E }
QPushButton:focus, QPushButton#flat:focus, QPushButton#save:focus { border-color:#F2F6F9 }
QCheckBox { spacing:9px; padding:2px 0 }
QCheckBox::indicator { width:15px; height:15px; background:#393939; border:1px solid #888; border-radius:2px }
QCheckBox::indicator:checked { background:#F0A32E; border-color:#F0A32E }
QCheckBox::indicator:checked:disabled { background:#777; border-color:#777 }
QCheckBox::indicator:unchecked:disabled { background:#1E272E; border-color:#3D4B54 }
QCheckBox::indicator:enabled:hover, QCheckBox::indicator:focus { border-color:#F2F6F9 }
QMenu::item { padding:7px 12px; border-radius:5px }
QTabBar::tab { background:#1E272E; color:#AEBCC5; padding:9px 12px;
    border:0 solid #35434D; border-bottom-width:2px; font-weight:600 }
QTabBar::tab:selected { color:#F0A32E; border-color:#F0A32E }
QTabBar::tab:hover { color:#F2F6F9 }
QScrollArea { border:0 }
QScrollBar:vertical { background:#101519; width:10px; margin:2px }
QScrollBar::handle:vertical { background:#41505B; min-height:36px; border-radius:3px }
QScrollBar::handle:vertical:hover { background:#798B97 }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0 }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent }
"""


def svg_icon(body, size=32):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">{body}</svg>'
    pix = QPixmap(96, 96)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pix)


def logo():
    return svg_icon("""
        <rect width="32" height="32" rx="9" fill="#F0A32E"/>
        <g fill="none" stroke="#101519" stroke-width="1.8" stroke-linecap="round">
          <rect x="12" y="8" width="11" height="16" rx="2" transform="rotate(10 17 16)"/>
          <path d="M8 22 6 10Q6 8 8 8L10 7.6M15 18l2-3 2 1 2-3"/>
        </g>""")


def icon_label(icon, size):
    item = QLabel()
    item.setPixmap(icon.pixmap(QSize(size, size), item.devicePixelRatioF()))
    item.setFixedSize(size, size)
    return item


def label(text, style="hint"):
    item = QLabel()
    item.setTextFormat(Qt.PlainText)
    item.setText(text)
    item.setObjectName(style)
    item.setWordWrap(style not in ("brand", "version", "column"))
    return item


def controls(layout, *items):
    row = QHBoxLayout()
    row.setSpacing(10)
    for item in items:
        if item is None:
            row.addStretch()
        else:
            row.addWidget(item)
    layout.addLayout(row)
    return row


def panel(parent, name="box", margins=(0, 0, 0, 0), spacing=0):
    frame = QFrame()
    frame.setObjectName(name)
    parent.addWidget(frame)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


def divider(layout):
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedHeight(1)
    layout.addWidget(line)


def button(text, action, style=""):
    btn = QPushButton(text)
    btn.setObjectName(style)
    btn.setAutoDefault(False)
    btn.setCursor(Qt.PointingHandCursor)
    btn.clicked.connect(action)
    return btn


class CheckBox(QCheckBox):
    """Keep native keyboard and accessibility behavior, with a scale-independent tick."""

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            option = QStyleOptionButton()
            self.initStyleOption(option)
            rect = self.style().subElementRect(QStyle.SE_CheckBoxIndicator, option, self)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(rect.center())
            if self.checkState() == Qt.PartiallyChecked:
                painter.setPen(QPen(QColor("#F0A32E"), 2.5, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(-4, 0, 4, 0)
            else:
                painter.setPen(QPen(QColor("#383838"), 2.5, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(-4, 0, -1, 3)
                painter.drawLine(-1, 3, 5, -4)
            painter.end()

    def nextCheckState(self):
        # Only older profiles have partial deck choices. Clear those on the first click.
        if self.checkState() == Qt.PartiallyChecked:
            self.setChecked(False)
        else:
            super().nextCheckState()


def check(text, checked, action=None):
    box = CheckBox(text)
    box.setCursor(Qt.PointingHandCursor)
    box.setChecked(checked)
    if action:
        box.clicked.connect(action)
    return box


def checkline(layout, box, text, style, icon=None):
    # QCheckBox itself cannot wrap long acknowledgments.
    caption = label(text, style)
    box.setAccessibleName(text)
    caption.setBuddy(box)
    caption.setCursor(Qt.PointingHandCursor)
    caption.mouseReleaseEvent = lambda e: box.click() if e.button() == Qt.LeftButton else None
    row = controls(layout, *([icon] if icon else []), box, caption)
    row.setAlignment(box, Qt.AlignTop)
    if icon:
        row.setAlignment(icon, Qt.AlignTop)
    row.setStretch(row.count() - 1, 1)


def selected(widget, value):
    if widget.property("selected") != value:
        widget.setProperty("selected", value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


class GameFolder(QLabel):
    """Fit the selected path beside Browse without widening the window."""

    def __init__(self, game):
        super().__init__()
        self.setObjectName("hint")
        self.setTextFormat(Qt.PlainText)
        self.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.set_game(game)

    def set_game(self, game):
        self.path = game if game != "-" else "Select Pokémon TCG Live"
        self.setToolTip(self.path)
        self.setAccessibleName("Game folder " + self.path)
        self.fit()

    def fit(self):
        self.setText(self.fontMetrics().elidedText(self.path, Qt.ElideMiddle, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class Destination:
    """One editable recipient with its own selection and delivery status."""

    def __init__(self, dialog, server):
        self.server = server
        # Wizard-only memory of choices temporarily unavailable on the Recording page.
        self.suspended_shares = set()
        body = panel(dialog.destinations, "destination", (12, 10, 12, 10), 7)
        self.frame = body.parentWidget()
        self.enabled = check("", server["enabled"], lambda on: dialog.toggle_server(self, on))
        self.url = QLineEdit(server["url"])
        self.url.setPlaceholderText("https://example.org/submit")
        self.url.textEdited.connect(lambda text: dialog.address(self, text))
        self.remove = button("Remove", lambda: dialog.remove(self), "flat")
        controls(body, self.enabled, self.url, self.remove).setStretch(1, 1)
        self.error = label("", "error")
        body.addWidget(self.error)
        self.fields = label("")
        self.edit = button("Edit fields", lambda: dialog.select(self), "edit")
        controls(body, self.fields, self.edit).setStretch(0, 1)
        delivery = {}
        if server.get("key"):
            token = hashlib.sha256(server["key"].encode()).hexdigest()
            delivery = prefs.read(HOME / "deliveries" / (token + ".json"))
        if delivery.get("status"):
            body.addWidget(label(delivery["status"] + " · " + delivery.get("at", "")[:16].replace("T", " ") + " UTC"))

    def refresh(self, number, online, can_share, current, error):
        editable = online or not can_share
        active = online and self.server["enabled"] and prefs.has_selection(self.server)
        editing = editable and self.server["enabled"] and current
        selected(self.frame, editing)
        selected(self.edit, editing)
        self.enabled.setEnabled(editable)
        self.enabled.setChecked(editable and self.server["enabled"])
        self.enabled.setAccessibleName(f"Enable destination {number}")
        self.url.setAccessibleName(f"Destination {number} URL")
        self.url.setEnabled(editable and self.server["enabled"])
        self.remove.setAccessibleName(f"Remove destination {number}")
        self.edit.setEnabled(editable and self.server["enabled"])
        self.edit.setText("Editing fields" if editing else "Edit fields")
        self.edit.setAccessibleName(f"Edit fields for destination {number}")
        self.error.setText(error)
        self.error.setVisible(bool(error))
        shared = self.server["share"]
        fields = [title for key, title in (("log", "Battle log"), ("elo", "Ratings")) if key in shared]
        if "deckinfo" in shared and "decklist" in shared:
            fields.append("Deck info and stats")
        elif "decklist" in shared:
            fields.append("Cards only")
        elif "deckinfo" in shared:
            fields.append("Deck details without cards")
        self.fields.setText(" · ".join(fields) if active else "Sharing off")


class Settings(QDialog):
    UNINSTALL = 2
    QUIT = 3
    STEPS = ("Game", "Recording", "Sharing", "Startup", "Review")
    TITLES = ("Set up cbrew Tracker", "What should the tracker record?", "Share your matches",
              "Startup & updates", "Review your settings")
    GAME, RECORD, SHARE, STARTUP, REVIEW = range(5)

    def __init__(self, game=None, status=""):
        super().__init__()
        self.game = game
        self.config = prefs.setup_draft() if game else prefs.draft()
        self.servers = self.config["servers"]
        # Disabled destinations in older profiles may still list unrecorded fields.
        for server in self.servers:
            server["share"] = [key for key in server["share"] if key in self.config["record"]]
        self.setWindowTitle("cbrew Tracker  ·  " + VERSION)
        self.health = status
        screen = self.screen().availableGeometry()
        self.resize(min(720 if game else 760, screen.width() - 32),
                    min(618 if game else 806, screen.height() - 65))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = panel(outer, "header", (22, 14, 22, 14))
        brand = controls(header, icon_label(logo(), 30), label("cbrew Tracker", "brand"),
                         label(VERSION, "version"))
        brand.addStretch()
        if game:
            self.step_number = label("", "state")
            brand.addWidget(self.step_number)
            progress = QHBoxLayout()
            progress.setSpacing(6)
            self.steps = []
            for i, name in enumerate(self.STEPS, 1):
                item = label(f"{i}  {name}", "step")
                item.setAlignment(Qt.AlignCenter)
                segment = QVBoxLayout()
                segment.setSpacing(2)
                segment.addWidget(item)
                track = QFrame()
                track.setObjectName("track")
                track.setFixedHeight(3)
                segment.addWidget(track)
                progress.addLayout(segment, 1)
                self.steps.append((item, track))
            header.addLayout(progress)
        else:
            self.tabs = QTabBar()
            self.tabs.setExpanding(False)
            self.tabs.addTab("Match settings")
            self.tabs.addTab("Startup && updates")
            self.uninstall_button = button("Uninstall tracker…", lambda: self.done(self.UNINSTALL))
            controls(header, self.tabs, None, self.uninstall_button)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        outer.addWidget(self.area, 1)
        content = QWidget()
        content.setObjectName("content")
        self.area.setWidget(content)
        body = QVBoxLayout(content)
        body.setContentsMargins(24, 14, 24, 14)
        body.setSpacing(12)
        self.terms = check("", False, self.refresh)
        self.record, self.share = {}, {}
        self.online = check("Enable sharing", self.config["online"], self.refresh)
        self.restore_online = False
        if game:
            self.title = label("", "heading")
            controls(body, self.title, self.online).setStretch(0, 1)
            pages = [panel(body, "page", spacing=12) for _ in self.STEPS]
            self.pages = [page.parentWidget() for page in pages]
            game_page, recording, matches, preferences, review = pages
            game_page.addWidget(label("Confirm the game location and review the account risk before continuing.", "lead"))
            location = panel(game_page, margins=(16, 14, 16, 14), spacing=6)
            location.addWidget(label("Pokémon TCG Live", "section"))
            self.folder = GameFolder(game)
            controls(location, self.folder, button("Browse…", self.choose_game)).setStretch(0, 1)
            warning = panel(game_page, "warning", (16, 16, 16, 16), 10)
            icon = svg_icon("""<path fill="none" stroke="#F0A32E" stroke-width="1.8"
                d="M10.3 4a2 2 0 0 1 3.4 0L22 19a2 2 0 0 1-1.7 3H3.7A2 2 0 0 1 2 19Z
                M12 9v5m0 2v2"/>""", 24)
            checkline(warning, self.terms, "I understand that cbrew Tracker modifies Pokémon TCG Live in "
                      "violation of its Terms of Use and that my account could be suspended or terminated.",
                      "risk", icon_label(icon, 19))
            if sys.platform == "darwin":
                warning.addWidget(label("The tracker re-signs the game and may cause Keychain prompts."))
            if (HOME / "install.json").exists():
                game_page.addWidget(label("Upgrade detected. Your match history stays on this device.", "notice"))
            recording.addWidget(label("Choose what to save on this device. You’ll decide what to share next.", "lead"))
            self.field_group(recording, "Local match data", (1,))
            self.record_note = label("", "notice")
            recording.addWidget(self.record_note)
            recording.addWidget(label("Matches include both names, queue, format, season, seat, game version, capture method, "
                                      "timing, result, end reason and abbreviated endings when available. Clear all boxes to stop recording.", "summary"))
            self.build_review(review)
        else:
            matches = panel(body, "matches", spacing=10)
            preferences = panel(body, "preferences", spacing=12)
            if status:
                matches.addWidget(label(status, "notice"))
            controls(matches, label("Destinations", "section"), None, self.online)
        # Older releases could persist a pause. Never resume capture without consent.
        self.resume = None
        if self.config["paused"]:
            self.resume = check("Resume recording and any enabled sharing when I save", False, self.refresh)
            target = recording if game else matches
            target.addWidget(label("Recording and sharing are paused.", "notice"))
            target.addWidget(self.resume)
        self.matches = matches.parentWidget()
        self.preferences = preferences.parentWidget()
        self.build_preferences(preferences)
        self.build_sharing(matches)
        body.addStretch()
        footer = panel(outer, "footer", (22, 12, 22, 12), 6)
        self.issue = label("", "notice")
        footer.addWidget(self.issue)
        cancel = button("Cancel", self.reject)
        self.save = button("Save changes", self.advance, "save")
        if game:
            self.back = button("← Back", lambda: self.show_step(self.step - 1))
            self.save.setMinimumWidth(112)
            controls(footer, cancel, None, self.back, self.save)
        else:
            self.state = label("", "state")
            controls(footer, self.state, cancel, self.save).setStretch(0, 1)
        self.waiting = QTimer(self)
        self.waiting.setInterval(2000)
        self.waiting.timeout.connect(self.finish)
        if game:
            self.show_step(self.GAME)
        else:
            self.tabs.currentChanged.connect(self.show_preferences)
            self.show_preferences(False)
            self.refresh()

    def build_sharing(self, matches):
        self.sharing_note = label("")
        matches.addWidget(self.sharing_note)
        self.destinations = QVBoxLayout()
        self.destinations.setSpacing(8)
        matches.addLayout(self.destinations)
        self.rows = [Destination(self, server) for server in self.servers]
        self.current = next((row for row in self.rows if row.server["enabled"]),
                            self.rows[0] if self.rows else None)
        self.count = label("")
        controls(matches, button("+ Add destination", self.add), None, self.count)
        if self.game:
            self.editing = self.field_group(matches, "Share", (2,))
        else:
            self.editing = label("", "section")
            intro = panel(matches, "intro", spacing=2)
            intro.addWidget(self.editing)
            intro.addWidget(label("Record applies to this device. Share applies to the selected destination."))
            self.field_group(matches, "Additional match data", (1, 2))
        self.deck_note = label("", "notice")
        matches.addWidget(self.deck_note)
        matches.addWidget(label("Battle logs can reveal cards even when deck sharing is off."))
        if not self.game:
            self.summary = label("", "summary")
            matches.addWidget(self.summary)

    def field_group(self, layout, heading, visible_columns):
        group = panel(layout, margins=(1, 1, 1, 1))
        head = panel(group, "columnTitles", (14, 0, 14, 0))
        head.parentWidget().setMinimumHeight(32)
        caption = label(heading, "column")
        caption.setWordWrap(True)
        columns = controls(head, caption)
        columns.setSpacing(0)
        columns.setStretch(0, 1)
        for col in visible_columns:
            item = label("Record" if col == 1 else "Share", "column")
            item.setAlignment(Qt.AlignCenter)
            item.setFixedWidth(82)
            columns.addWidget(item)
        for key, detail in DETAILS.items():
            divider(group)
            title = LABELS[key]
            field = panel(group, "field", (14, 7, 14, 7))
            field.parentWidget().setMinimumHeight(40)
            row = QHBoxLayout()
            row.setSpacing(0)
            field.addLayout(row)
            names = QVBoxLayout()
            names.setSpacing(1)
            row.addLayout(names, 1)
            names.addWidget(label(title, "fieldName"))
            if 1 in visible_columns or key == "log":
                names.addWidget(label(detail))
            for col in visible_columns:
                boxes = self.record if col == 1 else self.share
                box = check("", False,
                            lambda value, k=key, c=col: self.change(k, c, value))
                box.setAccessibleName(("Record " if col == 1 else "Share ") + title)
                box.setAccessibleDescription(detail)
                boxes[key] = box
                cell = QFrame()
                cell.setFixedWidth(82)
                center = QHBoxLayout(cell)
                center.setContentsMargins(0, 0, 0, 0)
                center.addWidget(box, 0, Qt.AlignCenter)
                row.addWidget(cell)
        return caption

    def build_preferences(self, layout):
        if self.game:
            layout.addWidget(label("Choose when the tracker runs and how you hear about updates.", "lead"))
        box = panel(layout)
        self.startup = check("Start when I sign in", self.config["startup"], self.refresh)
        self.daily = check("Check for tracker updates daily", True if self.game else self.config["daily"])
        first = panel(box, "setting", (16, 16, 16, 16), 6)
        first.addWidget(self.startup)
        if self.game:
            first.addWidget(label("Run in the background so the tracker is ready when you start a game."))
        divider(box)
        second = panel(box, "setting", (16, 16, 16, 16), 6)
        second.addWidget(self.daily)
        self.update = label("The tracker checks GitHub and notifies you of new releases. "
                            "You download and install updates yourself.")
        if self.game:
            second.addWidget(self.update)
            return
        divider(box)
        version = panel(box, "setting", (14, 12, 14, 12))
        controls(version, label("cbrew Tracker " + VERSION, "section"), None, button("Check now", updates.check))
        version.addWidget(self.update)
        updates.message.connect(self.update.setText)
        compatibility = panel(layout, margins=(14, 12, 14, 12), spacing=8)
        health = label(self.health or "Waiting for game launch")
        health.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        controls(compatibility, label("Game compatibility", "section"), health).setStretch(1, 1)
        divider(compatibility)
        compatibility.addWidget(label("The tracker checks the game files every two minutes and attempts "
                                      "repair after the game and updater close.", "fieldName"))
        self.quit_button = button("Quit tracker", lambda: self.done(self.QUIT))
        controls(layout, button("Preview support report", self.preview_report), None, self.quit_button)
        self.report = panel(layout, "report", spacing=8)
        self.report.addWidget(label(self.report_text(), "summary"))
        controls(self.report, None, button("Copy support report", self.support))
        self.report.parentWidget().hide()

    def build_review(self, layout):
        layout.addWidget(label("Use Back to make changes. Finish setup applies these choices.", "lead"))
        box = panel(layout)
        self.review_values = []
        for name in ("Game folder", "Record", "Share", "Start at sign-in", "Daily checks"):
            if self.review_values:
                divider(box)
            line = panel(box, "setting", (14, 11, 14, 11))
            key = label(name, "column")
            key.setFixedWidth(120)
            value = label("", "fieldName")
            controls(line, key, value).setStretch(1, 1)
            self.review_values.append(value)
        self.summary = label("", "summary")
        layout.addWidget(self.summary)

    def update_review(self):
        local = self.config["record"]
        recorded = [LABELS[k] for k in ("log", "elo") if k in local]
        if "deckinfo" in local and "decklist" in local:
            recorded.append(LABELS["deckinfo"])
        elif "decklist" in local:
            recorded.append("Cards only")
        elif "deckinfo" in local:
            recorded.append("Deck details without cards")
        recipients = [row.server["url"] + "\n" + row.fields.text() for row in self.rows
                      if self.online.isChecked() and row.server["enabled"] and prefs.has_selection(row.server)]
        values = (self.game, " · ".join(recorded) or "Off", "\n\n".join(recipients) or "Off",
                  "On" if self.startup.isChecked() else "Off", "On" if self.daily.isChecked() else "Off")
        for item, value in zip(self.review_values, values):
            item.setText(value)

    def show_step(self, step):
        self.waiting.stop()
        self.step = step
        self.step_number.setText(f"Step {step + 1} of {len(self.pages)}")
        self.title.setText(self.TITLES[step])
        self.online.setVisible(step == self.SHARE)
        for i, page in enumerate(self.pages):
            page.setVisible(i == step)
            item, track = self.steps[i]
            selected(item, i == step)
            selected(track, i <= step)
            item.setText(("✓  " if i < step else f"{i + 1}  ") + self.STEPS[i])
        self.back.setVisible(step > self.GAME)
        self.save.setText("Finish setup" if step == self.REVIEW else "Next →")
        self.refresh()
        self.area.verticalScrollBar().setValue(0)

    def advance(self):
        if self.game and self.step < self.REVIEW:
            self.show_step(self.step + 1)
        else:
            self.finish()

    def reject(self):
        self.waiting.stop()
        super().reject()

    def show_preferences(self, show):
        self.preferences.setVisible(bool(show))
        self.matches.setVisible(not show)
        self.area.verticalScrollBar().setValue(0)

    def choose_game(self):
        self.waiting.stop()
        mac = sys.platform == "darwin"
        path, _ = QFileDialog.getOpenFileName(self, "Choose Pokémon TCG Live",
            "/Applications" if mac else str(Path.home()), "Applications (*.app)" if mac else "Game (*.exe)")
        if path:
            app_path = Path(path)
            data = app_path / "Contents/Resources/Data" if mac else app_path.with_name(app_path.stem + "_Data")
            self.game = str(data)
            self.folder.set_game(self.game)
            self.refresh()

    def report_text(self):
        return (f"cbrew Tracker {VERSION} / {sys.platform} / Python {sys.version.split()[0]} / "
                f"{self.health or 'Setup in progress'}")

    def preview_report(self):
        frame = self.report.parentWidget()
        frame.setVisible(frame.isHidden())

    def support(self):
        QApplication.clipboard().setText(self.report_text())
        self.message("Support report copied. No paths, usernames or keys included.")

    def message(self, text):
        self.issue.setText(text)
        self.issue.setVisible(bool(text))

    def select(self, row):
        self.current = row
        self.refresh()

    def add(self):
        if not self.online.isChecked():
            for s in self.servers:
                s["enabled"] = False
        self.online.setChecked(True)
        server = dict(url="", enabled=True, share=list(self.config["record"]))
        self.servers.append(server)
        row = Destination(self, server)
        self.rows.append(row)
        self.select(row)
        row.url.setFocus()

    def remove(self, row):
        index = self.rows.index(row)
        self.rows.pop(index)
        self.servers.pop(index)
        row.frame.hide()
        row.frame.deleteLater()
        if not self.servers:
            self.online.setChecked(False)
        if row is self.current:
            self.current = next((r for r in self.rows if r.server["enabled"]),
                                self.rows[0] if self.rows else None)
        self.refresh()

    def address(self, row, text):
        row.suspended_shares.clear()
        row.server["url"] = text.strip()
        self.select(row)

    def toggle_server(self, row, value):
        row.server["enabled"] = value
        if value:
            self.current = row
        elif self.current is row:
            self.current = next((r for r in self.rows if r.server["enabled"]), row)
        self.refresh()

    def change(self, key, col, value):
        fields = prefs.OPTIONS[key]
        selected = self.config["record"] if col == 1 else self.current.server["share"]
        if value:
            selected.extend(k for k in fields if k not in selected)
            if col == 2:
                self.online.setChecked(True)
            elif self.game:
                for row in self.rows:
                    row.server["share"].extend(k for k in fields if k in row.suspended_shares)
                    row.suspended_shares.difference_update(fields)
                if self.restore_online and prefs.destinations(self.config):
                    self.online.setChecked(True)
        else:
            selected[:] = [k for k in selected if k not in fields]
            if col == 1:
                for row in self.rows:
                    share = row.server["share"]
                    if self.game:
                        row.suspended_shares.update(k for k in fields if k in share)
                    share[:] = [k for k in share if k not in fields]
                if self.game and self.online.isChecked() and not prefs.destinations(self.config):
                    self.restore_online = True
        self.refresh()

    def refresh_fields(self, current, editing):
        recorded = set(self.config["record"])
        # Keep saved choices in the model, but don't show disabled checks as active grants.
        shared = recorded.intersection(current["share"]) if editing else set()
        partial = []
        for key, fields in prefs.OPTIONS.items():
            for box, selected, column in ((self.record[key], recorded, "Record"),
                                          (self.share[key], shared, "Share")):
                chosen = selected.intersection(fields)
                if chosen and len(chosen) < len(fields):
                    box.setCheckState(Qt.PartiallyChecked)
                    detail = "cards only" if "decklist" in chosen else "deck details without cards"
                    partial.append(column + " keeps " + detail + ".")
                else:
                    box.setTristate(False)
                    box.setChecked(bool(chosen))
            allowed = recorded.issuperset(fields) or bool(shared.intersection(fields))
            self.share[key].setEnabled(editing and allowed)
        self.deck_note.setText(" ".join(partial) + " Clear a dash to turn it off. Record both to share both.")
        self.deck_note.setVisible(bool(partial))
        if self.game:
            local = [note for note in partial if note.startswith("Record")]
            self.record_note.setText(" ".join(local) + " Clear the dash and check again to record both.")
            self.record_note.setVisible(bool(local))

    def refresh(self):
        candidates = prefs.destinations(self.config)
        can_share = bool(candidates)
        if not can_share:
            self.online.setChecked(False)
        else:
            self.restore_online = False
        self.online.setEnabled(can_share)
        online = self.online.isChecked()
        if self.game and self.step == self.SHARE:
            self.save.setText("Next →" if online else "Continue without sharing →")
        active = candidates if online else []
        current = self.current.server if self.current else None
        editing = bool(current and (online or not can_share) and current["enabled"])
        errors, targets, seen = [], [], set()
        heading = "Local recording"
        for i, row in enumerate(self.rows, 1):
            item = row.server
            enabled = online and item["enabled"] and prefs.has_selection(item)
            error = ""
            name = f"destination {i}"
            if enabled:
                try:
                    url = prefs.endpoint(item["url"])
                    name = urlsplit(url).netloc
                    if url in seen:
                        error = "This destination is already enabled."
                    seen.add(url)
                    targets.append(name)
                except ValueError:
                    error = "Enter an HTTPS URL without credentials, a query or a fragment."
                if error:
                    errors.append(error)
                if row is self.current:
                    heading = "Sharing with " + name
            row.refresh(i, online, can_share, row is self.current, error)
            row.fields.setVisible(len(self.rows) > 1)
            row.edit.setVisible(len(self.rows) > 1)

        self.refresh_fields(current, editing)
        count = str(len(active)) + (" destination" if len(active) == 1 else " destinations")
        self.count.setText(count + " enabled")
        self.editing.setText(heading)
        if not self.game:
            self.state.setText(("Starts at sign-in" if self.startup.isChecked() else "Manual startup") +
                               " · " + (count if active else "Sharing off"))
        self.sharing_note.setText("Sharing includes both names, match ID, queue, format, season, seat, game version, capture method, "
                                  "name source, schema version, start time, end time, duration, result, end reason and abbreviated endings.")
        if not any(box.isChecked() for box in self.record.values()):
            summary = "Recording off. Nothing will be sent."
        elif not can_share and editing:
            summary = "Local only. Select a Share box to enable sharing. Save to apply your changes."
        elif not active:
            summary = "Local only. Nothing will be sent."
        elif errors:
            summary = "Check the highlighted destination addresses."
        else:
            summary = "New matches will go to " + ", ".join(targets) + ". No past matches."
        if active:
            summary += (" Updates at match start and finish include the tracker version and a separate "
                        "installation key for each destination.")
        if self.resume is not None and not self.resume.isChecked():
            summary = "Recording and sharing will stay paused."
        self.summary.setText(summary)
        if not online:
            if self.game and not any(box.isChecked() for box in self.record.values()):
                self.sharing_note.setText("Recording is off. Go back to select data to record before sharing.")
            elif not can_share:
                self.sharing_note.setText("Sharing is off. Select an option below to share it with both names, "
                                          "match ID, queue, format, season, seat, game version, capture method, timing, result, end reason and abbreviated endings.")
            else:
                self.sharing_note.setText("Sharing is off. Select “Enable sharing” to review saved fields and "
                                          "destinations. Until then, matches stay on this device.")

        issue = ""
        if not self.game and self.config["terms"] != prefs.TERMS:
            issue = "Run setup again to review the Terms of Use."
        elif self.game and not (Path(self.game) / "Managed/TPCI.RainierClient.dll").is_file():
            issue = "Choose the Pokémon TCG Live application with Browse."
        needs_ack = bool(self.game and not self.terms.isChecked())
        if self.game:
            if self.step < self.SHARE:
                errors = []
            if self.step == self.REVIEW:
                self.update_review()
            if self.step == self.SHARE and errors and not issue:
                issue = errors[0]
        self.message(issue)
        self.save.setEnabled(not (issue or needs_ack or errors))
        self.save.setToolTip(issue or ("Review the Terms of Use warning to continue." if needs_ack else
                                      errors[0] if errors else ""))

    def finish(self):
        if not self.save.isEnabled() or (self.game and self.step != self.REVIEW):
            self.waiting.stop()
            return
        if self.game and modinstall.game_running(self.game):
            self.message("Close the game and its updater. Setup will continue automatically.")
            self.waiting.start()
            return
        self.waiting.stop()
        try:
            if self.game:
                modinstall.preflight(self.game)
                if not modinstall.known_harmony(self.game, ROOT / "mod" / "build"):
                    raise ValueError("Another version of Harmony is installed. Check other mods first.")
            c = self.config
            c.update(terms=prefs.TERMS, online=self.online.isChecked(), daily=self.daily.isChecked(),
                     startup=self.startup.isChecked())
            if self.resume is not None:
                c["paused"] = not self.resume.isChecked()
            prefs.review(c, prefs.load())
            if self.game:
                prefs.write(HOME / "setup-pending.json", dict(c, game_data=self.game))
            else:
                prefs.write(prefs.CONFIG, c)
            self.accept()
        except Exception as exc:
            self.message(str(exc))


class Uninstall(QDialog):
    finished_removal = Signal(str)

    def __init__(self, stop_workers):
        super().__init__()
        self.setWindowTitle("Uninstall cbrew Tracker")
        self.setFixedWidth(480)
        self.busy = self.started = self.removed = False
        self.data = prefs.read(HOME / "install.json").get("game_data")
        self.missing = False
        self.stop_workers = stop_workers
        body = QVBoxLayout(self)
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(14)
        body.addWidget(label("Uninstall cbrew Tracker?", "heading"))
        body.addWidget(label("This stops recording and sharing, removes the tracker from the game "
                             "and turns off automatic startup and repair."))
        body.addWidget(label("Your history, settings, logs and cached runtimes stay on this computer. "
                             "Downloaded installers and data already sent to servers stay where they are."))
        if sys.platform == "darwin":
            body.addWidget(label("To restore the publisher’s original signature, reinstall the official game."))
        self.status = label("", "notice")
        body.addWidget(self.status)
        self.cancel = button("Cancel", self.reject)
        self.cancel.setDefault(True)
        self.confirm = button("Uninstall", self.begin)
        self.confirm.setObjectName("save")
        controls(body, None, self.cancel, self.confirm)
        self.waiting = QTimer(self)
        self.waiting.setInterval(2000)
        self.waiting.timeout.connect(self.begin)
        self.finished_removal.connect(self.completed)
        if not isinstance(self.data, str) or not Path(self.data).is_absolute():
            self.status.setText("Installation record missing. Run the uninstaller from the release ZIP.")
            self.confirm.setEnabled(False)
        elif not Path(self.data).exists():
            self.missing = True
            self.status.setText("Game folder missing. Only the desktop tracker will be removed. "
                                "If the game moved, run setup at its new location first.")
            self.confirm.setText("Remove desktop tracker")
        else:
            self.status.setText("Game folder · " + self.data)

    def reject(self):
        if not self.busy:
            self.waiting.stop()
            super().reject()

    def begin(self):
        self.confirm.setEnabled(False)
        if not self.missing and modinstall.game_running(self.data):
            self.status.setText("Close the game and updater. Removal will continue automatically.")
            self.waiting.start()
            return
        self.waiting.stop()
        self.cancel.setEnabled(False)
        self.status.setText("Removing the tracker. Keep the game closed until this finishes.")
        self.busy = self.started = True
        workers = self.stop_workers()
        threading.Thread(target=self.remove, args=(workers,)).start()

    def remove(self, workers):
        try:
            prefs.capture(None)
            for worker in workers:
                worker.join()
            deploy.remove_installed(self.data, missing=self.missing)
        except Exception as exc:
            print("Uninstall failed:", exc, flush=True)
            self.finished_removal.emit("Removal incomplete. Keep the game closed and retry, "
                                       "or use the uninstaller from the release ZIP. The tracker will exit on close.")
        else:
            self.finished_removal.emit("")

    def completed(self, error):
        self.busy = False
        self.removed = not error
        self.cancel.setText("Close")
        self.cancel.setEnabled(True)
        self.confirm.setVisible(bool(error))
        self.confirm.setText("Retry")
        self.confirm.setEnabled(bool(error))
        self.status.setText(error or ("Desktop tracker removed. Game files were unavailable." if self.missing
                                     else "Tracker removed. You can open Pokémon TCG Live again."))


class Updates(QObject):
    message = Signal(str)

    def check(self):
        self.message.emit("Checking…")
        threading.Thread(target=self._request, daemon=True).start()

    def _request(self):
        try:
            with urllib.request.urlopen(RELEASES, timeout=10) as r:
                tag = json.loads(r.read(1024 * 1024))["tag_name"].lstrip("vV")
            if not re.fullmatch(r"\d+\.\d+\.\d+", tag):
                raise ValueError()
            available = tuple(map(int, tag.split(".")))
            local = tuple(map(int, VERSION.split("-")[0].split(".")))
            newer = available > local or (available == local and "-" in VERSION)
            self.message.emit("Update available · " + tag if newer else "Up to date · " + VERSION)
        except Exception:
            self.message.emit("Update check unavailable")


updates = Updates()


class Status(QObject):
    changed = Signal(str, bool)


def app():
    instance = QApplication.instance() or QApplication(sys.argv[:1])
    instance.setApplicationName("cbrew Tracker")
    instance.setWindowIcon(logo())
    instance.setStyle("Fusion")
    if sys.platform == "win32":
        font = instance.font()
        font.setFamily("Segoe UI")
        instance.setFont(font)
    instance.setStyleSheet(STYLE)
    return instance


def reveal_dialog(dialog):
    if dialog.isMinimized() or not dialog.isVisible():
        dialog.showNormal()
    if sys.platform == "win32":
        # A launcher using SW_HIDE can leave the first dialog invisible to
        # Windows even when Qt already considers it visible.
        import ctypes
        hwnd = ctypes.c_void_p(int(dialog.winId()))
        user32 = ctypes.windll.user32
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    dialog.raise_()
    dialog.activateWindow()


def mac_menu_bar_only():
    """Make this running QApplication an accessory without modifying Python.app."""
    import ctypes
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    ptr = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
    objc.objc_getClass.restype = objc.sel_registerName.restype = ptr
    # objc_msgSend needs the exact signature of each method on Apple Silicon.
    shared = ctypes.CFUNCTYPE(ptr, ptr, ptr)(("objc_msgSend", objc))
    policy = ctypes.CFUNCTYPE(ctypes.c_bool, ptr, ptr, ctypes.c_long)(("objc_msgSend", objc))
    application = shared(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
    policy(application, objc.sel_registerName(b"setActivationPolicy:"), 1)  # Accessory


def connect_tray_menu(tray, menu, open_settings):
    if sys.platform == "darwin":
        # Qt 6.8's native menu tracking callback calls clickCount on macOS
        # system events, which aborts the process. Handle button clicks instead.
        tray.activated.connect(lambda reason: menu.popup(QCursor.pos()))
    else:
        tray.setContextMenu(menu)
        tray.activated.connect(lambda reason: open_settings() if reason == QSystemTrayIcon.Trigger else None)


def run_tray(args, monitor, health):
    gui = app()
    if sys.platform == "darwin" and gui.platformName() == "cocoa":
        mac_menu_bar_only()
    gui.setQuitOnLastWindowClosed(False)
    lock = QLockFile(str(HOME / "tray.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        if args.settings:
            (HOME / "open-settings").touch()
        return 0
    tray = QSystemTrayIcon(gui.windowIcon())
    menu = QMenu()
    status = Status()
    menu.addSection(gui.windowIcon(), "cbrew Tracker")
    summary = menu.addAction("Checking installation…")
    summary.setEnabled(False)
    sharing = menu.addAction("")
    sharing.setEnabled(False)
    stop = threading.Event()
    timer = QTimer()
    workers = []
    removed = False
    last = [None]
    window = [None]

    def notify(text):
        if not args.quiet:
            tray.showMessage("cbrew Tracker", text, QSystemTrayIcon.Warning, 10000)

    def show(text, alert):
        summary.setText(text)
        tray.setToolTip("cbrew Tracker · " + text)
        if alert and last[0] != text:
            notify(text)
        last[0] = text if alert else None

    def open_settings():
        if window[0]:
            reveal_dialog(window[0])
            return
        dialog = Settings(status=summary.text())
        window[0] = dialog
        QTimer.singleShot(0, dialog, lambda: reveal_dialog(dialog))
        result = dialog.exec()
        window[0] = None
        dialog.deleteLater()
        if result == Settings.UNINSTALL:
            uninstall()
        elif result == Settings.QUIT:
            gui.quit()
        elif result == QDialog.Accepted:
            refresh()

    def stop_workers():
        timer.stop()
        stop.set()
        return workers

    def uninstall():
        nonlocal removed
        if window[0]:
            reveal_dialog(window[0])
            return
        dialog = Uninstall(stop_workers)
        window[0] = dialog
        menu.setEnabled(False)
        QTimer.singleShot(0, dialog, lambda: reveal_dialog(dialog))
        dialog.exec()
        window[0] = None
        if dialog.started:
            removed = dialog.removed
            gui.quit()
        else:
            menu.setEnabled(True)
        dialog.deleteLater()

    def refresh():
        c = prefs.load()
        prefs.capture(c)
        if not c:
            show("Run setup again. Recording and sharing are off.", True)
            return
        enabled = prefs.destinations(c) if c["online"] else []
        sharing.setText("Recording and sharing paused" if c["paused"] else
                        f"Sharing · {len(enabled)} destination{'s' if len(enabled) != 1 else ''}"
                        if enabled else "Sharing off")
        marker = HOME / "last-update-check"
        if c["daily"] and (not marker.exists() or time.time() - marker.stat().st_mtime > 86400):
            marker.touch()
            updates.check()

    def tick():
        if (HOME / "stop-tracker").exists():
            gui.quit()
            return
        request = HOME / "open-settings"
        if request.exists():
            request.unlink(missing_ok=True)
            QTimer.singleShot(0, open_settings)
        problem = HOME / "launch-error"
        if problem.exists():
            detail = problem.read_text().strip()
            problem.unlink(missing_ok=True)
            show("Game signing or repair failed. Check installation." if detail == "repair" else
                 "Game launch failed. Start the game manually.", True)
        try:
            refresh()
        except OSError:
            show("Cannot write tracker settings. Check disk access.", True)

    status.changed.connect(show)
    menu.addSeparator()
    menu.addAction("Settings", open_settings)
    quit_action = QAction("Quit Tracker", menu)
    # Keep the exact label in the tray menu on macOS.
    quit_action.setMenuRole(QAction.MenuRole.NoRole)
    quit_action.triggered.connect(gui.quit)
    menu.addAction(quit_action)
    updates.message.connect(lambda text: notify(text) if text.startswith("Update available") else None)
    connect_tray_menu(tray, menu, open_settings)
    tray.show()
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QTimer.singleShot(0, open_settings)
    timer.timeout.connect(tick)
    if args.settings:
        QTimer.singleShot(0, open_settings)
    timer.start(3000)
    refresh()
    for target, params in ((monitor, (status.changed.emit, stop, args)), (health, (status.changed.emit, stop))):
        worker = threading.Thread(target=target, args=params, daemon=target is monitor)
        workers.append(worker)
        worker.start()
    ready = HOME / "tray.ready"
    prefs.atomic(ready, str(os.getpid()))
    try:
        return gui.exec()
    finally:
        stop.set()
        timer.stop()
        tray.hide()
        prefs.capture(None)
        ready.unlink(missing_ok=True)
        lock.unlock()
        if removed and sys.platform == "darwin":
            subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{deploy.MAC_LABEL}"],
                           capture_output=True)


if __name__ == "__main__":
    application = app()
    if len(sys.argv) == 3 and sys.argv[1] == "--setup":
        sys.exit(0 if Settings(sys.argv[2]).exec() else 2)
    sys.exit("Use the platform installer or start watch.py.")
