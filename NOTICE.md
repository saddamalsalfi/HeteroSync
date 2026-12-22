# Data sources and notices

The [MIT license](LICENSE) applies to original HeteroSync code and documentation by Saddam Al-Slfi. It does not relicense third-party catalogs, product names, data or documentation. Retain applicable upstream attribution and review source terms before redistributing derived data.

| Material | Source and scope |
| --- | --- |
| Optional downloaded knowledge snapshot | [UDMSR 1.0.1](https://doi.org/10.5281/zenodo.25432581), Saddam Al-Slfi. Not redistributed in this package. Keep [UDMSR source acknowledgments and third-party terms](https://github.com/saddamalsalfi/UDMSR/blob/v1.0.1/NOTICE.md) with redistributed data. |
| Engine directory | Historical HeteroSync import based on the [Carnegie Mellon Database of Databases](https://dbdb.io/browse). Legacy classifications are not independent verification of features. |
| Keywords and encodings | Selected reference facts from [Microsoft](https://learn.microsoft.com/en-us/sql/t-sql/language-elements/reserved-keywords-transact-sql?view=sql-server-ver16), [MySQL](https://dev.mysql.com/doc/refman/8.4/en/keywords.html), [PostgreSQL](https://www.postgresql.org/docs/16/sql-keywords-appendix.html) and [SQLite](https://www.sqlite.org/lang_keywords.html). See the [PostgreSQL notice](notices/PostgreSQL.txt). |
| Numerical domains and other mappings | The packaged SQLite seed records source locators, confidence and evidence in `source_registry` and `evidence`. A mapping is not a vendor guarantee. |
| Optional population study | [World Bank population indicator SP.POP.TOTL](https://data.worldbank.org/indicator/SP.POP.TOTL). The source archive, downloaded data and local reports are not included. |
| Drivers and runtime | Python, SQLite, OpenSSL, PyMySQL, pyodbc, the Microsoft ODBC driver, Psycopg 3 and python-oracledb are separate dependencies. The optional Docker labs use an independently installed PostgreSQL image. No database server image or third-party driver is included in the release. |

The screenshots show an isolated console using template settings. No live server or customer data is required to reproduce the offline workflow.
