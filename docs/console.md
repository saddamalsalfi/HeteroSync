# HeteroSync | واجهة المزامنة · Sync console

## العربية

### القيم المحسوبة

يعرض **DDL** الدوال والجداول التي يعتمد عليها الحساب بحسب معلومات المصدر المتاحة. في **إعدادات متقدمة ← التحقق من القيم المحسوبة** اختر **بصمة القيم المقروءة** لمقارنة بيانات الوجهة بالقيم التي قُرئت وقت النقل، أو **إعادة قراءة المصدر** لتقييمها مرة أخرى. المقارنة المستقلة تقرأ الطرفين دائمًا. أوقف الكتابة على الطرفين وعلى مصادر الحساب طوال التنفيذ. الفحص الأولي تسلسلي، ويعرض الجدول الجاري وعدد الصفوف والوقت. لا يستدعي الفحص حساب قيم المصدر إذا كان الجدول المرحلي فارغًا.

### استئناف نسخة منقطعة

أعد فحص الزوج نفسه. عند مطابقة سجل التشغيل وبصمة الخطة، اختر **فحص واستئناف**. أوقف الكتابة الخارجية وأدخل اسم الوجهة للتأكيد. يفحص النظام البنية والصفوف أولًا، ويضيف الناقص فقط. الصفوف الزائدة أو المتعارضة توقف العملية. عدد الجداول المرحلية ليس عدد الجداول المكتملة. لا تحذف الجداول المرحلية يدويًا.

### وجهة MySQL فارغة — المعاينة المحلية 0.8.0

اختر زوجًا واحدًا، ثم **فحص ومتابعة**. يعرض النظام الجداول وتقديرات الصفوف والعلاقات من بيانات التعريف فقط. راجع **DDL** وحدّد الجداول؛ تُضاف الجداول المرجعية تلقائيًا. لا تشغّل سكربت جداول التجربة لهذا المسار. توقّف عند المعاينة للمراجعة، أو أوقف الكتابة على الطرفين ثم اكتب اسم الوجهة وأكّد النقل صراحةً.

بعد النقل أعد الفحص للمقارنة أو التحديث بالمفتاح الأساسي. يُفحص كامل المحتوى دون تفعيل CDC. أي اختلاف في الجداول بلا مفتاح يوقف التحديث. راجع [التحويل والحدود](schema-sync.md) قبل التنفيذ. التعليمات الخاصة بالجدولين أدناه تخص المسار القديم.

للنقل الأولي والمقارنة اختر **إعدادات متقدمة ← عمّال النسخ والمقارنة**. جرّب 4 عمّال وحد دفعة 512، أو اختر 1 للتنفيذ التسلسلي. تعرض الواجهة عدد الجداول والأجزاء والصفوف بشكل منفصل. التقدير ليس نسبة للوقت المتبقي. ينطبق التغيير على المهمة التالية فقط.

### اختيار عدة قواعد من الكتالوج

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
| أي توليفة أخرى من الموصلات المتاحة | اختبار الاتصال وعرض القواعد، من دون تشغيل نقل غير معرّف |

ضع ملفات SQLite في [databases](../databases/README.md) داخل المشروع. لا تستخدم كتالوج التعريفات مصدراً أو وجهة. ملفات SQLite العامة متاحة للاختبار فقط. يعرض سجل العمليات نتيجة كل زوج على حدة.

1. افتح [Start-HeteroSync.cmd](../Start-HeteroSync.cmd) من مجلد المشروع على Windows. تُفتح الواجهة في المتصفح على الجهاز نفسه. إذا لم تُفتح تلقائياً، استخدم رابط الجلسة الخاص الظاهر في نافذة التشغيل وأبقِها مفتوحة.
2. يعرض الإعداد **HeteroSync · Local** اسمًا افتراضيًا للقاعدتين `db_heterosync`. يستخدم SQL Server مصادقة Windows المحلية افتراضياً. اضبط الحساب وشهادة الاتصال ثم أدخل كلمة مرور MySQL، ثم اختر **اختبار الاتصال** لكل طرف أو **فحص ومتابعة** لفحص الاتصالين والمخطط معاً. يمكن أيضاً اختيار مصادقة SQL Server بدلاً من Windows.
3. لإضافة زوج آخر، اضغط **+** وسمِّ الإعداد. حدّد المضيف والمنفذ وطريقة المصادقة، ثم اضغط **جلب القواعد** لاختيار قاعدة متاحة للحساب أو أدخل الاسم مباشرة. اضغط **حفظ الإعدادات** للاحتفاظ بالملف دون كلمات المرور. يتيح رمز القلم تغيير الاسم أو حذف الإعداد المحلي، دون حذف قواعد البيانات.
4. في **إدارة المزامنة** راجع الاسمين وعدد الصفوف وبصمة المخطط. **مزامنة الآن** تطبّق التغييرات الملتقطة، بما فيها الحذف. **مزامنة مستمرة** تكرّر الدورات حتى تختار **إيقاف العملية**. يتم الإيقاف بين الدفعات. تحقّق من حالة الإيقاف قبل إنهاء النافذة باستخدام Ctrl+C؛ إغلاق تبويب المتصفح وحده لا يوقف العامل.
5. **مقارنة البيانات** تقرأ القيم الحالية فقط، دون نقل أو إضافة علامة CDC. يجب إيقاف الكتابة الخارجية حتى اكتمالها. المقارنة ليست إثباتاً بأن سجل CDC قد لحق بكل التغييرات. للوجهة الفارغة والمهيأة فقط، تتوفر **النسخة الأولية** بعد إيقاف الكتابة ومراجعة الخطة.
6. افتح **سجل العمليات** لعرض آخر 100 مهمة والنتائج وتصديرها بصيغة JSON. اختر **English** من الشريط العلوي للتبديل مع حفظ اللغة في المتصفح.

