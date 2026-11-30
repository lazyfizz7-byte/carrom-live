"""
live_overlay.py - REAL screen capture + full-screen neon laser overlay

Fixes over the previous version:
  * ScreenCaptureLive actually converts MediaProjection frames to numpy
    (ImageReader -> Bitmap with row-stride handling -> PNG bytes -> cv2).
  * Overlay is the FULL screen size (queryed from DisplayMetrics), so
    coordinates line up with the game 1:1.
  * Drawing runs on the Android UI thread (run_on_ui_thread).
  * Persistent HUD chip ("LIVE x FPS / SCANNING") so you always see the
    overlay is alive, plus the neon laser paths when aiming.

Safe to import on PC: everything falls back to mock mode.
"""

import threading
import time
import traceback

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

IS_ANDROID = False
try:
    from jnius import autoclass, cast, PythonJavaClass, java_method
    from android import activity as android_activity
    IS_ANDROID = True
    print("[LiveOverlay] Android detected via jnius")
except Exception as e:
    print(f"[LiveOverlay] Not on Android, running in mock mode: {e}")
    IS_ANDROID = False
    autoclass = None
    cast = None

try:
    from android.runnable import run_on_ui_thread
except Exception:
    def run_on_ui_thread(fn):
        return fn


# Java listener adapters for the floating control popup (Android only)
if IS_ANDROID:
    class _Click(PythonJavaClass):
        """android.view.View$OnClickListener -> python callable."""
        __javainterfaces__ = ['android/view/View$OnClickListener']

        def __init__(self, fn):
            super().__init__()
            self._fn = fn

        @java_method('()V')
        def onClick(self):
            try:
                self._fn()
            except Exception:
                traceback.print_exc()

    class _Touch(PythonJavaClass):
        """android.view.View$OnTouchListener -> python callable (drag/tap)."""
        __javainterfaces__ = ['android/view/View$OnTouchListener']

        def __init__(self, fn):
            super().__init__()
            self._fn = fn

        @java_method('(Landroid/view/View;Landroid/view/MotionEvent;)Z')
        def onTouch(self, view, event):
            try:
                return bool(self._fn(view, event))
            except Exception:
                traceback.print_exc()
                return False
else:
    _Click = None
    _Touch = None


def get_screen_size():
    """Real screen size in pixels (w, h)."""
    if not IS_ANDROID:
        return (720, 1280)
    try:
        PythonActivity = autoclass('org.kivy.android.PythonActivity')
        ctx = PythonActivity.mActivity
        DisplayMetrics = autoclass('android.util.DisplayMetrics')
        dm = DisplayMetrics()
        try:
            wm = ctx.getWindowManager()
            wm.getDefaultDisplay().getRealMetrics(dm)
            return (int(dm.widthPixels), int(dm.heightPixels))
        except Exception:
            r = ctx.getResources().getDisplayMetrics()
            return (int(r.widthPixels), int(r.heightPixels))
    except Exception as e:
        print(f"[get_screen_size] error: {e}")
        return (720, 1280)


def _jbytes(obj):
    """pyjnius returns Java byte[] as a ByteArray wrapper -> plain bytes."""
    if isinstance(obj, (bytes, bytearray)):
        return bytes(obj)
    if hasattr(obj, 'tostring'):
        return obj.tostring()
    return bytes(obj)


