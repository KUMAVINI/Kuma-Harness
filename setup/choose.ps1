# The window that asks where to install. Dot-sourced by install.ps1.

function Get-InstallText {
    # Windows in English with Korean or Chinese regional settings still gets that language.
    $langs = @((Get-UICulture).TwoLetterISOLanguageName, (Get-Culture).TwoLetterISOLanguageName)
    $lang = @($langs | Where-Object { $_ -in 'ko', 'zh' })[0]
    if ($lang -eq 'ko') {
        return @{
            Title = 'kuma-harness 설치'; Folder = '설치할 폴더'; Browse = '찾아보기...'
            Shortcut = '바탕화면에 바로가기 만들기'; Install = '설치'; Cancel = '취소'
            Note = '이미 설치한 폴더를 고르면 대화와 설정은 그대로 두고 업데이트합니다. 모델은 앱에서 따로 받습니다.'
            Free = '남은 공간: {0:N1} GB'; Pick = '설치할 폴더를 고르세요. 비어 있지 않은 폴더를 고르면 그 안에 kuma-harness 폴더를 만듭니다.'
            NotRooted = '드라이브부터 적힌 전체 경로를 입력하세요. 예: D:\kuma-harness'
            NoDrive = '그 드라이브를 찾을 수 없습니다.'
            NotEmpty = '이 폴더에는 다른 파일이 있습니다. 빈 폴더나 기존 kuma-harness 설치 폴더를 고르세요.'
            NoWrite = '이 폴더에 쓸 권한이 없습니다. 다른 폴더를 고르세요. (Program Files는 관리자 권한이 필요합니다)'
            Update = '기존 설치를 업데이트합니다.'
        }
    }
    if ($lang -eq 'zh') {
        return @{
            Title = '安装 kuma-harness'; Folder = '安装文件夹'; Browse = '浏览...'
            Shortcut = '在桌面创建快捷方式'; Install = '安装'; Cancel = '取消'
            Note = '选择已安装的文件夹将保留对话和设置并进行更新。模型需在应用中另行下载。'
            Free = '可用空间：{0:N1} GB'; Pick = '请选择安装文件夹。若选择的文件夹不为空，将在其中创建 kuma-harness 文件夹。'
            NotRooted = '请输入包含盘符的完整路径，例如 D:\kuma-harness'
            NoDrive = '找不到该驱动器。'
            NotEmpty = '该文件夹中已有其他文件。请选择空文件夹或现有的 kuma-harness 安装文件夹。'
            NoWrite = '没有写入该文件夹的权限，请选择其他文件夹。（Program Files 需要管理员权限）'
            Update = '将更新现有安装。'
        }
    }
    return @{
        Title = 'Install kuma-harness'; Folder = 'Install folder'; Browse = 'Browse...'
        Shortcut = 'Create a desktop shortcut'; Install = 'Install'; Cancel = 'Cancel'
        Note = 'Choosing an existing install updates it and keeps your chats and settings. Models are downloaded in the app.'
        Free = 'Free space: {0:N1} GB'; Pick = 'Choose where to install. If the folder is not empty, a kuma-harness folder is made inside it.'
        NotRooted = 'Enter a full path starting with a drive, for example D:\kuma-harness'
        NoDrive = 'That drive cannot be found.'
        NotEmpty = 'This folder has other files in it. Choose an empty folder or an existing kuma-harness install.'
        NoWrite = 'You cannot write to this folder. Choose another one. (Program Files needs administrator rights)'
        Update = 'The existing install will be updated.'
    }
}

function Test-IsInstall([string]$Path) {
    return Test-Path -LiteralPath (Join-Path $Path '.kuma-install')
}

function Test-IsEmptyFolder([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $true }
    return -not (Get-ChildItem -LiteralPath $Path -Force -ErrorAction SilentlyContinue | Select-Object -First 1)
}

# A folder picked in the browser: use it if it is empty or an install,
# otherwise a kuma-harness folder inside it.
function Resolve-InstallTarget([string]$Picked) {
    if ((Test-IsInstall $Picked) -or (Test-IsEmptyFolder $Picked)) { return $Picked }
    return Join-Path $Picked 'kuma-harness'
}

# The key of the problem with a typed path, or $null when it can be used.
function Test-InstallTarget([string]$Path) {
    $Path = $Path.Trim().Trim('"')
    if (-not $Path -or -not [IO.Path]::IsPathRooted($Path) -or $Path -notmatch '^[A-Za-z]:\\') { return 'NotRooted' }
    if (-not (Test-Path -LiteralPath $Path.Substring(0, 3))) { return 'NoDrive' }
    if (Test-Path -LiteralPath $Path -PathType Leaf) { return 'NotEmpty' }
    if (-not (Test-IsInstall $Path) -and -not (Test-IsEmptyFolder $Path)) { return 'NotEmpty' }
    # Can we write there? Try in the nearest folder that exists, and leave nothing behind.
    $probe = $Path
    while (-not (Test-Path -LiteralPath $probe)) { $probe = Split-Path -Parent $probe }
    $file = Join-Path $probe ('.kuma-write-test-' + [guid]::NewGuid().ToString('N'))
    try {
        [IO.File]::WriteAllText($file, '')
        Remove-Item -LiteralPath $file -Force
    } catch {
        return 'NoWrite'
    }
    return $null
}

