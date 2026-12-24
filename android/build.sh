#!/usr/bin/env bash
# Builds RemoteScreen.apk without Gradle: aapt2 -> javac -> d8 -> zipalign -> apksigner.
set -euo pipefail
SDK="${ANDROID_HOME:-$HOME/Android/Sdk}"
BT="$SDK/build-tools/37.0.0"
JAR="$SDK/platforms/android-34/android.jar"
VERSION_CODE=4
VERSION_NAME=1.3
cd "$(dirname "$(readlink -f "$0")")"
[[ -f "$JAR" && -x "$BT/aapt2" ]] || { echo "Android SDK not found at $SDK (need platforms;android-34 and build-tools;37.0.0)"; exit 1; }

rm -rf build && mkdir -p build/classes build/dex build/gen
echo "• resources"
"$BT/aapt2" compile --dir res -o build/res.zip
"$BT/aapt2" link -I "$JAR" --manifest AndroidManifest.xml -o build/base.apk build/res.zip \
    --java build/gen --min-sdk-version 24 --target-sdk-version 34 \
    --version-code "$VERSION_CODE" --version-name "$VERSION_NAME"
echo "• java"
javac -nowarn --release 11 -cp "$JAR" -d build/classes $(find src build/gen -name '*.java')
echo "• dex"
"$BT/d8" --release --min-api 24 --lib "$JAR" --output build/dex $(find build/classes -name '*.class')
python3 - <<'EOF'
import shutil, zipfile
shutil.copy("build/base.apk", "build/unsigned.apk")
with zipfile.ZipFile("build/unsigned.apk", "a", zipfile.ZIP_DEFLATED) as z:
    z.write("build/dex/classes.dex", "classes.dex")
EOF
"$BT/zipalign" -f -p 4 build/unsigned.apk build/aligned.apk
echo "• sign"
if [[ ! -f release.keystore ]]; then
    keytool -genkeypair -keystore release.keystore -storepass remotescreen -keypass remotescreen \
        -alias remotescreen -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Remote Screen" >/dev/null 2>&1
fi
"$BT/apksigner" sign --ks release.keystore --ks-pass pass:remotescreen --key-pass pass:remotescreen \
    --out ../RemoteScreen.apk build/aligned.apk
rm -f ../RemoteScreen.apk.idsig
echo "✓ $(readlink -f ../RemoteScreen.apk)"
