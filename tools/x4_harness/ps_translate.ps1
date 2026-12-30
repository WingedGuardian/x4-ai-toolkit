#requires -Version 5.1
# ps_translate.ps1 -- the PowerShell FRONT-END of the Bash guard (AUDIT-2026-09-24 HK-1).
#
# stdin : one PowerShell command string (UTF-8).
# stdout: one JSON object (UTF-8):
#     {"ok": true,  "command": "<an equivalent POSIX-shell command>",
#      "alternates": [<further readings of the same text>], "unknown": ["<what could not be resolved>"]}
#     {"ok": false, "reason":  "<why nothing could be translated>"}
#
# WHY A TRANSLATOR AND NOT A SECOND RULE SET. The Bash guard's rules live in ONE place --
# hook_facts.py answers every predicate, protect-bash.sh holds the policy -- and every gap
# ever found in it lived in a place where a rule had been written twice. So PowerShell
# gets no rules of its own: this script only answers "what does this command DO to the
# filesystem", in the vocabulary those rules already understand, and hook_facts.py runs
# the result through the same pass as any Bash command.
#
#     Remove-Item -Recurse <p>        ->  rm -rf '<p>'
#     gci <p> -Filter *.x | ri        ->  find '<p>' -name '*.x' -delete
#     Move-Item a b / Copy-Item a b   ->  mv 'a' 'b' / cp -r 'a' 'b'
#     Set-Content / Out-File <p>      ->  : > '<p>'        (-Append: >>)
#     Add-Content <p>                 ->  : >> '<p>'
#     Clear-Content <p>               ->  truncate -s 0 '<p>'
#     cmd > <p> / cmd >> <p>          ->  ... > '<p>' / >> '<p>'
#     [IO.File]::Delete(<p>)          ->  rm -rf '<p>'  (and Write*/Append*/Move/Copy)
#     iex '<text>'                    ->  <text>, translated in turn
#     anything else (git, python ...) ->  the command, word for word
#
# THE PARSING IS POWERSHELL'S OWN (user decision 2026-09-25): Parser::ParseInput for the
# syntax tree and StaticParameterBinder for parameter binding, so aliases (`rm`, `ri`,
# `del`), unambiguous parameter prefixes (`-fo` for -Force) and positional binding are
# resolved exactly as PowerShell resolves them. A hand-rolled tokenizer is what every
# parser defect in the Bash half came from.
#
# A value this script cannot resolve -- a variable assigned at runtime, `$_`, an
# expression -- becomes a shell VARIABLE in the output ("${NAME}"), so it reaches the
# rules exactly as an unresolvable `$X` in a Bash command does: an unknown operand is
# not proof of safety for a delete, and `$env:X4_REFERENCE` still names its root.
#
# FAILS CLOSED: a command that does not PARSE is not translated ({"ok": false}); the
# caller DENIES it with the parser's message -- a syntax error is fixed, not confirmed.
# The reason's prefix "does not parse as PowerShell" is how hook_facts.py tells a parse
# failure from a missing PowerShell (PS_PARSE_ERROR there): keep them in step.
using namespace System.Management.Automation.Language

$ErrorActionPreference = 'Stop'

function Out-Json($obj) {
    $bytes = [Text.Encoding]::UTF8.GetBytes(($obj | ConvertTo-Json -Compress -Depth 4))
    $out = [Console]::OpenStandardOutput()
    $out.Write($bytes, 0, $bytes.Length)
    $out.Flush()
}

# Unresolved values travel as  <SOH>NAME<STX>  inside a string and become "${NAME}" in
# the output. Control bytes cannot occur in a path.
$SOH = [char]1
$STX = [char]2
# OPAQUE vs NAMED unresolved values (v3.3.0 release review, finding 1). An ENVIRONMENT
# variable reaches the rules as `$X` does in Bash -- a root variable names its root, any
# other is an operand the Bash half already has a convention for. A PowerShell-LOCAL value
# the translator could not resolve (command output, `$_` from an unknown producer, an
# expression) has no such convention: it is a value nobody can name, so a write or delete
# aimed at one is reported UNKNOWN and the hook asks. Recorded by marker name.
$script:Opaque = New-Object 'Collections.Generic.HashSet[string]'
function UVar([string]$name, [bool]$opaque = $true) {
    $n = $name -replace '^env:', ''
    if ($n -eq '_' -or $n -eq 'PSItem') { $n = 'PS_PIPELINE_ITEM' }
    $n = $n -replace '[^A-Za-z0-9_]', '_'
    if ($n -notmatch '^[A-Za-z_]') { $n = 'PS_' + $n }
    if ($opaque) { [void]$script:Opaque.Add($n) }
    return "$SOH$n$STX"
}
function IsOpaque([string]$v) {
    if ($null -eq $v) { return $true }
    foreach ($m in [regex]::Matches($v, "$SOH([^$STX]*)$STX")) {
        if ($script:Opaque.Contains($m.Groups[1].Value)) { return $true }
    }
    return $false
}
function AnyOpaque($vals) {
    foreach ($v in @($vals)) { if (IsOpaque ([string]$v)) { return $true } }
    return $false
}

# Bash-quote one word, rendering unresolved parts as "${NAME}".
#
# Written the way a person would type it into Bash, NOT maximally quoted -- and that is
# a correctness requirement, not style. Several rules read the segment with QUOTED text
# blanked (a name inside a string literal is a mention, not an invocation), so
# `'uv' 'run' 'python' 'gates/corpus_sweep.py'` hid a foreground long job that
# `uv run python gates/corpus_sweep.py` reveals. Likewise a python payload containing
# apostrophes goes out in DOUBLE quotes, as it would be typed, because the durable-record
# rule looks for `open(...,'w')` in the text.
$BARE = '^[A-Za-z0-9_./:@%+=,-]+$'
function Lit([string]$p) {
    if ($p -match $BARE) { return $p }
    if (-not $p.Contains("'")) { return "'" + $p + "'" }
    if ($p -notmatch '["$`\\!]') { return '"' + $p + '"' }
    return "'" + $p.Replace("'", "'\''") + "'"
}
function Q([string]$s) {
    if ($null -eq $s) { $s = '' }
    $out = New-Object Text.StringBuilder
    $parts = $s -split "[$SOH$STX]"
    # -split on both markers alternates literal, name, literal, name ...
    for ($i = 0; $i -lt $parts.Count; $i++) {
        $p = $parts[$i]
        if ($i % 2 -eq 1) { [void]$out.Append('"${' + $p + '}"') }
        elseif ($p.Length -gt 0) { [void]$out.Append((Lit $p)) }
    }
    if ($out.Length -eq 0) { return "''" }
    return $out.ToString()
}

# ------------------------------------------------------------------ values
$script:Assign = @{}      # variable name (lower) -> string[] ; $null = ambiguous
$script:Tables = @{}      # variable name (lower) -> literal hashtable (key -> value AST); $null = ambiguous
$script:AssignAst = @{}   # variable name (lower) -> the one assigned AST; $null = ambiguous
$script:AssignAll = @{}   # variable name (lower) -> EVERY assigned AST (for target resolution)
$script:AmbiguousBindings = @{}
$script:BindingDestination = $null
$script:Mutated = @{}
$script:Parameters = @{}    # names a function or script block takes as a parameter: a call may set them

# WHAT COULD NOT BE RESOLVED. A write or delete whose TARGET this script cannot name --
# an unresolvable splat, a method on an unknown object, Invoke-Expression of computed
# text -- is reported here rather than dropped, and the hook ASKS on it. Dropping it was
# the review finding: a construct the translator did not model reached NO rule, which is
# a narrowing step reporting success (AUDIT-2026-09-24 HK-1 follow-up).
$script:Unknown = New-Object Collections.Generic.List[string]
function Unknown([string]$why) { if (-not $script:Unknown.Contains($why)) { $script:Unknown.Add($why) } }
$script:Depth = 0
$script:FoldAppends = $false   # 4.3.2: set only for the folded second pass (main block)
$script:FoldRemaining = 131072
function Use-FoldBudget([long]$chars) {
    if ($chars -gt $script:FoldRemaining) {
        throw [InsufficientMemoryException]::new('built PowerShell paths exceed the translation budget')
    }
    $script:FoldRemaining -= $chars
}

# THE LOCATION STACK (4.1.1 final round). Push-Location was read as a plain `cd` and Pop-Location not
# at all, so after `Set-Location <reference>; Push-Location C:/safe; Pop-Location` a relative operand
# was judged in C:/safe while PowerShell was back in <reference>. A push is now `pushd` and a pop of
# a push this command made is `popd`, which the hook's reader already models. PowerShell has NAMED
# stacks (-StackName; Set-Location -StackName changes the default); bash has one, so each emitted
# pushd records its stack's name here, in order. A name the translator cannot read is '?<text>':
# the same text is the same stack, and it MAY be any other stack, the default included (an unset
# `$n` is the default stack in pwsh). 4.1.1 review A3: it was read as a stack of its own, so
# `Set-Location <reference>; Push-Location C:/safe -StackName $n; Pop-Location` (and the mirror)
# was judged in C:/safe while PowerShell may be back in <reference>. A pop that may or may not
# reach a push is now `popd ${X4_PS_LOCATION_STACK:+-n}`, which the reader splits into two
# lanes (popped, not popped), so every candidate folder is judged and the strictest verdict
# stands. A pop it cannot match lands somewhere unknown (a stack pushed before this command, in
# a host that keeps its runspace): $LOC_UNKNOWN keeps the current directory AND adds an unknown
# one. Once a pop popped past another stack's entries, or may have, the emitted stack no longer
# mirrors PowerShell's, and every later pop is unknown.
$script:LocPushes = New-Object Collections.Generic.List[string]
$script:LocDefault = 'default'
$script:LocLost = $false
$LOC_UNKNOWN = 'cd "${X4_PS_LOCATION_STACK:-.}"'
$LOC_MAYBE_POP = 'popd ${X4_PS_LOCATION_STACK:+-n}'
function LocMatch([string]$e, [string]$s) {
    if ($e -eq $s) { return 'yes' }
    if ($e.StartsWith('?') -or $s.StartsWith('?')) { return 'maybe' }
    return 'no'
}
function LocStack($binding) {
    $b = Bound $binding @('StackName')
    if ($null -eq $b) { return $script:LocDefault }
    $v = @(BVals $binding @('StackName')) | Select-Object -First 1
    if ($null -ne $b.Value -and ($null -eq $v -or -not (IsResolved ([string]$v)))) {
        return '?' + $b.Value.Extent.Text.ToLowerInvariant()
    }
    $v = ([string]$v).ToLowerInvariant()
    if ($v -eq '') { return 'default' }
    return $v
}
function LocPop([string]$s) {
    if ($script:LocLost) { return @($LOC_UNKNOWN) }
    $maybe = -1                         # the deepest push this pop MAY reach (an unreadable name)
    for ($i = $script:LocPushes.Count - 1; $i -ge 0; $i--) {
        $m = LocMatch $script:LocPushes[$i] $s
        if ($m -eq 'no') { continue }
        if ($m -eq 'maybe') { $maybe = $i; continue }
        # Its own push, possibly under later pushes of other stacks. PowerShell lands where that push
        # left; bash gets there by popping all of them, and the emitted stack then no longer mirrors
        # PowerShell's. Under a push that MAY be this stack, PowerShell may stop there instead: each
        # pop may or may not happen, so every folder in between is judged.
        $k = $script:LocPushes.Count - $i
        $script:LocPushes.RemoveRange($i, $k)
        if ($maybe -ge 0) {
            $script:LocLost = $true
            return @(1..$k | ForEach-Object { $LOC_MAYBE_POP })
        }
        if ($k -gt 1) { $script:LocLost = $true }
        return @(1..$k | ForEach-Object { 'popd' })
    }
    if ($maybe -ge 0) {
        # Only pushes that MAY be this stack: PowerShell pops one of them, or one pushed before this
        # command (unknown), or none.
        $k = $script:LocPushes.Count - $maybe
        $script:LocLost = $true
        return @(@(1..$k | ForEach-Object { $LOC_MAYBE_POP }) + @($LOC_UNKNOWN))
    }
    # No push of this stack in the command: PowerShell pops one pushed before it, or none. The
    # pushes this command made are untouched either way.
    return @($LOC_UNKNOWN)
}

# THE EXACT READING (issue #82). Flatten below joins the names an expression MENTIONS. That is not its value:
# `[IO.Path]::Combine('<profile>', 'save')` in a variable, `'{0}\save' -f '<profile>'` and `@('<profile>') + 'save'`
# were judged as paths nobody deletes, and allowed. When a reading had to guess ($script:Guessed), the main block
# translates the text once more with $script:Exact set. There a computed value is worked out, or it is an UNKNOWN
# value, which a delete refuses. The first reading is still judged and never changed: the exact one can only add
# a refusal, so a mistake in this section cannot allow what the first reading refuses.
$script:Exact = $false
$script:Guessed = $false
$script:Moves = $true         # this text may change the location
$script:Lists = @{}           # variables `+=` has made longer as lists
$script:Resolving = @{}       # variables being worked out now: one that needs itself is unknown (`$s = $s + 'x'`)
$script:Working = New-Object 'Collections.Generic.HashSet[object]'     # expressions ExactVals is asking Resolve-Target about
$MAX_VALUES = 256

# A value made fresh at run time (a date, a GUID, a number) used as PART of a name is plain text here, `x4fresh`: it is
# not the name of a protected folder, and otherwise every `backup-$(Get-Date -Format yyyyMMdd)` would be refused.
# It is ALSO judged as nothing at all, always. A call that fails prints nothing, a variable may not be set yet, a
# redirect may take the output, and `<folder>\$stamp` is then <folder>. The empty value also refuses a word printed in
# place of the date wherever that word would be a whole folder name, so no proof is needed that it is a date.
# FreshKind answers $null, or @{ kind = date|num|guid|text; plain = no dot, space or colon in it }.
$FRESH_VALUES = @('', 'x4fresh')          # the empty one first: some callers judge one value only
function Fresh([string]$kind, [bool]$plain = $true) { return @{ kind = $kind; plain = $plain } }

# The values of an expression that only this text decides, as @{ vals }, or $null: no command, no property, and no
# variable that something other than a plain assignment may set.
function FixedVals($ast) {
    if (-not (IsFixed $ast 0)) { return $null }
    $v = @(Vals $ast)
    if (-not $v.Count -or @($v | Where-Object { -not (IsResolved ([string]$_)) -or $_ -like '*x4fresh*' }).Count) { return $null }
    return @{ vals = $v }
}
function IsFixed($ast, [int]$depth) {
    if ($null -eq $ast -or $depth -gt 8) { return $false }
    if ($null -ne $ast.Find({ param($x) $x -is [CommandAst] -or $x -is [MemberExpressionAst] -or $x -is [HashtableAst] -or $x -is [ScriptBlockAst] }, $true)) { return $false }
    foreach ($v in $ast.FindAll({ param($x) $x -is [VariableExpressionAst] }, $true)) {
        if (-not (IsPlainVariable $v)) { return $false }
        foreach ($a in $script:AssignAll[(VarKey $v.VariablePath.UserPath)]) { if (-not (IsFixed $a ($depth + 1))) { return $false } }
    }
    return $true
}
function IsPlainVariable([VariableExpressionAst]$v) {
    $k = VarKey $v.VariablePath.UserPath
    return (-not $v.Splatted -and $script:AssignAll.ContainsKey($k) -and -not $script:Mutated.ContainsKey($k) -and
            -not $script:AmbiguousBindings.ContainsKey($k) -and -not $script:Parameters.ContainsKey($k))
}

# What a value of this kind prints with this format: Fresh text, or $null when one of the formats may print a word.
function FormattedKind([string]$kind, $format) {
    $f = FixedVals $format
    if ($null -eq $f) { return $null }
    $known = switch ($kind) {
        'uformat' { '^\+?(?![. ])(?>(%[YymdHMSjsVGuwaAbBhIF]|[-_:. TZ])+)$' }
        'num' { '^([DdNnXx]\d{0,2}|0{1,20})$' }
        'guid' { '^[NnDdBbPp]$' }
        default { "^(FileDate(Time)?(Universal)?|[osu]|(?![. ])(?=.*[yMdHhmsf])(?=..)(?>(yy(yy)?|M{1,4}|d{1,4}|HH?|hh?|mm?|ss?|f{1,7}|tt|'[TZ]'|\\[TZ]|[-_:. TZ])+))$" }
    }
    if (@($f.vals | Where-Object { $_ -cnotmatch $known }).Count) { return $null }
    return (Fresh 'text' (-not @($f.vals | Where-Object { $_ -match '[:. ]|^[osu]$' }).Count))
}

