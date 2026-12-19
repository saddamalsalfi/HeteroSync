# HeteroSync 0.4 | اكتشاف البيانات الوصفية وإثراؤها

تعمل هذه الوحدة على جرد البنية ومقارنة اللقطات. لا تنسخ سجلات الأعمال ولا تغيّر جداول المصدر. قاعدة الكتالوج المحلية قابلة للكتابة، وهي مستقلة عن القاعدة المفحوصة.

## تجربة في دقيقة

فك الضغط وافتح الطرفية داخل مجلد المشروع. استخدم Python 3.12 أو أحدث مع SQLite 3.37 أو أحدث. يمكنك استبدال python بالأمر python3 بحسب نظام التشغيل.

```bash
python -m heterosync init
python -m heterosync.metadata status
python examples/demo.py
python -m unittest discover -s tests -v
```

ينشئ المثال مجلداً جديداً يبدأ اسمه بـ demo- داخل مجلد العمل. يحتوي على نسخة كتالوج مستقلة وقاعدة جامعية تجريبية وتقريرين. يعتمد المثال اللقطة الأولى تلقائياً على هذه النسخة فقط، ثم يضيف email إلى جدول students التجريبي. افتح change.json وابحث عن changes_from_approved ثم columns ثم added. اعتمدت التجربة المحلية على SQLite. اختبارات موصلي الخادمين تحاكي الاستجابات ولا تتصل بخوادم.

نفّذ أمر `init` مرة واحدة فقط. يكتب البرنامج نتائج فحصك في `runs/catalog.sqlite` ولا يحدّث الكتالوج المضمّن. احفظ المخرجات الحساسة داخل `runs/`.

## فحص قاعدة محلية

```bash
python -m heterosync.metadata scan sqlite university --file /path/to/university.sqlite
python -m heterosync.metadata status
python -m heterosync.metadata report 1 runs/review-1.json
python -m heterosync.metadata approve 1 --reviewer analyst
```

استبدل 1 بمعرّف الفحص المطبوع. استخدم اسماً جديداً لكل ملف تقرير. لا يعيد البرنامج الكتابة فوق ملفات التقارير. كرّر الفحص بالاسم المستعار نفسه ثم صدّر التقرير الجديد. لرفض فحص معلّق استخدم الأمر التالي مع المعرّف الصحيح.

```bash
python -m heterosync.metadata reject 2 --reviewer analyst
```

## الاتصال بالخادمين

استخدم حساباً مخصصاً لقراءة البيانات الوصفية فقط. ثبّت التبعيات في بيئة منفصلة. يحتاج SQL Server أيضاً إلى Microsoft ODBC Driver 18 for SQL Server ومخزن شهادات يثق بشهادة الخادم. يحتاج MySQL إلى ملف CA موثوق. لا تستخدم أسماء مستعارة للمضيف تخالف اسم الشهادة.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

مثال Bash لفحص SQL Server 2022. استبدل بيانات المثال محلياً. لا تحفظ كلمة المرور في الكود أو ملف التقرير.

```bash
export HS_HOST=sql.example.org HS_DATABASE=University HS_USER=metadata_reader HS_PORT=1433
read -rs -p 'Password: ' HS_PASSWORD
export HS_PASSWORD
python -m heterosync.metadata scan sqlserver campus-sql
unset HS_PASSWORD
```

مثال MySQL 8.4

```bash
export HS_HOST=mysql.example.org HS_DATABASE=university HS_USER=metadata_reader HS_PORT=3306
export HS_CA=/path/to/ca.pem
read -rs -p 'Password: ' HS_PASSWORD
export HS_PASSWORD
python -m heterosync.metadata scan mysql campus-mysql
unset HS_PASSWORD
```

يمكن تعيين المتغيرات نفسها في PowerShell أو مدير أسرار بيئة التشغيل. المنفذ اختياري. يتطلب كل فحص قاعدة محددة. يجمع البرنامج ما يظهر للحساب في هذه القاعدة إلى جانب بعض خصائص الخادم العامة. احتفظ بالاسم المستعار لمصدر واحد ولا تعد استخدامه بعد تبديل الخادم أو استعادة نسخة أقدم. يمنع البرنامج تغيير اسم القاعدة أو عائلة الإصدار تحت الاسم نفسه، لكنه لا يتحقق من هوية الخادم الفيزيائية.

## قراءة التقارير

