$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Data
$token=az account get-access-token --subscription '9b86c2e0-846c-4a39-badc-30d7f511c77d' --resource 'https://database.windows.net/' --query accessToken -o tsv --only-show-errors
if($LASTEXITCODE -ne 0){throw 'No se pudo obtener token SQL'}
$conn=New-Object System.Data.SqlClient.SqlConnection
$conn.ConnectionString='Server=tcp:sql-dian-xml-cpabaas-dev.database.windows.net,1433;Initial Catalog=sqldb-dian-xml-cpabaas-dev;Encrypt=True;TrustServerCertificate=False;Connection Timeout=30;Application Name=CodexConnectionAudit'
$conn.AccessToken=$token.Trim();$token=$null
$queries=[ordered]@{
visibility=@"
SELECT SYSDATETIMEOFFSET() AS captured_at,DB_NAME() AS database_name,@@SPID AS audit_session,HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DATABASE STATE') AS view_database_state,IS_MEMBER('db_owner') AS is_db_owner;
"@
sessions=@"
SELECT s.session_id,s.host_name,s.program_name,s.client_interface_name,s.login_name,s.status,s.login_time,s.last_request_start_time,s.last_request_end_time,s.cpu_time,s.memory_usage*8 AS session_memory_kb,s.reads,s.writes,s.logical_reads,s.open_transaction_count,s.database_id,wg.name AS workload_group
FROM sys.dm_exec_sessions s LEFT JOIN sys.dm_resource_governor_workload_groups wg ON wg.group_id=s.group_id
WHERE s.session_id<>@@SPID AND s.is_user_process=1 AND (s.database_id=DB_ID() OR wg.name LIKE 'UserPrimaryGroup.DB%') ORDER BY s.last_request_end_time DESC;
"@
requests=@"
SELECT r.session_id,s.program_name,s.host_name,r.status,r.command,r.start_time,r.cpu_time,r.total_elapsed_time,r.wait_type,r.wait_time,r.blocking_session_id,r.reads,r.writes,r.logical_reads,r.open_transaction_count
FROM sys.dm_exec_requests r JOIN sys.dm_exec_sessions s ON s.session_id=r.session_id WHERE r.session_id<>@@SPID AND r.database_id=DB_ID();
"@
connections=@"
SELECT c.session_id,s.program_name,c.connect_time,c.net_transport,c.auth_scheme,c.client_net_address,c.last_read,c.last_write
FROM sys.dm_exec_connections c JOIN sys.dm_exec_sessions s ON s.session_id=c.session_id WHERE s.is_user_process=1 AND s.session_id<>@@SPID AND s.database_id=DB_ID();
"@
recent_resources=@"
SELECT TOP(12) end_time,avg_cpu_percent,avg_data_io_percent,avg_log_write_percent,max_worker_percent,max_session_percent FROM sys.dm_db_resource_stats ORDER BY end_time DESC;
"@
recent_query_activity=@"
SELECT TOP(15) q.query_id,q.object_id,OBJECT_SCHEMA_NAME(q.object_id) AS object_schema,OBJECT_NAME(q.object_id) AS object_name,MAX(rs.last_execution_time) AS last_execution_time,SUM(rs.count_executions) AS executions_in_intervals,SUM(rs.avg_cpu_time*rs.count_executions)/1000.0 AS total_cpu_ms
FROM sys.query_store_query q JOIN sys.query_store_plan p ON p.query_id=q.query_id JOIN sys.query_store_runtime_stats rs ON rs.plan_id=p.plan_id JOIN sys.query_store_runtime_stats_interval i ON i.runtime_stats_interval_id=rs.runtime_stats_interval_id
WHERE i.end_time>DATEADD(hour,-2,SYSUTCDATETIME()) AND q.is_internal_query=0 GROUP BY q.query_id,q.object_id ORDER BY last_execution_time DESC;
"@
}
$result=[ordered]@{}
try{$conn.Open();foreach($q in $queries.GetEnumerator()){$cmd=$conn.CreateCommand();$cmd.CommandText=$q.Value;$cmd.CommandTimeout=30;try{$reader=$cmd.ExecuteReader();$rows=New-Object System.Collections.Generic.List[object];while($reader.Read()){$row=[ordered]@{};for($i=0;$i -lt $reader.FieldCount;$i++){$v=$reader.GetValue($i);if($v -is [DBNull]){$v=$null};$row[$reader.GetName($i)]=$v};$rows.Add([PSCustomObject]$row)};$reader.Close();$result[$q.Key]=@($rows.ToArray())}catch{$result[$q.Key]=@{error=$_.Exception.Message}}finally{$cmd.Dispose()}};$result | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'conexiones_sql.json') -Encoding UTF8;$result | ConvertTo-Json -Depth 10}finally{$conn.Dispose()}
