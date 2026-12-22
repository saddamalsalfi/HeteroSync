# HeteroSync | واجهة المزامنة · Sync console

## العربية

### اختبار اتصالات Oracle وPostgreSQL وODBC

- ثبّت المشغّلات عبر `py -3.12 -m pip install -r requirements.txt` ثم أعد تشغيل [الواجهة](../Start-HeteroSync.cmd). افتح **الكتالوج**، وابحث باسم المحرك واضغط **مصدر** أو **وجهة**. المحركات التي لا تملك موصّلًا مباشرًا تفتح إعداد ODBC وتحتاج إلى DSN فعلي لخادم متوافق. هذا اختيار وصفي، وليس تأكيدًا بأن كل المحركات مدعومة.
- لتجربة محلية شغّل [مختبر PostgreSQL](../Start-PostgresLab.cmd) مع Docker Desktop وصورة `postgres:16-alpine` مثبّتة مسبقًا. اختر كلمة مرور مؤقتة جديدة واترك النافذة مفتوحة. لا تستخدم كلمة مرور Oracle للمختبر. في الواجهة اضغط **+ ← قالب الاتصال ← Oracle 23ai Free → PostgreSQL 16 (Docker)**. أدخل حساب Oracle العادي وكلمتي المرور في موضعيهما ثم **اختبار الاتصال** على كل طرف. القالب يستخدم `localhost:1521/FREEPDB1` و`localhost:55432/hs_lab`. ينتهي المختبر وتُزال حاويته بالضغط على Enter في نافذته.
- في Oracle أدخل اسم الخدمة لا اسم SID. أضف الخدمات الأخرى يدويًا. في PostgreSQL يجلب زر **جلب القواعد** ما يسمح الحساب بالاتصال به، باستخدام القاعدة المدخلة أو `postgres` إذا تُرك الحقل فارغًا. الاختبار يمر على كل الأسماء المعبّأة في الطرف المحدد.
- للاتصال البعيد اختر TCPS لـ Oracle أو TLS مع التحقق الكامل لـ PostgreSQL. الوضع المحلي دون TLS محصور في `localhost` و`127.0.0.1`. مع ODBC اضبط التشفير في تعريف DSN واستخدم حسابًا للقراءة فقط. خصص إعداداً منفصلاً لكل DSN عند إدخال كلمة مرور.
- من لوحة الوجهة اختر **اختبار الخادم ← إنشاء قاعدة بيانات** دون اختيار قاعدة موجودة. لا ينفذ الاختبار أمر الإنشاء. اختر **معاينة النقل العام** للنقل باتجاه واحد، بما يشمل لقطات الجداول بلا مفتاح بعد الموافقة الصريحة. راجع [الدليل والقيود](universal.md).

### القيم المحسوبة

يعرض **DDL** الدوال والجداول التي يعتمد عليها الحساب بحسب معلومات المصدر المتاحة. في **إعدادات متقدمة ← التحقق من القيم المحسوبة** اختر **بصمة القيم المقروءة** لمقارنة بيانات الوجهة بالقيم التي قُرئت وقت النقل، أو **إعادة قراءة المصدر** لتقييمها مرة أخرى. المقارنة المستقلة تقرأ الطرفين دائمًا. أوقف الكتابة على الطرفين وعلى مصادر الحساب طوال التنفيذ. الفحص الأولي تسلسلي، ويعرض الجدول الجاري وعدد الصفوف والوقت. لا يستدعي الفحص حساب قيم المصدر إذا كان الجدول المرحلي فارغًا.

### استئناف نسخة منقطعة

أعد فحص الزوج نفسه. عند مطابقة سجل التشغيل وبصمة الخطة، اختر **فحص واستئناف**. أوقف الكتابة الخارجية وأدخل اسم الوجهة للتأكيد. يفحص النظام البنية والصفوف أولًا، ويضيف الناقص فقط. الصفوف الزائدة أو المتعارضة توقف العملية. عدد الجداول المرحلية ليس عدد الجداول المكتملة. لا تحذف الجداول المرحلية يدويًا.

### وجهة MySQL فارغة — مسار نقل المخطط المخصص

