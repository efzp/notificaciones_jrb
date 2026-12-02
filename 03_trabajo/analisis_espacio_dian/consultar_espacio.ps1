$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Data
$token = az account get-access-token --subscription '9b86c2e0-846c-4a39-badc-30d7f511c77d' --resource 'https://database.windows.net/' --query accessToken -o tsv --only-show-errors
if ($LASTEXITCODE -ne 0) { throw 'No se obtuvo token SQL' }
$conn = New-Object System.Data.SqlClient.SqlConnection
$conn.ConnectionString = 'Server=tcp:sql-dian-xml-cpabaas-dev.database.windows.net,1433;Initial Catalog=sqldb-dian-xml-cpabaas-dev;Encrypt=True;TrustServerCertificate=False;Connection Timeout=30;Application Name=CodexStorageReadOnly'
$conn.AccessToken = $token.Trim()
$token = $null
$queries = [ordered]@{
files = @"
SELECT name,type_desc,size*8.0/1024 AS allocated_mb,FILEPROPERTY(name,'SpaceUsed')*8.0/1024 AS used_mb,max_size,growth FROM sys.database_files;
"@
tables = @"
SELECT s.name AS schema_name,t.name AS table_name,
SUM(CASE WHEN p.index_id IN (0,1) THEN p.row_count ELSE 0 END) AS row_count,
SUM(p.reserved_page_count)*8.0/1024 AS reserved_mb,
SUM(p.used_page_count)*8.0/1024 AS used_mb,
SUM(CASE WHEN p.index_id IN (0,1) THEN p.in_row_data_page_count+p.lob_used_page_count+p.row_overflow_used_page_count ELSE 0 END)*8.0/1024 AS data_mb,
SUM(p.used_page_count-CASE WHEN p.index_id IN (0,1) THEN p.in_row_data_page_count+p.lob_used_page_count+p.row_overflow_used_page_count ELSE 0 END)*8.0/1024 AS indexes_mb,
SUM(p.lob_used_page_count)*8.0/1024 AS lob_mb,
SUM(p.row_overflow_used_page_count)*8.0/1024 AS overflow_mb,
t.temporal_type_desc,t.is_memory_optimized
FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id
JOIN sys.dm_db_partition_stats p ON p.object_id=t.object_id
WHERE t.is_ms_shipped=0 GROUP BY s.name,t.name,t.temporal_type_desc,t.is_memory_optimized ORDER BY used_mb DESC;
"@
indexes = @"
SELECT s.name AS schema_name,t.name AS table_name,i.name AS index_name,i.type_desc,
SUM(p.used_page_count)*8.0/1024 AS used_mb,SUM(p.lob_used_page_count)*8.0/1024 AS lob_mb,
SUM(p.reserved_page_count)*8.0/1024 AS reserved_mb
FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id
JOIN sys.indexes i ON i.object_id=t.object_id JOIN sys.dm_db_partition_stats p ON p.object_id=i.object_id AND p.index_id=i.index_id
WHERE t.is_ms_shipped=0 GROUP BY s.name,t.name,i.name,i.type_desc ORDER BY used_mb DESC;
"@
large_columns = @"
SELECT s.name AS schema_name,t.name AS table_name,c.name AS column_name,ty.name AS data_type,c.max_length
FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id JOIN sys.columns c ON c.object_id=t.object_id JOIN sys.types ty ON ty.user_type_id=c.user_type_id
WHERE t.is_ms_shipped=0 AND (c.max_length=-1 OR ty.name IN ('xml','text','ntext','image')) ORDER BY s.name,t.name,c.column_id;
"@
}
$result = [ordered]@{captured_at=(Get-Date).ToString('o');database='sqldb-dian-xml-cpabaas-dev'}
try {
$conn.Open()
foreach ($q in $queries.GetEnumerator()) {
$cmd=$conn.CreateCommand(); $cmd.CommandText=$q.Value; $cmd.CommandTimeout=45
$r=$cmd.ExecuteReader(); $rows=New-Object System.Collections.Generic.List[object]
while($r.Read()) { $row=[ordered]@{}; for($i=0;$i -lt $r.FieldCount;$i++){ $v=$r.GetValue($i); if($v -is [DBNull]){$v=$null}; $row[$r.GetName($i)]=$v }; $rows.Add([PSCustomObject]$row) }
$r.Close(); $cmd.Dispose(); $result[$q.Key]=@($rows.ToArray())
}
$result | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'espacio_dian.json') -Encoding UTF8
$result | ConvertTo-Json -Depth 12
} finally { $conn.Dispose() }
