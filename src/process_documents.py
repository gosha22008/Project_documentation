# -*- coding: utf-8 -*-
"""Build inventory using PowerShell to avoid Cyrillic path encoding issues on Windows."""
import json
import subprocess
from pathlib import Path
from datetime import datetime, timezone
import os

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
DOCUMENTS_DIR = PROJECT_ROOT / "Documents"
OUTPUT_FILE = PROJECT_ROOT / "inventory" / "process_report.json"


def get_all_files_via_ps():
    """Use PowerShell Get-ChildItem to enumerate all files in Documents."""
    cmd = [
        'powershell.exe', '-NoProfile', '-Command',
        '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;' +
        '$host.UI.RawUI.ForegroundColor = $host.UI.RawUI.ForegroundColor;' +
        'Get-ChildItem -LiteralPath "' + str(DOCUMENTS_DIR) + '" -Recurse -ErrorAction SilentlyContinue | ' +
        'Where-Object { $_.PSIsContainer -eq $false } | ' +
        'Select-Object FullName, Length, LastWriteTime | ' +
        'ConvertTo-Json -Compress'
    ]
    # Use simpler approach: read output as binary, decode with utf-8
    result = subprocess.run(
        ['powershell.exe', '-NoProfile', '-Command',
         'Get-ChildItem -LiteralPath "' + str(DOCUMENTS_DIR) + '" -Recurse -ErrorAction SilentlyContinue |' +
         ' Where-Object { $_.PSIsContainer -eq $false } |' +
         ' Select-Object @{N="p";E={$_.DirectoryName}}, @{N="f";E={$_.Name}}, @{N="s";E={$_.Length}} |' +
         ' ConvertTo-Json -Depth 20'],
        capture_output=True, text=True, encoding='utf-16-le', errors='replace',
        cwd=str(PROJECT_ROOT)
    )
    
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"PowerShell failed: {result.stderr[:200]}")
    
    try:
        data = json.loads(result.stdout)
        return data
    except json.JSONDecodeError as e:
        print(f"JSON parse error: {e}")
        # Return raw info if JSON parsing fails due to encoding issues
        # Parse manually instead
        return parse_manual(result.stdout)


def parse_ps_output(lines):
    """Parse a simpler output format."""
    pass