### حدود مسار CDC المجهّز وإعداداته

- النقل أحادي الاتجاه ويشمل `hs_parent` و`hs_child` معاً. جداول التجميع والتقارير الأخرى خارج هذا النقل. تصفح قاعدة لا يعني أنها مهيأة للمزامنة. راجع [بروتوكول الخادمين](live.ar.md) و[مخطط المصدر](../heterosync/sql/replication/source.sql) و[مخطط الوجهة](../heterosync/sql/replication/target.sql) قبل تجهيز أي زوج فارغ. لا تعِد تطبيق ملفات الإنشاء على اسمًا افتراضيًا للقاعدتين.
- معرّف التدفق في **إعدادات متقدمة** جزء من بصمة الاستئناف. اتركه كما هو للقاعدة الحالية، واستخدم معرّف التدفق الأصلي عند استئناف زوج آخر. حد الدفعة يقاس بصور CDC، وليس بعدد الصفوف النهائية.
- الإعداد المحلي يستخدم المسح اليدوي لكل دورة عند توقف SQL Server Agent. إذا كانت مهمة الالتقاط نشطة، اختر SQL Server Agent بدلاً من المسح اليدوي. لا تغيّر الواجهة حالة خدمات النظام.
- تُخزَّن الإعدادات والسجلات على الجهاز في `%LOCALAPPDATA%\HeteroSync\desk.sqlite`. كلمات المرور وشهادة CA الإضافية لا تُخزَّن في هذه القاعدة. تُحفظ شهادة MySQL العامة في `runs/local/mysql-local.pem` أو في مجلد إعدادات المستخدم كما هو موضح أدناه، وتبقى البصمة الموثّقة مستقلة عنها. للاتصال عبر الشبكة اختر TCP وTLS بشهادات موثوقة مطابقة لأسماء المضيفين.

## English

### Computed values

Inspect **DDL** for visible runtime dependencies. The [computed verification setting](schema-sync.md#computed-columns) applies to schema snapshots, verified resume and keyed refresh. Standalone comparison always reads both databases. Preflight reports the current table independently of the parallel copy pool.

### Interrupted copy

Reinspect the original pair and use **Verify & resume** when a matching job is found. The separate approval and [recovery checks](schema-sync.md#verify-and-resume) are mandatory. A staging table count does not imply that those tables are complete.

### Empty MySQL target — 0.8.0 local preview

Inspect one pair. Review [the schema plan](schema-sync.md) and select tables. No CDC configuration or lab SQL is required. The write step requires separate confirmation. Reinspect to compare or refresh by primary key. The original prepared CDC and SQLite routes remain separate.

**Advanced settings → Copy & comparison workers** sets the limit (1–8) for the next snapshot or standalone comparison. A value of 1 uses the coordinator directly. Rows, work units and tables are separate progress indicators. No percentage estimates time remaining.

### Multiple database pairs

If the old console is open, stop active replication, wait until stopped, press Ctrl+C in its launcher and start it again. Refreshing the tab alone does not reload the Python server.

- Choose the source and target engine and version **before** entering credentials. The **Catalog** button lists all directory entries; the connection forms expose only implemented connectors.
- **Browse** on each side, tick several database names, and **Apply selection**. Check the mapping in every row. Same-name matches are preferred where possible; the displayed rows are authoritative. You can type names, swap neighboring targets, or add/remove rows. Select **All pairs** or one pair before **Inspect & continue**.
- A profile can hold up to 32 one-to-one mappings sharing a source connection and a destination connection. Save a separate profile for other servers or accounts. Saving always retains the entire set. Use the row settings icon to enter the original stream ID when resuming.
- A group is checked before it runs. Initialize any remaining empty targets individually if initialization states differ. Each pair commits independently. A failure stops the group without undoing earlier commits. Continuous mode polls all pairs in turn. History and exports include per-pair progress and results.
- SQLite 3 supports prepared HeteroSync journal pairs in [databases](../databases/README.md). Other SQLite files are test-only. Unsupported routes allow browsing and connection tests, but replication is disabled.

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
