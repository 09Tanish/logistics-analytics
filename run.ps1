$ErrorActionPreference = "Stop"
$bin = "C:\Program Files\Microsoft Power BI Desktop\bin"
New-Item -ItemType Directory -Force shots, lib | Out-Null
foreach ($n in "microsoft.analysisservices", "microsoft.analysisservices.adomdclient") {
  $v = (Invoke-RestMethod "https://api.nuget.org/v3-flatcontainer/$n/index.json").versions | Where-Object { $_ -notmatch "-" } | Select-Object -Last 1
  "$n $v"
  Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/$n/$v/$n.$v.nupkg" -OutFile "lib\$n.zip"
  Expand-Archive "lib\$n.zip" "lib\$n" -Force
  Get-ChildItem "lib\$n\lib" | Select -Expand Name
}
Get-ChildItem lib\*\lib\net8.0\*.dll | ForEach-Object { try { Add-Type -Path $_.FullName } catch { "load: $_" } }
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
try { Set-DisplayResolution -Width 1920 -Height 1080 -Force } catch { "resolution: $_" }
function Shot($name) {
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  [System.Drawing.Graphics]::FromImage($bmp).CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
  $bmp.Save("$PWD\shots\$name.png")
}
$t = Get-Date
$p = Start-Process "$bin\PBIDesktop.exe" -ArgumentList "`"$PWD\p\olist.pbip`"" -PassThru
$port = $null
foreach ($i in 1..18) {
  Start-Sleep 10; Shot "start$i"
  $e = Get-Process msmdsrv -ErrorAction SilentlyContinue
  if ($e) { $port = (Get-NetTCPConnection -State Listen -OwningProcess $e.Id -ErrorAction SilentlyContinue | Select -First 1).LocalPort }
  "$i port=$port title=$((Get-Process PBIDesktop -ErrorAction SilentlyContinue).MainWindowTitle)"
  if ($port) { break }
}
"engine after $((Get-Date) - $t)"
foreach ($k in 1..6) {
  $s = New-Object Microsoft.AnalysisServices.Tabular.Server
  try { $s.Connect("Data Source=localhost:$port"); "databases: $($s.Databases.Count) $($s.Databases[0].Model.Tables.Count)"; if ($s.Databases.Count -and $s.Databases[0].Model.Tables.Count) { break } } catch { "connect: $_" }
  Start-Sleep 10; Shot "wait$k"
}
$m = $s.Databases[0].Model
$m.RequestRefresh([Microsoft.AnalysisServices.Tabular.RefreshType]::Full)
try { $m.SaveChanges() | Out-Null; "refreshed" } catch { "refresh: $_" }
$c = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection "Data Source=localhost:$port;Catalog=$($s.Databases[0].Name)"
$c.Open(); $q = $c.CreateCommand(); $q.CommandText = "EVALUATE SUMMARIZECOLUMNS(Orders[state], ""v"", [Value])"
$r = $q.ExecuteReader(); while ($r.Read()) { "$($r[0]) $($r[1])" }; $r.Close()
Start-Sleep 20; Shot "after"
Get-Process | Where-Object MainWindowTitle | Select Name, MainWindowTitle
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$root.FindAll("Descendants", [System.Windows.Automation.Condition]::TrueCondition) | Select -First 400 | ForEach-Object { "$($_.Current.ControlType.ProgrammaticName)|$($_.Current.Name)|$($_.Current.AutomationId)" } | Where-Object { $_ -notmatch "\|\|$" } | Set-Content shots\ui.txt
