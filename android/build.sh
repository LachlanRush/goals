#!/usr/bin/env bash
# Builds the signed release APK into dist/. Needs a JDK 17+ and the Android SDK.
set -euo pipefail
cd "$(dirname "$0")"
export JAVA_HOME="${JAVA_HOME:-$HOME/Android/jdk/current}"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Android/Sdk}"
[ -f keystore.properties ] || { echo "keystore.properties missing: the APK would be unsigned (run new-app.sh to make one)" >&2; exit 1; }
./gradlew -q assembleRelease
id=$(grep '^applicationId=' app.properties | cut -d= -f2); ver=$(grep '^versionName=' app.properties | cut -d= -f2)
mkdir -p dist && cp app/build/outputs/apk/release/app-release.apk "dist/$id-$ver.apk"
echo "dist/$id-$ver.apk"
