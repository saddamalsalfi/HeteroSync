-- SQL Server 2022, fresh dedicated lab database only. Run using SSMS or sqlcmd.
-- The SQL Server Agent capture job must run. The runtime uses a separate reader.
SET XACT_ABORT ON;
IF DB_NAME() IN ('master','tempdb','model','msdb') THROW 51000,'Use an empty lab database',1;
IF NOT EXISTS (SELECT 1 FROM sys.databases WHERE database_id=DB_ID() AND is_cdc_enabled=1)
 EXEC sys.sp_cdc_enable_db;
GO
CREATE TABLE dbo.hs_parent (
 id bigint NOT NULL PRIMARY KEY, label nvarchar(100) NOT NULL UNIQUE,
 amount decimal(19,4) NOT NULL, occurred datetime2(7) NOT NULL
);
CREATE TABLE dbo.hs_child (
 id bigint NOT NULL PRIMARY KEY, parent_id bigint NOT NULL REFERENCES dbo.hs_parent(id),
 label nvarchar(100) NOT NULL, amount decimal(19,4) NOT NULL, occurred datetime2(7) NOT NULL
);
CREATE TABLE dbo.hs_gate(token varchar(36) NOT NULL PRIMARY KEY);
GO
EXEC sys.sp_cdc_enable_table @source_schema=N'dbo', @source_name=N'hs_parent',
 @role_name=N'hs_reader', @capture_instance=N'dbo_hs_parent', @supports_net_changes=0;
EXEC sys.sp_cdc_enable_table @source_schema=N'dbo', @source_name=N'hs_child',
 @role_name=N'hs_reader', @capture_instance=N'dbo_hs_child', @supports_net_changes=0;
EXEC sys.sp_cdc_enable_table @source_schema=N'dbo', @source_name=N'hs_gate',
 @role_name=N'hs_reader', @capture_instance=N'dbo_hs_gate', @supports_net_changes=0;
GO
-- Grant the designated reader membership in hs_reader, SELECT on the three tables,
-- SELECT on cdc.change_tables and VIEW DEFINITION for this lab database only.