function FreshKind($ast) {
    if ($ast -is [ParenExpressionAst]) { return (FreshKind $ast.Pipeline) }
    if ($ast -is [SubExpressionAst]) {
        if ($ast.SubExpression.Statements.Count -ne 1) { return $null }
        return (FreshKind $ast.SubExpression.Statements[0])
    }
    if ($ast -is [PipelineAst]) {
        if ($ast.PipelineElements.Count -ne 1) { return $null }
        return (FreshKind $ast.PipelineElements[0])
    }
    if ($ast -is [CommandExpressionAst]) { return (FreshKind $ast.Expression) }
    if ($ast -is [CommandAst]) {
        $name = $ast.GetCommandName()
        if ($name -eq 'new-guid') { if ($ast.CommandElements.Count -eq 1) { return (Fresh 'guid') } else { return $null } }
        if ($name -ne 'get-date') { return $null }
        if ($ast.CommandElements.Count -eq 1) { return (Fresh 'date' $false) }
        if (@($ast.CommandElements | Where-Object { $_ -is [VariableExpressionAst] -and $_.Splatted }).Count) { return $null }
        $b = Bind-Static $ast
        if ($null -eq $b) { return $null }
        if ($b.BoundParameters.ContainsKey('Format')) { return (FormattedKind 'date' $b.BoundParameters['Format'].Value) }
        if ($b.BoundParameters.ContainsKey('UFormat')) { return (FormattedKind 'uformat' $b.BoundParameters['UFormat'].Value) }
        return (Fresh 'date' $false)
    }
    if ($ast -is [VariableExpressionAst]) {
        $key = VarKey $ast.VariablePath.UserPath
        if ($key -eq 'pid') { return (Fresh 'num') }
        if (-not (IsPlainVariable $ast) -or $script:AssignAll[$key].Count -ne 1 -or $script:Resolving.ContainsKey($key)) { return $null }
        $script:Resolving[$key] = $true
        try { return (FreshKind $script:AssignAll[$key][0]) } finally { $script:Resolving.Remove($key) }
    }
    if ($ast -isnot [MemberExpressionAst]) { return $null }
    $m = MemberName $ast
    if ($ast.Expression -is [TypeExpressionAst]) {
        $t = TypeTail $ast.Expression.TypeName.FullName
        if ($t -eq 'guid' -and $m -eq 'newguid') { return (Fresh 'guid') }
        if ($t -in 'datetime', 'datetimeoffset' -and $m -in 'now', 'utcnow', 'today') { return (Fresh 'date' $false) }
        if ($t -eq 'path' -and $m -eq 'getrandomfilename') { return (Fresh 'text' $false) }
        return $null
    }
    # Only what keeps it a date, a number or a GUID: `.Replace('2026', 'reference')` does not.
    $on = FreshKind $ast.Expression
    if ($null -eq $on) { return $null }
    $given = @($ast.Arguments | Where-Object { $null -ne $_ })
    if ($ast -isnot [InvokeMemberExpressionAst]) {
        if ($on.kind -eq 'date' -and $m -eq 'date') { return $on }
        if ($on.kind -eq 'date' -and $m -match '^(year|month|day|hour|minute|second|millisecond|ticks|dayofyear)$') { return (Fresh 'num') }
        if (($on.kind -eq 'date' -and $m -eq 'dayofweek') -or ($on.kind -eq 'guid' -and $m -eq 'guid')) { return (Fresh 'text') }
        return $null
    }
    if ($on.kind -eq 'date' -and ($m -match '^add(days|hours|minutes|seconds|months|years|milliseconds|ticks)$' -or $m -in 'touniversaltime', 'tolocaltime')) { return $on }
    if ($on.kind -eq 'date' -and $m -match '^(tounixtime(milli)?seconds|tofiletime(utc)?)$') { return (Fresh 'num') }
    if ($m -eq 'tostring' -and -not $given.Count) { return (Fresh 'text' $on.plain) }
    if ($m -eq 'tostring' -and $on.kind -ne 'text' -and $given.Count -le 2) { return (FormattedKind $on.kind $given[0]) }      # the second is a culture
    if ($on.kind -ne 'text') { return $null }
    if ($m -in 'toupper', 'tolower') { return $on }
    # A cut may leave only a dot of `yyyy.MM`. A random name is 8 letters and digits before its dot.
    $n = @($given | ForEach-Object { if ($_ -is [ConstantExpressionAst] -and $_.Value -is [int]) { $_.Value } else { 99 } })
    $random = $ast.Expression -is [InvokeMemberExpressionAst] -and (MemberName $ast.Expression) -eq 'getrandomfilename'
    if ($m -in 'substring', 'remove' -and ($on.plain -or ($random -and ($m -eq 'remove' -or $n.Count -eq 2) -and ($n | Measure-Object -Sum).Sum -le 8))) { return (Fresh 'text') }
    return $null
}

# A replacement in text that holds a fresh name works on what the name prints, which is not known here. Two kinds are
# known to leave it one: separators (or everything but digits) changed to `-`, `_` or nothing, and a file extension
# written in the text after it changed to another. Answers the texts it may become, or $null.
function ReplaceFresh([string]$text, [string]$find, [string]$with, $opt) {
    $separators = $find -match '^(\\?[-_:. ]|\[(\\?[:. _]|\\?-)+\]\+?|\\s\+?)$' -and $find -ne '.'
    $letters = $find -match '^(\\D|\[\^0-9\])\+?$'                                          # a month's name has no digit: the empty value
    # With a letter no date code prints, or at the end of the text only: `\.2026` could be found in the date.
    $extension = $find -match '^\\?\.(\((\?:)?)?[a-z0-9]*[a-z][a-z0-9]*(\|[a-z0-9]*[a-z][a-z0-9]*)*\)?\$?$' -and
                 ($find -match '\$$' -or $find -match '^\\\.[a-z0-9]*[g-z][a-z0-9]*$')
    if (-not (($with -match '^[-_]?$' -and ($separators -or $letters)) -or ($with -match '^(\.[a-z0-9]+)?$' -and $extension))) { return $null }
    return @([regex]::Replace($(if ($letters) { $text.Replace('x4fresh', '0') } else { $text }), $find, $with, $opt))
}

# Every way to pick one value from each list, as arrays; $null when a list is empty or there are too many.
function Picks($lists) {
    $rows = New-Object Collections.ArrayList
    [void]$rows.Add(@())
    foreach ($l in $lists) {
        $next = New-Object Collections.ArrayList
        foreach ($row in $rows) { foreach ($v in @($l)) { [void]$next.Add(@($row) + @([string]$v)) } }
        if ($next.Count -eq 0 -or $next.Count -gt $MAX_VALUES) { return $null }
        $rows = $next
    }
    return , $rows
}

# Two lists as pairs: every combination while that is few lines to judge. A long loop (`Copy-Item "a\$f" "b\$f"` over 60
# names) made 3,600, which took the guard past its time and refused the command. Then they go in step, as the loop does,
# and every value of both is still in one pair. Never fewer than the first reading judges.
function Pairs($a, $b, [int]$limit) {
    $a = @($a); $b = @($b)
    $rows = New-Object Collections.ArrayList
    if ($a.Count * $b.Count -le $limit) {
        foreach ($x in $a) { foreach ($y in $b) { [void]$rows.Add(@($x, $y)) } }
    } elseif ($a.Count -and $b.Count) {
        for ($i = 0; $i -lt [Math]::Max($a.Count, $b.Count); $i++) { [void]$rows.Add(@($a[$i % $a.Count], $b[$i % $b.Count])) }
    }
    return , $rows
}
$PAIRED_LINES = 64          # commands judged with a source and a target; about 15 ms each

