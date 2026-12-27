<#
.SYNOPSIS
    Opens the test copy of the Power BI project in Power BI Desktop, refreshes it, runs
    DAX queries, takes a picture of every page and tries the filters. SYNTHETIC data only.

.DESCRIPTION
        pwsh scripts/ci/powerbi/desktop.ps1 -Project copy/olist.pbip -Queries queries.json -Steps steps.json -Output results

    For a GitHub runner (Windows, 1920 x 1080, somebody signed in) with Power BI Desktop
    from winget. inline_sample.py writes the copy, validate.py the queries and
    interactions.py the steps.

    It writes to the output folder:
      results-exact.json, results-loose.json   answers for validate.py, one file for each
                                               form of the types of the MySQL connector
      <page>.png, <page>.txt                   every page as a picture and as its texts
      step-<n>.png, step-<n>.txt               the same after every click on a filter,
                                               a page button or a bar

    Every page is opened in a new Desktop window with that page in front. This takes a
    minute for each, but does not depend on clicking. The clicks come last, in one window.

    Exit code 1: the project cannot be opened or refreshed, a query failed, a page
    shows an error or lacks a visual, or a click does not give the expected values.
#>
#Requires -Version 7
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string]$Project,
    [Parameter(Mandatory)] [string]$Queries,
    [Parameter(Mandatory)] [string]$Steps,
    [Parameter(Mandatory)] [string]$Output,
    [string]$Desktop = "C:\Program Files\Microsoft Power BI Desktop\bin\PBIDesktop.exe",
    [int]$OpenSeconds = 240,
    [int]$RefreshSeconds = 300,
    [int]$PageSeconds = 120,
    [int]$StepSeconds = 30,
    [switch]$PrintImages # also into the log, as lines "IMG page base64"
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 3
$Project = (Resolve-Path $Project).Path
$Output = (New-Item -ItemType Directory -Force $Output).FullName
$Report = Join-Path (Split-Path $Project) "olist.Report"
$Problems = [System.Collections.Generic.List[string]]::new()

# Microsoft's client libraries for the engine inside Power BI Desktop.
$Libraries = @{
    "microsoft.analysisservices" = "19.120.4", "c5d5ddbf76c75fddcd230559a347274ce6d081651cac21d586894cc2b695e1aa"
    "microsoft.analysisservices.adomdclient" = "19.120.4", "b98ccfcea504c1ac49dabdf9d0f7b850e34abe3d9e96abbe4fc0420cd1f23c65"
}
# Texts that Power BI Desktop shows if a project, a refresh or a visual fails.
$ErrorTexts = "Issues were found|problem with the definition|Unable to open|Something went wrong|" +
    "Can['’]t display (the|this) visual|Couldn['’]t load the data|Error fetching data|" +
    "Something['’]s wrong with|Fix this|See details|visual has an error"
# First-run hints that cover a part of the page.
$Hints = "Collaborate and share", "Optimize your report for mobile"

# ---------------------------------------------------------------- libraries
function Import-Library {
    $folder = Join-Path ([System.IO.Path]::GetTempPath()) "powerbi-libraries"
    New-Item -ItemType Directory -Force $folder | Out-Null
    foreach ($name in $Libraries.Keys) {
        $version, $hash = $Libraries[$name]
        $file = Join-Path $folder "$name.zip"
        Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/$name/$version/$name.$version.nupkg" -OutFile $file -MaximumRetryCount 3 -RetryIntervalSec 5
        if ((Get-FileHash $file -Algorithm SHA256).Hash -ne $hash) { throw "$name $version is not the expected file" }
        Expand-Archive $file (Join-Path $folder $name) -Force
    }
    foreach ($dll in Get-ChildItem (Join-Path $folder "*/lib/net8.0/*.dll")) {
        # Both packages hold the same two shared files; the second copy is not needed.
        try { Add-Type -Path $dll.FullName } catch { Write-Host "Not loaded again: $($dll.Name)" }
    }
}

# ---------------------------------------------------------------- windows
function Get-Window([System.Diagnostics.Process]$Process) {
    $mine = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ProcessIdProperty, $Process.Id)
    [System.Windows.Automation.AutomationElement]::RootElement.FindAll("Children", $mine)
}

