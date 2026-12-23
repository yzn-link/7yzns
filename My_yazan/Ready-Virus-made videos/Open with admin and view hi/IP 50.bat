@echo off
net session >nul 2>&1 || (powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs" & exit /b)
start "" powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command "$p='%~f0'; $s=[IO.File]::ReadAllText($p,[Text.Encoding]::UTF8); iex $s.Substring($s.LastIndexOf('#PS#')+4)"
exit /b
#PS#
Add-Type -Name Win -Namespace Native -MemberDefinition '[DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow(); [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);'
[void][Native.Win]::ShowWindow([Native.Win]::GetConsoleWindow(), 0)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$bg    = [System.Drawing.Color]::FromArgb(28, 28, 28)
$panel = [System.Drawing.Color]::FromArgb(40, 40, 40)
$field = [System.Drawing.Color]::FromArgb(55, 55, 55)
$btnC  = [System.Drawing.Color]::FromArgb(0, 120, 212)
$line  = [System.Drawing.Color]::FromArgb(70, 70, 70)
$white = [System.Drawing.Color]::White
$gray  = [System.Drawing.Color]::FromArgb(170, 170, 170)

function Get-Main {
    foreach ($ad in (Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' })) {
        $ip = Get-NetIPAddress -InterfaceIndex $ad.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
              Where-Object { $_.IPAddress -notlike '169.254.*' -and $_.IPAddress -ne '127.0.0.1' } |
              Select-Object -First 1
        if ($ip) { return @{ Ad = $ad; IP = $ip } }
    }
    return $null
}

function Update-Info {
    $m = Get-Main
    if (-not $m) { $info.Text = "ما لقيت كرت شبكة فعّال"; return }
    $addr = $m.IP.IPAddress
    $ends = if ($addr.Split('.')[3] -eq '50') { 'نعم' } else { 'لا' }
    $typ  = if ($m.IP.PrefixOrigin -eq 'Manual') { 'ثابت' } else { 'ديناميكي' }
    $info.Text = "الآي بي: $addr`nينتهي بـ 50: $ends`nالحالة: $typ"
}

function Set-IP50 {
    param([string]$last)
    $m = Get-Main
    if (-not $m) { return }
    $o = $m.IP.IPAddress.Split('.')
    $new = "$($o[0]).$($o[1]).$($o[2]).$last"

    $mb = [BitConverter]::GetBytes([uint32]([math]::Pow(2, 32) - [math]::Pow(2, 32 - $m.IP.PrefixLength)))
    [Array]::Reverse($mb)
    $mask = $mb -join '.'

    $gwObj = Get-NetRoute -InterfaceIndex $m.Ad.ifIndex -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | Select-Object -First 1
    $gw = if ($gwObj) { $gwObj.NextHop } else { 'none' }

    netsh interface ip set address name="$($m.Ad.Name)" source=static address=$new mask=$mask gateway=$gw | Out-Null
}

$form = New-Object System.Windows.Forms.Form
$form.Text = "لوحة التحكم"
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.BackColor = $bg
$form.ForeColor = $white
$form.Font = New-Object System.Drawing.Font('Segoe UI', 10)
$form.ClientSize = New-Object System.Drawing.Size(340, 220)

$info = New-Object System.Windows.Forms.Label
$info.Location = New-Object System.Drawing.Point(16, 14)
$info.Size = New-Object System.Drawing.Size(308, 80)
$info.BackColor = $panel
$info.ForeColor = $white
$info.Padding = New-Object System.Windows.Forms.Padding(10, 8, 10, 8)
$form.Controls.Add($info)

$lbl = New-Object System.Windows.Forms.Label
$lbl.Text = "آخر خانة من الآي بي:"
$lbl.ForeColor = $gray
$lbl.AutoSize = $true
$lbl.Location = New-Object System.Drawing.Point(16, 108)
$form.Controls.Add($lbl)

$txt = New-Object System.Windows.Forms.TextBox
$txt.Text = "50"
$txt.MaxLength = 3
$txt.TextAlign = 'Center'
$txt.BorderStyle = 'FixedSingle'
$txt.BackColor = $field
$txt.ForeColor = $white
$txt.Location = New-Object System.Drawing.Point(16, 130)
$txt.Size = New-Object System.Drawing.Size(70, 24)
$form.Controls.Add($txt)

$btn = New-Object System.Windows.Forms.Button
$btn.Text = "Connect"
$btn.Location = New-Object System.Drawing.Point(16, 168)
$btn.Size = New-Object System.Drawing.Size(308, 36)
$btn.FlatStyle = 'Flat'
$btn.FlatAppearance.BorderSize = 0
$btn.BackColor = $btnC
$btn.ForeColor = $white
$btn.Add_Click({
    $v = $txt.Text.Trim()
    if ($v -notmatch '^\d{1,3}$' -or [int]$v -lt 1 -or [int]$v -gt 254) {
        [System.Windows.Forms.MessageBox]::Show("اكتب رقم من 1 إلى 254") | Out-Null
        return
    }
    Set-IP50 -last $v
    Start-Sleep -Seconds 2
    Update-Info
})
$form.Controls.Add($btn)

Update-Info
[void]$form.ShowDialog()