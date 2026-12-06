param([Parameter(Mandatory=$true)][string]$Font,[Parameter(Mandatory=$true)][string]$Output,[string]$Texture='4096',[string]$Glyph='64',[string]$Space='8',[string]$Scale='1.00',[string]$Offset='0.00')
$ErrorActionPreference='Stop'
try {
    Add-Type -AssemblyName WindowsBase,PresentationCore,PresentationFramework,System.Xaml
    $refs=@('System.dll','System.Core.dll', [System.Windows.Rect].Assembly.Location, [System.Windows.Media.DrawingVisual].Assembly.Location, [System.Windows.Application].Assembly.Location, [System.Xaml.XamlReader].Assembly.Location)
    Add-Type -TypeDefinition (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'AtlasGenerator.cs') -Raw -Encoding UTF8) -ReferencedAssemblies $refs -Language CSharp
    $culture=[System.Globalization.CultureInfo]::InvariantCulture
    [AtlasGenerator]::Generate($Font,$Output,[int]$Texture,[int]$Glyph,[int]$Space,[double]::Parse($Scale,$culture),[double]::Parse($Offset,$culture))
    exit 0
} catch { [Console]::Error.WriteLine($_.ToString()); exit 1 }