function Get-Element([System.Diagnostics.Process]$Process) {
    # Name and place of everything on the windows, as a screen reader would get it.
    $cache = [System.Windows.Automation.CacheRequest]::new()
    $cache.Add([System.Windows.Automation.AutomationElement]::NameProperty)
    $cache.Add([System.Windows.Automation.AutomationElement]::BoundingRectangleProperty)
    $active = $cache.Activate()
    try {
        foreach ($window in Get-Window $Process) {
            try {
                foreach ($element in $window.FindAll("Subtree", [System.Windows.Automation.Condition]::TrueCondition)) {
                    if ($element.Cached.Name) { [pscustomobject]@{ Name = $element.Cached.Name; Box = $element.Cached.BoundingRectangle } }
                }
            } catch [System.Windows.Automation.ElementNotAvailableException] { continue } # it has just closed
        }
    } finally { $active.Dispose() }
}

function Get-Text([System.Diagnostics.Process]$Process) {
    Get-Element $Process | ForEach-Object { $_.Name }
}

function Get-ErrorText([string[]]$Texts) {
    # The first error with the texts that follow it, which say what is wrong.
    for ($i = 0; $i -lt $Texts.Count; $i++) {
        if ($Texts[$i] -match $ErrorTexts) {
            return ($Texts[$i..([Math]::Min($i + 6, $Texts.Count - 1))] | Select-Object -Unique) -join " | "
        }
    }
}

function Invoke-Click([int]$X, [int]$Y, [switch]$Control) {
    [System.Windows.Forms.Cursor]::Position = [System.Drawing.Point]::new($X, $Y)
    Start-Sleep -Milliseconds 300
    if ($Control) { [PowerBiTest.Mouse]::keybd_event(0x11, 0, 0, [UIntPtr]::Zero) }
    [PowerBiTest.Mouse]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero) # left button down
    [PowerBiTest.Mouse]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero) # and up
    if ($Control) { [PowerBiTest.Mouse]::keybd_event(0x11, 0, 2, [UIntPtr]::Zero) }
}

function Close-Hint([System.Diagnostics.Process]$Process) {
    # Each hint has a small X in its upper right corner, level with its title.
    $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $button = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
    foreach ($hint in $Hints) {
        $named = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty, $hint)
        foreach ($window in Get-Window $Process) {
            $title = $window.FindFirst("Descendants", $named)
            $parent = $title
            for ($level = 0; $parent -and $level -lt 5; $level++) {
                $close = $parent.FindFirst("Descendants", $button)
                if ($close) {
                    $box, $line = $close.Current.BoundingRectangle, $title.Current.BoundingRectangle
                    # Not a button of the ribbon or of the window itself.
                    if ($box.Top -gt 40 -and [Math]::Abs($box.Top - $line.Top) -lt 40) {
                        Invoke-Click ($box.Left + $box.Width / 2) ($box.Top + $box.Height / 2)
                        Start-Sleep 1
                    }
                    break
                }
                $parent = $walker.GetParent($parent)
            }
        }
    }
}

function Save-Screen([string]$Name) {
    $area = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $picture = [System.Drawing.Bitmap]::new($area.Width, $area.Height)
    [System.Drawing.Graphics]::FromImage($picture).CopyFromScreen($area.Location, [System.Drawing.Point]::Empty, $area.Size)
    $picture.Save((Join-Path $Output "$Name.png"), [System.Drawing.Imaging.ImageFormat]::Png)
    if ($PrintImages) {
        $jpeg = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object MimeType -EQ "image/jpeg"
        $options = [System.Drawing.Imaging.EncoderParameters]::new(1)
        $options.Param[0] = [System.Drawing.Imaging.EncoderParameter]::new([System.Drawing.Imaging.Encoder]::Quality, [long]60)
        $memory = [System.IO.MemoryStream]::new()
        $picture.Save($memory, $jpeg, $options)
        $code = [Convert]::ToBase64String($memory.ToArray())
        Write-Host "::group::Picture $Name"
        for ($i = 0; $i -lt $code.Length; $i += 4000) { Write-Host "IMG $Name $($code.Substring($i, [Math]::Min(4000, $code.Length - $i)))" }
        Write-Host "::endgroup::"
    }
    $picture.Dispose()
}

