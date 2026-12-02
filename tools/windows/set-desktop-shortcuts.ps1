[CmdletBinding()]
param(
    [string]$DesktopDirectory = [Environment]::GetFolderPath('DesktopDirectory'),
    [ValidateRange(1, 65535)][int]$BoardPort = 47361,
    [ValidateRange(1, 65535)][int]$HandbookPort = 8764,
    [ValidateRange(1, 65535)][int]$ChatPort = 47362,
    [ValidateRange(1, 65535)][int]$SciencePort = 47363
)
$ErrorActionPreference = 'Stop'
if (!(Test-Path -LiteralPath $DesktopDirectory -PathType Container)) {
    throw "Windows desktop directory unavailable: $DesktopDirectory"
}
$definitions = @(
    @{ Name='AgentTeam 技能看板'; Exe='AgentTeamHandbook.exe'; Action='handbook'; Title='打开 AgentTeam 技能手册' },
    @{ Name='Agent Team Board'; Exe='AgentTeamBoard.exe'; Action='board'; Title='打开 Agent Team 项目看板' },
    @{ Name='AgentTeam 角色通讯'; Exe='AgentTeamChat.exe'; Action='chat'; Title='打开 AgentTeam 角色通讯' },
    @{ Name='AgentTeam 科研管理'; Exe='AgentTeamScience.exe'; Action='science'; Title='打开 AgentTeam 科研管理' },
    @{ Name='AgentTeamStopService'; Exe='AgentTeamStopService.exe'; Action='stop'; Title='停止四个 AgentTeam 后台服务' }
)
$options = @()
if ($BoardPort -ne 47361) { $options += "-BoardPort $BoardPort" }
if ($HandbookPort -ne 8764) { $options += "-HandbookPort $HandbookPort" }
if ($SciencePort -ne 47363) { $options += "-SciencePort $SciencePort" }
if ($ChatPort -ne 47362) { $options += "-ChatPort $ChatPort" }
$arguments = $options -join ' '
$shell = New-Object -ComObject WScript.Shell
# Preflight all destinations before applying any changes.
$plans = foreach ($def in $definitions) {
    $target = Join-Path $PSScriptRoot $def.Exe
    $icon = Join-Path $PSScriptRoot "icons\agentteam-$($def.Action).ico"
    if (!(Test-Path -LiteralPath $target -PathType Leaf) -or !(Test-Path -LiteralPath $icon -PathType Leaf)) {
        throw "缺少 $target 或 $icon。请核对仓库文件，缺少 EXE 时运行 tools/windows/build-launchers.ps1。"
    }
    $path = Join-Path $DesktopDirectory ($def.Name + '.lnk')
    $link = $shell.CreateShortcut($path)
    $exists = Test-Path -LiteralPath $path
    if ($exists -and $link.TargetPath -ne $target) {
        $movedCheckout = $link.Description -eq $def.Title -and [IO.Path]::GetFileName($link.TargetPath) -eq $def.Exe
        if (!$movedCheckout) { throw "同名快捷方式指向其他程序：$path" }
    }
    [pscustomobject]@{ Link=$link; Path=$path; Target=$target; Icon="$icon,0"; Title=$def.Title; Exists=$exists }
}
foreach ($plan in $plans) {
    $link = $plan.Link
    if (!$plan.Exists -or $link.TargetPath -ne $plan.Target -or $link.WorkingDirectory -ne $PSScriptRoot -or
        $link.Arguments -ne $arguments -or $link.IconLocation -ne $plan.Icon -or $link.Description -ne $plan.Title) {
        $link.TargetPath = $plan.Target
        $link.WorkingDirectory = $PSScriptRoot
        $link.Arguments = $arguments
        $link.IconLocation = $plan.Icon
        $link.Description = $plan.Title
        $link.Save()
    }
    Write-Output "Shortcut: $($plan.Path)"
}