# What a readable target holds, as paths: a filtered listing is some entry under its folder.
function Entries($r) {
    if (-not $r.filter) { return @($r.paths) }
    $f = if ($r.filter -eq 'PS_FILTERED') { '*' } else { $r.filter }
    return @($r.paths | ForEach-Object { ([string]$_).TrimEnd('/', '\') + '/' + $f })
}

# The parts of a list expression, each as the values it may hold: @{ parts = <list> }, or $null when it is not a list
# written out here. An object, because PowerShell would unroll a returned list of one part into its values.
function ListParts($ast) {
    $parts = New-Object Collections.ArrayList
    if ($ast -is [ParenExpressionAst] -and $ast.Pipeline -is [PipelineAst] -and $ast.Pipeline.PipelineElements.Count -eq 1 -and
        $ast.Pipeline.PipelineElements[0] -is [CommandExpressionAst]) { return ListParts $ast.Pipeline.PipelineElements[0].Expression }
    if ($ast -is [InvokeMemberExpressionAst] -and -not $ast.Static -and (MemberName $ast) -eq 'split' -and @($ast.Arguments).Count -eq 1) {
        $on = @(Vals $ast.Expression); $by = @(Vals $ast.Arguments[0])
        if ($on.Count -ne 1 -or $by.Count -ne 1 -or -not (IsResolved ([string]$on[0])) -or -not (IsResolved ([string]$by[0])) -or
            "$on$by" -like '*x4fresh*' -or ([string]$by[0]).Length -ne 1) { return $null }
        foreach ($x in ([string]$on[0]).Split([char][string]$by[0])) { [void]$parts.Add(@($x)) }
        return @{ parts = $parts }
    }
    if ($ast -is [ArrayLiteralAst]) {
        foreach ($e in $ast.Elements) { [void]$parts.Add(@(Vals $e)) }
        return @{ parts = $parts }
    }
    if ($ast -is [ArrayExpressionAst]) {
        foreach ($s in $ast.SubExpression.Statements) {
            if ($s -isnot [PipelineAst]) { return $null }
            if ($s.PipelineElements.Count -ne 1 -or $s.PipelineElements[0] -isnot [CommandExpressionAst]) {
                $r = Finalize (Resolve-Output $s)                                # @(Get-ChildItem ...)
                if (-not $r.known) { return $null }
                [void]$parts.Add(@(Entries $r))
                continue
            }
            Add-Parts $parts $s.PipelineElements[0].Expression                   # `@($list)` is the list itself
        }
        return @{ parts = $parts }
    }
    if ($ast -is [ConvertExpressionAst] -and $ast.Type.TypeName -is [ArrayTypeName]) {
        Add-Parts $parts $ast.Child
        return @{ parts = $parts }
    }
    if ($ast -is [BinaryExpressionAst] -and $ast.Operator -eq [TokenKind]::Plus) {
        $first = $ast.Left                      # `'a' + $b + ...` is text: seen here, not once more at every `+`
        while ($first -is [BinaryExpressionAst] -and $first.Operator -eq [TokenKind]::Plus) { $first = $first.Left }
        if ($first -is [StringConstantExpressionAst] -or $first -is [ExpandableStringExpressionAst]) { return $null }
        $l = ListParts $ast.Left                                                 # a list grows by the right side
        if ($null -eq $l) { return $null }
        Add-Parts $l.parts $ast.Right
        return $l
    }
    if ($ast -is [VariableExpressionAst]) {
        # The list itself, so that a loop variable (one of several values) is not read as one list of them all.
        $k = VarKey $ast.VariablePath.UserPath
        if ($script:Mutated.ContainsKey($k) -or -not $script:AssignAll.ContainsKey($k) -or $script:AssignAll[$k].Count -ne 1 -or
            $script:Resolving.ContainsKey($k)) { return $null }
        $a = $script:AssignAll[$k][0]
        if ($a -isnot [CommandExpressionAst]) { return $null }
        $script:Resolving[$k] = $true
        try { return ListParts $a.Expression } finally { $script:Resolving.Remove($k) }
    }
    return $null
}
function Add-Parts($parts, $ast) {
    $l = ListParts $ast
    if ($null -ne $l) { foreach ($x in $l.parts) { [void]$parts.Add($x) } } else { [void]$parts.Add(@(Vals $ast)) }
    if ($parts.Count -gt $MAX_VALUES) { $parts.Clear(); [void]$parts.Add(@(UVar 'PS_COMPUTED')) }
}
# The arguments of an operator or a method that takes a list: the list's parts, or the one value given.
function ArgParts($ast) {
    $parts = New-Object Collections.ArrayList
    Add-Parts $parts $ast
    return @{ parts = $parts }
}

function Combine-Parts($bits, [bool]$rooted) {
    $out = ''
    foreach ($b in $bits) {
        if ($b -eq '') { continue }
        # Combine starts again at a rooted part: Combine('C:/safe', 'C:/x') is C:/x. Join does not. A part that opens
        # with an environment variable (`$env:X4_REFERENCE`) usually is rooted; the first reading has it joined.
        if ($out -eq '' -or ($rooted -and $b -match "^([/\\$SOH]|[A-Za-z]:)")) { $out = $b }
        else { $out = $out.TrimEnd('/', '\') + '/' + $b.TrimStart('/', '\') }
    }
    return $out
}

$NAME_PARTS = @('getfilename', 'getfilenamewithoutextension', 'getextension', 'getdirectoryname')
$FILE_PROPERTIES = @{ basename = 'filenamewithoutextension'; name = 'filename'; extension = 'extension'; directoryname = 'directoryname' }
# Whether every value in these rows is known text: no unresolved part, which a cut or a .NET call would break up, and no
# date or the like, whose own text is not known.
function AllPlain($rows) {
    if ($null -eq $rows) { return $false }
    foreach ($row in $rows) { foreach ($x in $row) { if (-not (IsResolved ([string]$x)) -or $x -like '*x4fresh*') { return $false } } }
    return $true
}
# That part of each path, cut out of its text the way [IO.Path] does it, or one UNKNOWN value.
function NamePart($paths, [string]$part) {
    return @(foreach ($p in @($paths)) {
        $cut = [regex]::Match([string]$p, '^(?:(.*[/\\]))?([^/\\]*)$')
        $name = $cut.Groups[2].Value; $dot = $name.LastIndexOf('.')
        # A colon is a drive's own folder or a stream, which the two PowerShells cut differently.
        if (-not (AllPlain @(, @($p))) -or $p -match '[*?]' -or $name.Contains(':')) { return (UVar 'PS_COMPUTED') }
        switch ($part) {
            'filename' { $name }
            'filenamewithoutextension' { if ($dot -ge 0) { $name.Substring(0, $dot) } else { $name } }
            'extension' { if ($dot -ge 0) { $name.Substring($dot) } else { '' } }
            'directoryname' { $dir = $cut.Groups[1].Value; if ($dir -match '^([A-Za-z]:)?[/\\]+$') { $dir } else { $dir.TrimEnd('/', '\') } }
        }
    })
}

# The values of an expression Vals does not know, or one UNKNOWN value.
function ExactVals($ast) {
    $unknown = @(UVar 'PS_COMPUTED')
    $fresh = FreshKind $ast
    if ($null -ne $fresh) { return $FRESH_VALUES }
    $list = ListParts $ast
    if ($null -ne $list) { return @($list.parts | ForEach-Object { $_ }) }
    if ($ast -is [ConvertExpressionAst]) { return @(Vals $ast.Child) }
    if ($ast -is [SubExpressionAst] -and $ast.SubExpression.Statements.Count -eq 1) {
        $s = $ast.SubExpression.Statements[0]
        if ($s -is [PipelineAst] -and $s.PipelineElements.Count -eq 1 -and $s.PipelineElements[0] -is [CommandExpressionAst]) {
            return @(Vals $s.PipelineElements[0].Expression)
        }
    }
    if ($ast -is [UnaryExpressionAst] -and $ast.TokenKind -in [TokenKind]::Join) {
        $l = ListParts $ast.Child
        $rows = if ($null -ne $l) { Picks $l.parts } else { $null }
        if ($null -ne $rows) { return @($rows | ForEach-Object { $_ -join '' }) }
        return $unknown
    }
    if ($ast -is [BinaryExpressionAst]) {
        $op = $ast.Operator
        if ($op -eq [TokenKind]::Plus) {
            $rows = Picks @(@(Vals $ast.Left), @(Vals $ast.Right))
            if ($null -ne $rows) { return @($rows | ForEach-Object { $_ -join '' }) }
            return $unknown
        }
        # A number, or nothing where the sum fails. `'x' * 1` is text, so there the left side has to be a number.
        if ($op -in [TokenKind]::Minus, [TokenKind]::Divide, [TokenKind]::Rem, [TokenKind]::Multiply) {
            $rows = Picks @(@(Vals $ast.Left), @(Vals $ast.Right))
            if ($null -eq $rows -or ($op -eq [TokenKind]::Multiply -and @($rows | Where-Object { $_[0] -notmatch '^\d+$' }).Count)) { return $unknown }
            return @(foreach ($row in $rows) {
                if ($row[0] -notmatch '^-?\d{1,9}$' -or $row[1] -notmatch '^-?\d{1,9}$') { ''; 'x4fresh'; continue }
                $l = [long]$row[0]; $r = [long]$row[1]
                if ($op -eq [TokenKind]::Minus) { [string]($l - $r) } elseif ($op -eq [TokenKind]::Multiply) { [string]($l * $r) }
                elseif ($r -eq 0) { '' } elseif ($op -eq [TokenKind]::Rem) { [string]($l % $r) } else { [string]($l / $r) }
            })
        }
        if ($op -eq [TokenKind]::Format) { return @(FormatVals $ast.Left (ArgParts $ast.Right).parts) }
        if ($op -eq [TokenKind]::Join) {
            $l = ListParts $ast.Left
            $sep = @(Vals $ast.Right)
            $rows = if ($null -ne $l -and $sep.Count -eq 1) { Picks $l.parts } else { $null }
            if ($null -ne $rows) { return @($rows | ForEach-Object { $_ -join $sep[0] }) }
            return $unknown
        }
        if ($op -in [TokenKind]::Ireplace, [TokenKind]::Creplace) {
            $rows = Picks (@(, @(Vals $ast.Left)) + @((ArgParts $ast.Right).parts))
            if ($null -eq $rows) { return $unknown }
            $opt = if ($op -eq [TokenKind]::Ireplace) { [Text.RegularExpressions.RegexOptions]::IgnoreCase } else { [Text.RegularExpressions.RegexOptions]::None }
            $out = @()
            foreach ($row in $rows) {
                $with = if ($row.Count -gt 2) { $row[2] } else { '' }
                if ($row[1] -like '*x4fresh*') { return $unknown }                        # what it looks for is not known
                if ($row[0] -like '*x4fresh*') {
                    $made = ReplaceFresh $row[0] $row[1] $with $opt
                    if ($null -eq $made) { return $unknown }
                    $out += $made
                    continue
                }
                try { $out += [regex]::Replace($row[0], $row[1], $with, $opt, [TimeSpan]::FromMilliseconds(200)) } catch { return $unknown }
            }
            return $out
        }
        return $unknown
    }
    if ($ast -is [InvokeMemberExpressionAst]) {
        $m = MemberName $ast
        $args1 = @($ast.Arguments | Where-Object { $null -ne $_ })
        if ($ast.Static -and $ast.Expression -is [TypeExpressionAst]) {
            $t = TypeTail $ast.Expression.TypeName.FullName
            if ($t -eq 'path' -and $m -eq 'gettemppath') { return @(UVar 'TEMP' $false) }
            if ($t -eq 'path' -and $m -eq 'gettempfilename') { return @((UVar 'TEMP' $false) + '/x4fresh') }
            if ($t -eq 'path' -and $m -in 'combine', 'join' -and $args1.Count) {
                $rows = Picks $(if ($args1.Count -eq 1) { , (ArgParts $args1[0]).parts } else { , @($args1 | ForEach-Object { , @(Vals $_) }) })
                if ($null -ne $rows) { return @($rows | ForEach-Object { Combine-Parts $_ ($m -eq 'combine') }) }
                return $unknown
            }
            if ($t -eq 'path' -and $m -in $NAME_PARTS -and $args1.Count -eq 1) { return @(NamePart (Vals $args1[0]) $m.Substring(3)) }
            if ($t -eq 'path' -and $m -eq 'changeextension' -and $args1.Count -eq 2) {
                $rows = Picks @(@(Vals $args1[0]), @(Vals $args1[1]))
                if (-not (AllPlain $rows)) { return $unknown }
                return @($rows | ForEach-Object { [IO.Path]::ChangeExtension($_[0], $_[1]) })
            }
            if ($t -eq 'string' -and $m -eq 'format' -and $args1.Count -ge 2) {
                $parts = if ($args1.Count -eq 2) { (ArgParts $args1[1]).parts } else { @($args1 | Select-Object -Skip 1 | ForEach-Object { , @(Vals $_) }) }
                return @(FormatVals $args1[0] $parts)
            }
            if ($t -eq 'string' -and $m -in 'join', 'concat' -and $args1.Count) {
                $rest = @($args1 | Select-Object -Skip $(if ($m -eq 'join') { 1 } else { 0 }))
                $sep = if ($m -eq 'join') { @(Vals $args1[0]) } else { @('') }
                $rows = if ($sep.Count -ne 1) { $null } elseif ($rest.Count -eq 1) { Picks (ArgParts $rest[0]).parts } else { Picks @($rest | ForEach-Object { , @(Vals $_) }) }
                if ($null -ne $rows) { return @($rows | ForEach-Object { $_ -join $sep[0] }) }
                return $unknown
            }
        } elseif ($m -eq 'substring' -and $args1.Count -in 1, 2) {
            $rows = Picks (@(, @(Vals $ast.Expression)) + @($args1 | ForEach-Object { , @(Vals $_) }))
            if (-not (AllPlain $rows)) { return $unknown }
            try { return @(foreach ($row in $rows) { if ($args1.Count -eq 1) { $row[0].Substring([int]$row[1]) } else { $row[0].Substring([int]$row[1], [int]$row[2]) } }) }
            catch { return $unknown }
        } elseif ($m -in 'trim', 'trimstart', 'trimend', 'tostring', 'tolower', 'toupper', 'tolowerinvariant', 'toupperinvariant', 'replace') {
            $on = @(Vals $ast.Expression)
            $rows = Picks (@(, $on) + @($args1 | ForEach-Object { , @(Vals $_) }))
            if ($null -ne $rows) {
                $out = @()
                foreach ($row in $rows) {
                    $a = @($row | Select-Object -Skip 1)
                    if ($row[0] -like '*x4fresh*' -and $m -ne 'replace' -and [string]$a[0] -match '[^-_:. ]') { return $unknown }     # Trim('0123456789')
                    if ($m -eq 'replace' -and $a.Count -eq 2 -and ($row -join '') -like '*x4fresh*') {
                        if ([string]$a[0] -like '*x4fresh*') { return $unknown }
                        if ($row[0] -like '*x4fresh*') {
                            $made = ReplaceFresh $row[0] ([regex]::Escape([string]$a[0])) ([string]$a[1]) ([Text.RegularExpressions.RegexOptions]::None)
                            if ($null -eq $made) { return $unknown }
                            $out += $made
                            continue
                        }
                    }
                    if ($m -eq 'replace' -and $a.Count -eq 2 -and $a[0] -ne '') { $out += $row[0].Replace([string]$a[0], [string]$a[1]) }
                    elseif ($m -like 'trim*' -and $a.Count -le 1) {
                        $cs = if ($a.Count) { ([string]$a[0]).ToCharArray() } else { [char[]](' ', "`t", "`r", "`n") }
                        $out += if ($m -eq 'trim') { $row[0].Trim($cs) } elseif ($m -eq 'trimstart') { $row[0].TrimStart($cs) } else { $row[0].TrimEnd($cs) }
                    } elseif ($m -like 'to*' -and $a.Count -eq 0) { $out += $row[0] }       # paths are judged without case
                    elseif ($m -eq 'tostring' -and $a.Count -eq 1 -and $row[0] -match '^\d{1,9}$' -and $a[0] -match '^(0{1,9}|[dD]\d?)$') { $out += ([long]$row[0]).ToString([string]$a[0]) }
                    else { return $unknown }
                }
                return $out
            }
            return $unknown
        }
    }
    if ($ast -is [IndexExpressionAst]) {
        # One element of the list; any of them, where the index is not a plain number.
        $l = ListParts $ast.Target
        if ($null -eq $l) {
            $r = Finalize (Resolve-Target $ast.Target)
            if (-not $r.known -or $ast.Target -is [VariableExpressionAst]) { return $unknown }
            return @(Entries $r)
        }
        $parts = $l.parts
        if ($ast.Index -is [ConstantExpressionAst] -and $ast.Index.Value -is [int] -and $ast.Index.Value -lt $parts.Count) { return @($parts[$ast.Index.Value]) }
        return @($parts | ForEach-Object { $_ })
    }
    # Part of the name of a file: (Get-Item x.zip).BaseName
    if ($ast -is [MemberExpressionAst] -and $ast -isnot [InvokeMemberExpressionAst] -and -not $ast.Static -and (MemberName $ast) -in $FILE_PROPERTIES.Keys) {
        $r = Finalize (Resolve-Target $ast.Expression)
        if ($r.known -and -not $r.filter -and @($r.paths).Count) {
            $part = $FILE_PROPERTIES[(MemberName $ast)]
            $items = @($r.paths | ForEach-Object { ([string]$_).TrimEnd('/', '\') })
            NamePart $items $part
            if ($part -eq 'filenamewithoutextension') { NamePart $items 'filename' }      # a folder's BaseName keeps the dot
            return
        }
    }
    if (-not $script:Working.Add($ast)) { return $unknown }      # Unres asks here again: do not go round in circles
    try { $r = Finalize (Resolve-Target $ast) } finally { [void]$script:Working.Remove($ast) }
    if ($r.known -and -not $r.filter -and @($r.paths).Count) { return @($r.paths) }
    return $unknown
}

# `{0:yyyyMMdd}` given a fresh name, as `{0}`: the format is one that prints a date, or on a number its own letters.
function DateItems($row) {
    return [regex]::Replace($row[0], '\{(\d):([^{}]+)\}', {
        param($m)
        $i = 1 + [int]$m.Groups[1].Value; $f = $m.Groups[2].Value
        $date = $f.Length -gt 1 -and $f -cmatch '[yMdHhmsf]' -and $f -cmatch '^(?![. ])(?>(yy(yy)?|MM|dd|HH|hh|mm|ss|f{1,7}|[-_. ])+)$'
        if ($date -and $i -lt $row.Count -and $row[$i] -cin $FRESH_VALUES) { '{' + $m.Groups[1].Value + '}' } else { $m.Value }
    }.GetNewClosure())
}

function FormatVals($format, $parts) {
    $rows = Picks (@(, @(Vals $format)) + @($parts))
    if ($null -eq $rows) { return (UVar 'PS_COMPUTED') }
    $out = @()
    foreach ($row in $rows) {
        # `{0:text}` prints words of its own for a number; only the plain number and width forms are worked out.
        $row[0] = DateItems $row
        if ($row[0] -match '\{\d+(,-?\d+)?:(?![DdXxNnFfGg0#.,]*\d*\})') { return (UVar 'PS_COMPUTED') }
        try { $out += [string]::Format([Globalization.CultureInfo]::InvariantCulture, $row[0], [object[]]@($row | Select-Object -Skip 1)) }
        catch { return (UVar 'PS_COMPUTED') }
    }
    return $out
}

# Where a command takes ONE value and the variable holds several (a loop), the first reading judges the first of
# them; the exact reading judges all.
function OneOrAll($vals) {
    $vals = @($vals)
    if ($script:Exact -or $vals.Count -le 1) { return $vals }
    $script:Guessed = $true
    return $vals[0]
}
# The same for a folder to change to, where only one can be written down: several are UNKNOWN. Not when the two differ only
# in a fresh name being there or not: then it is the one with the name, so that `..` after it is followed. What joined the
# name to the rest may be gone as well: Combine drops the separator before an empty part, TrimEnd('-') the dash.
function OneOrUnknown($vals) {
    $v = @(OneOrAll $vals)
    if ($v.Count -le 1) { return $v }
    $named = @($v | Where-Object { ([string]$_).Contains('x4fresh') })
    if ($v.Count -eq 2 -and $named.Count -eq 1 -and
        @($v | ForEach-Object { ([string]$_).Replace('x4fresh', '').TrimEnd('/', '\', '-', '_', '.', ' ') } | Select-Object -Unique).Count -eq 1) {
        return $named[0]
    }
    return (UVar 'PS_COMPUTED')
}

# What Vals answers for an expression it does not evaluate.
function Guess($ast) {
    if ($script:Exact) { return @(ExactVals $ast) }
    $script:Guessed = $true
    return (Flatten $ast)
}

function Flatten($ast) {
    # An expression we do not evaluate: keep what it NAMES. `Join-Path $env:X4_REFERENCE
    # 'libraries'` becomes "${X4_REFERENCE}/libraries", which is what it means.
    $bits = @()
    foreach ($n in $ast.FindAll({ param($x) $x -is [StringConstantExpressionAst] -or $x -is [VariableExpressionAst] }, $true)) {
        if ($n -is [StringConstantExpressionAst]) {
            if ($n.Parent -is [CommandAst] -and $n.Parent.CommandElements[0] -eq $n) { continue }   # a command NAME
            $bits += $n.Value
        } else { $bits += (VarValue $n) | Select-Object -First 1 }
    }
    if ($bits.Count -eq 0) { return @(UVar 'PS_EXPR') }
    return @(($bits -join '/'))
}

# The candidate maps group possible aliases by name. Scoped lookups check whether
# the grouped value can belong to more than one binding before trusting it.
function VarKey([string]$userPath) {
    $k = $userPath.ToLowerInvariant()
    if ($k -match '^(script|global|local|private):(.+)$') { return $Matches[2] }
    return $k
}
function Find-AmbiguousBindings([ScriptBlockAst]$ast) {
    $bindings = @{}
    $explicit = @{}
    $conflicts = @{}
    foreach ($variable in $ast.FindAll({ param($x) $x -is [VariableExpressionAst] }, $true)) {
        $path = $variable.VariablePath.UserPath
        $key = VarKey $path
        if ($path.Contains(':')) {
            if ($key -eq $path) { continue }   # a provider variable, such as env:
            $explicit[$key] = $true
        }
        if ($path -like 'global:*') {
            $binding = 'global'
        } elseif ($path -like 'script:*') {
            $binding = 'script'
        } else {
            $owner = $variable.Parent
            while ($null -ne $owner -and $owner -isnot [ScriptBlockAst]) { $owner = $owner.Parent }
            $binding = if ($null -eq $owner -or $owner -eq $ast) { 'script' }
                       else { 'block:' + $owner.Extent.StartOffset }
        }
        if (-not $bindings.ContainsKey($key)) { $bindings[$key] = $binding }
        elseif ($bindings[$key] -ne $binding) { $conflicts[$key] = $true }
    }
    foreach ($key in $conflicts.Keys) {
        if ($explicit.ContainsKey($key)) { $script:AmbiguousBindings[$key] = $true }
    }
}

function ReadVarKey([VariableExpressionAst]$variable, [bool]$report = $true) {
    $key = VarKey $variable.VariablePath.UserPath
    if ($report -and $script:AmbiguousBindings.ContainsKey($key)) {
        if ($null -eq $script:BindingDestination) {
            # Keep concrete candidates and attach uncertainty to their use.
            Unknown "PowerShell variable '$key' has ambiguous scope bindings"
        } elseif ($script:BindingDestination) {
            $script:AmbiguousBindings[$script:BindingDestination] = $true
        }
    }
    return $key
}

function CandidateVals($expression, [string]$destination) {
    # Eager assignment collection records dependencies for later lookups.
    # An empty destination is a value used solely as data.
    $saved = $script:BindingDestination
    $script:BindingDestination = $destination
    try { return @(Vals $expression) } finally { $script:BindingDestination = $saved }
}

function VarValue([VariableExpressionAst]$v) {
    $name = $v.VariablePath.UserPath
    # `@p` is a parameter set, never a value: opaque, so the guard asks. Defence in depth: the review measured no case
    # that reaches it once Bind-Static strips splat bindings (66 cases, both PowerShell versions).
    if ($v.Splatted) { return @(UVar $name) }
    $key = ReadVarKey $v
    if ($key -eq 'home') { return @(UVar 'HOME' $false) }
    if ($key -like 'env:*') { return @(UVar $name $false) }
    if ($key -eq 'pwd') { return @('.') }
    if ($key -eq 'null' -or $key -eq 'true' -or $key -eq 'false') { return @('') }
    if ($script:Exact) {
        if ($script:Resolving.ContainsKey($key)) { return @(UVar $name) }
        $script:Resolving[$key] = $true
        try { return @(VarHolds $v $key $name) } finally { $script:Resolving.Remove($key) }
    }
    return @(VarHolds $v $key $name)
}
function VarHolds([VariableExpressionAst]$v, [string]$key, [string]$name) {
    if ($script:Assign.ContainsKey($key) -and $null -ne $script:Assign[$key]) { return $script:Assign[$key] }
    # A variable holding COMMAND OUTPUT (`$t = Join-Path ...`, `$d = Get-Item ...`, a
    # foreach loop variable) or the pipeline item: resolved to the paths it holds when
    # they can be read statically, so it denies exactly as the literal spelling does.
    if ($script:AssignAll.ContainsKey($key) -or
        $key -eq '_' -or $key -eq 'psitem') {
        $r = Finalize (Resolve-Target $v)
        if ($r.known -and -not $r.filter -and @($r.paths).Count -ge 1) { return @($r.paths) }
    }
    return @(UVar $name)
}

function Vals($ast) {
    if ($null -eq $ast) { return @() }
    if ($ast -is [StringConstantExpressionAst]) { return @($ast.Value) }
    if ($ast -is [ConstantExpressionAst]) { return @([string]$ast.Value) }
    if ($ast -is [VariableExpressionAst]) { return VarValue $ast }
    if ($ast -is [ExpandableStringExpressionAst]) {
        if ($script:Exact) {
            $rows = Picks @($ast.NestedExpressions | ForEach-Object { , @(Vals $_) })
            if ($null -eq $rows) { return @(UVar 'PS_COMPUTED') }
            return @(foreach ($row in $rows) {
                # By position: replacing the text `$p` everywhere would also change the start of `$path`.
                $s = ''; $rest = $ast.Value; $i = 0
                foreach ($n in $ast.NestedExpressions) {
                    $k = $rest.IndexOf($n.Extent.Text, [StringComparison]::Ordinal)
                    if ($k -lt 0) { $s = UVar 'PS_COMPUTED'; $rest = ''; break }
                    $s += $rest.Substring(0, $k) + [string]$row[$i]
                    $rest = $rest.Substring($k + $n.Extent.Text.Length); $i++
                }
                $s + $rest
            })
        }
        $s = $ast.Value
        if ($ast.NestedExpressions.Count -gt 1) { $script:Guessed = $true }      # `$p` is also the start of `$path`
        foreach ($n in $ast.NestedExpressions) {
            $rep = if ($n -is [VariableExpressionAst]) { $held = @(VarValue $n); if ($held.Count -gt 1) { $script:Guessed = $true }; $held[0] }
                   else { $script:Guessed = $true; @((Finalize (Resolve-Target $n)).paths) | Select-Object -First 1 }
            # NestedExpressions carry their own source text; the Value holds it verbatim.
            if ($script:FoldAppends) {
                $count = [regex]::Matches($s, [regex]::Escape($n.Extent.Text)).Count
                Use-FoldBudget ($s.Length + [long]([string]$rep).Length * $count)
            }
            $s = $s.Replace($n.Extent.Text, [string]$rep)
        }
        return @($s)
    }
    if ($ast -is [ArrayLiteralAst]) { $r = @(); foreach ($e in $ast.Elements) { $r += Vals $e }; return $r }
    if ($ast -is [CommandExpressionAst]) { return Vals $ast.Expression }
    if ($ast -is [ParenExpressionAst] -or $ast -is [ArrayExpressionAst]) {
        $inner = if ($ast -is [ParenExpressionAst]) { $ast.Pipeline } else { $ast.SubExpression }
        # `@('a','b')` holds a STATEMENT BLOCK: read its one statement, or the elements
        # were flattened into the single path 'a/b' (found by this lane's replay).
        if ($inner -is [StatementBlockAst] -and $inner.Statements.Count -eq 1) { $inner = $inner.Statements[0] }
        if ($inner -is [PipelineAst] -and $inner.PipelineElements.Count -eq 1 -and $inner.PipelineElements[0] -is [CommandExpressionAst]) {
            return Vals $inner.PipelineElements[0].Expression
        }
        return (Guess $ast)
    }
    if ($ast -is [BinaryExpressionAst] -and $ast.Operator -eq [TokenKind]::Plus -and -not $script:Exact) {
        if ($ast.Left -isnot [StringConstantExpressionAst] -and $ast.Left -isnot [ExpandableStringExpressionAst]) { $script:Guessed = $true }
        $l = @(Vals $ast.Left); $r = @(Vals $ast.Right)
        if ($l.Count -eq 1 -and $r.Count -eq 1) {
            if ($script:FoldAppends) { Use-FoldBudget (([string]$l[0]).Length + ([string]$r[0]).Length) }
            return @($l[0] + $r[0])
        }
    }
    return (Guess $ast)
}

# ------------------------------------------------------------------ commands
$ALIASES = @{
    'rm' = 'remove-item'; 'del' = 'remove-item'; 'erase' = 'remove-item'; 'ri' = 'remove-item'
    'rd' = 'remove-item'; 'rmdir' = 'remove-item'
    'mv' = 'move-item'; 'move' = 'move-item'; 'mi' = 'move-item'
    'cp' = 'copy-item'; 'copy' = 'copy-item'; 'cpi' = 'copy-item'
    'ren' = 'rename-item'; 'rni' = 'rename-item'
    'sc' = 'set-content'; 'ac' = 'add-content'; 'clc' = 'clear-content'; 'ni' = 'new-item'
    'md' = 'new-item'; 'mkdir' = 'new-item'
    'cd' = 'set-location'; 'sl' = 'set-location'; 'chdir' = 'set-location'; 'pushd' = 'push-location'; 'popd' = 'pop-location'
    'gci' = 'get-childitem'; 'ls' = 'get-childitem'; 'dir' = 'get-childitem'; 'gi' = 'get-item'
    'iwr' = 'invoke-webrequest'; 'irm' = 'invoke-restmethod'; 'cli' = 'clear-item'
    'sp' = 'set-itemproperty'; 'rp' = 'remove-itemproperty'; 'cpp' = 'copy-itemproperty'; 'mp' = 'move-itemproperty'
    'si' = 'set-item'
    'sls' = 'select-string'; 'iex' = 'invoke-expression'; 'saps' = 'start-process'; 'start' = 'start-process'
    'tee' = 'tee-object'; 'where' = 'where-object'; '?' = 'where-object'; '%' = 'foreach-object'
    'foreach' = 'foreach-object'; 'select' = 'select-object'; 'sort' = 'sort-object'
}

# The last path component, as text. Never [IO.Path]::GetFileName: on Windows PowerShell 5.1 (.NET Framework) it
# THROWS on characters like a double quote or `<` (a quoted `& "$exe"`), so every such command failed translation and
# asked, where pwsh 7 (.NET Core) accepts them (MEASURED 2026-11-29: 13 hook tests failed under 5.1 on 4.3.0's code).
function LeafName([string]$s) {
    if (-not $s) { return '' }
    $t = $s.Replace([string][char]92, '/').Replace(':', '/')
    $i = $t.LastIndexOf('/')
    if ($i -ge 0) { return $t.Substring($i + 1) }
    return $t
}
function Canon([string]$name) {
    if (-not $name) { return '' }
    $n = (LeafName $name).ToLowerInvariant()
    if ($n -like '*.exe') { $n = $n.Substring(0, $n.Length - 4) }
    if ($ALIASES.ContainsKey($n)) { return $ALIASES[$n] }
    return $n
}

# A SPLAT (`Remove-Item @p`) is invisible to StaticParameterBinder: it binds nothing, so the
# delete had no path and reached no rule. A literal hashtable assigned in the same command
# is read here as if its keys were written as parameters. $script:SplatFor pins the table
# to the binding of the command that carries the splat, so an upstream Get-ChildItem bound
# in Scan-Upstream never reads the downstream command's splat.
$script:SplatNow = @{}
$script:SplatFor = $null
$SPLAT_ALIASES = @{ 'pspath' = 'literalpath'; 'lp' = 'literalpath'; 'fullname' = 'literalpath' }
function Bound($binding, [string[]]$names) {
    if ($null -ne $binding) {
        foreach ($n in $names) {
            if ($binding.BoundParameters.ContainsKey($n)) { return $binding.BoundParameters[$n] }
        }
    }
    if ($null -ne $script:SplatFor -and [object]::ReferenceEquals($binding, $script:SplatFor)) {
        foreach ($n in $names) {
            $want = $n.ToLowerInvariant()
            foreach ($k in $script:SplatNow.Keys) {
                $kk = if ($SPLAT_ALIASES.ContainsKey($k)) { $SPLAT_ALIASES[$k] } else { $k }
                if ($kk -eq $want) { return [pscustomobject]@{ Value = $script:SplatNow[$k]; ConstantValue = $null } }
            }
        }
    }
    return $null
}
function BVals($binding, [string[]]$names) {
    $b = Bound $binding $names
    if ($null -eq $b) { return @() }
    if ($null -ne $b.Value) { return @(Vals $b.Value) }
    if ($null -ne $b.ConstantValue) { return @([string]$b.ConstantValue) }
    return @()
}
function IsSet($binding, [string]$name) {
    $b = Bound $binding @($name)
    if ($null -eq $b) { return $false }
    if ($b.ConstantValue -is [bool]) { return $b.ConstantValue }
    if ($b.Value -is [VariableExpressionAst] -and $b.Value.VariablePath.UserPath -eq 'false') { return $false }
    return $true
}

$SOURCES = @('get-childitem', 'get-item')
$NARROWERS = @('where-object', 'select-object', 'select-string')

# ------------------------------------------------------------------ targets
# WHAT A VALUE NAMES AS A PATH (v3.3.0 release review, finding 1 -- CRITICAL). A delete
# target reaching Remove-Item through the PIPELINE, or through a variable holding command
# output, became `"${PS_PIPELINE_INPUT}"` / `"${t}"` -- an unresolved operand naming no
# root, so the delete ALLOWED while the literal spelling hard-denied. One mechanism now
# answers "which paths does this AST hold" for every writer: literals, variables assigned
# a literal OR command output earlier in the same command, foreach loop variables, `$_`,
# `.FullName`-style members, `(Join-Path ...)`, and the producers Get-Item /
# Get-ChildItem / Resolve-Path / Convert-Path / Join-Path / Write-Output. What it cannot
# read comes back known=$false, and a writer given such a target reports it UNKNOWN (ask).
#
# Result: @{ known; paths; filter; children; recurse }. `children` = the entries UNDER each
# path (Get-ChildItem), expanded by Finalize into `<p>/*` -- the spelling the Bash rules
# judge with glob_covers, so `gci <game> | Remove-Item` denies as `rm -rf <game>/*` does
# (finding 5).
$script:RDepth = 0
function RT([bool]$known, $paths, $filter = $null, [bool]$children = $false, [bool]$recurse = $false) {
    return @{ known = $known; paths = @($paths); filter = $filter; children = $children; recurse = $recurse }
}
function Unres($ast) {
    if ($script:Exact) {
        if ($null -eq $ast -or $script:Working.Contains($ast)) { return (RT $false @(UVar 'PS_COMPUTED')) }
        $v = @(ExactVals $ast)
        return (RT (-not (AnyOpaque $v)) $v)
    }
    $script:Guessed = $true
    return (RT $false @(Flatten $ast))
}
$PATH_MEMBERS = @('fullname', 'pspath', 'path', 'providerpath', 'literalpath', 'fullpath')

function Finalize($r) {
    if ($null -eq $r) { return (RT $false @(UVar 'PS_EXPR')) }
    if ($r.children -and -not $r.filter) {
        $kids = @($r.paths | ForEach-Object { ([string]$_).TrimEnd('/', '\') + '/*' })
        return (RT $r.known $kids $null $false $r.recurse)
    }
    return $r
}

function Resolve-Target($e) {
    if ($null -eq $e -or $script:RDepth -gt 12) { return (RT $false @(UVar 'PS_EXPR')) }
    $script:RDepth++
    try { return (Resolve-Target1 $e) } finally { $script:RDepth-- }
}

function Resolve-Target1($e) {
    if ($e -is [StringConstantExpressionAst] -or $e -is [ConstantExpressionAst] -or
        $e -is [ExpandableStringExpressionAst] -or $e -is [BinaryExpressionAst]) {
        $v = @(Vals $e)
        return (RT (-not (AnyOpaque $v)) $v)
    }
    if ($e -is [ArrayLiteralAst]) {
        $known = $true; $ps = @()
        foreach ($x in $e.Elements) { $r = Finalize (Resolve-Target $x); $known = $known -and $r.known; $ps += $r.paths }
        return (RT $known $ps)
    }
    if ($e -is [CommandExpressionAst]) { return (Resolve-Target $e.Expression) }
    if ($e -is [ParenExpressionAst]) { return (Resolve-Output $e.Pipeline) }
    if ($e -is [SubExpressionAst] -or $e -is [ArrayExpressionAst]) {
        $sb = $e.SubExpression
        if ($sb.Statements.Count -eq 1) { return (Resolve-Output $sb.Statements[0]) }
        return (Unres $e)
    }
    if ($e -is [PipelineAst] -or $e -is [StatementBlockAst]) { return (Resolve-Output $e) }
    if ($e -is [ConvertExpressionAst]) { return (Resolve-Target $e.Child) }
    if ($e -is [VariableExpressionAst]) {
        $name = $e.VariablePath.UserPath
        $k = ReadVarKey $e
        if ($k -like 'env:*' -or $k -eq 'home' -or $k -eq 'pwd' -or $k -eq 'null') { return (RT $true @(VarValue $e)) }
        if ($k -eq '_' -or $k -eq 'psitem') {
            $up = ItemSource $e
            if ($null -ne $up -and $up.known) { return $up }
            return (RT $false @(UVar 'PS_PIPELINE_ITEM'))
        }
        if ($script:Assign.ContainsKey($k) -and $null -ne $script:Assign[$k]) {
            $v = @($script:Assign[$k]); return (RT (-not (AnyOpaque $v)) $v)
        }
        # Assigned more than once (a loop body, an if/else): the UNION of every value --
        # known only when all of them are. Reading one would under-report the targets.
        if ($script:AssignAll.ContainsKey($k) -and $script:AssignAll[$k].Count -eq 1) {
            return (Resolve-Target $script:AssignAll[$k][0])     # keeps a gci's filter
        }
        if ($script:AssignAll.ContainsKey($k)) {
            $known = $true; $ps = @()
            foreach ($a in $script:AssignAll[$k]) {
                $r = Finalize (Resolve-Target $a)
                $known = $known -and $r.known -and -not $r.filter
                $ps += @($r.paths)
            }
            return (RT $known $ps)
        }
        return (RT $false @(UVar $name))
    }
    if ($e -is [InvokeMemberExpressionAst]) {
        if ($e.Static -and $e.Expression -is [TypeExpressionAst]) {
            $tail = TypeTail $e.Expression.TypeName.FullName
            $mn = MemberName $e
            if ($tail -eq 'path' -and $mn -in 'combine', 'join') {
                if ($script:Exact) { $v = @(ExactVals $e); return (RT (-not (AnyOpaque $v)) $v) }
                $script:Guessed = $true
                $known = $true; $bits = @()
                foreach ($x in $e.Arguments) {
                    $r = Finalize (Resolve-Target $x)
                    if (@($r.paths).Count -ne 1) { $known = $false }
                    $known = $known -and $r.known
                    $bits += @($r.paths)[0]
                }
                return (RT $known @(($bits | ForEach-Object { ([string]$_).TrimEnd('/', '\') }) -join '/'))
            }
            if (($tail -eq 'path' -and $mn -eq 'getfullpath') -or
                ($mn -eq 'new' -and $FILE_OBJECT_TAILS -contains $tail)) {
                if ($e.Arguments.Count -ge 1) { return (Resolve-Target $e.Arguments[0]) }
            }
        }
        return (Unres $e)
    }
    if ($e -is [MemberExpressionAst]) {
        $mn = MemberName $e
        if (-not $e.Static -and $PATH_MEMBERS -contains $mn) { return (Resolve-Target $e.Expression) }
        # `.Name` of a file object is its LEAF: `Join-Path $dst $_.Name` over gci output.
        if (-not $e.Static -and $mn -eq 'name') {
            $r = Finalize (Resolve-Target $e.Expression)
            return (RT $r.known @($r.paths | ForEach-Object { LeafOf $_ }))
        }
        return (Unres $e)
    }
    return (Unres $e)
}

# The objects a pipeline (or a single statement) OUTPUTS, as paths.
function Resolve-Output($p) {
    if ($p -is [StatementBlockAst]) {
        if ($p.Statements.Count -eq 1) { return (Resolve-Output $p.Statements[0]) }
        return (RT $false @(UVar 'PS_EXPR'))
    }
    if ($p -isnot [PipelineAst]) { return (Unres $p) }
    $els = @($p.PipelineElements)
    $last = $els[$els.Count - 1]
    if ($last -is [CommandExpressionAst]) {
        if ($els.Count -eq 1) { return (Resolve-Target $last.Expression) }
        return (Unres $p)
    }
    if ($last -is [CommandAst]) { return (Resolve-Produced $last $p) }
    return (Unres $p)
}

# -Path is a WILDCARD, where a backtick quotes the next character: `Remove-Item '01.c`at'` removes
# 01.cat (4.1.1 review round 3, F). -LiteralPath keeps the backtick. The unquoted spelling is judged
# beside the written one, so this can only widen a verdict. A backtick before a wildcard character
# keeps it literal, so that one stays as written: unquoted, `zzz_my`[1`]mod` read as a glob that
# deletes all of extensions/ (round 4, 4). Used for the deleting cmdlet's own -Path and for the
# -Path of a Get-Item / Get-ChildItem feeding it (round 4, 3).
function WithUnquoted($r) {
    $bare = @($r.paths | Where-Object { ([string]$_).Contains('`') } |
        ForEach-Object { ([string]$_) -replace '`([^`\[\]*?])', '$1' } |
        Where-Object { -not (@($r.paths) -ccontains $_) })
    if ($bare.Count) { return (RT $r.known (@($r.paths) + $bare) $r.filter $false $r.recurse) }
    return $r
}

# The paths a bound parameter holds, or $null when it is not bound.
function BTarget($binding, [string[]]$names) {
    $b = Bound $binding $names
    if ($null -eq $b) { return $null }
    if ($null -ne $b.Value) { return (Resolve-Target $b.Value) }
    if ($null -ne $b.ConstantValue) { return (RT $true @([string]$b.ConstantValue)) }
    return $null
}

$PATH_PRODUCERS = @('get-item', 'resolve-path', 'convert-path', 'get-itemproperty')
$NON_FS_PROVIDER = '(?i)^(env|variable|function|alias|hklm|hkcu|hkcr|hku|hkcc|registry|cert|wsman)(::|:)'
function LeafOf([string]$p) {
    $t = $p.TrimEnd('/', '\')
    $cut = [Math]::Max($t.LastIndexOf('/'), $t.LastIndexOf('\'))
    if ($cut -ge 0) { return $t.Substring($cut + 1) }
    return $t
}
function ParentOf([string]$p) {
    $t = $p.TrimEnd('/', '\')
    $cut = [Math]::Max($t.LastIndexOf('/'), $t.LastIndexOf('\'))
    if ($cut -gt 0) { return $t.Substring(0, $cut) }
    return '.'
}
# What ONE command at the end of a pipeline outputs, as paths.
function Bind-Static([CommandAst]$cmd) {
    # Windows PowerShell 5.1's StaticParameterBinder binds a splatted `@p` POSITIONALLY (as -Path), where
    # PowerShell 7 binds nothing (issue #35, MEASURED 2026-11-29): the hashtable variable then read as a path, so on
    # a PC without pwsh every splatted delete or move missed its real target. A splat is never a parameter VALUE:
    # strip it here, and let the caller read the splat table or treat the command as unresolved.
    $b = $null
    try { $b = [StaticParameterBinder]::BindCommand($cmd, $true) } catch { return $null }
    if ($null -ne $b) {
        foreach ($k in @($b.BoundParameters.Keys)) {
            $v = $b.BoundParameters[$k].Value
            if ($v -is [VariableExpressionAst] -and $v.Splatted) { [void]$b.BoundParameters.Remove($k) }
        }
    }
    return $b
}
function HasSplat([CommandAst]$cmd) {
    return (@($cmd.CommandElements | Where-Object { $_ -is [VariableExpressionAst] -and $_.Splatted }).Count -gt 0)
}
function Resolve-Produced([CommandAst]$cmd, $pipe) {
    $cn = Canon $cmd.GetCommandName()
    $b = Bind-Static $cmd
    # A splat on a PRODUCER is not read (its table is pinned to the consuming command): its output is unknown, never
    # the current directory its unbound -Path would default to (issue #35 follow-up, both PowerShell versions).
    if (HasSplat $cmd) { return (Unres $cmd) }
    $idx = if ($pipe -is [PipelineAst]) { [array]::IndexOf(@($pipe.PipelineElements), $cmd) } else { -1 }
    $fed = { if ($idx -gt 0) { Scan-Upstream $pipe $idx } else { $null } }
    if ($cn -eq 'join-path') {
        $base = BTarget $b @('Path')
        if ($null -eq $base) { $base = & $fed }
        $child = BTarget $b @('ChildPath')
        if ($null -eq $base -or $null -eq $child) { return (Unres $cmd) }
        $base = Finalize $base; $child = Finalize $child
        # Every base with every child: a loop variable over a literal list is several.
        $known = $base.known -and $child.known
        $tails = @($child.paths)
        $extra = Bound $b @('AdditionalChildPath')
        if ($null -ne $extra) {
            $ex = Finalize (Resolve-Target $extra.Value)
            $known = $known -and $ex.known
            $tails = @($tails | ForEach-Object { $_ + '/' + (@($ex.paths) -join '/') })
        }
        $limit = if ($script:Exact) { $MAX_VALUES } else { [int]::MaxValue }
        return (RT $known @(foreach ($row in (Pairs $base.paths $tails $limit)) { ([string]$row[0]).TrimEnd('/', '\') + '/' + $row[1] }))
    }
    if ($cn -eq 'split-path') {
        $base = BTarget $b @('Path', 'LiteralPath')
        if ($null -eq $base) { $base = & $fed }
        if ($null -eq $base) { return (Unres $cmd) }
        $base = Finalize $base
        $leaf = IsSet $b 'Leaf'
        return (RT $base.known @($base.paths | ForEach-Object { if ($leaf) { LeafOf $_ } else { ParentOf $_ } }))
    }
    if ($PATH_PRODUCERS -contains $cn -or $SOURCES -contains $cn) {
        $base = BTarget $b @('Path', 'LiteralPath')
        if ($null -eq $base) { $base = & $fed }
        if ($null -eq $base) { $base = RT $true @('.') }
        $base = Finalize $base
        if ($null -ne (Bound $b @('Path'))) { $base = WithUnquoted $base }
        if ($cn -ne 'get-childitem') { return $base }
        $f = @(BVals $b @('Filter', 'Include')) | Select-Object -First 1
        return (RT $base.known $base.paths $f $true (IsSet $b 'Recurse'))
    }
    # The folder it runs in, as `$PWD` is read; unknown when this text may have changed it.
    if ($cn -eq 'get-location' -and $script:Exact -and -not $script:Moves -and $cmd.CommandElements.Count -eq 1) { return (RT $true @('.')) }
    if ($cn -in 'write-output', 'echo') {
        $v = BTarget $b @('InputObject')
        if ($null -eq $v) { $v = & $fed }
        if ($null -ne $v) { return $v }
        return (Unres $cmd)
    }
    if ($NARROWERS -contains $cn -or $cn -eq 'sort-object' -or $cn -eq 'foreach-object') {
        $up = & $fed
        if ($null -ne $up) { return $up }
        return (Unres $cmd)
    }
    if ($cn -eq 'new-object' -and $null -ne $b) {
        $t = @(BVals $b @('TypeName')) | Select-Object -First 1
        if ($t -and $FILE_OBJECT_TAILS -contains (TypeTail $t)) {
            $al = Bound $b @('ArgumentList')
            if ($null -ne $al -and $null -ne $al.Value) {
                $v = $al.Value
                if ($v -is [ArrayLiteralAst]) { $v = $v.Elements[0] }
                return (Resolve-Target $v)
            }
        }
    }
    return (Unres $cmd)
}

# `$_` / `$PSItem`: the item of the ForEach-Object / Where-Object whose script block it sits
# in, i.e. whatever feeds THAT command.
function ItemSource([VariableExpressionAst]$v) {
    $n = $v.Parent
    while ($null -ne $n) {
        if ($n -is [ScriptBlockExpressionAst]) {
            $cmd = $n.Parent
            if ($cmd -is [CommandParameterAst]) { $cmd = $cmd.Parent }
            if ($cmd -is [CommandAst] -and (Canon $cmd.GetCommandName()) -in 'foreach-object', 'where-object') {
                $pipe = $cmd.Parent
                if ($pipe -is [PipelineAst]) {
                    $idx = [array]::IndexOf(@($pipe.PipelineElements), $cmd)
                    if ($idx -gt 0) { return (Finalize (Scan-Upstream $pipe $idx)) }
                }
            }
            return $null
        }
        $n = $n.Parent
    }
    return $null
}

# What arrives on this command's pipeline input: $null (nothing), or
# @{known; paths; filter; recurse; children}.
function Upstream([CommandAst]$c) {
    $node = $c
    while ($true) {
        $pipe = $node.Parent
        if ($pipe -is [PipelineAst]) {
            $idx = [array]::IndexOf(@($pipe.PipelineElements), $node)
            if ($idx -gt 0) { return (Scan-Upstream $pipe $idx) }
        }
        # Not fed directly. Inside a script block handed to ForEach-Object/Where-Object,
        # `$_` is THAT command's pipeline item, so look upstream of it instead.
        $outer = $node.Parent
        while ($null -ne $outer -and $outer -isnot [CommandAst]) { $outer = $outer.Parent }
        if ($null -eq $outer) { return $null }
        if ((Canon $outer.GetCommandName()) -notin @('foreach-object', 'where-object')) { return $null }
        $node = $outer
    }
}

# The objects arriving at element $idx of $pipe, walking back over pass-through commands.
# NOT finalized: a Get-ChildItem source keeps `children`, so a narrower downstream can
# still scope it to a filtered find.
function Scan-Upstream([PipelineAst]$pipe, [int]$idx) {
    $narrowed = $false
    $r = $null
    for ($i = $idx - 1; $i -ge 0; $i--) {
        $e = $pipe.PipelineElements[$i]
        if ($e -is [CommandExpressionAst]) { $r = Resolve-Target $e.Expression; break }
        if ($e -isnot [CommandAst]) { break }
        $cn = Canon $e.GetCommandName()
        if ($NARROWERS -contains $cn) { $narrowed = $true; continue }
        if ($cn -eq 'sort-object' -or $cn -eq 'foreach-object') { continue }
        $r = Resolve-Produced $e $pipe
        break
    }
    if ($null -eq $r) { return (RT $false @(UVar 'PS_PIPELINE_INPUT')) }
    if ($narrowed -and -not $r.filter) {
        $r = RT $r.known $r.paths 'PS_FILTERED' $false $r.recurse
    }
    return $r
}

# The paths a destructive cmdlet acts on, seeing through the pipeline where it must.
# Returns @{paths; scoped} -- `scoped` = only SOME entries under each path (a filter).
#
# A DELETE target ($delete: Remove-Item, a Move-Item/Rename-Item SOURCE) that cannot be
# resolved is reported UNKNOWN (ask), never passed as a path that merely names nothing
# (finding 1, CRITICAL): deletes are the one channel with nothing behind them, which is
# also why the Bash half judges an unresolved delete operand conservatively.
#
# A WRITE target that cannot be resolved is NOT: it goes to the rules as its text, which
# is the Bash half's standing write convention (an unresolved operand fires only when it
# names a root or a root variable). MEASURED before scoping it this way, over the 1,524
# historical PowerShell commands: failing closed on writes too added 28 asks on routine
# work (Copy-Item/Set-Content/New-Item into scratch dirs through loop variables), every
# one a false positive -- friction that could not be scoped away, so it was not shipped.
function Targets([CommandAst]$c, $binding, [string[]]$names, [bool]$delete = $false) {
    $r = BTarget $binding $names
    if ($null -eq $r) {
        $r = Upstream $c
        if ($null -eq $r) {
            # A writing cmdlet with NO resolvable target is not a no-op to the guard: it is
            # an UNKNOWN target (a splat, a runtime-only value), and the hook asks.
            Unknown "$($c.GetCommandName()): no target path could be resolved"
            return @{ paths = @(); scoped = $false }
        }
    }
    $r = Finalize $r
    # A NON-FILESYSTEM provider path is not a file: `Remove-Item Env:X4_GAME` unsets a
    # variable. Read as a path it named the root its variable name spells (MEASURED in
    # this lane's replay: an ask on clearing X4_* variables before an installer test).
    $r = RT $r.known @($r.paths | Where-Object { [string]$_ -notmatch $NON_FS_PROVIDER }) $r.filter $false $r.recurse
    if ($null -ne (Bound $binding @('Path'))) { $r = WithUnquoted $r }
    if ($delete -and (-not $r.known -or (AnyOpaque $r.paths))) {
        Unknown "$($c.GetCommandName()): a delete target the guard cannot resolve: $($c.Extent.Text)"
    }
    return @{ paths = @($r.paths); scoped = [bool]$r.filter; filter = $r.filter; recurse = $r.recurse }
}

# A write DESTINATION (`-Destination`, `-DestinationPath`, `-OutFile` ...): the paths it
# resolves to (a variable holding Join-Path/Get-Item output included), or its text. The
# write convention above: no UNKNOWN. $null when not given at all.
function WriteDest($binding, [string[]]$names, [string]$what) {
    $r = BTarget $binding $names
    if ($null -eq $r) { return $null }
    return @((Finalize $r).paths)
}

function Words([string[]]$ws) { return (($ws | ForEach-Object { Q $_ }) -join ' ') }

# STOP-PARSING `--%` (2026-12-06; pwsh 7 and 5.1 MEASURED identical). An UNQUOTED `--%` token -- an element whose
# source text is exactly `--%` -- makes the rest of the line up to `|` or its end ONE verbatim element, handed to
# the program as typed with `%NAME%` expanded from the environment; `;` does not end it. Read as one opaque
# word, `cmd /c --% rd /s /q <reference>` and `robocopy --% <empty> <reference> /MIR` reached no rule (both
# ALLOWED in 4.3.2). A quoted `'--%'`/`"--%"` or a backtick `` `--% `` is an ordinary argument and stays one.
function IsStopParsing($e) {
    return ($e -is [StringConstantExpressionAst]) -and ($e.Extent.Text -eq '--%')
}
# The verbatim text as the program's own command line reads it: whitespace separates words, double quotes group
# and are removed. A `%NAME%` part is environment text at run time, so it is an UNRESOLVED part, never literal.
# `""` inside a quoted word is a literal quote to most programs, so where the words end is not known: reported unread.
# So are two forms only cmd reads: `"rd /s /q "<path>""`, whose outer quotes cmd takes off (seen by a quote that closes
# after a space with text right behind it), and `^"`, a plain quote to cmd and a caret in the path to other programs.
function Split-Verbatim([string]$text) {
    $words = New-Object Collections.Generic.List[string]
    $cur = New-Object Text.StringBuilder
    $inq = $false; $have = $false; $justClosed = $false
    if ($text.Contains('^"') -or $text -match '^[^"]*(?:"[^"]*"[^"]*)*"[^"]*\s"[^\s"]') { Unknown "--%: a nested or escaped quote the guard cannot place: $text" }
    foreach ($ch in $text.ToCharArray()) {
        if ($ch -eq '"') {
            if ($justClosed) { Unknown "--%: a doubled quote inside quotes the guard cannot place: $text" }
            $justClosed = $inq; $inq = -not $inq; $have = $true; continue
        }
        $justClosed = $false
        if (-not $inq -and [char]::IsWhiteSpace($ch)) {
            if ($have) { $words.Add($cur.ToString()); [void]$cur.Clear(); $have = $false }
            continue
        }
        [void]$cur.Append($ch); $have = $true
    }
    if ($have) { $words.Add($cur.ToString()) }
    $out = @()
    foreach ($w in $words) {
        $out += [regex]::Replace($w, '%([A-Za-z_][A-Za-z0-9_]*)%', { param($m) UVar ('env:' + $m.Groups[1].Value) })
    }
    return $out
}

function Redirs([CommandBaseAst]$c) {
    $r = ''
    foreach ($x in $c.Redirections) {
        if ($x -isnot [FileRedirectionAst]) { continue }
        $loc = $x.Location
        if ($loc -is [VariableExpressionAst] -and $loc.VariablePath.UserPath -eq 'null') { continue }
        $op = if ($x.Append) { '>>' } else { '>' }
        foreach ($t in (OneOrAll @(Vals $loc))) { $r += " $op " + (Q $t) }
    }
    return $r
}

$WRITERS = @('remove-item', 'move-item', 'copy-item', 'rename-item', 'set-content', 'out-file',
             'add-content', 'clear-content', 'new-item', 'clear-item', 'set-itemproperty',
             'remove-itemproperty', 'clear-itemproperty', 'new-itemproperty', 'rename-itemproperty',
             'set-acl', 'copy-itemproperty', 'move-itemproperty', 'expand-archive', 'compress-archive')

#: Verbs whose cmdlets do not write files (reading, formatting, stream output, flow). An
#: UNKNOWN cmdlet with any OTHER verb that names a protected path is reported (the hook
#: checks the path against its roots and asks): the translator cannot know every module's
#: cmdlets, and a write it does not model must not read as no write (review item 6).
#: The write-capable cmdlets that DO carry one of these verbs are mapped explicitly
#: above the default: Out-File, Add-Content, New-Item(Property), Start-Transcript,
#: Start-Process -Redirect*, Invoke-WebRequest/RestMethod -OutFile, Add-Type -OutputAssembly.
$SAFE_VERBS = @('get', 'test', 'select', 'format', 'measure', 'join', 'split', 'resolve',
                'convertto', 'convertfrom', 'compare', 'find', 'group', 'sort', 'where', 'foreach',
                'wait', 'show', 'read', 'write', 'trace', 'import', 'out', 'start', 'stop', 'push',
                'pop', 'enter', 'exit', 'debug', 'receive', 'invoke', 'new', 'add', 'use', 'tee',
                'suspend', 'resume', 'confirm', 'approve', 'search', 'watch', 'ping', 'step')

# The lines of a command that takes every source to one target.
function Transfers([string]$verb, $from, $to, [string]$red) {
    $from = @($from); $to = @($to)
    if ($to.Count -le 1 -or $from.Count * $to.Count -le $PAIRED_LINES) { foreach ($d in $to) { "$verb $(Words $from) $(Q $d)$red" } }
    else { foreach ($row in (Pairs $from $to 0)) { "$verb $(Q $row[0]) $(Q $row[1])$red" } }
}

function Translate-Command([CommandAst]$c) {
    $lines = New-Object Collections.Generic.List[string]
    $raw = $c.GetCommandName()
    if ($null -eq $raw) {
        $first = $c.CommandElements[0]
        if ($first -is [ScriptBlockExpressionAst]) { return $lines }   # its body is walked on its own
        $raw = @(Vals $first) | Select-Object -First 1
        # F10: a command NAME the translator cannot read (`& $R`, `. $R`, `& "$($R)-Item"`,
        # `& (Get-Command $n)`). Its speculative readings go first; the command itself then
        # travels under a NAMED unknown, so the hook asks when it is given a protected path.
        if (-not (IsLiteralName $first)) {
            foreach ($l in (Dynamic-Readings $c ([string]$raw))) { if ($l) { $lines.Add($l) } }
            if (IsResolved ([string]$raw)) { $raw = UVar 'PS_COMMAND' }
        }
    }
    $name = Canon $raw
    $dataOnly = $name -in 'echo', 'write-output', 'write-host', 'write-debug', 'write-verbose',
                          'write-information', 'write-warning'
    $binding = $null
    $binding = Bind-Static $c
    if ($null -eq $binding) { $binding = [pscustomobject]@{ BoundParameters = @{} } }
    $red = Redirs $c
    # Splats on this command: a literal hashtable is resolved; anything else leaves the
    # parameters UNKNOWN.
    $script:SplatNow = @{}; $script:SplatFor = $binding
    $splatUnknown = ''
    foreach ($e in $c.CommandElements) {
        if ($e -is [VariableExpressionAst] -and $e.Splatted) {
            $key = ReadVarKey $e (-not $dataOnly)
            if ($script:Tables.ContainsKey($key) -and $null -ne $script:Tables[$key]) {
                foreach ($k in $script:Tables[$key].Keys) { $script:SplatNow[$k] = $script:Tables[$key][$k] }
            } else { $splatUnknown = $e.VariablePath.UserPath }
        }
    }
    # A splat plus a POSITIONAL argument: which parameter the positional binds depends on the splat's keys at run
    # time (pwsh 7's static binder ignores the splat and puts it on -Path; 5.1 shifts it a slot). MEASURED in the
    # issue #35 review: `Move-Item @p 'C:/x'` read as `mv 'C:/x' .`, the save never named. Such a target is UNKNOWN.
    # A value counts as named only when the binder bound it to the parameter named right before it.
    $splatPositional = $false
    if (HasSplat $c) {
        $boundBy = @{}
        foreach ($k in $binding.BoundParameters.Keys) {
            $bv = $binding.BoundParameters[$k].Value
            if ($null -ne $bv) { $boundBy[$bv] = $k }
        }
        for ($i = 1; $i -lt $c.CommandElements.Count; $i++) {
            $e = $c.CommandElements[$i]
            if ($e -is [CommandParameterAst]) { continue }
            if ($e -is [VariableExpressionAst] -and $e.Splatted) { continue }
            $prev = $c.CommandElements[$i - 1]
            $k = $boundBy[$e]
            $named = ($null -ne $k -and $prev -is [CommandParameterAst] -and $null -eq $prev.Argument -and
                      $k.ToLowerInvariant().StartsWith($prev.ParameterName.ToLowerInvariant()))
            if (-not $named) { $splatPositional = $true }
        }
    }
    # A LOCATION change through an unresolved splat (`Set-Location @p`, `cd @p`, `pushd @p`) leaves every later RELATIVE
    # path judged in the wrong folder, so it is unknown like a writer's (issue #35 round 5, MEASURED: a denied relative
    # delete of the reference tree read as advise after `$p | Out-Host; Set-Location @p`).
    if ($WRITERS -contains $name -or @('set-location', 'push-location') -contains $name) {
        if ($splatUnknown) { Unknown "$raw @${splatUnknown}: splatted parameters that cannot be resolved" }
        if ($splatPositional) { Unknown "${raw}: a splat with a positional argument, whose parameter depends on the splat" }
    }
    switch ($name) {
        'remove-item' {
            $t = Targets $c $binding @('Path', 'LiteralPath') $true
            $pat = @(BVals $binding @('Filter', 'Include')) | Select-Object -First 1
            if ($pat -and $pat -ne '*' -and $pat -ne '*.*') { $t.scoped = $true; $t.filter = $pat }
            foreach ($p in $t.paths) {
                if ($t.scoped) {
                    $lines.Add("find $(Q $p) -name $(Q $t.filter) -delete$red")
                    # -Recurse deletes a folder that matches WITH its files, which find -delete cannot.
                    if (IsSet $binding 'Recurse') { $lines.Add("rm -rf $(Words (Entries @{ paths = @($p); filter = $t.filter }))") }
                }
                else { $lines.Add("rm -rf $(Q $p)$red") }
            }
            return $lines
        }
        { $_ -in 'move-item', 'copy-item' } {
            $t = Targets $c $binding @('Path', 'LiteralPath') ($name -eq 'move-item')
            $dsts = @(OneOrAll (WriteDest $binding @('Destination') $raw))
            if (-not $dsts) { $dsts = @('.') }
            $verb = if ($name -eq 'move-item') { 'mv' } else { 'cp -r' }
            if ($t.paths.Count) { foreach ($l in (Transfers $verb $t.paths $dsts $red)) { $lines.Add($l) } }
            return $lines
        }
        'rename-item' {
            $t = Targets $c $binding @('Path', 'LiteralPath') $true
            $nns = @(OneOrAll (BVals $binding @('NewName')))
            if (-not $nns.Count) { $nns = @($null) }
            foreach ($row in (Pairs $t.paths $nns $PAIRED_LINES)) {
                $p, $nn = $row
                $dst = $nn
                if ($nn -and $nn -notmatch '[/\\]') {
                    $cut = [Math]::Max($p.LastIndexOf('/'), $p.LastIndexOf('\'))
                    $dst = if ($cut -ge 0) { $p.Substring(0, $cut + 1) + $nn } else { $nn }
                }
                $lines.Add("mv $(Q $p) $(Q $dst)$red")
            }
            return $lines
        }
        { $_ -in 'set-content', 'out-file', 'add-content' } {
            $t = Targets $c $binding @('Path', 'LiteralPath', 'FilePath')
            $op = if ($name -eq 'add-content' -or (IsSet $binding 'Append')) { '>>' } else { '>' }
            foreach ($p in $t.paths) { $lines.Add(": $op $(Q $p)$red") }
            return $lines
        }
        # Export-* and Tee-Object write a file only when given one: Export-ModuleMember and
        # `Tee-Object -Variable` take none, and must not read as a write with no target.
        { $_ -like 'export-*' -or $_ -eq 'tee-object' } {
            $ps = @(WriteDest $binding @('Path', 'LiteralPath', 'FilePath') $raw)
            if ($ps.Count -eq 0) { break }
            $op = if (IsSet $binding 'Append') { '>>' } else { '>' }
            foreach ($p in $ps) { $lines.Add(": $op $(Q $p)$red") }
            return $lines
        }
        'clear-item' {
            $t = Targets $c $binding @('Path', 'LiteralPath')
            foreach ($p in $t.paths) { $lines.Add("truncate -s 0 $(Q $p)$red") }
            return $lines
        }
        # Properties and ACLs of a FILE: a modification that truncates nothing.
        { $_ -in 'set-itemproperty', 'remove-itemproperty', 'clear-itemproperty', 'new-itemproperty',
                 'rename-itemproperty', 'set-acl' } {
            $t = Targets $c $binding @('Path', 'LiteralPath')
            foreach ($p in $t.paths) { $lines.Add(": >> $(Q $p)$red") }
            return $lines
        }
        { $_ -in 'copy-itemproperty', 'move-itemproperty' } {
            $d = @(WriteDest $binding @('Destination') $raw) | Select-Object -First 1
            if (IsResolved $d) { $lines.Add(": >> $(Q $d)$red") } else { Unknown "$raw to a destination that cannot be resolved" }
            if ($name -eq 'move-itemproperty') {
                $t = Targets $c $binding @('Path', 'LiteralPath')
                foreach ($p in $t.paths) { $lines.Add(": >> $(Q $p)$red") }
            }
            return $lines
        }
        'expand-archive' {
            $t = Targets $c $binding @('Path', 'LiteralPath')
            $ds = @(OneOrAll (WriteDest $binding @('DestinationPath') $raw))
            if (-not $ds) { $ds = @('.') }
            foreach ($l in (Transfers 'cp -r' $t.paths $ds $red)) { $lines.Add($l) }
            return $lines
        }
        'compress-archive' {
            $ds = @(OneOrAll (WriteDest $binding @('DestinationPath') $raw))
            if (-not $ds) { Unknown "Compress-Archive with no resolvable -DestinationPath"; return $lines }
            $op = if (IsSet $binding 'Update') { '>>' } else { '>' }
            foreach ($d in $ds) { $lines.Add(": $op $(Q $d)$red") }
            return $lines
        }
        { $_ -in 'invoke-webrequest', 'invoke-restmethod' } {
            foreach ($p in @(WriteDest $binding @('OutFile') $raw)) { $lines.Add(": > $(Q $p)$red") }
            return $lines
        }
        'start-transcript' {
            $ps = @(WriteDest $binding @('Path', 'LiteralPath', 'OutputDirectory') $raw)
            $op = if (IsSet $binding 'Append') { '>>' } else { '>' }
            foreach ($p in $ps) { $lines.Add(": $op $(Q $p)$red") }
            return $lines
        }
        'add-type' {
            foreach ($p in @(WriteDest $binding @('OutputAssembly') $raw)) { $lines.Add(": > $(Q $p)$red") }
            return $lines
        }
        'clear-content' {
            $t = Targets $c $binding @('Path', 'LiteralPath')
            foreach ($p in $t.paths) { $lines.Add("truncate -s 0 $(Q $p)$red") }
            return $lines
        }
        'new-item' {
            $paths = @(WriteDest $binding @('Path') $raw)
            if ($paths.Count -eq 0) { $paths = @('.') }
            $nms = @(OneOrAll (BVals $binding @('Name')))
            if (-not $nms.Count) { $nms = @($null) }
            $type = (@(BVals $binding @('ItemType')) | Select-Object -First 1)
            $isDir = ((LeafName $raw).ToLowerInvariant() -in 'md', 'mkdir') -or ($type -and $type.ToLowerInvariant() -eq 'directory')
            # F331 follow-up: a LINK item carries a TARGET (-Value, alias -Target), and every later
            # write through the link lands there. It was emitted as an append to the link path
            # alone, so no rule saw the target: it now travels as `ln`, which the Bash half judges
            # by its target. An unreadable or missing target stays a variable -> the hook asks.
            # F331 review, MEASURED in PowerShell 7.6.6: -ItemType is resolved as a case-insensitive
            # PREFIX -- d/c Directory, f File, s SymbolicLink, j Junction, h HardLink (no two share a
            # first letter) -- so `-ItemType J` makes a junction. A NON-LITERAL type may be a link:
            # its -Value, when given, is judged as a link target (unreadable -> refused).
            $tl = if ($type) { ([string]$type).ToLowerInvariant() } else { '' }
            $linkKind = ''
            if ($tl -and -not (IsResolved $tl)) {
                if (@(BVals $binding @('Value')).Count -gt 0) { $linkKind = 'symboliclink' }
            } elseif ($tl) {
                foreach ($kn in 'symboliclink', 'junction', 'hardlink') { if ($kn.StartsWith($tl)) { $linkKind = $kn; break } }
            }
            $isLink = [bool]$linkKind
            $linkTo = $null
            if ($isLink) {
                $linkTo = @(BVals $binding @('Value')) | Select-Object -First 1
                if ($null -eq $linkTo -or "$linkTo" -eq '') { $linkTo = UVar 'PS_LINK_TARGET' }
            }
            foreach ($row in (Pairs $paths $nms $PAIRED_LINES)) {
                $p, $nm = $row
                $full = if ($nm) { $p.TrimEnd('/', '\') + '/' + $nm } else { $p }
                if ($isLink) {
                    $lnv = if ($linkKind -eq 'hardlink') { 'ln' } else { 'ln -s' }
                    $lines.Add("$lnv -- $(Q $linkTo) $(Q $full)")
                }
                if ($isDir) { $lines.Add("mkdir -p $(Q $full)$red") }
                elseif (IsSet $binding 'Force') { $lines.Add(": > $(Q $full)$red") }
                else { $lines.Add(": >> $(Q $full)$red") }
            }
            return $lines
        }
        'set-location' {
            $p = OneOrUnknown (BVals $binding @('Path', 'LiteralPath'))
            if ($p) { $lines.Add("cd $(Q $p)") }
            # `Set-Location -StackName s` makes s the default stack. MEASURED (pwsh 7): a stack that
            # does not exist is refused ("Cannot find path") and the default stays, so a name this
            # command never pushed leaves it; an unreadable name becomes its own '?' token.
            if ($null -ne (Bound $binding @('StackName'))) {
                $s = LocStack $binding
                if ($s.StartsWith('?') -or $s -eq 'default' -or $script:LocPushes.Contains($s)) { $script:LocDefault = $s }
            }
            return $lines
        }
        'push-location' {
            $p = OneOrUnknown (BVals $binding @('Path', 'LiteralPath'))
            # No path: the current location is pushed and stays in force.
            $lines.Add($(if ($p) { "pushd $(Q $p)" } else { 'pushd .' }))
            $script:LocPushes.Add((LocStack $binding))
            return $lines
        }
        'pop-location' {
            foreach ($l in (LocPop (LocStack $binding))) { $lines.Add($l) }
            return $lines
        }
        'select-string' {
            $pat = @(BVals $binding @('Pattern')) | Select-Object -First 1
            $paths = @(BVals $binding @('Path', 'LiteralPath'))
            $flag = ''
            if ($paths.Count -eq 0) {
                $up = Upstream $c
                if ($null -ne $up -and $up.known) { $paths = $up.paths; if ($up.recurse) { $flag = ' -r' } }
            }
            $lines.Add("grep$flag -e $(Q $pat) $(Words $paths)$red")
            return $lines
        }
        'invoke-expression' {
            $cb = Bound $binding @('Command')
            $ast = if ($null -ne $cb) { $cb.Value } else { $null }
            # 4.0.1 batch: `'<text>' | iex` runs <text> exactly as `iex '<text>'` does, and was
            # refused as unreadable. Only a lone string CONSTANT (nothing expanded) piped straight
            # into a bare iex (a two-element pipeline) is read; any other upstream stays unreadable.
            if ($null -eq $ast -and @($c.CommandElements).Count -eq 1 -and $c.Parent -is [PipelineAst]) {
                $els = @($c.Parent.PipelineElements)
                if ($els.Count -eq 2 -and [object]::ReferenceEquals($els[1], $c) -and
                    $els[0] -is [CommandExpressionAst] -and $els[0].Redirections.Count -eq 0 -and
                    $els[0].Expression -is [StringConstantExpressionAst]) {
                    $ast = $els[0].Expression
                }
            }
            foreach ($l in (Translate-Code $ast "Invoke-Expression" $c.Extent.Text)) { $lines.Add($l) }
            return $lines
        }
        # .NET file WRITERS built with New-Object (finding 4): `New-Object IO.StreamWriter
        # <p>` truncates <p> exactly as [IO.StreamWriter]::new(<p>) does.
        'new-object' {
            $tn = @(BVals $binding @('TypeName')) | Select-Object -First 1
            $al = Bound $binding @('ArgumentList')
            $args2 = @()
            if ($null -ne $al -and $null -ne $al.Value) {
                $v = $al.Value
                # `New-Object T($a, $b)` binds the PARENTHESISED list as one argument.
                if ($v -is [ParenExpressionAst] -and $v.Pipeline -is [PipelineAst] -and
                    $v.Pipeline.PipelineElements.Count -eq 1 -and $v.Pipeline.PipelineElements[0] -is [CommandExpressionAst]) {
                    $v = $v.Pipeline.PipelineElements[0].Expression
                }
                $args2 = if ($v -is [ArrayLiteralAst]) { @($v.Elements) } else { @($v) }
            }
            if ($tn) { foreach ($l in (DotNet-Call $tn 'new' $args2 $c.Extent.Text)) { $lines.Add($l) } }
            return $lines
        }
        'start-process' {
            $fp = @(BVals $binding @('FilePath')) | Select-Object -First 1
            $al = @(BVals $binding @('ArgumentList'))
            # Start-Process JOINS its argument list into one command line.
            $words = @($fp)
            foreach ($m in [regex]::Matches(($al -join ' '), '"([^"]*)"|(\S+)')) {
                $words += if ($m.Groups[1].Success) { $m.Groups[1].Value } else { $m.Groups[2].Value }
            }
            if ($fp) { $lines.Add((Words $words) + $red) }
            foreach ($p in @(BVals $binding @('RedirectStandardOutput', 'RedirectStandardError'))) {
                $lines.Add(": > $(Q $p)")
            }
            return $lines
        }
    }
    # An UNKNOWN cmdlet with a verb that may write: every argument goes to the hook under
    # a marker verb, and the hook -- which holds the roots -- asks if one names a
    # protected tree (see $SAFE_VERBS).
    $vn = LeafName $raw
    if ($vn -match '^([A-Za-z]+)-[A-Za-z]' -and $vn -notmatch '[./\\]' -and
        $SAFE_VERBS -notcontains $Matches[1].ToLowerInvariant()) {
        $uw = @('x4-unknown-cmdlet', $vn)
        for ($i = 1; $i -lt $c.CommandElements.Count; $i++) {
            $e = $c.CommandElements[$i]
            if ($e -is [CommandParameterAst]) {
                if ($null -ne $e.Argument) { $uw += @(Vals $e.Argument) }
            } else { $uw += @(Vals $e) }
        }
        $lines.Add((Words $uw))
    }
    # Anything else -- a native program (git, python, bash -c, cmd /c, pwsh -c) or a
    # harmless cmdlet -- goes through WORD FOR WORD, so the Bash rule set sees it exactly
    # as it would have seen it typed into Bash.
    $w = New-Object Collections.Generic.List[string]
    $w.Add((Q $raw))
    for ($i = 1; $i -lt $c.CommandElements.Count; $i++) {
        $e = $c.CommandElements[$i]
        if (IsStopParsing $e) {
            # Everything after it is the program's own command line: its words, as the program reads them.
            if ($i + 1 -lt $c.CommandElements.Count) {
                # Programs disagree about a backslash before a quote: the C runtime passes a literal quote on (so a nested
                # PowerShell reads a path inside it), cmd's rd and robocopy take `"<dir>\"` as the folder. Reading it either
                # way hides a target from the rules, so the command is reported as unread instead.
                if ($c.CommandElements[$i + 1].Extent.Text.Contains('\"')) { Unknown "--%: an escaped quote the guard cannot place: $($c.Extent.Text)" }
                foreach ($v in (Split-Verbatim ([string]$c.CommandElements[$i + 1].Extent.Text))) { $w.Add((Q $v)) }
            }
            break
        }
        if ($e -is [CommandParameterAst]) {
            # A parameter name is an identifier, so it goes out BARE: a quoted '-A' is an
            # operand to the rules, not a flag, and `git add -A` must still read as one.
            $pn = '-' + $e.ParameterName
            $w.Add($(if ($pn -match '^-[A-Za-z0-9_?-]+$') { $pn } else { Q $pn }))
            if ($null -ne $e.Argument) {
                $values = if ($dataOnly) { CandidateVals $e.Argument '' } else { Vals $e.Argument }
                foreach ($v in $values) { $w.Add((Q $v)) }
            }
        } else {
            $values = if ($dataOnly) { CandidateVals $e '' } else { Vals $e }
            foreach ($v in $values) { $w.Add((Q $v)) }
        }
    }
    $lines.Add(($w -join ' ') + $red)
    return $lines
}

# ------------------------------------------------------------------ methods
# File-system METHODS, static and instance (AUDIT-2026-09-24 HK-1 review item 2). Only
# [IO.File]/[IO.Directory] statics were mapped, so `(Get-Item <p>).Delete()`, a
# `$_.Delete()` over gci output, [FileInfo]/[DirectoryInfo] instances, `[Directory]` under
# `using namespace System.IO` and VisualBasic's FileSystem reached no rule.
#
# Types are matched on the LAST segment of their name, so a `using namespace` spelling and
# the full one agree. A static on any OTHER type is not a file operation -- `[string]::Copy`
# and `[array]::Copy` are ordinary.
$FILE_STATIC_TAILS = @('file', 'directory', 'filesystem')
$FILE_OBJECT_TAILS = @('fileinfo', 'directoryinfo', 'filesysteminfo')
#: Instance members that are a file operation on ANY receiver we cannot identify: an
#: unresolved receiver with one of these is UNKNOWN (ask), never "not a file".
$STRONG_MEMBERS = @('delete', 'moveto', 'encrypt', 'decrypt', 'create', 'createtext',
                    'appendtext', 'openwrite', 'createsubdirectory', 'setaccesscontrol')
#: Members that are ALSO ordinary on strings/arrays/streams ('abc'.Replace, $a.CopyTo):
#: a file operation only when the receiver is identified as a file object.
$AMBIG_MEMBERS = @('copyto', 'replace', 'open')

function TypeTail($typeName) {
    $n = [string]$typeName
    return $n.Split('.')[-1].ToLowerInvariant()
}

function MemberName($m) { return ($m.Member.Extent.Text).Trim("'", '"').ToLowerInvariant() }

function FirstVal($ast) { return @(OneOrAll (Vals $ast)) | Select-Object -First 1 }
# The arguments a call takes, in rows that hold every value of every argument at least once (the first reading has
# one row). Not every combination: a source and a target are judged each for itself.
function ArgRows($asts) {
    if (-not $script:Exact) { return @{ rows = @(, @(foreach ($x in $asts) { FirstVal $x })) } }
    $vals = @($asts | ForEach-Object { $v = @(Vals $_); if (-not $v.Count) { $v = @($null) }; , $v })
    $most = 1
    foreach ($v in $vals) { if ($v.Count -gt $most) { $most = $v.Count } }
    $rows = New-Object Collections.ArrayList
    for ($i = 0; $i -lt $most; $i++) { [void]$rows.Add(@(foreach ($v in $vals) { $v[$i % $v.Count] })) }
    return @{ rows = $rows }
}

function IsResolved([string]$v) { return ($null -ne $v) -and ($v -notmatch "[$SOH$STX]") }

# What a receiver IS: @{ kind = 'file'; paths; filter } | @{ kind = 'notfile' } |
# @{ kind = 'unknown' }.
function Resolve-FileObject($e, [int]$depth = 0) {
    if ($depth -gt 6 -or $null -eq $e) { return @{ kind = 'unknown' } }
    if ($e -is [StringConstantExpressionAst] -or $e -is [ExpandableStringExpressionAst] -or
        $e -is [ConstantExpressionAst] -or $e -is [ArrayLiteralAst] -or $e -is [HashtableAst]) {
        return @{ kind = 'notfile' }
    }
    if ($e -is [ParenExpressionAst] -or $e -is [SubExpressionAst]) {
        $p = if ($e -is [ParenExpressionAst]) { $e.Pipeline } else { $e.SubExpression }
        if ($p -is [StatementBlockAst] -and $p.Statements.Count -eq 1) { $p = $p.Statements[0] }
        if ($p -is [PipelineAst] -and $p.PipelineElements.Count -ge 1) {
            $last = $p.PipelineElements[$p.PipelineElements.Count - 1]
            if ($last -is [CommandExpressionAst] -and $p.PipelineElements.Count -eq 1) {
                return Resolve-FileObject $last.Expression ($depth + 1)
            }
            if ($last -is [CommandAst]) { return Resolve-Producer $last $p ($depth + 1) }
        }
        return @{ kind = 'unknown' }
    }
    if ($e -is [ConvertExpressionAst]) {
        if ($FILE_OBJECT_TAILS -contains (TypeTail $e.Type.TypeName.FullName)) {
            return @{ kind = 'file'; paths = @(OneOrAll (Vals $e.Child)) }
        }
        return Resolve-FileObject $e.Child ($depth + 1)
    }
    if ($e -is [InvokeMemberExpressionAst] -and $e.Static -and $e.Expression -is [TypeExpressionAst] -and
        (MemberName $e) -eq 'new' -and $FILE_OBJECT_TAILS -contains (TypeTail $e.Expression.TypeName.FullName)) {
        if ($e.Arguments.Count -ge 1) { return @{ kind = 'file'; paths = @(OneOrAll (Vals $e.Arguments[0])) } }
        return @{ kind = 'unknown' }
    }
    if ($e -is [VariableExpressionAst]) {
        $n = ReadVarKey $e
        if ($n -eq '_' -or $n -eq 'psitem') {
            # The pipeline item of the ForEach-Object/Where-Object this sits in.
            $outer = $e.Parent
            while ($null -ne $outer -and $outer -isnot [CommandAst]) { $outer = $outer.Parent }
            if ($null -eq $outer) { return @{ kind = 'unknown' } }
            $up = Upstream $outer
            if ($null -eq $up) {
                $pipe = $outer.Parent
                if ($pipe -is [PipelineAst]) {
                    $idx = [array]::IndexOf(@($pipe.PipelineElements), $outer)
                    if ($idx -gt 0) { $up = Scan-Upstream $pipe $idx }
                }
            }
            if ($null -eq $up -or -not $up.known) { return @{ kind = 'unknown' } }
            return (FromSource $up)
        }
        if ($script:AssignAst.ContainsKey($n) -and $null -ne $script:AssignAst[$n]) {
            return Resolve-FileObject $script:AssignAst[$n] ($depth + 1)
        }
        return @{ kind = 'unknown' }
    }
    if ($e -is [CommandExpressionAst]) { return Resolve-FileObject $e.Expression ($depth + 1) }
    if ($e -is [PipelineAst]) {
        $last = $e.PipelineElements[$e.PipelineElements.Count - 1]
        if ($last -is [CommandAst]) { return Resolve-Producer $last $e ($depth + 1) }
        if ($last -is [CommandExpressionAst]) { return Resolve-FileObject $last.Expression ($depth + 1) }
    }
    return @{ kind = 'unknown' }
}

# The objects a Get-Item/Get-ChildItem/New-Object at the end of a pipeline produce.
function Resolve-Producer([CommandAst]$cmd, $pipe, [int]$depth) {
    $cn = Canon $cmd.GetCommandName()
    $b = Bind-Static $cmd
    if (HasSplat $cmd) { return @{ kind = 'unknown' } }       # see Resolve-Produced: never the current directory
    if ($SOURCES -contains $cn) {
        if ($null -eq $b) { return @{ kind = 'unknown' } }
        $p = @(BVals $b @('Path', 'LiteralPath'))
        if ($p.Count -eq 0) { $p = @('.') }
        $f = @(BVals $b @('Filter', 'Include')) | Select-Object -First 1
        return (FromSource (RT $true $p $f ($cn -eq 'get-childitem')))
    }
    if ($NARROWERS -contains $cn -or $cn -eq 'sort-object') {
        $idx = [array]::IndexOf(@($pipe.PipelineElements), $cmd)
        if ($idx -gt 0) {
            $up = Scan-Upstream $pipe $idx
            if ($null -ne $up -and $up.known) {
                if (-not $up.filter) { $up = RT $true $up.paths 'PS_FILTERED' }
                return (FromSource $up)
            }
        }
        return @{ kind = 'unknown' }
    }
    if ($cn -eq 'new-object' -and $null -ne $b) {
        $t = @(BVals $b @('TypeName')) | Select-Object -First 1
        if ($t -and $FILE_OBJECT_TAILS -contains (TypeTail $t)) {
            $al = @(BVals $b @('ArgumentList'))
            if ($al.Count -ge 1) { return @{ kind = 'file'; paths = @(OneOrAll $al) } }
            return @{ kind = 'unknown' }
        }
        if ($t) { return @{ kind = 'notfile' } }
    }
    return @{ kind = 'unknown' }
}

function FromSource($up) {
    # Get-ChildItem's entries become `<p>/*` (Finalize) -- a glob the Bash rules judge with
    # glob_covers, as they judge `rm -rf <p>/*` (finding 5).
    $r = Finalize $up
    return @{ kind = 'file'; paths = @($r.paths); filter = $r.filter }
}

function MemberLines([string]$member, $paths, [string]$filter, $args2) {
    $out = @()
    $ds = @($args2)
    if (-not $ds.Count) { $ds = @($null) }        # a call with no argument is judged too
    foreach ($p in $paths) {
        if (-not (IsResolved $p)) {
            Unknown ".${member}() on an object whose path cannot be resolved"
        }
        switch -regex ($member) {
            '^delete$' {
                if ($filter) {
                    $out += "find $(Q $p) -name $(Q $filter) -delete"
                    # .Delete($true) takes a folder WITH its files, like Remove-Item -Recurse.
                    if (@($args2).Count) { $out += "rm -rf $(Words (Entries @{ paths = @($p); filter = $filter }))" }
                } else { $out += "rm -rf $(Q $p)" }
            }
            '^(moveto|replace)$' {
                foreach ($d in $ds) { if (IsResolved $d) { $out += "mv $(Q $p) $(Q $d)" } else { Unknown ".${member}() to a destination that cannot be resolved" } }
            }
            '^copyto$' {
                foreach ($d in $ds) { if (IsResolved $d) { $out += "cp -r $(Q $p) $(Q $d)" } else { Unknown ".${member}() to a destination that cannot be resolved" } }
            }
            '^(create|createtext|openwrite|open)$' { $out += ": > $(Q $p)" }
            '^(appendtext|encrypt|decrypt|setaccesscontrol)$' { $out += ": >> $(Q $p)" }
            '^createsubdirectory$' {
                foreach ($d in $ds) { $out += ": >> $(Q ($p.TrimEnd('/', '\') + '/' + $d))" }
            }
        }
    }
    return $out
}

# Text that is RUN as PowerShell -- Invoke-Expression, [scriptblock]::Create,
# $ExecutionContext.InvokeCommand.InvokeScript/NewScriptBlock, [powershell]::AddScript
# (finding 4: only iex was modelled). Readable text is translated in turn; anything else,
# or nesting past the limit, or text that does not parse, is UNKNOWN (ask).
# Only TEXT counts as readable: a literal, an expandable string, a variable, a
# concatenation. A command's output -- `(Get-Content x.ps1 -Raw)` -- flattens to its
# constants (".\x.ps1"), which is not the program it produces.
function Translate-Code($ast, [string]$what, [string]$label) {
    $textual = $null -ne $ast -and (
        $ast -is [StringConstantExpressionAst] -or $ast -is [ExpandableStringExpressionAst] -or
        $ast -is [VariableExpressionAst] -or $ast -is [BinaryExpressionAst])
    # Each text it can be is judged, one after the other, as a loop runs them. A date in it is judged present and empty.
    # shortcut: more than 8 texts stay UNKNOWN; each may run text of its own, four levels deep.
    $texts = if ($textual) { @(OneOrAll (Vals $ast)) } else { @() }
    if (-not $texts.Count -or $texts.Count -gt 8 -or @($texts | Where-Object { -not $_ -or $_ -match "[$SOH$STX]" }).Count) {
        Unknown "$what of text the guard cannot read: $label"
        return @()
    }
    if ($script:Depth -ge 4) {
        Unknown "$what nested past the guard's depth limit (4)"
        return @()
    }
    $script:Depth++
    try { return @(foreach ($t in $texts) { Translate-Text $t }) }
    catch [FormatException] { Unknown "$what of text that does not parse as PowerShell: $label"; return @() }
    finally { $script:Depth-- }
}

# ------------------------------------------------------------------ unreadable command names
# F10 (v4.0). MEASURED in the Skyrim sibling (Windows PowerShell 5.1 and pwsh 7), with the
# command name in a variable each of these really deletes, and the guard allowed every one:
#     & $R Remove-Item <x>     . $R Remove-Item <x>       (R = 'powershell' on 5.1)
#     & $R 'Remove-Item <x>'                              (R = 'Invoke-Expression')
#     & "$($R)-Item" <x>                                  (R = 'Remove')
# The name was carried as a literal (or flattened to the constants inside it), so no rule
# knew a delete was possible. A name is READABLE only when it is a constant or a value this
# command assigns literally.
function IsLiteralName($ast) {
    if ($ast -is [StringConstantExpressionAst]) { return $true }
    if ($ast -is [VariableExpressionAst] -or $ast -is [ExpandableStringExpressionAst]) {
        $v = @(Vals $ast)
        return ($v.Count -eq 1 -and (IsResolved ([string]$v[0])))
    }
    if ($ast -is [ParenExpressionAst] -and $ast.Pipeline -is [PipelineAst] -and
        $ast.Pipeline.PipelineElements.Count -eq 1 -and $ast.Pipeline.PipelineElements[0] -is [CommandExpressionAst]) {
        return (IsLiteralName $ast.Pipeline.PipelineElements[0].Expression)
    }
    if ($ast -is [BinaryExpressionAst] -and $ast.Operator -eq [TokenKind]::Plus) {
        return ((IsLiteralName $ast.Left) -and (IsLiteralName $ast.Right))
    }
    return $false
}

#: The command names a partly-readable name (`"$($R)-Item"`) is matched against: every name
#: this translator models, so a reading reaches the rule its plain spelling reaches.
$MODELLED_NAMES = @($WRITERS) + @($ALIASES.Keys) + @('invoke-expression', 'start-process', 'set-location',
                    'push-location', 'pop-location', 'tee-object', 'new-object', 'select-string')

# The SPECULATIVE readings of a command whose name cannot be read, each translated as
# PowerShell -- ADDITIVE, none assumed to be the one that runs:
#   * the arguments' source text as a command (the name is a host, `powershell`, or `&`-like);
#   * the arguments' VALUES joined by blanks (the name is Invoke-Expression);
#   * for a partly-literal name, every modelled name its literal part fits, with the arguments.
# A reading that does not parse contributes NOTHING and is NOT reported: `& $exe --version`
# is ordinary, and reading `--version` as PowerShell is a guess about the name, not about the
# command. That is not a pass -- the command itself still reaches the hook under a named
# unknown (see Translate-Command), which asks when an argument is a protected path.
function Dynamic-Readings([CommandAst]$c, [string]$raw) {
    $rest = @($c.CommandElements | Select-Object -Skip 1)
    $texts = New-Object Collections.Generic.List[string]
    $restText = (@($rest | ForEach-Object { $_.Extent.Text }) -join ' ')
    if ($rest.Count) {
        $texts.Add($restText)
        # The name may be a HOST that runs its text: `& $R -Command '<ps>'` (R = powershell or
        # pwsh, any unambiguous prefix of -Command / -EncodedCommand), `& $R /c '<cmd>'`.
        if ($rest[0] -is [CommandParameterAst]) {
            $pn = $rest[0].ParameterName.ToLowerInvariant()
            if ($pn -and ('command'.StartsWith($pn) -or 'encodedcommand'.StartsWith($pn) -or $pn -eq 'ec')) {
                $texts.Add("powershell $restText")
            }
        } elseif ($rest[0].Extent.Text -match '^/{1,2}[cCkKrR]$') {
            $texts.Add("cmd $restText")
        }
        $vals = foreach ($e in $rest) {
            if ($e -is [StringConstantExpressionAst] -or $e -is [ExpandableStringExpressionAst]) {
                @(Vals $e) | Select-Object -First 1
            } else { $e.Extent.Text }
        }
        $texts.Add((@($vals) -join ' '))
    }
    if ($raw -and -not (IsResolved $raw)) {
        $pat = [regex]::Replace($raw, "$SOH[^$STX]*$STX", '*')
        if ($pat -match '[A-Za-z]') {
            foreach ($n in ($MODELLED_NAMES | Select-Object -Unique)) {
                if ($n -like $pat) { $texts.Add(("$n $restText").Trim()) }
            }
        }
    }
    $out = @()
    foreach ($t in ($texts | Select-Object -Unique)) {
        if (-not $t) { continue }
        # A value the translator could not resolve goes back as the variable it came from.
        $t = [regex]::Replace($t, "$SOH([^$STX]*)$STX", '$$$1')
        # A line that opens with a PARAMETER is no command (`& $py -m pytest` read as the
        # command `-m`): dropped, and it must be, because the hook asks bash to PARSE the
        # translation and a leading `-` reads as an option to bash itself.
        $out += @(Translate-Speculative $t | Where-Object { $_ -notmatch '^\s*-' })
    }
    return $out
}

function Translate-Speculative([string]$txt) {
    if ($script:Depth -ge 4) {
        Unknown "a command whose name the guard cannot read, nested past the guard's depth limit (4)"
        return @()
    }
    # A reading is text the command ALREADY holds: its assignments were collected with the
    # command, and collecting them again would mark every one ambiguous.
    $saved = @($script:Assign.Clone(), $script:Tables.Clone(), $script:AssignAst.Clone(),
               $script:AssignAll.Clone(), $script:AmbiguousBindings.Clone())
    $script:Depth++
    try { return @(Translate-Text $txt) }
    catch [FormatException] { return @() }
    finally {
        $script:Depth--
        $script:Assign, $script:Tables, $script:AssignAst, $script:AssignAll, $script:AmbiguousBindings = $saved
    }
}

# .NET types in System.IO that write nothing by being constructed or called, or whose
# writes are modelled elsewhere (File/Directory statics, FileInfo/DirectoryInfo methods,
# StreamWriter/FileStream below). Any OTHER System.IO type is unmodelled: its arguments go
# to the hook, which asks when one names a protected tree (finding 4).
$SAFE_IO_TAILS = @('path', 'file', 'directory', 'fileinfo', 'directoryinfo', 'filesysteminfo',
                   'streamreader', 'stringreader', 'stringwriter', 'memorystream', 'binaryreader',
                   'binarywriter', 'textreader', 'textwriter', 'driveinfo', 'searchoption',
                   'fileattributes', 'filemode', 'fileaccess', 'fileshare', 'seekorigin',
                   'fileoptions', 'enumerationoptions', 'ioexception', 'filenotfoundexception',
                   'directorynotfoundexception', 'streamwriter', 'filestream', 'bufferedstream',
                   'unmanagedmemorystream', 'filesystemwatcher', 'notifyfilters',
                   'compressionlevel', 'compressionmode', 'unixfilemode', 'matchtype', 'matchcasing')

# A FileMode (and FileAccess) as the redirect it amounts to: '>' truncates, '>>' writes
# without truncating, '' only reads. An unreadable mode is a write.
function FileModeOp($mode, $access) {
    $m = [string]$mode; $a = [string]$access
    if ($m -match '(?i)truncate|create' -or $m -in '1', '2', '5') { return '>' }
    if ($m -match '(?i)append|openorcreate' -or $m -in '4', '6') { return '>>' }
    if ($m -match '(?i)open' -or $m -eq '3') { if ($a -match '(?i)write' -or $a -in '2', '3') { return '>>' }; return '' }
    if (-not $m) { return '' }
    return '>>'
}

# A value that is a STREAM rather than a path (`[IO.StreamWriter]::new($fs)` where $fs was
# opened just before): its write is modelled where the stream was opened.
function IsStreamValue($ast) {
    $src = $ast
    if ($ast -is [VariableExpressionAst]) {
        $k = ReadVarKey $ast
        if ($script:AssignAst.ContainsKey($k) -and $null -ne $script:AssignAst[$k]) { $src = $script:AssignAst[$k] }
    }
    if ($null -eq $src -or $src -is [StringConstantExpressionAst] -or $src -is [ExpandableStringExpressionAst]) { return $false }
    return ($src.Extent.Text -match '(?i)stream\]::new|new-object\s+(-typename\s+)?(system\.)?io\.\w*stream\b|::open\w*\s*\(|\.open\w*\s*\(|::create\w*\s*\(')
}

function DotNet-Call([string]$typeName, [string]$member, $argAsts, [string]$label) {
    $tail = TypeTail $typeName
    $member = $member.ToLowerInvariant()
    $argAsts = @($argAsts | Where-Object { $null -ne $_ })
    if ($tail -eq 'scriptblock' -and $member -eq 'create') {
        return @(Translate-Code $argAsts[0] '[scriptblock]::Create' $label)
    }
    $op = $null
    if ($tail -eq 'streamwriter' -and $member -eq 'new' -and $argAsts.Count -ge 1) {
        if (IsStreamValue $argAsts[0]) { return @() }
        $app = $argAsts.Count -ge 2 -and $argAsts[1] -is [VariableExpressionAst] -and
               $argAsts[1].VariablePath.UserPath -eq 'true'
        $op = if ($app) { '>>' } else { '>' }
    } elseif ((($tail -eq 'filestream' -and $member -eq 'new') -or ($tail -eq 'file' -and $member -eq 'open')) -and
              $argAsts.Count -ge 1) {
        $mode = if ($argAsts.Count -ge 2) { FirstVal $argAsts[1] } else { '' }
        $acc = if ($argAsts.Count -ge 3) { FirstVal $argAsts[2] } else { '' }
        $op = FileModeOp $mode $acc
    }
    if ($null -ne $op) {
        if (-not $op) { return @() }
        $r = Finalize (Resolve-Target $argAsts[0])
        return @($r.paths | ForEach-Object { ": $op $(Q $_)" })
    }
    # A READ on an unmodelled System.IO type writes nothing (ZipFile::OpenRead, ...).
    if ($member -match '^(openread|opentext|read|get|exists|enumerate|test)') { return @() }
    if ($typeName -match '(?i)^(system\.)?io\.' -and $SAFE_IO_TAILS -notcontains $tail -and $argAsts.Count -ge 1) {
        $uw = @('x4-unknown-cmdlet', "[$typeName]::$member")
        foreach ($x in $argAsts) {
            $r = Finalize (Resolve-Target $x)
            $uw += @($r.paths)
        }
        return @(Words $uw)
    }
    return @()
}

function Translate-Member([InvokeMemberExpressionAst]$m) {
    $member = MemberName $m
    if ($m.Static) {
        if ($m.Expression -isnot [TypeExpressionAst]) { return @() }
        $tn = $m.Expression.TypeName.FullName
        $tt = TypeTail $tn
        if ($FILE_STATIC_TAILS -notcontains $tt -or ($tt -eq 'file' -and $member -eq 'open')) {
            return @(DotNet-Call $tn $member @($m.Arguments) $m.Extent.Text)
        }
        # F331 follow-up: CreateSymbolicLink(path, pathToTarget) made a link with its target
        # dropped (read as a `create`, a truncation of the link path). Now `ln -s`, judged by
        # its target, and the link path stays a write where it lands.
        if ($member -eq 'createsymboliclink') {
            if (@($m.Arguments).Count -lt 2) {
                Unknown "[$($m.Expression.TypeName.FullName)]::$($m.Member.Extent.Text)() with no path the guard can read"
                return @()
            }
            return @(foreach ($a in (ArgRows @($m.Arguments | Select-Object -First 2)).rows) {
                $to = if ($null -eq $a[1] -or "$($a[1])" -eq '') { UVar 'PS_LINK_TARGET' } else { $a[1] }
                ": >> $(Q $a[0])"
                "ln -s -- $(Q $to) $(Q $a[0])"
            })
        }
        $kind = switch -regex ($member) {
            '^(delete|deletefile|deletedirectory)$' { 'rm' ; break }
            '^(write|create|openwrite)'              { 'trunc' ; break }
            '^append'                                { 'append' ; break }
            '^(encrypt|decrypt|setattributes|setlastwritetime|setcreationtime|setlastaccesstime|setaccesscontrol)' { 'append' ; break }
            '^(move|movefile|movedirectory)$'        { 'mv' ; break }
            '^replace$'                              { 'replace' ; break }
            '^(copy|copyfile|copydirectory)$'        { 'cp' ; break }
            default                                  { '' }
        }
        if (-not $kind) { return @() }
        $need = if ($kind -in 'mv', 'cp', 'replace') { 2 } else { 1 }
        if (@($m.Arguments | Where-Object { $null -ne $_ }).Count -lt $need) {
            Unknown "[$($m.Expression.TypeName.FullName)]::$($m.Member.Extent.Text)() with no path the guard can read"
            return @()
        }
        # Unresolved is UNKNOWN (ask) -- and the line is still emitted, so a path that
        # names a root through its variable (`"$env:X4_REFERENCE/a"`) still reaches the
        # root rules and a deny still wins, exactly as it does for Remove-Item.
        return @(foreach ($a in (ArgRows @($m.Arguments | Select-Object -First $need)).rows) {
            if (-not (IsResolved $a[0]) -or ($need -eq 2 -and -not (IsResolved $a[1]))) {
                Unknown "[$($m.Expression.TypeName.FullName)]::$($m.Member.Extent.Text)() on a path that cannot be resolved"
            }
            switch ($kind) {
                'rm'      { "rm -rf $(Q $a[0])" }
                'trunc'   { ": > $(Q $a[0])" }
                'append'  { ": >> $(Q $a[0])" }
                'mv'      { "mv $(Q $a[0]) $(Q $a[1])" }
                'cp'      { "cp -r $(Q $a[0]) $(Q $a[1])" }
                # File.Replace(source, destination, backup): destination is overwritten by source
                'replace' { "mv $(Q $a[0]) $(Q $a[1])" }
            }
        })
    }
    if ($member -in 'invokescript', 'newscriptblock', 'addscript') {
        return @(Translate-Code (@($m.Arguments)[0]) ".$member()" $m.Extent.Text)
    }
    $strong = $STRONG_MEMBERS -contains $member
    $ambig = $AMBIG_MEMBERS -contains $member
    if (-not ($strong -or $ambig)) { return @() }
    $obj = Resolve-FileObject $m.Expression
    if ($obj.kind -eq 'file') {
        $a = @(foreach ($x in ($m.Arguments | Select-Object -First 1)) { OneOrAll (Vals $x) })
        return @(MemberLines $member $obj.paths $obj.filter $a)
    }
    if ($obj.kind -eq 'unknown' -and $strong) {
        Unknown "$($m.Extent.Text): a file-system method on an object the guard cannot identify"
    }
    return @()
}

function Collect-Assignments($ast) {
    foreach ($pm in $ast.FindAll({ param($x) $x -is [ParameterAst] }, $true)) { $script:Parameters[(VarKey $pm.Name.VariablePath.UserPath)] = $true }
    # A `foreach ($f in <collection>)` loop variable holds each item of <collection>:
    # `foreach ($f in gci <S>) { Remove-Item $f.FullName }` deletes <S>'s entries, and read
    # as an unassigned `$f` it named nothing (the reviewer's pre-arc note). FIRST, because an
    # assignment's value is read eagerly below: `$cfg = "$SP\$eng-x"` inside
    # `foreach ($eng in 'a','b')` must see $eng's collection (measured in the replay).
    foreach ($fe in $ast.FindAll({ param($x) $x -is [ForEachStatementAst] }, $true)) {
        $key = (VarKey $fe.Variable.VariablePath.UserPath)
        if ($script:AssignAst.ContainsKey($key)) { $script:AssignAst[$key] = $null }
        else { $script:AssignAst[$key] = $fe.Condition }
        if (-not $script:AssignAll.ContainsKey($key)) { $script:AssignAll[$key] = New-Object Collections.ArrayList }
        [void]$script:AssignAll[$key].Add($fe.Condition)
        $script:Assign[$key] = $null
        $script:Tables[$key] = $null
    }
    # A variable CHANGED after its assignment (`$p.Path = ...`, `$p['Path'] = ...`, `$p += ...`, `$t += 'e'`,
    # `$p.Add(...)`/`.Remove(...)`) no longer holds what that assignment said: its value and splat table are
    # AMBIGUOUS, never the stale first value (issue #35 review, MEASURED: all of these read the old target).
    # The exact reading relies on this record, so text run by the command (`iex '...'`) adds to it and never clears it.
    if (-not ($script:Exact -and $script:Depth -gt 0)) { $script:Mutated = @{} }
    foreach ($as in $ast.FindAll({ param($x) $x -is [AssignmentStatementAst] }, $true)) {
        $left = $as.Left
        while ($left -is [MemberExpressionAst] -or $left -is [IndexExpressionAst]) {
            $left = if ($left -is [IndexExpressionAst]) { $left.Target } else { $left.Expression }
        }
        if ($left -is [VariableExpressionAst] -and ($as.Left -isnot [VariableExpressionAst] -or $as.Operator -ne [TokenKind]::Equals)) {
            $script:Mutated[(VarKey $left.VariablePath.UserPath)] = $true
        }
        # `[string]$t = ...` and `$t, $u = ...`: the variables are assigned in a shape this pass does not model.
        # Defence in depth: such a variable already has no static value here (MEASURED: reverting this changes no test).
        if ($as.Left -is [ConvertExpressionAst] -or $as.Left -is [ArrayLiteralAst]) {
            foreach ($v in $as.Left.FindAll({ param($x) $x -is [VariableExpressionAst] }, $true)) {
                $script:Mutated[(VarKey $v.VariablePath.UserPath)] = $true
            }
        }
    }
    foreach ($cm in $ast.FindAll({ param($x) $x -is [CommandAst] }, $true)) {
        $cn = Canon $cm.GetCommandName()
        $els = @($cm.CommandElements)
        # Set-Variable/New-Variable (`set`, `sv`, `nv`) and Tee-Object (`tee -Variable p`) can rewrite a variable by
        # NAME: every string argument they get is treated as a variable name (only splat tables are affected).
        if (@('set-variable', 'new-variable', 'set', 'sv', 'nv', 'tee-object') -contains $cn) {
            foreach ($el in $els[1..($els.Count - 1)]) {
                if ($el -is [StringConstantExpressionAst]) { $script:Mutated[(VarKey $el.Value)] = $true }
            }
        }
        for ($i = 1; $i -lt $els.Count; $i++) {
            $pa = $els[$i]
            if ($pa -isnot [CommandParameterAst]) { continue }
            if (@('outvariable', 'ov', 'pipelinevariable', 'pv', 'errorvariable', 'ev', 'warningvariable', 'wv',
                  'informationvariable', 'iv') -notcontains $pa.ParameterName.ToLowerInvariant()) { continue }
            $arg = if ($null -ne $pa.Argument) { $pa.Argument } elseif ($i + 1 -lt $els.Count) { $els[$i + 1] } else { $null }
            if ($arg -is [StringConstantExpressionAst]) { $script:Mutated[(VarKey ($arg.Value.TrimStart('+')))] = $true }
        }
    }
    foreach ($im in $ast.FindAll({ param($x) $x -is [InvokeMemberExpressionAst] }, $true)) {
        $mn = if ($im.Member -is [StringConstantExpressionAst]) { $im.Member.Value.ToLowerInvariant() } else { '' }
        if ($im.Expression -is [VariableExpressionAst] -and
            @('add', 'remove', 'clear', 'set_item', 'insert', 'append', 'appendline') -contains $mn) {
            $script:Mutated[(VarKey $im.Expression.VariablePath.UserPath)] = $true
        }
    }
    # A common -...Variable parameter supplied through ANOTHER splat (`$q=@{OutVariable='p'}; Get-Item @q ...`).
    foreach ($ht in $ast.FindAll({ param($x) $x -is [HashtableAst] }, $true)) {
        foreach ($kv in $ht.KeyValuePairs) {
            $kn = @(CandidateVals $kv.Item1 '') | Select-Object -First 1
            if (-not $kn) { continue }
            $kn = $kn.ToLowerInvariant()
            if (-not ($kn.EndsWith('variable') -or @('ov', 'pv', 'ev', 'wv', 'iv') -contains $kn)) { continue }
            foreach ($sv in $kv.Item2.FindAll({ param($x) $x -is [StringConstantExpressionAst] }, $true)) {
                $script:Mutated[(VarKey ($sv.Value.TrimStart('+')))] = $true
            }
        }
    }
    # A variable piped into a later stage (`$p | % { $_.Path = ... }`): the stage gets the object itself as $_.
    foreach ($pl in $ast.FindAll({ param($x) $x -is [PipelineAst] }, $true)) {
        $first = @($pl.PipelineElements)[0]
        if (@($pl.PipelineElements).Count -gt 1 -and $first -is [CommandExpressionAst] -and
            $first.Expression -is [VariableExpressionAst]) {
            $script:Mutated[(VarKey $first.Expression.VariablePath.UserPath)] = $true
        }
    }
    # An alias shares the object: `$q = $p; $q.Path = ...` changes $p too. Spread marks both ways to a fixed point.
    $links = New-Object Collections.ArrayList
    foreach ($as in $ast.FindAll({ param($x) $x -is [AssignmentStatementAst] }, $true)) {
        if ($as.Left -is [VariableExpressionAst] -and $as.Right -is [CommandExpressionAst] -and
            $as.Right.Expression -is [VariableExpressionAst]) {
            [void]$links.Add(@((VarKey $as.Left.VariablePath.UserPath), (VarKey $as.Right.Expression.VariablePath.UserPath)))
        }
    }
    do {
        $grew = $false
        foreach ($l in $links) {
            if ($script:Mutated.ContainsKey($l[0]) -xor $script:Mutated.ContainsKey($l[1])) {
                $script:Mutated[$l[0]] = $true; $script:Mutated[$l[1]] = $true; $grew = $true
            }
        }
    } while ($grew)
    foreach ($as in $ast.FindAll({ param($x) $x -is [AssignmentStatementAst] }, $true)) {
        if ($as.Left -isnot [VariableExpressionAst] -or $as.Operator -ne [TokenKind]::Equals) { continue }
        $key = (VarKey $as.Left.VariablePath.UserPath)
        $val = $null
        # A hashtable is never a path: its flattened keys and values read as `Path/<target>` (issue #35 follow-up).
        if ($as.Right -is [CommandExpressionAst] -and $as.Right.Expression -isnot [HashtableAst]) {
            $val = @(CandidateVals $as.Right.Expression $key)
        }
        # A literal hashtable, for splatting: key -> value AST. Anything else assigned to
        # the same name makes it ambiguous ($null), never "the last one wins".
        $tbl = $null
        if ($as.Right -is [CommandExpressionAst] -and $as.Right.Expression -is [HashtableAst]) {
            $tbl = @{}
            foreach ($kv in $as.Right.Expression.KeyValuePairs) {
                $kn = @(CandidateVals $kv.Item1 $key) | Select-Object -First 1
                $v = $kv.Item2
                if ($v -is [PipelineAst] -and $v.PipelineElements.Count -eq 1 -and $v.PipelineElements[0] -is [CommandExpressionAst]) {
                    $v = $v.PipelineElements[0].Expression
                }
                if ($kn) { $tbl[$kn.ToLowerInvariant()] = $v }
            }
        }
        if ($script:AssignAst.ContainsKey($key)) { $script:AssignAst[$key] = $null }
        else { $script:AssignAst[$key] = $as.Right }
        if (-not $script:AssignAll.ContainsKey($key)) { $script:AssignAll[$key] = New-Object Collections.ArrayList }
        [void]$script:AssignAll[$key].Add($as.Right)
        if ($script:Tables.ContainsKey($key)) { $script:Tables[$key] = $null }
        else { $script:Tables[$key] = $tbl }
        if ($script:Assign.ContainsKey($key)) {
            $old = $script:Assign[$key]
            if ($null -eq $old -or $null -eq $val -or (($old -join "`n") -ne ($val -join "`n"))) { $script:Assign[$key] = $null }
        } else { $script:Assign[$key] = $val }
    }
    # Round 3: only a SPLAT TABLE becomes ambiguous (a splat of it is then unresolved, and the guard asks). A plain
    # variable keeps the reading it had before issue #35: marking it opaque turned some stale-but-protected
    # readings from deny into allow (`$t+=''; cmd /c del $t`) and made ordinary `+=` scripts ask on every run.
    foreach ($key in $script:Mutated.Keys) { $script:Tables[$key] = $null }
}

function Fold-Append([AssignmentStatementAst]$assignment) {
    $key = VarKey $assignment.Left.VariablePath.UserPath
    if (-not $script:Assign.ContainsKey($key) -or $null -eq $script:Assign[$key]) {
        # Several values already: what is added may be one more of them.
        if ($script:Exact -and $script:AssignAll.ContainsKey($key)) { [void]$script:AssignAll[$key].Add($assignment.Right) }
        return
    }
    if ($assignment.Right -isnot [CommandExpressionAst] -and -not $script:Exact) { $script:Guessed = $true; return }
    if ($assignment.Right -is [CommandExpressionAst] -and $assignment.Right.Expression -is [HashtableAst]) { return }
    $start = $script:AssignAst[$key]
    if ($null -ne $start -and $start.Extent.EndOffset -gt $assignment.Extent.StartOffset) { return }
    if ($assignment.Right -is [CommandExpressionAst]) { $suffix = @(CandidateVals $assignment.Right.Expression $key) }
    else {                                                                                # `$l += Join-Path ...`
        $r = Finalize (Resolve-Output $assignment.Right)
        $suffix = if ($r.known) { @(Entries $r) } else { @(UVar 'PS_COMPUTED') }
    }
    if ($script:Exact) {
        $old = @($script:Assign[$key])
        $list = $script:Lists.ContainsKey($key) -or ($start -is [CommandExpressionAst] -and $null -ne (ListParts $start.Expression))
        if ($list) { $script:Lists[$key] = $true; $new = $old + $suffix }
        else {
            $rows = Picks @($old, $suffix)
            $new = if ($null -eq $rows) { @(UVar 'PS_COMPUTED') } else { @($rows | ForEach-Object { $_ -join '' }) }
            Use-FoldBudget (($new -join '').Length)
        }
        if ($new.Count -gt $MAX_VALUES) { $new = @(UVar 'PS_COMPUTED') }
        $script:Assign[$key] = [string[]]$new
        $script:AssignAst[$key] = $null
        return
    }
    if ($suffix.Count -ne 1) { return }
    $old = @($script:Assign[$key])
    $isArray = ($old.Count -gt 1) -or ($start -is [CommandExpressionAst] -and
                ($start.Expression -is [ArrayLiteralAst] -or $start.Expression -is [ArrayExpressionAst]))
    $size = ([string]$suffix[0]).Length
    foreach ($value in $old) { $size += ([string]$value).Length + 1 }
    Use-FoldBudget $size
    if ($isArray) { $script:Assign[$key] = [string[]]($old + @([string]$suffix[0])) }
    else { $script:Assign[$key] = @([string]$old[0] + [string]$suffix[0]) }
    $script:AssignAst[$key] = $null
}

function Translate-Text([string]$src) {
    $toks = $null; $errs = $null
    $ast = [Parser]::ParseInput($src, [ref]$toks, [ref]$errs)
    if ($errs.Count -gt 0) {
        $msg = ($errs | Select-Object -First 3 | ForEach-Object { $_.Message }) -join ' | '
        throw [FormatException]::new("does not parse as PowerShell: $msg")
    }
    if ($src -match '\b(?:script|global|local|private):') { Find-AmbiguousBindings $ast }
    Collect-Assignments $ast
    $out = New-Object Collections.Generic.List[string]
    $nodes = $ast.FindAll({ param($x) $x -is [CommandAst] -or $x -is [InvokeMemberExpressionAst] }, $true)
    $redirections = $ast.FindAll({ param($x) $x -is [CommandExpressionAst] -and $x.Redirections.Count -gt 0 }, $true)
    $appends = @()
    $nextAppend = 0
    if ($script:FoldAppends) {
        $appends = @($ast.FindAll({ param($x) $x -is [AssignmentStatementAst] -and
                                  $x.Operator -eq [TokenKind]::PlusEquals -and
                                  $x.Left -is [VariableExpressionAst] }, $true) |
                      Sort-Object { $_.Extent.EndOffset })
        $nodes = @($nodes) + @($redirections)
        $redirections = @()
    }
    foreach ($n in ($nodes | Sort-Object { $_.Extent.StartOffset })) {
        while ($nextAppend -lt $appends.Count -and $appends[$nextAppend].Extent.EndOffset -le $n.Extent.StartOffset) {
            Fold-Append $appends[$nextAppend]
            $nextAppend++
        }
        $got = if ($n -is [CommandAst]) { Translate-Command $n }
               elseif ($n -is [InvokeMemberExpressionAst]) { Translate-Member $n }
               else { $r = Redirs $n; if ($r) { ':' + $r } }
        foreach ($l in $got) {
            if (-not $l) { continue }
            if ($script:FoldAppends) { Use-FoldBudget ($l.Length + 1) }
            $out.Add($l)
        }
    }
    # A redirect on a bare expression (`'x' > <p>`) has no CommandAst to ride on.
    foreach ($e in $redirections) {
        $r = Redirs $e
        if ($r) { $out.Add(':' + $r) }
    }
    return $out
}

# Every reading starts from an empty table of variables and the same working directory. What is unknown adds up.
function Reset-Reading {
    $script:Assign = @{}; $script:Tables = @{}; $script:AssignAst = @{}; $script:AssignAll = @{}
    $script:AmbiguousBindings = @{}; $script:Parameters = @{}
    $script:SplatNow = @{}; $script:SplatFor = $null; $script:Depth = 0; $script:RDepth = 0
    $script:LocPushes = New-Object Collections.Generic.List[string]; $script:LocDefault = 'default'; $script:LocLost = $false
}

try {
    $stdin = [Console]::OpenStandardInput()
    $ms = New-Object IO.MemoryStream
    $stdin.CopyTo($ms)
    $src = [Text.Encoding]::UTF8.GetString($ms.ToArray())
    if ($src.Length -gt 0 -and $src[0] -eq [char]0xFEFF) { $src = $src.Substring(1) }
    $lines = @(Translate-Text $src)
    $alternates = @()
    # Judge the folded reading separately so both readings start from the same working directory.
    $grows = $src.Contains('+=')
    $tooLong = $false                     # already refused: the exact reading would only build the same text again
    if ($grows) {
        Reset-Reading
        $script:FoldAppends = $true
        try {
            $folded = @(Translate-Text $src) -join "`n"
            if ($folded -cne ($lines -join "`n")) { $alternates += $folded }
        } catch [InsufficientMemoryException] {
            $tooLong = $true
            Unknown $_.Exception.Message
        } finally { $script:FoldAppends = $false }
    }
    if ($script:Guessed -and -not $tooLong) {
        Reset-Reading
        $script:Exact = $true
        # Named, or possibly named: a backtick, a computed command name, text that is run.
        $script:Moves = $src -match '(?i)\b(?:set|push|pop)-location\b|\b(?:cd|chdir|sl|pushd|popd|iex|Invoke-Expression)\b|CurrentDirectory|[`&]'
        $script:FoldAppends = $grows
        $script:FoldRemaining = 131072
        try {
            $exact = @(Translate-Text $src) -join "`n"
            if ($exact -cne ($lines -join "`n") -and $alternates -cnotcontains $exact) { $alternates += $exact }
        } catch [InsufficientMemoryException] {
            Unknown $_.Exception.Message
        }
    }
    Out-Json @{ ok = $true; command = ($lines -join "`n"); alternates = @($alternates); unknown = @($script:Unknown) }
} catch [FormatException] {
    Out-Json @{ ok = $false; reason = $_.Exception.Message }
} catch {
    Out-Json @{ ok = $false; reason = ("the translator failed: " + $_.Exception.Message) }
}
exit 0
