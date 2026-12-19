$ErrorActionPreference='Stop'
$qa=Join-Path $env:LOCALAPPDATA 'Programs/EnergyDesk-QA-703'
$data=Join-Path $env:LOCALAPPDATA 'EnergyDesk-QA-703'
$setup=Join-Path $PSScriptRoot 'EnergyDesk_Setup_2.2.0.exe'
$shortcut=Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'EnergyDesk-QA-703.lnk'
$menu=Join-Path ([Environment]::GetFolderPath('Programs')) 'EnergyDesk-QA-703.lnk'
function Invoke-DeskTestProgram($exe,$arguments){
 $process=Start-Process -FilePath $exe -ArgumentList $arguments -PassThru -WindowStyle Hidden -Wait
 if($process.ExitCode -ne 0){Get-Content "$data/check.txt";throw "$exe failed $($process.ExitCode)"}
}
function Install-TestDesk {
 Invoke-DeskTestProgram $setup '/S /LAB'
 if(!(Test-Path "$qa/app/lab.flag") -or !(Test-Path $shortcut) -or !(Test-Path $menu)){throw 'missing install assets'}
 Invoke-DeskTestProgram "$qa/app/EnergyDesk.exe" '--check'
 $log=Get-Content "$data/check.txt" -Raw
 if($log -notlike 'PASS*checked-photo-backup*'){throw $log}
 $log
}
function Uninstall-TestDesk {
 if(!(Test-Path "$qa/app/lab.flag")){throw 'not test'}
 Invoke-DeskTestProgram "$qa/Uninstall.exe" '/S'
 Start-Sleep 2
 if((Test-Path "$qa/app/EnergyDesk.exe") -or (Test-Path $shortcut) -or (Test-Path $menu) -or !(Test-Path "$data/data/work/records.db")){throw 'uninstall check failed'}
 'Uninstall preserved DB, removed program and links'
}
Install-TestDesk
$identity=Get-Content "$data/workspace.json" -Raw
$pic=Get-ChildItem "$data/data/work/photos" -File -Recurse | Select-Object -First 1
$sha=(Get-FileHash $pic.FullName).Hash
Install-TestDesk
Uninstall-TestDesk
Install-TestDesk
if($identity -ne (Get-Content "$data/workspace.json" -Raw) -or $sha -ne (Get-FileHash $pic.FullName).Hash){throw 'data changed'}
'Reinstall preserved identity and photo'
Uninstall-TestDesk
