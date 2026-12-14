# UIA test target window (WinForms)
#
# Why not tkinter: Tk implements no UIA provider, so its Entry is bridged
# as Pane/TkChild and cannot be told apart from a container.
# WinForms TextBox is a real Win32 control, UIA sees it as Edit.
#
# [!!] Keep this file pure ASCII. PowerShell 5.1 reads .ps1 as ANSI/GBK
# by default; non-ASCII chars get mangled and break string quoting
# (that bug cost us one debugging round already).
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$f = New-Object System.Windows.Forms.Form
$f.Text = 'XLLY_UIATEST'
$f.Width = 440
$f.Height = 180
$f.StartPosition = 'CenterScreen'
$f.TopMost = $true

$lbl = New-Object System.Windows.Forms.Label
$lbl.Text = 'XLLY UIA test target'
$lbl.Top = 15
$lbl.Left = 20
$lbl.Width = 340
$f.Controls.Add($lbl)

$t = New-Object System.Windows.Forms.TextBox
$t.Name = 'xllyInput'
$t.Top = 45
$t.Left = 20
$t.Width = 380
$t.AccessibleName = 'xlly_input_box'
$f.Controls.Add($t)

$btn = New-Object System.Windows.Forms.Button
$btn.Name = 'xllyButton'
$btn.Text = 'TestButton'
$btn.Top = 85
$btn.Left = 20
$btn.Width = 140
$btn.Add_Click({ $lbl.Text = 'clicked: ' + $t.Text })
$f.Controls.Add($btn)

$f.Add_Shown({ $t.Focus() })
$f.ShowDialog() | Out-Null