اختر زوجًا واحدًا، ثم **فحص ومتابعة**. يعرض النظام الجداول وتقديرات الصفوف والعلاقات من بيانات التعريف فقط. راجع **DDL** وحدّد الجداول؛ تُضاف الجداول المرجعية تلقائيًا. لا تشغّل سكربت جداول التجربة لهذا المسار. توقّف عند المعاينة للمراجعة، أو أوقف الكتابة على الطرفين ثم اكتب اسم الوجهة وأكّد النقل صراحةً.

بعد النقل أعد الفحص للمقارنة أو التحديث بالمفتاح الأساسي. يُفحص كامل المحتوى دون تفعيل CDC. أي اختلاف في الجداول بلا مفتاح يوقف التحديث. راجع [التحويل والحدود](schema-sync.md) قبل التنفيذ. التعليمات الخاصة بالجدولين أدناه تخص المسار القديم.

للنقل الأولي والمقارنة اختر **إعدادات متقدمة ← عمّال النسخ والمقارنة**. جرّب 4 عمّال وحد دفعة 512، أو اختر 1 للتنفيذ التسلسلي. تعرض الواجهة عدد الجداول والأجزاء والصفوف بشكل منفصل. التقدير ليس نسبة للوقت المتبقي. ينطبق التغيير على المهمة التالية فقط.

### اختيار عدة قواعد من الكتالوج

يمكن حفظ عدة أزواج في إعداد واحد. اختر زوجًا واحدًا للنقل العام أو لنقل المخطط المخصص. تشغيل المجموعة والمزامنة المستمرة يخصّان أزواج السجل وCDC المهيأة فقط.

إذا كانت الواجهة السابقة مفتوحة، أوقف أي متابعة نشطة وانتظر اكتمال الدفعة، ثم اضغط Ctrl+C في نافذة التشغيل وافتح [Start-HeteroSync.cmd](../Start-HeteroSync.cmd) من جديد. تحديث التبويب وحده لا يحمّل الخادم الجديد.

1. اختر **نوع المصدر** و**نوع الوجهة** والإصدار لكل منهما قبل إدخال بيانات الاتصال. تعرض القوائم الموصّلات المنفَّذة. يعرض زر **الكتالوج** بقية محركات المشروع كمرجع قابل للبحث.
2. اضغط **جلب القواعد** في كل طرف. حدِّد أكثر من اسم، أو ابحث ثم اضغط **تحديد المعروض**، ثم **تطبيق الاختيار**. تحقق من الصفوف تحت **أزواج قواعد البيانات**. يفضّل الاختيار الأسماء المتطابقة متى أمكن، لكن الربط الفعلي يكون حسب الصف المعروض.
3. يمكنك إضافة زوج يدوياً وتعديل الأسماء أو تبديل وجهة الصف بالوجهة السابقة. الأسماء في الصف الأول مرتبطة بحقول البطاقتين. اختر **كل الأزواج** أو زوجاً واحداً، ثم **فحص ومتابعة**. يحفظ **حفظ الإعدادات** المجموعة كلها حتى لو اخترت زوجاً محدداً للتشغيل.
4. يدعم الإعداد حتى 32 زوجاً، تتشارك حساب المصدر وخادمه وحساب الوجهة وخادمها. لزوج بخادم أو حساب مختلف استخدم إعداداً آخر. استخدم رمز الضبط في صف الزوج لتحديد معرّف تدفق سابق. لا تكرّر المصدر أو الوجهة أو معرّف التدفق في المجموعة.
5. يُفحص كل زوج قبل السماح بالتشغيل. إذا احتاجت بعض الوجهات نسخة أولية، هيّئ كل وجهة فارغة على حدة ثم افحص المجموعة. تُنفَّذ الأزواج بالتتابع ولها مؤشرات مستقلة. تتوقف المجموعة عند الخطأ وتبقى المعاملات السابقة المعتمدة محفوظة. تعيد المتابعة المستمرة المرور على المجموعة بعد فترة الانتظار.