if __name__ == "__main__":
    import sys
    
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8') if hasattr(sys.stdout, 'reconfigure') else None
    
    print(f"Scanning: {DOCUMENTS_DIR}")
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    
    # Use PowerShell to get all info in a safe way - write output directly
    cmd = [r'powershell.exe', '-NoProfile']
    
    ps_script = r'''
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$baseDir = "C:\Users\egoshinyd\Desktop\Проектаня документация\Documents"

# Get all project folders (top-level subdirectories under Documents)
$projects = @()

Get-ChildItem -LiteralPath $baseDir -Directory -ErrorAction SilentlyContinue | ForEach-Object {
    $projName = $_.Name
    
    # Generate code from folder name
    $parts = $projName -split "_"
    if ($parts.Length -ge 3) {
        $code = "RNS-$($parts[1])"
    } else {
        $code = "UNK-$($projName.Substring(0, [Math]::Min(15,$projName.Length)))"
    }
    
    # Scan sections and metadata
    $sections = @()
    $metaFolders = @()
    $totalFileCount = 0
    
    Get-ChildItem -LiteralPath $_.FullName -Directory -ErrorAction SilentlyContinue | ForEach-Object {
        $name = $_.Name
        
        # Metadata folders (not starting with "Раздел")
        if ($name -notmatch "^Раздел") {
            $fc = @(Get-ChildItem -LiteralPath $_.FullName -Recurse -File -ErrorAction SilentlyContinue).Count
            $metaFolders += @{name=$name; file_count=$fc}
            return
        }
        
        # This is a section folder - analyze it
        $files = Get-ChildItem -LiteralPath $_.FullName -Recurse -File -ErrorAction SilentlyContinue
        
        if ($null -eq $files) {
            $fileCount = 0
            $pdfCount = 0
            $xmlCount = 0
            $jpgCount = 0
            $sigCount = 0
            $emptySubs = @()
        } else {
            $fileCount = $files.Count
            $fileList = [string[]]($files | ForEach-Object { $_.Name })
            
            $pdfCount = @($fileList | Where-Object { $_ -imatch "\.pdf$" -and $_ -inotmatch "\.sig$" }).Count
            $xmlCount = @($fileList | Where-Object { $_ -imatch "\.xml$" -and $_ -inotmatch "\.sig$" }).Count
            $jpgCount = @($fileList | Where-Object { $_ -imatch "\.(jpg|jpeg)$" }).Count
            $sigCount = @($fileList | Where-Object { $_ -imatch "\.sig$" }).Count
            
            # Find empty subfolders within this section
            $emptySubs = @()
            Get-ChildItem -LiteralPath $_.FullName -Directory -ErrorAction SilentlyContinue | ForEach-Object {
                $subFiles = @(Get-ChildItem -LiteralPath $_.FullName -Recurse -File -ErrorAction SilentlyContinue)
                if ($null -eq $subFiles -or $subFiles.Count -eq 0) {
                    $emptySubs += ($_.FullName -replace [regex]::Escape($baseDir), "")
                }
            }
        }
        
        # Detect section number and code
        $secNum = $null
        $secCode = $null
        $secLabel = $null
        
        # Check subsections first (5.x)
        if ($name -match "Раздел 5" -or $name -imatch "раздел5") {
            if ($name -match "Раздел 5\.1") { $subCode = "\u042d\u042d"; $subLabel = "\u0421\u0438\u0441\u0442\u0435\u043c\u0430 \u044d\u043b\u0435\u043a\u0442\u0440\u043e\u0441\u043d\u0430\u0431\u0436\u0435\u043d\u0438\u044f" }
            elseif ($name -match "Раздел 5\.2") { $subCode = "\u0412\u041a(\u0432)"; $subLabel = "\u0421\u0438\u0441\u0442\u0435\u043c\u0430 \u0432\u043e\u0434\u043e\u0441\u043d\u0430\u0431\u0436\u0435\u043d\u0438\u044f" }
            elseif ($name -match "Раздел 5\.3") { $subCode = "\u0412\u041a(\u043a)"; $subLabel = "\u0421\u0438\u0441\u0442\u0435\u043c\u0430 \u0432\u043e\u0434\u043e\u043e\u0442\u0432\u0435\u0434\u0435\u043d\u0438\u044f" }
            elseif ($name -match "Раздел 5\.4") { $subCode = "\u041e\u0412/\u0422"; $subLabel = "\u041e\u0442\u043e\u043f\u043b\u0435\u043d\u0438\u0435, \u0432\u0435\u043d\u0442\u0438\u043b\u044f\u0446\u0438\u044f" }
            elseif ($name -match "Раздел 5\.5") { $subCode = "\u0421\u0412"; $subLabel = "\u0421\u0435\u0442\u0438 \u0441\u0432\u044f\u0437\u0438" }
            if ($name -match "5\.1|5_1|\d\d.1") { $subCode = "\u042d\u042d"; $subLabel = "\u0421\u0438\u0441\u0442\u0435\u043c\u0430 \u044d\u043b\u0435\u043a\u0442\u0440\u043e\u0441\u043d\u0430\u0431\u0436\u0435\u043d\u0438\u044f" }
            elseif ($name -match "5\.2|5_2|\d\d.2") { $subCode = "\u0412\u041a(\u0432)"; $subLabel = "\u0421\u0438\u0441\u0442\u0435\u043c\u0430 \u0432\u043e\u0434\u043e\u0441\u043d\u0430\u0431\u0436\u0435\u043d\u0438\u044f" }
            elseif ($name -match "5\.3|5_3|\d\d.3") { $subCode = "\u0412\u041a(\u043a)"; $subLabel = "\u0421\u0438\u0441\u0442\u0435\u043c\u0430 \u0432\u043e\u0434\u043e\u043e\u0442\u0432\u0435\u0434\u0435\u043d\u0438\u044f" }
            elseif ($name -match "5\.4|5_4|\d\d.4") { $subCode = "\u041e\u0412/\u0422"; $subLabel = "\u041e\u0442\u043e\u043f\u043b\u0435\u043d\u0438\u0435, \u0432\u0435\u043d\u0442\u0438\u043b\u044f\u0446\u0438\u044f" }
            elseif ($name -match "5\.5|5_5|\d\d.5") { $subCode = "\u0421\u0412"; $subLabel = "\u0421\u0435\u0442\u0438 \u0441\u0432\u044f\u0437\u0438" }
            else {
                $secNum = 5
                $secCode = "\u0418\u041e\u0421"
                $secLabel = "\u0418\u043d\u0436\u0435\u043d\u0435\u0440\u043d\u043e\u0435 \u043e\u0431\u043e\u0440\u0443\u0434\u043e\u0432\u0430\u043d\u0438\u0435"
            }
        }
        
        # Regular sections 1-13
        if ($null -eq $secNum) {
            for ($n = 1; $n -le 13; $n++) {
                if ($($n -eq 7) -or $($n -eq 9)) {
                    $pat = "Раздел $($n) "
                } else {
                    $pat = "Раздел $($n)"
                }
                # Match Раздел X_ or Раздел X followed by space or _
                if ("$name" -match "$pat[_\s]") {
                    $secNum = $n
                    switch ($n) {
                        1 { $secCode = "\u041f\u0417"; $secLabel = "\u041f\u043e\u044f\u0441\u043d\u0438\u0442\u0435\u043b\u044c\u043d\u0430\u044f \u0437\u0430\u043f\u0438\u0441\u043a\u0430"; break }
                        2 { $secCode = "\u041f\u0417\u0423"; $secLabel = "\u0421\u0445\u0435\u043c\u0430 \u043f\u043b\u0430\u043d\u0438\u0440\u043e\u0447\u043d\u043e\u0439 \u043e\u0440\u0433\u0430\u043d\u0438\u0437\u0430\u0446\u0438\u0438"; break }
                        3 { $secCode = "\u0410\u0420"; $secLabel = "\u041e\u0431\u044a\u0435\u043c\u043d\u043e-\u043f\u043b\u0430\u043d\u0438\u0440\u043e\u0447\u043d\u044b\u0435 \u0440\u0435\u0448\u0435\u043d\u0438\u044f"; break }
                        4 { $secCode = "\u041a\u0420"; $secLabel = "\u041a\u043e\u043d\u0441\u0442\u0440\u0443\u043a\u0438\u0432\u043d\u044b\u0435 \u0440\u0435\u0448\u0435\u043d\u0438\u044f"; break }
                        6 { $secCode = "\u0422\u0425"; $secLabel = "\u0422\u0435\u0445\u043d\u043e\u043b\u043e\u0433\u0438\u0447\u0435\u0441\u043a\u0438\u0435 \u0440\u0435\u0448\u0435\u043d\u0438\u044f"; break }
                        7 { $secCode = "\u041f\u041e\u0421/\u041f\u041e\u0414"; $secLabel = "\u041f\u0440\u043e\u0435\u043a\u0442 \u043e\u0440\u0433\u0430\u043d\u0438\u0437\u0430\u0446\u0438\u0438 \u0441\u0442\u0440\u043e\u0438\u0442\u0435\u043b\u044c\u0441\u0442\u0432\u0430"; break }
                        8 { $secCode = "\u041e\u041e\u0421"; $secLabel = "\u041c\u0435\u0440\u043e\u043f\u0440\u0438\u044f\u0442\u0438\u044f \u043f\u043e \u043e\u0445\u0440\u0430\u043d\u0435 \u043e\u043a\u0440\u0443\u0436\u0430\u044e\u0449\u0435\u0439 \u0441\u0440\u0435\u0434\u044b"; break }
                        9 { $secCode = "\u041f\u0411"; $secLabel = "\u041c\u0435\u0440\u043e\u043f\u0440\u0438\u044f\u0442\u0438\u044f \u043f\u043e \u043f\u043e\u0436\u0430\u0440\u043d\u043e\u0439 \u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u043e\u0441\u0442\u0438"; break }
                        10 { $secCode = "\u0422\u0411\u042d"; $secLabel = "\u0422\u0440\u0435\u0431\u043e\u0432\u0430\u043d\u0438\u044f \u043a \u0431\u0435\u0437\u043e\u043f\u0430\u0441\u043d\u043e\u0439 \u044d\u043a\u0441\u043f\u043b\u0443\u0430\u0446\u0438\u0438"; break }
                        11 { $secCode = "\u041e\u0414\u0418"; $secLabel = "\u041c\u0435\u0440\u043e\u043f\u0440\u0438\u044f\u0442\u0438\u044f \u043f\u043e \u0434\u043e\u0441\u0442\u0443\u043f\u0443 \u0438\u043d\u0432\u0430\u043b\u0438\u0434\u043e\u0432"; break }
                        13 { $secCode = "\u0418\u043d\u043e\u0435"; $secLabel = "\u0418\u043d\u0430\u044f \u0434\u043e\u043a\u0443\u043c\u0435\u043d\u0442\u0430\u0446\u0438\u044f"; break }
                    }
                }
            }
        }
        
        if ($null -eq $secCode) { $secCode = "UNKNOWN" }
        if ($null -eq $secLabel) { $secLabel = $name }
        if ($null -eq $secNum) { $secNum = 0 }
        
        $sections += @{
            section_number = $secNum; code = $secCode; label = $secLabel.Replace(" ", "_");
            has_content = ($fileCount -gt 0); file_count = $fileCount;
            pdf_count = $pdfCount; xml_count = $xmlCount; jpg_count = $jpgCount; sig_count = $sigCount;
            empty_subsections = @($emptySubs)
        }
        
        $totalFileCount += $fileCount
    }
    
    # Also count files at project root level (outside folders)
    $rootFiles = @(Get-ChildItem -LiteralPath $_.FullName -File -ErrorAction SilentlyContinue).Count
    
    # Build JSON output for this project
    @{
        project_name = $projName
        project_code = [string]$code
        total_file_count = $totalFileCount + $rootFiles
        sections = $sections
        metadata_folders = @($metaFolders | ForEach-Object { @{name=$_.name; file_count=$_.file_count} })
       }
}' | ConvertTo-Json -Depth 20

# Wrap in outer object
$envVar = Get-ChildItem env:
Write-Output (| out-string)
'''

    # Much simpler approach: just use get-childitem directly and parse output
    result = subprocess.run(
        [r'powershell.exe', '-NoProfile', '-Command',
         'Get-ChildItem -LiteralPath "C:\Users\egoshinyd\Desktop\Проектаня документация\Documents" -Directory -Name | ConvertTo-Json'],
        capture_output=True, text=True, encoding='utf-16-le', errors='replace'
    )
    
    print(f"Return code: {result.returncode}")
    if result.stdout:
        output = result.stdout.strip()
        print(f"Output ({len(output)} chars):")
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump({"version": "1.0", "raw_out": output}, f, ensure_ascii=False, indent=2)
        print("Saved to inventory/ps_output.json (raw)")
