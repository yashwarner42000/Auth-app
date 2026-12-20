[app]
title = Auth and Address
package.name = authaddress
package.domain = org.example
source.dir = .
source.include_exts = py,png
icon.filename = %(source.dir)s/icon.png
version = 1.0
requirements = python3,kivy==2.3.0,faker,tzdata,python-dateutil,six,typing_extensions
orientation = portrait
fullscreen = 0
android.archs = arm64-v8a, armeabi-v7a
android.api = 33
android.minapi = 21
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1
