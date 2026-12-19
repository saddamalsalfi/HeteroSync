-- MySQL 8.4. Use a fresh lab schema. The runtime does not create or drop tables.
CREATE TABLE hs_parent (
 id BIGINT NOT NULL PRIMARY KEY,
 label VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin NOT NULL UNIQUE,
 amount DECIMAL(19,4) NOT NULL, occurred DATETIME(6) NOT NULL,
 tick TINYINT UNSIGNED NOT NULL, CHECK(tick<=9)
) ENGINE=InnoDB;
CREATE TABLE hs_child (
 id BIGINT NOT NULL PRIMARY KEY, parent_id BIGINT NOT NULL,
 label VARCHAR(100) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin NOT NULL,
 amount DECIMAL(19,4) NOT NULL, occurred DATETIME(6) NOT NULL,
 tick TINYINT UNSIGNED NOT NULL, CHECK(tick<=9),
 FOREIGN KEY(parent_id) REFERENCES hs_parent(id)
) ENGINE=InnoDB;
CREATE TABLE hs_state (
 slot INT PRIMARY KEY, pos CHAR(20) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 contract CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL, CHECK(slot=1)
) ENGINE=InnoDB;