# ---------------------------------------------------------------- Power BI Desktop
function Open-Project {
    # Starts Desktop and waits for the model. Returns the process, the database and its address.
    $process = Start-Process $Desktop -ArgumentList "`"$Project`"" -PassThru
    $end = (Get-Date).AddSeconds($OpenSeconds)
    $address = $null
    while ((Get-Date) -lt $end) {
        Start-Sleep 5
        if ($process.HasExited) { throw "Power BI Desktop closed itself (exit code $($process.ExitCode))" }
        $problem = Get-ErrorText @(Get-Text $process)
        if ($problem) { throw "Power BI Desktop cannot open the project: $problem" }
        $engine = Get-Process msmdsrv -ErrorAction SilentlyContinue | Sort-Object StartTime | Select-Object -Last 1
        if (-not $engine) { continue }
        $listener = Get-NetTCPConnection -State Listen -OwningProcess $engine.Id -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $listener) { continue }
        $address = "Data Source=localhost:$($listener.LocalPort);Timeout=$RefreshSeconds"
        $server = [Microsoft.AnalysisServices.Tabular.Server]::new()
        try { $server.Connect($address) } catch { continue } # it is still starting
        $database = $server.Databases | Where-Object { $_.Model -and $_.Model.Tables.Count } | Select-Object -First 1
        # The title changes from "Untitled" to the name of the project when it is open.
        $process.Refresh()
        if ($database -and $process.MainWindowTitle -and $process.MainWindowTitle -notlike "Untitled*") {
            Write-Host "Opened: $($database.Model.Tables.Count) tables"
            return @{ Process = $process; Database = $database; Address = "$address;Catalog=$($database.Name)" }
        }
        $server.Disconnect()
    }
    throw "Power BI Desktop did not open the project within $OpenSeconds seconds (engine: $address)"
}

function Close-Project($Opened) {
    # Without saving. Child processes are the engine and the browser that draws the pages.
    $Opened.Process.Kill($true)
    $Opened.Process.WaitForExit(30000) | Out-Null
    Get-Process msmdsrv -ErrorAction SilentlyContinue | Wait-Process -Timeout 30 -ErrorAction SilentlyContinue
    # The next window must not offer to recover the file.
    Get-Item (Join-Path $env:LOCALAPPDATA "Microsoft\Power BI Desktop\AutoRecovery"), (Join-Path $env:LOCALAPPDATA "Microsoft\Power BI Desktop\TempSaves") -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}

function Update-Model($Model) {
    $start = Get-Date
    $Model.RequestRefresh([Microsoft.AnalysisServices.Tabular.RefreshType]::Full)
    $result = $Model.SaveChanges()
    foreach ($part in $result.XmlaResults) {
        foreach ($message in $part.Messages) {
            Write-Host "Refresh: $($message.Description)"
            if ($message -is [Microsoft.AnalysisServices.XmlaError]) { throw "Refresh: $($message.Description)" }
        }
    }
    Write-Host ("Refreshed in {0:n1} s" -f ((Get-Date) - $start).TotalSeconds)
}

function Get-ModelInfo($Model) {
    # What the engine made of the TMDL files, for validate.py.
    $tables = foreach ($table in $Model.Tables) {
        [ordered]@{
            name = $table.Name
            dataCategory = "$($table.DataCategory)"
            partitions = @(foreach ($part in $table.Partitions) {
                [ordered]@{ name = $part.Name; mode = "$($part.Mode)"; state = "$($part.State)"; error = "$($part.ErrorMessage)" }
            })
            columns = @(foreach ($column in $table.Columns) {
                if ("$($column.Type)" -eq "RowNumber") { continue }
                [ordered]@{
                    name = $column.Name; dataType = "$($column.DataType)"; isKey = [bool]$column.IsKey; isHidden = [bool]$column.IsHidden
                    summarizeBy = "$($column.SummarizeBy)"; state = "$($column.State)"; error = "$($column.ErrorMessage)"
                }
            })
            measures = @(foreach ($measure in $table.Measures) {
                [ordered]@{ name = $measure.Name; dataType = "$($measure.DataType)"; state = "$($measure.State)"; error = "$($measure.ErrorMessage)" }
            })
        }
    }
    $relationships = foreach ($item in $Model.Relationships) {
        [ordered]@{
            from = "$($item.FromTable.Name)[$($item.FromColumn.Name)]"; to = "$($item.ToTable.Name)[$($item.ToColumn.Name)]"
            fromCardinality = "$($item.FromCardinality)"; toCardinality = "$($item.ToCardinality)"
            crossFilter = "$($item.CrossFilteringBehavior)"; active = [bool]$item.IsActive; state = "$($item.State)"
        }
    }
    @{ tables = @($tables); relationships = @($relationships) }
}

function ConvertTo-Plain($Value) {
    # Numbers keep all their digits in JSON; dates become ISO texts.
    if ($null -eq $Value -or $Value -is [DBNull]) { return $null }
    if ($Value -is [DateTime]) { return $Value.ToString("s") }
    return $Value
}

function Invoke-Query([string]$Address, $List) {
    $connection = [Microsoft.AnalysisServices.AdomdClient.AdomdConnection]::new($Address)
    $connection.Open()
    $start = Get-Date
    try {
        foreach ($query in $List) {
            $answer = [ordered]@{ id = $query.id; rows = [System.Collections.Generic.List[object]]::new(); error = $null }
            $reader = $null
            try {
                $command = $connection.CreateCommand()
                $command.CommandText = $query.dax
                $command.CommandTimeout = 60
                $reader = $command.ExecuteReader()
                while ($reader.Read()) {
                    $row = [object[]]::new($reader.FieldCount)
                    for ($i = 0; $i -lt $row.Length; $i++) { $row[$i] = ConvertTo-Plain $reader.GetValue($i) }
                    $answer.rows.Add($row)
                }
            } catch {
                $answer.error = $_.Exception.GetBaseException().Message
                Write-Host "Query failed: $($query.id): $($answer.error)"
                $Problems.Add("query $($query.id)")
            } finally { if ($reader) { $reader.Dispose() } }
            $answer
        }
    } finally { $connection.Close() }
    Write-Host ("{0} queries in {1:n1} s" -f $List.Count, ((Get-Date) - $start).TotalSeconds)
}

function Save-Answer($Opened, $List, [string]$Name) {
    $answers = @(Invoke-Query $Opened.Address $List)
    $server = [Microsoft.AnalysisServices.Tabular.Server]::new() # a new connection sees the states after the refresh
    $server.Connect($Opened.Address)
    $result = [ordered]@{ model = Get-ModelInfo $server.Databases.GetByName($Opened.Database.Name).Model; queries = $answers }
    $server.Disconnect()
    ConvertTo-Json -InputObject $result -Depth 10 -Compress | Set-Content (Join-Path $Output "results-$Name.json") -Encoding utf8
}

# ---------------------------------------------------------------- pages
function Get-PageTitle([string]$Page) {
    # The titles that the page must show, from the files of its visuals.
    foreach ($file in Get-ChildItem (Join-Path $Report "definition/pages/$Page/visuals/*/visual.json")) {
        $visual = Get-Content $file -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
        if (-not $visual.ContainsKey("visual")) { continue } # a group
        $objects = $visual.visual["visualContainerObjects"]
        if (-not $objects -or -not $objects["title"]) { continue }
        $title = $objects["title"][0]["properties"]
        if ($title["show"] -and $title["show"]["expr"]["Literal"]["Value"] -eq "true" -and $title["text"]) {
            $literal = $title["text"]["expr"]["Literal"]["Value"]
            if ($literal) { $literal.Trim("'").Replace("''", "'") }
        }
    }
}

function Open-Page([string]$Page) {
    # Opens the project with this page in front, refreshes it and waits for its visuals.
    $file = Join-Path $Report "definition/pages/pages.json"
    $pages = Get-Content $file -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $pages["activePageName"] = $Page
    ConvertTo-Json -InputObject $pages -Depth 10 | Set-Content $file -Encoding utf8NoBOM
    $titles = @(Get-PageTitle $Page)
    $opened = Open-Project
    try {
        Update-Model $opened.Database.Model
        $end = (Get-Date).AddSeconds($PageSeconds)
        do {
            Start-Sleep 5
            $all = @(Get-Text $opened.Process) -join "`n"
            $missing = @($titles | Where-Object { -not $all.Contains($_) })
        } while ($missing -and (Get-Date) -lt $end)
        Start-Sleep 10 # the last visuals may still be drawing, and the hints come late
        foreach ($attempt in 1..5) {
            if (-not (@(Get-Text $opened.Process) | Where-Object { $_ -in $Hints })) { break }
            Close-Hint $opened.Process
            Start-Sleep 2
        }
        foreach ($title in $missing) { $Problems.Add("page ${Page}: no visual with the title '$title'") }
        Write-Host "Page ${Page}: $($titles.Count - $missing.Count) of $($titles.Count) titles"
        return $opened
    } catch { Close-Project $opened; throw }
}