- run يحدد المصدر والإصدار وتاريخ الالتقاط بالتوقيت العالمي وحالة المراجعة. captured هو وقت تسجيل النتيجة. لا يعني أن قراءات الخادم تمت كلها في لحظة واحدة.
- counts يلخص أعداد السجلات الوصفية حسب القسم. قد تُظهر صلاحيات الحساب مجموعة جزئية حتى دون استثناء. تحقق من عدد الجداول المتوقع قبل الاعتماد.
- metadata يضم اللقطة. قد تحتوي القيود والقيم الافتراضية وتعريفات SQLite على معلومات حساسة. احفظ الكتالوج والتقارير في مجلد مقيّد الصلاحيات.
- review_candidates يجمع الأسماء التي تحتاج إلى مراجعة مقابل الكتالوج. الاختلاف النصي وحده لا يثبت وجود نوع جديد. في SQLite قد يظهر DECIMAL(5,2) كتصريح عقدي مختلف عن فئات التخزين الخمس. وفي SQL Server تمثل صفحات الترميز هنا القيم المستخرجة من المقارنات.
- changes_from_approved فارغ عند أول فحص. قارن previous_id للتمييز بين غياب خط أساس وغياب التغييرات. تظهر التعديلات على هيئة وصف قديم محذوف وآخر جديد مضاف. لا يستنتج النظام إعادة التسمية تلقائياً.
- pending ينتظر المراجعة. partial يعني تعذّر الحصول على جزء من البيانات ويعيد رمز الخروج 2. لا يمكن اعتماده. يرفض البرنامج اعتماد اللقطة إذا تغير خط الأساس بعد التقاطها. عالج المشكلة ثم أعد الفحص.
- approved يجعل اللقطة مرجعاً محلياً في current_metadata وapproved_inventory ويسجل معلومات القاعدة في database_instances. لا يغيّر تعريفات المحركات العالمية ولا يجيز التحويل الآلي. اسم المراجع سجل نصي محلي لا يمثل نظام مصادقة.

## مصدر البيانات وحدود التغطية

حُفظت الجداول الأربعون للإصدار السابق وأضيفت أربعة جداول. يحتفظ evidence_report بنسخة السجل القديم مع الحقل * ودرجة legacy-unverified. هذا توثيق للاستيراد وليس إثباتاً مستقلاً لكل قيمة. تربط source_registry بيانات التوثيق بعناوينها وتاريخ الجمع وبصمة المحتوى المرجعي المستخلص. تربط discovery_runs كل ملاحظة بخادم وفحص. مصدر بيانات الخادم هو استعلامات مجلد heterosync/sql/discovery. لا تُرسل البيانات إلى خدمة خارجية.

تضم heterosync/reference قوائم مرجعية محلية مستخرجة من [Microsoft](https://learn.microsoft.com/en-us/sql/t-sql/language-elements/reserved-keywords-transact-sql?view=sql-server-ver16) و[MySQL](https://dev.mysql.com/doc/refman/8.4/en/keywords.html) و[PostgreSQL](https://www.postgresql.org/docs/16/sql-keywords-appendix.html) و[SQLite](https://www.sqlite.org/lang_keywords.html). تحفظ كلمات SQLite ككلمات لغوية دون افتراض حظرها جميعاً. تشمل ملفات الترميز [MySQL](https://dev.mysql.com/doc/refman/8.4/en/charset-charsets.html) و[PostgreSQL](https://www.postgresql.org/docs/16/multibyte.html). هذه لقطة مرجعية ثابتة بتاريخ 18 ديسمبر 2026. لا يجلب البرنامج صفحات الويب أثناء التشغيل. مصدر فهرس الأسماء المستورد هو [DBDB](https://dbdb.io/browse).

- SQL Server 2022 يستعلم عن كتالوجات sys والأنواع المعرفة من المستخدم والتتبّع وCDC والتبعيات المرئية. current_timezone يخص النظام، وإزاحة UTC تتغير عبر الزمن. يتطلب تأكيد VIEW DEFINITION على مستوى القاعدة لاعتماد الفحص.
- MySQL 8.4 يستعلم عن INFORMATION_SCHEMA. قائمة الأنواع تخص الأعمدة المستخدمة في القاعدة. تعتمد التبعيات على VIEW_TABLE_USAGE والمفاتيح الأجنبية. لا يقرأ أجسام الإجراءات ولا يحلل SQL الديناميكي.
- SQLite يقرأ مخطط main والقيود من تعريفات الإنشاء وفهارس PRAGMA. المقارنات التي يعيدها تخص اتصال الفحص. لا يكتشف دوال أو مقارنات مخصصة مسجلة في عملية أخرى.
- تتغير البيانات الوصفية عند تنفيذ DDL متزامن. يفضل الفحص في فترة مستقرة وتكراره بعد التعديل. تحفظ اللقطات في الذاكرة قبل تسجيلها. لم تُختبر أحمال ضخمة أو مزامنة أو استعادة CDC.
- لا تساوي سجلات الفهرس البالغ عددها 1,238 موصلات تشغيلية. لا تزال تعريفات الأنواع جزئية في 20 محركاً.

## الترقية من الإصدار السابق

القاعدة الجاهزة داخل الحزمة تكفي للبدء. إذا كانت لديك نسخة معدلة من الإصدار 0.3، احتفظ بنسخة احتياطية واستخدم اسماً جديداً غير موجود. تتطلب الترقية أن تبقى بنية الجداول ومعرّفات الإصدارات وأسماء الترميزات المرجعية متوافقة.

```bash
python -m heterosync.metadata --catalog upgraded.sqlite upgrade HeteroSync-v0.3.sqlite
python -m heterosync.metadata --catalog upgraded.sqlite status
```

ضع الخيار --catalog قبل أي أمر لاستعمال القاعدة نفسها. لا تستعمل ملف المصدر كوجهة. لا تتضمن الحزمة بيانات دخول أو خوادم فعلية.
