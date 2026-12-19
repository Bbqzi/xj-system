$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force classes,dex | Out-Null
$jdk='./jdk17.0.21_1/bin'
$bt='./android-15'
& "$jdk/javac.exe" --release 8 -encoding UTF-8 -classpath "android-35/android.jar;zxing.jar" -d classes Main.java Archive.java PhotoProvider.java Link.java PairUI.java
& "$jdk/jar.exe" cf compiled.jar -C classes .
& "$jdk/java.exe" -cp "$bt/lib/d8.jar" com.android.tools.r8.D8 --release --min-api 26 --lib android-35/android.jar --output dex compiled.jar zxing.jar
& "$bt/aapt2.exe" compile --dir res -o resources.zip
& "$bt/aapt2.exe" link -o raw.apk -I android-35/android.jar --manifest AndroidManifest.xml -A assets resources.zip
& "$jdk/jar.exe" uf raw.apk -C dex classes.dex
& "$bt/zipalign.exe" -f -p 4 raw.apk aligned.apk
if(!$env:FIELD_PASS -or !$env:FIELD_KEY){throw 'Provide FIELD_KEY (external keystore path) and FIELD_PASS'}
try {
& "$jdk/java.exe" -jar "$bt/lib/apksigner.jar" sign --ks "$env:FIELD_KEY" --ks-pass env:FIELD_PASS --v4-signing-enabled false --out release.apk aligned.apk
} finally { $env:FIELD_PASS=$null }
& "$jdk/java.exe" -jar "$bt/lib/apksigner.jar" verify --verbose --print-certs release.apk
& "$bt/zipalign.exe" -c 4 release.apk
& "$bt/aapt2.exe" dump badging release.apk | Select-Object -First 12
