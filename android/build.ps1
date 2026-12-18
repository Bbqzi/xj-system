$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$true
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force classes,dex | Out-Null
if ((Test-Path signing.dpapi) -and !(Test-Path release.p12)) { throw 'Signing keystore missing' }
$jdk='./jdk17.0.21_1/bin'
$bt='./android-15'
& "$jdk/javac.exe" --release 8 -encoding UTF-8 -classpath android-35/android.jar -d classes Main.java Archive.java PhotoProvider.java
& "$jdk/jar.exe" cf compiled.jar -C classes .
& "$jdk/java.exe" -cp "$bt/lib/d8.jar" com.android.tools.r8.D8 --release --min-api 26 --lib android-35/android.jar --output dex compiled.jar
& "$bt/aapt2.exe" compile --dir res -o resources.zip
& "$bt/aapt2.exe" link -o raw.apk -I android-35/android.jar --manifest AndroidManifest.xml -A assets resources.zip
& "$jdk/jar.exe" uf raw.apk -C dex classes.dex
& "$bt/zipalign.exe" -f -p 4 raw.apk aligned.apk
if(!(Test-Path release.p12)){
 $env:FIELD_PASS=[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
 ConvertTo-SecureString -String $env:FIELD_PASS -AsPlainText -Force | ConvertFrom-SecureString | Set-Content signing.dpapi
 & "$jdk/keytool.exe" -genkeypair -keyalg RSA -keysize 3072 -validity 12000 -alias workbench -keystore release.p12 -storetype PKCS12 -storepass:env FIELD_PASS -dname "CN=Energy Field Desk"
}else{
 $pass=Get-Content signing.dpapi | ConvertTo-SecureString
 $env:FIELD_PASS=[System.Net.NetworkCredential]::new('',$pass).Password
}
& "$jdk/java.exe" -jar "$bt/lib/apksigner.jar" sign --ks release.p12 --ks-pass env:FIELD_PASS --v4-signing-enabled false --out release.apk aligned.apk
$env:FIELD_PASS=$null
& "$jdk/java.exe" -jar "$bt/lib/apksigner.jar" verify --verbose --print-certs release.apk
& "$bt/zipalign.exe" -c 4 release.apk
& "$bt/aapt2.exe" dump badging release.apk | Select-Object -First 12
