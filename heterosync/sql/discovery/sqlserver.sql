-- @server
SELECT CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128)) AS build, DB_NAME() AS db_name,CAST(SERVERPROPERTY('Edition') AS nvarchar(128)) AS edition,CAST(SERVERPROPERTY('Collation') AS nvarchar(128)) AS server_collation,DATEPART(TZOFFSET,SYSDATETIMEOFFSET()) AS utc_offset_minutes, CURRENT_TIMEZONE() AS zone_name, HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION') AS view_definition
-- @databases
SELECT name,compatibility_level,collation_name,is_cdc_enabled,snapshot_isolation_state_desc,is_read_committed_snapshot_on FROM sys.databases WHERE database_id=DB_ID()
-- @tables
SELECT SCHEMA_NAME(schema_id) AS table_schema,name AS table_name,is_tracked_by_cdc,temporal_type_desc,is_memory_optimized FROM sys.tables WHERE is_ms_shipped=0
-- @columns
SELECT SCHEMA_NAME(o.schema_id) AS table_schema,o.name AS table_name,c.name AS column_name,c.column_id,t.name AS data_type,SCHEMA_NAME(t.schema_id) AS type_schema,c.max_length AS length_bytes,c.precision,c.scale,c.is_nullable,c.collation_name,c.is_identity,c.is_computed,cc.definition AS computed_expr,OBJECT_DEFINITION(c.default_object_id) AS default_expr,c.generated_always_type_desc FROM sys.columns c JOIN sys.objects o ON o.object_id=c.object_id JOIN sys.types t ON t.user_type_id=c.user_type_id LEFT JOIN sys.computed_columns cc ON c.object_id=cc.object_id AND c.column_id=cc.column_id WHERE o.type IN ('U','V') AND o.is_ms_shipped=0
-- @types
SELECT SCHEMA_NAME(schema_id) AS type_schema,name AS type_name,system_type_id,max_length,precision,scale,is_user_defined,is_table_type,is_assembly_type FROM sys.types
-- @keys
SELECT OBJECT_SCHEMA_NAME(k.parent_object_id) AS table_schema,OBJECT_NAME(k.parent_object_id) AS table_name,k.name,k.type_desc,ic.key_ordinal,COL_NAME(ic.object_id,ic.column_id) AS column_name FROM sys.key_constraints k JOIN sys.index_columns ic ON k.parent_object_id=ic.object_id AND k.unique_index_id=ic.index_id WHERE ic.key_ordinal>0
-- @foreign_keys
SELECT OBJECT_SCHEMA_NAME(f.parent_object_id) AS table_schema,OBJECT_NAME(f.parent_object_id) AS table_name,f.name,c.constraint_column_id,COL_NAME(f.parent_object_id,c.parent_column_id) AS column_name,OBJECT_SCHEMA_NAME(f.referenced_object_id) AS target_schema,OBJECT_NAME(f.referenced_object_id) AS target_table,COL_NAME(f.referenced_object_id,c.referenced_column_id) AS target_column,f.delete_referential_action_desc,f.update_referential_action_desc,f.is_disabled,f.is_not_trusted FROM sys.foreign_keys f JOIN sys.foreign_key_columns c ON c.constraint_object_id=f.object_id
-- @checks
SELECT OBJECT_SCHEMA_NAME(parent_object_id) AS table_schema,OBJECT_NAME(parent_object_id) AS table_name,name,definition,is_disabled,is_not_trusted FROM sys.check_constraints
-- @indexes
SELECT OBJECT_SCHEMA_NAME(i.object_id) AS table_schema,OBJECT_NAME(i.object_id) AS table_name,i.name,i.type_desc,i.is_unique,i.filter_definition,c.index_column_id,c.key_ordinal,c.is_descending_key,c.is_included_column,COL_NAME(i.object_id,c.column_id) AS column_name FROM sys.indexes i JOIN sys.index_columns c ON i.object_id=c.object_id AND i.index_id=c.index_id WHERE i.index_id>0 AND OBJECTPROPERTY(i.object_id,'IsMSShipped')=0
-- @views
SELECT SCHEMA_NAME(schema_id) AS view_schema,name FROM sys.views WHERE is_ms_shipped=0
-- @dependencies
SELECT OBJECT_SCHEMA_NAME(referencing_id) AS owner_schema,OBJECT_NAME(referencing_id) AS owner_name,referenced_database_name,referenced_schema_name,referenced_entity_name FROM sys.sql_expression_dependencies
-- @triggers
SELECT name,parent_class_desc,OBJECT_SCHEMA_NAME(parent_id) AS table_schema,OBJECT_NAME(parent_id) AS table_name,is_disabled,is_instead_of_trigger FROM sys.triggers WHERE is_ms_shipped=0
-- @routines
SELECT SCHEMA_NAME(schema_id) AS routine_schema,name,type_desc FROM sys.objects WHERE type IN ('P','PC','FN','IF','TF','FS','FT') AND is_ms_shipped=0
-- @parameters
SELECT OBJECT_SCHEMA_NAME(object_id) AS routine_schema,OBJECT_NAME(object_id) AS routine_name,parameter_id,name,TYPE_NAME(user_type_id) AS type_name,max_length,precision,scale,is_output FROM sys.parameters WHERE OBJECTPROPERTY(object_id,'IsMSShipped')=0
-- @change_tracking
SELECT OBJECT_SCHEMA_NAME(object_id) AS table_schema,OBJECT_NAME(object_id) AS table_name,is_track_columns_updated_on FROM sys.change_tracking_tables
-- @tracking_settings
SELECT retention_period,retention_period_units_desc,is_auto_cleanup_on FROM sys.change_tracking_databases WHERE database_id=DB_ID()
-- @collations
SELECT name AS collation_name,description,CONVERT(int,COLLATIONPROPERTY(name,'CodePage')) AS code_page FROM sys.fn_helpcollations()
-- @encodings
SELECT DISTINCT CONVERT(varchar(12),COLLATIONPROPERTY(name,'CodePage')) AS encoding_name FROM sys.fn_helpcollations() WHERE CONVERT(int,COLLATIONPROPERTY(name,'CodePage'))>0