function Save-Page($Opened, [string]$Name) {
    # The picture and the texts of what is on the screen now, and any error in it.
    $texts = @(Get-Text $Opened.Process)
    $texts | Set-Content (Join-Path $Output "$Name.txt") -Encoding utf8
    Save-Screen $Name
    foreach ($hint in $Hints) { if ($hint -in $texts) { $Problems.Add("${Name}: the hint '$hint' stays open") } }
    $problem = Get-ErrorText $texts
    if ($problem) { $Problems.Add("${Name}: $problem") }
}

function Test-Page([string]$Page) {
    $opened = Open-Page $Page
    try { Save-Page $opened $Page } finally { Close-Project $opened }
}

# ---------------------------------------------------------------- clicks
function Get-Center($Element) {
    [pscustomobject]@{ X = [int]($Element.Box.Left + $Element.Box.Width / 2); Y = [int]($Element.Box.Top + $Element.Box.Height / 2) }
}

function Get-Visible($Elements) {
    $Elements | Where-Object { -not $_.Box.IsEmpty -and $_.Box.Width -gt 0 -and $_.Box.Height -gt 0 }
}

function Find-Visual($Elements, [string]$AltText) {
    # A visual's name ends with its alternative text.
    $found = Get-Visible $Elements | Where-Object { $_.Name.Trim().EndsWith($AltText) } | Select-Object -First 1
    if (-not $found) { throw "the visual '$AltText' is not on the page" }
    return $found
}

