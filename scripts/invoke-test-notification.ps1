param([Parameter(Mandatory=$true)][guid]$Id)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$tree = [System.Windows.Automation.TreeScope]
$element = [System.Windows.Automation.AutomationElement]
$title = "Serpens $Id"
$match = [System.Windows.Automation.PropertyCondition]::new($element::NameProperty, $title)
$walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices; public class DesktopCheck { [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow(); }'
$window = $null
foreach ($attempt in 1..10) {
    $handle = [DesktopCheck]::GetForegroundWindow()
    if ($handle -ne [IntPtr]::Zero) {
        $focused = $element::FromHandle($handle)
        if ((Get-Process -Id $focused.Current.ProcessId).ProcessName -eq 'ShellExperienceHost') {
            $window = $focused
            break
        }
    }
    Start-Sleep -Milliseconds 150
}
if (!$window) { exit 2 }
foreach ($attempt in 1..8) {
    Start-Sleep -Milliseconds 250
    $target = $window.FindFirst($tree::Descendants, $match)
    if (!$target) {
        foreach ($child in $window.FindAll($tree::Descendants,[System.Windows.Automation.Condition]::TrueCondition)) {
            if($child.Current.Name.Contains($title)){ $target = $child; break }
        }
    }
    if (!$target) {
        continue
    }
    foreach ($level in 1..9) {
        $pattern = $null
        if ($target.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) {
            $pattern.Invoke()
            Write-Output "Invoked test notification through Windows UI Automation"
            exit 0
        }
        $target = $walker.GetParent($target)
        if (!$target -or $target -eq $window) { break }
    }
    Write-Output "Waiting for the notification action"
}

throw "Test notification unavailable"