class OverlayManager:
    """Full-screen transparent overlay drawn with Bitmap + Canvas."""

    def __init__(self):
        self.is_showing = False
        self.width = 720
        self.height = 1280
        self.view = None
        self.bitmap = None
        self.canvas = None
        self.window_manager = None
        self.layout_params = None
        self.image_view = None
        self._paints = {}
        self._draw_busy = False   # throttle: one queued UI draw at a time

        # Laser element on/off toggles (shared: in-app tools + popup panel)
        self.laser_enabled = True     # striker aim path (bank bounces)
        self.coin_enabled = True      # coin trajectory + pocket prediction
        self.ghost_enabled = True     # ghost-ball contact ring
        self.deflect_enabled = True   # striker deflection line
        self.hud_enabled = True       # status chip
        self._last_draw = None        # cached args -> instant redraw on toggle

        # Floating control popup state (Android)
        self._frame = None            # FrameLayout holding panel row + pill
        self._panel_row = None        # LinearLayout with toggle buttons
        self._pill = None             # collapsed 🎯 button
        self._toggle_btns = {}        # key -> Button
        self._listeners = []          # keep Java listener refs alive
        self._win_params = None
        self._controls_attached = False
        self._drag_from = None
        self._pill_dragged = False

        if IS_ANDROID:
            try:
                self._init_android()
            except Exception as e:
                print(f"[OverlayManager] Android init failed: {e}")
                traceback.print_exc()

    def _init_android(self):
        PythonActivity = autoclass('org.kivy.android.PythonActivity')
        self.context = PythonActivity.mActivity
        self.window_manager = self.context.getSystemService(
            autoclass('android.content.Context').WINDOW_SERVICE
        )

    def check_overlay_permission(self):
        if not IS_ANDROID:
            return True
        try:
            Settings = autoclass('android.provider.Settings')
            return bool(Settings.canDrawOverlays(self.context))
        except Exception as e:
            print(f"check_overlay_permission error: {e}")
            return False

    def request_overlay_permission(self):
        if not IS_ANDROID:
            print("[Mock] Would request overlay permission")
            return
        try:
            Intent = autoclass('android.content.Intent')
            Settings = autoclass('android.provider.Settings')
            Uri = autoclass('android.net.Uri')
            intent = Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                            Uri.parse("package:" + self.context.getPackageName()))
            self.context.startActivity(intent)
        except Exception as e:
            print(f"request_overlay_permission error: {e}")

    # ------------------------------------------------------------------
    def show(self, width=None, height=None):
        """Create the overlay window. Synchronous: runs the UI work on the
        Android UI thread and waits for the result (run_on_ui_thread is
        fire-and-forget and would lose the boolean return value)."""
        if self.is_showing:
            return True
        if width is None or height is None:
            width, height = get_screen_size()
        self.width, self.height = int(width), int(height)

        if not IS_ANDROID:
            print(f"[Mock Overlay] SHOW transparent overlay {self.width}x{self.height}")
            self.is_showing = True
            return True

        if not self.check_overlay_permission():
            print("[OverlayManager] No permission")
            return False

        result = {}
        done = threading.Event()

        def work():
            try:
                result['ok'] = self._show_ui()
            except Exception as e:
                print(f"[OverlayManager] show failed: {e}")
                traceback.print_exc()
                result['ok'] = False
            finally:
                done.set()

        try:
            from android.runnable import Runnable
            Runnable(work)()          # posts to the Android UI thread
        except Exception:
            work()                    # fallback: run inline
        done.wait(5.0)
        return bool(result.get('ok', False))

    def _show_ui(self):
        try:
            Bitmap = autoclass('android.graphics.Bitmap')
            BitmapConfig = autoclass('android.graphics.Bitmap$Config')
            ImageView = autoclass('android.widget.ImageView')
            Canvas = autoclass('android.graphics.Canvas')
            PixelFormat = autoclass('android.graphics.PixelFormat')
            WindowManagerLayoutParams = autoclass('android.view.WindowManager$LayoutParams')
            Gravity = autoclass('android.view.Gravity')

            self.bitmap = Bitmap.createBitmap(
                self.width, self.height, BitmapConfig.ARGB_8888)
            self.canvas = Canvas(self.bitmap)
            self.image_view = ImageView(self.context)
            self.image_view.setImageBitmap(self.bitmap)

            self.layout_params = WindowManagerLayoutParams(
                self.width, self.height,
                WindowManagerLayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManagerLayoutParams.FLAG_NOT_FOCUSABLE |
                WindowManagerLayoutParams.FLAG_NOT_TOUCHABLE |
                WindowManagerLayoutParams.FLAG_NOT_TOUCH_MODAL |
                WindowManagerLayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT
            )
            self.layout_params.gravity = Gravity.TOP | Gravity.LEFT
            self.layout_params.x = 0
            self.layout_params.y = 0

            self.window_manager.addView(self.image_view, self.layout_params)
            self.is_showing = True
            print(f"[OverlayManager] Overlay shown {self.width}x{self.height}")
            if self.hud_enabled:
                self.draw_hud(0.0, "READY")
            return True
        except Exception as e:
            print(f"[OverlayManager] _show_ui failed: {e}")
            traceback.print_exc()
            return False

    @run_on_ui_thread
    def hide(self):
        if not self.is_showing:
            return
        if not IS_ANDROID:
            print("[Mock Overlay] HIDE")
            self.is_showing = False
            return
        try:
            if self.image_view:
                self.window_manager.removeView(self.image_view)
            self.is_showing = False
            print("[OverlayManager] Overlay hidden")
        except Exception as e:
            print(f"hide error: {e}")

    # ------------------------------------------------------------------
    # Drawing primitives (all called via run_on_ui_thread) --------------
    # ------------------------------------------------------------------
    def _clear(self):
        Color = autoclass('android.graphics.Color')
        PorterDuff = autoclass('android.graphics.PorterDuff')
        self.canvas.drawColor(Color.TRANSPARENT, PorterDuff.Mode.CLEAR)

    def _paint(self, rgb, stroke_w, fill=False, text=False, text_size=0):
        Paint = autoclass('android.graphics.Paint')
        Color = autoclass('android.graphics.Color')
        p = Paint()
        p.setColor(Color.rgb(int(rgb[0]), int(rgb[1]), int(rgb[2])))
        p.setAntiAlias(True)
        if text:
            p.setTextSize(float(text_size))
            return p
        p.setStrokeWidth(float(stroke_w))
        p.setStyle(Paint.Style.FILL if fill else Paint.Style.STROKE)
        p.setStrokeCap(Paint.Cap.ROUND)
        return p

    def _line(self, p1, p2, bgr, glow_w=12, core_w=5, scale=1.0):
        """Neon line: colored glow + white core. bgr = (b, g, r) ints."""
        sx, sy = scale, scale
        rgb_glow = (bgr[2], bgr[1], bgr[0])
        self.canvas.drawLine(
            float(p1[0] * sx), float(p1[1] * sy),
            float(p2[0] * sx), float(p2[1] * sy),
            self._paint(rgb_glow, glow_w))
        self.canvas.drawLine(
            float(p1[0] * sx), float(p1[1] * sy),
            float(p2[0] * sx), float(p2[1] * sy),
            self._paint((255, 255, 255), core_w))

    def _path(self, path, bgr, scale=(1.0, 1.0), glow_w=12, core_w=5):
        if not path:
            return
        for i in range(len(path) - 1):
            a, b = path[i], path[i + 1]
            self.canvas.drawLine(
                float(a[0] * scale[0]), float(a[1] * scale[1]),
                float(b[0] * scale[0]), float(b[1] * scale[1]),
                self._paint((bgr[2], bgr[1], bgr[0]), glow_w))
            self.canvas.drawLine(
                float(a[0] * scale[0]), float(a[1] * scale[1]),
                float(b[0] * scale[0]), float(b[1] * scale[1]),
                self._paint((255, 255, 255), core_w))

    # ------------------------------------------------------------------
    @run_on_ui_thread
    def draw_demo(self):
        if not IS_ANDROID or not self.canvas:
            print("[Mock] draw_demo")
            return
        try:
            self._clear()
            self._line((0, 0), (self.width, self.height), (0, 215, 255), 14, 6)
            self._line((self.width, 0), (0, self.height), (0, 255, 0), 14, 6)
            self.draw_hud(0.0, "OVERLAY TEST")
            self.image_view.invalidate()
        except Exception as e:
            print(f"draw_demo error: {e}")

    def draw_hud(self, fps, status_text):
        """Small floating status chip (below the Android status bar)."""
        RectF = autoclass('android.graphics.RectF')
        x, y, pad = 28.0, 140.0, 18.0
        txt = f"\u25cf LIVE  {fps:4.1f} FPS   {status_text}"
        paint_txt = self._paint((255, 255, 255), 0, text=True, text_size=36.0)
        tw = paint_txt.measureText(txt)
        rect = RectF(x - pad, y, x + tw + pad, y + 36.0 + 2 * pad)
        bg = self._paint((10, 10, 16), 0, fill=True)
        self.canvas.drawRoundRect(rect, 22.0, 22.0, bg)
        border = self._paint((0, 255, 120) if "LOCK" in status_text else (255, 170, 0), 3.0)
        self.canvas.drawRoundRect(rect, 22.0, 22.0, border)
        self.canvas.drawText(txt, x, y + pad + 28.0, paint_txt)

    # ------------------------------------------------------------------
    def draw_geometry(self, geo, scale=(1.0, 1.0), fps=0.0,
                      status_text="SCANNING"):
        """Main per-frame draw entry (caller thread).

        Throttles to one queued UI-thread draw at a time - p4a's
        run_on_ui_thread reuses a single Runnable per function, so we
        must not stack posts faster than the UI thread drains them.
        """
        if not IS_ANDROID:
            print(f"[Mock overlay] draw {status_text} geo={'yes' if geo else 'no'}")
            return
        self._last_draw = (geo, scale, fps, status_text)   # for instant toggle redraw
        if not self.canvas or not self.is_showing or self._draw_busy:
            return
        self._draw_busy = True
        self._draw_ui(geo, scale, fps, status_text)

    @run_on_ui_thread
    def _draw_ui(self, geo, scale, fps, status_text):
        """Actual drawing - runs on the Android UI thread."""
        try:
            if not self.is_showing or not self.canvas:
                return
            self._clear()

            if geo:
                # Striker aim path - gold neon (up to 3 bounces)
                if self.laser_enabled:
                    self._path(geo['striker_path'], (0, 215, 255), scale,
                               glow_w=14, core_w=6)

                if geo['hit_coin'] is not None and geo['ghost_ball'] is not None:
                    potted = geo['potted_pocket'] is not None
                    rr = geo['s_radius'] * (scale[0] + scale[1]) * 0.5

                    # Coin trajectory - green when heading into a pocket
                    if self.coin_enabled:
                        self._path(geo['coin_path'],
                                   (0, 255, 0) if potted else (255, 200, 0),
                                   scale, glow_w=12, core_w=5)

                    # Striker deflection - blue, thinner
                    if self.deflect_enabled:
                        self._path(geo['deflect_path'], (255, 140, 0), scale,
                                   glow_w=8, core_w=3)

                    # Ghost ball contact ring
                    if self.ghost_enabled:
                        gx = geo['ghost_ball'][0] * scale[0]
                        gy = geo['ghost_ball'][1] * scale[1]
                        self.canvas.drawCircle(float(gx), float(gy), float(rr),
                                               self._paint((255, 255, 255), 4.0))
                        self.canvas.drawCircle(float(gx), float(gy), 8.0,
                                               self._paint((0, 255, 0), 0, fill=True))

                    # Potted pocket marker (part of coin tool)
                    if potted and self.coin_enabled:
                        px = geo['potted_pocket'][0] * scale[0]
                        py = geo['potted_pocket'][1] * scale[1]
                        self.canvas.drawCircle(float(px), float(py),
                                               float(rr * 0.9),
                                               self._paint((255, 255, 255), 0, fill=True))
                        self.canvas.drawCircle(float(px), float(py),
                                               float(rr * 1.35),
                                               self._paint((0, 255, 0), 5.0))

            if self.hud_enabled:
                self.draw_hud(fps, status_text)
            self.image_view.invalidate()
        except Exception as e:
            print(f"draw_geometry error: {e}")
            traceback.print_exc()
        finally:
            self._draw_busy = False   # allow the next frame to queue

    # ------------------------------------------------------------------
    # Floating control popup - laser on/off while the game is open ------
    # ------------------------------------------------------------------
    def show_controls(self):
        """Show the draggable laser-toggle popup over the game."""
        if not IS_ANDROID:
            print("[Mock Overlay] show_controls (laser on/off popup)")
            return
        if not self.check_overlay_permission():
            return
        self._controls_show()          # posts to UI thread

    def hide_controls(self):
        """Remove the popup (called on STOP)."""
        if not IS_ANDROID:
            print("[Mock Overlay] hide_controls")
            return
        self._controls_hide()

    def refresh_controls(self):
        """Re-sync popup button labels after in-app toggles change."""
        if not IS_ANDROID or self._frame is None:
            return
        self._controls_refresh()

    @run_on_ui_thread
    def _controls_show(self):
        try:
            if self._frame is None:
                self._build_controls()
            if self._win_params is None or self._frame is None:
                return
            self._panel_row.setVisibility(0)      # View.VISIBLE
            self._pill.setVisibility(8)           # View.GONE
            if not self._controls_attached:
                self.window_manager.addView(self._frame, self._win_params)
                self._controls_attached = True
            else:
                self.window_manager.updateViewLayout(self._frame,
                                                     self._win_params)
            self._update_toggle_buttons()
            print("[Controls] popup shown")
        except Exception as e:
            print(f"[Controls] show failed: {e}")
            traceback.print_exc()

    @run_on_ui_thread
    def _controls_hide(self):
        try:
            if self._frame is not None and self._controls_attached:
                self.window_manager.removeView(self._frame)
                self._controls_attached = False
                print("[Controls] popup hidden")
        except Exception as e:
            print(f"[Controls] hide failed: {e}")

    @run_on_ui_thread
    def _controls_refresh(self):
        try:
            self._update_toggle_buttons()
        except Exception:
            traceback.print_exc()

    def _build_controls(self):
        """Build the two-row toggle panel + collapsed 🎯 pill (UI thread)."""
        ctx = self.context
        LinearLayout = autoclass('android.widget.LinearLayout')
        FrameLayout = autoclass('android.widget.FrameLayout')
        Button = autoclass('android.widget.Button')
        Color = autoclass('android.graphics.Color')
        WMLayoutParams = autoclass('android.view.WindowManager$LayoutParams')
        PixelFormat = autoclass('android.graphics.PixelFormat')
        Gravity = autoclass('android.view.Gravity')
        View = autoclass('android.view.View')

        frame = FrameLayout(ctx)
        outer = LinearLayout(ctx)
        outer.setOrientation(LinearLayout.VERTICAL)
        row1 = LinearLayout(ctx)
        row1.setOrientation(LinearLayout.HORIZONTAL)
        row2 = LinearLayout(ctx)
        row2.setOrientation(LinearLayout.HORIZONTAL)
        outer.addView(row1)
        outer.addView(row2)
        frame.addView(outer)

        def add_btn(parent, text, on_click=None, on_drag=False):
            b = Button(ctx)
            b.setText(text)
            b.setTextSize(11.0)
            b.setAllCaps(False)
            lp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT)
            lp.setMargins(5, 5, 5, 5)
            parent.addView(b, lp)
            if on_click is not None:
                listener = _Click(on_click)
                self._listeners.append(listener)
                b.setOnClickListener(listener)
            if on_drag:
                listener = _Touch(lambda v, e: self._on_panel_drag(v, e))
                self._listeners.append(listener)
                b.setOnTouchListener(listener)
            return b

        # Row 1: drag handle + laser / coin / ghost
        add_btn(row1, "≡", on_drag=True)
        self._toggle_btns['laser'] = add_btn(
            row1, "🔥", on_click=lambda: self._toggle_flag('laser'))
        self._toggle_btns['coin'] = add_btn(
            row1, "🪙", on_click=lambda: self._toggle_flag('coin'))
        self._toggle_btns['ghost'] = add_btn(
            row1, "👻", on_click=lambda: self._toggle_flag('ghost'))
        # Row 2: deflection / HUD / close-to-pill
        self._toggle_btns['deflect'] = add_btn(
            row2, "🛡", on_click=lambda: self._toggle_flag('deflect'))
        self._toggle_btns['hud'] = add_btn(
            row2, "HUD", on_click=lambda: self._toggle_flag('hud'))
        add_btn(row2, "✕", on_click=self._collapse_controls)

        # Collapsed pill (tap to bring the panel back, drag to move)
        self._pill = Button(ctx)
        self._pill.setText("🎯")
        self._pill.setTextSize(16.0)
        self._listeners.append(_Touch(lambda v, e: self._on_pill_touch(v, e)))
        self._pill.setOnTouchListener(self._listeners[-1])
        self._pill.setVisibility(View.GONE)
        frame.addView(self._pill,
                      FrameLayout.LayoutParams(
                          FrameLayout.LayoutParams.WRAP_CONTENT,
                          FrameLayout.LayoutParams.WRAP_CONTENT))

        params = WMLayoutParams(
            WMLayoutParams.WRAP_CONTENT,
            WMLayoutParams.WRAP_CONTENT,
            WMLayoutParams.TYPE_APPLICATION_OVERLAY,
            WMLayoutParams.FLAG_NOT_FOCUSABLE,
            PixelFormat.TRANSLUCENT)
        params.gravity = Gravity.TOP | Gravity.LEFT
        params.x = 20
        params.y = 260

        self._frame = frame
        self._panel_row = outer
        self._win_params = params
        self._update_toggle_buttons()

    # -- popup button state --------------------------------------------
    def _toggle_flag(self, key):
        """Runs ON the UI thread (button click)."""
        attr = {
            'laser': 'laser_enabled',
            'coin': 'coin_enabled',
            'ghost': 'ghost_enabled',
            'deflect': 'deflect_enabled',
            'hud': 'hud_enabled',
        }[key]
        setattr(self, attr, not getattr(self, attr))
        self._update_toggle_buttons()
        # instant redraw of the current frame with the new toggles
        if self._last_draw and not self._draw_busy:
            self._draw_busy = True
            self._draw_ui(*self._last_draw)

    def _update_toggle_buttons(self):
        if not self._toggle_btns:
            return
        Color = autoclass('android.graphics.Color')
        specs = (
            ('laser', '🔥', 'laser_enabled'),
            ('coin', '🪙', 'coin_enabled'),
            ('ghost', '👻', 'ghost_enabled'),
            ('deflect', '🛡', 'deflect_enabled'),
            ('hud', 'HUD', 'hud_enabled'),
        )
        for key, emoji, attr in specs:
            b = self._toggle_btns.get(key)
            if b is None:
                continue
            on = bool(getattr(self, attr, True))
            b.setText(f"{emoji}\n{'ON' if on else 'OFF'}")
            if on:
                b.setBackgroundColor(Color.rgb(0, 140, 75))
            else:
                b.setBackgroundColor(Color.rgb(52, 52, 62))
            b.setTextColor(Color.WHITE)

    def _collapse_controls(self):
        """Hide panel row, keep the 🎯 pill (UI thread)."""
        self._panel_row.setVisibility(8)
        self._pill.setVisibility(0)

    def _expand_controls(self):
        """Pill tapped - bring the panel back (UI thread)."""
        self._panel_row.setVisibility(0)
        self._pill.setVisibility(8)

    # -- dragging -------------------------------------------------------
    def _on_panel_drag(self, view, event):
        """Drag the panel by the ≡ handle (UI thread)."""
        try:
            action = event.getAction()
            if action == 0:                       # ACTION_DOWN
                self._drag_from = (event.getRawX(), event.getRawY(),
                                   self._win_params.x, self._win_params.y)
                return True
            if action == 2 and self._drag_from:   # ACTION_MOVE
                fx, fy, px, py = self._drag_from
                self._win_params.x = int(px + (event.getRawX() - fx))
                self._win_params.y = int(py + (event.getRawY() - fy))
                self.window_manager.updateViewLayout(self._frame,
                                                     self._win_params)
                return True
            return True
        except Exception:
            traceback.print_exc()
            return False

    def _on_pill_touch(self, view, event):
        """Drag pill to move; tap (no drag) to expand the panel."""
        try:
            action = event.getAction()
            if action == 0:                        # DOWN
                self._drag_from = (event.getRawX(), event.getRawY(),
                                   self._win_params.x, self._win_params.y)
                self._pill_dragged = False
                return True
            if action == 2 and self._drag_from:    # MOVE
                fx, fy, px, py = self._drag_from
                if abs(event.getRawX() - fx) + abs(event.getRawY() - fy) > 14:
                    self._pill_dragged = True
                if self._pill_dragged:
                    self._win_params.x = int(px + (event.getRawX() - fx))
                    self._win_params.y = int(py + (event.getRawY() - fy))
                    self.window_manager.updateViewLayout(self._frame,
                                                         self._win_params)
                return True
            if action == 1:                        # UP
                if not self._pill_dragged:
                    self._expand_controls()
                return True
            return True
        except Exception:
            traceback.print_exc()
            return False