function Select-Inside($Elements, $Visual) {
    $box = $Visual.Box
    foreach ($element in Get-Visible $Elements) {
        $point = Get-Center $element
        if ($element.Name -ne $Visual.Name -and $point.X -ge $box.Left -and $point.X -le $box.Right -and $point.Y -ge $box.Top -and $point.Y -le $box.Bottom) { $element }
    }
}

function Invoke-Slicer($Process, $Step) {
    # Opens the list below the slicer, clicks the value and closes the list again.
    $elements = @(Get-Element $Process)
    $visual = Find-Visual $elements $Step.visual
    $field = Select-Inside $elements $visual | Sort-Object { (Get-Center $_).Y } | Select-Object -Last 1
    if (-not $field) { throw "the slicer has no field to open" }
    $open = Get-Center $field
    Invoke-Click $open.X $open.Y
    $end = (Get-Date).AddSeconds(15)
    do {
        Start-Sleep 1
        $value = Get-Visible @(Get-Element $Process) | Where-Object {
            $_.Name -ceq $Step.name -and $_.Box.Top -ge $visual.Box.Bottom - 5 -and $_.Box.Bottom -le $visual.Box.Bottom + 400 -and
            $_.Box.Left -ge $visual.Box.Left - 20 -and $_.Box.Right -le $visual.Box.Right + 80
        } | Select-Object -Last 1
    } while (-not $value -and (Get-Date) -lt $end)
    if (-not $value) { throw "the open slicer does not show '$($Step.name)'" }
    $point = Get-Center $value
    Invoke-Click $point.X $point.Y
    Start-Sleep 2
    Invoke-Click $open.X $open.Y
}

