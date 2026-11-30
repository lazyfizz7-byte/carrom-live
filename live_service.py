"""
live_service.py - Foreground Service for p4a
Keeps the overlay alive when app is in background.
This file is started as: `services = CarromLiveService:live_service.py:sticky`

On Android, this runs as a separate Python process with foreground notification.
"""
from time import sleep

# Minimal service - real logic is in main.py's OverlayManager
# This service just holds a foreground notification so Android doesn't kill the overlay

try:
    from jnius import autoclass
    PythonService = autoclass('org.kivy.android.PythonService')
    service = PythonService.mService

    # Create notification channel (Android 8+)
    Context = autoclass('android.content.Context')
    NotificationChannel = autoclass('android.app.NotificationChannel')
    NotificationBuilder = autoclass('android.app.Notification$Builder')
    NotificationManager = autoclass('android.app.NotificationManager')

    channel_id = "carrom_live_channel"
    channel = NotificationChannel(channel_id, "Carrom Live Overlay", NotificationManager.IMPORTANCE_LOW)
    nm = service.getSystemService(Context.NOTIFICATION_SERVICE)
    nm.createNotificationChannel(channel)

    notif = NotificationBuilder(service, channel_id) \
        .setContentTitle("Carrom Pool AI Live") \
        .setContentText("Floating laser overlay is active") \
        .setSmallIcon(service.getApplicationInfo().icon) \
        .setOngoing(True) \
        .build()

    service.startForeground(1, notif)
    print("[LiveService] Foreground notification started")

    # Keep service alive
    while True:
        sleep(5)
        print("[LiveService] heartbeat - overlay should be visible")

except Exception as e:
    print(f"[LiveService] Not on Android or error: {e}")
    # Fallback loop for testing on PC
    try:
        while True:
            sleep(5)
            print("[LiveService mock] heartbeat")
    except KeyboardInterrupt:
        pass
