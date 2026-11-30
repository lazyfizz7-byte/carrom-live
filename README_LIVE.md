# Carrom Pool AI - LIVE Floating Overlay APK

This is the **Pro Live Edition** you asked for (Option B).
It draws Neon lasers **ON TOP of Carrom Pool app** in real-time, like your PC emulator version.

## How it Works (vs PC)

| PC (your current) | Android Live APK (this) |
|---|---|
| `mss` grabs emulator window | `MediaProjection` + `ImageReader` grabs phone screen |
| `cv2.imshow` shows lasers in own window | `WindowManager` floating transparent `ImageView` + `Canvas` draws lasers over ANY app |
| Mouse `selectROI` | No selection - auto full screen, board detection finds board inset |
| 100-200 FPS on i7 | ~12-15 FPS on phone (optimized, 720p, every 2nd frame) - enough for Carrom |

## What the APK does

1. App opens -> Kivy control panel
2. Grants 2 permissions: **Draw over other apps** + **Record Screen**
3. Tap **START LIVE** -> transparent overlay window appears (TYPE_APPLICATION_OVERLAY)
4. Press HOME -> Open Carrom Pool -> lasers float over board live, updating as you drag arrow
5. Return to app -> **STOP** to hide overlay

## Build Steps (Same as before, but bigger)

### Google Colab (Easiest, 20-30 mins)

1. Upload this `carrom-pool-android-live` folder to Drive
2. Open https://colab.research.google.com -> New Notebook -> paste:

```bash
!pip install buildozer cython==0.29.33
!sudo apt update -qq && sudo apt install -y openjdk-17-jdk zip unzip autoconf libtool pkg-config zlib1g-dev libncurses5-dev cmake libffi-dev libssl-dev
%cd /content/drive/MyDrive/carrom-pool-android-live
!buildozer -v android debug
```

3. APK at `bin/carrompoolailive-2.0-debug.apk` -> Download -> Install

Allow **Draw over other apps** when asked (takes you to Settings).

### First Run on Phone

1. Install APK -> Open **Carrom Pool AI Live**
2. Tap **1️⃣ Overlay Permission** -> Enable -> Back
3. Tap **2️⃣ Screen Record Perm** -> **ALLOW** (must do each reboot)
4. Tap **👁️ Test Overlay** -> you should see YELLOW/GREEN X over screen -> means overlay works -> Tap STOP
5. Open Carrom Pool -> aim a shot -> quickly switch back to AI app -> Tap **🔴 START LIVE**
6. Press HOME, reopen Carrom Pool -> lasers float live!

**Tip:** For best detection, set Carrom Pool to 60 FPS, brightness high, board zoomed.

## Permissions Explained

- `SYSTEM_ALERT_WINDOW` - "Display over other apps" - lets lasers float over game (you grant via Settings)
- `FOREGROUND_SERVICE` - keeps AI running when you switch to game (notification shows "Floating laser is active")
- `POST_NOTIFICATIONS` - Android 13 needs this for foreground service notification

## Performance & Battery

- Processing 720p at ~12-15 FPS, ~250ms latency. Good for Carrom (not FPS game)
- Phone will warm up - normal for OpenCV
- If laggy: lower screen resolution in phone Display settings, or edit `live_overlay.py` `self.width=540`

## Troubleshooting

- **Overlay not showing:** Check Settings -> Apps -> Carrom Pool AI Live -> Display over other apps = Allowed. Some Xiaomi/Oppo need extra "Floating window" permission in Security app.
- **Black screen in overlay:** MediaProjection not granted. Tap 2️⃣ again and ALLOW. Some phones need to reboot after granting.
- **App crashes on START:** Check `adb logcat | grep python` - usually missing permission. Re-grant both.
- **No laser lines:** Make sure red aim arrow is visible and dragged. In `READY` state (no drag) lasers are hidden by design (like PC). Also ensure board is fully visible, not cropped by notch.
- **Buildozer error `opencv` recipe not found:** Change `requirements = ... opencv` to `opencv-python` in buildozer.spec, clean with `buildozer android clean`
- **Notification not showing on Android 13:** Grant Notification permission when asked, else service killed.

## Fallback Modes

- If live capture fails, app auto falls back to **Screenshot Analyzer** (same as previous APK) - tap 📁 Analyze Screenshot, pick gallery image, see lasers instantly. No permissions needed.

## Want even better?

- **Pure Kotlin overlay** (faster, 30 FPS) - I can give you Android Studio project where Kotlin does capture/overlay and calls your Python `board_detector.py` via Chaquopy. Say "Make Kotlin version" if you want.

## Quick Test without Building

- Copy this folder to phone, install **Pydroid 3**, `pip install kivy opencv-python numpy plyer pyjnius`, run `main.py` - mock overlay will show (no real floating on PC, but logic tested).

