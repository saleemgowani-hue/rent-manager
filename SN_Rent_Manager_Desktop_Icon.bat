@echo off
title Jai Bajrang Niwas - Rent Manager Desktop Icon
color 0B
echo.
echo  ==================================================
echo     Jai Bajrang Niwas - Rent Manager Desktop Icon
echo     SN Softech Solutions  ^|  9993199719
echo  ==================================================
echo.
echo  Desktop par icon ban raha hai, kripya rukiye...
echo.

set "APPURL=https://rent-manager.streamlit.app"
set "ICONURL=https://raw.githubusercontent.com/saleemgowani-hue/rent-manager/main/assets/sn_rent.ico"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Continue'; $url='%APPURL%'; $dir=Join-Path $env:LOCALAPPDATA 'SNRentManager'; New-Item -ItemType Directory -Force -Path $dir | Out-Null; $ico=Join-Path $dir 'sn_rent.ico'; try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri '%ICONURL%' -OutFile $ico } catch { Write-Host 'Icon download nahi hua, browser ka icon lagega.' }; $cands=@((Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'), (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'), (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe'), (Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'), (Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe')); $br=$cands | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1; $desk=[Environment]::GetFolderPath('Desktop'); $sh=New-Object -ComObject WScript.Shell; foreach ($folder in @($desk, (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))) { $s=$sh.CreateShortcut((Join-Path $folder 'Jai Bajrang Niwas Rent Manager.lnk')); if ($br) { $s.TargetPath=$br; $s.Arguments='--app='+$url; $s.WorkingDirectory=(Split-Path $br) } else { $s.TargetPath=(Join-Path $env:WINDIR 'explorer.exe'); $s.Arguments=$url }; if ((Test-Path $ico) -and ((Get-Item $ico).Length -gt 1000)) { $s.IconLocation=$ico+',0' } elseif ($br) { $s.IconLocation=$br+',0' }; $s.Description='Jai Bajrang Niwas - Rental Property Management'; $s.Save() }; Write-Host ''; Write-Host 'Desktop par Jai Bajrang Niwas Rent Manager ka icon ban gaya hai.' -ForegroundColor Green"

echo.
echo  Ab Desktop par "Jai Bajrang Niwas Rent Manager" icon par double-click karke app kholein.
echo.
set /p OPENNOW= App abhi kholna hai? (Y/N): 
if /i "%OPENNOW%"=="Y" start "" "%APPURL%"
echo.
echo  Dhanyavad!
timeout /t 3 >nul
exit /b