| المسار | الوظائف |
|---|---|
| SQL Server 2022 ← المصدر، MySQL 8.4 أو 8.0.43 ← الوجهة | اللقطة الأولية وCDC والمتابعة والمقارنة |
| SQLite 3 إلى SQLite 3 | نقل تغييرات أزواج سجل المشروع المهيأة مسبقاً ومقارنتها |
| النقل العام 2.0 | نسخ بالمفتاح أو لقطة بلا مفتاح، تدقيق التغطية والفهارس والعلاقات، ونقاط الاستئناف الاختيارية |

ضع ملفات SQLite في [databases](../databases/README.md) داخل المشروع. لا تستخدم كتالوج التعريفات مصدراً أو وجهة. للملفات العادية استخدم **معاينة النقل العام**. يتطلب التشغيل المستمر زوج سجل مهيأ. يعرض سجل العمليات نتيجة كل زوج على حدة.

1. افتح [Start-HeteroSync.cmd](../Start-HeteroSync.cmd) من مجلد المشروع على Windows. تُفتح الواجهة في المتصفح على الجهاز نفسه. إذا لم تُفتح تلقائياً، استخدم رابط الجلسة الخاص الظاهر في نافذة التشغيل وأبقِها مفتوحة.
2. يعرض الإعداد **HeteroSync · Local** اسمًا افتراضيًا للقاعدتين `db_heterosync`. يستخدم SQL Server مصادقة Windows المحلية افتراضياً. اضبط الحساب وشهادة الاتصال ثم أدخل كلمة مرور MySQL، ثم اختر **اختبار الاتصال** لكل طرف أو **فحص ومتابعة** لفحص الاتصالين والمخطط معاً. يمكن أيضاً اختيار مصادقة SQL Server بدلاً من Windows.
3. لإضافة زوج آخر، اضغط **+** وسمِّ الإعداد. حدّد المضيف والمنفذ وطريقة المصادقة، ثم اضغط **جلب القواعد** لاختيار قاعدة متاحة للحساب أو أدخل الاسم مباشرة. اضغط **حفظ الإعدادات** للاحتفاظ بالملف دون كلمات المرور. يتيح رمز القلم تغيير الاسم أو حذف الإعداد المحلي، دون حذف قواعد البيانات.
4. في **إدارة المزامنة** راجع الاسمين وعدد الصفوف وبصمة المخطط. **مزامنة الآن** تطبّق التغييرات الملتقطة، بما فيها الحذف. **مزامنة مستمرة** تكرّر الدورات حتى تختار **إيقاف العملية**. يتم الإيقاف بين الدفعات. تحقّق من حالة الإيقاف قبل إنهاء النافذة باستخدام Ctrl+C؛ إغلاق تبويب المتصفح وحده لا يوقف العامل.
5. **مقارنة البيانات** تقرأ القيم الحالية فقط، دون نقل أو إضافة علامة CDC. يجب إيقاف الكتابة الخارجية حتى اكتمالها. المقارنة ليست إثباتاً بأن سجل CDC قد لحق بكل التغييرات. للوجهة الفارغة والمهيأة فقط، تتوفر **النسخة الأولية** بعد إيقاف الكتابة ومراجعة الخطة.
6. افتح **سجل العمليات** لعرض آخر 100 مهمة والنتائج وتصديرها بصيغة JSON. اختر **English** من الشريط العلوي للتبديل مع حفظ اللغة في المتصفح.

### حدود مسار CDC المجهّز وإعداداته

