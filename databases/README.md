# SQLite · HeteroSync

ضع أزواج ملفات SQLite المهيأة بمحرك المشروع في مجلدات فرعية هنا. استخدم مساراً نسبياً بشرطة مائلة مثل `pair-1/source.sqlite`. لا تضع كتالوج المشروع هنا. ملفات قواعد البيانات العادية متاحة للفحص فقط.

This directory is the console's SQLite workspace. Use subdirectories for prepared HeteroSync journal pairs. Generic SQLite databases can be tested, but replication requires a matching source and target created by `heterosync.local.setup`. Keep the metadata catalog outside this folder.
