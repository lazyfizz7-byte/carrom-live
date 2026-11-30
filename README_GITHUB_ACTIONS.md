# 🚀 Get Direct APK via GitHub Actions - 3 Minutes Setup

You chose Option 1 - GitHub will build the APK for you and give you a **direct download link**. No Colab, no Linux.

### STEP 1: Create New GitHub Repo for Live APK (1 min)

1. Go to https://github.com/new
2. Repo name: `carrom-pool-live-apk` (or any name)
3. Make it **Public** (needed for free Actions minutes)
4. **Don't** check "Add README"
5. Click **Create repository**

### STEP 2: Upload this Live Project (2 mins)

**EASY WAY - Upload ZIP via Browser:**

1. On the new repo page, click **"uploading an existing file"** link
2. Drag & drop **ALL files** from `carrom-pool-android-live.zip` (unzip first on your PC):
   - `main.py`, `live_overlay.py`, `live_service.py`
   - `board_detector.py`, `shot_calculator.py`
   - `buildozer.spec`
   - `sample1.png`, `sample2.png`
   - `.github/workflows/build-apk.yml`  (THIS IS IMPORTANT - it's hidden folder, make sure you upload it!)
3. Scroll down -> **Commit changes**

**OR via Git (if you know git):**
```bash
git clone https://github.com/YOUR_USERNAME/carrom-pool-live-apk.git
cd carrom-pool-live-apk
unzip ~/Downloads/carrom-pool-android-live.zip
cp -r carrom-pool-android-live/* .
cp -r carrom-pool-android-live/.github .  # hidden folder!
git add .
git commit -m "Add live overlay"
git push
```

### STEP 3: Build APK (1 click) - Get Direct Link

1. In your new repo, click **Actions** tab at top
2. You will see workflow **"Build Carrom Live APK"**
3. Click it -> Click **"Run workflow"** green button -> **Run workflow**
4. Wait 20-25 mins (it downloads SDK, builds). You can close tab, it runs on GitHub.
5. When green ✅ appears, click the run -> Scroll down to **Artifacts** -> **carrom-live-apk** -> **Download ZIP** -> Unzip -> Inside is `carrompoolailive-2.0-debug.apk`  <- **THIS IS YOUR DIRECT APK!**
6. Send to phone -> Install (Allow Unknown Sources + Allow Display over other apps + Allow Screen Record)

### Auto-build on every push
Every time you push a change (edit `main.py`), GitHub auto-rebuilds and gives you new APK artifact - no need to click Run.

### Troubleshooting

- **"No APK artifact" and red ❌:** Click the failed run -> Check logs -> Usually `SDK license` or `opencv recipe` error. Fix: Edit `buildozer.spec` requirements from `opencv` to `opencv-python`, commit & push, it rebuilds.
- **`.github` folder not uploaded:** On Windows/Mac hidden files not uploaded via drag-drop. Solution: In repo click **Add file -> Create new file**, type `.github/workflows/build-apk.yml`, paste content from the file, commit. Or use Git command above.
- **Build takes >40 mins and fails timeout:** GitHub free limit is 50 mins, should be enough. Second build will be faster (cache). If fails, delete `actions/cache` in repo Settings -> Actions -> Caches.
- **Want Screenshot Analyzer APK also?** Same steps but upload `carrom-pool-android.zip` (non-live) to another repo - workflow is similar (just without live_service).

### Next
After you get APK, install steps:
1. Allow Unknown Apps
2. Open App -> 1️⃣ Overlay Permission -> Enable
3. 2️⃣ Screen Record -> Allow
4. Test Overlay -> Start Live -> Home -> Open Carrom Pool -> Lasers!

Need help pushing? Tell me your new repo URL and I can give exact commands.