function Get-FreeText([string]$Path, $Text) {
    try {
        $drive = New-Object IO.DriveInfo($Path.Trim().Substring(0, 1))
        if ($drive.IsReady) { return ($Text.Free -f ($drive.AvailableFreeSpace / 1GB)) }
    } catch {}
    return ''
}

function New-InstallForm([string]$Start, [bool]$Shortcut) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    [Windows.Forms.Application]::EnableVisualStyles()
    $t = Get-InstallText
    $font = New-Object Drawing.Font('Segoe UI', 10)
    $form = New-Object Windows.Forms.Form
    $form.Text = $t.Title
    $form.Font = $font
    $form.AutoScaleMode = 'Dpi'
    $form.ClientSize = New-Object Drawing.Size(560, 236)
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.StartPosition = 'CenterScreen'
    $icon = Join-Path (Split-Path -Parent $PSScriptRoot) 'kuma.ico'
    if (Test-Path -LiteralPath $icon) { $form.Icon = New-Object Drawing.Icon($icon) }

    $label = New-Object Windows.Forms.Label
    $label.Text = $t.Folder
    $label.Location = New-Object Drawing.Point(20, 18)
    $label.AutoSize = $true
    $box = New-Object Windows.Forms.TextBox
    $box.Text = $Start
    $box.Location = New-Object Drawing.Point(20, 44)
    $box.Size = New-Object Drawing.Size(410, 28)
    $browse = New-Object Windows.Forms.Button
    $browse.Text = $t.Browse
    $browse.Location = New-Object Drawing.Point(440, 42)
    $browse.Size = New-Object Drawing.Size(100, 30)
    $state = New-Object Windows.Forms.Label
    $state.Location = New-Object Drawing.Point(20, 78)
    $state.Size = New-Object Drawing.Size(520, 22)
    $state.ForeColor = [Drawing.Color]::DimGray
    $note = New-Object Windows.Forms.Label
    $note.Text = $t.Note
    $note.Location = New-Object Drawing.Point(20, 104)
    $note.Size = New-Object Drawing.Size(520, 44)
    $check = New-Object Windows.Forms.CheckBox
    $check.Text = $t.Shortcut
    $check.Checked = $Shortcut
    $check.Location = New-Object Drawing.Point(20, 152)
    $check.AutoSize = $true
    $ok = New-Object Windows.Forms.Button
    $ok.Text = $t.Install
    $ok.Location = New-Object Drawing.Point(334, 190)
    $ok.Size = New-Object Drawing.Size(100, 32)
    $cancel = New-Object Windows.Forms.Button
    $cancel.Text = $t.Cancel
    $cancel.Location = New-Object Drawing.Point(440, 190)
    $cancel.Size = New-Object Drawing.Size(100, 32)
    $cancel.DialogResult = 'Cancel'
    $form.AcceptButton = $ok
    $form.CancelButton = $cancel
    $form.Controls.AddRange(@($label, $box, $browse, $state, $note, $check, $ok, $cancel))

    $refresh = {
        $path = $box.Text.Trim().Trim('"')
        $free = Get-FreeText $path $t
        $state.Text = if ($path -and (Test-IsInstall $path)) { ($t.Update + '  ' + $free).Trim() } else { $free }
    }.GetNewClosure()
    $box.Add_TextChanged($refresh)
    & $refresh
    $browse.Add_Click({
        $dialog = New-Object Windows.Forms.FolderBrowserDialog
        $dialog.Description = $t.Pick
        $dialog.ShowNewFolderButton = $true
        $current = $box.Text.Trim().Trim('"')
        while ($current -and -not (Test-Path -LiteralPath $current)) { $current = Split-Path -Parent $current }
        if ($current) { $dialog.SelectedPath = $current }
        if ($dialog.ShowDialog($form) -eq 'OK') { $box.Text = Resolve-InstallTarget $dialog.SelectedPath }
    }.GetNewClosure())
    $ok.Add_Click({
        $problem = Test-InstallTarget $box.Text
        if ($problem) {
            [void][Windows.Forms.MessageBox]::Show($form, $t[$problem], $t.Title, 'OK', 'Warning')
            return
        }
        $form.DialogResult = 'OK'
    }.GetNewClosure())
    return @{ Form = $form; Box = $box; Shortcut = $check }
}

# @{ Path; Shortcut } or $null when cancelled.
function Show-InstallDialog([string]$Start, [bool]$Shortcut) {
    $ui = New-InstallForm $Start $Shortcut
    $ui.Form.Topmost = $true
    if ($ui.Form.ShowDialog() -ne 'OK') { return $null }
    return @{ Path = $ui.Box.Text.Trim().Trim('"'); Shortcut = $ui.Shortcut.Checked }
}
