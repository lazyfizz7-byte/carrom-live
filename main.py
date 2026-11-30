"""
Carrom Pool AI - LIVE FLOATING LASER OVERLAY - v2.1

  * One-tap START LIVE flow with permission status chips
  * Real screen capture -> full-screen neon laser overlay
  * IN-GAME POPUP: draggable control panel appears over the game while
    LIVE is on - toggle 🔥 aim laser / 🪙 coin path / 👻 ghost ball /
    🛡 deflection / HUD on or off without leaving the game
  * Same toggles live in the app (LASER TOOLS row) - they stay in sync
  * Foreground service keeps the session alive in background
"""

import os
import time
import threading

import cv2
import numpy as np

from kivy.app import App
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.button import Button
from kivy.uix.togglebutton import ToggleButton
from kivy.uix.label import Label
from kivy.uix.image import Image as KivyImage
from kivy.uix.popup import Popup
from kivy.graphics import Color, RoundedRectangle
from kivy.graphics.texture import Texture
from kivy.clock import Clock
from kivy.utils import platform

from board_detector import BoardDetector
from shot_calculator import ShotCalculator
from live_overlay import OverlayManager, ScreenCaptureLive

# ---------- palette ----------
CARD = (0.10, 0.10, 0.14, 1)
CARD_GREEN = (0.07, 0.13, 0.11, 1)
ACCENT = (0.0, 0.78, 0.40, 1)
GOLD = (1.0, 0.80, 0.20, 1)
DANGER = (0.85, 0.22, 0.22, 1)
MUTED = (0.55, 0.55, 0.62, 1)
TEXT = (0.90, 0.90, 0.95, 1)
TOOLS = (
    ("🔥 Aim", "laser_enabled"),
    ("🪙 Coin", "coin_enabled"),
    ("👻 Ghost", "ghost_enabled"),
    ("🛡 Defl", "deflect_enabled"),
    ("HUD", "hud_enabled"),
)


def card(widget, rgba=CARD, radius=10):
    """Rounded background card behind a widget."""
    with widget.canvas.before:
        Color(*rgba)
        widget._card_bg = RoundedRectangle(radius=[radius],
                                           pos=widget.pos, size=widget.size)

    def _upd(*_a):
        widget._card_bg.pos = widget.pos
        widget._card_bg.size = widget.size

    widget.bind(pos=_upd, size=_upd)


def cv2_to_texture(cv_img):
    buf = cv2.flip(cv_img, 0)
    buf = cv2.cvtColor(buf, cv2.COLOR_BGR2RGB)
    tex = Texture.create(size=(buf.shape[1], buf.shape[0]), colorfmt='rgb')
    tex.blit_buffer(buf.tobytes(), colorfmt='rgb', bufferfmt='ubyte')
    return tex


class Chip(Label):
    """Small status chip (OK / OFF)."""

    def __init__(self, caption='', **kw):
        super().__init__(**kw)
        self.caption = caption
        self.font_size = '10sp'
        self.size_hint_x = None
        self.width = 105
        self.halign = 'center'
        self.valign = 'middle'
        self.bind(size=self._redraw)
        self.set_state(False)

    def set_state(self, ok, detail=''):
        mark = '\u2705' if ok else '\u274c'
        text = f"{mark} {self.caption}"
        if detail:
            text += f"\n{detail}"
        self.text = text
        self.color = (0.35, 1.0, 0.55, 1) if ok else (1.0, 0.45, 0.45, 1)

    def _redraw(self, *a):
        self.text_size = (self.width - 6, None)


class ToolToggle(ToggleButton):
    """Laser tool switch - writes straight into OverlayManager flags."""

    def __init__(self, label, attr, overlay, **kw):
        kw.setdefault('font_size', '11sp')
        super().__init__(text=label, **kw)
        self.attr = attr
        self.overlay = overlay
        self.background_normal = ''
        self.background_down = ''
        self._syncing = False
        self.bind(state=self._on_state)
        self.sync_from_flags()

    def _on_state(self, *_a):
        self._paint()
        if self._syncing:
            return
        # user tapped -> flip the shared flag + refresh popup labels
        setattr(self.overlay, self.attr, self.state == 'down')
        self.overlay.refresh_controls()

    def _paint(self, *_a):
        if self.state == 'down':
            self.background_color = (0.0, 0.72, 0.38, 1)
            self.color = (1, 1, 1, 1)
        else:
            self.background_color = (0.15, 0.15, 0.19, 1)
            self.color = MUTED

    def sync_from_flags(self):
        """Pull flag -> widget state without re-writing the flag."""
        want = 'down' if getattr(self.overlay, self.attr) else 'normal'
        if self.state != want:
            self._syncing = True
            self.state = want
            self._syncing = False
        self._paint()


