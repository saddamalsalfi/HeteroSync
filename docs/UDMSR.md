# UDMSR integration · الربط مع مستودع المعرفة

## First launch

HeteroSync 0.10.0 pins [UDMSR 1.0.1](https://doi.org/10.5281/zenodo.25432581), dataset revision 1.0, schema 1. That DOI identifies the upstream **reference**, not this software. Neither an adjacent UDMSR checkout nor a Python package installation is required.

1. `python -m heterosync desk` and `python -m heterosync.desk` check the cache when the server starts. `python -m heterosync init` checks it after creating a new private discovery catalog.
2. With a valid cache there is no network request. Otherwise HeteroSync tries the pinned GitHub release ZIP, then its Zenodo archive. No connection profiles, customer rows or database names are sent.
3. HeteroSync checks the archive SHA-256, reads only the SQLite member, verifies its size and SHA-256 and checks the schema, repository, revision, record counts, integrity, foreign keys, numeric contract and required version scopes. No downloaded code runs.
4. Only verified bytes replace `runs/reference/UDMSR.sqlite`. A failed refresh preserves the existing file. If no valid reference is available, the console labels the bundled catalog and omits semantic suggestions. **Universal preview** requires a verified snapshot, even for locally reviewed conversions. A previously bound plan cannot resume with a missing or changed reference.

The cache belongs to the launch directory, not the application installation. GitHub, Zenodo and the reference cache are not needed to replay an existing SQLite journal. For a strictly offline launch set `HS_UDMSR_OFFLINE=1` before starting. This disables downloads including manual refresh; local installation remains available.

## Commands

```sh
python -m heterosync reference status
python -m heterosync reference update
python -m heterosync reference install /path/to/UDMSR.sqlite
python -m heterosync reference rules 1 2 --type tinyint
```

Use either **update** (online refresh) or **install** (verified local import), not both. Status does not fetch; it exits nonzero if a verified snapshot is missing. An existing private workspace does not need another `init`. For offline installations extract the SQLite file from [the release](https://github.com/saddamalsalfi/UDMSR/releases/tag/v1.0.1). Place the file outside the cache before importing.

### Review a mapping

Choose **SQL Server 2022** and **MySQL 8.4** in the console. Open **Catalog → Pair mappings**, search for `tinyint` and expand rule 60. A SQL Server `tinyint` can hold 255, but 255 does not fit in a signed MySQL `TINYINT`. Rule 65 concerns the unsigned destination. Preserve signedness and distinguish the exact server versions.

| English | العربية |
| --- | --- |
| ![Type mapping review](assets/rules-en.png) | ![مراجعة الربط الدلالي](assets/rules-ar.png) |

Connector IDs for the CLI are HeteroSync IDs: **1** SQL Server 2022, **2** MySQL 8.4, **21** MySQL 8.0.43 and **4** SQLite 3. UDMSR version IDs are resolved using the engine identity, name, label and scope. Neither direction nor support is inferred from a similar name. The interface lists proposed type rules for a selected pair; this does not make that pair a supported transport.

## Ownership and reproducibility

| Data | Authority |
| --- | --- |
| Engine directory, feature vocabulary and directional review rules | Verified UDMSR snapshot when available |
| Allowed drivers, routes, authentication modes and checkpoint contracts | HeteroSync code and read-only [policy seed](../heterosync/reference/README.md) |
| Private discovery observations and plans | `runs/catalog.sqlite` or an explicitly selected private catalog |
| Profiles and job history | Existing per-user `desk.sqlite` |

Discovery reports use exact-version type, alias, collation, encoding and keyword inventories, with the local vocabulary for missing classes. The planner verifies the 14 integer domains against the built-in contract and associates matching type rules with columns. Plans include an immutable snapshot identity in their fingerprint and store deduplicated evidence under `semantic_review`. Empty matches are not approvals. The lab records the reference used for numeric-contract verification. Live transport fingerprints are unchanged; conditions are never evaluated as SQL.

**Changing versions without upgrading HeteroSync:** `reference update` refreshes the approved pin, not an arbitrary latest release. To use a newer compatible version, prepare a separately reviewed file with the same fields as [udmsr.json](../heterosync/reference/udmsr.json). Set `HS_UDMSR_MANIFEST` to its path and `HS_UDMSR_MANIFEST_SHA256` to its independently verified file digest for each launch. Use only trusted manifest hashes. Keep a copy of the prior snapshot before switching versions. Run update, or install a local copy, then verify status. To revert, restore the previous pin and reinstall its matching snapshot. Back up your private catalog before replanning; do not edit stored fingerprints.

## التشغيل بالعربية

عند فتح الواجهة لأول مرة يبحث النظام عن نسخة موثّقة من UDMSR. إن لم يجدها يحاول تنزيل الإصدار المعتمد من GitHub ثم Zenodo. بعد التحقق يحفظه محليًا في `runs/reference/UDMSR.sqlite`. لا يُستبدل كتالوج التشغيل ولا إعدادات الاتصال. إن تعذّر التنزيل يعمل الدليل المضمّن وتبقى الاقتراحات الدلالية ومعاينة النقل العام معطّلتين حتى تتوافر نسخة صحيحة.

اختر نوع المصدر والوجهة وإصداريهما، ثم **الكتالوج ← قواعد الزوج الحالي**. ابحث عن اسم النوع وافتح القاعدة للاطلاع على الشروط والمخاطر والبديل والمصدر ودرجة التحقق. هذه المعلومات استشارية ولا تفعّل المزامنة. خيار **تحديث المرجع** يعيد جلب الإصدار المعتمد دون تعديل ملفات المشروع. استخدم أمر `reference install` لاستيراد ملف محلي مطابق أو اضبط `HS_UDMSR_OFFLINE=1` لمنع التنزيل.

### Console-only profiles

[Connection profiles](../heterosync/connection_profiles.py) add negative, stable local IDs after the original transport policy has been checked. They are not additional CLI connector IDs. The console resolves an explicit family by engine ID, exact name, version label and scope in the verified snapshot. In Universal 2.0, Auto first resolves the connected major to one registered family, then requires one exact family scope in the verified snapshot. A generic DSN label, a missing scope or an ambiguous match cannot authorize a mapping. For example, Oracle 23ai does not inherit Oracle 19c rules. The [probes](../heterosync/desk/connections.py) never authorize a write. The [universal path](universal.md) separately checks a verified snapshot, directions, integer domains and reviewed decisions, with explicit consent for local rules. To extend them, register a new family and probe, validate inputs in the endpoint layer, add localized labels and tests, and keep any transport approval separate.