# ======================================================================
class ScreenCaptureLive:
    """MediaProjection -> ImageReader -> Bitmap -> numpy BGR frames."""

    def __init__(self, width=None, height=None):
        self.width = width      # capture width (half screen, resolved later)
        self.height = height
        self.screen_size = (720, 1280)
        self.is_capturing = False
        self.latest_frame = None
        self.frame_count = 0
        self.media_projection = None
        self.virtual_display = None
        self.image_reader = None
        self.capture_thread = None
        self._bmp = None
        self._bmp_w = 0
        self._bmp_h = 0

        # PC testing fallback
        self.sct = None
        if not IS_ANDROID:
            try:
                import mss
                self.sct = mss.mss()
                print("[ScreenCaptureLive] PC mock with mss")
            except Exception:
                print("[ScreenCaptureLive] PC mock with sample images")

    @property
    def scale(self):
        """(screen_w / capture_w, screen_h / capture_h) mapping."""
        if not self.width or not self.height:
            return (1.0, 1.0)
        return (self.screen_size[0] / float(self.width),
                self.screen_size[1] / float(self.height))

    # ------------------------------------------------------------------
    def request_media_projection(self, callback=None):
        if not IS_ANDROID:
            print("[Mock] request_media_projection - auto granted")
            if callback:
                callback(True)
            return True
        try:
            PythonActivity = autoclass('org.kivy.android.PythonActivity')
            context = PythonActivity.mActivity
            MediaProjectionManager = autoclass(
                'android.media.projection.MediaProjectionManager')
            Context = autoclass('android.content.Context')
            manager = context.getSystemService(Context.MEDIA_PROJECTION_SERVICE)
            intent = manager.createScreenCaptureIntent()

            from android import activity

            def on_result(requestCode, resultCode, data):
                print(f"[ScreenCapture] on_activity_result req={requestCode} res={resultCode}")
                if requestCode == 1001:
                    try:
                        activity.unbind(on_activity_result=on_result)
                    except Exception:
                        pass
                    if resultCode == -1:  # RESULT_OK
                        print("[ScreenCapture] MediaProjection granted!")
                        self._start_projection(resultCode, data)
                        if callback:
                            callback(True)
                    else:
                        print("[ScreenCapture] MediaProjection denied")
                        if callback:
                            callback(False)
                return True

            activity.bind(on_activity_result=on_result)
            context.startActivityForResult(intent, 1001)
            print("[ScreenCapture] Started MediaProjection permission intent")
            return True
        except Exception as e:
            print(f"request_media_projection error: {e}")
            traceback.print_exc()
            if callback:
                callback(False)
            return False

    # ------------------------------------------------------------------
    def _start_projection(self, resultCode, data):
        try:
            PythonActivity = autoclass('org.kivy.android.PythonActivity')
            context = PythonActivity.mActivity
            MediaProjectionManager = autoclass(
                'android.media.projection.MediaProjectionManager')
            Context = autoclass('android.content.Context')
            manager = context.getSystemService(Context.MEDIA_PROJECTION_SERVICE)
            self.media_projection = manager.getMediaProjection(resultCode, data)

            # Full real screen size; capture at HALF res for speed.
            self.screen_size = get_screen_size()
            sw, sh = self.screen_size
            cw = max(320, (sw // 2) & ~1)
            ch = max(320, (sh // 2) & ~1)
            self.width, self.height = cw, ch

            dpi = int(context.getResources().getDisplayMetrics().densityDpi)

            ImageReader = autoclass('android.media.ImageReader')
            # RGBA_8888 = 1, maxImages 2
            self.image_reader = ImageReader.newInstance(cw, ch, 0x1, 2)
            surface = self.image_reader.getSurface()

            self.virtual_display = self.media_projection.createVirtualDisplay(
                "CarromOverlay",
                cw, ch, dpi,
                16,  # VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR
                surface, None, None
            )
            print(f"[ScreenCapture] VirtualDisplay {cw}x{ch} @ {dpi}dpi "
                  f"(screen {sw}x{sh})")
            self.is_capturing = True
            self.capture_thread = threading.Thread(
                target=self._capture_loop, daemon=True)
            self.capture_thread.start()
        except Exception as e:
            print(f"_start_projection error: {e}")
            traceback.print_exc()

    # ------------------------------------------------------------------
    def _image_to_bgr(self, image):
        """ImageReader Image -> numpy BGR, handling rowStride padding."""
        planes = image.getPlanes()
        plane = planes[0]
        buf = plane.getBuffer()
        w = int(image.getWidth())
        h = int(image.getHeight())
        row_stride = int(plane.getRowStride())
        pix_stride = int(plane.getPixelStride())
        if pix_stride != 4:
            return None  # unexpected format

        bmp_w = row_stride // 4
        Bitmap = autoclass('android.graphics.Bitmap')
        BitmapConfig = autoclass('android.graphics.Bitmap$Config')

        if self._bmp is None or self._bmp_w != bmp_w or self._bmp_h != h:
            self._bmp = Bitmap.createBitmap(bmp_w, h, BitmapConfig.ARGB_8888)
            self._bmp_w, self._bmp_h = bmp_w, h

        # Buffer rows are row_stride apart; bitmap rowBytes == bmp_w*4
        # == row_stride, so this copies without skewing. Then crop the
        # padding columns off if any.
        self._bmp.copyPixelsFromBuffer(buf)
        out_bmp = self._bmp
        if bmp_w != w:
            out_bmp = Bitmap.createBitmap(self._bmp, 0, 0, w, h)

        # Bitmap -> PNG bytes -> numpy -> cv2 BGR
        ByteArrayOutputStream = autoclass('java.io.ByteArrayOutputStream')
        baos = ByteArrayOutputStream()
        out_bmp.compress(Bitmap.CompressFormat.PNG, 100, baos)
        data = _jbytes(baos.toByteArray())
        baos.close()

        arr = np.frombuffer(data, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return frame

    def _capture_loop(self):
        print("[ScreenCapture] Capture loop started")
        while self.is_capturing:
            try:
                image = self.image_reader.acquireLatestImage()
                if image is None:
                    time.sleep(0.01)
                    continue
                try:
                    frame = self._image_to_bgr(image)
                    if frame is not None:
                        self.latest_frame = frame
                        self.frame_count += 1
                finally:
                    image.close()
                time.sleep(0.02)  # cap ~ up to 30 fps acquisition
            except Exception as e:
                print(f"capture loop error: {e}")
                traceback.print_exc()
                time.sleep(0.2)
        print("[ScreenCapture] Capture loop exited")

    # ------------------------------------------------------------------
    def get_latest_frame_cv2(self):
        if IS_ANDROID and self.is_capturing:
            return self.latest_frame

        if not IS_ANDROID:
            if self.sct:
                try:
                    mon = self.sct.monitors[1]
                    raw = np.asarray(self.sct.grab(mon))[:, :, :3]
                    return cv2.resize(raw, (self.width or 720, self.height or 1280))
                except Exception:
                    pass
            import os
            for p in ["sample1.png", "sample2.png"]:
                if os.path.exists(p):
                    img = cv2.imread(p)
                    if img is not None:
                        return img
            return np.zeros((self.height or 1280, self.width or 720, 3),
                            dtype=np.uint8)
        return None

    # ------------------------------------------------------------------
    def stop(self):
        self.is_capturing = False
        self.latest_frame = None
        if IS_ANDROID:
            try:
                if self.virtual_display:
                    self.virtual_display.release()
                    self.virtual_display = None
                if self.media_projection:
                    self.media_projection.stop()
                    self.media_projection = None
                if self.image_reader:
                    self.image_reader.close()
                    self.image_reader = None
                self._bmp = None
            except Exception as e:
                print(f"stop error: {e}")
