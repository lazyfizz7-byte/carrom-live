[app]

title = Carrom Pool AI Live
package.name = carrompoolailive
package.domain = com.banuja.carrompoolailive
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
source.include_patterns = board_detector.py,shot_calculator.py,live_overlay.py,sample*.png
version = 2.0

requirements = python3,kivy,numpy,pillow,plyer,pyjnius,opencv

orientation = portrait
services = CarromLiveService:live_service.py:foreground:sticky

android.permissions = SYSTEM_ALERT_WINDOW,FOREGROUND_SERVICE,INTERNET,READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE
android.api = 33
android.minapi = 24
android.ndk_api = 24
android.ndk = 28c
android.archs = arm64-v8a
android.allow_backup = True
android.accept_sdk_license = True

p4a.url = https://github.com/kivy/python-for-android
p4a.branch = develop
p4a.bootstrap = sdl2

[buildozer]

log_level = 2