- النقل أحادي الاتجاه ويشمل `hs_parent` و`hs_child` معاً. جداول التجميع والتقارير الأخرى خارج هذا النقل. تصفح قاعدة لا يعني أنها مهيأة للمزامنة. راجع [بروتوكول الخادمين](live.ar.md) و[مخطط المصدر](../heterosync/sql/replication/source.sql) و[مخطط الوجهة](../heterosync/sql/replication/target.sql) قبل تجهيز أي زوج فارغ. لا تعِد تطبيق ملفات الإنشاء على قواعد تحتوي بيانات.
- معرّف التدفق في **إعدادات متقدمة** جزء من بصمة الاستئناف. اتركه كما هو للقاعدة الحالية، واستخدم معرّف التدفق الأصلي عند استئناف زوج آخر. حد الدفعة يقاس بصور CDC، وليس بعدد الصفوف النهائية.
- الإعداد المحلي يستخدم المسح اليدوي لكل دورة عند توقف SQL Server Agent. إذا كانت مهمة الالتقاط نشطة، اختر SQL Server Agent بدلاً من المسح اليدوي. لا تغيّر الواجهة حالة خدمات النظام.
- تُخزَّن الإعدادات والسجلات على الجهاز في `%LOCALAPPDATA%\HeteroSync\desk.sqlite`. كلمات المرور وشهادة CA الإضافية لا تُخزَّن في هذه القاعدة. تُحفظ شهادة MySQL العامة في `runs/local/mysql-local.pem` أو في مجلد إعدادات المستخدم كما هو موضح أدناه، وتبقى البصمة الموثّقة مستقلة عنها. للاتصال عبر الشبكة اختر TCP وTLS بشهادات موثوقة مطابقة لأسماء المضيفين.

## English

### Connection profiles

Use **Target engine → Test server → Create database** for supported targets. Continuous sync is still under **Inspect & continue → Continuous sync** for initialized CDC and SQLite journals. See the [2.0 guide](universal.md) for parallel reads, approval, recovery and coverage auditing.

Select a source or target from **Catalog**, or use the two engine selectors. Install optional drivers with `py -3.12 -m pip install -r requirements.txt` and restart the console. Test checks each non-empty name on that side. Save stores a profile, not its passwords. Use a new profile for experiments.

| Adapter | Test and discovery | Transport |
| --- | --- | --- |
| Oracle (python-oracledb Thin) | Provide a service such as FREEPDB1, not an SID or connect string. A read-only transaction checks the current service and container. Add other known services manually. | Loopback TCP or certificate-checked TCPS |
| PostgreSQL (psycopg 3) | Browse connects to the entered database or postgres. Lists non-template databases with CONNECT privilege; actual login can still depend on server rules. | Loopback TCP or TLS verify-full with system roots |
| ODBC (pyodbc) | Browse registered server DSNs, not connection strings, file paths or arbitrary drivers. Probe requests read-only mode and reads DBMS metadata without issuing SQL. A catalog label is descriptive, not proof of driver compatibility. | The trusted local DSN controls transport. Use a read-only account and configure certificate validation in the driver. |

Local non-TLS modes require localhost or 127.0.0.1. Remote Oracle and PostgreSQL require trusted certificates. Select **Auto** to resolve the live major to an exact supported family in Universal 2.0, or a family to check its major number (23ai means major 23, not an edition check). The [universal path](universal.md) requires its own explicit approval and a writable target account. It does not enable CDC. Explicit ODBC credentials are restricted to one DSN per profile. Driver-managed authentication can use multiple DSNs. File-oriented DSNs are not intended for this connector.

**Temporary lab:** With Docker Desktop running and the image present locally (`docker pull postgres:16-alpine` if needed), run [Start-PostgresLab.cmd](../Start-PostgresLab.cmd). Enter a new temporary password and leave the window open. Choose **+ → Connection preset → Oracle 23ai Free → PostgreSQL 16 (Docker)** and enter the Oracle account and both passwords. Use the Oracle service forwarded to localhost:1521 and the lab account hs_reader on localhost:55432/hs_lab. The lab container has no host data mounts, uses temporary storage, and stops on Enter. If the port is busy, run `py -3.12 scripts/postgres_lab.py` and enter the printed port in the form. For an unattended smoke check use `py -3.12 scripts/postgres_lab.py --check`. No existing PostgreSQL instance is started or modified.

### Computed values

