# Galaxy BOT — Telegram Mini App (ফ্ল্যাট ভার্সন)

সব ফাইল একই ফোল্ডারে, কোনো সাবফোল্ডার নেই। তাই মোবাইল থেকেও GitHub-এ আপলোড করা যায়।

## ফাইল তালিকা
| ফাইল | কাজ |
|---|---|
| `app.py` | ব্যাকএন্ড (FastAPI + বট + OTP পোলার) |
| `data.py` | দেশের কোড, সার্ভিস কীওয়ার্ড (আগের বট থেকে) |
| `index.html`, `style.css`, `app.js` | Mini App-এর UI |
| `requirements.txt` | Python প্যাকেজ |
| `Procfile` | Railway-কে চালানোর কমান্ড বলে দেয় |
| `env.example` | কী কী Variable লাগবে তার নমুনা |

## GitHub-এ আপলোড (মোবাইলে)
1. Repo খুলুন → **Add file → Upload files**।
2. উপরের সবগুলো ফাইল একসাথে সিলেক্ট করে আপলোড করে **Commit** করুন।
3. আগের ভুল `backend`, `frontend`, `config`, `gitignore` ফাইলগুলো থাকলে মুছে দিন।

## Railway সেটআপ
1. Repo থেকে Deploy করুন। `Procfile` থাকায় আলাদা Start Command লাগবে না।
2. **Variables** ট্যাবে দিন:
   - `BOT_TOKEN` — BotFather থেকে নেওয়া **নতুন** টোকেন
   - `ADMIN_ID` — আপনার Telegram ID
   - `PROVIDER_API_BASE` — প্রোভাইডারের API লিংক
   - `PROVIDER_API_KEYS` — কী (একাধিক হলে কমা দিয়ে)
   - `DB_PATH` — `/data/bot_database.db`
3. **Volume** যোগ করে Mount path দিন `/data` (নইলে প্রতি ডিপ্লয়ে ডাটা মুছে যাবে)।
4. **Settings → Networking → Generate Domain** চাপুন। যে https লিংক পাবেন সেটা `WEBAPP_URL` Variable-এ বসান (শেষে `/` ছাড়া)। এরপর Redeploy।
5. পুরোনো `bot.py` বন্ধ করুন। একই বটে দুটো প্রসেস চলে না।
6. বটে `/start` দিন, **Open Galaxy BOT** বাটনে চাপুন।

## পুরোনো ডেটা আনা
পুরোনো `bot_database.db` Volume-এ `/data/` এ রাখলে ইউজার ও ব্যালেন্স থেকে যাবে। `bot_data.json` প্রথমবার চালুর সময় একবার সেটিংস ইমপোর্ট হবে (`LEGACY_BOT_DATA` Variable-এ পাথ দিন)।

## নিরাপত্তা
- টোকেন বা কী কখনো কোডে বা GitHub-এ লিখবেন না, শুধু Railway Variables-এ।
- পুরোনো টোকেন ও প্রোভাইডার কী বাতিল করে নতুন নিন।
- শুধু `index.html`, `style.css`, `app.js` পাবলিক। বাকি ফাইল বা ডাটাবেস বাইরে থেকে খোলা যায় না।
