-- Template expanded for each engine by heterosync.population_report.
-- One statement per batch. Independent reporting layer; never part of the CDC stream.
CREATE TABLE wb_dataset (
 indicator_code NVARCHAR(32) NOT NULL PRIMARY KEY,
 title NVARCHAR(100) NOT NULL,
 source_url NVARCHAR(256) NOT NULL,
 license_name NVARCHAR(50) NOT NULL,
 release_date DATE NOT NULL,
 archive_sha256 CHAR(64) NOT NULL
)
GO
CREATE TABLE wb_region (
 region_id INT NOT NULL PRIMARY KEY,
 region_name NVARCHAR(100) NOT NULL UNIQUE
)
GO
CREATE TABLE wb_economy (
 economy_id BIGINT NOT NULL PRIMARY KEY,
 economy_code CHAR(3) NOT NULL UNIQUE,
 region_id INT NOT NULL,
 income_group NVARCHAR(60) NULL,
 FOREIGN KEY (economy_id) REFERENCES hs_parent(id),
 FOREIGN KEY (region_id) REFERENCES wb_region(region_id)
)
GO
CREATE INDEX ix_wb_region ON wb_economy(region_id, economy_code)
GO
CREATE TABLE wb_year (
 indicator_code NVARCHAR(32) NOT NULL,
 obs_year INT NOT NULL,
 economy_count INT NOT NULL,
 population_total BIGINT NOT NULL,
 PRIMARY KEY (indicator_code, obs_year),
 FOREIGN KEY (indicator_code) REFERENCES wb_dataset(indicator_code),
 CHECK (economy_count > 0 AND population_total >= 0)
)
GO
CREATE TABLE wb_region_year (
 indicator_code NVARCHAR(32) NOT NULL,
 obs_year INT NOT NULL,
 region_id INT NOT NULL,
 economy_count INT NOT NULL,
 population_total BIGINT NOT NULL,
 PRIMARY KEY (indicator_code, obs_year, region_id),
 FOREIGN KEY (indicator_code, obs_year) REFERENCES wb_year(indicator_code, obs_year),
 FOREIGN KEY (region_id) REFERENCES wb_region(region_id),
 CHECK (economy_count > 0 AND population_total >= 0)
)
GO
CREATE INDEX ix_wb_region_year ON wb_region_year(region_id, obs_year)
GO
CREATE TABLE experiment_run (
 run_id VARCHAR(32) NOT NULL PRIMARY KEY,
 release_tag VARCHAR(16) NOT NULL,
 recorded_utc VARCHAR(40) NOT NULL,
 sql_build VARCHAR(32) NOT NULL,
 mysql_build VARCHAR(32) NOT NULL,
 plan_sha256 CHAR(64) NOT NULL,
 indicator_code NVARCHAR(32) NOT NULL,
 FOREIGN KEY (indicator_code) REFERENCES wb_dataset(indicator_code)
)
GO
CREATE TABLE experiment_result (
 run_id VARCHAR(32) NOT NULL,
 case_code VARCHAR(32) NOT NULL,
 method NVARCHAR(80) NOT NULL,
 decision VARCHAR(32) NOT NULL,
 evidence_json NVARCHAR(MAX) NOT NULL,
 PRIMARY KEY (run_id, case_code),
 FOREIGN KEY (run_id) REFERENCES experiment_run(run_id),
 CHECK (ISJSON(evidence_json)=1)
)
GO
CREATE VIEW v_population AS
 SELECT e.economy_code, p.label AS economy_name, e.region_id, r.region_name, e.income_group,
        d.indicator_code, YEAR(f.occurred) AS obs_year, CAST(f.amount AS BIGINT) AS population
 FROM hs_child AS f
 JOIN hs_parent AS p ON p.id=f.parent_id
 JOIN wb_economy AS e ON e.economy_id=p.id
 JOIN wb_region AS r ON r.region_id=e.region_id
 JOIN wb_dataset AS d ON d.indicator_code=f.label
GO
CREATE VIEW v_population_growth AS
 SELECT cur.economy_code, cur.economy_name, cur.region_name, cur.indicator_code,
        cur.obs_year, cur.population, prev.population AS prior_population,
        cur.population-prev.population AS change_people
 FROM v_population AS cur
 LEFT JOIN v_population AS prev ON prev.economy_code=cur.economy_code
   AND prev.obs_year=cur.obs_year-1 AND prev.indicator_code=cur.indicator_code
