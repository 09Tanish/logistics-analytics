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
$db = $null
foreach ($k in 1..14) {
  $s = New-Object Microsoft.AnalysisServices.Tabular.Server
  try {
    $s.Connect("Data Source=localhost:$port")
    foreach ($d in $s.Databases) { "  db $($d.Name) level=$($d.CompatibilityLevel) tables=$($d.Model.Tables.Count)"; if ($d.Model.Tables.Count) { $db = $d } }
  } catch { "connect: $_" }
  if ($db) { break }
  Start-Sleep 8; "title=$((Get-Process PBIDesktop -ErrorAction SilentlyContinue).MainWindowTitle)"
}
Shot "opened"
if ($db) {
  $m = $db.Model
  $m.RequestRefresh([Microsoft.AnalysisServices.Tabular.RefreshType]::Full)
  try { $m.SaveChanges() | Out-Null; "refreshed" } catch { "refresh: $_" }
  $c = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection "Data Source=localhost:$port;Catalog=$($db.Name)"
  $c.Open(); $q = $c.CreateCommand(); $q.CommandText = "EVALUATE SUMMARIZECOLUMNS(Customer[Customer state], ""v"", [Orders])"
  $r = $q.ExecuteReader(); while ($r.Read()) { "ROW $($r[0]) $($r[1])" }; $r.Close()
}
Start-Sleep 20; Shot "after"
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement
$root.FindAll("Children", [System.Windows.Automation.Condition]::TrueCondition) | ForEach-Object { "WINDOW $($_.Current.Name) | $($_.Current.ClassName)"; $_.FindAll("Descendants", (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button))) | Select -First 60 | ForEach-Object { "   button $($_.Current.Name) | $($_.Current.AutomationId)" } }
$enc = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object MimeType -eq "image/jpeg"
$ep = New-Object System.Drawing.Imaging.EncoderParameters 1; $ep.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter([System.Drawing.Imaging.Encoder]::Quality, [long]55)
foreach ($n in "start1", "opened", "after") {
  if (-not (Test-Path "shots\$n.png")) { continue }
  $img = [System.Drawing.Image]::FromFile("$PWD\shots\$n.png"); $ms = New-Object System.IO.MemoryStream; $img.Save($ms, $enc, $ep)
  $b = [Convert]::ToBase64String($ms.ToArray()); for ($o = 0; $o -lt $b.Length; $o += 4000) { "IMG $n " + $b.Substring($o, [Math]::Min(4000, $b.Length - $o)) }
}