def utility_button(text, color, on_press, font='10sp'):
    b = Button(text=text, font_size=font, bold=True,
               background_normal='', background_down='',
               background_color=color, color=(1, 1, 1, 1))
    b.bind(on_press=on_press)
    return b


class LiveAppLayout(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation='vertical', padding=10, spacing=7, **kwargs)
        self.detector = BoardDetector()
        self.calc = ShotCalculator()
        self.overlay = OverlayManager()
        self.capturer = ScreenCaptureLive()
        self.live_running = False
        self.live_thread = None
        self.current_board_image = None
        self.service_started = False
        self._fps = 0.0

        # ---------- header ----------
        head = BoxLayout(size_hint_y=0.05, spacing=6)
        head.add_widget(Label(
            text='[b]\U0001f3af CARROM POOL AI[/b]', markup=True,
            font_size='18sp', color=GOLD, halign='left', size_hint_x=0.62))
        badge = Label(text='LIVE LASER  v2.1', font_size='10sp',
                      color=ACCENT, halign='right', size_hint_x=0.38)
        badge.bind(size=lambda *a: setattr(badge, 'text_size', badge.size))
        head.add_widget(badge)
        self.add_widget(head)

        # ---------- permission chips ----------
        chips = GridLayout(cols=3, size_hint_y=0.07, spacing=6)
        self.chip_overlay = Chip('OVERLAY')
        self.chip_capture = Chip('CAPTURE')
        self.chip_service = Chip('SERVICE')
        for c in (self.chip_overlay, self.chip_capture, self.chip_service):
            chips.add_widget(c)
        self.add_widget(chips)

        # ---------- preview card ----------
        prev_card = BoxLayout(padding=4, size_hint_y=0.32)
        card(prev_card)
        self.preview = KivyImage(allow_stretch=True, keep_ratio=True)
        prev_card.add_widget(self.preview)
        self.add_widget(prev_card)

        # ---------- status card ----------
        st_card = BoxLayout(padding=10, size_hint_y=0.085)
        card(st_card, rgba=CARD_GREEN)
        self.status = Label(
            text='Ready. Tap START LIVE \u2014 permissions asked automatically.',
            font_size='11sp', color=TEXT, halign='left', valign='middle')
        self.status.bind(size=lambda *a: setattr(
            self.status, 'text_size', (self.status.width, None)))
        st_card.add_widget(self.status)
        self.add_widget(st_card)

        # ---------- laser tools ----------
        self.add_widget(Label(
            text='LASER TOOLS \u00b7 same switches appear in the in-game popup',
            font_size='9sp', color=MUTED, halign='left', size_hint_y=0.035))
        tools_row = BoxLayout(size_hint_y=0.07, spacing=6)
        self.toggles = [ToolToggle(label, attr, self.overlay)
                        for label, attr in TOOLS]
        for t in self.toggles:
            tools_row.add_widget(t)
        self.add_widget(tools_row)

        # ---------- utility buttons ----------
        row1 = BoxLayout(size_hint_y=0.08, spacing=6)
        row1.add_widget(utility_button(
            '\U0001f4f1 Overlay\nPermission', (0.9, 0.6, 0.1, 1),
            self.check_overlay_perm))
        row1.add_widget(utility_button(
            '\U0001f4f1 Screen\nPermission', (0.12, 0.5, 0.95, 1),
            self.request_screen_perm))
        row1.add_widget(utility_button(
            '\U0001f440 Test\nOverlay', (0.55, 0.35, 0.85, 1),
            self.test_overlay))
        row1.add_widget(utility_button(
            '\U0001f4c1 Shot\nAnalyzer', (0.2, 0.55, 0.7, 1),
            self.pick_and_analyze, font='9sp'))
        self.add_widget(row1)

        # ---------- start / stop ----------
        row2 = BoxLayout(size_hint_y=0.115, spacing=8)
        self.btn_start = Button(
            text='\U0001f7e2  START LIVE\nLasers + popup over the game',
            background_normal='', background_down='',
            background_color=(0.0, 0.72, 0.38, 1), color=(1, 1, 1, 1),
            font_size='13sp', bold=True)
        self.btn_start.bind(on_press=self.start_live)
        self.btn_stop = Button(
            text='\u23f9  STOP',
            background_normal='', background_down='',
            background_color=DANGER, color=(1, 1, 1, 1),
            font_size='13sp', bold=True)
        self.btn_stop.bind(on_press=self.stop_live)
        self.btn_stop.disabled = True
        row2.add_widget(self.btn_start)
        row2.add_widget(self.btn_stop)
        self.add_widget(row2)

        # ---------- hint ----------
        hint = Label(
            text='START \u2192 grant the 2 permissions once \u2192 press HOME \u2192 '
                 'open Carrom Pool \u2192 toggle tools from the \U0001f3af popup',
            font_size='9sp', color=MUTED, size_hint_y=0.055)
        hint.bind(size=lambda *a: setattr(hint, 'text_size',
                                          (hint.width, None)))
        self.add_widget(hint)

        self.try_load_sample()
        Clock.schedule_interval(self._refresh_chips, 0.6)

    # ------------------------------------------------------------------
    def _refresh_chips(self, dt):
        android = platform == 'android'
        self.chip_overlay.set_state(self.overlay.check_overlay_permission())
        cap_ok = self.capturer.is_capturing if android else True
        self.chip_capture.set_state(cap_ok or not self.live_running)
        svc_ok = self.service_started if android else True
        self.chip_service.set_state(svc_ok or not self.live_running)
        # keep app toggles in sync with popup taps
        for t in self.toggles:
            t.sync_from_flags()

    def try_load_sample(self):
        for name in ("sample1.png", "sample2.png", "sample.png"):
            if os.path.exists(name):
                frame = cv2.imread(name)
                if frame is not None:
                    self.current_board_image = frame
                    self.preview.texture = cv2_to_texture(frame)
                    self.status.text = (
                        f"Sample loaded: {name}\nTap \U0001f7e2 START LIVE to begin.")
                    break

    def show_popup(self, title, text):
        popup = Popup(title=title,
                      content=Label(text=text, text_size=(330, None),
                                    halign='left', font_size='12sp'),
                      size_hint=(0.9, 0.5))
        popup.open()

    # ------------------------------------------------------------------
    # Permissions
    # ------------------------------------------------------------------
    def check_overlay_perm(self, *args):
        if self.overlay.check_overlay_permission():
            self.status.text = "Overlay permission: \u2705 ready"
        else:
            self.status.text = ("Overlay permission needed \u2014 enable "
                                "'Display over other apps', then come back.")
            self.overlay.request_overlay_permission()

    def request_screen_perm(self, *args):
        if platform != 'android':
            self.status.text = "Screen permission: \u2705 (PC mock)"
            return
        self.status.text = "Asking for screen recording\u2026 tap ALLOW \U0001f449"
        self.capturer.request_media_projection(
            callback=lambda ok: Clock.schedule_once(
                lambda dt: self._on_projection(ok), 0))

    def _on_projection(self, ok):
        if ok:
            self.status.text = "Screen capture: \u2705 granted\nTap \U0001f7e2 START LIVE"
        else:
            self.status.text = "Screen recording denied \u2014 tap START again and ALLOW."

    # ------------------------------------------------------------------
    def test_overlay(self, *args):
        if not self.overlay.check_overlay_permission():
            self.check_overlay_perm()
            return
        self.overlay.show()
        self.overlay.draw_demo()
        self.status.text = ("Test overlay shown \u2014 yellow/green X + HUD chip "
                            "visible over any app.\nTap STOP to hide.")
        Clock.schedule_once(lambda dt: self._hide_test(), 6)

    def _hide_test(self):
        if not self.live_running:
            self.overlay.hide()
            self.overlay.hide_controls()

    # ------------------------------------------------------------------
    # Screenshot analyzer (offline mode)
    # ------------------------------------------------------------------
    def pick_and_analyze(self, *args):
        try:
            from plyer import filechooser
            filechooser.open_file(on_selection=self.on_pick,
                                  filters=["*.png", "*.jpg", "*.jpeg"])
        except Exception:
            self.analyze_frame(self.current_board_image)

    def on_pick(self, sel):
        if sel:
            frame = cv2.imread(sel[0])
            if frame is not None:
                self.current_board_image = frame
                self.analyze_frame(frame)
                self.preview.texture = cv2_to_texture(frame)

    def analyze_frame(self, frame):
        if frame is None:
            self.show_popup("No Image", "Pick a Carrom board screenshot first")
            return
        state = self.detector.analyze_frame(frame)
        out = self.calc.calculate_shots(frame.copy(), state)
        self.preview.texture = cv2_to_texture(out)
        self.status.text = (
            f"Analyzed: {'LOCKED' if state.is_actively_aiming else 'READY'} | "
            f"Coins: {len(state.coins)} | Striker: "
            f"{'yes' if state.striker else 'no'}")

    # ------------------------------------------------------------------
    # START / STOP LIVE  (smart one-tap flow)
    # ------------------------------------------------------------------
    def start_live(self, *args):
        if self.live_running:
            return
        if platform == 'android' and not self.overlay.check_overlay_permission():
            self.status.text = ("Step 1/2 \u2014 enable 'Display over other apps' "
                                "for this app, then tap START again.")
            self.overlay.request_overlay_permission()
            return
        if platform == 'android' and not self.capturer.is_capturing:
            self.status.text = ("Step 2/2 \u2014 tap ALLOW on the screen recording "
                                "dialog\u2026")
            self.capturer.request_media_projection(
                callback=lambda ok: Clock.schedule_once(
                    lambda dt: self._begin_live() if ok else self._proj_denied(), 0))
            return
        self._begin_live()

    def _proj_denied(self):
        self.status.text = "Screen recording denied \u2014 tap START LIVE again and ALLOW."

    def _begin_live(self):
        if self.live_running:
            return
        if not self.overlay.show():
            self.status.text = "Overlay blocked \u2014 enable permission in Settings."
            return

        # In-game control popup (laser on/off switches over the game)
        self.overlay.show_controls()

        # Foreground service: notification while the session is live
        if platform == 'android' and not self.service_started:
            try:
                PythonActivity = autoclass_service()
                PythonActivity.start_service(
                    "Carrom Pool AI Live",
                    "Floating laser overlay active", "")
                self.service_started = True
            except Exception as e:
                print(f"[service start failed: {e}]")

        self.live_running = True
        self.btn_start.background_color = (0.3, 0.3, 0.34, 1)
        self.btn_start.text = "\u25cf LIVE ON"
        self.btn_start.disabled = True
        self.btn_stop.disabled = False
        self.status.text = ("\U0001f534 LIVE \u2014 press HOME now, open Carrom Pool.\n"
                            "Popup: ≡ drag · 🔥🪙👻🛡 HUD toggles · ✕ collapse to 🎯")
        self.live_thread = threading.Thread(target=self.live_loop, daemon=True)
        self.live_thread.start()

    def stop_live(self, *args):
        self.live_running = False
        self.overlay.hide()
        self.overlay.hide_controls()
        self.capturer.stop()
        if platform == 'android' and self.service_started:
            try:
                PythonActivity = autoclass_service()
                PythonActivity.stop_service()
            except Exception as e:
                print(f"[service stop failed: {e}]")
            self.service_started = False
        self.btn_start.background_color = (0.0, 0.72, 0.38, 1)
        self.btn_start.text = "\U0001f7e2  START LIVE\nLasers + popup over the game"
        self.btn_start.disabled = False
        self.btn_stop.disabled = True
        self.status.text = "Stopped. Tap START LIVE to run again."

    # ------------------------------------------------------------------
    def live_loop(self):
        print("[LiveLoop] Started")
        frame_no = 0
        last_t = time.time()
        fps_ema = 0.0
        while self.live_running:
            try:
                frame = self.capturer.get_latest_frame_cv2()
                if frame is None:
                    time.sleep(0.05)
                    continue

                frame_no += 1
                now = time.time()
                dt = now - last_t
                last_t = now
                if dt > 0:
                    fps_ema = fps_ema * 0.85 + (1.0 / dt) * 0.15

                state = self.detector.analyze_frame(frame)
                geo = self.calc.compute_paths(frame, state)
                scale = self.capturer.scale
                status = "LOCKED \U0001f3af" if state.is_actively_aiming \
                    else "SCANNING"

                self.overlay.draw_geometry(
                    geo, scale=scale, fps=fps_ema, status_text=status)

                if frame_no % 4 == 0:
                    def update_ui(dt, f=frame, s=state, fps=fps_ema,
                                  st=status):
                        try:
                            out = self.calc.calculate_shots(f.copy(), s)
                            self.preview.texture = cv2_to_texture(out)
                            self.status.text = (
                                f"\U0001f534 LIVE {fps:4.1f} FPS | {st} | "
                                f"Coins: {len(s.coins)} | Striker: "
                                f"{'yes' if s.striker else 'no'}")
                        except Exception:
                            pass
                    Clock.schedule_once(update_ui, 0)

                time.sleep(0.04)
            except Exception as e:
                print(f"live_loop error: {e}")
                import traceback
                traceback.print_exc()
                time.sleep(0.3)
        print("[LiveLoop] Exited")


def autoclass_service():
    from jnius import autoclass
    return autoclass('org.kivy.android.PythonActivity')


class CarromLiveApp(App):
    def build(self):
        self.title = "Carrom Pool AI Live"
        from kivy.core.window import Window
        Window.clearcolor = (0.05, 0.05, 0.07, 1)
        return LiveAppLayout()

    def on_pause(self):
        return True

    def on_stop(self):
        try:
            self.root.live_running = False
            self.root.overlay.hide()
            self.root.overlay.hide_controls()
            self.root.capturer.stop()
        except Exception:
            pass


if __name__ == '__main__':
    CarromLiveApp().run()
