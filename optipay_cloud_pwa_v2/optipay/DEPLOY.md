# מדריך העלאה לאוויר — OptiPay בענן + PWA למובייל

הפרויקט מוכן לפריסה פומבית מלאה ב-HTTPS (עם תמיכה ב-`$PORT`, PostgreSQL מנוהל, הגנת Rate Limiting, הפרדת משתמשים מלאה, כניסת אורח מבודדת ו-PWA להתקנה באייפון ובאנדרואיד).

---

## אפשרות א׳ (הכי קלה וחינמית): העלאה ב-10 דקות ב-Render.com

הקובץ `render.yaml` שבשורש הפרויקט מוגדר כ-**Render Blueprint** שמקים אוטומטית גם מסד נתונים **PostgreSQL** וגם את שרת ה-**Docker** של OptiPay בפרנקפורט (זמן תגובה נמוך מישראל), ומייצר מפתח `JWT_SECRET` מאובטח אוטומטית.

1. העלו את תיקיית `optipay` לריפוזיטורי ב-**GitHub**.
2. היכנסו ל-[render.com](https://render.com) והתחברו עם GitHub.
3. לחצו על **New +** ← **Blueprint**.
4. בחרו בריפוזיטורי של `optipay` ולחצו **Apply**.
5. המתינו 3–5 דקות לבניית ה-Docker. בסיום תקבלו כתובת HTTPS פומבית, למשל:
   `https://optipay-app.onrender.com`

**מה קורה אוטומטית באוויר (`ENVIRONMENT=production`):**
* משתמשים אנונימיים **אינם** חולקים את אותו ארנק דמו.
* בכל כניסה ראשונה נפתח חלון התחברות עם כפתור **"⚡ כניסה מהירה כאורח (ארנק דמו אישי ומבודד)"** שיוצר לכל גולש/מרצה ארנק דמו אישי ומבודד משלו (או מאפשר הרשמה עם אימייל וסיסמה).
* קיימת אפשרות מחיקת חשבון (`DELETE /api/auth/me`) והגנת Rate Limiting (30 בקשות אופטימיזציה לדקה ל-IP).

*(טיפ לתוכנית החינמית ב-Render: שרת חינמי נרדם אחרי 15 דקות ללא תנועה ומתעורר תוך ~30 שניות בכניסה הראשונה. לפני הצגה בסדנה פשוט פתחו את הקישור דקה מראש.)*

---

## אפשרות ב׳: העלאה ב-Fly.io (פרנקפורט — ללא הרדמה איטית)

1. התקינו את `flyctl` והתחברו (`fly auth login`).
2. מתוך תיקיית `optipay`:
   ```bash
   fly launch --no-deploy
   fly postgres create --name optipay-pg --region fra
   fly postgres attach optipay-pg
   fly secrets set JWT_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
   fly deploy
   ```

---

## אפשרות ג׳: העלאה ב-Railway (עם `railway.json`)

1. פתחו פרויקט חדש ב-[railway.app](https://railway.app) מתוך ה-GitHub repo.
2. הוסיפו שירות **PostgreSQL** מאותו פרויקט.
3. הגדירו בשירות ה-Backend את משתני הסביבה:
   * `ENVIRONMENT=production`
   * `ALLOW_PUBLIC_DEMO_FALLBACK=false`
   * `JWT_SECRET=<מפתח אקראי ארוך>`
   * `DATABASE_URL=${{Postgres.DATABASE_URL}}`
4. Railway יזהה אוטומטית את `railway.json` ואת `backend/Dockerfile` ויפרסם כתובת HTTPS ציבורית.

---

## התקנה כאפליקציה בטלפון (PWA — אייפון ואנדרואיד)

ברגע שהאפליקציה באוויר בכתובת HTTPS:
* **ב-Android (Chrome):** פתחו את הכתובת הפומבית ולחצו על כפתור **"📲 התקן אפליקציה"** בראש המסך (או בתפריט Chrome ← *התקן אפליקציה*).
* **ב-iPhone (Safari):** פתחו את הכתובת הפומבית ב-Safari ← לחצו על כפתור **שיתוף (Share)** ← בחרו **"הוסף למסך הבית" (Add to Home Screen)**. האפליקציה תיפתח במסך מלא עם האייקון של OptiPay ללא שורת הדפדפן.

---

## שדרוג עתידי ל-App Store / Google Play (אופציונלי)

לאחר שהשרת רץ בענן בכתובת HTTPS פומבית (נניח `https://optipay-app.onrender.com`):
1. עדכנו ב-`frontend/src/api.js` את `const BASE = 'https://optipay-app.onrender.com';`.
2. עטפו את תיקיית `frontend/` באמצעות **Ionic Capacitor**:
   ```bash
   cd frontend
   npm install
   npm install @capacitor/core @capacitor/cli @capacitor/ios @capacitor/android
   npx cap init OptiPay il.ac.tau.optipay --web-dir dist
   npm run build
   npx cap add ios
   npx cap add android
   ```
3. פתחו ב-Xcode (ל-App Store) או ב-Android Studio (ל-Google Play). הפיצ'ר הנדרש ע״י Apple למחיקת חשבון (`DELETE /api/auth/me`) כבר ממומש בשרת ובממשק.
