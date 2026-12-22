'use strict';
const $ = id => document.getElementById(id);
const escapeText = s => String(s ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const esc = escapeText;
let lang=localStorage.getItem('hs-language')==='en'?'en':'ar';
const t = (ar,en)=>lang==='ar'?ar:en;
const num = n => n==null?'—':Number(n).toLocaleString('en-US');
const date = v => new Date(v).toLocaleString(lang==='ar'?'ar-EG-u-nu-latn':'en-GB',{dateStyle:'medium',timeStyle:'medium'});
const bid = s => '<bdi dir="ltr">'+esc(s)+'</bdi>';
const keys = ['src','dst'];
const views = ['settings','manage','history'];
const session = location.hash.slice(1) || sessionStorage.getItem('hs-session') || '';
if(location.hash){sessionStorage.setItem('hs-session',session); window.history.replaceState(null,'',location.pathname);}
let selected='', settings, saved={}, defaults, inspection, test={}, active=null, records=[], lastJob, dirty=false;
let catalog, links=[], scope='all', runConfig=null;
let page='settings', busy=false, ready=false, offline=false, refreshTimer, toastTimer, ca='', promptAction;
const paths = {
  settings:'M9 3v6m6-6v6M6 9h12v3a6 6 0 0 1-12 0ZM12 18v3',
  manage:'M3 12h4l3-8 4 16 3-8h4',
  history:'M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v5l3 2',
  globe:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M3 12h18M12 3q-8 9 0 18 8-9 0-18',
  help:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9.5 9a2.5 2.5 0 1 1 3.6 2.3Q12 12 12 13.5M12 17h.01',
  plus:'M12 5v14M5 12h14',x:'M6 6l12 12M18 6 6 18',check:'m5 12 4 4L19 6',
  arrow:'M4 12h16m-7-7 7 7-7 7',down:'m6 9 6 6 6-6',
  eye:'M2 12Q12-4 22 12 12 28 2 12M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  eyeOff:'m3 3 18 18M9 5Q16 3 22 12l-3 4M5 8l-3 4q6 9 14 6M9 10a3 3 0 0 0 4 4',
  refresh:'M4 10a8 8 0 0 1 14-3l2 3m0-6v6h-6m6 4a8 8 0 0 1-14 3l-2-3m0 6v-6h6',
  db:'M3 6a9 3.5 0 0 0 18 0 9 3.5 0 0 0-18 0v12a9 3.5 0 0 0 18 0V6M3 12a9 3.5 0 0 0 18 0',
  lock:'M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5zM12 14v3',
  shield:'M12 2 4 5v7q0 6 8 10 8-4 8-10V5ZM8.5 12l2.4 2.5 4.9-5',
  tune:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  layers:'m12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5',
  save:'M5 3h11l5 5v13H3V3ZM8 3v6h8V3M7 21v-8h10v8',
  edit:'m4 15 12-12 5 5L9 20l-6 1Zm9-9 5 5',
  play:'M7 4v16l13-8Z',stop:'M5 5h14v14H5z',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
  warning:'M12 3 2 21h20ZM12 10v4m0 3v.2',
  spin:'M21 12a9 9 0 1 1-9-9',
  clear:'M3 6h18M10 3h4M6 6l1 15h10l1-15M10 10v7m4-7v7',
};
function icon(name,css=''){
  return '<svg class="icon '+css+'" viewBox="0 0 24 24" aria-hidden="true"><path d="'+paths[name]+'"/></svg>';
}
function art(side,id){
  const s=side==='src';
  const col=s?['#1783fc','#2857ec','#143eaa','#93c7ff','#d7e8ff']:['#17c9b5','#059e93','#04766f','#93efe0','#c7eee8'];
  const ref='base'+side+id;
  const layer= y=>'<g transform="translate(0 '+y+')"><path d="M17 13v11a24 9 0 0 0 48 0V13Z" fill="url(#'+ref+')" /><ellipse cx="41" cy="13" rx="24" ry="9" fill="'+col[3]+'"/><ellipse cx="41" cy="12" rx="23" ry="8" fill="url(#'+ref+'top)"/><path d="M22 24l4 1.7" stroke="white" stroke-width="1.9" stroke-linecap="round" opacity=".9"/><circle cx="58" cy="24" r="1.3" fill="white"/></g>';
  return '<svg class="dbArt" aria-hidden="true" viewBox="0 0 84 75"><defs><linearGradient id="'+ref+'"><stop stop-color="'+col[0]+'"/><stop offset=".6" stop-color="'+col[1]+'"/><stop offset="1" stop-color="'+col[2]+'"/></linearGradient><linearGradient id="'+ref+'top" x2="1" y2="1"><stop stop-color="'+col[3]+'"/><stop offset="1" stop-color="'+col[0]+'"/></linearGradient></defs><path d="m4 54 37-16 38 16-38 18Z" fill="'+col[4]+'"/><path d="m4 50 37-16 38 16-38 18Z" fill="white" stroke="'+col[3]+'"/>'+[28,15,2].map(layer).join('')+'</svg>';
}
function errorText(code){
  const pair=/^PAIR_(\d+)_(.+)$/.exec(code);
  if(pair)return t('الزوج ','Pair ')+pair[1]+': '+errorText(pair[2]);
  const map={
    SCHEMA_SINGLE:t('اختر زوج قواعد واحدًا لمراجعة جداول المصدر.','Select a single database pair to review its source tables.'),
    SCHEMA_EMPTY:t('لم يظهر أي جدول مستخدم في المصدر.','No user tables were visible on the source.'),
    SCHEMA_VISIBILITY:t('يلزم إذن VIEW DEFINITION لقراءة المخطط الكامل.','VIEW DEFINITION is required to inspect the complete schema.'),
    SCHEMA_BLOCKED:t('استبعد الجداول غير المدعومة أو راجع تحويلها.','Exclude unsupported tables or review their mappings.'),
    SCHEMA_SELECTION:t('راجع تحديد الجداول وأعد الفحص.','Review the table selection and inspect again.'),
    SCHEMA_DEPENDENCY:t('حدّد أيضًا الجداول المرجعية المطلوبة.','Include all referenced tables.'),
    SCHEMA_STATE:t('حالة الوجهة لا تناسب هذه العملية. أعد الفحص.','Target state does not permit this action. Reinspect.'),
    SCHEMA_APPROVAL:t('تحقّق من اسم الوجهة للموافقة.','Confirm the destination name.'),
    SCHEMA_NO_KEY:t('المقارنة فقط متاحة لهذه اللقطة.','Only comparison is available for this snapshot.'),
    SCHEMA_SESSION:t('أعد الفحص للتحقق من اتصالات المعالجة المتوازية.','Inspect again to validate parallel sessions.'),
    LOOKUP_CHANGED:t('أصبحت نتيجة الربط غير محددة أثناء القراءة. أوقف التعديلات الخارجية وأعد الفحص.','A lookup became ambiguous during the read. Pause external changes and inspect again.'),
    STAGE_DEFINITION:t('بنية أحد الجداول المرحلية لا تطابق الخطة. توقف الاستئناف قبل إدراج الصفوف.','A staging definition differs. Resume stopped before inserting rows.'),
    STAGE_CONFLICT:t('الصفوف غير متطابقة. يجب اكتمال جميع الصفوف إذا كانت العلاقات مثبّتة. بقيت البيانات القديمة دون استبدال.','Row conflict. Stages with installed keys must already contain all expected rows. Existing rows were not replaced.'),
    MYSQL_LOST:t('انقطع اتصال MySQL. أعد فحص الوجهة قبل الاستئناف؛ لا تعتمد على آخر عدّاد معروض.','MySQL connection lost. Inspect the target before resuming; the last counter is not proof of completion.'),
    ODBC_TIMEOUT:t('انتهت مهلة طلب ODBC. راجع زمن الاستعلام والأقفال ثم أعد الفحص.','ODBC request timed out. Review query duration and lock waits, then inspect again.'),
    FK_CONNECTION:t('انقطع اتصال MySQL أثناء تطبيق العلاقات. قد يكون الأمر الأخير قد نجح. انتظر انتهاء التنفيذ على الخادم ثم أعد الفحص قبل الاستئناف.','The MySQL connection was lost during foreign key installation. The last change may have succeeded. Wait for the server to finish, then inspect again before resuming.'),
    FK_LOCK:t('تكرر انتظار قفل علاقة. أوقف عمليات تغيير البنية الأخرى، ثم افحص الجداول المرحلية واستأنف.','Repeated lock conflict during foreign key installation. Pause other schema changes, inspect the stage and resume.'),
    SCHEMA_FK:t('تعذّر تطبيق علاقة مرجعية. راجع توافق المفاتيح والصفوف المرتبطة.','Foreign key validation failed. Review key compatibility and related rows.'),
    SCHEMA_VALUE:t('راجع أحجام الأعمدة والمفاتيح والقيم الفريدة وتحويل الأنواع.','Review sizes, unique keys and type conversion.'),
    SCHEMA_PARITY:t('لم تتطابق الصفوف بعد التحويل. أُوقِف التنفيذ.','Row verification failed after conversion. Execution stopped.'),
    SCHEMA_SNAPSHOT:t('اختلف جدول بلا مفتاح. قارِن الصفوف واستخدم وجهة جديدة للقطة جديدة.','A keyless table differs. Compare and use a fresh destination for a new snapshot.'),
    CATALOG_INVALID:t('تحقق من سلامة كتالوج heterosync/reference/catalog.sqlite وتعريفات الاتصال.','Check heterosync/reference/catalog.sqlite and its connector definitions.'),
    REFERENCE_UPDATE:t('تعذّر تحديث UDMSR. تحقّق من الاتصال ووضع العمل دون إنترنت. احتُفظ بالنسخة السابقة.','UDMSR update failed. Check connectivity and offline mode. Existing files were kept.'),
    RESTART:t('أعد تشغيل Start-HeteroSync.cmd لتحميل إصدار الواجهة الجديد.','Restart Start-HeteroSync.cmd to load the new console.'),
    VERSION:t('اختر إصداراً مُعرّفاً في الكتالوج.','Choose a version defined in the catalog.'),
    BUILD:t('الإصدار الفعلي لا يطابق الإصدار المختار. راجع نوع المحرك وإصداره.','The detected server version does not match your selection. Check the engine and version.'),
    PAIR_LIMIT:t('الحد الأقصى 32 زوجاً في الإعداد.','The limit is 32 pairs per profile.'),
    DUPLICATE_DB:t('راجع الأزواج: يجب أن يكون كل مصدر وكل وجهة فريدين.','Review the mappings: each source and destination must be unique.'),
    DUPLICATE_EPOCH:t('استخدم معرّف تدفق مختلفاً لكل زوج.','Each pair needs a unique stream ID.'),
    MIXED_STATE:t('تحتاج بعض الوجهات نسخة أولية. اختر زوجاً منفرداً لتهيئته أولاً.','Some targets require initialization. Select one pair at a time for its initial snapshot.'),
    FILE_PATH:t('اختر ملف SQLite موجوداً داخل مجلد databases في المشروع.','Choose an existing SQLite file inside the project databases folder.'),
    FILE_SCHEMA:t('يتطلب النقل زوج ملفات مهيأ بواسطة heterosync.local، وليس أي ملف SQLite.','Replication requires a journal pair prepared by heterosync.local.'),
    FILE_FORMAT:t('الملف ليس قاعدة SQLite صالحة.','The file is not a valid SQLite database.'),
    ADAPTER_MISSING:t('ثبّت مشغّل الاتصال ثم أعد تشغيل الواجهة: py -3.12 -m pip install -r requirements.txt','Install the driver and restart: py -3.12 -m pip install -r requirements.txt'),
    LOOPBACK:t('الاتصال المحلي يتطلب localhost أو 127.0.0.1. اختر TLS للمضيف البعيد.','Local mode requires localhost or 127.0.0.1. Select TLS for a remote host.'),
    SERVICE:t('أدخل اسم خدمة Oracle مثل FREEPDB1، وليس سلسلة الاتصال.','Enter the Oracle service name, e.g. FREEPDB1, not a connection string.'),
    DSN:t('اختر اسم DSN لخادم مسجّل في مدير ODBC المحلي، وليس سلسلة الاتصال.','Select a server DSN registered with the local ODBC manager, not a connection string.'),
    DSN_SINGLE:t('استخدم إعداداً مستقلاً لكل DSN عند إدخال كلمة المرور.','Use one profile per DSN when entering a password.'),
    REFERENCE_SCOPE:t('ليس للإصدار المختار تعريف مطابق في UDMSR. اختر عائلة موثّقة لعرض قواعدها.','No matching UDMSR scope. Choose a documented version family to review its rules.'),
    NO_ROUTE:t('اختر معاينة النقل العام لمراجعة الجداول ذات المفتاح الأساسي. المزامنة المستمرة غير متاحة لهذا الاتجاه.','Use Universal preview for primary-key tables. Continuous replication is unavailable for this direction.'),
    CREATE_UNSUPPORTED:t('يتطلب هذا المحرّك تجهيز قاعدة البيانات من أداة الإدارة.','Use this engine’s administration tool to provision a database.'),
    CREATE_RETEST:t('اختبر الخادم مجددًا وتحقق من الاسم.','Test the server again and confirm the name.'),
    CREATE_NAME:t('استخدم حروفًا وأرقامًا وشرطة سفلية وابدأ بحرف. يتطلب SQLite لاحقة .sqlite أو .db.','Start with a letter, then letters, digits or underscores. Use .sqlite or .db for SQLite.'),
    CREATE_EXISTS:t('الاسم موجود بالفعل. لم تتم الكتابة فوقه.','That name is already in use. Nothing was overwritten.'),
    CREATE_DENIED:t('فشل أمر الإنشاء. راجع الصلاحيات والاسم ثم افحص القائمة.','Creation was not confirmed. Check privileges, the name and the database list.'),
    U_PRECISION:t('خطر فقدان دقة رقمية أو زمنية.','Numeric or temporal precision would be lost.'),
    U_KEYLESS:t('صفوف الجدول غير المفتاحي مختلفة. لم يجرِ استبدالها.','Keyless rows differ. Existing content was not replaced.'),
    U_CHANGED:t('تغيّرت البيانات أو نقطة الاستئناف. أعد المعاينة.','Data or checkpoint changed. Preview again.'),
    U_RELATION:t('تعذر التحقق من العلاقات. راجع الجداول الأب والصفوف اليتيمة.','Check parent tables and orphaned rows.'),
    U_REFERENCE:t('حدّث نسخة UDMSR الموثّقة قبل النقل.','A verified UDMSR snapshot is required. Update the catalog.'),
    U_TYPE:t('نوع أو عمود مولّد غير مدعوم','Unsupported type or generated destination column'),
    U_KEY:t('مفتاح أساسي مفقود أو غير متوافق','Missing or incompatible primary key'),
    U_NAME:t('اسم غير صالح أو ملتبس','Ambiguous or invalid name'),
    U_RISK:t('قاعدة تحويل مانعة أو فاقدة للبيانات','Blocked or lossy directional rule'),
    U_COLUMNS:t('الأعمدة غير متطابقة','Column names differ'),
    U_PROTECTED:t('جدول محمي','Protected table'),
    U_UNSAFE:t('يتطلب الجدول مراجعة المحفزات أو التخزين','Review target triggers, policies or storage'),
    U_PREPARE:t('جهّز جدول الوجهة في ODBC أولاً','Prepare the destination ODBC table first'),
    U_ODBC:t('تعريف ODBC لا يدعم متطلبات النقل','The ODBC driver lacks required capabilities'),
    U_APPROVAL:t('راجع الخيارات وأكد الوجهة','Review options and confirm the destination'),
    U_SELECTION:t('اختر جداول مؤهلة','Select eligible tables'),
    U_STALE:t('تغيّر المرجع أو المخطط. أعد المعاينة.','Schema or reference changed. Preview again.'),
    U_COLLISION:t('تعارض قيم المفاتيح أو قواعد المقارنة','Key or collation collision'),
    U_VALUE:t('قيمة لا يمكن نقلها بدقة أو تتجاوز مجال الوجهة','A value cannot be represented exactly on the target'),
    U_CONFLICT:t('مفتاح موجود بقيم مختلفة. راجع خيار التحديث.','Existing key with different values. Review the update option.'),
    U_VERIFY:t('لم تطابق إعادة القراءة القيم المنقولة','Read-back mismatch'),
    INCOMPLETE:t('أكمل اسمَي القاعدتين في كل زوج أو احذف الصف الناقص.','Enter both names for each database pair or remove incomplete rows.'),
    SESSION:t('انتهت جلسة الواجهة. افتح الرابط الخاص من نافذة HeteroSync.','Session expired. Open the private link in your HeteroSync window.'),
    CONNECT:t('تعذّر الوصول إلى الخادم. راجع المضيف والمنفذ وشهادة الاتصال.','Server unreachable. Check the host, port and certificate.'),
    LOGIN:t('رفض الخادم تسجيل الدخول. راجع الحساب وكلمة المرور.','Sign-in rejected. Check the username and password.'),
    PASSWORD:t('أدخل كلمة المرور لإتمام الاتصال.','Enter the password to connect.'),
    DATABASE:t('قاعدة البيانات غير متاحة لهذا الحساب.','The database is unavailable for this account.'),
    PERMISSION:t('راجع صلاحيات الحساب وإعدادات CDC وحالة مهمة الالتقاط.','Check permissions, CDC configuration and the capture job.'),
    PIN_MISSING:t('بصمة MySQL غير مضبوطة. افتح المشغّل المحلي أو اضبط HS_LOCAL_PIN ثم أعد تشغيل الواجهة.','No MySQL pin configured. Use the local launcher or set HS_LOCAL_PIN and restart the console.'),
    PIN_FORMAT:t('تحقّق من صيغة بصمة MySQL. يجب أن تتكون من 64 رمزاً سداسياً عشرياً.','Check the MySQL pin. It must contain 64 hexadecimal characters.'),
    PIN_CERT:t('تعذّرت قراءة شهادة MySQL العامة. افحص runs/local/mysql-local.pem أولًا. إذا كان غائبًا، افحص %LOCALAPPDATA%\\HeteroSync\\mysql-local.pem.','Cannot read the MySQL public certificate. Check runs/local/mysql-local.pem first. If absent, check %LOCALAPPDATA%\\HeteroSync\\mysql-local.pem.'),
    PIN:t('شهادة MySQL لا تطابق البصمة الموثّقة. تحقّق من هوية الخادم قبل تغيير البصمة.','MySQL certificate does not match the trusted pin. Verify the server identity before changing the pin.'),
    CERT:t('تحقّق من شهادة TLS واسم الخادم.','Check the TLS certificate and host name.'),
    HOST:t('اسم المضيف غير صالح.','Invalid host name.'),
    LOCAL_ONLY:t('اختر TCP للاتصال بخادم SQL Server غير محلي.','Select TCP for a remote SQL Server.'),
    PIN_LOCAL:t('الشهادة المحلية مخصصة للجهاز الحالي على المنفذ 3306. اختر TLS لخادم آخر.','The local pin requires this machine on port 3306. Choose TLS for other servers.'),
    SYSTEM_DB:t('اختر قاعدة بيانات تطبيقية، لا قاعدة نظام.','Choose an application database, not a system database.'),
    TARGET_SCHEMA:t('الوجهة تفتقد جداول HeteroSync. راجع heterosync/sql/replication/target.sql لقاعدة فارغة.','Missing HeteroSync target tables. See heterosync/sql/replication/target.sql for an empty database.'),
    NO_CDC:t('التقاط التغييرات غير مفعّل للمصدر. راجع heterosync/sql/replication/source.sql.','Source CDC is not enabled. See heterosync/sql/replication/source.sql.'),
    CAPTURE_INSTANCES:t('إعدادات التقاط الجدولين وعلامات الالتزام غير مكتملة.','Missing CDC instances for the tables or the gate.'),
    TARGET_VERSION:t('يتطلب المحرك MySQL 8.4 أو 8.0.43.','The engine requires MySQL 8.4 or 8.0.43.'),
    SOURCE_VERSION_OR_VISIBILITY:t('يتطلب المحرك SQL Server 2022 وإذن VIEW DEFINITION.','SQL Server 2022 and VIEW DEFINITION are required.'),
    TARGET_NOT_EMPTY:t('الوجهة ليست فارغة ولا توجد نقطة استئناف صالحة. لم تُستبدل الصفوف.','Target is not empty or already initialized. No rows were replaced.'),
    CONTRACT:t('بصمة الوجهة لا تطابق المخطط أو معرّف التدفق. افحص الإعدادات دون حذف المؤشر.','Target fingerprint mismatch. Check the schema and stream ID without deleting the checkpoint.'),
    REPLAN:t('تغيّر المخطط أو هوية الاتصال. أعد الفحص.','Schema or connection identity changed. Inspect again.'),
    RETENTION_GAP:t('لم يعد موضع الاستئناف ضمن سجل CDC المتاح.','The checkpoint is outside the available CDC retention window.'),
    OVERSIZE_TRANSACTION:t('توجد معاملة أكبر من حد الدفعة. راجع الحد في الإعدادات المتقدمة.','A transaction exceeds the batch limit. Review advanced settings.'),
    GATE_NOT_CAPTURED:t('لم تُلتقط علامة الالتزام. افحص وضع التقاط CDC.','Commit marker not captured. Check CDC mode.'),
    KEY_CONFLICT:t('مفتاح موجود مسبقاً في الوجهة. توقّف النقل دون استبداله.','A key already exists on the target. Replication stopped without overwriting it.'),
    BEFORE_MISMATCH:t('تغيّرت بيانات الوجهة خارج المحرك. راجع المقارنة.','Target data changed independently. Check table parity.'),
    RANGE:t('راجع أرقام المنافذ وحدود الدفعة والانتظار.','Check port numbers, batch size and polling interval.'),
    INPUT:t('أكمل الحقول المطلوبة وتحقّق من قيمها.','Complete all required fields and check the values.'),
    DUPLICATE:t('اسم الإعداد مستخدم. اختر اسماً آخر.','This profile name is taken. Choose another.'),
    BUSY:t('توجد عملية قيد التشغيل. انتظر أو أوقفها أولاً.','Another job is active. Wait or stop it first.'),
    INSPECT:t('أعد فحص الاتصالين قبل التشغيل.','Inspect both connections again before running.'),
    OFFLINE:t('انقطع الاتصال بالواجهة المحلية. تحقق من نافذة التشغيل.','Local console offline. Check the launcher window.'),
    LAST_PROFILE:t('احتفظ بإعداد اتصال واحد على الأقل.','Keep at least one connection profile.'),
    STORAGE:t('تعذّر حفظ البيانات المحلية.','Local storage is unavailable.')
  };
  return (map[code]||t('لم تكتمل العملية. راجع الاتصال والمخطط والصلاحيات.','Operation failed. Check connectivity, schema and permissions.'))+' ('+code+')';
}
async function api(path,data={}){
  let r;
  try{r=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-HS-Session':session},body:JSON.stringify(data)});}
  catch{throw Error('OFFLINE');}
  const result=await r.json();
  if(!r.ok)throw Error(result.error||'OPERATION');
  return result;
}
function notify(text){
  $('toast').textContent=text;$('toast').hidden=false;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,3400);
}
function notice(message=''){
  $('notice').hidden=!message;
  $('notice').innerHTML=message?icon('warning')+'<span>'+esc(message)+'</span><button class="bare" id="dismiss" aria-label="'+t('إغلاق','Close')+'">'+icon('x')+'</button>':'';
  if(message){$('dismiss').onclick=()=>notice();$('notice').scrollIntoView({block:'nearest'});}
}
function modal(title,content){
  const box=$('modal');
  box.innerHTML='<div class="line"><h2 id="modalTitle">'+esc(title)+'</h2><button class="bare" id="closeModal" aria-label="'+t('إغلاق','Close')+'">'+icon('x')+'</button></div>'+content;
  $('closeModal').onclick=()=>box.close();
  if(!box.open)box.showModal();
}
function close(){ $('modal').close(); }
function confirmDialog(title,body,label,run,{danger=false,freeze=false}={}){
  modal(title,body+(freeze?'<label class="check"><input type="checkbox" id="freeze">'+t('أوقفت الكتابة على القاعدتين حتى اكتمال العملية.','I have paused writes on both databases until completion.')+'</label>':'')+
   '<div class="buttons"><button id="cancel">'+t('إلغاء','Cancel')+'</button><button class="'+(danger?'danger':'primary')+'" id="confirm" '+(freeze?'disabled':'')+'>'+label+'</button></div>');
  $('cancel').onclick=close;
  if(freeze)$('freeze').onchange=()=>{$('confirm').disabled=!$('freeze').checked;};
  $('confirm').onclick=()=>{close();run();};
}
function actionText(a){
  if(a==='universal')return t('النقل العام 2.0','Universal transfer 2.0');
  if(a==='resume')return t('فحص واستئناف','Verify & resume');
  return ({once:t('مزامنة الآن','Sync now'),follow:t('مزامنة مستمرة','Continuous sync'),compare:t('مقارنة البيانات','Compare data'),bootstrap:t('النسخة الأولية','Initial snapshot')})[a];
}
function phaseText(job){
  if(job.phase==='audit')return t('حساب تغطية المصدر','Counting source coverage');
  if(job.phase==='constraints'&&job.adapter==='universal')return t('الفهارس والمفاتيح الأجنبية','Indexes & foreign keys');
  if(job.phase==='probe')return t('مطابقة عيّنة الحساب الجماعي مع الدوال الأصلية','Checking optimized values against native functions');
  if(job.phase==='recover')return t('فحص بنية الجداول المرحلية وصفوفها','Checking staged definitions and rows');
  if(job.phase==='repair')return t('إضافة الصفوف الناقصة فقط','Inserting missing rows only');
  if(job.phase==='publish')return t('نشر الجداول بعد التحقق','Publishing verified tables');
  if(job.phase==='constraints'){
    if(job.stopping)return t('بانتظار اكتمال أوامر العلاقات الجارية','Waiting for in-flight constraint operations');
    return job.fkActive?.some(x=>x.review)?t('فحص العلاقات السابقة','Rechecking installed keys'):t('التحقق من العلاقات','Validating foreign keys');
  }
  if(job.stopping)return t('إيقاف بعد الدفعة الحالية','Stopping after this batch');
  return ({opening:t('فتح الاتصالين','Opening both connections'),scan:t('قراءة سجل التغييرات','Reading CDC log'),waiting:t('بانتظار تغييرات جديدة','Waiting for changes'),applying:t('تطبيق التغييرات','Applying changes'),gate:t('انتظار علامة الالتزام','Waiting for commit marker'),copy:t('نقل النسخة الأولية','Copying snapshot'),compare:t('مقارنة الصفوف','Comparing rows')})[job.phase]||'';
}
function statusText(v){
  if(v==='full')return t('مكتملة بالكامل','Fully Completed');
  if(v==='partial')return t('مكتملة جزئيًا','Partially Completed');
  if(v==='queued')return t('في الانتظار','Queued');
  return ({done:t('مكتملة','Completed'),running:t('قيد التشغيل','Running'),failed:t('فشلت','Failed'),different:t('توجد فروق','Differences'),interrupted:t('انقطعت','Interrupted'),stopped:t('متوقفة','Stopped'),good:t('متصل','Connected'),bad:t('تعذّر الاتصال','Failed'),busy:t('جارٍ الفحص','Testing'),idle:t('لم يُختبر','Not tested')})[v]||v;
}
function pill(status){return '<span class="pill '+status+'">'+statusText(status)+'</span>';}
function option(k,text){return '<option value="'+esc(k)+'">'+esc(text)+'</option>';}
function label(txt,control,cls=''){return '<label class="'+cls+'"><span>'+txt+'</span>'+control+'</label>';}
function input(id,type='text',extra=''){return '<input id="'+id+'" dir="ltr" autocomplete="off" spellcheck="false" type="'+type+'" '+extra+'>';}
function combo(id,options){return '<select id="'+id+'">'+Object.entries(options).map(([k,v])=>option(k,v)).join('')+'</select>';}
function iconButton(id,name,text){return '<button type="button" id="'+id+'" class="bare" aria-label="'+esc(text)+'" title="'+esc(text)+'">'+icon(name)+'</button>';}
function val(id){return $(id).value;}
function secrets(){return {src:val('srcPass'),dst:val('dstPass'),ca};}
function endpoint(side){
  const declaredEngine=Number($(side+'Engine').dataset.declared);
  return {...(declaredEngine?{declaredEngine}:{}),versionId:Number(val(side+'Version')),host:val(side+'Host').trim(),port:Number(val(side+'Port')),user:val(side+'User').trim(),db:val(side+'Db').trim(),mode:val(side+'Mode')};
}
function config(){
  return {name:settings.name,src:endpoint('src'),dst:endpoint('dst'),epoch:val('epoch').trim(),scan:val('scan'),cap:Number(val('cap')),workers:Number(val('workers')),computedMode:val('computedMode'),projectionMode:val('projectionMode'),poll:Number(val('poll')),links:structuredClone(links)};
}
function adapters(){return catalog.connectors.concat(catalog.connectionProfiles||[]);}
function spec(id){return adapters().find(c=>c.id===Number(id));}
function engine(side){return spec(val(side+'Version'));}
function route(){return catalog.routes.find(r=>r.src===engine('src').id&&r.dst===engine('dst').id);}
function pairRows(){
  return [{src:val('srcDb').trim(),dst:val('dstDb').trim(),epoch:val('epoch').trim()},...links];
}
function selectedConfig(){
  const cfg=config();
  if(scope!=='all'){
    const pair=pairRows()[Number(scope)];
    cfg.src.db=pair.src;cfg.dst.db=pair.dst;cfg.epoch=pair.epoch;cfg.links=[];
  }
  return cfg;
}
function validateRows(cfg){
  if(!cfg.src.db||!cfg.dst.db||cfg.links.some(r=>!r.src||!r.dst))throw Error('INCOMPLETE');
}
function catalogDialog(){
  const ref=catalog.reference, available=ref.state==='ready';
  const selectedScope=side=>spec(test[side]?.resolvedId)||engine(side);
  const src=selectedScope('src'),dst=selectedScope('dst');
  const byEngine=new Map(adapters().filter(x=>x.engineId).map(x=>[x.engineId,x]));
  const review=available&&src.referenceVersionId&&dst.referenceVersionId;
  const identity=available?
    '<div class="refInfo"><strong>'+bid('UDMSR v'+ref.version)+'</strong><span class="pill good">'+t('نسخة موثّقة','Verified snapshot')+'</span></div>'+
    '<p>'+num(ref.counts.features)+' '+t('سجل تعريف','features')+' · '+num(ref.counts.mappings)+' '+t('قاعدة ربط','mappings')+'</p>'+
    '<a target="_blank" rel="noreferrer" href="https://doi.org/'+esc(ref.doi)+'">'+bid(ref.doi)+'</a>':
    '<strong>'+t('الكتالوج المضمّن فقط','Bundled catalog only')+'</strong><p>'+
    t('بيانات UDMSR غير متاحة أو لم تجتز التحقق.','UDMSR is unavailable or did not pass validation.')+' '+bid(ref.state)+'</p>';
  modal(t('دليل محركات قواعد البيانات','Database engine directory'),
    '<section class="snapshot">'+identity+'<div class="refActions"><button id="refreshRef">'+t('تحديث المرجع','Update snapshot')+'</button>'+
    (review?'<button id="viewRules" class="primary">'+t('قواعد الزوج الحالي','Pair mappings')+'</button>':'')+'</div>'+
    '<div id="refStatus" class="small" role="status">'+(available&&!review?esc(errorText('REFERENCE_SCOPE')):'')+'</div></section>'+
    '<p>'+num(catalog.directory.length)+' '+t('محركاً','engines')+' · '+num(byEngine.size)+' '+t('محركات بموصّلات مباشرة','direct engines')+' · ODBC / DSN'+'</p>'+
    '<input id="findEngine" dir="auto" placeholder="'+t('ابحث باسم المحرك أو الشركة أو النموذج','Search by engine, organization or model')+'">'+
    '<div id="engineItems"></div><p class="small">'+t('يتطلب ODBC تعريف DSN لخادم متوافق. اختيار الاسم من الدليل لا يثبت توافق المشغّل أو توفّر المزامنة.','ODBC requires a compatible registered server DSN. A directory label does not certify the driver or enable replication.')+'</p>');
  $('refreshRef').onclick=async e=>{
    const button=e.currentTarget,status=$('refStatus');
    button.disabled=true;status.textContent=t('جارٍ التنزيل والتحقق…','Downloading and verifying…');
    try{
      catalog=await api('reference-update');
      profiles();
      if(button.isConnected&&$('modal').open)catalogDialog();
      notify(t('تم التحقق من نسخة UDMSR','UDMSR snapshot verified'));
    }catch(err){status.textContent=errorText(err.message);}
    finally{button.disabled=false;}
  };
  if(review)$('viewRules').onclick=async e=>{
    const button=e.currentTarget, status=$('refStatus');
    button.disabled=true;
    try{
      const result=await api('reference-rules',{src:src.id,dst:dst.id});
      if(!button.isConnected||!$('modal').open)return;
      if(result.reference.sha256!==ref.sha256){status.textContent=t('تغيّر المرجع، أعد تحميل الصفحة.','Reference changed. Reload the page.');return;}
      mappingsDialog(src,dst,result.rules);
    }catch(err){status.textContent=errorText(err.message);}
    finally{button.disabled=false;}
  };
  const draw=()=>{
    const search=val('findEngine').toLowerCase().trim();
    const list=catalog.directory.filter(x=>[x.name,x.model,x.dialect,x.organizations].join(' ').toLowerCase().includes(search));
    list.sort((a,b)=>Number(byEngine.has(b.id))-Number(byEngine.has(a.id)));
    $('engineItems').innerHTML=list.map(row=>{
      const adapter=byEngine.get(row.id);
      const status=!adapter?t('مرجع · يتطلب DSN','Reference · DSN required'):
        adapter.installed===false?t('المشغّل غير مثبّت','Driver missing'):
        adapter.connectionOnly?t('نقل عام','Keyed transfer'):t('موصّل','Connector');
      return '<div class="entry"><div><strong>'+bid(row.name)+'</strong> '+bid(row.versions||'')+
        '<div class="muted small">'+esc(row.model||'—')+(row.types?' · '+row.types+' '+t('نوع بيانات','data types'):'')+'</div>'+
        (row.organizations?'<div class="muted small">'+esc(row.organizations)+'</div>':'')+'</div>'+
        '<div class="engineActions"><span class="pill '+(adapter&&adapter.installed!==false?'good':'')+'">'+status+'</span>'+
        '<div><button type="button" data-engine="'+Number(row.id)+'" data-side="src">'+t('مصدر','Source')+'</button>'+
        '<button type="button" data-engine="'+Number(row.id)+'" data-side="dst">'+t('وجهة','Target')+'</button></div></div></div>';
    }).join('')||'<p>'+t('لا توجد نتائج','No results')+'</p>';
  };
  $('engineItems').onclick=e=>{
    const btn=e.target.closest('button[data-engine]');
    if(!btn)return;
    const id=Number(btn.dataset.engine),side=btn.dataset.side;
    const adapter=adapters().find(x=>x.engineId===id);
    const selection=$(side+'Engine');
    selection.value=adapter?.driver||'odbc';
    close();selection.onchange(null,adapter?null:id);
    $(side+(adapter?'Host':'Db')).focus();
  };
  $('findEngine').oninput=draw;draw();$('findEngine').focus();
}
function mappingsDialog(src,dst,rules){
  modal(t('الربط الدلالي للأنواع','Type mapping review'),
    '<div class="refInfo">'+bid(src.name+' '+src.label+' → '+dst.name+' '+dst.label)+
    '<button class="bare" id="backToCatalog">'+t('الدليل','Directory')+'</button></div>'+
    '<p>'+bid('UDMSR v'+catalog.reference.version)+' · '+t('للمراجعة فقط. لا تُنفّذ الشروط تلقائياً.','Advisory only. Conditions are not executed.')+'</p>'+
    '<input id="ruleFilter" dir="auto" placeholder="'+t('ابحث عن نوع أو مخاطرة','Filter by type or risk')+'">'+
    '<div id="ruleCount" class="muted small" role="status"></div><div id="ruleItems"></div>');
  $('backToCatalog').onclick=catalogDialog;
  function draw(){
    const q=val('ruleFilter').trim().toLowerCase();
    const matches=rules.filter(r=>[r.src_name,r.dst_name,r.risk].join(' ').toLowerCase().includes(q));
    $('ruleCount').textContent=num(matches.length)+t(' من ',' of ')+num(rules.length);
    $('ruleItems').innerHTML=matches.map(r=>{
      const details=[[t('الشرط','Condition'),r.condition_text],[t('التحويل','Strategy'),r.strategy],
        [t('الخسارة المحتملة','Possible loss'),r.potential_loss],[t('البديل','Alternative'),r.alternative],
        [t('عند الإخفاق','On failure'),r.on_failure],[t('الدليل','Evidence'),[r.basis,r.grade,r.testing].join(' · ')],
        [t('المصدر','Source'),r.locator]];
      return '<details class="rule"><summary>'+bid('#'+r.id+'  '+r.src_name+' → '+r.dst_name)+
        '<span>'+esc(r.risk)+'</span></summary>'+details.map(([k,v])=>'<p><strong>'+k+'</strong><br>'+bid(v||'—')+'</p>').join('')+'</details>';
    }).join('')||'<p>'+t('لا توجد قاعدة مطابقة لهذين الإصدارين.','No matching rule for these exact versions.')+'</p>';
    $('ruleItems').querySelectorAll('details').forEach(row=>{
      row.ontoggle=()=>{if(row.open)row.scrollIntoView({block:'start'});};
    });
  }
  $('ruleFilter').oninput=draw;draw();$('ruleFilter').focus();
}
function updateMode(side){
  const mode=val(side+'Mode'),win=['windows','file','dsn'].includes(mode);
  $(side+'User').disabled=win;$(side+'Pass').disabled=win;$(side+'Eye').disabled=win;
  $(side+'User').placeholder=mode==='dsn'?t('إعدادات DSN','From DSN'):win?t('حساب Windows الحالي','Current Windows user'):'';
  $(side+'Pass').placeholder=win?'—':t('أدخل كلمة المرور','Enter password');
  $(side+'Port').disabled=['windows','local','file'].includes(mode);
  $('caSection').hidden=!keys.some(k=>$(k+'Mode')&&val(k+'Mode')==='tls');
  const local=mode==='loopback',dsn=mode.startsWith('dsn');
  $(side+'Security').innerHTML=icon(local||dsn?'db':'lock')+({
    loopback:t('محلي · دون TLS','Loopback · no TLS'),tcps:'TCPS',verify:'TLS · verify-full',
    dsn:t('وفق إعدادات DSN','DSN settings'),dsnlogin:t('وفق إعدادات DSN','DSN settings'),file:t('ملف محلي','Local file'),pin:t('شهادة محلية مثبّتة','Pinned certificate'),windows:t('ذاكرة مشتركة مشفّرة','Encrypted shared memory'),local:t('ذاكرة مشتركة مشفّرة','Encrypted shared memory'),tcp:t('اتصال TLS موثّق','Verified TLS'),tls:t('اتصال TLS موثّق','Verified TLS')})[mode];
}
function renderTest(side){
  const item=test[side]||{};
  $(side+'Pill').innerHTML=pill(item.state||'idle');
  $(side+'Pill').className='testState';
  const msg=$(side+'Result');
  msg.hidden=!item.error;msg.textContent=item.error?errorText(item.error):'';
  if(item.state==='good')$(side+'Security').innerHTML=icon('shield')+bid(item.version);
  else updateMode(side);
}
function card(side,cfg,secret){
  const source=side==='src';
  const c=spec(cfg.versionId);
  if(!c)throw Error('VERSION');
  const file=c.driver==='sqlite',hide=file?' hidden':'',odbc=c.driver==='odbc',oracle=c.driver==='oracle';
  const declared=odbc&&catalog.directory.find(row=>row.id===cfg.declaredEngine);
  const dbLabel=odbc?t('اسم مصدر البيانات (DSN)','Registered DSN'):oracle?t('اسم خدمة Oracle','Oracle service name'):file?t('ملف القاعدة','Database file'):t('قاعدة البيانات','Database');
  let help='';
  if(oracle)help=t('أدخل اسم الخدمة مثل FREEPDB1. يتحقّق الاختبار من الخدمة الحالية فقط.','Enter a service such as FREEPDB1. Test checks that service only.');
  if(c.driver==='postgresql')help=t('اترك اسم القاعدة فارغاً للجلب عبر postgres، أو أدخل قاعدة متاحة لحسابك.','Browse uses postgres when blank, or the database you enter.');
  if(odbc)help=(declared?bid(declared.name)+' · ':'')+t('اختر DSN لخادم مسجّل محلياً. يحدّد المشغّل التشفير. اسم الدليل وصفي فقط.','Select a registered server DSN. Its driver controls TLS. The catalog label is descriptive only.');
  if(c.installed===false)help=bid(c.module)+' · '+esc(errorText('ADAPTER_MISSING'));
  const captions={loopback:t('كلمة مرور · محلي فقط (دون TLS)','Password · Loopback only (no TLS)'),
     tcps:t('كلمة مرور · شهادة TCPS موثوقة','Password · Verified TCPS'),
     verify:t('كلمة مرور · تحقق كامل من TLS','Password · TLS verify-full'),
     dsn:t('مصادقة المشغّل · DSN','Driver authentication · DSN'),
     dsnlogin:t('اسم مستخدم وكلمة مرور · DSN','Username and password · DSN'),windows:t('Windows · اتصال محلي','Windows · Local connection'),local:t('SQL Server · اتصال محلي','SQL Server · Local connection'),tcp:t('SQL Server · شبكة TCP مشفّرة','SQL Server · TCP with TLS'),
     pin:t('كلمة مرور · شهادة محلية مثبّتة','Password · Pinned local certificate'),tls:t('كلمة مرور · شهادة TLS موثوقة','Password · Trusted TLS certificate'),file:'SQLite'};
  const modes=Object.fromEntries(c.modes.map(m=>[m,captions[m]]));
  const engines=Object.fromEntries(adapters().map(v=>[v.driver,v.name]));
  const versions=adapters().filter(v=>v.driver===c.driver);
  const engineLabel=source?t('نوع المصدر','Source engine'):t('نوع الوجهة','Target engine');
  $(side).innerHTML='<div class="cardtop">'+art(side,'card')+
    label(engineLabel,combo(side+'Engine',engines),'engineType')+
    label(t('الإصدار','Version'),'<select id="'+side+'Version">'+versions.map(v=>option(v.id,v.label==='Auto'?t('تلقائي','Auto'):v.label)).join('')+'</select>','versionType')+'</div>'+
    '<div class="formGrid"><div class="row"'+(odbc?' hidden':hide)+'>'+label(t('المضيف','Host'),input(side+'Host','text','maxlength="253"'))+label(t('المنفذ','Port'),input(side+'Port','number','min="1" max="65535"'),'port')+'</div>'+
    '<div'+hide+'>'+label(t('طريقة المصادقة','Authentication'),combo(side+'Mode',modes))+'</div>'+
    '<div class="row auth"'+hide+'>'+label(t('اسم المستخدم','Username'),input(side+'User'))+
    '<div class="field"><label for="'+side+'Pass"><span>'+t('كلمة المرور','Password')+'</span></label><div class="inputIcon">'+input(side+'Pass','password','maxlength="1024"')+iconButton(side+'Eye','eye',t('إظهار كلمة المرور','Show password'))+'</div></div></div>'+
    (file?'<div class="fileInfo">'+icon('db')+'<div><strong>databases/</strong><p>'+t('اختر ملفات SQLite من مجلد المشروع. يتطلب النقل ملفات المصدر والوجهة المهيّأة بسجل HeteroSync.','Select SQLite files in the project folder. Replication requires a prepared HeteroSync journal pair.')+'</p></div></div>':'')+
    (help?'<div class="adapterHelp small">'+help+'</div>':'')+
    '<div class="field"><label for="'+side+'Db"><span>'+dbLabel+'</span></label><div class="dbField">'+input(side+'Db','text','placeholder="'+t('اكتب الاسم أو اختر من القائمة','Type a name or browse')+'"')+
    '<button id="'+side+'List"'+(oracle?' hidden':'')+'>'+icon('db')+t('جلب القواعد','Browse')+'</button></div></div></div>'+
    (!source&&!oracle&&!odbc?'<div class="provision"><div class="buttons">'+button('serverTest','settings',file?t('فحص المجلد','Check folder'):t('اختبار الخادم','Test server'))+
      '<button type="button" id="createDb" disabled>'+icon('plus')+t('إنشاء قاعدة بيانات','Create database')+'</button></div><small id="serverState" role="status">'+
      t('لا يتطلب الاختبار اختيار قاعدة موجودة.','No existing database selection required.')+'</small></div>':'')+
    '<div class="result" id="'+side+'Result" role="alert" hidden></div><div class="cardfoot"><button id="'+side+'Test" class="test">'+icon('settings')+t('اختبار الاتصال','Test connection')+'</button><div id="'+side+'Pill"></div><div class="hint" id="'+side+'Security"></div></div>';
  $(side+'Engine').value=c.driver;$(side+'Version').value=c.id;
  if(declared)$(side+'Engine').dataset.declared=declared.id;
  if(oracle)$(side+'Db').placeholder='FREEPDB1';
  for(const key of ['Host','Port','User','Mode','Db'])$(side+key).value=cfg[key.toLowerCase()];
  $(side+'Pass').value=secret||'';
  function changeType(next,declaredEngine=null){
    const same=c.driver===next.driver&&(!odbc||declaredEngine===(cfg.declaredEngine||null));
    const base=next.driver==='sqlserver'?defaults.src:defaults.dst;
    const replacement={host:next.driver==='sqlite'?'databases/':next.driver==='odbc'?'':base.host,
       port:next.port,mode:next.modes[0],user:'',db:next.driver==='oracle'?'FREEPDB1':'',versionId:next.id,declaredEngine};
    if(same){
      Object.assign(replacement,{host:val(side+'Host'),port:Number(val(side+'Port')),user:val(side+'User'),db:val(side+'Db')});
      if(next.modes.includes(val(side+'Mode')))replacement.mode=val(side+'Mode');
    }
    if(!same)links.forEach(r=>r[side]='');
    ca='';$('caFile').value='';$('caHint').textContent='';
    test[side]=null;scope='all';
    card(side,replacement,'');invalidate(side);renderMapping();
  }
  $(side+'Engine').onchange=(_,id)=>changeType(adapters().find(x=>x.driver===val(side+'Engine')),id);
  $(side+'Version').onchange=()=>changeType(engine(side));
  $(side+'Eye').onclick=()=>{
    const p=$(side+'Pass'),show=p.type==='password';
    p.type=show?'text':'password';
    const btn=$(side+'Eye');
    btn.innerHTML=icon(show?'eyeOff':'eye');
    btn.title=show?t('إخفاء كلمة المرور','Hide password'):t('إظهار كلمة المرور','Show password');
    btn.setAttribute('aria-label',btn.title);
  };
  $(side+'Mode').onchange=()=>{
    $(side+'Pass').value='';ca='';$('caFile').value='';$('caHint').textContent='';
    if(['windows','dsn'].includes(val(side+'Mode')))$(side+'User').value='';
    updateMode(side); invalidate(side);renderMapping();
  };
  for(const field of ['Host','Port','User',...(odbc?['Db']:[])])$(side+field).addEventListener('input',()=>{
    $(side+'Pass').value='';
    ca='';$('caFile').value='';$('caHint').textContent='';
  });
  if(!source&&$('serverTest'))setupProvision();
  $(side+'Test').onclick=()=>probe(side,false);
  $(side+'List').onclick=()=>probe(side,true);
  updateMode(side);renderTest(side);
}

function setupProvision(){
  let token=null;
  const serverButton=$('serverTest');
  const invalidateServer=()=>{
    if(!serverButton.isConnected)return;
    token=null;$('createDb').disabled=true;$('serverState').textContent=t('اختبر الخادم أولًا.','Test the server first.');
  };
  const payload=()=>({side:'dst',endpoint:{...endpoint('dst'),db:''},
    secrets:{dst:val('dstPass'),ca:val('dstMode')==='tls'?ca:''}});
  for(const field of ['dstUser','dstPass','dstMode','dstHost','dstPort']){
    $(field).addEventListener('input',invalidateServer);
  }
  $('caFile').addEventListener('change',invalidateServer);
  $('serverTest').onclick=()=>guarded('serverTest',async()=>{
    invalidateServer();
    const result=await api('server-test',payload());
    token=result.ticket;
    $('createDb').disabled=false;
    $('serverState').textContent=t('نجح الفحص · صلاحية الإذن 3 دقائق · ','Test passed · Valid for 3 min · ')+result.version;
    setTimeout(()=>{if(token===result.ticket&&$('createDb'))invalidateServer();},180000);
  });
  $('createDb').onclick=()=>{
    const host=engine('dst').driver==='sqlite'?'databases/':val('dstHost')+':'+val('dstPort');
    confirmDialog(t('إنشاء قاعدة وجهة','Create target database'),
      '<p>'+bid(engine('dst').name+' · '+host)+'</p>'+
      '<p>'+t('ينفّذ الأمر فورًا ولا يستبدل قاعدة موجودة. يتطلب صلاحية الإنشاء.','Executes immediately. Requires create privileges. Existing databases are not replaced.')+'</p>'+
      label(t('اسم القاعدة الجديدة','New database name'),input('dbNew','text','maxlength="70"'))+
      label(t('أعد كتابة الاسم للتأكيد','Retype to confirm'),input('dbConfirm')),
      t('تنفيذ الإنشاء','Create database'),async()=>{
        const data={...payload(),ticket:token,database:val('dbNew'),confirmName:val('dbConfirm')};
        invalidateServer();
        await guarded('serverTest',async()=>{
          const result=await api('create-database',data);
          $('dstDb').value=result.database;
          $('dstDb').dispatchEvent(new Event('input',{bubbles:true}));
          $('serverState').textContent=t('أُنشئت القاعدة. اختبر الاتصال بها.','Created. Test the new database connection.');
          notify(t('تم إنشاء القاعدة','Database created'));
        });
      });
    const validate=()=>{$('confirm').disabled=!token||!val('dbNew').trim()||val('dbNew')!==val('dbConfirm');};
    $('dbNew').oninput=validate;$('dbConfirm').oninput=validate;validate();$('dbNew').focus();
  };
}

function coverageRows(a){
  const ratio=(n,d)=>num(n)+' / '+num(d)+(d?' · '+(100*n/d).toFixed(2)+'%':'');
  return [[t('الجداول المتحقّق منها','Verified tables'),ratio(a.completed,a.tables)],
    [t('الأعمدة','Columns'),ratio(a.verifiedColumns,a.columns)],
    [t('صفوف المصدر المتحقّق منها','Source row coverage'),ratio(a.verifiedRows,a.rows)],
    [t('أعمدة مختارة بقواعد UDMSR','Selected columns with UDMSR rules'),ratio(a.matchedColumns,a.selectedColumns)],
    [t('قواعد مميزة','Distinct rules'),num(a.rules)],
    [t('مفاتيح أجنبية','Foreign keys'),ratio(a.foreignKeysApplied,a.foreignKeys)],
    [t('فهارس ثانوية','Secondary indexes'),ratio(a.indexesApplied,a.indexes)],
    [t('صفوف إضافية في الوجهة','Extra target rows'),num(a.extraRows)]];
}
function coveragePanel(j){
  const a=j?.coverage;
  if(!a)return '';
  return '<article class="panel block"><div class="line"><h2>'+t('تدقيق التغطية','Coverage audit')+'</h2>'+
    '<span>'+t('قرّاء نشطون / الحد','Active readers / limit')+' '+num(j.activeWorkers)+' / '+num(j.workers)+'</span></div>'+
    '<div class="auditGrid">'+coverageRows(a).map(([k,v])=>'<div><span class="small">'+k+'</span><strong>'+bid(v)+'</strong></div>').join('')+'</div>'+
    '<p>'+t('المستبعد: ','Excluded: ')+num(a.tables-a.selected)+' · '+t('بلا مفتاح: ','Keyless: ')+num(a.keyless)+' · '+
    t('نقاط الاستئناف: ','Checkpoints: ')+num(j.checkpointIds?.length||0)+' · '+t('مستأنفة: ','Resumed: ')+num(j.resumed||0)+'</p>'+
    Object.entries(a.excluded).map(([k,v])=>'<p class="small">'+esc(k==='notSelected'?t('لم تُحدّد','Not selected'):errorText(k))+' · '+num(v)+'</p>').join('')+
    (!a.structureKnown?'<p>'+t('تغطية علاقات ODBC غير مؤكدة.','ODBC relationship coverage is unknown.')+'</p>':'')+
    (!j.published?'<p>'+t('الأرقام مؤقتة باستثناء نقاط الاستئناف المعتمدة.','Counts are provisional except for committed checkpoints.')+'</p>':'')+'</article>';
}

function invalidate(side){
  inspection=null;lastJob=null;dirty=true;
  if(side){test[side]=null;renderTest(side);}
  notice();
}
function setPairs(rows){
  if(rows.length>32){notice(errorText('PAIR_LIMIT'));return;}
  const first=rows.shift()||{src:'',dst:'',epoch:crypto.randomUUID()};
  for(const side of keys){
    if(engine(side).driver==='odbc'&&val(side+'Db')!==first[side])$(side+'Pass').value='';
    $(side+'Db').value=first[side];
  }
  $('epoch').value=first.epoch;
  scope='all';links=rows;
  for(const side of keys)invalidate(side);
  renderMapping();
}
function scopeOptions(){
  const items=pairRows();
  $('scope').innerHTML=option('all',t('كل الأزواج','All pairs')+' ('+items.length+')')+
    items.map((r,i)=>option(i,(i+1)+' · '+r.src+' → '+r.dst)).join('');
  $('scope').value=scope;
}
function renderMapping(){
  const path=route(),local=path?.adapter==='journal';
  const label=t('أزواج قواعد البيانات','Database pairs');
  const el=$('mapping');
  el.innerHTML='<div class="line"><div><strong>'+label+'</strong> <b class="count">'+(1+links.length)+'</b>'+
    '<p class="small">'+t('اختر عدة قواعد من «جلب القواعد» أو أضف زوجاً يدوياً.','Select multiple databases via Browse or add a pair manually.')+'</p></div>'+
    '<div class="buttons"><select id="scope" aria-label="'+t('نطاق التشغيل','Run scope')+'" '+(!links.length?'hidden':'')+'></select>'+
    button('addPair','plus',t('إضافة زوج','Add pair'))+'</div></div>'+
    (links.length?'<div class="pairLabels"><span></span><span>'+t('المصدر','Source')+'</span><span></span><span>'+t('الوجهة','Destination')+'</span></div>'+
      pairRows().map((r,i)=>'<div class="mappingRow"><b>'+String(i+1).padStart(2,'0')+'</b>'+
      input('pairSrc'+i,'text','aria-label="SQL '+(i+1)+' · '+t('المصدر','Source')+'"')+icon('arrow','direction')+
      input('pairDst'+i,'text','aria-label="SQL '+(i+1)+' · '+t('الوجهة','Target')+'"')+
      '<div class="pairActions">'+(i?iconButton('up'+i,'refresh',t('تبديل الوجهة مع الصف السابق','Swap targets with previous row')):'')+
      (path&&!local?iconButton('epoch'+i,'tune',t('معرّف التدفق','Stream ID')):'')+
      iconButton('del'+i,'x',t('حذف الزوج','Remove pair'))+'</div></div>').join('')+
      '<p class="muted small">'+(path?t('طابق الأسماء في كل صف قبل التشغيل. يجري تنفيذ الأزواج بالتتابع مع نقطة استئناف مستقلة لكل وجهة.','Check the names on each row. Pairs run sequentially with independent checkpoints.'):t('اختبر كل طرف للتحقق من جميع الأسماء المُدخلة.','Test each side to verify all listed names.'))+'</p>':'')+
    '<div class="adapterHelp small">'+(!path?esc(errorText('NO_ROUTE')):t('المزامنة المستمرة: اختر فحص ومتابعة، ثم مزامنة مستمرة للزوج المهيأ بسجل SQLite أو CDC بعد التهيئة. النقل العام مستقل.','Continuous sync: Inspect & continue, then Continuous sync on an initialized SQLite journal or CDC pair. Universal transfer is separate.'))+'</div>';
  $('scan').closest('label').hidden=local;$('epoch').closest('label').hidden=local;
  $('workerOptions').hidden=defaults.workers==null;
  $('workerOptions').querySelector('small').textContent=t('في النقل العام: قرّاء متوازون للمفتاح الصحيح المفرد بدءًا من 10,000 صف، وكاتب واحد. حد الدفعة 250.','Universal transfer: parallel readers for a single integer key from 10,000 rows, one writer. Maximum batch: 250.');
  $('computedOptions').hidden=!path||local||defaults.computedMode==null;
  $('advancedFields').querySelector('p').hidden=local||!path;
  $('poll').closest('label').hidden=!path;
  if(!path){
    $('scan').closest('label').hidden=true;
    $('epoch').closest('label').hidden=true;
  }
  $('advanced').querySelector('summary small').textContent=local?t('سجل SQLite، حد الدفعة، فترة المتابعة','SQLite journal, batch limit and polling'):t('التقاط التغييرات، حجم الدفعة، فترة المتابعة','Change capture, batch limit and polling');
  $('inspect').disabled=!path;
  $('inspect').hidden=!path;
  $('advanced').hidden=false;
  if(!path)$('advanced').querySelector('summary small').textContent=t('حد دفعة النقل العام: حتى 250 صفًا','Universal batches: up to 250 rows');
  $('addPair').disabled=links.length>=31;
  $('addPair').onclick=()=>{
    setPairs([...pairRows(),{src:'',dst:'',epoch:crypto.randomUUID()}]);
    $('pairSrc'+links.length).focus();
  };
  scopeOptions();
  $('scope').hidden=!links.length;
  $('universalPlan').className=path?'':'primary';
  $('universalPlan').innerHTML=icon('layers')+t('معاينة النقل العام','Universal preview');
  $('scope').onchange=()=>{scope=val('scope');inspection=null;lastJob=null;};
  if(!links.length)return;
  pairRows().forEach((r,i)=>{
    for(const side of keys){
      const box=$('pair'+(side==='src'?'Src':'Dst')+i);
      box.value=r[side];
      box.oninput=e=>{
        e.stopPropagation();
        if(i)links[i-1][side]=box.value.trim();
        else{
          if(engine(side).driver==='odbc')$(side+'Pass').value='';
          $(side+'Db').value=box.value;
        }
        invalidate(side);scopeOptions();
      };
    }
    if(i)$('up'+i).onclick=()=>{
      const rows=pairRows();
      [rows[i-1].dst,rows[i].dst]=[rows[i].dst,rows[i-1].dst];
      setPairs(rows);
    };
    $('del'+i).onclick=()=>setPairs(pairRows().filter((_,n)=>n!==i));
    if($('epoch'+i))$('epoch'+i).onclick=()=>{
      const row=pairRows()[i];
      modal(t('معرّف تدفق الزوج ','Pair stream ID ')+(i+1),input('linkEpoch')+'<div class="buttons"><button id="applyEpoch" class="primary">'+t('تطبيق','Apply')+'</button></div>');
      $('linkEpoch').value=row.epoch;
      $('applyEpoch').onclick=()=>{
        if(!val('linkEpoch').trim())return;
        if(i)links[i-1].epoch=val('linkEpoch').trim();else $('epoch').value=val('linkEpoch').trim();
        invalidate();close();
      };
    };
  });
}
function renderSettings(cfg,secret={}){
  links=structuredClone(cfg.links||[]);
  $('advanced').querySelector('summary').innerHTML=icon('tune')+t('إعدادات متقدمة','Advanced settings')+'<small>'+t('التقاط التغييرات، حجم الدفعة، فترة المتابعة','Change capture, batch limit and polling')+'</small>'+icon('down');
  $('advancedFields').innerHTML=label(t('التقاط التغييرات CDC','CDC capture'),combo('scan',{manual:t('مسح يدوي لكل دورة','Manual scan each cycle'),agent:'SQL Server Agent'}))+
    label(t('حد الدفعة','Batch limit'),input('cap','number','min="1" max="100000"'))+
    label(t('فترة المتابعة (ثانية)','Poll interval (seconds)'),input('poll','number','min="1" max="3600"'))+
    '<div id="workerOptions" class="wide">'+label(t('عمّال النسخ والمقارنة','Copy & comparison workers'),
      combo('workers',Object.fromEntries(Array.from({length:8},(_,i)=>[i+1,i?String(i+1):t('1 · تسلسلي','1 · Sequential')]))))+
    '<small>'+t('لكل عامل اتصال مستقل بكل طرف. تُقسّم الجداول الكبيرة ذات المفتاح الصحيح المفرد تلقائيًا. حد الدفعة الفعلي 1,000 صف كحد أقصى.','Each worker has its own connection to each server. Large single-integer-key tables split automatically. Maximum 1,000 rows per batch.')+'</small></div>'+
    '<div id="computedOptions" class="wide">'+
    label(t('حساب الأعمدة أثناء النقل','Computed columns during transfer'),
      combo('projectionMode',{adaptive:t('تلقائي · حساب جماعي بعد مطابقة عيّنة','Adaptive · optimize after sample match'),native:t('الدوال الأصلية فقط','Native functions only')}))+
    '<small>'+t('ندعم الأرصدة التراكمية والتجميع المسبق للمتوسطات والأعداد الشرطية المتوافقة. فحص العيّنة لا يغني عن إعادة قراءة المصدر للتحقق الكامل.','Supports compatible running balances, averages and conditional counts. Sampling is not a full native comparison.')+'</small>'+
    label(t('التحقق من القيم المحسوبة','Computed value verification'),
      combo('computedMode',{snapshot:t('بصمة القيم المقروءة','Captured values'),fresh:t('إعادة قراءة المصدر','Fresh source read')}))+
    '<small>'+t('بصمة القيم تقارن الوجهة بما قرأناه من المصدر أثناء النقل دون إعادة الحساب. اختر إعادة القراءة للتحقق من المصدر مرة أخرى. المقارنة المستقلة تقرأ الطرفين دائمًا.','Captured values check the destination against the source read during transfer. Fresh read evaluates the source again. Standalone comparison always rereads both sides.')+'</small></div>'+
    label(t('معرّف تدفق المزامنة','Stream epoch'),input('epoch'),'wide')+
    '<p class="wide">'+t('احتفظ بمعرّف التدفق عند الاستئناف. يتطلب المسح اليدوي صلاحية تشغيل sys.sp_cdc_scan وتوقف مهمة الالتقاط التلقائي.','Keep the same epoch when resuming. Manual scanning requires sys.sp_cdc_scan permission and no active capture job.')+'</p>'+
    '<div id="caSection" class="wide" hidden>'+label(t('شهادة CA إضافية لـ MySQL (اختيارية، PEM)','Additional MySQL CA (optional PEM)'),'<input type="file" id="caFile" accept=".pem,.crt">')+'<small id="caHint"></small></div>';
  for(const id of ['epoch','scan','cap','poll'])$(id).value=cfg[id];
  $('workers').value=cfg.workers??defaults.workers??1;
  $('computedMode').value=cfg.computedMode??defaults.computedMode??'fresh';
  $('projectionMode').value=cfg.projectionMode??defaults.projectionMode??'native';
  $('caHint').textContent=ca?t('شهادة محمّلة في الذاكرة','Certificate loaded in memory'):'';
  $('caFile').onchange=async()=>{
    invalidate('dst');ca='';$('caHint').textContent='';
    const f=$('caFile').files[0];if(!f)return;
    if(f.size>65000){notice(errorText('CERT'));return;}
    const pem=await f.text();
    if(!pem.includes('BEGIN CERTIFICATE')||pem.includes('PRIVATE KEY')){notice(errorText('CERT'));return;}
    ca=pem;$('caHint').textContent=t('الشهادة لهذه الجلسة فقط','Certificate for this session only');
  };
  $('bridge').innerHTML=icon('arrow','direction');
  keys.forEach(side=>card(side,cfg[side],secret[side]));
  $('privacy').innerHTML=icon('shield')+t('تُحفظ إعدادات الاتصال دون كلمات المرور.','Profiles are saved without passwords.');
  $('save').innerHTML=icon('save')+t('حفظ الإعدادات','Save profile');
  $('inspect').innerHTML=t('فحص ومتابعة','Inspect & continue')+icon('arrow','direction');
  renderMapping();
  $('settings').oninput=e=>{
    if(e.target.id==='scope'||e.target.id.endsWith('Engine')||e.target.id.endsWith('Version'))return;
    if(links.length&&e.target.id.endsWith('Db')){
      $(e.target.id==='srcDb'?'pairSrc0':'pairDst0').value=e.target.value;scopeOptions();
    }
    const side=keys.find(k=>e.target.id.startsWith(k));
    if(e.target.id.endsWith('Pass')){inspection=null;lastJob=null;test[side]=null;renderTest(side);notice();}
    else invalidate(side);
  };
}
function profiles(){
  $('profiles').innerHTML='<button id="catalogButton" class="bare">'+icon('db')+'<span>'+t('الكتالوج','Catalog')+' <bdi>v'+esc(catalog.revision)+'</bdi></span></button><div class="profileBox">'+icon('layers')+'<select id="profile" aria-label="'+t('إعداد الاتصال','Connection profile')+'">'+
    Object.entries(saved).map(([k,v])=>option(k,v.name)).join('')+
    (selected?'':option('',settings.name))+'</select></div>'+
    iconButton('editProfile','edit',t('تعديل الإعداد','Edit profile'))+
    iconButton('newProfile','plus',t('إعداد جديد','New profile'));
  const ref=catalog.reference;
  $('catalogButton').querySelector('bdi').textContent=ref.state==='ready'?'UDMSR':'v'+catalog.revision;
  $('catalogButton').onclick=catalogDialog;
  $('profile').value=selected;
  if(settings.name)$('profile').selectedOptions[0].textContent=settings.name;
  $('profile').onchange=()=>{
    const key=val('profile');$('profile').value=selected;
    guardChange(()=>choose(key));
  };
  $('editProfile').onclick=()=>profileModal(false);
  $('newProfile').onclick=()=>guardChange(()=>profileModal(true));
}
function guardChange(fn){
  if(!dirty)return fn();
  confirmDialog(t('تجاهل التعديلات؟','Discard edits?'),'<p>'+t('لم تحفظ التغييرات في الإعداد الحالي.','This profile has unsaved changes.')+'</p>',t('تجاهل','Discard'),fn);
}
function choose(k,draft=null){
  scope='all';runConfig=null;
  selected=k;settings=structuredClone(draft||saved[k]);inspection=null;lastJob=null;test={};ca='';dirty=!k;
  if(k)localStorage.setItem('hs-profile',k);
  renderSettings(settings);
  navigate('settings');
}
function profileModal(create){
  const title=create?t('إعداد اتصال جديد','New connection profile'):t('تعديل الإعداد','Edit profile');
  const remove=!create && selected && Object.keys(saved).length>1;
  modal(title,label(t('اسم الإعداد','Profile name'),'<input id="profileName" maxlength="64" dir="auto">')+
    (create?label(t('قالب الاتصال','Connection preset'),combo('preset',{
      default:'SQL Server → MySQL',lab:'Oracle 23ai Free → PostgreSQL 16 (Docker)',
      transfer:t('مختبر نقل مستقل · SQLite → PostgreSQL','Transfer lab · SQLite → PostgreSQL')
    }))+ '<p>'+t('سيُنشأ إعداد مستقل بمعرّف تدفق جديد. لاستئناف نقل سابق، أدخل معرّفه في الإعدادات المتقدمة.','New profiles get a new epoch. To resume a previous stream, supply its epoch in Advanced settings.')+'</p>':'')+
    '<div class="buttons">'+(remove?'<button class="danger" id="delProfile">'+icon('clear')+t('حذف الإعداد','Delete profile')+'</button>':'')+
    '<button id="nameSave" class="primary">'+t('متابعة','Continue')+'</button></div>');
  $('profileName').value=create?'':settings.name;$('profileName').focus();
  if(create)$('preset').onchange=()=>{
    if(!val('profileName')&&val('preset')==='transfer')$('profileName').value='Universal · Lab';
    if(!val('profileName')&&val('preset')==='lab')$('profileName').value='Oracle · PostgreSQL Lab';
  };
  $('profileName').onkeydown=e=>{if(e.key==='Enter')$('nameSave').click();};
  $('nameSave').onclick=()=>{
    const name=val('profileName').trim();if(!name){$('profileName').focus();return;}
    close();
    if(create){
      const draft=structuredClone(defaults);draft.name=name;
      draft.epoch=crypto.randomUUID();draft.src.db='';draft.dst.db='';draft.dst.user='';
      if(val('preset')==='lab'){
        draft.src={versionId:-123,host:'localhost',port:1521,user:'',mode:'loopback',db:'FREEPDB1'};
        draft.dst={versionId:-216,host:'localhost',port:55432,user:'hs_reader',mode:'loopback',db:'hs_lab'};
      }
      if(val('preset')==='transfer'){
        draft.src={versionId:4,host:'databases/',port:null,user:'',mode:'file',db:''};
        draft.dst={versionId:-216,host:'localhost',port:55433,user:'hs_writer',mode:'loopback',db:'hs_transfer'};
      }
      choose('',draft);
    }else{settings.name=name;dirty=true;inspection=null;profiles();$('profile').selectedOptions[0].textContent=name;notify(t('اضغط حفظ الإعدادات للتثبيت','Save the profile to apply your edit'));}
  };
  if(remove)$('delProfile').onclick=()=>confirmDialog(t('حذف الإعداد؟','Delete the profile?'),'<p>'+t('سيُحذف الإعداد المحلي فقط. لن تُحذف أي قاعدة بيانات.','Only this local profile will be removed. No database will be deleted.')+'</p>',t('حذف','Delete'),async()=>{
    await guarded('delProfile',async()=>{await api('remove',{id:selected});delete saved[selected];choose(Object.keys(saved)[0]);});
  },{danger:true});
}
function renderHeader(){
  $('toast').hidden=true;
  document.documentElement.lang=lang;document.documentElement.dir=t('rtl','ltr');
  const titles=[t('إعدادات الاتصال','Connection settings'),t('إدارة المزامنة','Sync management'),t('سجل العمليات','Activity log')];
  $('nav').innerHTML=views.map((v,i)=>'<button id="tab-'+v+'" '+(page===v?'class="selected" aria-current="page"':'')+'>'+icon(v)+titles[i]+(v==='manage'&&active?'<small></small>':'')+'</button>').join('');
  views.forEach(v=>$('tab-'+v).onclick=()=>navigate(v));
  $('title').textContent=titles[views.indexOf(page)];document.title=$('title').textContent+' · HeteroSync';
  $('subtitle').textContent=({
    settings:t('اختر نوع القاعدة والإصدار، ثم أدخل بيانات الاتصال واربط كل مصدر بوجهته.','Select engines and versions, enter credentials and pair the databases.'),
    manage:t('تابع نقل التغييرات لكل زوج وتحقّق من تطابق الصفوف.','Monitor changes for each database pair and check row parity.'),
    history:t('آخر 100 عملية من هذه الواجهة على الجهاز الحالي.','The last 100 console jobs on this machine.')
  })[page];
  $('language').innerHTML=icon('globe')+t('English','العربية');
  $('help').innerHTML=icon('help');$('help').title=t('دليل الاستخدام','Quick guide');$('help').setAttribute('aria-label',$('help').title);
  $('profiles').hidden=page!=='settings';
  if(page==='settings'&&settings)profiles();
}
function navigate(view){
  if(busy||!ready)return;
  page=view;notice();
  views.forEach(v=>$(v).hidden=v!==page);
  renderHeader();
  if(view==='manage')renderManage();
  if(view==='history')renderHistory();
  window.scrollTo({top:0});
}
async function guarded(btn,fn){
  if(busy||!ready)return;
  busy=true;notice();
  const button=$(btn),old=button?.innerHTML;
  if(button)button.innerHTML=icon('spin','spinner')+t('جارٍ التنفيذ','Working');
  for(const el of document.querySelectorAll('main, header'))el.inert=true;
  try{await fn();}catch(e){notice(errorText(e.message));}
  finally{
    if(button)button.innerHTML=old;
    for(const el of document.querySelectorAll('main, header'))el.inert=false;
    busy=false;
  }
}
async function probe(side,list){
  await guarded(side+(list?'List':'Test'),async()=>{
    const raw=secrets();
    const secret={[side]:raw[side]};if(val(side+'Mode')==='tls')secret.ca=ca;
    test[side]={state:'busy'};renderTest(side);
    try{
      const endpointData=endpoint(side);
      const names=list?[endpointData.db]:[...new Set(pairRows().map(r=>r[side]).filter(Boolean))];
      if(!list&&endpointData.mode==='dsnlogin'&&links.length)throw Error('DSN_SINGLE');
      if(list&&engine(side).driver==='odbc')delete secret[side];
      if(!names.length)throw Error('INCOMPLETE');
      let result;
      for(const db of names){
        result=await api(list?'list':'test',{side,endpoint:{...endpointData,db},secrets:secret});
      }
      if(list){
        test[side]=null;
        if(engine(side).driver==='odbc'&&!result.databases.length)throw Error('DSN');
        pickDatabase(side,result.databases);
      }
      else{test[side]={state:'good',resolvedId:result.resolvedId,version:[result.engine||result.container,result.version].filter(Boolean).join(' · ')};notify(t('عدد القواعد المتصلة: ','Connected databases: ')+names.length);}
    }catch(e){test[side]={state:'bad',error:e.message};inspection=null;}
    renderTest(side);
  });
}
function pickDatabase(side,items){
  const chosen=new Set(pairRows().map(r=>r[side]).filter(v=>items.includes(v)));
  modal((engine(side).driver==='odbc'?t('اختر مصادر البيانات','Select registered DSNs'):t('اختر قواعد البيانات','Select databases'))+' · '+engine(side).name,
    '<input id="filterDb" dir="auto" placeholder="'+t('بحث بالاسم','Search by name')+'">'+
    '<div class="line pickTools"><button id="selectShown" class="bare">'+t('تحديد المعروض','Select visible')+'</button><button id="clearShown" class="bare">'+t('مسح التحديد','Clear selection')+'</button></div>'+
    '<div class="listDB" id="dbOptions"></div><div class="line pickFooter"><span id="picked"></span><button class="primary" id="useDb">'+t('تطبيق الاختيار','Apply selection')+'</button></div>');
  const shown=()=>items.filter(x=>x.toLowerCase().includes(val('filterDb').toLowerCase()));
  const update=()=>{
    $('picked').textContent=t('المحدد: ','Selected: ')+chosen.size+' / 32';
    $('useDb').disabled=!chosen.size||chosen.size>32;
  };
  const refresh=()=>{
    const filtered=shown();
    $('dbOptions').innerHTML=filtered.map((n,i)=>'<label class="pick" dir="ltr"><input type="checkbox" data-idx="'+i+'" '+(chosen.has(n)?'checked':'')+'>'+icon('db')+esc(n)+'</label>').join('')||'<p>'+t('لا توجد نتائج','No databases found')+'</p>';
    for(const btn of $('dbOptions').querySelectorAll('input'))btn.onchange=()=>{
      const name=filtered[Number(btn.dataset.idx)];
      if(btn.checked)chosen.add(name);else chosen.delete(name);
      update();
    };
    update();
  };
  $('selectShown').onclick=()=>{shown().forEach(n=>chosen.add(n));refresh();};
  $('clearShown').onclick=()=>{chosen.clear();refresh();};
  $('useDb').onclick=()=>{
    const rows=pairRows(),other=side==='src'?'dst':'src';
    for(const row of rows)if(!chosen.has(row[side]))row[side]='';
    for(const name of chosen){
      if(rows.some(r=>r[side]===name))continue;
      let row=rows.find(r=>!r[side]&&r[other]===name)||rows.find(r=>!r[side]);
      if(!row){row={src:'',dst:'',epoch:crypto.randomUUID()};rows.push(row);}
      row[side]=name;
    }
    close();setPairs(rows.filter(r=>r.src||r.dst));
  };
  refresh();$('filterDb').oninput=refresh;$('filterDb').focus();
}
async function saveProfile(){
  const cfg=config();
  validateRows(cfg);
  const result=await api('save',{id:selected,config:cfg});
  selected=result.id;saved[selected]=cfg;settings=cfg;dirty=false;inspection=null;
  localStorage.setItem('hs-profile',selected);profiles();
}
$('save').onclick=()=>guarded('save',async()=>{await saveProfile();notify(t('حُفظ الإعداد دون كلمات المرور','Profile saved without passwords'));});
$('inspect').onclick=async()=>{
  let ok=false;
  await guarded('inspect',async()=>{
    if(active)throw Error('BUSY');
    const cfg=selectedConfig();
    validateRows(cfg);
    for(const side of keys){
      try{
        const s=secrets();
        const result=await api('test',{side,endpoint:cfg[side],secrets:{[side]:s[side],ca:cfg[side].mode==='tls'?s.ca:''}});
        test[side]={state:'good',version:result.version};
      }catch(e){test[side]={state:'bad',error:e.message};inspection=null;renderTest(side);return;}
      renderTest(side);
    }
    inspection=null;
    const info=await api('inspect',{config:cfg,secrets:secrets()});
    inspection=info;runConfig=cfg;lastJob=null;ok=true;
  });
  if(ok)navigate('manage');
};
$('language').onclick=()=>{
  const cfg=ready?config():null,cred=ready?secrets():{};
  lang=t('en','ar');localStorage.setItem('hs-language',lang);renderHeader();
  if(ready){renderSettings(cfg,cred);navigate(page);}else notice(errorText('SESSION'));
};
$('help').onclick=()=>modal(t('دليل المزامنة','Sync guide'),
  '<p>'+t('١. اختر إعداداً محفوظاً أو أنشئ إعداداً جديداً. حدّد المضيف وطريقة المصادقة ثم اجلب القواعد أو اكتب أسماءها.','1. Choose or create a profile. Select hosts and authentication, then browse databases or enter their names.')+'</p>'+
  '<p>'+t('للنقل العام: حدد زوجاً واحداً وافتح المعاينة. اختر الجداول بالترتيب وراجع التحويلات. لا تبدأ الكتابة دون موافقة.','Universal preview: choose one pair, select tables in dependency order and review conversions. Writes require approval.')+'</p>'+
  '<p>'+t('٢. اختر إصدار المحرك وحدد زوجًا واحدًا لفحص جداول SQL Server 2022 نحو MySQL 8.4 أو 8.0.43.','2. Choose engine versions and a single SQL Server 2022 → MySQL 8.4 or 8.0.43 pair for schema preview.')+'</p>'+
  '<p>'+t('٣. مع وجهة فارغة اختر فحص ومتابعة، راجع التحويل والعلاقات ثم حدّد الجداول. لا تبدأ الكتابة قبل تأكيد اسم الوجهة وإيقاف الكتّاب.','3. For an empty destination use Inspect & continue, review mappings and choose tables. Writes require a destination confirmation and paused writers.')+'</p>'+
  '<p>'+t('٤. بعد النقل أعد الفحص للمقارنة أو التحديث بالمفتاح. المزامنة المستمرة محصورة في مسار CDC المهيأ أو سجل SQLite للجدولين المخصصين.','4. Inspect again for comparison or a keyed refresh. Continuous sync is reserved for the prepared two-table CDC or SQLite journal routes.')+'</p>'+
  '<p>'+t('تُحفظ الإعدادات والسجل محلياً. لا تُحفظ كلمات المرور. إغلاق تبويب المتصفح لا يوقف المتابعة؛ أوقفها من الإدارة ثم أغلق نافذة التشغيل.','Profiles and history stay local. Passwords are not saved. Closing the browser tab does not stop the worker; stop it in Sync management before closing the launcher.')+'</p>');

function button(id,i,label,cls=''){
  return '<button id="'+id+'" class="'+cls+'">'+icon(i)+label+'</button>';
}
function empty(i,text,more='',buttonHtml=''){
  return '<div class="panel empty block">'+icon(i)+'<h2>'+text+'</h2><p>'+more+'</p>'+buttonHtml+'</div>';
}
function jobInfo(job){
  const info=[
    [t('الإعداد','Profile'),esc(job.name)],
    [t('المصدر','Source'),bid(job.sourceHost+' / '+job.src)],
    [t('الوجهة','Destination'),bid(job.targetHost+' / '+job.dst)],
    [t('بدأت','Started'),esc(date(job.started))],
    [t('الحالة','Status'),pill(job.status)],
    [t('التغييرات','Events'),num(job.events)],
    [t('المعاملات','Commits'),num(job.commits)],
    [t('الدفعات','Batches'),num(job.batches)],
    [t('الدورات','Cycles'),num(job.cycles)],
    [t('الالتقاط','Capture'),job.adapter==='universal'?actionText('universal'):job.adapter==='schema'?t('فحص كامل','Full scan'):job.adapter==='journal'?'SQLite journal':job.scan==='agent'?'SQL Server Agent':t('يدوي','Manual')],
    [t('حد الدفعة','Batch limit'),num(job.cap)],
    [t('الموضع','Checkpoint'),'<code>'+esc(job.checkpointIds?.length?num(job.checkpointIds.length)+' / '+num(job.total):job.position||'—')+'</code>'],
    [t('البصمة','Fingerprint'),'<code>'+esc(job.plan)+'</code>']
  ];
  if(job.adapter==='universal')info.push(['UDMSR',bid(job.referenceVersion)],
    [t('مدرجة / محدّثة','Inserted / updated'),num(job.inserted)+' / '+num(job.updatedRows)],
    [t('التحقق','Verified'),num(job.verified)],
    [t('اعتماد البيانات','Data commit'),job.published||job.dataCommitted?t('تم','Confirmed'):job.checkpointIds?.length?t('جزئي','Partial'):t('غير مؤكّد','Not confirmed')]);
  if(job.coverage)info.push(...coverageRows(job.coverage),
    [t('ذروة القرّاء','Peak readers'),num(job.peakWorkers||job.activeWorkers||1)],
    [t('صفوف نقاط الاستئناف','Checkpoint rows'),num(job.checkpointRows||0)]);
  if(job.ms!=null)info.push([t('المدة','Duration'),num(job.ms)+' ms']);
  if(job.snapshot!=null)info.push([t('صفوف اللقطة','Snapshot rows'),num(job.snapshot)]);
  if(job.deferredEmpty!=null)info.push([t('جداول مرحلية فارغة أُحيلت للنقل','Empty stages sent to copy'),num(job.deferredEmpty)]);
  if(job.windowTables!=null||job.groupTables!=null)info.push([t('جداول الأرصدة التراكمية','Window tables'),num(job.windowTables||0)],
    [t('جداول التجميع المسبق','Pre-aggregated tables'),num(job.groupTables||0)],
    [t('جداول الربط الجماعي','Set-based lookup tables'),num(job.lookupTables||0)],
    [t('صفوف العيّنة المطابقة','Matched sample rows'),num(job.probeRows)],
    [t('جداول عادت للحساب الأصلي','Native fallbacks'),num(job.nativeFallbacks)]);
  if(job.failedCheck!=null)info.push(
    [t('توقف الفحص عند الجدول','Preflight stopped at table'),bid(num(job.failedCheck)+' / '+num(job.checking))],
    [t('صفوف مقروءة من هذا الجدول','Rows read in that table'),num(job.failedCheckRows)]);
  if(job.fkTotal!=null)info.push(
    [t('العلاقات المتحقق منها','Validated foreign keys'),bid(num(job.fkDone)+' / '+num(job.fkTotal))],
    [t('علاقات أُعيد استخدامها','Existing keys reused'),num(job.fkReused)],
    [t('أوامر تعديل مكتملة','Completed ALTER statements'),num(job.fkBatches)],
    [t('ذروة عمّال العلاقات','Peak DDL workers'),num(job.fkPeak)],
    [t('إعادات المحاولة للقفل','Lock retries'),num(job.fkRetries)]);
  if(job.snapshotChecks)info.push([t('جداول تحقّقنا منها ببصمة المصدر','Tables verified against captured values'),num(job.snapshotChecks)]);
  if(job.action==='resume')info.push([t('صفوف موجودة مطابقة','Matching rows retained'),num(job.reusedRows)],
    [t('جداول مكتملة مسبقًا','Already complete tables'),num(job.reusedTables)],
    [t('صفوف أُضيفت للجداول الناقصة','Rows added to incomplete tables'),num(job.repairedRows)]);
  if(job.workers)info.push([t('حد العمّال','Worker limit'),num(job.workers)],[t('صفوف تم فحصها','Rows verified'),num(job.verified)]);
  modal(actionText(job.action),'<dl>'+info.map(([k,v])=>'<dt>'+k+'</dt><dd>'+v+'</dd>').join('')+'</dl>'+
    (job.error?'<p class="notice">'+esc(errorText(job.error))+'</p>':'')+
    mappingReport(job.items)+(job.parity?tableReport(job.parity):''));
}
function mappingReport(items){
  if(!items)return '';
  const heads=[t('المصدر','Source'),t('الوجهة','Target'),t('الحالة','Status'),t('الأحداث','Events'),t('متطابق','Matched'),t('الفروق','Differences'),t('نقطة الاستئناف','Checkpoint')];
  return '<div class="tablebox"><table><thead><tr>'+heads.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+
    items.map(r=>{
      const data=Object.values(r.parity||{});
      const ok=data.length?data.reduce((n,row)=>n+row.matched,0):null;
      const diff=data.length?data.reduce((n,row)=>n+row.different+row.extra+row.missing,0):null;
      return '<tr><td>'+bid(r.source)+'</td><td>'+bid(r.target)+'</td><td>'+(r.status?pill(r.status):t('تم الفحص','Inspected'))+'</td><td>'+num(r.events)+'</td><td>'+num(ok)+'</td><td>'+num(diff)+'</td><td><code>'+esc(r.position||'—')+'</code></td></tr>';
    }).join('')+'</tbody></table></div>';
}
function tableReport(parity){
  const head=parity?[t('الجدول','Table'),t('متطابق','Matched'),t('مفقود','Missing'),t('زائد','Extra'),t('مختلف','Different')]:
    [t('الجدول','Table'),t('صفوف المصدر','Source rows'),t('صفوف الوجهة','Destination rows')];
  const rows=Object.entries(parity||inspection.counts);
  return '<div class="tablebox"><table><thead><tr>'+head.map(v=>'<th>'+v+'</th>').join('')+'</tr></thead><tbody>'+
    rows.map(([name,r])=>'<tr><td><code>'+esc(name)+'</code></td>'+(parity?[r.matched,r.missing,r.extra,r.different]:r).map(x=>'<td>'+num(x)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
}
function flowSide(job,side){
  const source=side==='src';
  const host=job?(source?job.sourceHost:job.targetHost):runConfig[side].host;
  const group=(job||inspection)?.items;
  const db=group?num(group.length)+t(' قواعد',' databases'):job?job[side]:runConfig[side].db;
  const name=job?.engines?.[source?0:1]||spec(runConfig?.[side]?.versionId)?.name||(source?'SQL Server':'MySQL');
  return '<div>'+art(side,'management')+'<div><span class="muted small">'+esc(name)+' '+esc(inspection?.[side]||'')+'</span><br>'+bid(db)+'<p class="small">'+bid(host)+'</p></div></div>';
}
function schemaDetails(x,info){
  const e=x.evaluation;
  const used=new Set(x.columns.flatMap(c=>c.rules));
  const flags=c=>[c.identity?'IDENTITY':'',c.computed?t('محسوب','computed'):'',c.default?'DEFAULT':'',!c.nullable?'NOT NULL':''].filter(Boolean).join(' · ');
  modal(x.schema+'.'+x.name,
    (e?'<section class="calcInfo">'+[[t('محسوبة عند القراءة','Evaluated on read'),e.runtime],
       [t('محسوبة مخزنة','Persisted'),e.persisted],[t('الدوال والعروض','Functions and views'),e.modules],
       [t('جداول يعتمد عليها الحساب','Referenced tables'),e.references]].filter(([,list])=>list.length)
       .map(([label,list])=>'<p>'+label+': '+bid(list.join(', '))+'</p>').join('')+
       (e.weight?'<p>'+t('وزن الجدولة التقديري: ','Estimated scheduling weight: ')+num(e.weight)+'</p>':'')+
       Object.entries(e.functions||{}).filter(([,fs])=>fs.length).map(([col,fs])=>'<p>'+bid(col+' → '+fs.join(', '))+'</p>').join('')+
       (e.costs?.length?'<p>'+t('متوسط الاستدعاء في ذاكرة SQL Server، وليس لهذه العملية وحدها:','SQL Server cache averages per call, not specific to this job:')+'</p>'+
          e.costs.map(c=>'<p>'+bid(c.name)+' · '+num(c.cpuUs)+t(' ميكروثانية CPU · ',' µs CPU · ')+num(c.reads)+t(' قراءة منطقية',' logical reads')+'</p>').join(''):'')+
       (e.balances?'<p>'+t('أرصدة مؤهلة لفحص العيّنة: ','Window candidates: ')+bid(Object.keys(e.balances).join(', '))+'</p>':'')+
       (e.aggregates?'<p>'+t('التجميع المسبق حسب المفتاح: ','Pre-aggregation by key: ')+bid(e.group.view.join('.')+' · '+e.group.group)+'</p>'+
          Object.entries(e.aggregates).map(([name,m])=>'<p>'+bid(name)+' · '+
            (m.op==='average'?t('متوسط القيم الموجبة','Average of positive values'):t('عدد القيم المطابقة','Conditional count'))+
            ' '+bid(e.group.score+(m.op==='average'?' > 0':(m.op==='atLeast'?' >= ':' < ')+m.threshold))+'</p>').join(''):'')+
       (e.lookups?'<p>'+t('أعمدة مرشحة للربط الجماعي بعد فحص التفرّد والعينة: ','Set-based lookup candidates after cardinality and sample checks: ')+bid(Object.keys(e.lookups).join(', '))+'</p>':'')+
       (e.suggestIndex?'<p>'+t('فهرس مقترح للمراجعة فقط في المصدر: ','Suggested source index for review only: ')+
          bid(x.schema+'.'+x.name+' ('+e.suggestIndex.join(', ')+')')+' · '+t('لا يتم إنشاؤه تلقائيًا.','Never applied automatically.')+'</p>':'')+
       (e.unknown?t('قد توجد تبعيات إضافية غير ظاهرة.','Some dependencies could not be resolved.'):'')+'</section>':'')+
    '<p>'+t('المفتاح الأساسي: ','Primary key: ')+bid(x.pk.join(', ')||'—')+' · '+num(x.fks.length)+' FK · '+num(x.checks)+' CHECK</p>'+
    '<div class="tablebox"><table><thead><tr><th>'+t('العمود','Column')+'</th><th>SQL Server</th><th>MySQL</th><th>UDMSR</th></tr></thead><tbody>'+
    x.columns.map(c=>'<tr><td>'+bid(c.name)+'<br><small>'+esc(flags(c))+'</small></td><td>'+bid(c.type)+'<br><small>'+bid(c.collation)+'</small></td><td>'+bid(c.mysql||'—')+'</td><td>'+bid(c.rules.join(', ')||'—')+'</td></tr>').join('')+
    '</tbody></table></div><p>'+t('قواعد مرشحة للمراجعة فقط. تشير الشرطة إلى تحويل محلي بلا قاعدة مطابقة.','Advisory matches only. A dash means a local conversion without an exact rule.')+'</p>'+
    info.rules.filter(r=>used.has(r.id)).map(r=>'<details class="rule"><summary>'+bid('#'+r.id+' · '+r.src_name+' → '+r.dst_name)+' '+bid(r.risk)+'</summary>'+
      [r.condition_text,r.potential_loss,r.alternative,r.grade,r.locator].filter(Boolean).map(v=>'<p>'+bid(v)+'</p>').join('')+'</details>').join('')+
    '<h3>'+t('مخطط الوجهة المقترح','Proposed target DDL')+'</h3><pre class="schemaDDL" dir="ltr">'+esc(x.ddl||x.issues.join(', '))+'</pre>');
}
function schemaStart(action,rows){
  const info=inspection, ids=rows.map(x=>x.id), writing=action!=='compare';
  const explanation={
    resume:info.diff?.group?.installed?.length?
      t('سنفحص جميع التعريفات والصفوف والعلاقات الموجودة. لا نغيّر صفوف الجداول المقيّدة. عند التطابق نضيف العلاقات الناقصة فقط ثم نتحقق من النسخة قبل النشر.','Verify all definitions, rows and existing relationships. Constrained rows are not modified. Add only missing keys, then compare before publication.'):
      t('سنفحص بنية كل جدول مرحلي وصفوفه أولًا. نحتفظ بالصفوف المطابقة ونضيف الناقص فقط. عند وجود تعارض نتوقف دون استبدال الصفوف. بعد التحقق ستأخذ الجداول أسماءها النهائية معًا.','First check every staging definition and its rows. Keep matching rows and insert only missing ones. Conflicts stop the run without overwriting rows. Verified tables receive their final names together.'),
    bootstrap:t('ستُنشأ جداول مؤقتة للنقل ثم تُنشر الجداول المختارة وجدول إدارة بعد التحقق. لن يُكتب شيء في المصدر.','Stage the copy, verify it, then publish the selected tables and a management table. No writes to the source.'),
    once:t('فحص كامل للصفوف وتطبيق الإدراج والتعديل والحذف بالمفتاح الأساسي. اختلاف جدول بلا مفتاح يوقف التحديث.','Scan all rows and apply inserts, updates and deletes by primary key. Keyless drift blocks refresh.'),
    compare:t('مقارنة الصفوف فقط، دون تعديل القاعدتين.','Read-only row comparison. Neither database will be changed.')
  }[action];
  const target=info.target;
  confirmDialog(actionText(action),
    '<p>'+bid(runConfig.src.host+' / '+info.source+' → '+runConfig.dst.host+' / '+target)+'</p><p>'+explanation+'</p>'+
    (defaults.workers!=null?'<p>'+t('حد العمّال: ','Worker limit: ')+num(action==='once'?1:runConfig.workers)+' · '+t('حد الدفعة: ','Batch limit: ')+num(Math.min(runConfig.cap,1000))+'</p>':'')+
    (['bootstrap','resume'].includes(action)?'<p>'+t('تُجمع العلاقات الناقصة لكل جدول في أمر واحد. إذا توقفت مرحلة العلاقات، تبقى الجداول المرحلية للمراجعة والاستئناف.','Missing keys are grouped per table. Stopping during this phase preserves the staged tables for review and resume.')+'</p>':'')+
    (writing&&runConfig.projectionMode==='adaptive'&&rows.some(x=>x.evaluation?.balances||x.evaluation?.aggregates||x.evaluation?.lookups)?
      '<p class="calcInfo">'+t('سنقارن عيّنة من الحسابات المحسّنة بالدوال الأصلية قبل النسخ. عند اختلاف النتائج نستخدم الحساب الأصلي للجدول كله.','Before copying, we compare sampled results against native functions. A mismatch keeps the entire table on native evaluation.')+'</p>':'')+
    (writing&&rows.some(x=>x.evaluation?.runtime.length)?'<p class="calcInfo">'+(runConfig.computedMode==='snapshot'?
      t('تُفحص قيم الوجهة مقابل بصمة القيم وقت القراءة، لا مقابل تغييرات لاحقة.','Destination values are checked against source values at read time, not later changes.'):
      t('سيُعاد حساب القيم عند التحقق النهائي.','Computed values will be read again at final verification.'))+'</p>':'')+
    '<details><summary>'+t('الجداول المحددة: ','Selected tables: ')+num(ids.length)+'</summary><div class="schemaDDL">'+rows.map(x=>bid(x.schema+'.'+x.name+' → '+x.target)).join('<br>')+'</div></details>'+
    (writing?'<label>'+t('للموافقة اكتب اسم الوجهة: ','To approve, type the target name: ')+bid(target)+input('approvalName')+'</label>':''),
    writing?t('أوافق على التنفيذ','Approve and run'):actionText('compare'),async()=>{
      await guarded(action,async()=>{
        const r=await api('start',{action,config:runConfig,secrets:secrets(),plan:info.plan,ticket:info.ticket,
          paused:true,selection:ids,approveTarget:writing?target:null,approveResume:action==='resume'});
        inspection=null;lastJob=null;promptAction=r.id;
      });
      await poll(true);
    },{freeze:true,danger:writing});
  if(writing){
    const validate=()=>{$('confirm').disabled=!$('freeze').checked||$('approvalName').value!==target;};
    $('freeze').onchange=validate;$('approvalName').oninput=validate;
  }
}
function renderSchema(el,info){
  const staged=info.state==='staged',resume=staged&&info.knownStage===true;
  const stagedIds=new Set(info.diff?.group?.objects||[]);
  const stageName=x=>stagedIds.has(x.id)?info.diff.group.prefix+x.id:'';
  const installed=new Set(info.diff?.group?.installed||[]);
  const all=info.tables, byId=new Map(all.map(x=>[x.id,x])), managed=info.state==='managed', empty=info.state==='empty';
  const selected=new Set(info.choice||info.selected);
  const total=(rows,get)=>rows.reduce((n,x)=>n+get(x),0);
  const stats=[[t('جداول المصدر','Source tables'),all.length],[t('بلا مفتاح أساسي','No primary key'),all.filter(x=>!x.pk.length).length],
    [t('العلاقات','Foreign keys'),total(all,x=>x.fks.length)],[t('الصفوف التقديرية','Estimated rows'),total(all,x=>x.rows)]];
  const untrusted=total(all,x=>x.fks.filter(f=>f.untrusted).length);
  const approvedKeys=resume?total(all.filter(x=>selected.has(x.id)),x=>x.fks.length):0;
  const calculated=all.filter(x=>x.evaluation?.runtime.length);
  const status={
    staged:resume?t('نسخ سابق منقطع · بانتظار الفحص','Interrupted snapshot · Awaiting verification'):t('جداول مرحلية دون سجل مطابق','Staging tables without a matching run'),
    empty:t('وجهة فارغة · معاينة فقط','Empty target · Preview only'),
    managed:t('نسخة مُدارة · تم التحقق من المخطط','Managed replica · Schema verified'),
    drift:t('تغيّر المخطط أو هوية الزوج. راجع الفروق قبل المتابعة.','Schema or pair identity changed. Review before continuing.'),
    unmanaged:info.diff.stageNames?t('توجد أسماء مرحلية، لكن لم يتسنّ التحقق من الدفعة. راجع سجل العملية والعلاقات والأقفال قبل المتابعة.','Staging names found, but the group could not be verified. Check job history, relationships and locks before proceeding.'):
      t('الوجهة تحتوي على جداول غير مُدارة. اختر قاعدة فارغة.','Unmanaged tables detected. Choose an empty database.')
  }[info.state];
  const action=resume?'resume':empty?'bootstrap':'once';
  el.innerHTML='<article class="panel block"><div class="line"><h2>'+t('خطة نقل الجداول','Table transfer plan')+'</h2>'+
    button('back','settings',t('إعدادات الاتصال','Connection settings'))+'</div><div class="flow">'+flowSide(null,'src')+icon('arrow','direction')+flowSide(null,'dst')+'</div>'+
    '<div class="strip"><strong>'+status+'</strong><span class="small">'+bid(info.reference.version?'UDMSR v'+info.reference.version:t('تحويل محلي','Local mapping'))+' · '+t('دون تفعيل CDC','No CDC activation')+'</span></div>'+
    (staged?'<div class="resumeNote"><strong>'+num(stagedIds.size)+' '+t('جدولًا مرحليًا','staging tables')+
      (resume?' · '+num(info.selected.length-stagedIds.size)+' '+t('جدولًا لم يُنشأ بعد','tables not yet created'):'')+'</strong><p>'+
      (resume?t('تطابقت بصمة الخطة مع سجل العملية السابقة. عدد الجداول لا يثبت اكتمال الصفوف. افحص واستأنف بالاختيار السابق دون حذف البيانات.','The prior plan matches. Table counts do not prove row completeness. Verify and resume the original selection without deleting data.'):
      t('لم تُطابق هذه الدفعة سجلًا محليًا موثوقًا. بقيت الجداول دون تغيير.','No matching local run. Existing tables are left untouched.'))+'</p>'+
      '<p>'+t('الأسماء التي تبدأ بـ ','Names starting with ')+bid('_hs_stage_')+t(' مؤقتة. تُنشر الأسماء النهائية معًا بعد نجاح التحقق فقط. لا تُعِد تسمية الجداول يدويًا.',' are temporary. Final names are published together only after verification. Do not rename the tables manually.')+'</p>'+
      (resume&&installed.size?'<p id="stagedKeys"><strong>'+t('علاقات مثبّتة: ','Installed keys: ')+bid(num(installed.size)+' / '+num(approvedKeys))+' · '+t('متبقية: ','Pending: ')+num(approvedKeys-installed.size)+'</strong><br>'+
        t('سنفحص جميع الصفوف والعلاقات المثبّتة قبل إضافة الناقص. اختلاف الصفوف يوقف الاستئناف دون تعديلها.','All rows and installed keys will be checked before adding missing keys. A row mismatch stops recovery without changing rows.')+'</p>':'')+
      (resume?button('resume','play',actionText('resume'),'primary'):'')+'</div>':'')+
    ((!empty&&!managed&&!staged&&!info.diff.stageNames)?'<p class="notice">'+
      (info.diff.triggers?t('توجد مشغلات على الوجهة.','Destination has triggers.'):
      info.diff.external?t('توجد مراجع من قاعدة أخرى.','Another database references this replica.'):
      t('جداول غير متوقعة: ','Unexpected tables: ')+num(info.diff.existing??info.diff.unexpected)+' · '+
      t('تغيّر التعريف: ','Changed definitions: ')+num(info.diff.changed?.length||0))+'</p>':'')+'</article>'+
    '<div class="stats">'+stats.map(([k,v])=>'<div class="panel"><span class="muted">'+k+'</span><strong>'+num(v)+'</strong></div>').join('')+'</div>'+
    (calculated.length?'<section class="calcInfo" id="calcSummary"><strong>'+t('حساب عند القراءة','Evaluated on read')+' · '+num(calculated.length)+' '+t('جدولًا','tables')+'</strong><p>'+
      t('قد تستدعي الأعمدة المحسوبة دوال تقرأ جداول أخرى. افتح DDL لمراجعة التبعيات قبل النقل.','Computed columns may read other tables through functions. Open DDL to review dependencies before transfer.')+'</p></section>':'')+
    '<article class="panel block"><div class="line"><h2>'+t('الجداول والعلاقات','Tables & relationships')+'</h2>'+
    '<input id="findTable" type="search" dir="auto" placeholder="'+t('بحث باسم الجدول','Search tables')+'"></div>'+
    '<p>'+(staged?t('يظهر الجدول المرحلي للمراجعة فقط حتى التحقق من محتواه.','Each staged table remains pending until row verification.'):t('تُحدّد الجداول المرجعية تلقائيًا. الجداول بلا مفتاح للنسخ الأولي والمقارنة فقط.','Referenced tables are included automatically. Tables without a primary key support snapshots and comparison only.'))+'</p>'+
    '<p class="small">'+t('تُنقل قيم الأعمدة المحسوبة والتسلسلية دون قواعد توليدها. لا تُنسخ القيم الافتراضية أو شروط CHECK أو المشغلات. قد تختلف المقارنة النصية وتُحفظ بعض التواريخ كنصوص.','Computed and identity values are copied as data. Defaults, CHECK rules and triggers are omitted. String comparisons may differ and some date/time types use text.')+'</p>'+
    (untrusted?'<p class="notice">'+num(untrusted)+' '+t('علاقة لم يؤكّد المصدر فحص جميع صفوفها. هذا لا يثبت وجود أخطاء. تُفحص العلاقات المختارة قبل النشر.','source relationships are marked untrusted, not necessarily invalid. Selected keys are checked before publication.')+'</p>':'')+
    '<div class="line"><div class="buttons">'+(empty?button('allTables','check',t('تحديد الكل','Select all'))+button('clearTables','x',t('إلغاء التحديد','Clear')):'')+'</div>'+
    '<strong id="selectedCount" role="status"></strong></div>'+
    '<div class="tablebox planGrid"><table><thead><tr>'+[t('اختيار','Use'),t('المصدر','Source'),t('الوجهة','Target'),t('الصفوف ≈','Rows ≈'),'PK','FK',t('التفاصيل','Details')].map(k=>'<th>'+k+'</th>').join('')+'</tr></thead><tbody id="schemaRows"></tbody></table></div>'+
    '<div class="line planFooter"><span id="selectionStatus" role="status"></span><div class="buttons">'+
    (managed?button('compare','shield',actionText('compare')):'')+
    (managed||empty?button(action,'play',empty?t('مراجعة الإنشاء والنقل','Review creation & copy'):t('مراجعة التحديث','Review refresh'),'primary'):'')+'</div></div>'+
    '<details><summary>'+t('بصمة المخطط','Schema fingerprint')+'</summary><code>'+esc(info.plan)+'</code></details></article>';
  $('back').onclick=()=>navigate('settings');
  function change(id,on){
    const todo=[id];
    while(todo.length){
      const i=todo.pop();
      if(selected.has(i)===on)continue;
      if(on){selected.add(i);todo.push(...(byId.get(i)?.deps||[]));}
      else{selected.delete(i);todo.push(...all.filter(x=>x.deps.includes(i)).map(x=>x.id));}
    }
  }
  function draw(){
    const q=$('findTable').value.toLowerCase();
    const rows=all.filter(x=>selected.has(x.id));
    info.choice=[...selected];
    const bad=rows.some(x=>x.issues.length)||rows.length!==selected.size;
    $('selectedCount').textContent=num(rows.length)+' / '+num(all.length)+' · '+t('صفوف تقديرية: ','Estimated rows: ')+num(total(rows,x=>x.rows));
    $('selectionStatus').textContent=bad?errorText('SCHEMA_BLOCKED'):empty?t('المراجعة لا تبدأ النقل.','Review does not start the transfer.'):managed?t('تُفحص جميع الصفوف دون CDC.','Full scan without CDC.'):'';
    $('schemaRows').innerHTML=all.filter(x=>(x.schema+'.'+x.name+' '+x.target+' '+stageName(x)).toLowerCase().includes(q)).map(x=>
      '<tr><td><input type="checkbox" aria-label="'+esc(x.schema+'.'+x.name)+'" data-oid="'+x.id+'" '+(selected.has(x.id)?'checked ':'')+(!empty?'disabled':'')+'></td>'+
      '<td>'+bid(x.schema+'.'+x.name)+(x.issues.length?'<br><small>'+esc(x.issues.join(', '))+'</small>':'')+
      (stagedIds.has(x.id)?'<br><small>'+t('مرحلي · لم يُفحص','Staged · Not verified')+'</small>':'')+
      (x.evaluation?.runtime.length?'<br><small class="calcTag">'+t('محسوب عند القراءة','Computed on read')+' · '+num(x.evaluation.runtime.length)+'</small>':'')+
      (x.evaluation?.costs?.[0]?.cpuUs>=1000?'<br><small>'+t('أعلى كلفة مسجّلة: ','Highest cached cost: ')+bid(x.evaluation.costs[0].name)+'</small>':'')+
      (x.evaluation?.aggregates?'<br><small class="calcTag">'+t('مرشح للتجميع المسبق','Pre-aggregation candidate')+' · '+num(Object.keys(x.evaluation.aggregates).length)+'</small>':'')+
      (x.evaluation?.lookups?'<br><small class="calcTag">'+t('مرشح للربط الجماعي','Set-based lookup candidate')+' · '+num(Object.keys(x.evaluation.lookups).length)+'</small>':'')+
      (x.evaluation?.balances?'<br><small class="calcTag">'+t('مرشح للحساب الجماعي','Window candidate')+'</small>':'')+
      (info.diff.changed?.includes(x.id)?'<br><small>'+t('اختلاف في المخطط','Schema drift')+'</small>':'')+'</td><td>'+bid(x.target)+
      (stageName(x)?'<br><small class="stageName">'+t('الاسم المرحلي: ','Staged as: ')+bid(stageName(x))+'</small>':'')+'</td>'+
      '<td>'+num(x.rows)+'</td><td>'+(x.pk.length?bid(x.pk.join(', ')):t('لقطة','Snapshot'))+'</td><td>'+(resume&&installed.size&&x.fks.length&&selected.has(x.id)?
        bid(num(x.fks.filter(k=>installed.has(k.id)).length)+' / '+num(x.fks.length))+'<br><small>'+t('مثبّتة / مطلوبة','installed / planned')+'</small>':num(x.fks.length))+'</td>'+
      '<td><button class="bare" data-detail="'+x.id+'">DDL</button></td></tr>').join('');
    if($(action)){
      $(action).disabled=bad||!rows.length||(managed&&!rows.some(x=>x.pk.length));
      $(action).onclick=()=>schemaStart(action,rows);
    }
    if(managed)$('compare').onclick=()=>schemaStart('compare',rows);
  }
  $('schemaRows').onchange=e=>{change(Number(e.target.dataset.oid),e.target.checked);draw();};
  $('schemaRows').onclick=e=>{if(e.target.dataset.detail)schemaDetails(byId.get(Number(e.target.dataset.detail)),info);};
  $('findTable').oninput=draw;
  if(empty){
    $('allTables').onclick=()=>{all.forEach(x=>change(x.id,true));draw();};
    $('clearTables').onclick=()=>{selected.clear();draw();};
  }
  draw();
}

function elapsed(start){
  return start?num(Math.max(0,Math.floor((Date.now()-Date.parse(start))/1000)))+t(' ث',' s'):'—';
}
function timing(j){
  if(j?.status!=='running'||j.sampleSeconds==null)return '';
  const seconds=j.etaSeconds;
  const eta=seconds==null?'—':seconds<60?num(seconds)+t(' ث',' s'):
    seconds<3600?num(Math.ceil(seconds/60))+t(' د',' min'):num(Math.floor(seconds/3600))+t(' س ',' h ')+num(Math.floor(seconds/60)%60)+t(' د',' min');
  const estimate=['recover','repair'].includes(j.phase)?t('المتبقي لهذا الجدول تقريبًا','Est. time for this table'):t('المتبقي لهذه المرحلة تقريبًا','Est. time for this phase');
  return '<div class="speedLine"><span>'+t('السرعة خلال آخر ','Rate over last ')+num(j.sampleSeconds)+t(' ث',' s')+
    ' <strong>'+num(j.recentRate)+t(' صف/ث',' rows/s')+'</strong></span><span>'+estimate+' <strong>'+eta+'</strong></span></div>';
}
function projectionInfo(j){
  const observed=j.observedFunctions?.length;
  const list=observed?j.observedFunctions:j.candidateFunctions;
  return (j.windowColumns?.length?'<p>'+t('حساب جماعي بعد مطابقة العيّنة: ','Window after sample match: ')+bid(j.windowColumns.join(', '))+'</p>':'')+
    (j.lookupColumns?.length?'<p>'+t('ربط جماعي بعد فحص التفرّد ومطابقة العيّنة: ','Set-based lookup after cardinality and sample checks: ')+bid(j.lookupColumns.join(', '))+'</p>':'')+
    (j.groupColumns?.length?'<p>'+t('تجميع مسبق بعد مطابقة العيّنة: ','Pre-aggregation after sample match: ')+bid(j.groupColumns.join(', '))+'</p>':'')+
    (list?.length?'<p>'+(observed?t('دوال رُصدت في جلسات العمل: ','Observed in worker sessions: '):
      t('دوال محتملة حسب التعريف: ','Possible functions from metadata: '))+bid(list.join(', '))+'</p>':'')+
    (j.nativeFallbacks?'<p>'+t('جداول استمرت بالحساب الأصلي بعد فحص العيّنة: ','Tables kept on native evaluation after probing: ')+num(j.nativeFallbacks)+'</p>':'');
}
function foreignKeyActivity(j){
  const blocks=(j.fkActive||[]).map(batch=>{
    const seconds=Math.max(0,Math.floor(Date.now()/1000-batch.since));
    const head=batch.review?t('فحص علاقة مثبّتة','Checking an installed key'):t('علاقات في أمر واحد','Keys in one ALTER');
    return '<section class="fkBatch"><div class="line"><strong>'+bid(batch.table)+'</strong><small>'+
      head+' · '+num(batch.keys.length)+' · '+num(seconds)+t(' ث',' s')+'</small></div>'+
      batch.keys.map(k=>'<div class="fkPair">'+bid(k.name)+' '+bid(k.local.join(', ')+' → '+k.parent+' ('+k.remote.join(', ')+')')+'</div>').join('')+'</section>';
  }).join('');
  return '<div id="activeRead" class="calcInfo fkWork">'+
    '<p>'+t('يُحتسب التقدم بعد نجاح كل أمر. تُنفّذ المجموعات المستقلة بالتوازي.','Progress advances when a statement succeeds. Independent groups run in parallel.')+'</p>'+
    blocks+(j.fkRetries?'<p>'+t('إعادات المحاولة للقفل: ','Lock retries: ')+num(j.fkRetries)+'</p>':'')+'</div>';
}
function activeRead(j){
  if(j?.status!=='running')return '';
  if(j.phase==='constraints'&&j.fkTotal!=null)return foreignKeyActivity(j);
  if(j.phase==='recover'&&j.checkTable){
    const strategy=j.checkParallel?t('فحص متوازٍ بالنطاقات','Parallel range preflight'):
      j.lookupColumns?.length?t('فحص بالربط الجماعي','Set-based lookup preflight'):
      j.groupColumns?.length||j.windowColumns?.length?t('فحص بحساب جماعي','Set-based preflight'):
      t('فحص مرحلي تسلسلي','Sequential preflight');
    return '<div class="calcInfo" id="activeRead"><strong>'+strategy+' · '+bid(j.checkTable)+'</strong>'+
      (j.checkParallel?'<p>'+t('العمّال النشطون / الحد: ','Active workers / limit: ')+bid(num(j.activeWorkers||0)+' / '+num(j.workers))+'</p>':'')+
      '<p>'+t('الصفوف المقروءة من هذا الجدول: ','Source rows read for this table: ')+num(j.checkRows)+' / ≈ '+num(j.checkEstimate)+
      ' · '+t('الوقت على الجدول: ','Time on table: ')+elapsed(j.checkStarted)+'</p>'+
      (j.checkComputed?.length?'<p>'+t('أعمدة محسوبة في المصدر: ','Source computed columns: ')+bid(j.checkComputed.join(', '))+'</p>':'')+
      projectionInfo(j)+'<small>'+(j.constrainedStage?t('تتطلب العلاقات المثبّتة تطابق جميع الصفوف قبل المتابعة.','Installed keys require all staged rows to match before continuing.'):t('يبدأ النسخ المتوازي بعد التحقق. لا نعيد قراءة المصدر لفحص جدول مرحلي فارغ.','Parallel copying follows preflight. Empty stages need no source scan during this check.'))+'</small></div>';
  }
  if(!j.workingTables?.length)return '';
  return '<div class="calcInfo" id="activeRead">'+t('قيد المعالجة: ','In progress: ')+bid(j.workingTables.join(' · '))+
    ' · '+t('منذ آخر تغيير في قائمة الجداول: ','Time on this set: ')+elapsed(j.workStarted)+projectionInfo(j)+'</div>';
}
function transferStats(j){
  if(j.phase==='constraints'&&j.fkTotal!=null)return [
    [t('العلاقات المتحقق منها','Validated keys'),j.fkDone],
    [t('علاقات سابقة مطابقة','Existing keys verified'),j.fkReused],
    [t('عمّال العلاقات / الحد','DDL workers / limit'),(j.activeWorkers||0)+' / '+j.workers],
    [t('أوامر التعديل المكتملة','Completed ALTERs'),j.fkBatches]];
  if(j.phase==='recover')return [[t('جداول فُحصت','Tables checked'),j.completed||0],
    [t('صفوف مطابقة','Matching rows'),j.reusedRows||0],[t('جداول فارغة للنقل','Empty stages queued'),j.deferredEmpty||0],
    [t('صفوف الجدول الحالي','Current source rows'),j.checkRows??0]];
  return [[t('الصفوف المنقولة','Rows copied'),j.snapshot||0],
    [t('الصفوف المفحوصة','Rows checked'),Math.max(j.scanned||0,j.verified||0)],
    [t('العمّال النشطون / الحد','Active workers / limit'),(j.activeWorkers||0)+' / '+j.workers],
    [t('متوسط الصفوف / ثانية','Average rows / sec'),j.rowRate||0]];
}
function transferMeter(j){
  if(!j?.workers||j.status!=='running')return '';
  const copying=j.phase==='copy',rows=copying?(j.snapshot||0)+(j.reusedRows||0):Math.max(j.scanned||0,j.verified||0);
  const estimate=copying?(j.keyedEstimate??j.estimatedRows):j.estimatedRows;
  const meter=(label,n,m,estimated=false)=>'<div><div class="line"><span>'+label+'</span><bdi>'+num(n)+' / '+(estimated?'≈ ':'')+num(m)+'</bdi></div>'+
    '<progress max="'+Math.max(m,1)+'" value="'+Math.min(n,m)+'" aria-label="'+label+'"></progress></div>';
  return '<div id="transferMeter">'+meter(t('جداول المرحلة','Tables this phase'),j.completed,j.phase==='recover'?j.checking:j.total)+
    (j.phase==='constraints'&&j.fkTotal?meter(t('العلاقات','Foreign keys'),j.fkDone,j.fkTotal):'')+
    (j.phase==='constraints'&&j.fkBatchTotal?meter(t('دفعات التعديل','ALTER batches'),j.fkBatches,j.fkBatchTotal):'')+
    (j.partsTotal?meter(t('أجزاء العمل','Work units'),j.partsDone,j.partsTotal):'')+
    ((copying||j.phase==='compare')&&estimate?meter(t('صفوف المرحلة','Rows this phase'),rows,estimate,true):'')+'</div>';
}
$('universalPlan').onclick=async()=>{
  let preview=false;
  await guarded('universalPlan',async()=>{
    if(active)throw Error('BUSY');
    const cfg=selectedConfig();
    if(cfg.links.length)throw Error('SCHEMA_SINGLE');
    validateRows(cfg);
    inspection=null;
    const info=await api('universal-plan',{config:cfg,secrets:secrets(),includeKeyless:true});
    inspection=info;runConfig=cfg;lastJob=null;preview=true;
  });
  if(preview)navigate('manage');
};

function renderUniversal(el,info){
  const eligible=info.tables.filter(x=>!x.blocked);
  const objects=info.structures||[];
  const scope=k=>spec(info.resolved[k])?.label||'—';
  const resume=info.recovery;
  const structureCount=kind=>objects.filter(p=>p.kind===kind).length;
  const picked=new Set();
  const byId=new Map(info.tables.map(x=>[x.id,x]));
  el.innerHTML='<article class="panel block"><div class="line"><h2>'+actionText('universal')+'</h2>'+
    button('uBack','settings',t('الإعدادات','Settings'),'bare')+'</div>'+
    '<div class="flow">'+flowSide(null,'src')+icon('arrow','direction')+flowSide(null,'dst')+'</div>'+
    '<div class="strip"><span>'+bid('UDMSR v'+info.reference.version)+' · '+num(info.rules.length)+' '+t('قواعد مطابقة','matched rules')+'</span>'+
    '<span>'+num(eligible.length)+' / '+num(info.tables.length)+' '+t('مؤهّلة','eligible')+'</span></div>'+
    '<p>'+t('عائلات الإصدارات: ','Resolved families: ')+bid(scope('src')+' → '+scope('dst'))+' · '+
      num(eligible.filter(t=>t.keyless).length)+' '+t('بلا مفتاح','keyless')+' · '+num(structureCount('fk'))+' FK · '+num(structureCount('index'))+' '+t('فهارس','indexes')+'</p>'+
    '<p>'+t('اتجاه واحد، دون حذف. نقل الفهارس والعلاقات اختياري، ولا تُنسخ المحفزات.','One direction, no deletes. Secondary indexes and foreign keys are optional; triggers are not copied.')+'</p>'+
    (resume?'<div class="resumeNote">'+t('نقطة محفوظة: ','Saved checkpoint: ')+num(resume.done.length)+' / '+num(resume.ids.length)+' · '+num(resume.rows)+' '+t('صفوف','rows')+
      button('uResume','refresh',t('مراجعة الاستئناف','Review resume'))+'</div>':'')+
    '<p class="small">'+t('راجع التحويلات عبر التفاصيل. تُنفذ الجداول بترتيب اختيارها؛ اختر الجداول الأب أولاً.','Review conversions in Details. Processing follows selection order; select parent tables first.')+'</p>'+
    ((!info.sourceScope||!info.targetScope)?'<div class="notice">'+t('لا يتوفر نطاق مطابق لأحد الإصدارين. تتطلب التحويلات المحلية موافقة منفصلة.','No exact metadata scope for one or both versions. Local conversions require separate approval.')+'</div>':'')+
    '</article><article class="panel block"><div class="line">'+input('uSearch','search','placeholder="'+t('بحث في الجداول','Search tables')+'"')+
    '<div class="buttons">'+button('uAll','plus',t('تحديد المعروض','Select visible'))+button('uNone','x',t('إلغاء التحديد','Clear'))+'</div></div>'+
    '<div class="tablebox uTables"><table><thead><tr><th>'+t('اختيار','Select')+'</th><th>'+t('الجدول','Table')+'</th><th>'+t('الإجراء','Action')+'</th><th>UDMSR</th><th></th></tr></thead><tbody id="uRows"></tbody></table></div>'+
    '<div class="strip"><span id="uCount"></span>'+button('uReview','shield',t('مراجعة التنفيذ','Review transfer'),'primary')+'</div></article>';
  $('uBack').onclick=()=>navigate('settings');
  if(resume)$('uResume').onclick=()=>{
    const previous=resume.ids.map(id=>byId.get(id));
    if(previous.some(x=>!x||x.blocked)){notice(errorText('U_CHANGED'));return;}
    universalApproval(info,previous,resume);
  };
  const filtered=()=>info.tables.filter(x=>(x.schema+'.'+x.name).toLowerCase().includes(val('uSearch').trim().toLowerCase()));
  const draw=()=>{
    $('uRows').innerHTML=filtered().map(x=>'<tr><td><input type="checkbox" data-select="'+x.id+'" aria-label="'+esc(x.name)+'" '+
      (picked.has(x.id)?'checked ':'')+(x.blocked?'disabled':'')+'></td><td>'+bid([x.schema,x.name].filter(Boolean).join('.'))+'</td>'+
      '<td>'+(x.blocked?esc(errorText(x.blocked)):x.keyless?t('لقطة بلا مفتاح','Keyless snapshot'):x.ddl?t('إنشاء ونسخ','Create + copy'):t('مطابقة بالمفتاح','Match by key'))+'</td>'+
      '<td>'+(x.blocked?'—':x.columns.filter(c=>c.rules.length).length+' / '+x.columns.length)+'</td>'+
      '<td>'+(x.blocked?'':'<button class="bare" data-view="'+x.id+'">'+t('التفاصيل','Details')+'</button>')+'</td></tr>').join('')||
      '<tr><td colspan="5">'+t('لا توجد جداول متاحة','No visible tables')+'</td></tr>';
    $('uCount').textContent=t('المحدد: ','Selected: ')+num(picked.size)+' / '+num(info.tables.length)+' · '+
      t('مستبعد: ','Excluded: ')+num(info.tables.length-picked.size);
    $('uReview').disabled=!picked.size||picked.size>512;
  };
  $('uRows').onchange=e=>{
    const id=e.target.dataset.select;
    if(e.target.checked)picked.add(id);else picked.delete(id);
    draw();
  };
  $('uRows').onclick=e=>{
    const x=byId.get(e.target.dataset.view);if(!x)return;
    const used=new Set(x.columns.flatMap(c=>c.rules));
    modal(esc(x.name)+' → '+esc(x.target),'<div class="tablebox"><table><thead><tr><th>'+t('العمود','Column')+'</th><th>'+t('المصدر','Source')+'</th><th>'+t('الوجهة','Target')+'</th><th>UDMSR</th></tr></thead><tbody>'+
      x.columns.map(c=>'<tr><td>'+bid(c.src+' → '+c.dst)+(c.key?' PK':'')+'</td><td>'+bid(c.sourceType)+'</td><td>'+bid(c.targetType)+'</td>'+
      '<td>'+bid(c.rules.join(', ')||t('محلي','Local'))+'<br>'+bid(c.risk)+'</td></tr>').join('')+'</tbody></table></div>'+
      info.rules.filter(r=>used.has(r.id)).map(r=>'<details class="rule"><summary>'+bid('#'+r.id+' · '+r.src_name+' → '+r.dst_name+' · '+r.risk)+'</summary>'+
      [r.condition_text,r.strategy,r.potential_loss,r.alternative,r.grade,r.locator].filter(Boolean).map(s=>'<p>'+bid(s)+'</p>').join('')+'</details>').join('')+
      (x.ddl?'<pre class="schemaDDL" dir="ltr">'+esc(x.ddl)+'</pre>':'')+
      objects.filter(p=>p.owner===x.id).map(p=>'<p>'+bid(p.kind+' · '+p.name+' · '+p.status)+'</p>'+
        (p.ddl?'<pre class="schemaDDL" dir="ltr">'+esc(p.ddl)+'</pre>':'')).join(''));
  };
  $('uAll').onclick=()=>{filtered().filter(x=>!x.blocked).forEach(x=>picked.add(x.id));draw();};
  $('uNone').onclick=()=>{picked.clear();draw();};
  $('uSearch').oninput=draw;
  $('uReview').onclick=()=>universalApproval(info,[...picked].map(id=>byId.get(id)));
  draw();
}
function universalApproval(info,rows,resume=null){
  const ids=new Set(rows.map(x=>x.id));
  const objects=info.structures.filter(p=>ids.has(p.owner)&&(!p.parent||ids.has(p.requires))&&p.ddl);
  const keyless=rows.some(x=>x.keyless);
  const create=rows.some(x=>x.ddl),local=rows.some(x=>x.local);
  const check=(id,text)=>'<label class="check"><input type="checkbox" id="'+id+'">'+text+'</label>';
  confirmDialog(actionText('universal'),'<p>'+bid(runConfig.src.host+' / '+info.source+' → '+runConfig.dst.host+' / '+info.target)+'</p>'+
    '<div class="uList">'+rows.map(x=>bid(x.name+' → '+x.target)).join('<br>')+'</div>'+
    '<p>'+t('لن تشمل المهمة كل الجداول إذا كان المستبعد أكبر من صفر. المستبعد: ','Tables outside this run: ')+num(info.tables.length-rows.length)+'</p>'+
    (keyless?check('uKeyless',t('الجداول بلا مفتاح: نسخ إلى جدول فارغ أو التحقق مع تكرار الصفوف دون استبدال.','Keyless: copy into empty tables or verify duplicate counts without overwriting.')):'')+
    (objects.length?check('uRelations',t('إنشاء الفهارس والعلاقات المتوافقة بعد مراجعة أوامرها: ','Create compatible indexes and foreign keys after reviewing their DDL: ')+num(objects.length)):'')+
    (resume?'<p>'+t('استئناف: سيعاد التحقق من نقاط الاعتماد قبل إكمال النقل.','Resume: committed tables will be checked again before proceeding.')+'</p>':
       check('uDurable',t('نقطة استئناف لكل جدول: تبقى الجداول المعتمدة عند الإيقاف أو الفشل، بدل معاملة موحّدة.','Commit each verified table for recovery. Prior commits survive cancellation or failure instead of rolling back together.')))+
    check('uRules',t('راجعت الأعمدة وشروط التحويل وقواعد UDMSR.','I reviewed column mappings, conditions and UDMSR rules.'))+
    (local?check('uLocal',t('أوافق على التحويلات المحلية التي لا تملك قاعدة مطابقة.','Allow local conversions without matching reference rules.')):'')+
    (create?check('uCreate',t('أوافق على إنشاء الجداول المفقودة بالمفتاح الأساسي فقط.','Create missing tables with primary keys only.')):'')+
    ((create||objects.length)&&info.implicitDDL?'<div class="notice">'+t('في Oracle وMySQL قد تبقى الجداول الجديدة. يتطلب إنشاء العلاقات والفهارس اعتماد البيانات أولاً، وقد تبقى عند فشل البنية.','Oracle and MySQL may retain created tables. Index/FK DDL requires committing data first, even if a later structure fails.')+'</div>':'')+
    (info.odbc?check('uOdbc',t('تحققت من هوية DSN ودعم المعاملات وسلامة الجداول.','I verified the DSN identity, transaction support and table safety.')):'')+
    check('uUpdate',t('اختياري: تحديث قيم المفاتيح الموجودة من المصدر. بدونه يتوقف النقل عند التعارض.','Optional: overwrite differing non-key values from the source. Otherwise conflicts stop the transfer.'))+
    '<label>'+t('اكتب اسم الوجهة للتأكيد: ','Type the target to confirm: ')+bid(info.target)+input('uName')+'</label>',
    t('اعتماد ونقل','Approve transfer'),async()=>{
      const checked=id=>!!$(id)?.checked;
      await guarded('uReview',async()=>{
        const r=await api('start',{action:'universal',config:runConfig,secrets:secrets(),ticket:info.ticket,plan:info.plan,
          selection:rows.map(x=>x.id),paused:checked('freeze'),reviewed:checked('uRules'),approveTarget:val('uName'),
          approveKeyless:checked('uKeyless'),approveRelations:checked('uRelations'),durable:!!resume||checked('uDurable'),resumeFrom:resume?.id,
          approveUpdates:checked('uUpdate'),approveLocal:checked('uLocal'),approveCreate:checked('uCreate'),approveOdbc:checked('uOdbc')});
        inspection=null;lastJob=null;promptAction=r.id;
      });
      await poll(true);
    },{danger:true,freeze:true});
  const validate=()=>{$('confirm').disabled=val('uName')!==info.target||
    ['freeze','uRules','uLocal','uCreate','uOdbc','uKeyless'].some(id=>$(id)&&!$(id).checked);};
  for(const id of ['freeze','uRules','uLocal','uCreate','uOdbc','uKeyless'])if($(id))$(id).onchange=validate;
  $('uName').oninput=validate;validate();
}

function renderManage(){
  const el=$('manage'),j=active||lastJob;
  if(!j&&inspection?.mode==='universal')return renderUniversal(el,inspection);
  if(!j&&inspection?.mode==='schema')return renderSchema(el,inspection);
  if(!inspection&&!j){
    el.innerHTML=empty('settings',t('افحص الاتصالين أولاً','Inspect both connections first'),t('اختر معاينة النقل العام أو فحص ومتابعة للمسارات المخصّصة.','Choose Universal preview or Inspect & continue for a specialized route.'),button('back','settings',t('إعدادات الاتصال','Connection settings'),'primary'));
    $('back').onclick=()=>navigate('settings');return;
  }
  const jobCurrent=inspection&&j?.plan===inspection.plan;
  const needsInit=inspection&&!inspection.position;
  const controls=active?button('stop','stop',t('إيقاف العملية','Stop job'),'danger'):
    !inspection?button('back','refresh',t('إعادة الفحص','Inspect again')):
    needsInit?button('bootstrap','layers',actionText('bootstrap'),'primary'):
    button('compare','shield',actionText('compare'))+button('follow','refresh',actionText('follow'))+button('once','play',actionText('once'),'primary');
  const stats=j?.parity?[
    [t('صفوف متطابقة','Matched rows'),'matched'],[t('صفوف مفقودة','Missing rows'),'missing'],
    [t('صفوف زائدة','Extra rows'),'extra'],[t('صفوف مختلفة','Different rows'),'different']
  ].map(([label,key])=>[label,Object.values(j.parity).reduce((n,r)=>n+r[key],0)]):
    j?.adapter==='universal'?[
      [t('مدرجة','Inserted'),j.inserted],[t('محدّثة','Updated'),j.updatedRows],
      [t('مفحوصة','Scanned'),j.scanned],[t('متحقّق منها','Verified'),j.verified]]:
    j?.workers?transferStats(j):
    [[t('أحداث التغيير','Change events'),j?.events],[t('معاملات المصدر','Source commits'),j?.commits],[t('دفعات منقولة','Batches applied'),j?.batches],[t('دورات المزامنة','Sync cycles'),j?.cycles]];
  const position=j?.position||inspection?.position;
  const group=(j||inspection)?.items;
  const capture=j?.adapter==='universal'?'UDMSR '+bid(j.referenceVersion)+' · '+num(j.completed)+' / '+num(j.total)+' · '+
    (j.published?t('تم الاعتماد','Committed'):j.dataCommitted?t('تم اعتماد البيانات قبل البنية','Data committed before DDL'):j.checkpointIds?.length?t('اعتماد جزئي محفوظ','Checkpoints committed'):active?t('لم تُعتمد الصفوف بعد','Rows not yet committed'):t('لم يتأكد الاعتماد؛ راجع الوجهة والجداول المنشأة','Commit not confirmed; check target and any created tables')):
    j?.phase==='constraints'&&j.fkTotal!=null?
    t('علاقات متحقق منها','Validated foreign keys')+' · '+bid(num(j.fkDone)+' / '+num(j.fkTotal)):
    j?.phase==='recover'?t('فحص قبل النقل','Preflight')+' · '+num(j.completed)+' / '+num(j.checking):
    j?.adapter==='schema'?t('فحص كامل','Full scan')+' · '+num(j.completed)+' / '+num(j.total)+' · '+num(j.snapshot||0)+' '+t('صف','rows'):
    (j||inspection)?.adapter==='journal'?t('سجل SQLite','SQLite journal'):(j?.scan||val('scan'))==='agent'?'SQL Server Agent':t('مسح CDC يدوي','Manual CDC scan');
  el.innerHTML='<article class="panel block"><div class="line"><h2>'+esc(j?.name||settings.name)+'</h2>'+
    (j?'<div class="syncState">'+(active?icon('spin','spinner')+phaseText(j):actionText(j.action))+' '+pill(j.status)+'</div>':
    '<span class="pill good">'+(needsInit?t('جاهز للنسخة الأولية','Ready for snapshot'):t('جاهز للمزامنة','Ready to sync'))+'</span>')+
    '</div><div class="flow">'+flowSide(j,'src')+icon('arrow','direction')+flowSide(j,'dst')+'</div>'+
    mappingReport(group)+'<div class="strip"><div class="hint">'+icon('tune')+capture+(j?.phase==='constraints'?'':' · '+t('حد الدفعة ','Batch limit ')+num(j?.cap||val('cap')))+'</div>'+controls+'</div></article>'+
    coveragePanel(j)+transferMeter(j)+(j?.action==='resume'?'<p class="resumeNote">'+t('صفوف موجودة مطابقة: ','Matching rows retained: ')+num(j.reusedRows||0)+' · '+t('جداول مكتملة مسبقًا: ','Previously complete tables: ')+num(j.reusedTables||0)+'</p>':'')+
    timing(j)+activeRead(j)+(j?.error?'<div class="notice">'+esc(errorText(j.error))+'</div>':'')+
    (j?'<div class="stats">'+stats.map(([name,n])=>'<div class="panel"><span class="muted">'+name+'</span><strong>'+(typeof n==='string'?bid(n):num(n))+'</strong></div>').join('')+'</div>':'')+
    (j?'<div class="line block panel"><span>'+esc(date(j.started))+' · '+(j.ms!=null?num(j.ms)+' ms':phaseText(j))+
     (j.snapshot!=null?' · '+num(j.snapshot)+' '+t('صف','rows'):'')+'</span>'+button('jobDetails','history',t('تفاصيل العملية','Job details'))+'</div>':'')+
    ((inspection&&(!j||jobCurrent))||j?.parity?'<article class="panel block"><div class="line"><h2>'+(j?.parity?t('نتيجة المقارنة','Comparison result'):t('الجداول عند آخر فحص','Tables at last inspection'))+'</h2>'+(!active?button('recheck','refresh',t('تحديث الفحص','Reinspect'),'bare'):'')+'</div>'+
      tableReport(j?.parity)+(group?'':'<div class="strip"><span>'+t('نقطة الاستئناف','Checkpoint')+'</span><code>'+esc(position||'—')+'</code></div>')+
      '<details><summary>'+t('بصمة المخطط','Schema fingerprint')+icon('down')+'</summary><code>'+esc(j?.plan||inspection.plan)+'</code></details></article>':'');
  for(const key of ['follow','once','compare','bootstrap'])if($(key))$(key).onclick=()=>requestStart(key);
  if($('stop')){$('stop').disabled=!!active.stopping;$('stop').onclick=stopJob;}
  if($('back'))$('back').onclick=()=>navigate('settings');
  if($('jobDetails'))$('jobDetails').onclick=()=>jobInfo(j);
  if($('recheck'))$('recheck').onclick=()=>{
    if(!inspection)navigate('settings');else $('inspect').click();
  };
}
function requestStart(action){
  const freeze=action==='bootstrap'||action==='compare';
  const explanation={
    bootstrap:t('ستُنسخ بيانات الجدولين إلى وجهة مهيأة وفارغة فقط، مع إنشاء علامة التزام.','Copy both tables to an initialized, empty schema only. A commit marker will be created.'),
    once:t('سيُطبَّق ما تم التقاطه من إدراج وتعديل وحذف حتى نهاية هذه الدورة.','Apply captured inserts, updates and deletes through the current cycle.'),
    follow:t('ستتكرّر المزامنة بما يشمل الحذف حتى تطلب الإيقاف. فترة الانتظار بالثواني: ','Apply changes including deletes until stopped. Waiting interval in seconds: ')+esc(val('poll')),
    compare:t('مقارنة للقراءة فقط بين محتويات الجدولين الآن، دون نقل تغييرات أو إنشاء علامة CDC جديدة.','Compare current table contents without applying changes or creating a new CDC marker.')
  }[action];
  const rows=inspection.items||[inspection];
  const summary=rows.map(r=>'<p dir="ltr">'+esc(runConfig.src.host+' / '+r.source)+' → '+esc(runConfig.dst.host+' / '+r.target)+'</p>').join('');
  const batch=rows.length>1?'<p>'+t('كل زوج مستقل. إذا فشل زوج تتوقف المجموعة ولا تُلغى عمليات الأزواج السابقة.','Pairs commit independently. A failure stops the group without rolling back earlier pairs.')+'</p>':'';
  confirmDialog(actionText(action),summary+'<p>'+explanation+'</p><p><code>hs_parent · hs_child</code></p>'+batch,t('بدء العملية','Start job'),async()=>{
    await guarded(action,async()=>{
      const r=await api('start',{action,config:runConfig,secrets:secrets(),plan:inspection.plan,ticket:inspection.ticket,paused:freeze});
      lastJob=null;promptAction=r.id;
    });
    await poll(true);
  },{freeze});
}
async function stopJob(){
  if(!active)return;
  const id=active.id;
  await guarded('stop',async()=>{await api('stop',{id});notify(t('تم طلب الإيقاف بعد الدفعة الحالية','Stop requested after the current batch'));});
  await poll(true);
}
function renderHistory(){
  const el=$('history');
  const jobs=active?[active,...records]:records;
  if(!jobs.length){el.innerHTML=empty('history',t('لا توجد عمليات مسجّلة','No activity yet'),t('ستظهر هنا نتائج المزامنة والمقارنة المنفّذة من الواجهة.','Sync jobs and comparisons run from this console will appear here.'));return;}
  const heads=[t('وقت البدء','Started'),t('الإعداد','Profile'),t('العملية','Action'),t('الحالة','Status'),t('الأحداث','Events'),t('المدة','Duration'),''];
  el.innerHTML='<div class="panel block"><div class="line"><h2>'+t('العمليات','Jobs')+' ('+jobs.length+')</h2>'+button('export','download',t('تصدير JSON','Export JSON'))+'</div>'+
    '<div class="tablebox"><table><thead><tr>'+heads.map(k=>'<th>'+k+'</th>').join('')+'</tr></thead><tbody>'+
    jobs.map((j,i)=>'<tr><td>'+esc(date(j.started))+'</td><td>'+esc(j.name)+'</td><td>'+actionText(j.action)+'</td><td>'+pill(j.status)+'</td><td>'+num(j.events)+'</td><td>'+ (j.ms==null?'—':num(j.ms)+' ms')+'</td><td><button class="bare" data-job="'+i+'">'+t('تفاصيل','Details')+'</button></td></tr>').join('')+
    '</tbody></table></div></div>';
  for(const btn of el.querySelectorAll('[data-job]'))btn.onclick=()=>jobInfo(jobs[Number(btn.dataset.job)]);
  $('export').onclick=()=>{
    const link=document.createElement('a');link.href=URL.createObjectURL(new Blob([JSON.stringify(jobs,null,2)],{type:'application/json'}));
    link.download='HeteroSync-history.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1500);
  };
}
let pending=0;
async function poll(force=false){
  clearTimeout(refreshTimer);
  const seq=++pending;
  try{
    if(!ready||busy)return;
    const data=await api('status');
    if(seq!==pending||busy)return;
    const was=active,previous=records[0]?.id;
    active=data.active;records=data.history;
    const last=records.find(j=>j.id===(promptAction||was?.id));
    if(last&&!active){
      if(page==='manage')lastJob=last;
      if(last.adapter==='universal'||last.adapter==='schema'||last.action==='bootstrap'||last.status==='failed')inspection=null;
      promptAction=null;
      if(page!=='manage')notify(actionText(last.action)+' · '+statusText(last.status));
    }
    if(offline){offline=false;notice();}
    if(force||active||was||previous!==records[0]?.id){
      if(!!was!==!!active)renderHeader();
      if(page==='history')renderHistory();
      if(page==='manage')renderManage();
    }
  }catch(e){if(!offline){offline=true;notice(errorText(e.message));}}
  finally{if(pending===seq&&ready)refreshTimer=setTimeout(poll,active?1100:4500);}
}
async function init(){
  renderHeader();
  try{
    const data=await api('init');
    if(!data.catalog)throw Error('RESTART');
    catalog=data.catalog;
    saved=data.profiles;defaults=data.defaults;records=data.history;active=data.active;
    const k=localStorage.getItem('hs-profile');
    ready=true;choose(Object.hasOwn(saved,k)?k:Object.keys(saved)[0]);
    if(active)navigate('manage');
    refreshTimer=setTimeout(poll,1100);
  }catch(e){$('settings').hidden=true;notice(errorText(e.message));}
}
init();