Inspect **DDL** for visible runtime dependencies. The [computed verification setting](schema-sync.md#computed-columns) applies to schema snapshots, verified resume and keyed refresh. Standalone comparison always reads both databases. The current table counter is separate from the parallel copy pool. Under **Advanced settings** choose **Adaptive** to test eligible projections, or **Native functions only** to keep source expressions.

| Preflight label | What is happening |
| --- | --- |
| **Set-based lookup preflight** | Compatible lookups share a query after cardinality and sample checks. Native functions can remain for other columns. |
| **Parallel range preflight** | Independent key ranges of a constrained stage are checked by multiple readers. The table advances only after all ranges match. |
| **Sequential preflight** | A single reader checks the current table. A low rate can reflect a computed expression rather than a blocked write. |

Use **Job details** to distinguish the failed check position from committed progress. A connection loss is not evidence that the last statement rolled back. See [reader recovery](schema-sync.md#interrupted-readers).

### Interrupted copy

Reinspect the original pair and use **Verify & resume** when a matching job is found. The separate approval and [recovery checks](schema-sync.md#verify-and-resume) are mandatory. A staging table count does not imply that those tables are complete. Search by the temporary name to see the proposed final name. If any foreign keys are installed, the entire approved row set must already match; recovery adds missing keys, not rows. Review the verified-key counter separately from completed ALTER statements: one statement can install several keys.

### Empty MySQL target — specialized schema transfer

Inspect one pair. Review [the schema plan](schema-sync.md) and select tables. No CDC configuration or lab SQL is required. The write step requires separate confirmation. Reinspect to compare or refresh by primary key. The original prepared CDC and SQLite routes remain separate.

**Advanced settings → Copy & comparison workers** sets the limit (1–8) for the next snapshot or standalone comparison. A value of 1 uses the coordinator directly. Rows, work units and tables are separate progress indicators. No percentage estimates time remaining.

### Multiple database pairs

Profiles can store multiple pairs. **Universal preview** and the specialized schema transfer operate on **one pair** at a time. The group controls and continuous polling below apply to prepared journals and CDC pairs.

If the old console is open, stop active replication, wait until stopped, press Ctrl+C in its launcher and start it again. Refreshing the tab alone does not reload the Python server.

- Choose the source and target engine and version **before** entering credentials. The **Catalog** button lists all directory entries; the connection forms expose only implemented connectors.
- **Browse** on each side, tick several database names, and **Apply selection**. Check the mapping in every row. Same-name matches are preferred where possible; the displayed rows are authoritative. You can type names, swap neighboring targets, or add/remove rows. Select **All pairs** or one pair before **Inspect & continue**.
- A profile can hold up to 32 one-to-one mappings sharing a source connection and a destination connection. Save a separate profile for other servers or accounts. Saving always retains the entire set. Use the row settings icon to enter the original stream ID when resuming.
- A group is checked before it runs. Initialize any remaining empty targets individually if initialization states differ. Each pair commits independently. A failure stops the group without undoing earlier commits. Continuous mode polls all pairs in turn. History and exports include per-pair progress and results.
- SQLite 3 supports prepared HeteroSync journal pairs in [databases](../databases/README.md). Use **Universal preview** on other eligible SQLite files or for directional transfers between adapters. [Universal transfer guide](universal.md).

1. Double-click [Start-HeteroSync.cmd](../Start-HeteroSync.cmd) on Windows and keep the launcher open. If the browser does not start, use the private session link printed in that window. Select **English** in the header. The browser remembers the language.
2. The **HeteroSync · Local** profile points to a template for two `db_heterosync` databases. Windows authentication is selected for SQL Server. Set the account and certificate options before entering a password. Use **Test connection** for each side or **Inspect & continue** to test both and check the schema.
3. Select **+** to create a named pair. Choose authentication, enter the host and port, then **Browse** or type a database name. **Save profile** excludes passwords. The pencil button edits or removes the connection profile, not the databases.
4. In **Sync management**, review the pair, row counts and fingerprint. **Sync now** applies captured changes, including deletes. **Continuous sync** repeats until **Stop job** is requested. The worker stops between batches. Closing the browser tab does not stop it. Wait for the stopped status, then use Ctrl+C in the launcher.
5. **Compare data** is a read-only content check, not a CDC fence. Pause external writers until it finishes. **Initial snapshot** is available for a prepared empty target only; it requires quiescent writers. Review the latest 100 console jobs under **Activity log**, or export them as JSON.

The live CDC contract is one-way SQL Server 2022 to MySQL 8.4 or 8.0.43, for `hs_parent` and `hs_child` together. This does not replicate aggregate or reporting tables. The database picker does not create schemas. See [source](../heterosync/sql/replication/source.sql) and [target](../heterosync/sql/replication/target.sql) for new, empty pairs only. Retain the existing stream epoch when resuming. The batch cap counts CDC images. Use manual scanning only with permission and an inactive capture job; switch to SQL Server Agent when the capture job is active.

Profile metadata and job summaries are in `%LOCALAPPDATA%\HeteroSync\desk.sqlite`. Passwords and the optional CA input are session-only. After the pin is configured, local MySQL pin mode uses the workspace or per-user public certificate described below. Network connections require verified TLS.

## التشغيل من الطرفية · Terminal

The console requires Python 3.12. For live SQL Server and MySQL access, install ODBC Driver 18 and the packages in [requirements.txt](../requirements.txt). From the project root:

```powershell
py -3.12 -m heterosync.desk
```


## الكتالوج · Catalog

[UDMSR setup and rule review · إعداد المستودع ومراجعة قواعد التحويل](UDMSR.md)

On first launch, the console checks the pinned UDMSR snapshot and downloads it if necessary. **Catalog → Pair mappings** shows advisory rules for the selected versions. Set `HS_UDMSR_OFFLINE=1` to disable fetching. The built-in connector policy always remains authoritative.

The runtime reads [catalog.sqlite](../heterosync/reference/catalog.sqlite). It contains directory metadata, connector templates, version IDs, authentication modes and permitted routes. MySQL 8.0.43 has a separate version ID from 8.4. Neither a directory entry nor a template proves that a server is installed.

The template account and database names are examples. Use the original stream epoch for an existing checkpoint. A new profile is not a substitute for the original epoch.

### Local MySQL pin · بصمة MySQL المحلية

For pinned mode on localhost:3306, place the public leaf certificate at `runs/local/mysql-local.pem` in the launch directory. Only if this file is absent does the console look for `%LOCALAPPDATA%\HeteroSync\mysql-local.pem` (`~/HeteroSync/mysql-local.pem` without LOCALAPPDATA). A malformed, unreadable or mismatching workspace certificate blocks the connection. Keep only a single public leaf in each PEM file; never copy private keys. The user-level file avoids re-provisioning each checkout. Obtain its SHA-256 fingerprint (DER bytes, 64 hex characters) from an independently verified source. Set `HS_LOCAL_PIN` before launch or save just that fingerprint in `%LOCALAPPDATA%\HeteroSync\mysql-local.sha256` (when LOCALAPPDATA is unset: `~/HeteroSync/mysql-local.sha256`). An explicit environment value takes precedence even if invalid. The console never learns a new pin from the connection. A missing pin, malformed pin, unreadable PEM and a mismatch are separate errors. This applies to the console, not the optional research harness.

للاتصال المحلي على المنفذ 3306، ضع الشهادة العامة في `runs/local/mysql-local.pem` داخل مجلد التشغيل. عند غياب الملف فقط، تبحث الواجهة في `%LOCALAPPDATA%\HeteroSync\mysql-local.pem`. لا تُستخدم النسخة الثانية لتجاوز شهادة تالفة أو غير مطابقة. انسخ شهادة الخادم العامة وحدها دون مفاتيح خاصة. احفظ البصمة الموثّقة فقط في `%LOCALAPPDATA%\HeteroSync\mysql-local.sha256` أو اضبط `HS_LOCAL_PIN` قبل التشغيل. للمتغيّر الأولوية، حتى إن كانت قيمته غير صحيحة. لا تغيّر البصمة عند ظهور اختلاف قبل التحقّق من هوية الخادم.

إعدادات الاتصال الافتراضية أمثلة وليست خوادم مكتشفة. عند استئناف المزامنة احتفظ بمعرّف التدفق الأصلي. استخدم TLS بشهادة موثوقة أو اضبط بصمة الشهادة المحلية التي تحققت منها بصورة مستقلة. لا ترفع الشهادات أو تقارير التشغيل إلى GitHub.

[العربية](assets/console-ar.png) · [English](assets/console-en.png) · [Workspace layout](DEVELOPMENT.md)
