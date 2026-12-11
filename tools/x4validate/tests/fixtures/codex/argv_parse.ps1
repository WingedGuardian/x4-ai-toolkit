using namespace System.Management.Automation.Language
param([string]$In, [string]$Out)
# Test oracle for the Codex adapter's argv rendering: parse each text with PowerShell's own parser and
# report, per text, the statements, parse errors and each command element's AST type and value.
$texts = Get-Content -LiteralPath $In -Raw -Encoding UTF8 | ConvertFrom-Json
$rows = @()
foreach ($t in $texts) {
    $tokens = $null; $errs = $null
    $ast = [Parser]::ParseInput([string]$t, [ref]$tokens, [ref]$errs)
    $stmts = @($ast.EndBlock.Statements)
    $row = [ordered]@{ errors = @($errs).Count; statements = $stmts.Count; command = $false; op = ''; elems = @() }
    if ($stmts.Count -eq 1 -and $stmts[0] -is [PipelineAst] -and @($stmts[0].PipelineElements).Count -eq 1) {
        $c = $stmts[0].PipelineElements[0]
        if ($c -is [CommandAst]) {
            $row.command = $true
            $row.op = [string]$c.InvocationOperator
            $row.elems = @($c.CommandElements | ForEach-Object {
                $v = $null
                if ($_ -is [StringConstantExpressionAst]) { $v = $_.Value }
                [ordered]@{ t = $_.GetType().Name; v = $v; x = $_.Extent.Text }
            })
        }
    }
    $rows += , $row
}
$json = ConvertTo-Json -InputObject $rows -Depth 6 -Compress
[System.IO.File]::WriteAllText($Out, $json, (New-Object System.Text.UTF8Encoding $false))