function Invoke-Part($Process, $Step) {
    # Clicks a page button or a bar. In Desktop, a page button needs the control key.
    $elements = @(Get-Element $Process)
    $part = Select-Inside $elements (Find-Visual $elements $Step.visual) | Where-Object { $_.Name -ceq $Step.name } | Select-Object -Last 1
    if (-not $part) { throw "'$($Step.name)' is not in the visual '$($Step.visual)'" }
    $point = Get-Center $part
    Invoke-Click $point.X $point.Y -Control:($Step.kind -eq "page")
}

function Wait-Text($Process, [string[]]$Expected) {
    # The expected texts that do not appear in time.
    $end = (Get-Date).AddSeconds($StepSeconds)
    do {
        Start-Sleep 2
        $texts = @(Get-Text $Process)
        $missing = @($Expected | Where-Object { $_ -cnotin $texts })
    } while ($missing -and (Get-Date) -lt $end)
    $missing
}

function Test-Step([string]$Page, $List) {
    # Tries the steps one after the other. Each needs the ones before it, so the first failure ends the test.
    $opened = Open-Page $Page
    try {
        $number = 0
        foreach ($step in $List) {
            $number++
            $name = "step-$number"
            try {
                if ($step.kind -eq "slicer") { Invoke-Slicer $opened.Process $step } else { Invoke-Part $opened.Process $step }
                $missing = @(Wait-Text $opened.Process $step.expect)
                if ($missing.Count -eq @($step.expect).Count - 1 -and $step.kind -eq "bar") {
                    # Nothing but the page number is right: the first click may only have selected the chart.
                    Write-Host "${name}: clicking the bar again"
                    Invoke-Part $opened.Process $step
                    $missing = @(Wait-Text $opened.Process $step.expect)
                }
                if ($missing) {
                    $there = @(Get-Text $opened.Process) -cmatch "^(Page \d+ of \d+|.+ card)$" | Select-Object -Unique
                    throw "missing: $($missing -join ' | '). On the page: $($there -join ' | ')"
                }
                Write-Host "${name}: $($step.title): $(@($step.expect).Count) texts as expected"
            } catch {
                $Problems.Add("$name ($($step.title)): $($_.Exception.Message)")
                break
            } finally { Save-Page $opened $name }
        }
    } finally { Close-Project $opened }
}

# ---------------------------------------------------------------- main
Import-Library
Add-Type -AssemblyName System.Windows.Forms, System.Drawing, UIAutomationClient, UIAutomationTypes
Add-Type -Namespace PowerBiTest -Name Mouse -MemberDefinition '[DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint x, uint y, uint data, UIntPtr info); [DllImport("user32.dll")] public static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr info);'
Set-DisplayResolution -Width 1920 -Height 1080 -Force
Write-Host "Power BI Desktop $((Get-Item $Desktop).VersionInfo.ProductVersion)"
$list = Get-Content $Queries -Raw -Encoding utf8 | ConvertFrom-Json
$clicks = Get-Content $Steps -Raw -Encoding utf8 | ConvertFrom-Json
$order = (Get-Content (Join-Path $Report "definition/pages/pages.json") -Raw -Encoding utf8 | ConvertFrom-Json).pageOrder

try {
    $opened = Open-Project
    try {
        $model = $opened.Database.Model
        Update-Model $model
        Save-Answer $opened $list "exact"
        # The same again with the other types that the MySQL connector may return.
        $function = $model.Expressions["Warehouse table"]
        $loose = $function.Expression.Replace('ConnectorTypes = "exact"', 'ConnectorTypes = "loose"')
        if ($loose -eq $function.Expression) { throw "The project is not a copy made by inline_sample.py" }
        $function.Expression = $loose
        Update-Model $model
        Save-Answer $opened $list "loose"
    } finally { Close-Project $opened }
    foreach ($page in $order) { Test-Page $page }
    Test-Step $order[0] $clicks
} catch {
    Save-Screen "error"
    Write-Host "$($_.ScriptStackTrace)"
    $Problems.Add("$($_.Exception.GetBaseException().Message)")
}

foreach ($problem in $Problems) { Write-Host "::error::$problem" }
Write-Host "$($Problems.Count) problems, $($order.Count) pages, $($clicks.Count) steps"
exit ($Problems.Count ? 1 : 0)
