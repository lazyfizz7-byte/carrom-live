"""
Carrom Pool AI - foreground keep-alive service (service/main.py)

PythonActivity.start_service() in main.py launches THIS file inside the
p4a service process, with a foreground notification (title + description
passed from main.py). It only sleeps forever so Android keeps the
service slot alive while the laser overlay is live.

Real work (capture, detection, overlay drawing) happens in the activity
process: main.py / live_overlay.py / shot_calculator.py.

Note: p4a runs services in their own process, so this file cannot share
Python objects with the activity - it exists to hold the foreground
notification/service slot, exactly as declared in buildozer.spec:
    services = CarromLiveService:live_service.py:foreground:sticky
(That spec entry registers the service class; this file is the runtime
entrypoint p4a's PythonActivity.start_service() resolves.)

Stopped by PythonActivity.stop_service() when the user taps STOP.
"""

from time import sleep

# Foreground notification is created by PythonService (Java) because
# PythonActivity.start_service(..., showForegroundNotification=True).
# Keep the process alive until Android stops the service.
while True:
    sleep(30)
  
